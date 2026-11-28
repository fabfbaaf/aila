"""Gemini 派工的本机数据边界，任务仍走艾拉原有的运行时和权限。"""

import re
from urllib.parse import urlsplit

from .runtime.runner import Runtime
from .runtime.session import Session

_CHAT_PATH = re.compile(r"/(?:u/[0-9]{1,3}/)?app/[A-Za-z0-9_-]{6,128}/?")


def conversation_url(value: str) -> str:
    url = urlsplit(value.strip())
    if url.scheme != "https" or url.netloc != "gemini.google.com" or not _CHAT_PATH.fullmatch(url.path):
        raise ValueError("要填 Gemini 原对话的地址，从浏览器地址栏复制。")
    return f"https://gemini.google.com{url.path.rstrip('/')}"


def status(runtime: Runtime, session: Session) -> dict:
    """只把派工状态给 Gemini，项目文件和完整日志在本机任务页看。"""
    running = runtime.running(session.id)
    waiting = session.waiting()
    if waiting == "confirm" and not running:
        waiting = None  # 上次关机前的确认已经失效
    outcome = next((e.get("reason") for e in reversed(session.events) if e["type"] == "turn_end"), None)
    return {"task_id": session.id, "running": running, "waiting": waiting, "outcome": outcome}
