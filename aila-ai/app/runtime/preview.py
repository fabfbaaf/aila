"""在任务里打开做出来的东西：每个任务一段自己的端口，加上从日志里找出能打开的网址和文件。

为什么要分端口：几个任务同时在各自的分支上起开发服务器，都用 5173、3000 就撞了，后起的那个要么起不来，
要么悄悄换个端口，你打开的其实是另一个任务的页面。所以新开的任务（艾拉自己做的项目任务）分到一段 10 个端口，
写进会话开头的环境说明（定下来就不改，前缀缓存不断），跑命令时也放进环境变量 PORT、AILA_PORT_FIRST、AILA_PORT_LAST。
分配记在 数据目录/ports.json，删任务时还回去；满了就收回最早分出去的那段。

能打开的东西全部由代码从日志里找，不用她自己说：
- 网址：命令输出（run_command、后台任务的输出）里出现过的本机地址（localhost、127.0.0.1、0.0.0.0、[::1]），
  同一个端口只留最近的一个；打开前看一眼这个端口现在有没有在听
- 文件：这个任务新建、改过的网页、图片、PDF、视频、Office 文档，还在工作目录里的
打开由桌面端做：它只把「第几个」交过来，地址、路径都由这里重新查（界面不能让它打开别的东西）。
"""

from __future__ import annotations

import json
import re
import socket
import threading
import time
from pathlib import Path
from typing import Any

FIRST_PORT = 41000
BLOCK = 10
BLOCKS = 200

LOCAL_URL = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::(\d{2,5}))?(?:/[^\s'\"<>`)\]}|]*)?", re.IGNORECASE)
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
URL_TOOLS = ("run_command", "job_output", "job_stop")
MAX_URLS = 8
MAX_FILES = 20

# 在预览窗口里打开的；Office 文档交给系统里的程序打开
VIEW = {".html": "page", ".htm": "page", ".svg": "image", ".png": "image", ".jpg": "image", ".jpeg": "image",
        ".gif": "image", ".webp": "image", ".pdf": "pdf", ".mp4": "video", ".webm": "video"}
OFFICE = {".pptx": "office", ".docx": "office", ".xlsx": "office"}
KINDS = {**VIEW, **OFFICE}


class PortBook:
    """哪个任务分到哪段端口（数据目录/ports.json）。多线程下也只给一段出去"""

    def __init__(self, path: Path, probe: bool = True) -> None:
        self.path = path
        self.probe = probe  # 测试里不去真的占端口
        self._lock = threading.Lock()

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {k: v for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("first"), int)}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, sid: str) -> tuple[int, int] | None:
        found = self._load().get(sid)
        return (found["first"], found["first"] + BLOCK - 1) if found else None

    def allocate(self, sid: str) -> tuple[int, int]:
        with self._lock:
            data = self._load()
            if sid in data:
                first = data[sid]["first"]
                return first, first + BLOCK - 1
            used = {v["first"] for v in data.values()}
            first = next((FIRST_PORT + i * BLOCK for i in range(BLOCKS)
                          if FIRST_PORT + i * BLOCK not in used and self._free(FIRST_PORT + i * BLOCK)), None)
            if first is None:  # 满了：收回最早分出去的那段
                oldest = min(data, key=lambda k: data[k].get("t", 0))
                first = data.pop(oldest)["first"]
            data[sid] = {"first": first, "t": time.time()}
            self._save(data)
            return first, first + BLOCK - 1

    def rename(self, old: str, new: str) -> None:
        """先用临时的键分好（会话编号还没定），建好会话以后换成会话编号"""
        with self._lock:
            data = self._load()
            if old in data:
                data[new] = data.pop(old)
                self._save(data)

    def release(self, sid: str) -> None:
        with self._lock:
            data = self._load()
            if data.pop(sid, None) is not None:
                self._save(data)

    def _free(self, port: int) -> bool:
        if not self.probe:
            return True
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                return False
        return True


def port_note(first: int, last: int) -> str:
    """写进会话开头环境说明的一段"""
    return (f"\n\n<端口>\n这个任务的端口：{first}～{last}（命令里的环境变量 PORT={first}、AILA_PORT_FIRST、AILA_PORT_LAST）。"
            f"起开发服务器、预览要占端口时用这一段，并在命令里明确写出端口（比如 vite --port {first}、"
            f"python -m http.server {first}），不要用 3000、5173、8000 这类常用端口，免得和别的任务撞。\n</端口>")


def port_env(first: int, last: int) -> dict[str, str]:
    return {"PORT": str(first), "AILA_PORT_FIRST": str(first), "AILA_PORT_LAST": str(last)}


def local_urls(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """命令输出里出现过的本机网址，新的在前；同一个端口只留最近的一个"""
    out: dict[str, dict[str, Any]] = {}
    for e in events:
        if e.get("type") != "tool" or e.get("name") not in URL_TOOLS:
            continue
        text = ANSI.sub("", str(e.get("content", "")))
        for m in LOCAL_URL.finditer(text):
            url = m.group(0).rstrip(".,;:'\"")
            url = re.sub(r"//0\.0\.0\.0", "//127.0.0.1", url, count=1, flags=re.IGNORECASE)
            port = int(m.group(1)) if m.group(1) else (443 if url.lower().startswith("https") else 80)
            if not 0 < port < 65536:
                continue
            out.pop(str(port), None)  # 挪到最后（最新）
            out[str(port)] = {"url": url, "port": port, "seq": e.get("seq")}
    return list(reversed(out.values()))[:MAX_URLS]


def listening(port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def made_files(events: list[dict[str, Any]], root: Path) -> list[dict[str, Any]]:
    """这个任务新建、改过的能打开的文件（还在工作目录里的），最近改的在前"""
    seen: dict[str, int | None] = {}
    for e in events:
        if (e.get("type") == "tool" and e.get("status") == "ok" and e.get("name") in ("edit_file", "write_file")
                and isinstance(e.get("file"), str)):
            seen.pop(e["file"], None)
            seen[e["file"]] = e.get("seq")
    base = root.resolve()
    out = []
    for rel in reversed(seen):
        kind = KINDS.get(Path(rel).suffix.lower())
        if not kind:
            continue
        path = (base / rel).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            continue
        out.append({"path": rel, "kind": kind})
        if len(out) >= MAX_FILES:
            break
    return out


def previews(events: list[dict[str, Any]], root: Path, ports: tuple[int, int] | None, check: bool = True) -> dict[str, Any]:
    urls = local_urls(events)
    for u in urls:
        u["live"] = listening(u["port"]) if check else None
        u["mine"] = bool(ports and ports[0] <= u["port"] <= ports[1])
    return {"urls": urls, "files": made_files(events, root),
            "ports": {"first": ports[0], "last": ports[1]} if ports else None}


def resolve(listing: dict[str, Any], root: Path, kind: str, index: int) -> dict[str, Any] | None:
    """桌面端点了第几个：重新查出来的真地址 / 真路径（越界、文件没了就是 None）"""
    items = listing.get("urls" if kind == "url" else "files", [])
    if not isinstance(index, int) or not 0 <= index < len(items):
        return None
    item = items[index]
    if kind == "url":
        return {"kind": "url", "url": item["url"]}
    path = (root.resolve() / item["path"]).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        return None
    return {"kind": item["kind"], "path": str(path)}
