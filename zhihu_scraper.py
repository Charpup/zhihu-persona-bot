"""
zhihu_scraper.py — 知乎作者文章批量抓取

功能：
  - 自动从 Chrome 浏览器获取 zhihu.com Cookie（需已登录）
  - 通过知乎 API 分页拉取指定作者的所有文章列表
  - 抓取每篇文章正文，保存为 Markdown 文件
  - 断点续传（已抓取的文章 ID 记录在 scraped_ids.txt）

用法：
    py zhihu_scraper.py --author YOUR_AUTHOR    # 指定目标作者（必填）
    py zhihu_scraper.py --author someone       # 指定其他作者
    py zhihu_scraper.py --no-auto-cookie       # 跳过自动获取 Cookie（用 cookies.txt）
    py zhihu_scraper.py --limit 50             # 最多抓 50 篇（测试用）

Cookie 来源（按优先级）：
    1. 自动从 Chrome 浏览器获取（推荐，需 Claude in Chrome MCP 或 JS 注入）
    2. 手动将浏览器 Cookie 字符串粘贴到 cookies.txt（一行）

环境变量：无（Cookie 从浏览器或文件读取）
"""

import os
import sys
import re
import json
import time
import random
import argparse
from pathlib import Path
from datetime import datetime

# Windows 控制台强制 UTF-8
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ─── 配置 ─────────────────────────────────────────────────────────────────────

BASE_DIR    = Path(__file__).parent
COOKIES_FILE = BASE_DIR / "cookies.txt"
SCRAPED_IDS  = BASE_DIR / "scraped_ids.txt"
FAILED_IDS   = BASE_DIR / "failed_ids.txt"

DEFAULT_AUTHOR = None  # 必须通过 --author 参数传入
ARTICLES_DIR   = BASE_DIR / "zhihu_articles"

API_LIST_URL   = "https://www.zhihu.com/api/v4/members/{author}/articles"
ARTICLE_URL    = "https://zhuanlan.zhihu.com/p/{article_id}"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.zhihu.com",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "x-api-version": "3.0.91",
    "x-app-version": "3.0.91",
}


# ─── Cookie 管理 ──────────────────────────────────────────────────────────────

def parse_cookie_string(cookie_str: str) -> dict:
    """将 'key=value; key2=value2' 格式的 Cookie 字符串解析为 dict"""
    cookies = {}
    for part in cookie_str.strip().split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


def load_cookies_from_file() -> dict | None:
    """从 cookies.txt 读取 Cookie"""
    if not COOKIES_FILE.exists():
        return None
    content = COOKIES_FILE.read_text(encoding="utf-8").strip()
    if not content:
        return None
    cookies = parse_cookie_string(content)
    print(f"[COOKIE] 从文件读取，共 {len(cookies)} 个字段")
    return cookies


def save_cookies_to_file(cookie_str: str):
    COOKIES_FILE.write_text(cookie_str, encoding="utf-8")
    print(f"[COOKIE] 已保存到 {COOKIES_FILE}")


def load_cookies(auto_cookie: bool = True) -> dict:
    """获取知乎 Cookie，优先从文件读取"""
    cookies = load_cookies_from_file()
    if cookies:
        return cookies

    print("[COOKIE] cookies.txt 不存在或为空")
    print("  请手动操作：")
    print("  1. 在 Chrome 中登录 zhihu.com")
    print("  2. 按 F12 → Network → 刷新 → 选任意请求")
    print("  3. 复制 Request Headers 中 'Cookie:' 的完整值")
    print(f"  4. 粘贴到 {COOKIES_FILE}")
    sys.exit(1)


# ─── 会话构建 ─────────────────────────────────────────────────────────────────

def build_session(cookies: dict):
    try:
        import requests
    except ImportError:
        print("[ERR] requests 未安装。运行: pip install requests")
        sys.exit(1)

    session = requests.Session()
    session.cookies.update(cookies)
    session.headers.update(HEADERS)
    return session


# ─── 断点续传 ─────────────────────────────────────────────────────────────────

def load_scraped_ids() -> set:
    if not SCRAPED_IDS.exists():
        return set()
    lines = SCRAPED_IDS.read_text(encoding="utf-8").strip().splitlines()
    return set(line.strip() for line in lines if line.strip())


