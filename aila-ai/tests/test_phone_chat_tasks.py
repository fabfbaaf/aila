"""手机上用聊天管任务（tools/tasks.py）：问进度、接着做、停下、回答确认、看屏幕；手机远程操作记一笔"""

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.notify import Notifier
from app.phone import PhoneStore
from app.phone.gateway import create_gateway, phone_can_answer
from app.runtime.runner import Runtime
from app.tools import APPROVED, EMIT
from app.tools.tasks import FROM_PHONE, RemoteMark, end_detail, find_task, remote, task_brief, tasks_skill

from .test_runtime import SHELL, Scripted, call


def runtime(tmp_path: Path) -> tuple[Runtime, Path]:
    root = tmp_path / "shop"
    root.mkdir(exist_ok=True)
    return Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL), root


def done_task(rt: Runtime, root: Path, title: str) -> Any:
    s = rt.create(str(root), "ask")
    rt.rename(s.id, title)
    s.append({"type": "user", "text": "做"})
    s.append({"type": "tool", "name": "edit_file", "status": "ok", "file": "cart.py"})
    s.append({"type": "assistant", "text": "", "tool_calls": [{"id": "t", "name": "run_command", "arguments": json.dumps({"command": "pytest -q"})}]})
    s.append({"type": "tool", "id": "t", "name": "run_command", "status": "ok", "content": "3 passed"})
    s.append({"type": "assistant", "text": "加好运费了。", "tool_calls": []})
    s.append({"type": "turn_end", "reason": "done"})
    return s


def tools(rt: Runtime, shot: Any = None) -> dict[str, Any]:
    return {t.name: t for t in tasks_skill(lambda: rt, phone_can_answer, shot).tools}


def test_brief_and_finding_tasks(tmp_path: Path) -> None:
    rt, root = runtime(tmp_path)
    a = done_task(rt, root, "加运费")
    done_task(rt, root, "加打折")
    text = task_brief(rt, a)
    assert text.startswith(f"「加运费」（编号 {a.id}，项目 shop）：做完了")
    assert "改过 1 个文件：cart.py" in text and "最后一次测试：pytest -q（过了）" in text and "原话，只当参考" in text
    assert find_task(rt, "运费")[0].id == a.id
    one, many = find_task(rt, "加")
    assert one is None and len(many) == 2
    assert find_task(rt, a.id)[0].id == a.id
    assert end_detail(a) == "改了 1 个文件，最后一次测试过了"
    asyncio.run(rt.shutdown())


@pytest.mark.anyio
async def test_status_say_stop(tmp_path: Path) -> None:
    rt, root = runtime(tmp_path)
    a = done_task(rt, root, "加运费")
    t = tools(rt)
    assert "「加运费」" in await t["task_status"].run({})
    assert "改过 1 个文件" in await t["task_status"].run({"task": "运费"})
    assert "没找到" in await t["task_status"].run({"task": "不存在"})
    # 「先问再改」的任务：转过去不用再点；「工作区内自动」的要点一下
    assert not t["task_say"].requires_confirmation({"task": "运费", "text": "满 99 免邮"})
    started: list = []
    rt.start = lambda sid, text, **kw: started.append((sid, text))  # type: ignore[method-assign]
    assert "转给「加运费」了" in await t["task_say"].run({"task": "运费", "text": "满 99 免邮"})
    assert started == [(a.id, "满 99 免邮")]
    rt.set_mode(a.id, "auto")
    assert t["task_say"].requires_confirmation({"task": "运费", "text": "x"})
    assert "没在做" in await t["task_stop"].run({"task": "运费"})
    await rt.shutdown()


@pytest.mark.anyio
async def test_answering_a_task_confirm_from_chat(tmp_path: Path) -> None:
    root = tmp_path / "shop"
    root.mkdir()
    (root / "cart.py").write_text("x = 1\n", encoding="utf-8")
    model = Scripted([[call("read_file", path="cart.py")], [call("write_file", path="cart.py", content="x = 2\n")], ["改好了"]])
    rt = Runtime(tmp_path / "data", lambda: model, shell=SHELL)
    s = rt.create(str(root), "ask")
    rt.rename(s.id, "改 x")
    rt.start(s.id, "把 x 改成 2")
    for _ in range(200):
        if s.pending_confirm():
            break
        await asyncio.sleep(0.02)
    t = tools(rt)
    ans = t["task_answer"]
    assert ans.requires_confirmation({"task": "改 x", "approve": True})  # 同意要在聊天里再点一次
    assert not ans.requires_confirmation({"task": "改 x", "approve": False})
    assert ans.action({"task": "改 x", "approve": True}).startswith("同意「改 x」")
    assert "+x = 2" in ans.detail({"task": "改 x", "approve": True})  # 卡片上是任务那边代码生成的 diff
    token = FROM_PHONE.set(True)
    try:
        assert "同意了" in await ans.run({"task": "改 x", "approve": True})
    finally:
        FROM_PHONE.reset(token)
    assert remote.recent() and "同意了「改 x」" in remote.recent()["text"]
    for _ in range(200):
        if not rt.running(s.id):
            break
        await asyncio.sleep(0.02)
    assert (root / "cart.py").read_text(encoding="utf-8") == "x = 2\n"
    assert "没有等你同意" in await ans.run({"task": "改 x", "approve": True})
    await rt.shutdown()


