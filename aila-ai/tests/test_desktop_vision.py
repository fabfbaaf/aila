"""截图、坐标操作和发送边界测试，不读取或操作真实桌面。"""

import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from app import agent
from app.confirm import Confirmations
from app.desktop.images import render
from app.desktop.session import DesktopTurn
from app.desktop.windows import DesktopUnavailable
from app.llm import ToolCall, chat_tool_images
from app.tools import SkillRegistry
from app.tools.desktop import desktop_skill
from app.vision import load_chat_image

from .test_agent import ScriptedModel
from .test_desktop_elements import UI


def image_bytes(size: tuple[int, int]) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, "white").save(output, "PNG")
    return output.getvalue()


def test_screenshot_masks_pixels_and_maps_negative_monitor_coordinates() -> None:
    frame, image = render(image_bytes((2560, 900)), (-1280, -900, 1280, 0), ((-920, -900, -820, -800),))
    assert frame.size == (1280, 450)
    assert frame.resolve(0, 0) == (-1279, -899)
    assert frame.resolve(1279, 449) == (1279, -1)
    shot = load_chat_image(image)
    assert shot.getpixel((185, 10)) == (0, 0, 0)
    assert shot.getpixel((175, 10)) == (255, 255, 255)
    with pytest.raises(DesktopUnavailable, match="遮挡"):
        frame.resolve(185, 10)
    for x in (-1, 1280, True, 3.5):
        with pytest.raises(DesktopUnavailable, match="超出"):
            frame.resolve(x, 10)


def test_desktop_vision_tools_require_skill_and_model(tmp_path: Path) -> None:
    registry = SkillRegistry([desktop_skill(tmp_path / "audit.jsonl")])
    with_vision = set(registry.toolbox({"desktop_elements": True}, vision=True).names)
    text_only = set(registry.toolbox({"desktop_elements": True}).names)
    assert not registry.toolbox(vision=True).names
    assert "desktop_click" in text_only
    assert with_vision - text_only == {"desktop_screenshot", "desktop_click_at", "desktop_drag"}


class VisionUI(UI):
    def __init__(self) -> None:
        super().__init__()
        self.windows[2]["rect"] = [0, 0, 90, 80]
        self.reads = []
        self.point_window = self.windows[0]

    async def call(self, op, **kwargs):
        if op == "at":
            return self.point_window
        if op == "read":
            self.reads.append(kwargs["window"]["title"])
        if op == "screen_shot":
            shot = base64.b64encode(image_bytes((400, 400))).decode("ascii")
            return {"image": shot, "rect": [0, 0, 400, 400], "before": self.windows, "after": self.windows}
        return await super().call(op, **kwargs)


@pytest.mark.anyio
async def test_screen_never_reads_protected_windows_and_cannot_click_mask(tmp_path: Path) -> None:
    ui = VisionUI()
    turn = DesktopTurn(ui)
    _, image = await turn.screenshot("screen")
    assert "密码管理器" not in ui.reads
    assert load_chat_image(image).getpixel((10, 10)) == (0, 0, 0)
    with pytest.raises(DesktopUnavailable, match="遮挡"):
        await turn.prepare("click_at", {"x": 10, "y": 10})
    ui.point_window = {**ui.windows[0], "rect": [99, 200, 399, 400]}
    with pytest.raises(DesktopUnavailable, match="目标窗口不在"):
        await turn.prepare("click_at", {"x": 150, "y": 250})
    with pytest.raises(DesktopUnavailable, match="发生变化"):
        await turn.screen_windows(ui.windows, ui.windows[:-1])
    assert not ui.writes and not (tmp_path / "audit.jsonl").exists()


@pytest.mark.anyio
async def test_click_uses_a_fresh_local_confirmation_and_keeps_images_out_of_events(monkeypatch, tmp_path: Path) -> None:
    ui = VisionUI()
    turn = DesktopTurn(ui)
    monkeypatch.setattr(agent, "DesktopTurn", lambda: turn)
    model = ScriptedModel([
        [ToolCall("shot", "desktop_screenshot", '{"window":1}')],
        [ToolCall("click", "desktop_click_at", '{"x":35,"y":40}')],
        ["点完了。"],
    ])
    audit = tmp_path / "actions.jsonl"
    box = SkillRegistry([desktop_skill(audit)]).toolbox({"desktop_elements": True}, vision=True)
    confirms = Confirmations()
    events = []
    async for event in agent.run_agent(model, [{"role": "user", "content": "点测试按钮"}], box, confirms):
        events.append(event)
        if event["type"] == "confirm":
            assert not ui.writes
            assert "屏幕坐标：(135, 240)" in event["detail"]
            assert "rememberWindow" not in event
            assert event["image"].startswith("data:image/jpeg;base64,")
            confirms.answer(event["id"], True)
    actions = [entry for entry in ui.writes if entry["mode"] == "click_at"]
    assert len(actions) == 1 and (actions[0]["x"], actions[0]["y"]) == (135, 240)
    assert "135, 240" in audit.read_text(encoding="utf-8")
    assert turn.frame is None
    assert "data:image" not in json.dumps([event for event in events if event["type"] != "confirm"])


@pytest.mark.anyio
async def test_drag_requires_matching_confirmation_and_clears_frame(tmp_path: Path) -> None:
    ui = VisionUI()
    turn = DesktopTurn(ui)
    await turn.screenshot(1)
    args = {"from": {"x": 12, "y": 14}, "to": {"x": 22, "y": 24}}
    audit = tmp_path / "actions.jsonl"
    with pytest.raises(DesktopUnavailable, match="确认截图"):
        await turn.execute("drag", args, False, audit)
    action, preview = await turn.prepare("drag", args)
    assert action.points == ((112, 214), (122, 224)) and preview.startswith("data:image/")
    assert not action.allows_window_grant()
    with pytest.raises(DesktopUnavailable, match="确认截图"):
        await turn.execute("drag", {**args, "to": {"x": 28, "y": 20}}, False, audit)
    await turn.prepare("drag", args)
    try:
        await turn.execute("drag", args, False, audit)
        assert ui.writes[-1]["end_x"] == 122 and ui.writes[-1]["end_y"] == 224
    finally:
        await turn.close()


def test_compatible_chat_keeps_tool_batch_together_and_drops_old_images() -> None:
    before = {"role": "user", "content": "看截图"}
    call = {"role": "assistant", "content": "", "tool_calls": []}
    images = [f"data:image/jpeg;base64,{base64.b64encode(bytes([i])).decode()}" for i in range(3)]
    tool = {"role": "tool", "content": "截图", "tool_call_id": "s"}
    projected = chat_tool_images([
        before, call, {**tool, "aila_image": images[0]},
        call, {**tool, "aila_image": images[1]}, {**tool, "aila_image": images[2]}, tool,
    ])
    assert [m["role"] for m in projected] == ["user", "assistant", "tool", "assistant", "tool", "tool", "tool", "user"]
    assert "aila_image" not in json.dumps(projected) and images[0] not in json.dumps(projected)
    assert [part["image_url"]["url"] for part in projected[-1]["content"] if part["type"] == "image_url"] == images[1:]
