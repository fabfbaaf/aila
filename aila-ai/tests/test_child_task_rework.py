"""验收失败后，让主模型在原子任务上安排返工，再用同一组工作区验收。"""

import asyncio
import json
from pathlib import Path

import pytest

from app.runtime.dispatch import DispatchError
from app.runtime.external import ExternalAgent
from app.runtime.runner import Runtime

from .test_collaboration import deliver, pair_project, until_event
from .test_dispatch import setup
from .test_runtime import Scripted, call


@pytest.mark.anyio
@pytest.mark.parametrize("preset", [True, False])
async def test_failed_joint_test_wakes_lead_to_revise_and_revalidate(pair_project, monkeypatch, preset) -> None:
    rt, _, repo, _ = pair_project
    picks = [{"agent": "claude", "model": ""}, {"agent": "codex", "model": "gpt-6.2"}]
    parent = rt.create(str(repo), "ask", isolate=True, collaborators=picks if preset else [])
    rt.agent(parent.id)  # 初始工具在确认分工之前已加载。
    (parent.workdir / "contract.txt").write_text("响应里的任务叫 items。", encoding="utf-8")
    front, back = await deliver(rt, parent.id, backend_key="results")
    child = rt.store.get(back)
    assert child is not None
    branch = child.branch
    repair = "修复 test_flow，后端返回 items"
    model = Scripted([
        [call("revise_work", id=back, task=repair)], ["等后端修复。"],
        [call("validate_pair")], ["已重新验收。"],
    ])
    rt.model_factory = lambda: model
    monkeypatch.setattr(rt, "start", Runtime.start.__get__(rt))

    async def fix_backend(agent, text, extra=None):
        assert agent.session.id == back
        assert repair in text and "原来的负责范围：backend.py" in text and "共同接口约定" in text
        yield agent.session.append({"type": "user", "text": text, **(extra or {})})
        (agent.session.workdir / "backend.py").write_text(
            "def response():\n    return {'items': ['试验任务']}\n", encoding="utf-8")
        yield agent.session.append({"type": "assistant", "text": "改好了。", "tool_calls": []})
        yield agent.session.append({"type": "turn_end", "reason": "done"})

    monkeypatch.setattr(ExternalAgent, "turn", fix_backend)
    try:
        await rt.dispatch.call(parent.id, "validate_pair", {})
        failure = await until_event(rt, parent.id, "pair_result")
        assert "test_flow" in failure["failed_test"]["tail"]
        approval = await until_event(rt, parent.id, "confirm")
        rework = next(e for e in child.events if e.get("revision_from") == parent.id)
        assert child.branch == branch and child.events[0]["parent"] == parent.id
        assert repair in rework["text"]
        assert "body.get('tasks'" in (parent.workdir / "frontend.py").read_text(encoding="utf-8")
        assert [e["handback"] for e in parent.events if "handback" in e] == [[back]]
        briefing = next(e for e in parent.events if e.get("pair_failure"))
        assert back in briefing["text"] and front in briefing["text"] and "test_flow" in briefing["text"]
        assert rt.confirms.answer(approval["id"], True)
        applied = await until_event(rt, parent.id, "pair_applied")
        assert applied["pair_id"] == failure["pair_id"]
        assert "body.get('items'" in (parent.workdir / "frontend.py").read_text(encoding="utf-8")
        assert len([e for e in parent.events if e["type"] == "pair_plan"]) == 1
        assert len([e for e in parent.events if e["type"] == "confirm"]) == 1
    finally:
        await rt.shutdown()


@pytest.mark.anyio
async def test_only_the_lead_can_revise_an_idle_child_in_its_own_workspace(tmp_path: Path) -> None:
    rt, lead, started = setup(tmp_path)
    sid = json.loads(await rt.dispatch.call(lead, "delegate", {
        "agent": "codex", "title": "后端", "task": "实现接口",
    }))["id"]
    child = rt.store.get(sid)
    assert child is not None
    args = {"id": sid, "task": "修复返回格式"}
    other = rt.create(str(child.cwd), "auto", engine="claude")
    try:
        assert "revise_work" in {t["name"] for t in rt.dispatch.tools_for(lead)}
        with pytest.raises(DispatchError, match="只能管这个任务派出去的"):
            await rt.dispatch.call(other.id, "revise_work", args)
        with pytest.raises(DispatchError, match="修改什么"):
            await rt.dispatch.call(lead, "revise_work", {**args, "task": "  "})
        waiting = child.append({"type": "confirm", "id": "pending", "action": "修改文件"})
        with pytest.raises(DispatchError, match="还在等你确认"):
            await rt.dispatch.call(lead, "revise_work", args)
        child.append({"type": "confirm_end", "id": waiting["id"], "result": "approved"})
        rt.set_mode(lead, "ask")
        with pytest.raises(DispatchError, match="权限比主任务宽"):
            await rt.dispatch.call(lead, "revise_work", args)
        rt.set_mode(sid, "ask")
        assert sid in await rt.dispatch.call(lead, "revise_work", args)
        assert started == [(sid, "实现接口"), (sid, "主任务发来的返工要求\n修复返回格式")]
        await rt.discard(sid)
        with pytest.raises(DispatchError, match="原工作区"):
            await rt.dispatch.call(lead, "revise_work", args)
    finally:
        await rt.shutdown()


@pytest.mark.anyio
async def test_revalidating_unchanged_failing_candidate_does_not_wake_lead_twice(pair_project) -> None:
    rt, pid, _, started = pair_project
    parent = rt.store.get(pid)
    assert parent is not None
    try:
        await deliver(rt, pid, backend_key="results")
        for _ in range(2):
            before = len(parent.events)
            await rt.dispatch.call(pid, "validate_pair", {})
            await until_event(rt, pid, "merge", after=before)
            if rt.dispatch._wakers:
                await asyncio.gather(*rt.dispatch._wakers)
        notices = [text for sid, text in started if sid == pid]
        assert len(notices) == 1
        assert "revise_work" in notices[0] and "test_flow" in notices[0]
    finally:
        await rt.shutdown()
