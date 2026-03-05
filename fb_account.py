"""
FB 多帳號管理 CLI
"""
import json, shutil, os
from pathlib import Path

ACCOUNTS_FILE = Path("/home/pi53/fb_scraper/accounts.json")
DATA_DIR      = Path("/home/pi53/fb_scraper/data")

def load_accounts():
    if ACCOUNTS_FILE.exists():
        return json.loads(ACCOUNTS_FILE.read_text())
    return {"accounts": [], "active": None}

def save_accounts(data):
    ACCOUNTS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.chmod(ACCOUNTS_FILE, 0o600)

def get_active_cookies_path():
    """供其他模組呼叫：回傳目前啟用帳號的 cookies 路徑"""
    data = load_accounts()
    if data["active"]:
        p = DATA_DIR / data["active"]
        if p.exists():
            return str(p)
    # fallback：原本的 fb_cookies.json
    fallback = DATA_DIR / "fb_cookies.json"
    if fallback.exists():
        return str(fallback)
    return None

def list_accounts():
    data = load_accounts()
    if not data["accounts"]:
        print("\n  （尚無帳號，請先新增）")
        return
    print()
    for i, acc in enumerate(data["accounts"], 1):
        active = " *" if acc["cookies_file"] == data.get("active") else ""
        cookies_ok = (DATA_DIR / acc["cookies_file"]).exists()
        status = "cookies 已匯入" if cookies_ok else "尚未匯入 cookies"
        print(f"  {i}. {acc['name']} ({acc['email']}) [{status}]{active}")
    print()

def add_account():
    name = input("\n帳號名稱（如「Jeff 主帳號」）：").strip()
    if not name:
        print("取消")
        return
    email = input("FB Email / 手機：").strip()
    if not email:
        print("取消")
        return

    # 自動產生 cookies 檔名
    safe_name = "".join(c if c.isalnum() else "_" for c in name)
    cookies_file = f"cookies_{safe_name}.json"

    data = load_accounts()
    data["accounts"].append({
        "name": name,
        "email": email,
        "cookies_file": cookies_file,
    })
    # 如果是第一個帳號，自動設為 active
    if len(data["accounts"]) == 1:
        data["active"] = cookies_file
    save_accounts(data)
    print(f"\n  已新增：{name}")
    print(f"  Cookies 檔名：{cookies_file}")
    print(f"\n  下一步：在 Mac 執行 fb_login_mac.py 登入後，")
    print(f"  scp cookies 到 Pi5：")
    print(f"    scp <cookies檔> pi53:~/fb_scraper/data/{cookies_file}")

def switch_account():
    data = load_accounts()
    if not data["accounts"]:
        print("\n  沒有帳號可以切換")
        return
    print("\n選擇要使用的帳號：")
    for i, acc in enumerate(data["accounts"], 1):
        active = " (目前使用)" if acc["cookies_file"] == data.get("active") else ""
        print(f"  {i}. {acc['name']}{active}")
    try:
        idx = int(input("\n輸入編號：")) - 1
        if 0 <= idx < len(data["accounts"]):
            acc = data["accounts"][idx]
            data["active"] = acc["cookies_file"]
            save_accounts(data)
            print(f"\n  已切換到：{acc['name']}")
            if not (DATA_DIR / acc["cookies_file"]).exists():
                print(f"  注意：尚未匯入此帳號的 cookies")
        else:
            print("無效編號")
    except (ValueError, EOFError):
        print("取消")

