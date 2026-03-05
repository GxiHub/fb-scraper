"""
Facebook 社團爬蟲核心模組 - 可指定社團 URL，供 UI 呼叫
"""
import time, random, json, re
from datetime import datetime
from pathlib import Path
from playwright.sync_api import sync_playwright

from fb_account import get_active_cookies_path

DATA_DIR = Path("/home/pi53/fb_scraper/data")
LOG_FILE = DATA_DIR / "scraper.log"

def log(msg, callback=None):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")
    if callback:
        callback(msg)

def human_sleep(a=1.5, b=4.0):
    time.sleep(random.uniform(a, b))

def extract_group_id(url_or_name):
    """從 URL 或名稱中提取社團 URL"""
    url_or_name = url_or_name.strip()
    # 如果已經是完整 URL
    if url_or_name.startswith("http"):
        return url_or_name.split("?")[0].rstrip("/")
    # 如果是純數字（group ID）
    if url_or_name.isdigit():
        return f"https://www.facebook.com/groups/{url_or_name}"
    # 如果是 groups/xxx 格式
    if url_or_name.startswith("groups/"):
        return f"https://www.facebook.com/{url_or_name}"
    # 當作社團名稱搜尋 URL（直接用名稱當路徑）
    return f"https://www.facebook.com/groups/{url_or_name}"

def click_see_more(page, on_log=None):
    """點擊所有「查看更多 / 顯示更多 / See more」按鈕展開全文"""
    try:
        see_more_btns = page.evaluate("""() => {
            const btns = [];
            // 方法1: role="button" 內文字匹配
            document.querySelectorAll('div[role="button"], span[role="button"]').forEach(el => {
                const t = el.innerText.trim();
                if (t === '查看更多' || t === '顯示更多' || t === 'See more' || t === '繼續閱讀') {
                    btns.push(el);
                }
            });
            // 方法2: 帶有 "see_more" class 的連結
            document.querySelectorAll('a.see_more_link, [data-ad-rendering-role="see_more"]').forEach(el => {
                btns.push(el);
            });
            return btns.length;
        }""")
        if see_more_btns > 0:
            log(f"  找到 {see_more_btns} 個「查看更多」按鈕，展開中...", on_log)
            page.evaluate("""() => {
                document.querySelectorAll('div[role="button"], span[role="button"]').forEach(el => {
                    const t = el.innerText.trim();
                    if (t === '查看更多' || t === '顯示更多' || t === 'See more' || t === '繼續閱讀') {
                        try { el.click(); } catch(e) {}
                    }
                });
                document.querySelectorAll('a.see_more_link, [data-ad-rendering-role="see_more"]').forEach(el => {
                    try { el.click(); } catch(e) {}
                });
            }""")
            human_sleep(1.5, 2.5)
    except Exception:
        pass


def get_comments_from_post_page(page, on_log=None):
    """進入單篇貼文頁面後，抓取留言"""
    human_sleep(2, 4)

    # 先展開貼文全文
    click_see_more(page, on_log)

    # 展開更多留言
    for _ in range(3):
        btns = page.query_selector_all('div[role="button"]')
        clicked = False
        for btn in btns:
            try:
                txt = btn.inner_text().strip()
                if "更多留言" in txt or "查看更多留言" in txt or "則留言" in txt or "查看" in txt and "留言" in txt:
                    btn.click()
                    human_sleep(1.5, 3)
                    clicked = True
                    break
            except:
                pass
        if not clicked:
            break

    # 展開留言中的「查看更多」
    click_see_more(page, on_log)

    comments = page.evaluate("""() => {
        const mainMsg = document.querySelector('[data-ad-rendering-role="story_message"]');
        const mainText = mainMsg ? mainMsg.innerText.trim() : '';
        const articles = document.querySelectorAll('[role="article"]');
        const results = [];
        for (const art of articles) {
            if (art.querySelector('[data-ad-rendering-role="story_message"]')) continue;
            const text = art.innerText.trim();
            if (text.length < 3) continue;
            let commenter = '';
            const nameEl = art.querySelector('a[role="link"] span');
            if (nameEl && nameEl.innerText.trim().length < 40) {
                commenter = nameEl.innerText.trim();
            }
            let body = text;
            if (commenter && body.startsWith(commenter)) {
                body = body.substring(commenter.length).trim();
            }
            body = body.replace(/\\n讚\\n.*$/s, '').replace(/\\n回覆.*$/s, '').trim();
            if (body.length < 2) continue;
            results.push({ commenter, body: body.substring(0, 500) });
        }
        return results;
    }""")
    return comments

