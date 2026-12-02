"""控件操作只测假 Windows 层，不在测试机器发输入。"""

import asyncio
import base64
import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app import agent
from app.confirm import Confirmations
from app.desktop.session import (FOREGROUND_REQUIRED, STOPPED, VALUE_PATTERN, DesktopTurn,
                                 contains_sensitive_input, element_rows, protected_window, recent_actions)
from app.desktop.windows import DesktopUnavailable
from app.llm import ToolCall
from app.tools import SkillRegistry
from app.tools.desktop import desktop_skill

from .test_agent import ScriptedModel


def window(title: str, number: int) -> dict[str, Any]:
    return {"title": title, "process": "Notepad.exe", "hwnd": str(number), "pid": number, "started": "5",
            "rect": [100, 200, 400, 400]}


def control(name: str, kind: str = "Edit", **values: Any) -> dict[str, Any]:
    return {"id": name, "name": name, "kind": kind, "rect": [120, 220, 280, 280], "visible": True,
            "enabled": True, "patterns": [], "sensitive": False, **values}


class UI:
    def __init__(self) -> None:
        self.windows = [window("测试记事本", 1), window("另一个窗口", 2), window("密码管理器", 3)]
        invoke = ["InvokePatternIdentifiers.Pattern"]
        self.items = [control("正文", patterns=[VALUE_PATTERN]), control("发布", "Button", patterns=invoke),
                      control("保存", "Button", patterns=invoke)]
        self.watches: list[bool] = []
        self.stop = False
        self.writes: list[dict[str, Any]] = []
        self.closed = False
        pixels = io.BytesIO()
        Image.new("RGB", (300, 200), "white").save(pixels, "PNG")
        self.image = base64.b64encode(pixels.getvalue()).decode("ascii")

    async def call(self, op: str, **kwargs: Any) -> Any:
        if self.stop:
            return {"stopped": True}
        if op == "windows":
            return self.windows
        if op == "read":
            return self.items
        if op == "shot":
            return self.image
        if op == "watch":
            self.watches.append(kwargs["background"])
        if op in ("act", "launch"):
            self.writes.append(kwargs)

    async def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize("app,title", [("KeePass.exe", "主窗口"), ("Consent.exe", "管理员"),
                                      ("TaskMgr.exe", "",), ("anything.exe", "网上银行"),
                                      ("SystemSettings.exe", "设置"), ("Electron.exe", "艾拉"),
                                      ("anything.exe", "扫码支付"), ("WindowsTerminal.exe", "终端"),
                                      ("cmd.exe", "命令提示符")])
def test_protected_windows(app: str, title: str) -> None:
    assert protected_window(app, title)
    assert not protected_window("notepad.exe", "测试记事本")


def test_element_sorting_hides_sensitive_and_off_window_elements() -> None:
    entries = [control("状态", "Text"), control("屏外", rect=[0, 0, 12, 24]), control("验证码"),
               control("按钮", "Button"), control("稍后", "Button", visible=False)]
    rect = [100, 200, 400, 400]
    assert [row["name"] for row in element_rows(entries, rect)] == ["按钮", "状态", "稍后"]
    assert contains_sensitive_input(entries)
    assert len(element_rows([control(str(i)) for i in range(90)], rect)) == 80


@pytest.mark.anyio
async def test_preview_is_local_and_window_grant_excludes_writes_with_side_effects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ui = UI()
    session = DesktopTurn(ui)
    monitors = 0
    poll = session.wait_stop

    async def wait_stop():
        nonlocal monitors
        monitors += 1
        await poll()

    monkeypatch.setattr(session, "wait_stop", wait_stop)
    monkeypatch.setattr(agent, "DesktopTurn", lambda: session)
    audit = tmp_path / "actions.jsonl"
    calls = [[ToolCall("1", "desktop_read", '{"window":1}')],
             [ToolCall("2", "desktop_type", '{"id":1,"text":"你好"}')],
             [ToolCall("3", "desktop_type", '{"id":1,"text":"只写草稿"}')],
             [ToolCall("4", "desktop_click", '{"id":2}')],
             [ToolCall("5", "desktop_read", '{"window":2}')],
             [ToolCall("6", "desktop_type", '{"id":1,"text":"另一个窗口"}')], ["结束。"]]
    model = ScriptedModel(calls)
    confirms = Confirmations()
    box = SkillRegistry([desktop_skill(audit)]).toolbox({"desktop_elements": True})
    asks = []
    async for event in agent.run_agent(model, [{"role": "user", "content": "试一下记事本"}], box, confirms):
        if event["type"] == "confirm":
            asks.append(event)
            confirms.answer(event["id"], event["action"] == "输入文字", remember=True)
    assert len(asks) == 3
    assert "正文" in asks[0]["detail"] and asks[0]["rememberWindow"] is True
    assert "发布" in asks[1]["detail"] and "rememberWindow" not in asks[1]
    assert "另一个窗口" in asks[2]["detail"]
    image = Image.open(io.BytesIO(base64.b64decode(asks[0]["image"].split(",")[1])))
    assert image.getpixel((24, 24))[0] > image.getpixel((24, 24))[2]
    assert "data:image" not in json.dumps(model.calls)
    assert len(ui.writes) == 3 and all(op.get("mode") == "type" for op in ui.writes)
    assert len(recent_actions(audit)) == 3
    assert ui.watches == [True, True]
    assert "你好" not in audit.read_text(encoding="utf-8")
    assert monitors == 1 and ui.closed and confirms.waiting == 0


