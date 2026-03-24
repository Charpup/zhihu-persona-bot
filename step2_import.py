"""
step2_import.py — 将浏览器抓取的 JSON 导入为 Markdown 文件

功能：
  - 读取 step1_scrape.js 生成的 {author}_articles.json
  - 将 HTML 正文转为纯文本
  - 保存为 YYYY-MM-DD_{id}_{title}.md，供 step3_distill.py 使用

用法：
    python step2_import.py --author YOUR_AUTHOR --file YOUR_AUTHOR_articles.json
    python step2_import.py --author someone --file someone_articles.json
    python step2_import.py --author someone --status    # 只查看统计，不导入
"""

import sys
import json
import argparse
from pathlib import Path

# Windows 控制台强制 UTF-8
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 复用 zhihu_scraper.py 中已实现的工具函数
sys.path.insert(0, str(Path(__file__).parent))
from zhihu_scraper import html_to_text, save_article

# ─── 配置 ─────────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent


# ─── 状态查看 ─────────────────────────────────────────────────────────────────

def show_status(json_path: Path, author: str):
    if not json_path.exists():
        print(f"[状态] JSON 文件不存在: {json_path}")
        print("  请先运行浏览器端 step1_scrape.js 脚本下载数据")
        return

    data = json.loads(json_path.read_text(encoding="utf-8"))
    with_content = [a for a in data if a.get("content")]
    empty        = [a for a in data if not a.get("content")]

    out_dir = BASE_DIR / "zhihu_articles" / author
    existing = list(out_dir.glob("*.md")) if out_dir.exists() else []

    print(f"[状态] JSON: {json_path.name}")
    print(f"  总计文章:   {len(data)} 篇")
    print(f"  有正文:     {len(with_content)} 篇")
    print(f"  无正文:     {len(empty)} 篇")
    print(f"  已导入 .md: {len(existing)} 篇  ({out_dir})")

    if empty:
        print(f"\n  无正文文章（将被跳过）：")
        for a in empty[:5]:
            print(f"    - {a.get('title', '?')[:50]}")
        if len(empty) > 5:
            print(f"    ... 共 {len(empty)} 篇")


# ─── 主导入流程 ───────────────────────────────────────────────────────────────

def run_import(json_path: Path, author: str):
    if not json_path.exists():
        print(f"[ERR] 文件不存在: {json_path}")
        print(f"  请将浏览器下载的 JSON 文件放到: {BASE_DIR}")
        sys.exit(1)

    print(f"[IMPORT] 读取 {json_path.name}...")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    print(f"  共 {len(data)} 篇文章")

    ok = skip = fail = 0

    for i, art in enumerate(data):
        title        = art.get("title", "?")[:35]
        content_html = art.get("content", "")

        if not content_html:
            print(f"  [{i+1:03d}] SKIP  {title} — 无正文")
            skip += 1
            continue

        try:
            content_text = html_to_text(content_html)
            fpath        = save_article(author, art, content_text)
            ok += 1
            # 只在内容极短时警告
            if len(content_text) < 100:
                print(f"  [{i+1:03d}] WARN  {title} — 正文极短 ({len(content_text)} 字)")
        except Exception as e:
            print(f"  [{i+1:03d}] ERR   {art.get('id', '?')}: {e}")
            fail += 1

    out_dir = BASE_DIR / "zhihu_articles" / author
    print(f"\n[DONE] 导入完成")
    print(f"  成功: {ok} 篇")
    print(f"  跳过: {skip} 篇（无正文）")
    print(f"  失败: {fail} 篇")
    print(f"  输出: {out_dir}")
    print(f"\n下一步: python step3_distill.py --author {author}")


# ─── 入口 ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="将浏览器抓取的知乎文章 JSON 导入为 Markdown")
    parser.add_argument("--author", required=True, help="作者目录名（即知乎用户名 slug）")
    parser.add_argument("--file",   default=None,  help="JSON 文件路径（默认: {author}_articles.json）")
    parser.add_argument("--status", action="store_true", help="只查看统计，不执行导入")
    args = parser.parse_args()

    default_json = f"{args.author}_articles.json"
    file_arg = args.file or default_json
    json_path = Path(file_arg) if Path(file_arg).is_absolute() else BASE_DIR / file_arg

    if args.status:
        show_status(json_path, args.author)
    else:
        run_import(json_path, args.author)


if __name__ == "__main__":
    main()
