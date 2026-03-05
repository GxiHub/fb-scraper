"""
FB 登入腳本（在 Mac 上執行）
開啟有頭瀏覽器讓你手動登入 Facebook，登入後自動存 cookies。


使用方式：
  python3 fb_login_mac.py
  python3 fb_login_mac.py --name "Jeff主帳號"
"""
import sys, json, time
from pathlib import Path
from playwright.sync_api import sync_playwright

def main():
    # 帳號名稱（用於 cookies 檔名）
    name = "default"
    for i, arg in enumerate(sys.argv):
        if arg == "--name" and i + 1 < len(sys.argv):
            name = sys.argv[i + 1]

    safe_name = "".join(c if c.isalnum() else "_" for c in name)
    cookies_file = f"cookies_{safe_name}.json"
    output_path = Path.cwd() / cookies_file

    print(f"帳號名稱：{name}")
    print(f"Cookies 將存至：{output_path}\n")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.new_page()

        print("開啟 Facebook 登入頁面...")
        page.goto("https://www.facebook.com/login", wait_until="domcontentloaded")

        print("\n請在瀏覽器中手動登入 Facebook。")
        print("登入成功後（看到首頁），按 Enter 繼續...\n")

        try:
            input("按 Enter 儲存 cookies >>> ")
        except (EOFError, KeyboardInterrupt):
            print("\n取消")
            browser.close()
            return

        # 確認已登入
        if "login" in page.url.lower():
            print("看起來還沒登入成功，確定要儲存嗎？")
            try:
                confirm = input("y/N >>> ").strip().lower()
                if confirm != "y":
                    browser.close()
                    return
            except (EOFError, KeyboardInterrupt):
                browser.close()
                return

        # 儲存 cookies
        ctx.storage_state(path=str(output_path))
        browser.close()

    print(f"\nCookies 已儲存：{output_path}")
    print(f"\n將 cookies 傳到 Pi5：")
    print(f"  scp {output_path} pi53:~/fb_scraper/data/{cookies_file}")
    print(f"\n傳完後在 Pi5 執行：")
    print(f"  cd ~/fb_scraper && python3 fb_account.py")
    print(f"  → 選「匯入 cookies」→ 選帳號 → 輸入 data/{cookies_file}")

if __name__ == "__main__":
    main()
