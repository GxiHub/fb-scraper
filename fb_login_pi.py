"""
FB 登入腳本（在 Pi5 上執行，headless 模式）
自動輸入帳密登入 Facebook，儲存 cookies。

使用方式：
  python3 fb_login_pi.py --name "nickwang"
"""
import sys, json, time, getpass
from pathlib import Path
from playwright.sync_api import sync_playwright

DATA_DIR = Path("/home/pi53/fb_scraper/data")

def main():
    name = "default"
    for i, arg in enumerate(sys.argv):
        if arg == "--name" and i + 1 < len(sys.argv):
            name = sys.argv[i + 1]

    safe_name = "".join(c if c.isalnum() else "_" for c in name)
    cookies_file = f"cookies_{safe_name}.json"
    output_path = DATA_DIR / cookies_file

    print(f"帳號名稱：{name}")
    print(f"Cookies 將存至：{output_path}\n")

    email = input("FB Email / 手機：").strip()
    if not email:
        print("取消")
        return
    password = getpass.getpass("FB 密碼（輸入不會顯示）：")
    if not password:
        print("取消")
        return

    print("\n正在登入 Facebook...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        )
        page = ctx.new_page()

        page.goto("https://www.facebook.com/login", wait_until="domcontentloaded")
        time.sleep(2)

        # 輸入帳密
        page.fill('input[name="email"]', email)
        page.fill('input[name="pass"]', password)
        # 按 Enter 送出（避免按鈕 selector 問題）
        page.press('input[name="pass"]', 'Enter')

        print("等待登入回應...")
        time.sleep(5)

        # 檢查是否需要 2FA
        url = page.url.lower()
        body = page.content().lower()

        if "checkpoint" in url or "two_step_verification" in url or "approvals_code" in body:
            print("\n偵測到兩步驟驗證（2FA）")
            code = input("請輸入驗證碼：").strip()
            if code:
                # 嘗試填入驗證碼
                try:
                    page.fill('input[name="approvals_code"]', code)
                    page.click('button[type="submit"]')
                    time.sleep(5)
                except Exception:
                    pass

        # 檢查登入結果
        page.screenshot(path=str(DATA_DIR / "debug_login.png"))
        current_url = page.url.lower()

        if "login" in current_url and "checkpoint" not in current_url:
            print("\n登入失敗！帳號或密碼可能有誤。")
            print(f"截圖已存：{DATA_DIR / 'debug_login.png'}")
            browser.close()
            return

        if "checkpoint" in current_url:
            print("\nFacebook 要求額外驗證，可能需要在手機上確認。")
            print(f"截圖已存：{DATA_DIR / 'debug_login.png'}")
            input("完成驗證後按 Enter 繼續...")
            time.sleep(3)
            page.screenshot(path=str(DATA_DIR / "debug_login.png"))

        # 儲存 cookies
        ctx.storage_state(path=str(output_path))
        browser.close()

    print(f"\nCookies 已儲存：{output_path}")
    print("完成！")

if __name__ == "__main__":
    main()
