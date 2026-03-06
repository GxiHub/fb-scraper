"""
FB 社團爬蟲 Web UI — Flask
啟動：python3 app.py
網址：http://<IP>:5005
"""
import json, threading, sqlite3, re
from collections import Counter
from datetime import datetime
from pathlib import Path
from flask import Flask, render_template_string, request, jsonify

from scraper_core import scrape_group, extract_group_id, get_group_name

app = Flask(__name__)
DATA_DIR = Path("/home/pi53/fb_scraper/data")
HISTORY_DB = DATA_DIR / "scrape_history.db"


def _init_history_db():
    conn = sqlite3.connect(str(HISTORY_DB))
    conn.execute("""CREATE TABLE IF NOT EXISTS scrape_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_url TEXT,
        group_name TEXT,
        keyword TEXT DEFAULT '',
        post_count INTEGER DEFAULT 0,
        scraped_at TEXT
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scraped_posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER REFERENCES scrape_sessions(id),
        author TEXT,
        content TEXT,
        post_url TEXT,
        comments_json TEXT DEFAULT '[]'
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS saved_groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_url TEXT UNIQUE,
        group_name TEXT,
        added_at TEXT
    )""")
    conn.commit()
    conn.close()

_init_history_db()


def _save_scrape_history(group_url, group_name, keyword, posts):
    conn = sqlite3.connect(str(HISTORY_DB))
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO scrape_sessions (group_url, group_name, keyword, post_count, scraped_at) VALUES (?,?,?,?,?)",
        (group_url, group_name, keyword, len(posts), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    session_id = cur.lastrowid
    for p in posts:
        cur.execute(
            "INSERT INTO scraped_posts (session_id, author, content, post_url, comments_json) VALUES (?,?,?,?,?)",
            (session_id, p.get("author", ""), p.get("content", ""), p.get("url", ""),
             json.dumps(p.get("comments", []), ensure_ascii=False)),
        )
    conn.commit()
    conn.close()
    return session_id


def parse_bento_info(content):
    """從便當徵求貼文中提取地點、數量、時間/日期、人數/預算"""
    info = {}

    # 先按行切割，逐行匹配 key:value 格式
    lines = content.replace('：', ':').split('\n')
    kv = {}  # key -> value
    for line in lines:
        line = line.strip().lstrip('·•‧►▶◆■□●○◎★☆→▸▹※#＊')
        m = re.match(r'(地[點址](?:位於)?|送餐?地[點址]?|數量|人數|預算|日期(?:時間)?|時間|送達時間|送餐時間|需求時間|外送日期)\s*[:]\s*(.+)', line)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip()
            # 截斷：遇到下一個欄位標記就停
            val = re.split(r'(?:地[點址]|數量|人數|預算|日期|時間|送達|備註)\s*[:：]', val)[0].strip()
            if val:
                kv[key] = val

    # 地點：合併各種 key
    for k in kv:
        if '地' in k and ('點' in k or '址' in k or '位' in k):
            loc = kv[k]
            # 清理尾巴的備註（*開頭的附加條件）
            loc = re.split(r'[*＊]', loc)[0].strip()
            if len(loc) >= 3:
                info['location'] = loc[:60]
            break

    # 數量（如果值含「人」則歸為人數）
    for k in kv:
        if '數量' in k:
            qty = kv[k]
            qty = re.split(r'\s*(?:預算|地[點址]|備註)', qty)[0].strip()
            if qty:
                if re.search(r'\d+\s*人', qty) and '個' not in qty:
                    info['people'] = qty[:30]
                else:
                    info['quantity'] = qty[:30]
            break

    # 日期 / 時間
    for k in kv:
        if '日期' in k or '時間' in k:
            t = kv[k]
            # 過濾掉太長或明顯不是時間的值
            if len(t) > 60 or ('素食' in t and '日期未定' in t):
                continue
            info['time'] = t[:50]
            break

    # 人數
    for k in kv:
        if '人數' in k:
            info['people'] = kv[k][:30]
            break

    # 預算
    for k in kv:
        if '預算' in k:
            info['budget'] = kv[k][:30]
            break

    return info


# 全域爬取狀態
scrape_state = {
    "running": False,
    "logs": [],
    "result": None,
}

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>FB 社團爬蟲</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         background: #1a1a2e; color: #e0e0e0; min-height: 100vh; }
  .container { max-width: 960px; margin: 0 auto; padding: 20px; }
  h1 { text-align: center; color: #00d4ff; margin-bottom: 8px; font-size: 1.8em; }
  .subtitle { text-align: center; color: #888; margin-bottom: 24px; font-size: 0.9em; }

  /* 搜尋區 */
  .search-box { background: #16213e; border-radius: 12px; padding: 20px; margin-bottom: 20px;
                 border: 1px solid #0f3460; }
  .search-box label { display: block; font-weight: 600; margin-bottom: 8px; color: #00d4ff; }
  .search-row { display: flex; gap: 10px; }
  .search-row input { flex: 1; padding: 12px 16px; border-radius: 8px; border: 1px solid #0f3460;
                       background: #0a0a23; color: #fff; font-size: 15px; outline: none; }
  .search-row input:focus { border-color: #00d4ff; }
  .search-row input::placeholder { color: #555; }
  .btn { padding: 12px 24px; border-radius: 8px; border: none; cursor: pointer;
         font-size: 15px; font-weight: 600; transition: all 0.2s; }
  .btn-primary { background: #00d4ff; color: #000; }
  .btn-primary:hover { background: #00b8d9; }
  .btn-primary:disabled { background: #333; color: #666; cursor: not-allowed; }
  .btn-secondary { background: #0f3460; color: #00d4ff; }
  .btn-secondary:hover { background: #1a4a7a; }
  .options { display: flex; gap: 16px; margin-top: 12px; align-items: center; }
  .options label { font-size: 0.85em; color: #aaa; margin-bottom: 0; }
  .options input[type=number] { width: 60px; padding: 6px 8px; border-radius: 6px;
    border: 1px solid #0f3460; background: #0a0a23; color: #fff; font-size: 14px; }

  /* 檢視切換 */
  .view-tabs { display: none; gap: 8px; margin-bottom: 20px; }
  .view-tabs.visible { display: flex; }
  .view-tab { padding: 10px 22px; border-radius: 8px; border: 1px solid #0f3460;
              cursor: pointer; font-size: 14px; font-weight: 600; transition: all 0.2s;
              background: #16213e; color: #aaa; }
  .view-tab.active { background: #00d4ff; color: #000; border-color: #00d4ff; }

  /* 狀態列 */
  .status-bar { background: #16213e; border-radius: 12px; padding: 16px 20px;
                margin-bottom: 20px; border: 1px solid #0f3460; display: none; }
  .status-bar.active { display: block; }
  .status-bar .header { display: flex; justify-content: space-between; align-items: center; }
  .status-bar .group-name { font-size: 1.2em; font-weight: 600; color: #00d4ff; }
  .status-bar .badge { padding: 4px 12px; border-radius: 20px; font-size: 0.8em; font-weight: 600; }
  .badge-running { background: #ffa50033; color: #ffa500; }
  .badge-done { background: #00ff8833; color: #00ff88; }
  .badge-error { background: #ff444433; color: #ff4444; }
  .log-box { margin-top: 12px; max-height: 150px; overflow-y: auto; background: #0a0a23;
             border-radius: 8px; padding: 10px; font-family: monospace; font-size: 0.8em;
             color: #888; line-height: 1.5; }

  /* 貼文卡片 */
  .posts-section h2 { color: #00d4ff; margin-bottom: 16px; font-size: 1.3em; }
  .post-card { background: #16213e; border-radius: 12px; padding: 20px; margin-bottom: 16px;
               border: 1px solid #0f3460; transition: border-color 0.2s; }
  .post-card:hover { border-color: #00d4ff33; }
  .post-header { display: flex; justify-content: space-between; align-items: flex-start;
                 margin-bottom: 12px; }
  .post-author { font-weight: 700; color: #00d4ff; font-size: 1.05em; }
  .post-index { color: #555; font-size: 0.85em; }
  .post-content { line-height: 1.7; margin-bottom: 12px; white-space: pre-wrap;
                  word-break: break-word; color: #ddd; }
  .post-link { display: inline-block; color: #4a90d9; font-size: 0.85em; text-decoration: none;
               margin-bottom: 12px; }
  .post-link:hover { text-decoration: underline; }

  /* 留言 */
  .comments-section { border-top: 1px solid #0f3460; padding-top: 12px; margin-top: 4px; }
  .comments-toggle { cursor: pointer; color: #aaa; font-size: 0.9em; user-select: none; }
  .comments-toggle:hover { color: #00d4ff; }
  .comments-list { margin-top: 10px; display: none; }
  .comments-list.open { display: block; }
  .comment { background: #0f1a35; border-radius: 8px; padding: 10px 14px; margin-bottom: 8px; }
  .comment-author { font-weight: 600; color: #66b3ff; font-size: 0.9em; margin-bottom: 4px; }
  .comment-body { font-size: 0.88em; line-height: 1.5; color: #ccc; white-space: pre-wrap;
                  word-break: break-word; }

  /* 統計區 */
  .stats-section { display: none; }
  .stats-section.active { display: block; }
  .stats-header-card { background: #16213e; border-radius: 12px; padding: 16px 20px;
                       border: 1px solid #0f3460; margin-bottom: 16px;
                       display: flex; justify-content: space-between; align-items: center; }
  .stats-meta { color: #888; font-size: 0.9em; }
  .stats-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  .stats-grid > .stat-card:last-child:nth-child(odd) { grid-column: 1 / -1; }
  @media (max-width: 640px) { .stats-grid { grid-template-columns: 1fr; }
    .stats-grid > .stat-card:last-child:nth-child(odd) { grid-column: auto; } }
  .stat-card { background: #16213e; border-radius: 12px; padding: 20px;
               border: 1px solid #0f3460; }
  .stat-card h3 { color: #00d4ff; margin-bottom: 14px; font-size: 1.05em; }
  .stat-table { width: 100%; border-collapse: collapse; }
  .stat-table th { text-align: left; padding: 6px 10px; color: #666;
                   font-size: 0.78em; letter-spacing: 0.05em;
                   border-bottom: 1px solid #0f3460; }
  .stat-table td { padding: 7px 10px; font-size: 0.88em;
                   border-bottom: 1px solid #0f346022; vertical-align: middle; }
  .stat-table tr:last-child td { border-bottom: none; }
  .stat-table tr:hover td { background: #0f1a35; }
  .stat-rank { color: #555; font-size: 0.82em; width: 20px; text-align: center; }
  .stat-label { word-break: break-all; }
  .stat-bar-row { display: flex; align-items: center; gap: 8px; }
  .stat-bar { flex: 1; height: 4px; background: #0f3460; border-radius: 2px; min-width: 40px; }
  .stat-bar-fill { height: 100%; background: #00d4ff; border-radius: 2px; transition: width 0.4s; }
  .stat-count { color: #00d4ff; font-weight: 700; text-align: right; white-space: nowrap; }
  .stat-empty { text-align: center; padding: 20px; color: #555; font-size: 0.88em; }

  .empty-state { text-align: center; padding: 60px 20px; color: #555; }
  .empty-state .icon { font-size: 3em; margin-bottom: 12px; }

  .spinner { display: inline-block; width: 16px; height: 16px; border: 2px solid #333;
             border-top-color: #00d4ff; border-radius: 50%; animation: spin 0.8s linear infinite;
             margin-right: 8px; vertical-align: middle; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
</head>
<body>
<div class="container">
  <h1>FB 社團爬蟲</h1>
  <p class="subtitle">輸入社團網址或 ID，自動抓取最新貼文與留言</p>

  <!-- 搜尋區 -->
  <div class="search-box">
    <label>社團網址 / Group ID / 社團路徑名稱</label>
    <div class="search-row">
      <input type="text" id="groupInput" placeholder="例：https://www.facebook.com/groups/3238547836318385 或 3238547836318385"
             value="{{ default_url }}">
      <button class="btn btn-primary" id="scrapeBtn" onclick="startScrape()">開始抓取</button>
      <button class="btn btn-secondary" onclick="loadExisting()">載入舊資料</button>
    </div>
    <div class="options">
      <label>抓取篇數：<input type="number" id="maxPosts" value="5" min="1" max="20"></label>
    </div>
  </div>

  <!-- 檢視切換 -->
  <div class="view-tabs" id="viewTabs">
    <button class="view-tab active" onclick="switchView('posts')">貼文列表</button>
    <button class="view-tab" onclick="switchView('stats')">統計分析</button>
  </div>

  <!-- 狀態列 -->
  <div class="status-bar" id="statusBar">
    <div class="header">
      <span class="group-name" id="groupNameDisplay">—</span>
      <span class="badge" id="statusBadge">—</span>
    </div>
    <div class="log-box" id="logBox"></div>
  </div>

  <!-- 貼文區 -->
  <div class="posts-section" id="postsSection">
    <div class="empty-state" id="emptyState">
      <div class="icon">📋</div>
      <p>尚無資料，輸入社團網址後按「開始抓取」</p>
    </div>
    <div id="postsContainer"></div>
  </div>

  <!-- 統計分析區 -->
  <div class="stats-section" id="statsSection">
    <div class="stats-header-card">
      <span class="stats-meta" id="statsMeta">載入中...</span>
      <button class="btn btn-secondary" style="padding:8px 16px;font-size:13px;" onclick="loadStats()">重新整理</button>
    </div>
    <div class="stats-grid" id="statsGrid">
      <div class="stat-card"><div class="stat-empty">載入中...</div></div>
      <div class="stat-card"><div class="stat-empty">載入中...</div></div>
      <div class="stat-card"><div class="stat-empty">載入中...</div></div>
      <div class="stat-card"><div class="stat-empty">載入中...</div></div>
    </div>
  </div>
</div>

<script>
let pollTimer = null;

function startScrape() {
  const url = document.getElementById('groupInput').value.trim();
  if (!url) { alert('請輸入社團網址或 ID'); return; }
  const maxPosts = parseInt(document.getElementById('maxPosts').value) || 5;

  document.getElementById('scrapeBtn').disabled = true;
  document.getElementById('scrapeBtn').textContent = '抓取中...';
  showStatus('', 'running');
  document.getElementById('logBox').textContent = '啟動爬蟲中...\\n';
  document.getElementById('postsContainer').innerHTML = '';
  document.getElementById('emptyState').style.display = 'none';
  switchView('posts');

  fetch('/api/scrape', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({group_url: url, max_posts: maxPosts})
  }).then(r => r.json()).then(data => {
    if (data.started) {
      pollTimer = setInterval(pollStatus, 2000);
    } else {
      alert(data.error || '啟動失敗');
      resetBtn();
    }
  }).catch(e => { alert('請求失敗: ' + e); resetBtn(); });
}

function pollStatus() {
  fetch('/api/status').then(r => r.json()).then(data => {
    document.getElementById('logBox').textContent = data.logs.join('\\n');
    const logBox = document.getElementById('logBox');
    logBox.scrollTop = logBox.scrollHeight;

    if (data.group_name) {
      document.getElementById('groupNameDisplay').textContent = data.group_name;
    }

    if (!data.running) {
      clearInterval(pollTimer);
      pollTimer = null;
      resetBtn();
      if (data.result && data.result.error) {
        showStatus(data.group_name || '', 'error');
        alert('爬取失敗：' + data.result.error);
      } else if (data.result) {
        showStatus(data.result.group_name || '', 'done');
        renderPosts(data.result.posts || []);
        showViewTabs();
      }
    }
  });
}

function loadExisting() {
  fetch('/api/latest').then(r => r.json()).then(data => {
    if (data.posts && data.posts.length > 0) {
      showStatus(data.group_name || '歷史資料', 'done');
      document.getElementById('groupNameDisplay').textContent = data.group_name || '歷史資料';
      renderPosts(data.posts);
      showViewTabs();
    } else {
      alert('沒有舊資料');
    }
  });
}

function showViewTabs() {
  document.getElementById('viewTabs').classList.add('visible');
}

function switchView(view) {
  const tabs = document.querySelectorAll('.view-tab');
  tabs[0].classList.toggle('active', view === 'posts');
  tabs[1].classList.toggle('active', view === 'stats');
  document.getElementById('postsSection').style.display = view === 'posts' ? '' : 'none';
  const statsEl = document.getElementById('statsSection');
  if (view === 'stats') {
    statsEl.classList.add('active');
    loadStats();
  } else {
    statsEl.classList.remove('active');
  }
}

function loadStats() {
  document.getElementById('statsMeta').textContent = '統計中...';
  const groupUrl = document.getElementById('groupInput').value.trim();
  const qs = groupUrl ? '?group_url=' + encodeURIComponent(groupUrl) : '';
  fetch('/api/stats' + qs).then(r => r.json()).then(renderStats).catch(e => {
    document.getElementById('statsMeta').textContent = '載入失敗：' + e;
  });
}

function renderStats(data) {
  const sourceLabel = data.group_name ? '「' + data.group_name + '」' : '全部社團';
  document.getElementById('statsMeta').textContent =
    sourceLabel + ' 共 ' + data.total_posts + ' 篇貼文（含留言分析）';

  const categories = [
    { key: 'locations', title: '熱門地點', icon: '📍' },
    { key: 'quantities', title: '需求數量', icon: '📦' },
    { key: 'times',     title: '日期 / 時間', icon: '⏰' },
    { key: 'budgets',   title: '預算範圍', icon: '💰' },
    { key: 'people',    title: '人數需求', icon: '👥' },
  ];

  let html = '';
  categories.forEach(cat => {
    const items = data[cat.key] || [];
    const maxCount = items.length > 0 ? items[0][1] : 1;
    html += '<div class="stat-card"><h3>' + cat.icon + ' ' + cat.title + '</h3>';
    if (!items.length) {
      html += '<div class="stat-empty">貼文中未偵測到此欄位</div>';
    } else {
      html += '<table class="stat-table"><thead><tr>' +
        '<th>#</th><th>內容</th><th style="text-align:right;">次數</th>' +
        '</tr></thead><tbody>';
      items.slice(0, 10).forEach(function(item, i) {
        const label = item[0], count = item[1];
        const pct = Math.round((count / maxCount) * 100);
        html += '<tr>' +
          '<td class="stat-rank">' + (i + 1) + '</td>' +
          '<td class="stat-label">' +
            '<div>' + esc(label) + '</div>' +
            '<div class="stat-bar-row">' +
              '<div class="stat-bar"><div class="stat-bar-fill" style="width:' + pct + '%"></div></div>' +
            '</div>' +
          '</td>' +
          '<td class="stat-count">' + count + '</td>' +
        '</tr>';
      });
      html += '</tbody></table>';
    }
    html += '</div>';
  });
  document.getElementById('statsGrid').innerHTML = html;
}

function showStatus(name, type) {
  const bar = document.getElementById('statusBar');
  const badge = document.getElementById('statusBadge');
  bar.classList.add('active');
  document.getElementById('groupNameDisplay').textContent = name || '載入中...';
  badge.className = 'badge';
  if (type === 'running') {
    badge.classList.add('badge-running');
    badge.innerHTML = '<span class="spinner"></span> 抓取中';
  } else if (type === 'done') {
    badge.classList.add('badge-done');
    badge.textContent = '完成';
  } else if (type === 'error') {
    badge.classList.add('badge-error');
    badge.textContent = '失敗';
  }
}

function resetBtn() {
  document.getElementById('scrapeBtn').disabled = false;
  document.getElementById('scrapeBtn').textContent = '開始抓取';
}

function renderPosts(posts) {
  const container = document.getElementById('postsContainer');
  document.getElementById('emptyState').style.display = 'none';
  if (!posts.length) {
    container.innerHTML = '<div class="empty-state"><p>沒有抓到貼文</p></div>';
    return;
  }
  let html = '<h2>抓取結果（' + posts.length + ' 篇）</h2>';
  posts.forEach((post, i) => {
    const commentsCount = (post.comments || []).length;
    html += `
      <div class="post-card">
        <div class="post-header">
          <span class="post-author">${esc(post.author || '未知')}</span>
          <span class="post-index">#${i+1}</span>
        </div>
        <div class="post-content">${esc(post.content || '')}</div>
        ${post.url ? `<a class="post-link" href="${esc(post.url)}" target="_blank">🔗 查看原文</a>` : ''}
        ${commentsCount > 0 ? renderComments(post.comments, i) : '<div style="color:#555;font-size:0.85em;">（無留言）</div>'}
      </div>`;
  });
  container.innerHTML = html;
}

function renderComments(comments, postIdx) {
  let html = `<div class="comments-section">
    <div class="comments-toggle" onclick="toggleComments(${postIdx})">
      💬 ${comments.length} 則留言（點擊展開）
    </div>
    <div class="comments-list" id="comments-${postIdx}">`;
  comments.forEach(c => {
    html += `<div class="comment">
      <div class="comment-author">${esc(c.commenter || '匿名')}</div>
      <div class="comment-body">${esc(c.body || '')}</div>
    </div>`;
  });
  html += '</div></div>';
  return html;
}

function toggleComments(idx) {
  const el = document.getElementById('comments-' + idx);
  el.classList.toggle('open');
}

function esc(s) {
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}
</script>
</body>
</html>
"""

@app.route("/")
def index():
    default_url = "https://www.facebook.com/groups/3238547836318385"
    return render_template_string(HTML_TEMPLATE, default_url=default_url)

@app.route("/api/scrape", methods=["POST"])
def api_scrape():
    if scrape_state["running"]:
        return jsonify({"started": False, "error": "已有爬取任務進行中"})

    data = request.json or {}
    raw_url = data.get("group_url", "").strip()
    max_posts = min(int(data.get("max_posts", 5)), 20)
    keyword = data.get("keyword", "").strip()

    if not raw_url:
        return jsonify({"started": False, "error": "請輸入社團網址"})

    group_url = extract_group_id(raw_url)

    scrape_state["running"] = True
    scrape_state["logs"] = []
    scrape_state["result"] = None

    def on_log(msg):
        scrape_state["logs"].append(msg)

    def run():
        try:
            result = scrape_group(group_url, max_posts=max_posts, on_log=on_log)
            if not result.get("error") and result.get("posts"):
                sid = _save_scrape_history(
                    group_url, result.get("group_name", ""), keyword, result["posts"]
                )
                result["session_id"] = sid
            scrape_state["result"] = result
        except Exception as e:
            scrape_state["result"] = {"error": str(e), "posts": [], "group_name": "", "group_url": group_url}
        finally:
            scrape_state["running"] = False

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return jsonify({"started": True})

@app.route("/api/status")
def api_status():
    return jsonify({
        "running": scrape_state["running"],
        "logs": scrape_state["logs"][-50:],
        "result": scrape_state["result"],
        "group_name": scrape_state["result"]["group_name"] if scrape_state["result"] else "",
    })

@app.route("/api/group_info", methods=["POST"])
def api_group_info():
    if scrape_state["running"]:
        return jsonify({"group_name": "", "error": "已有爬取任務進行中"})
    data = request.json or {}
    raw_url = data.get("group_url", "").strip()
    if not raw_url:
        return jsonify({"group_name": "", "error": "請輸入社團網址"})
    group_url = extract_group_id(raw_url)
    result = get_group_name(group_url)
    return jsonify(result)

@app.route("/api/latest")
def api_latest():
    latest_file = DATA_DIR / "latest_posts.json"
    if latest_file.exists():
        posts = json.loads(latest_file.read_text(encoding="utf-8"))
        return jsonify({"posts": posts, "group_name": "歷史資料（上次抓取）"})
    return jsonify({"posts": [], "group_name": ""})

@app.route("/api/history")
def api_history():
    conn = sqlite3.connect(str(HISTORY_DB))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, group_url, group_name, keyword, post_count, scraped_at "
        "FROM scrape_sessions ORDER BY id DESC LIMIT 50"
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/history/<int:session_id>")
def api_history_detail(session_id):
    conn = sqlite3.connect(str(HISTORY_DB))
    conn.row_factory = sqlite3.Row
    session = conn.execute(
        "SELECT * FROM scrape_sessions WHERE id=?", (session_id,)
    ).fetchone()
    if not session:
        conn.close()
        return jsonify({"error": "記錄不存在"}), 404
    rows = conn.execute(
        "SELECT author, content, post_url, comments_json FROM scraped_posts WHERE session_id=?",
        (session_id,),
    ).fetchall()
    conn.close()
    posts = []
    for r in rows:
        posts.append({
            "author": r["author"],
            "content": r["content"],
            "url": r["post_url"],
            "comments": json.loads(r["comments_json"]) if r["comments_json"] else [],
        })
    return jsonify({
        "group_name": session["group_name"],
        "group_url": session["group_url"],
        "keyword": session["keyword"],
        "scraped_at": session["scraped_at"],
        "posts": posts,
    })

@app.route("/api/groups", methods=["GET"])
def api_groups_list():
    conn = sqlite3.connect(str(HISTORY_DB))
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, group_url, group_name, added_at FROM saved_groups ORDER BY id").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/groups", methods=["POST"])
def api_groups_add():
    data = request.json or {}
    group_url = data.get("group_url", "").strip()
    group_name = data.get("group_name", "").strip()
    if not group_url or not group_name:
        return jsonify({"error": "需要 group_url 和 group_name"}), 400
    conn = sqlite3.connect(str(HISTORY_DB))
    try:
        conn.execute(
            "INSERT OR REPLACE INTO saved_groups (group_url, group_name, added_at) VALUES (?,?,?)",
            (group_url, group_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True})

@app.route("/api/groups/<int:gid>", methods=["DELETE"])
def api_groups_delete(gid):
    conn = sqlite3.connect(str(HISTORY_DB))
    conn.execute("DELETE FROM saved_groups WHERE id=?", (gid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/api/stats")
def api_stats():
    """統計便當貼文中的地點、數量、時間、人數"""
    conn = sqlite3.connect(str(HISTORY_DB))
    conn.row_factory = sqlite3.Row

    group_url = request.args.get('group_url', '').strip()
    session_id = request.args.get('session_id', '').strip()

    if session_id:
        rows = conn.execute(
            "SELECT sp.content, ss.group_name FROM scraped_posts sp "
            "JOIN scrape_sessions ss ON sp.session_id=ss.id "
            "WHERE sp.session_id=?",
            (session_id,)
        ).fetchall()
    elif group_url:
        rows = conn.execute(
            "SELECT sp.content, ss.group_name FROM scraped_posts sp "
            "JOIN scrape_sessions ss ON sp.session_id=ss.id "
            "WHERE ss.group_url=?",
            (group_url,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT sp.content, ss.group_name FROM scraped_posts sp "
            "JOIN scrape_sessions ss ON sp.session_id=ss.id"
        ).fetchall()
    conn.close()

    locations = Counter()
    quantities = Counter()
    times = Counter()
    people = Counter()
    budgets = Counter()

    for row in rows:
        info = parse_bento_info(row['content'])
        if info.get('location'):
            locations[info['location']] += 1
        if info.get('quantity'):
            quantities[info['quantity']] += 1
        if info.get('time'):
            times[info['time']] += 1
        if info.get('people'):
            people[info['people']] += 1
        if info.get('budget'):
            budgets[info['budget']] += 1

    group_name = rows[0]['group_name'] if rows else ''

    return jsonify({
        'total_posts': len(rows),
        'group_name': group_name,
        'locations': locations.most_common(20),
        'quantities': quantities.most_common(20),
        'times': times.most_common(20),
        'people': people.most_common(20),
        'budgets': budgets.most_common(20),
    })


if __name__ == "__main__":
    print("=" * 50)
    print("  FB 社團爬蟲 UI")
    print("  http://0.0.0.0:5005")
    print("=" * 50)
    app.run(host="0.0.0.0", port=5005, debug=False)