def delete_account():
    data = load_accounts()
    if not data["accounts"]:
        print("\n  沒有帳號可以刪除")
        return
    print("\n選擇要刪除的帳號：")
    for i, acc in enumerate(data["accounts"], 1):
        print(f"  {i}. {acc['name']} ({acc['email']})")
    try:
        idx = int(input("\n輸入編號：")) - 1
        if 0 <= idx < len(data["accounts"]):
            acc = data["accounts"].pop(idx)
            # 如果刪的是 active，清掉
            if data["active"] == acc["cookies_file"]:
                data["active"] = data["accounts"][0]["cookies_file"] if data["accounts"] else None
            save_accounts(data)
            # 刪除 cookies 檔
            cookies_path = DATA_DIR / acc["cookies_file"]
            if cookies_path.exists():
                confirm = input(f"  是否也刪除 cookies 檔 {acc['cookies_file']}？(y/N) ").strip().lower()
                if confirm == "y":
                    cookies_path.unlink()
                    print("  cookies 已刪除")
            print(f"\n  已刪除：{acc['name']}")
        else:
            print("無效編號")
    except (ValueError, EOFError):
        print("取消")

def import_cookies():
    data = load_accounts()
    if not data["accounts"]:
        print("\n  請先新增帳號")
        return

    print("\n選擇要匯入 cookies 的帳號：")
    for i, acc in enumerate(data["accounts"], 1):
        print(f"  {i}. {acc['name']}")
    try:
        idx = int(input("\n輸入編號：")) - 1
        if not (0 <= idx < len(data["accounts"])):
            print("無效編號")
            return
    except (ValueError, EOFError):
        print("取消")
        return

    acc = data["accounts"][idx]
    src = input(f"\nCookies 檔案路徑（或直接 Enter 用 data/fb_cookies.json）：").strip()
    if not src:
        src = str(DATA_DIR / "fb_cookies.json")

    src_path = Path(src).expanduser()
    if not src_path.exists():
        print(f"  找不到：{src_path}")
        return

    # 驗證是否為有效 JSON
    try:
        json.loads(src_path.read_text())
    except json.JSONDecodeError:
        print("  不是有效的 JSON 檔案")
        return

    dst = DATA_DIR / acc["cookies_file"]
    shutil.copy2(str(src_path), str(dst))
    os.chmod(dst, 0o600)
    print(f"\n  已匯入 cookies 到：{acc['cookies_file']}")

def check_status():
    data = load_accounts()
    if not data["accounts"]:
        print("\n  沒有帳號")
        return

    print("\n檢查帳號 cookies 狀態...\n")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  需要安裝 playwright")
        return

    with sync_playwright() as p:
        for acc in data["accounts"]:
            cookies_path = DATA_DIR / acc["cookies_file"]
            active = " *" if acc["cookies_file"] == data.get("active") else ""
            if not cookies_path.exists():
                print(f"  {acc['name']}{active}: 尚未匯入 cookies")
                continue

            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            ctx = browser.new_context(
                storage_state=str(cookies_path),
                user_agent="Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
            )
            page = ctx.new_page()
            try:
                page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=15000)
                import time; time.sleep(3)
                if "login" in page.url.lower():
                    print(f"  {acc['name']}{active}: cookies 已過期")
                else:
                    body = page.inner_text("body")[:500]
                    if "目前無法" in body or "isn't available" in body:
                        print(f"  {acc['name']}{active}: 帳號可能受限")
                    else:
                        print(f"  {acc['name']}{active}: 有效")
            except Exception as e:
                print(f"  {acc['name']}{active}: 檢查失敗 ({e})")
            finally:
                browser.close()

def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        print("\n" + "=" * 40)
        print("  FB 帳號管理")
        print("=" * 40)
        list_accounts()
        print("  1. 新增帳號")
        print("  2. 切換使用帳號")
        print("  3. 匯入 cookies")
        print("  4. 檢查帳號狀態")
        print("  5. 刪除帳號")
        print("  0. 離開")

        try:
            choice = input("\n請選擇：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再見！")
            break

        if choice == "1":
            add_account()
        elif choice == "2":
            switch_account()
        elif choice == "3":
            import_cookies()
        elif choice == "4":
            check_status()
        elif choice == "5":
            delete_account()
        elif choice == "0":
            print("\n再見！")
            break
        else:
            print("無效選擇")

if __name__ == "__main__":
    main()
