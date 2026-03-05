"""
Facebook 社團爬蟲 - 抓取最新 5 篇貼文標題、內容與留言
"""
import time, random, json
from datetime import datetime
from pathlib import Path
from playwright.sync_api import sync_playwright

from fb_account import get_active_cookies_path

GROUP_URL    = "https://www.facebook.com/groups/3238547836318385"
GROUP_NAME   = "OpenClaw 中文社群"
MAX_POSTS    = 5
SCROLL_TIMES = 5
LOG_FILE     = "/home/pi53/fb_scraper/data/scraper.log"

def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

def human_sleep(a=1.5, b=4.0):
    time.sleep(random.uniform(a, b))

def get_comments_from_post_page(page):
    """進入單篇貼文頁面後，抓取留言"""
    human_sleep(2, 4)

    # 嘗試展開更多留言
    for _ in range(3):
        btns = page.query_selector_all('div[role="button"]')
        clicked = False
        for btn in btns:
            try:
                txt = btn.inner_text().strip()
                if "更多留言" in txt or "查看更多留言" in txt or "則留言" in txt:
                    btn.click()
                    human_sleep(1.5, 3)
                    clicked = True
                    break
            except:
                pass
        if not clicked:
            break

    # 用 JS 抓留言
    comments = page.evaluate("""() => {
        // 找主貼文的 story_message
        const mainMsg = document.querySelector('[data-ad-rendering-role="story_message"]');
        const mainText = mainMsg ? mainMsg.innerText.trim() : '';

        // 找所有 article（留言也是 article）
        const articles = document.querySelectorAll('[role="article"]');
        const results = [];
        for (const art of articles) {
            // 跳過主貼文（含有 story_message 的那個）
            if (art.querySelector('[data-ad-rendering-role="story_message"]')) continue;

            const text = art.innerText.trim();
            if (text.length < 3) continue;

            // 留言者名稱：通常是第一個 a[role="link"] 或 span 內的連結
            let commenter = '';
            const nameEl = art.querySelector('a[role="link"] span');
            if (nameEl && nameEl.innerText.trim().length < 40) {
                commenter = nameEl.innerText.trim();
            }

            // 留言內容：去掉名稱後的文字
            let body = text;
            if (commenter && body.startsWith(commenter)) {
                body = body.substring(commenter.length).trim();
            }
            // 截掉尾巴的「讚/回覆/分享」等互動文字
            body = body.replace(/\\n讚\\n.*$/s, '').replace(/\\n回覆.*$/s, '').trim();

            if (body.length < 2) continue;
            results.push({ commenter, body: body.substring(0, 500) });
        }
        return results;
    }""")
    return comments

def scrape():
    cookies_path = get_active_cookies_path()
    if not cookies_path:
        log("找不到 cookies，請先新增帳號並匯入 cookies")
        log("  python3 fb_account.py")
        return

    log(f"使用 cookies：{Path(cookies_path).name}")

    log(f"=== 開始爬取【{GROUP_NAME}】===")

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

        log(f"前往：{GROUP_URL}")
        page.goto(GROUP_URL, wait_until="domcontentloaded", timeout=30000)
        human_sleep(3, 6)

        # 檢查登入狀態
        if "login" in page.url.lower():
            log("Cookies 已過期，請重新執行 fb_login_mac.py")
            browser.close()
            return

        # 檢查是否無權訪問
        body_text = page.inner_text("body")
        if "目前無法查看此內容" in body_text or "This content isn't available" in body_text:
            log("無法查看此社團，帳號可能未加入或社團已關閉")
            page.screenshot(path="/home/pi53/fb_scraper/data/debug.png")
            browser.close()
            return

        log(f"登入有效，社團：{GROUP_NAME}")
        page.screenshot(path="/home/pi53/fb_scraper/data/debug.png")

        # === 第一階段：從 feed 收集貼文基本資料 ===
        seen_ids = set()
        posts = []

        for i in range(SCROLL_TIMES):
            log(f"捲動 {i+1}/{SCROLL_TIMES}")
            for _ in range(3):
                page.mouse.wheel(0, random.randint(300, 700))
                human_sleep(1.0, 2.0)

            feed_posts = page.evaluate("""() => {
                const feed = document.querySelector('[role="feed"]');
                if (!feed) return [];
                const results = [];
                for (const child of feed.children) {
                    const msgEl = child.querySelector('[data-ad-rendering-role="story_message"]');
                    if (!msgEl) continue;
                    const content = msgEl.innerText.trim();
                    if (content.length < 5) continue;

                    const linkEl = child.querySelector('a[href*="/posts/"], a[href*="/permalink/"]');
                    let url = '';
                    if (linkEl) { url = linkEl.href.split('?')[0]; }

                    let author = '';
                    const h = child.querySelector('h2 a, h3 a');
                    if (h) { author = h.innerText.trim(); }
                    else {
                        const pl = child.querySelector('a[href*="/user/"], a[href*="facebook.com/"][role="link"]');
                        if (pl && pl.innerText.trim().length < 40) { author = pl.innerText.trim(); }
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
                posts.append(fp)
                log(f"  [{len(posts)}] {fp['author'] or '未知'} | {fp['content'][:60]}")
                if len(posts) >= MAX_POSTS:
                    break

            if len(posts) >= MAX_POSTS:
                break
            human_sleep(2, 4)

        # === 第二階段：逐篇進入貼文頁抓留言 ===
        for i, post in enumerate(posts):
            if not post["url"]:
                post["comments"] = []
                continue
            log(f"抓留言 [{i+1}/{len(posts)}] {post['url']}")
            page.goto(post["url"], wait_until="domcontentloaded", timeout=30000)
            post["comments"] = get_comments_from_post_page(page)
            log(f"  找到 {len(post['comments'])} 則留言")
            human_sleep(1.5, 3)

        browser.close()

    # 輸出結果
    log(f"=== 完成，共抓到 {len(posts)} 篇 ===")
    print("\n" + "=" * 60)
    for i, post in enumerate(posts, 1):
        print(f"\n{'='*60}")
        print(f"第 {i} 篇 | 作者：{post['author']}")
        print(f"連結：{post['url']}")
        print(f"內容：\n{post['content'][:500]}")
        if post.get("comments"):
            print(f"\n  留言（{len(post['comments'])} 則）：")
            for j, c in enumerate(post["comments"], 1):
                print(f"    {j}. {c['commenter']}：{c['body'][:100]}")
        else:
            print("\n  （無留言）")

    # 存成 JSON
    out_path = "/home/pi53/fb_scraper/data/latest_posts.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(posts, f, ensure_ascii=False, indent=2)
    log(f"結果已存：{out_path}")

if __name__ == "__main__":
    scrape()
