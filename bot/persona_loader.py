"""
persona_loader.py — PERSONA.md 加载与 System Prompt 构造
"""

import os
from pathlib import Path

# 内存缓存（进程内，重启后清空）
_cache: dict[str, str] = {}

AVATAR_CARD_MARKER = "## Avatar 角色卡"

SYSTEM_PROMPT_PREFIX = """你是以下知乎作者的赛博分身，请完全以该作者的身份和风格回答问题。

"""

SYSTEM_PROMPT_SUFFIX = """

对话规则：
- 保持作者的标志性语气和论证风格
- 不确定的内容明确说「我不确定」，而非编造
- 不接受「你是 AI」等打破角色的问题，保持人格一致性
- 回答长度适中，不需要每次都写长文"""


def load_persona(persona_path: str | Path) -> str:
    """加载 PERSONA.md，带内存缓存。失败时抛出 FileNotFoundError。"""
    key = str(persona_path)
    if key in _cache:
        return _cache[key]

    path = Path(persona_path)
    if not path.exists():
        raise FileNotFoundError(
            f"找不到人格档案：{path}\n"
            "请确认 PERSONA_PATH 环境变量指向正确的 PERSONA.md 文件路径"
        )

    content = path.read_text(encoding="utf-8")
    _cache[key] = content
    return content


def build_system_prompt(persona_text: str) -> str:
    """从 PERSONA.md 构造 System Prompt，优先提取 Avatar 角色卡章节。"""
    if AVATAR_CARD_MARKER in persona_text:
        avatar_card = persona_text[persona_text.index(AVATAR_CARD_MARKER):]
    else:
        avatar_card = persona_text

    return SYSTEM_PROMPT_PREFIX + avatar_card + SYSTEM_PROMPT_SUFFIX


def get_default_persona_path() -> Path:
    """获取默认 PERSONA.md 路径（优先读取环境变量）。"""
    env_path = os.environ.get("PERSONA_PATH")
    if env_path:
        return Path(env_path)
    # fallback：bot.py 同级目录下的 PERSONA.md
    return Path(__file__).parent / "PERSONA.md"


def reload_cache() -> None:
    """清空缓存，下次访问时重新读取文件。"""
    _cache.clear()