def mark_scraped(article_id: str):
    with SCRAPED_IDS.open("a", encoding="utf-8") as f:
        f.write(f"{article_id}\n")


def mark_failed(article_id: str, reason: str):
    with FAILED_IDS.open("a", encoding="utf-8") as f:
        f.write(f"{article_id}\t{reason}\n")


# ─── 文章列表抓取 ────────────────────────────────────────────────────────────

def fetch_article_list(session, author: str) -> list[dict]:
    """分页获取作者所有文章的元数据列表"""
    articles = []
    offset   = 0
    limit    = 20

    print(f"[LIST] 开始获取 @{author} 的文章列表...")

    while True:
        url = API_LIST_URL.format(author=author)
        params = {
            "offset": offset,
            "limit": limit,
            "sort_by": "created",
        }

        try:
            resp = session.get(url, params=params, timeout=15)
        except Exception as e:
            print(f"[ERR] 请求文章列表失败: {e}")
            break

        if resp.status_code == 401 or resp.status_code == 403:
            print(f"[ERR] HTTP {resp.status_code}：Cookie 已失效，请重新获取")
            print("  删除 cookies.txt 后重新运行")
            sys.exit(1)

        if resp.status_code == 429:
            print("[WAIT] 限速 429，等待 30 秒后重试...")
            time.sleep(30)
            continue

        if resp.status_code != 200:
            print(f"[ERR] HTTP {resp.status_code}，停止")
            break

        try:
            data = resp.json()
        except Exception:
            print("[ERR] 响应不是合法 JSON，可能需要登录")
            break

        items = data.get("data", [])
        for item in items:
            articles.append({
                "id":      str(item.get("id", "")),
                "title":   item.get("title", "").strip(),
                "created": item.get("created", 0),
                "excerpt": item.get("excerpt", ""),
            })

        paging   = data.get("paging", {})
        is_end   = paging.get("is_end", True)
        totals   = paging.get("totals", len(articles))

        print(f"  已获取 {len(articles)}/{totals} 篇...", end="\r", flush=True)

        if is_end or not items:
            break

        offset += limit
        time.sleep(random.uniform(1, 2))

    print(f"\n[LIST] 共找到 {len(articles)} 篇文章")
    return articles


# ─── 正文抓取 ────────────────────────────────────────────────────────────────

def html_to_text(html: str) -> str:
    """将 HTML 转为纯文本（优先用 BeautifulSoup，降级到 re）"""
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        # 保留段落换行
        for tag in soup.find_all(["p", "h1", "h2", "h3", "h4", "li", "blockquote"]):
            tag.insert_before("\n")
            tag.insert_after("\n")
        text = soup.get_text(separator="")
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text
    except ImportError:
        # 降级：简单去除 HTML 标签
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text).strip()
        return text


def fetch_article_content(session, article_id: str, title: str) -> str | None:
    """
    获取单篇文章正文。
    策略1：解析页面内嵌 JSON（js-initialData）中的 content 字段
    策略2：BeautifulSoup 提取 .RichText 容器
    """
    url = ARTICLE_URL.format(article_id=article_id)

    for attempt in range(3):
        try:
            resp = session.get(url, timeout=20)
            break
        except Exception as e:
            if attempt == 2:
                print(f"\n[ERR] 文章 {article_id} 请求超时: {e}")
                return None
            time.sleep(2 ** (attempt + 1))
    else:
        return None

    if resp.status_code == 401 or resp.status_code == 403:
        print(f"\n[ERR] HTTP {resp.status_code}：Cookie 已失效")
        sys.exit(1)

    if resp.status_code != 200:
        print(f"\n[WARN] 文章 {article_id} HTTP {resp.status_code}，跳过")
        return None

    html_source = resp.text

    # 策略1：提取 js-initialData JSON
    match = re.search(r'<script id="js-initialData" type="text/json">(.+?)</script>', html_source, re.DOTALL)
    if match:
        try:
            init_data = json.loads(match.group(1))
            # 路径：initialState.entities.articles.{id}.content
            entities  = init_data.get("initialState", {}).get("entities", {})
            art_data  = entities.get("articles", {}).get(article_id, {})
            content   = art_data.get("content", "")
            if content:
                return html_to_text(content)
        except Exception:
            pass

    # 策略2：BeautifulSoup 提取 .RichText
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_source, "html.parser")
        rich = soup.find(class_="RichText")
        if rich:
            return html_to_text(str(rich))
    except ImportError:
        pass

    print(f"\n[WARN] 文章 {article_id}「{title}」正文提取失败")
    return None


