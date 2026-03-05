"""除錯：分析留言結構"""
import time
from playwright.sync_api import sync_playwright

COOKIES_PATH = "/home/pi53/fb_scraper/data/fb_cookies.json"
GROUP_URL    = "https://www.facebook.com/groups/3238547836318385"

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage",
              "--disable-blink-features=AutomationControlled"]
    )
    ctx = browser.new_context(
        storage_state=COOKIES_PATH,
        user_agent="Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        viewport={"width": 1280, "height": 900},
    )
    page = ctx.new_page()
    page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")

    print("前往社團...")
    page.goto(GROUP_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(5)

    # 分析第 3 個 feed child（index=2，有 2 個 article）的留言結構
    import json
    info = page.evaluate("""() => {
        const feed = document.querySelector('[role="feed"]');
        if (!feed) return { error: 'no feed' };
        const results = [];

        for (let i = 1; i < Math.min(feed.children.length, 6); i++) {
            const child = feed.children[i];
            const msgEl = child.querySelector('[data-ad-rendering-role="story_message"]');
            if (!msgEl) continue;
            const postContent = msgEl.innerText.substring(0, 80);

            // 找留言區的 article（巢狀在主 article 內的 article）
            const articles = child.querySelectorAll('[role="article"]');
            const comments = [];
            for (const art of articles) {
                // 留言 article 裡面不會有 story_message
                const hasStoryMsg = art.querySelector('[data-ad-rendering-role="story_message"]');
                if (hasStoryMsg) continue; // 這是主貼文，跳過

                const text = art.innerText.trim().substring(0, 300);
                if (text.length < 3) continue;

                // 嘗試取留言者名稱
                const nameEl = art.querySelector('a[role="link"] span, span a');
                const name = nameEl ? nameEl.innerText.trim() : '';

                comments.push({ name, text: text.substring(0, 200) });
            }

            // 也看看有沒有「查看更多留言」按鈕
            const moreBtn = child.querySelectorAll('div[role="button"]');
            const moreBtnTexts = [];
            for (const btn of moreBtn) {
                const t = btn.innerText.trim();
                if (t.includes('留言') || t.includes('回覆') || t.includes('comment') || t.includes('查看')) {
                    moreBtnTexts.push(t.substring(0, 60));
                }
            }

            results.push({
                postPreview: postContent,
                totalArticles: articles.length,
                commentCount: comments.length,
                comments: comments.slice(0, 3),
                relevantButtons: moreBtnTexts.slice(0, 5)
            });
        }
        return results;
    }""")

    print(json.dumps(info, indent=2, ensure_ascii=False))
    browser.close()
