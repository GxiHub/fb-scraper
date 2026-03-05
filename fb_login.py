"""
第一步：手動登入 Facebook，儲存 profile
執行一次即可，之後 fb_scraper.py 會自動使用這個 profile
"""
from playwright.sync_api import sync_playwright

PROFILE_DIR = "/home/pi53/fb_scraper/profile"

with sync_playwright() as p:
    print("開啟瀏覽器，請手動登入 Facebook...")
    print("登入完成後，關閉瀏覽器視窗即可儲存 session")
    
    browser = p.chromium.launch_persistent_context(
        user_data_dir=PROFILE_DIR,
        headless=False,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
        viewport={"width": 1280, "height": 800},
    )
    page = browser.new_page()
    page.goto("https://www.facebook.com/login")
    
    # 等待使用者手動登入並關閉
    print("請在瀏覽器完成登入，完成後按 Ctrl+C 或關閉瀏覽器")
    try:
        page.wait_for_url("https://www.facebook.com/", timeout=300000)
        print("✅ 登入成功，儲存 session")
    except:
        pass
    
    browser.close()
    print("✅ Profile 已儲存到", PROFILE_DIR)
