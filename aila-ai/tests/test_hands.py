"""艾拉的手交给本机 Agent（runtime/hands.py）：浏览器、问你一句；权限照艾拉的规则，等你点不卡住它"""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.deps import get_runtime
from app.main import app
from app.runtime import hands as handsmod
from app.runtime.external import _own_tool
from app.runtime.hands import Hands
from app.runtime.runner import Runtime
from app.runtime.tools import CodingTool, Outcome, _obj, _str

from .test_runtime import SHELL, Scripted


def fake_browser(log: list) -> Any:
    def make(session: Any) -> tuple[list[CodingTool], Any]:
        async def run_open(args: dict) -> Outcome:
            log.append(("open", args["url"]))
            return Outcome(f"打开了 {args['url']}")

        def kind(args: dict) -> str:
            return "browser_local" if "localhost" in args.get("url", "") else "browser_read"

        async def close() -> None:
            log.append(("close", session.id))

        tool = CodingTool("browser_open", "打开网页", _obj({"url": _str("网址")}, ["url"]), run_open, kind,
                          lambda a: f"打开 {a.get('url')}", permission_key=lambda a: "41000" if "localhost" in a.get("url", "") else "")
        return [tool], close
    return make


def setup(tmp_path: Path, mode: str = "ask") -> tuple[Runtime, str, list]:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL, bridge_url="http://127.0.0.1:9999")
    log: list = []
    rt.hands = Hands(rt, make_browser=fake_browser(log))
    sid = rt.create(str(root), mode, engine="codex").id
    return rt, sid, log


def test_tools_are_listed_and_recognised_as_ailas_own(tmp_path: Path) -> None:
    rt, sid, _ = setup(tmp_path)
    names = [t["name"] for t in rt.hands.specs(sid)]
    assert names == ["ask_user", "browser_open"] and rt.hands.specs(sid)[1]["description"].startswith("（艾拉的工具）")
    assert _own_tool("mcp__aila__browser_click") and _own_tool("mcp.aila.ask_user") and not _own_tool("mcp__other__ask_user")
    asyncio.run(rt.shutdown())


@pytest.mark.anyio
async def test_reading_is_free_but_local_ports_ask_and_wait_without_blocking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handsmod, "WAIT", 0.2)
    rt, sid, log = setup(tmp_path)
    text, error = await rt.hands.call(sid, "browser_open", {"url": "https://example.com"})
    assert (text, error) == ("打开了 https://example.com", False)
    # 本机端口：要问；一时没点，告诉它过一会儿再调用，卡片留着
    text, error = await rt.hands.call(sid, "browser_open", {"url": "http://localhost:41000/"})
    assert "在等用户" in text and not error
    session = rt.store.get(sid)
    card = [e for e in session.events if e["type"] == "confirm"][-1]
    assert card["action"] == "让 Codex打开 http://localhost:41000/" and card["can_remember"]
    rt.confirms.answer(card["id"], True, remember=True)
    text, error = await rt.hands.call(sid, "browser_open", {"url": "http://localhost:41000/"})
    assert text == "打开了 http://localhost:41000/" and len([e for e in session.events if e["type"] == "confirm"]) == 1
    # 勾了以后都不用问：下次直接打开
    text, _ = await rt.hands.call(sid, "browser_open", {"url": "http://localhost:41000/"})
    assert text == "打开了 http://localhost:41000/" and len([e for e in session.events if e["type"] == "confirm"]) == 1
    await rt.shutdown()


@pytest.mark.anyio
async def test_read_only_mode_and_rejection_are_respected(tmp_path: Path) -> None:
    rt, sid, log = setup(tmp_path, mode="ask")

    async def answer_no() -> None:
        for _ in range(100):
            card = next((e for e in rt.store.get(sid).events if e["type"] == "confirm"), None)
            if card:
                rt.confirms.answer(card["id"], False)
                return
            await asyncio.sleep(0.02)

    asyncio.ensure_future(answer_no())
    text, error = await rt.hands.call(sid, "browser_open", {"url": "http://localhost:41000/"})
    assert error and "没同意" in text and ("open", "http://localhost:41000/") not in log
    text, error = await rt.hands.call(sid, "browser_nope", {})
    assert error and "没有叫" in text
    await rt.shutdown()


@pytest.mark.anyio
async def test_ask_user_is_a_yes_no_card_marked_as_its_question(tmp_path: Path) -> None:
    rt, sid, _ = setup(tmp_path)

    async def answer_yes() -> None:
        for _ in range(100):
            card = next((e for e in rt.store.get(sid).events if e["type"] == "confirm"), None)
            if card:
                rt.confirms.answer(card["id"], True)
                return
            await asyncio.sleep(0.02)

    asyncio.ensure_future(answer_yes())
    text, error = await rt.hands.call(sid, "ask_user", {"question": "要不要\n删掉旧的迁移文件？"})
    assert (text, error) == ("用户说：可以。", False)
    card = next(e for e in rt.store.get(sid).events if e["type"] == "confirm")
    assert card["action"] == "Codex 问你：要不要 删掉旧的迁移文件？" and card["kind"] == "question" and not card["can_remember"]
    assert (await rt.hands.call(sid, "ask_user", {"question": " "}))[1] is True
    await rt.shutdown()


def test_bridge_lists_and_calls_hands_tools(tmp_path: Path) -> None:
    rt, sid, log = setup(tmp_path, mode="auto")
    app.dependency_overrides[get_runtime] = lambda: rt
    try:
        client = TestClient(app)
        token = rt.dispatch.servers(sid)[0]["headers"][0]["value"]
        headers = {"Authorization": token}
        listed = client.post("/agent/bridge", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()
        names = [t["name"] for t in listed["result"]["tools"]]
        assert "delegate" in names and "browser_open" in names and "ask_user" in names
        called = client.post("/agent/bridge", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                                        "params": {"name": "browser_open", "arguments": {"url": "https://example.com"}}}).json()
        assert called["result"] == {"content": [{"type": "text", "text": "打开了 https://example.com"}], "isError": False}
    finally:
        app.dependency_overrides.pop(get_runtime, None)
        asyncio.run(rt.shutdown())
    assert ("close", sid) in log  # 服务关掉时浏览器也关上
