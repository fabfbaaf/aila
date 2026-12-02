"""记忆笔记：整理成几篇、以前的前后放一起、敏感和过期的不进、整篇换掉不追加、查得到"""

import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app import deps
from app.knowledge import KnowledgeBase
from app.main import app
from app.memory.notes import NOTES_SCOPE, build_notes, rebuild, search_notes
from app.memory.recall import Memory, MemoryVersion
from app.memory.store import Entry

NOW = datetime(2026, 12, 2, 10, 0).astimezone()
MEMS = [
    Memory("p1", "用户叫林舟", "profile", updated_at=NOW - timedelta(days=100)),
    Memory("p5", "用户在学 Rust", "profile", updated_at=NOW - timedelta(days=30),
           history=(MemoryVersion("用户在学 Go", "profile", None, NOW - timedelta(days=150), NOW - timedelta(days=30)),)),
    Memory("f1", "用户不吃香菜", "preference"),
    Memory("e1", "用户明天下午三点有一场面试", "event", expires_at=NOW + timedelta(days=1)),
    Memory("e3", "用户上周去体检", "event", expires_at=NOW - timedelta(days=6)),
    Memory("x1", "用户在准备考研", "other", archived_at=NOW - timedelta(days=40)),
    Memory("s1", "用户的银行卡号 6222021234567890123", "other"),
]
T = time.mktime(NOW.timetuple())
EPISODES = [
    Entry("a", "episode", "", "用户说登录接口偶尔报 502，改了 nginx 超时", {"source": "chat"}, T - 5 * 86400),
    Entry("b", "episode", "C:/code/tea-shop", "在 tea-shop 里加了优惠券功能：改了 coupon.py", {"source": "task"}, T - 3 * 86400),
]


def test_notes_put_the_past_next_to_the_present_and_leave_out_what_should_not_be_there() -> None:
    notes = build_notes(MEMS, EPISODES, NOW)
    assert set(notes) == {"关于你", "一起做过的事 · 2026 年 11 月", "项目笔记 · tea-shop"}
    about = notes["关于你"]
    assert "- 用户在学 Rust" in about and "以前：用户在学 Go" in about and "现在：用户在学 Rust" in about
    assert "以前：用户在准备考研" in about
    assert "体检" not in about and "6222" not in about  # 过期的、敏感的不进
    assert "（编程任务 · C:/code/tea-shop）" in notes["一起做过的事 · 2026 年 11 月"]
    assert "优惠券" in notes["项目笔记 · tea-shop"] and "502" not in notes["项目笔记 · tea-shop"]
    assert build_notes([], [], NOW) == {}


def test_rebuild_replaces_the_whole_set_and_notes_can_be_found(tmp_path: Path) -> None:
    kb = KnowledgeBase(tmp_path / "kb.sqlite3", lambda: None)
    assert rebuild(kb, MEMS, EPISODES, NOW) == ["关于你", "一起做过的事 · 2026 年 11 月", "项目笔记 · tea-shop"]
    first = set(kb.project_documents(NOTES_SCOPE))
    rebuild(kb, MEMS[:3], [], NOW)  # 记忆少了：下一版跟着变，旧的整篇换掉
    assert len(kb.project_documents(NOTES_SCOPE)) == 1 and not first & set(kb.project_documents(NOTES_SCOPE))
    assert len(kb.documents()) == 1
    rebuild(kb, MEMS, EPISODES, NOW)
    hits = search_notes(kb, "我在学 Rust 之前学的什么")
    assert any("以前：用户在学 Go" in h and h.startswith("《关于你》") for h in hits)  # 只用关键词时「Rust」两段都命中，顺序不定
    kb.close()


def test_notes_endpoints_rebuild_and_delete() -> None:
    client = TestClient(app)
    memories = [{"id": "p1", "content": "用户叫林舟", "kind": "profile"}]
    assert client.post("/memory/notes", json={"memories": memories}).json() == {"notes": ["关于你"]}
    assert len(deps.get_knowledge().project_documents(NOTES_SCOPE)) == 1
    assert client.delete("/memory/notes").json() == {"deleted": 1}
    assert deps.get_knowledge().project_documents(NOTES_SCOPE) == []