def get_group_name(group_url, on_log=None):
    """只取社團名稱，不抓貼文（輕量操作）"""
    cookies_path = get_active_cookies_path()
    if not cookies_path:
        return {"group_name": "", "error": "找不到 cookies"}

    log(f"查詢社團名稱：{group_url}", on_log)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage",
                      "--disable-blink-features=AutomationControlled"],
            )
            ctx = browser.new_context(
                storage_state=cookies_path,
                user_agent=(
                    "Mozilla/5.0 (X11; Linux aarch64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 900},
            )
            page = ctx.new_page()
            page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page.goto(group_url, wait_until="domcontentloaded", timeout=30000)
            human_sleep(2, 4)

            if "login" in page.url.lower():
                browser.close()
                return {"group_name": "", "error": "Cookies 已過期"}

            body_text = page.inner_text("body")
            if "目前無法查看此內容" in body_text or "This content isn't available" in body_text:
                browser.close()
                return {"group_name": "", "error": "無法查看此社團"}

            group_name = page.evaluate("""() => {
                const h1 = document.querySelector('h1');
                if (h1) return h1.innerText.trim();
                return document.title.replace(' | Facebook', '').trim();
            }""")
            browser.close()
            log(f"社團名稱：{group_name}", on_log)
            return {"group_name": group_name or "", "error": None}
    except Exception as e:
        log(f"查詢失敗：{e}", on_log)
        return {"group_name": "", "error": str(e)}


def scrape_group(group_url, max_posts=5, scroll_times=5, on_log=None):
    """
    爬取指定社團，回傳 dict:
      {"group_url": ..., "group_name": ..., "posts": [...], "error": None}
    """
    result = {"group_url": group_url, "group_name": "", "posts": [], "error": None}

    cookies_path = get_active_cookies_path()
    if not cookies_path:
        result["error"] = "找不到 cookies，請先執行 fb_account.py 新增帳號並匯入 cookies"
        return result

    log(f"使用 cookies：{Path(cookies_path).name}", on_log)
    log(f"=== 開始爬取 {group_url} ===", on_log)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
            ctx = browser.new_context(
                storage_state=cookies_path,
                user_agent=(
                    "Mozilla/5.0 (X11; Linux aarch64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 900},
            )
            page = ctx.new_page()
            page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )

            # 攔截 GraphQL response 收集 post_id
            graphql_post_ids = []
            def _on_response(response):
                try:
                    if 'graphql' in response.url:
                        body = response.text()
                        for m in re.finditer(r'"post_id":"(\d+)"', body):
                            pid = m.group(1)
                            if pid not in graphql_post_ids:
                                graphql_post_ids.append(pid)
                except Exception:
                    pass
            page.on("response", _on_response)

            log(f"前往：{group_url}", on_log)
            page.goto(group_url, wait_until="domcontentloaded", timeout=30000)
            human_sleep(3, 6)

            # 檢查登入
            if "login" in page.url.lower():
                result["error"] = "Cookies 已過期，請重新登入"
                browser.close()
                return result

            # 檢查權限
            body_text = page.inner_text("body")
            if "目前無法查看此內容" in body_text or "This content isn't available" in body_text:
                result["error"] = "無法查看此社團，帳號可能未加入或社團已關閉"
                page.screenshot(path=str(DATA_DIR / "debug.png"))
                browser.close()
                return result

            # 嘗試抓社團名稱
            try:
                group_name = page.evaluate("""() => {
                    const h1 = document.querySelector('h1');
                    if (h1) return h1.innerText.trim();
                    const title = document.title;
                    return title.replace(' | Facebook', '').trim();
                }""")
                result["group_name"] = group_name or ""
            except:
                result["group_name"] = ""

            log(f"登入有效，社團：{result['group_name']}", on_log)
            page.screenshot(path=str(DATA_DIR / "debug.png"))

            # === 收集貼文 ===
            seen_ids = set()
            posts = []

            for i in range(scroll_times):
                log(f"捲動 {i+1}/{scroll_times}", on_log)
                for _ in range(3):
                    page.mouse.wheel(0, random.randint(300, 700))
                    human_sleep(1.0, 2.0)

                # 點擊 feed 中所有「查看更多/顯示更多」展開全文
                click_see_more(page, on_log)

                feed_posts = page.evaluate("""() => {
                    const feed = document.querySelector('[role="feed"]');
                    if (!feed) return [];
                    const results = [];
                    for (const child of feed.children) {
                        const msgEl = child.querySelector('[data-ad-rendering-role="story_message"]');
                        if (!msgEl) continue;
                        const content = msgEl.innerText.trim();
                        if (content.length < 5) continue;
                        // 多種 URL 模式嘗試
                        let url = '';
                        // 方法1: 直接搜尋已知 permalink 格式
                        const selectors = [
                            'a[href*="/posts/"]',
                            'a[href*="/permalink/"]',
                            'a[href*="story_fbid"]',
                            'a[href*="pfbid"]',
                        ];
                        for (const sel of selectors) {
                            const el = child.querySelector(sel);
                            if (el) { url = el.href.split('?')[0]; break; }
                        }
                        // 方法2: 掃描所有連結，找含有貼文特徵的 URL
                        if (!url) {
                            const allLinks = child.querySelectorAll('a[href]');
                            for (const link of allLinks) {
                                const h = link.href || '';
                                if (h.includes('/posts/') || h.includes('/permalink/') || h.includes('pfbid') || h.includes('story_fbid')) {
                                    url = h.split('?')[0];
                                    break;
                                }
                            }
                        }
                        // 方法3: 時間戳連結（「X 分鐘」「X 小時」等短文字的 <a>）
                        if (!url) {
                            const allLinks = child.querySelectorAll('a[role="link"], a[href*="facebook.com"]');
                            for (const link of allLinks) {
                                const h = link.href || '';
                                const txt = link.innerText.trim();
                                // 時間戳通常很短（如「31 分鐘」「2 小時」「昨天」）
                                const isTimestamp = txt.length < 15 && (/\d/.test(txt) || ['昨天','剛才','剛剛'].some(k => txt.includes(k)));
                                if (isTimestamp && h.includes('facebook.com') && h.includes('/groups/')) {
                                    url = h.split('?')[0];
                                    break;
                                }
                            }
                        }
                        let author = '';
                        const h = child.querySelector('h2 a, h3 a');
                        if (h) { author = h.innerText.trim(); }
                        else {
                            const pl = child.querySelector('a[href*="/user/"], a[href*="facebook.com/"][role="link"]');
                            if (pl && pl.innerText.trim().length < 40) { author = pl.innerText.trim(); }
                        }
                        // 方法4: 從 HTML 或 data 屬性中提取 post ID
                        if (!url) {
                            const html = child.innerHTML;
                            // 搜尋 permalink 格式的字串
                            const patterns = [
                                /\/groups\/[^/]+\/posts\/(\d+)/,
                                /\/permalink\/(\d+)/,
                                /story_fbid=(\d+)/,
                                /"post_id":"(\d+)"/,
                                /content_id:"(\d+)"/,
                                /top_level_post_id[.:]["']?(\d+)/,
                            ];
                            for (const pat of patterns) {
                                const m = html.match(pat);
                                if (m) {
                                    // 從 user profile URL 提取 group ID
                                    const gidMatch = html.match(/\/groups\/(\d+)\//);
                                    const gid = gidMatch ? gidMatch[1] : '';
                                    if (gid) {
                                        url = 'https://www.facebook.com/groups/' + gid + '/posts/' + m[1];
                                    }
                                    break;
                                }
                            }
                        }
                        results.push({ author, content, url });
                    }
                    return results;
                }""")

                for fp in feed_posts:
                    pid = str(hash(fp["content"][:200]))
                    if pid in seen_ids:
                        continue
                    seen_ids.add(pid)
                    # debug: 記錄找不到 URL 時的連結
                    if not fp.get("url") and fp.get("debug_links"):
                        log(f"  [DEBUG] 找不到 URL，該貼文所有連結：", on_log)
                        for dl in fp["debug_links"][:10]:
                            log(f"    href={dl['href']}  text={dl['text']}", on_log)
                    fp.pop("debug_links", None)
                    posts.append(fp)
                    log(f"  [{len(posts)}] {fp['author'] or '未知'} | {fp['content'][:60]}", on_log)
                    if len(posts) >= max_posts:
                        break

                if len(posts) >= max_posts:
                    break
                human_sleep(2, 4)

            # 用 GraphQL 攔截到的 post_id 補齊缺失 URL
            missing_url_count = sum(1 for p in posts if not p["url"])
            if missing_url_count > 0 and graphql_post_ids:
                # 從 group_url 或已知連結提取 group ID
                group_id = ""
                gid_match = re.search(r'/groups/(\d+)', group_url)
                if gid_match:
                    group_id = gid_match.group(1)
                else:
                    # 從頁面 URL 提取
                    gid_match = re.search(r'/groups/(\d+)', page.url)
                    if gid_match:
                        group_id = gid_match.group(1)
                    else:
                        # 從 GraphQL 攔截的數據中找 group_id
                        group_id = page.evaluate("""() => {
                            const link = document.querySelector('a[href*="/groups/"][href*="/user/"]');
                            if (link) {
                                const m = link.href.match(/\\/groups\\/(\\d+)\\//);
                                if (m) return m[1];
                            }
                            return '';
                        }""")

                if group_id:
                    log(f"從 GraphQL 取得 {len(graphql_post_ids)} 個 post_id，group_id={group_id}", on_log)
                    # 按順序分配 post_id 給缺少 URL 的貼文
                    pid_idx = 0
                    for post in posts:
                        if not post["url"] and pid_idx < len(graphql_post_ids):
                            post["url"] = f"https://www.facebook.com/groups/{group_id}/posts/{graphql_post_ids[pid_idx]}"
                            log(f"  補齊 URL: {post['url']}", on_log)
                            pid_idx += 1
                else:
                    log(f"注意：有 {missing_url_count} 篇無法取得 URL（無法識別 group ID）", on_log)

            still_missing = sum(1 for p in posts if not p["url"])
            if still_missing > 0:
                log(f"仍有 {still_missing} 篇無 URL，將跳過留言抓取", on_log)

            # === 逐篇抓留言 ===
            for i, post in enumerate(posts):
                if not post["url"]:
                    log(f"跳過留言 [{i+1}/{len(posts)}]（無 URL）", on_log)
                    post["comments"] = []
                    continue
                log(f"抓留言 [{i+1}/{len(posts)}] {post['url']}", on_log)
                page.goto(post["url"], wait_until="domcontentloaded", timeout=30000)
                post["comments"] = get_comments_from_post_page(page, on_log)
                log(f"  找到 {len(post['comments'])} 則留言", on_log)
                human_sleep(1.5, 3)

            browser.close()

        result["posts"] = posts
        log(f"=== 完成，共抓到 {len(posts)} 篇 ===", on_log)

        # 存 JSON
        out_path = DATA_DIR / "latest_posts.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(posts, f, ensure_ascii=False, indent=2)

    except Exception as e:
        result["error"] = str(e)
        log(f"爬取失敗：{e}", on_log)

    return result
