"""
step3_distill.py — 知乎作者人格蒸馏

功能：
  - Phase A：逐篇分析抓取好的知乎文章，提取思维特征（Haiku，快速便宜）
  - Phase B：综合所有 Phase A 结果，生成完整人格档案 PERSONA.md（Sonnet，深度推理）
  - 断点续传：Phase A 进度保存在 persona_progress.json

用法：
    python step3_distill.py --author YOUR_AUTHOR        # 运行完整流程
    python step3_distill.py --author YOUR_AUTHOR --phase-a-only  # 只运行 Phase A
    python step3_distill.py --author YOUR_AUTHOR --phase-b-only  # 只运行 Phase B
    python step3_distill.py --author YOUR_AUTHOR --status        # 显示当前进度

环境变量：
    ZHIHU_AVATAR_API_KEY  — Anthropic 兼容 API 密钥（必须）
    API_BASE_URL          — API 服务地址（可选，默认使用官方 Anthropic API）
"""

import os
import sys
import re
import json
import time
import argparse
import itertools
import threading
from pathlib import Path

# Windows 控制台强制 UTF-8
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


# ─── 配置 ─────────────────────────────────────────────────────────────────────

BASE_DIR        = Path(__file__).parent

MODEL_PHASE_A   = "claude-haiku-4-5-20251001"
MODEL_PHASE_B   = "claude-sonnet-4-5-20250929"
# API_BASE_URL 从环境变量读取；留空则使用官方 Anthropic API
BASE_URL        = os.environ.get("API_BASE_URL", None)

PROGRESS_FILE   = BASE_DIR / "persona_progress.json"

PHASE_A_DELAY   = 1.5       # 秒，Phase A 调用间隔（避免限速）
MAX_CONTENT_LEN = 6000      # Phase A 每篇最大字符数
PHASE_B_MAX_LEN = 100000    # Phase B 输入总字符上限
MAX_RETRIES     = 3         # API 调用最大重试次数


# ─── API 客户端 ───────────────────────────────────────────────────────────────

def get_client():
    """初始化 Anthropic 客户端，检查 API Key"""
    api_key = os.environ.get("ZHIHU_AVATAR_API_KEY")
    if not api_key:
        print("[ERR] 环境变量 ZHIHU_AVATAR_API_KEY 未设置")
        print("  请执行: export ZHIHU_AVATAR_API_KEY=your_key")
        sys.exit(1)

    try:
        import anthropic
    except ImportError:
        print("[ERR] anthropic 包未安装。运行: pip install anthropic")
        sys.exit(1)

    kwargs = {"api_key": api_key}
    if BASE_URL:
        kwargs["base_url"] = BASE_URL

    return anthropic.Anthropic(**kwargs)


def call_with_retry(client, model: str, prompt: str, max_tokens: int = 1024) -> str:
    """
    调用 API，失败时指数退避重试（限速 / 连接错误）。
    返回响应文本内容。
    """
    import anthropic

    for attempt in range(MAX_RETRIES):
        try:
            message = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
            return message.content[0].text

        except anthropic.RateLimitError as e:
            wait = 2 ** (attempt + 2)   # 4s, 8s, 16s
            print(f"\n[WAIT] 限速 429，{wait}s 后重试（{attempt + 1}/{MAX_RETRIES}）...")
            time.sleep(wait)

        except Exception as e:
            err_str = str(e).lower()
            is_conn = any(k in err_str for k in ("connection", "connect", "timeout", "network"))
            if is_conn:
                wait = 2 ** (attempt + 1)   # 2s, 4s, 8s
                print(f"\n[WAIT] 连接错误，{wait}s 后重试（{attempt + 1}/{MAX_RETRIES}）: {e}")
                time.sleep(wait)
            else:
                raise

    raise RuntimeError(f"API 调用失败，已重试 {MAX_RETRIES} 次")


# ─── 文章解析 ─────────────────────────────────────────────────────────────────

