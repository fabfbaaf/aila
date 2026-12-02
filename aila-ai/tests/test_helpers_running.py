"""任务列表里「哪几个模型在做」：派出去的助手在跑时带上它用的模型，做完就没了"""

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app import deps
from app.main import app
from app.runtime.permissions import Rules
from app.runtime.session import SessionStore
from app.runtime.shell import find_shell
from app.runtime.subagent import Explorer, running_helpers

from .test_runtime import Scripted


def test_explore_helper_is_listed_while_running(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# 小商店\n", encoding="utf-8")
    parent = SessionStore(tmp_path / "sessions").create(tmp_path, "ask", "main-model", "")
    model = Scripted([["看完了：这是一个小商店。"]], delay=0.2)
    model.name = "helper-model"
    explorer = Explorer(parent, tmp_path, find_shell(), [], Rules(tmp_path / "rules.json"), lambda: model)

    async def go() -> tuple[list[dict[str, str]], str]:
        run = asyncio.create_task(explorer.run({"task": "这个项目是做什么的？" * 20}))
        await asyncio.sleep(0.05)
        during = running_helpers(parent.id)
        outcome = await run
        return during, outcome.content

    during, report = asyncio.run(go())
    assert during == [{"model": "helper-model", "task": ("这个项目是做什么的？" * 20)[:80]}]
    assert "小商店" in report
    assert running_helpers(parent.id) == []  # 做完就没了


def test_session_list_carries_running_helpers(monkeypatch) -> None:  # noqa: ANN001
    from app.runtime import subagent

    rt = deps.get_runtime()
    session = rt.store.create(Path.cwd(), "ask", "main-model", "")
    monkeypatch.setitem(subagent.RUNNING, session.id, [{"model": "helper-model", "task": "查 README"}])
    client = TestClient(app)
    listed = next(s for s in client.get("/agent/sessions").json() if s["id"] == session.id)
    assert listed["helpers"] == [{"model": "helper-model", "task": "查 README"}]
    assert client.get(f"/agent/sessions/{session.id}").json()["helpers"] == [{"model": "helper-model", "task": "查 README"}]
    subagent.RUNNING.pop(session.id)
    assert "helpers" not in next(s for s in client.get("/agent/sessions").json() if s["id"] == session.id)
