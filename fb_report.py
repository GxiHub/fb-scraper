"""
查看爬取結果
"""
import sqlite3, json
from datetime import datetime

DB_PATH = "/home/pi53/fb_scraper/data/posts.db"

conn = sqlite3.connect(DB_PATH)
rows = conn.execute("""
    SELECT author, content, post_url, comments, scraped_at
    FROM posts
    ORDER BY scraped_at DESC
    LIMIT 20
""").fetchall()
conn.close()

print(f"\n=== 美髮相關貼文（共 {len(rows)} 筆）===\n")
for i, (author, content, url, comments_json, scraped_at) in enumerate(rows, 1):
    comments = json.loads(comments_json) if comments_json else []
    print(f"[{i}] {author}  ({scraped_at[:16]})")
    print(f"    {content[:150].strip().replace(chr(10), ' ')}")
    if comments:
        print(f"    💬 留言：{comments[0][:80]}")
    if url:
        print(f"    🔗 {url[:80]}")
    print()