def parse_article(filepath: Path) -> dict | None:
    """
    解析 Markdown 文件，返回:
      { article_id, title, date, content }
    若文件格式不合法则返回 None。
    """
    try:
        text = filepath.read_text(encoding="utf-8")
    except Exception as e:
        print(f"[WARN] 读取失败 {filepath.name}: {e}")
        return None

    # YAML frontmatter：第一行 --- 到第二行 ---
    if not text.startswith("---"):
        return None

    parts = text.split("---", 2)
    if len(parts) < 3:
        return None

    frontmatter_raw = parts[1]
    body = parts[2].strip()

    # 逐行解析 frontmatter（简单 key: "value" 格式）
    meta = {}
    for line in frontmatter_raw.splitlines():
        m = re.match(r'^(\w+):\s*"?([^"]*)"?$', line.strip())
        if m:
            meta[m.group(1)] = m.group(2)

    article_id = meta.get("article_id", "").strip()
    title      = meta.get("title", filepath.stem).strip()
    date       = meta.get("date", "unknown").strip()

    if not article_id:
        # 从文件名提取（格式：YYYY-MM-DD_{id}_slug.md）
        parts_name = filepath.stem.split("_")
        if len(parts_name) >= 2:
            article_id = parts_name[1]

    if not article_id:
        return None

    return {
        "article_id": article_id,
        "title":      title,
        "date":       date,
        "content":    body,
    }


# ─── 进度管理 ─────────────────────────────────────────────────────────────────