# ─── 文件保存 ────────────────────────────────────────────────────────────────

def slugify(s: str, maxlen: int = 40) -> str:
    """将标题转为安全文件名"""
    s = re.sub(r'[\\/:*?"<>|]', "", s)
    s = re.sub(r"\s+", "_", s.strip())
    return s[:maxlen]


def save_article(author: str, article: dict, content: str):
    """将文章保存为 Markdown 文件"""
    out_dir = ARTICLES_DIR / author
    out_dir.mkdir(parents=True, exist_ok=True)

    ts    = article.get("created", 0)
    date  = datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else "unknown"
    aid   = article["id"]
    slug  = slugify(article["title"])

    filename = f"{date}_{aid}_{slug}.md"
    filepath = out_dir / filename

    body = f"""---
title: "{article['title']}"
url: "https://zhuanlan.zhihu.com/p/{aid}"
date: "{date}"
article_id: "{aid}"
author: "{author}"
---

{content}
"""

    filepath.write_text(body, encoding="utf-8")
    return filepath


# ─── 主流程 ──────────────────────────────────────────────────────────────────

def scrape(author: str, limit: int | None, auto_cookie: bool):
    cookies = load_cookies(auto_cookie)
    session = build_session(cookies)

    # 验证 Cookie 有效性（通过获取用户信息）
    print("[CHECK] 验证 Cookie...")
    try:
        test = session.get(
            f"https://www.zhihu.com/api/v4/members/{author}",
            params={"include": "follower_count"},
            timeout=10
        )
        if test.status_code == 401:
            print("[ERR] Cookie 已失效，请重新获取")
            sys.exit(1)
        info = test.json()
        name = info.get("name", author)
        print(f"[CHECK] Cookie 有效 ✓  作者：{name}")
    except Exception as e:
        print(f"[WARN] 验证跳过: {e}")

    # 获取文章列表
    articles = fetch_article_list(session, author)
    if limit:
        articles = articles[:limit]

    # 断点续传
    scraped = load_scraped_ids()
    todo    = [a for a in articles if a["id"] not in scraped]
    print(f"[RESUME] 已完成 {len(scraped)} 篇，待抓取 {len(todo)} 篇")

    if not todo:
        print("[DONE] 所有文章已抓取完毕")
        return

    # 逐篇抓取
    success = 0
    for i, article in enumerate(todo):
        aid   = article["id"]
        title = article["title"]

        print(f"[{i+1}/{len(todo)}] {title[:30]}...", end=" ", flush=True)

        content = fetch_article_content(session, aid, title)

        if content:
            fpath = save_article(author, article, content)
            mark_scraped(aid)
            success += 1
            print(f"✓ ({len(content)} 字)")
        else:
            mark_failed(aid, "content_empty")
            print("✗ 跳过")

        # 节流：每篇间隔
        sleep_t = random.uniform(2, 4)
        # 每 10 篇额外休息
        if (i + 1) % 10 == 0:
            sleep_t += random.uniform(5, 10)
            print(f"  [PAUSE] 休息一下...")
        time.sleep(sleep_t)

    print(f"\n[DONE] 完成！成功 {success} 篇，失败 {len(todo) - success} 篇")
    print(f"  文章保存在: {ARTICLES_DIR / author}")


# ─── 入口 ────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="知乎作者文章批量抓取")
    parser.add_argument("--author", default=DEFAULT_AUTHOR, help="知乎用户名（URL slug）")
    parser.add_argument("--limit",  type=int, default=None, help="最多抓取篇数（测试用）")
    parser.add_argument("--no-auto-cookie", action="store_true", help="跳过自动获取 Cookie")
    args = parser.parse_args()

    scrape(
        author=args.author,
        limit=args.limit,
        auto_cookie=not args.no_auto_cookie,
    )


if __name__ == "__main__":
    main()
