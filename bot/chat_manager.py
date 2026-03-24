"""
chat_manager.py — 每用户对话上下文管理 + 用量限制
"""

import os
from collections import defaultdict
from datetime import date

# 每用户保留最近 N 轮对话（user + assistant 各算一条）
MAX_HISTORY_TURNS = int(os.environ.get("MAX_HISTORY", "20"))

# 每用户每日最大对话次数
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "20"))

# 每用户的对话历史：user_id → [{"role": "user/assistant", "content": "..."}]
_conversations: dict[int, list] = defaultdict(list)

# 每用户每日计数：(user_id, date) → count
_daily_counts: dict[tuple, int] = defaultdict(int)


def get_history(user_id: int) -> list:
    """获取用户的对话历史（只读引用）。"""
    return _conversations[user_id]


def add_message(user_id: int, role: str, content: str) -> None:
    """追加一条消息，并自动截断超出限制的历史。"""
    _conversations[user_id].append({"role": role, "content": content})
    _trim_history(user_id)


def reset_history(user_id: int) -> None:
    """清空用户的对话历史（保留用量计数）。"""
    _conversations[user_id] = []


def check_and_increment(user_id: int) -> bool:
    """
    检查用户今日是否还有配额。
    返回 True 表示允许继续（已计数），False 表示已达上限。
    """
    key = (user_id, date.today())
    if _daily_counts[key] >= DAILY_LIMIT:
        return False
    _daily_counts[key] += 1
    return True


def get_daily_usage(user_id: int) -> tuple[int, int]:
    """返回 (已用次数, 每日上限) 元组。"""
    key = (user_id, date.today())
    return _daily_counts[key], DAILY_LIMIT


def _trim_history(user_id: int) -> None:
    """超出 MAX_HISTORY_TURNS 轮时，删除最早的消息对。"""
    msgs = _conversations[user_id]
    max_msgs = MAX_HISTORY_TURNS * 2  # 每轮 user + assistant
    if len(msgs) > max_msgs:
        _conversations[user_id] = msgs[-max_msgs:]