def load_progress() -> dict:
    """加载 persona_progress.json，返回 {article_id: json_string}"""
    if not PROGRESS_FILE.exists():
        return {}
    try:
        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_progress(progress: dict):
    """将进度写入 persona_progress.json"""
    PROGRESS_FILE.write_text(
        json.dumps(progress, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


# ─── Phase A：逐篇分析 ────────────────────────────────────────────────────────

PHASE_A_PROMPT = """\
你是一名人格分析师，正在研究一位知识博主的思维模式。
请分析以下知乎文章，提取作者的思维特征。

文章标题：{title}
发布日期：{date}

文章内容：
{content}

请以 JSON 格式输出（不要有任何其他文字）：
{{
  "core_argument": "核心论点，1-2句话",
  "reasoning_style": "论证风格（列举/归纳/反驳/类比/实例等）",
  "signature_quotes": ["原文摘录1", "原文摘录2"],
  "values": "隐含价值观（重视什么/鄙视什么）",
  "domain_tags": ["领域标签1", "领域标签2"],
  "tone": "语气特征（犀利/温和/讽刺/严肃等）"
}}\
"""


def run_phase_a(client, articles_dir: Path) -> dict:
    """
    对 articles_dir 下所有 .md 文件运行 Phase A 分析。
    返回最终进度 dict。
    """
    md_files = sorted(articles_dir.glob("*.md"))
    if not md_files:
        print(f"[ERR] 未找到文章文件：{articles_dir}")
        print("  请先运行 step2_import.py 导入文章")
        sys.exit(1)

    progress = load_progress()
    total    = len(md_files)
    done     = sum(1 for f in md_files if _get_article_id(f) in progress)

    print(f"\n[Phase A] 共 {total} 篇文章，已完成 {done} 篇，待处理 {total - done} 篇")

    new_count = 0
    for idx, filepath in enumerate(md_files):
        article = parse_article(filepath)
        if article is None:
            print(f"  [SKIP] {filepath.name}（解析失败）")
            continue

        aid = article["article_id"]

        # 断点续传：已处理则跳过
        if aid in progress:
            continue

        title_short = article["title"][:35]
        print(f"  [{done + new_count + 1}/{total}] {title_short}...", end=" ", flush=True)

        content_truncated = article["content"][:MAX_CONTENT_LEN]
        prompt = PHASE_A_PROMPT.format(
            title=article["title"],
            date=article["date"],
            content=content_truncated,
        )

        try:
            raw = call_with_retry(client, MODEL_PHASE_A, prompt, max_tokens=512)
        except Exception as e:
            print(f"✗ API 错误: {e}")
            continue

        # 解析 JSON
        try:
            # 提取第一个 { ... } 块（防止模型输出前缀文字）
            json_match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not json_match:
                raise ValueError("响应中未找到 JSON")
            parsed = json.loads(json_match.group())
            result_str = json.dumps(parsed, ensure_ascii=False)
            print("✓")
        except Exception as e:
            print(f"⚠ JSON 解析失败，保存原始文本: {e}")
            result_str = raw  # 保存原始文本，不中断流程

        # 在 progress 中以 article_id 为 key 存储结果，同时保留 title/date 供 Phase B
        progress[aid] = json.dumps({
            "title":  article["title"],
            "date":   article["date"],
            "result": result_str,
        }, ensure_ascii=False)

        save_progress(progress)
        new_count += 1

        # 节流
        time.sleep(PHASE_A_DELAY)

    total_done = sum(1 for f in md_files if _get_article_id(f) in progress)
    print(f"\n[Phase A] 完成：{total_done}/{total} 篇已分析")
    return progress


def _get_article_id(filepath: Path) -> str:
    """从文件名快速提取 article_id（不完整解析 frontmatter）"""
    parts = filepath.stem.split("_")
    if len(parts) >= 2:
        return parts[1]
    return ""


# ─── Phase B：综合生成 PERSONA.md ────────────────────────────────────────────

PHASE_B_PROMPT = """\
你是一名文化人类学家，正在为一位知识博主撰写完整的「思维指纹档案」，以便让 AI 能精确模拟其思维方式和对话风格。

以下是对该博主共 {N} 篇文章的逐篇分析摘要：

{all_phase_a_text}

请生成一份完整的人格档案，严格按照以下 Markdown 格式输出：

# 作者思维指纹档案

## 核心世界观
（3-5条，作者对世界最根本的信念和判断）

## 标志性思维框架
（3-5个，作者反复使用的分析视角或思考模式，举原文例子）

## 写作风格
- 语气特征：
- 常用句式：
- 词汇偏好：
- 修辞手法：

## 常用论证套路
（列举3-5种，每种附简短说明）

## 高频关注领域
（按出现频次排序，附每个领域的典型观点）

## 标志性金句
（精选10条最能代表其思想的原文引用，加引号）

## 避雷点（逆鳞）
（作者明确反对、不屑或特别敏感的观点/做法）

## Avatar 角色卡（供 AI 扮演使用）
我是XXX，我相信...（用第一人称，200字以内，浓缩作者的核心人格、口头禅、思维习惯）\
"""


class Spinner:
    """控制台旋转动画（同步线程版）"""

    def __init__(self, message: str = "处理中"):
        self.message = message
        self._stop  = threading.Event()
        self._thread = threading.Thread(target=self._spin, daemon=True)

    def _spin(self):
        frames = itertools.cycle(["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"])
        while not self._stop.is_set():
            print(f"\r  {next(frames)} {self.message}", end="", flush=True)
            time.sleep(0.1)

    def start(self):
        self._thread.start()

    def stop(self, final_msg: str = ""):
        self._stop.set()
        self._thread.join()
        print(f"\r  {final_msg}{'  ' * 10}")   # 用空格覆盖旋转帧


def build_phase_b_input(progress: dict) -> tuple[str, int]:
    """
    从 progress dict 构建 Phase B 的输入文本。
    如果总长超过 PHASE_B_MAX_LEN，按比例截断每条。
    返回 (拼接文本, 文章数量)
    """
    entries = []
    for aid, raw_val in progress.items():
        try:
            wrapper = json.loads(raw_val)
            title   = wrapper.get("title", aid)
            date    = wrapper.get("date", "unknown")
            result  = wrapper.get("result", raw_val)
        except Exception:
            title, date, result = aid, "unknown", raw_val

        entries.append((title, date, result))

    n = len(entries)
    if n == 0:
        return "", 0

    # 先估算总长度
    raw_parts   = [f"【{title}】（{date}）\n{result}" for title, date, result in entries]
    total_chars = sum(len(p) for p in raw_parts)

    if total_chars <= PHASE_B_MAX_LEN:
        return "\n\n---\n\n".join(raw_parts), n

    # 超限：等比例截断每条
    per_entry_limit = PHASE_B_MAX_LEN // n
    truncated = []
    for title, date, result in entries:
        part = f"【{title}】（{date}）\n{result}"
        if len(part) > per_entry_limit:
            part = part[:per_entry_limit] + "…（已截断）"
        truncated.append(part)

    print(f"  [INFO] 总输入超过 {PHASE_B_MAX_LEN} 字符，已按比例截断（每条限 {per_entry_limit} 字符）")
    return "\n\n---\n\n".join(truncated), n


def run_phase_b(client, progress: dict, author: str):
    """综合 Phase A 结果，调用 Sonnet 生成 PERSONA.md"""

    if not progress:
        print("[ERR] Phase A 结果为空，请先运行 Phase A")
        sys.exit(1)

    all_text, n = build_phase_b_input(progress)
    if n == 0:
        print("[ERR] 无有效 Phase A 条目")
        sys.exit(1)

    output_file = BASE_DIR / "PERSONA.md"
    print(f"\n[Phase B] 正在综合 {n} 篇文章分析，调用 {MODEL_PHASE_B}...")

    prompt = PHASE_B_PROMPT.format(N=n, all_phase_a_text=all_text)

    spinner = Spinner(f"正在生成 @{author} 的人格档案")
    spinner.start()

    try:
        result = call_with_retry(client, MODEL_PHASE_B, prompt, max_tokens=8192)
        spinner.stop("综合完成 ✓")
    except Exception as e:
        spinner.stop(f"失败: {e}")
        raise

    # 写入输出文件
    header = (
        f"<!-- 由 step3_distill.py 自动生成 | "
        f"作者: {author} | 分析文章: {n} 篇 -->\n\n"
    )
    output_file.write_text(header + result, encoding="utf-8")

    print(f"\n[Phase B] PERSONA.md 已生成")
    print(f"  路径: {output_file}")
    print(f"  分析文章数: {n} 篇")
    print(f"\n下一步: 配置 bot/.env，启动 Discord Bot")


# ─── 状态显示 ─────────────────────────────────────────────────────────────────

def show_status(articles_dir: Path):
    """显示当前 Phase A 进度"""
    md_files = sorted(articles_dir.glob("*.md"))
    progress = load_progress()

    total     = len(md_files)
    completed = 0
    pending   = 0

    for f in md_files:
        aid = _get_article_id(f)
        if aid and aid in progress:
            completed += 1
        else:
            pending += 1

    print(f"\n[状态] 目录: {articles_dir}")
    print(f"  文章总数:   {total} 篇")
    print(f"  Phase A 已完成: {completed} 篇")
    print(f"  Phase A 待处理: {pending} 篇")

    output_file = BASE_DIR / "PERSONA.md"
    if PROGRESS_FILE.exists():
        size = PROGRESS_FILE.stat().st_size
        print(f"  进度文件: {PROGRESS_FILE.name} ({size // 1024} KB)")
    else:
        print(f"  进度文件: 不存在（尚未运行 Phase A）")

    if output_file.exists():
        size = output_file.stat().st_size
        print(f"  PERSONA.md: 存在 ({size // 1024} KB)")
    else:
        print(f"  PERSONA.md: 不存在（尚未运行 Phase B）")

    if total > 0:
        pct = completed / total * 100
        bar_len = 30
        filled  = int(bar_len * completed / total)
        bar     = "█" * filled + "░" * (bar_len - filled)
        print(f"\n  进度: [{bar}] {pct:.0f}%")


# ─── 主流程 ──────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="知乎作者人格蒸馏 — Phase A（逐篇分析）+ Phase B（综合生成）"
    )
    parser.add_argument("--author",       required=True,          help="作者目录名（即知乎用户名 slug）")
    parser.add_argument("--phase-a-only", action="store_true",    help="只运行 Phase A")
    parser.add_argument("--phase-b-only", action="store_true",    help="只运行 Phase B（使用已有 Phase A 结果）")
    parser.add_argument("--status",       action="store_true",    help="显示当前进度")
    args = parser.parse_args()

    articles_dir = BASE_DIR / "zhihu_articles" / args.author

    if not articles_dir.exists():
        print(f"[ERR] 作者目录不存在: {articles_dir}")
        print(f"  请先运行: python step2_import.py --author {args.author}")
        sys.exit(1)

    # ── 只显示状态 ──
    if args.status:
        show_status(articles_dir)
        return

    client = get_client()

    # ── Phase B only ──
    if args.phase_b_only:
        progress = load_progress()
        if not progress:
            print("[ERR] persona_progress.json 不存在或为空，请先运行 Phase A")
            sys.exit(1)
        run_phase_b(client, progress, args.author)
        print(f"\n[DONE] PERSONA.md 已生成，共 {len(progress)} 篇文章")
        return

    # ── Phase A only 或完整流程 ──
    progress = run_phase_a(client, articles_dir)

    if args.phase_a_only:
        print(f"\n[DONE] Phase A 完成，共处理 {len(progress)} 篇文章")
        print(f"  结果保存在: {PROGRESS_FILE}")
        return

    # ── 完整流程：Phase A + Phase B ──
    run_phase_b(client, progress, args.author)
    print(f"\n[DONE] PERSONA.md 已生成，共 {len(progress)} 篇文章")


# ─── 入口 ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    main()
