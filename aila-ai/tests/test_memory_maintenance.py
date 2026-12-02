"""用本地假模型验证整理的候选和上限。"""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.llm import MockModel
from app.memory.maintenance import maintenance
from app.memory.recall import Memory

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def item(id: str, content: str, age: int, **kwargs: Any) -> Memory:
    return Memory(id, content, updated_at=NOW - timedelta(days=age), **kwargs)


class Scripted:
    async def complete(self, messages: list[dict[str, Any]], max_tokens: int) -> str:
        rows = json.loads(messages[-1]["content"])
        ids = {m["content"]: m["id"] for m in rows}
        assert max_tokens == 1600
        assert "旧日程" not in ids
        assert "之前归档" not in ids
        actions = [
            {"id": ids["爱喝绿茶"], "keepId": ids["最喜欢喝绿茶"], "reason": "duplicate"},
            {"id": ids["在北京工作"], "keepId": ids["现在在上海工作"], "reason": "superseded"},
            {"id": ids["现在在上海工作"], "keepId": ids["在北京工作"], "reason": "superseded"},
            {"id": "猜出来的编号", "keepId": ids["最喜欢喝绿茶"], "reason": "duplicate"},
        ]
        return json.dumps({"actions": actions}, ensure_ascii=False)


@pytest.mark.anyio
async def test_scripted_maintenance_deduplicates_and_resolves_contradictions() -> None:
    items = [
        item("l1", "爱喝绿茶", 4), item("l2", "最喜欢喝绿茶", 2),
        item("job-old", "在北京工作", 8), item("job-new", "现在在上海工作", 1),
        item("event", "旧日程", 3, expires_at=NOW - timedelta(days=1)),
        item("archive", "之前归档", 9, archived_at=NOW - timedelta(days=2)),
    ]
    assert await maintenance(Scripted(), items, NOW) == [
        {"id": "event", "reason": "expired"},
        {"id": "l1", "reason": "duplicate", "keepId": "l2"},
        {"id": "job-old", "reason": "superseded", "keepId": "job-new"},
    ]


@pytest.mark.anyio
async def test_mock_does_only_exact_matches_and_expires_old_items() -> None:
    items = [
        item("old", "喜欢绿茶", 5), item("new", "喜欢绿茶", 2),
        item("similar", "喜欢喝绿茶", 4), item("current", "不喝绿茶", 1),
        item("event", "旧日程", 3, expires_at=NOW - timedelta(days=1)),
    ]
    assert await maintenance(MockModel(delay=0), items, NOW) == [
        {"id": "event", "reason": "expired"},
        {"id": "old", "reason": "duplicate", "keepId": "new"},
    ]
    duplicates = [item(f"m{i}", "完全相同", i) for i in range(30)]
    limited = await maintenance(MockModel(delay=0), duplicates, NOW)
    assert len(limited) == 20
    assert all(a["keepId"] == "m0" for a in limited)
