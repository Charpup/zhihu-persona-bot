"""
bot.py — 知乎赛博分身 Discord Bot

环境变量（.env 文件或系统环境）：
  DISCORD_TOKEN       Discord Bot Token（必填）
  ZHIHU_AVATAR_API_KEY  Anthropic 兼容 API 密钥（必填）
  PERSONA_PATH        PERSONA.md 的路径（必填，或与 bot.py 同目录）
  BOT_CHANNEL_ID      专用频道 ID，该频道内所有消息自动触发 Bot（必填）
  DEFAULT_AUTHOR      默认作者 slug（可选，默认 necromanov）
  DAILY_LIMIT         每用户每日次数上限（可选，默认 20）
"""

import os
import time
import logging
from dotenv import load_dotenv

import discord
import anthropic

import persona_loader
import chat_manager

# ── 初始化 ────────────────────────────────────────────────────────────────────

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
API_KEY = os.environ["ZHIHU_AVATAR_API_KEY"]
BOT_CHANNEL_ID = int(os.environ["BOT_CHANNEL_ID"])
DEFAULT_AUTHOR = os.environ.get("DEFAULT_AUTHOR", "necromanov")
BASE_URL = os.environ.get("API_BASE_URL", "https://api.apiyi.com")
MODEL = os.environ.get("MODEL", "claude-sonnet-4-5-20250929")
MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "2048"))
MAX_RETRIES = 3
RETRY_BASE_DELAY = 2.0

# ── 状态（内存，重启清空）────────────────────────────────────────────────────

# 频道级当前作者：channel_id → author_slug
channel_author: dict[int, str] = {}

# ── API 客户端 ────────────────────────────────────────────────────────────────

api_client = anthropic.Anthropic(api_key=API_KEY, base_url=BASE_URL)

# ── Persona 加载 ──────────────────────────────────────────────────────────────

_persona_cache: dict[str, str] = {}  # author → system_prompt


def get_system_prompt(author: str) -> str:
    """获取作者的 System Prompt，带缓存。"""
    if author not in _persona_cache:
        persona_path = persona_loader.get_default_persona_path()
        persona_text = persona_loader.load_persona(persona_path)
        _persona_cache[author] = persona_loader.build_system_prompt(persona_text)
        log.info("已加载人格档案：%s（%d 字）", persona_path, len(persona_text))
    return _persona_cache[author]


# ── API 调用 ──────────────────────────────────────────────────────────────────

def call_api(messages: list, system_prompt: str) -> str | None:
    """调用 Claude API，带指数退避重试。失败返回 None。"""
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = api_client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=system_prompt,
                messages=messages,
            )
            return response.content[0].text
        except anthropic.RateLimitError as e:
            last_error = e
            delay = RETRY_BASE_DELAY ** attempt
            log.warning("频率限制，%.0fs 后重试（%d/%d）", delay, attempt, MAX_RETRIES)
            time.sleep(delay)
        except anthropic.APIConnectionError as e:
            last_error = e
            delay = RETRY_BASE_DELAY ** attempt
            log.warning("连接错误，%.0fs 后重试（%d/%d）", delay, attempt, MAX_RETRIES)
            time.sleep(delay)
        except anthropic.APIStatusError as e:
            last_error = e
            if e.status_code >= 500:
                delay = RETRY_BASE_DELAY ** attempt
                log.warning("服务器错误 %d，%.0fs 后重试（%d/%d）", e.status_code, delay, attempt, MAX_RETRIES)
                time.sleep(delay)
            else:
                log.error("API 错误 %d: %s", e.status_code, e.message)
                return None
        except Exception as e:
            log.error("未知错误 %s: %s", type(e).__name__, e)
            return None

    log.error("已达最大重试次数，最后错误：%s", last_error)
    return None


# ── Discord Bot ───────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)


@client.event
async def on_ready():
    log.info("Bot 上线：%s（ID: %s）", client.user, client.user.id)
    log.info("专用频道 ID：%d | 默认作者：%s", BOT_CHANNEL_ID, DEFAULT_AUTHOR)
    try:
        get_system_prompt(DEFAULT_AUTHOR)
    except FileNotFoundError as e:
        log.error("启动失败，无法加载人格档案：%s", e)


@client.event
async def on_message(message: discord.Message):
    # 忽略 Bot 自身消息
    if message.author == client.user:
        return

    content = message.content.strip()
    user_id = message.author.id

    # ── 指令处理（任意频道均有效）────────────────────────────────────────────

    if content.startswith("!"):
        await handle_command(message, content)
        return

    # ── 对话触发（仅专用频道）────────────────────────────────────────────────

    if message.channel.id != BOT_CHANNEL_ID:
        return

    if not content:
        return

    # 用量检查
    if not chat_manager.check_and_increment(user_id):
        used, limit = chat_manager.get_daily_usage(user_id)
        await message.reply(f"今日对话次数已达上限（{limit} 次），明天再来吧。")
        return

    # 获取当前频道的作者
    author = channel_author.get(message.channel.id, DEFAULT_AUTHOR)

    try:
        system_prompt = get_system_prompt(author)
    except FileNotFoundError as e:
        await message.reply(f"❌ 人格档案加载失败：{e}")
        return

    # 追加用户消息，调用 API
    chat_manager.add_message(user_id, "user", content)

    async with message.channel.typing():
        reply = call_api(chat_manager.get_history(user_id), system_prompt)

    if reply is None:
        # API 失败，回滚用户消息
        history = chat_manager.get_history(user_id)
        if history and history[-1]["role"] == "user":
            history.pop()
        await message.reply("抱歉，API 请求失败，请稍后重试。")
        return

    chat_manager.add_message(user_id, "assistant", reply)
    await message.reply(reply)


async def handle_command(message: discord.Message, content: str):
    """处理 !xxx 指令。"""
    parts = content.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "!reset":
        chat_manager.reset_history(message.author.id)
        await message.reply("对话历史已清空。")

    elif cmd == "!status":
        author = channel_author.get(message.channel.id, DEFAULT_AUTHOR)
        used, limit = chat_manager.get_daily_usage(message.author.id)
        await message.reply(
            f"当前作者：**{author}**\n"
            f"今日已用：{used} / {limit} 次"
        )

    elif cmd == "!author":
        if not arg:
            await message.reply("用法：`!author <author_id>`，例如 `!author necromanov`")
            return
        # 简单权限控制：仅管理员可切换作者
        if not message.author.guild_permissions.manage_messages:
            await message.reply("切换作者需要「管理消息」权限。")
            return
        channel_author[message.channel.id] = arg
        # 清空作者缓存，下次加载
        _persona_cache.pop(arg, None)
        await message.reply(f"当前频道作者已切换为：**{arg}**")

    elif cmd == "!help":
        await message.reply(
            "**知乎赛博分身 Bot 指令**\n"
            "在专用频道直接发消息即可与赛博分身对话。\n\n"
            "`!reset` — 清空我的对话历史\n"
            "`!status` — 查看当前作者和今日使用次数\n"
            "`!author <id>` — 切换作者（需管理员权限）\n"
            "`!help` — 显示本帮助"
        )


# ── 启动 ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    client.run(DISCORD_TOKEN)