def test_phone_rules_for_computer_tasks() -> None:
    start = [{"type": "start", "kind": "computer"}]

    def with_command(cmd: str, reason: str = "") -> tuple[list, dict]:
        events = start + [{"type": "assistant", "tool_calls": [{"id": "c", "name": "run_command", "arguments": json.dumps({"command": cmd})}]}]
        return events, {"type": "confirm", "kind": "command", "call_id": "c", "reason": reason}

    assert phone_can_answer(*with_command("Get-ChildItem Desktop | Move-Item -Destination D:\\图"))
    assert not phone_can_answer(*with_command("Remove-Item -Recurse C:\\Users\\yan\\Documents"))
    assert not phone_can_answer(*with_command("type .env"))
    assert not phone_can_answer(*with_command("dir", "命令可能访问受保护位置，每次都要先确认"))
    assert phone_can_answer(start, {"type": "confirm", "kind": "edit"})
    assert not phone_can_answer(start, {"type": "confirm", "kind": "secret_edit"})


@pytest.mark.anyio
async def test_screen_look_sends_an_image_and_marks_remote(tmp_path: Path) -> None:
    rt, _ = runtime(tmp_path)
    t = tools(rt, lambda: b"\xff\xd8jpeg")
    assert t["screen_look"].requires_confirmation({})
    side: list = []
    tok = EMIT.set(side.append)
    mark = RemoteMark()
    try:
        assert "截好了" in await t["screen_look"].run({})
    finally:
        EMIT.reset(tok)
    assert side == [{"type": "image", "mime": "image/jpeg", "data": base64.b64encode(b"\xff\xd8jpeg").decode(), "alt": "电脑屏幕"}]
    mark.mark("不从手机来就不记")
    assert mark.recent() is None
    assert "截不了" in await tools(rt)["screen_look"].run({})
    assert APPROVED.get() is False
    await rt.shutdown()


def test_phone_chat_requests_are_marked_as_from_phone(tmp_path: Path) -> None:
    seen: list = []

    async def chat(messages: list) -> StreamingResponse:
        async def body():  # noqa: ANN202
            seen.append(FROM_PHONE.get())  # 工具在流里跑：这里要能看出是手机来的
            yield 'data: {"type": "done"}\n\n'

        return StreamingResponse(body(), media_type="text/event-stream")

    store = PhoneStore.load(tmp_path / "phone.json")
    store.enabled = True
    rt, _ = runtime(tmp_path)
    client = TestClient(create_gateway(store, lambda: rt, chat, lambda cid, ok: False))
    token = client.post("/pair", json={"code": store.new_pairing().code, "name": "手机"}).json()["token"]
    client.post("/api/chat", headers={"Authorization": f"Bearer {token}"}, json={"messages": [{"role": "user", "content": "看看屏幕"}]})
    assert seen == [True]
    assert FROM_PHONE.get() is False


@pytest.mark.anyio
async def test_notices_carry_what_changed_and_plan_pauses() -> None:
    sent: list = []
    n = Notifier(lambda: True, lambda: ("none", ""), lambda sid: "加运费", lambda *a: asyncio.sleep(0), lambda sid: "改了 2 个文件")
    q = asyncio.Queue()
    n._queues.add(q)
    n.watch("s1", {"type": "turn_end", "reason": "done"})
    n.watch("s1", {"type": "plan_pause", "reason": "blocked", "text": "要你定折扣", "stage": 1})
    n.watch("s1", {"type": "plan_pause", "reason": "stopped", "text": "你打断了", "stage": 1})
    while not q.empty():
        sent.append(q.get_nowait())
    assert [x.text for x in sent] == ["做完了：改了 2 个文件", "计划停在第 2 阶段：要你定折扣"]