@pytest.mark.anyio
async def test_stop_aborts_waiting_model_and_no_new_operations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ui = UI()
    session = DesktopTurn(ui)
    monkeypatch.setattr(agent, "DesktopTurn", lambda: session)
    waiting = asyncio.Event()

    class Waiting(ScriptedModel):
        async def stream(self, messages, tools=None):
            if len(self.calls) == 2:
                waiting.set()
                await asyncio.Event().wait()
            async for item in super().stream(messages, tools):
                yield item

    script = Waiting([[ToolCall("1", "desktop_read", '{"window":1}')],
                      [ToolCall("2", "desktop_type", '{"id":1,"text":"你好"}')]])
    confirms = Confirmations()
    box = SkillRegistry([desktop_skill(tmp_path / "actions.jsonl")]).toolbox({"desktop_elements": True})

    async def collect():
        out = []
        async for event in agent.run_agent(script, [{"role": "user", "content": "试一下记事本"}], box, confirms):
            out.append(event)
            if event["type"] == "confirm":
                confirms.answer(event["id"], True)
        return out

    running = asyncio.create_task(collect())
    await asyncio.wait_for(waiting.wait(), 5)
    ui.stop = True
    events = await asyncio.wait_for(running, 3)
    assert events[-1]["text"] == STOPPED and len(ui.writes) == 1 and ui.closed
    audit = tmp_path / "actions.jsonl"
    with pytest.raises(DesktopUnavailable, match=STOPPED):
        await session.execute("type", {"id": 1, "text": "不应执行"}, False, audit)
    assert len(recent_actions(audit)) == 1


@pytest.mark.anyio
async def test_protected_never_reaches_window_read_or_shot() -> None:
    ui = UI()
    turn = DesktopTurn(ui)
    assert "密码管理器" not in await turn.list_windows()
    with pytest.raises(DesktopUnavailable, match="需要你自己操作"):
        await turn.snapshot(ui.windows[2])
    ui.items = [control("密码", sensitive=True)]
    with pytest.raises(DesktopUnavailable, match="敏感输入框"):
        await turn.read(1)


@pytest.mark.anyio
@pytest.mark.parametrize("status,verified", [("done", 2), ("changed", 1), ("mismatch", 1), ("stopped", 1), ("focused", 1)])
async def test_batch_form_uses_one_background_request_and_reports_progress(tmp_path, status, verified):
    class BatchUI(UI):
        async def call(self, op, **kwargs):
            if op != "fill_form":
                return await super().call(op, **kwargs)
            self.writes.append(kwargs)
            return {"status": status, "verified": verified}

    ui = BatchUI()
    ui.items = [control("公司名", patterns=[VALUE_PATTERN]), control("备注", patterns=[VALUE_PATTERN])]
    turn = DesktopTurn(ui)
    audit = tmp_path / "actions.jsonl"
    fields = {"fields": [{"id": 1, "text": "样例公司"}, {"id": 2, "text": "测试备注"}]}
    try:
        assert "可后台填写" in await turn.read("测试记事本")
        assert turn.needs_confirmation("fill_form", fields)
        with pytest.raises(DesktopUnavailable, match="确认字段和值"):
            await turn.execute("fill_form", fields, False, audit)
        action, image = await turn.prepare("fill_form", fields)
        assert "公司名：样例公司" in action.detail() and "备注：测试备注" in action.detail()
        assert image and not action.allows_window_grant()
        outcome = await turn.execute("fill_form", fields, True, audit)
        assert f"已填并核对 {verified}/2" in outcome
        assert ui.watches == [True] and len(ui.writes) == 1
        assert [item["element"]["name"] for item in ui.writes[0]["fields"]] == ["公司名", "备注"]
        assert "样例公司" not in audit.read_text(encoding="utf-8")
        assert turn.granted is None and turn.window is None
        if status == "stopped":
            assert await turn.stopped_now() and STOPPED in turn.stop_message
    finally:
        await turn.close()


@pytest.mark.anyio
async def test_batch_rejects_duplicate_fields_and_implicit_mouse_fallback():
    ui = UI()
    ui.items = [control("普通字段", patterns=[VALUE_PATTERN]), control("需键鼠的字段"),
                control("坐标按钮", "Button")]
    turn = DesktopTurn(ui)
    await turn.read("测试记事本")
    with pytest.raises(DesktopUnavailable, match="只能填一次"):
        await turn.prepare("fill_form", {"fields": [{"id": 1, "text": "1"}, {"id": 1, "text": "2"}]})
    with pytest.raises(DesktopUnavailable, match="编号和文字"):
        await turn.prepare("fill_form", {"fields": [{"id": 1, "text": "1", "submit": True}]})
    with pytest.raises(DesktopUnavailable, match=FOREGROUND_REQUIRED):
        await turn.prepare("fill_form", {"fields": [{"id": 2, "text": "测试"}]})
    with pytest.raises(DesktopUnavailable, match=FOREGROUND_REQUIRED):
        await turn.prepare("click", {"id": 3})
    assert turn.needs_confirmation("click", {"id": 3, "foreground": True})
    assert not ui.writes
