"""把窗口和控件保存在当前对话轮次中，确认和执行都复核真实目标。"""

import asyncio
import base64
import io
import json
import re
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..screen.detect import redact
from .images import Point, Rect, Screenshot, mark_points, render
from .windows import BACKGROUND_FOCUS_CHANGED, DesktopUnavailable, WindowsDesktop

PROTECTED = re.compile(
    r"password|passwd|credential|keepass|1password|bitwarden|lastpass|dashlane|roboform|proton pass|"
    r"task ?manager|taskmgr|consent\.exe|credentialuibroker|logonui|winlogon|windows security|security center|"
    r"systemsettings|accounts? settings|user account control|control\.exe|bank|payment|checkout|paypal|alipay|"
    r"密码|口令|密钥|保险库|凭据|任务管理器|安全中心|windows 安全|帐户|账户|提权|网银|银行|支付|付款|结账|"
    r"(^|\W)(aila|艾拉|electron|msedge|chrome|firefox|brave|opera|vivaldi|iexplore|waterfox|"
    r"cmd\.exe|powershell(?:_ise)?|pwsh|windowsterminal|windows terminal|wt\.exe|conhost|regedit|命令提示符|注册表编辑器)(\W|$)", re.I,
)
SENSITIVE = re.compile(
    r"password|passwd|passcode|\b(pin|otp|cvv|cvc)\b|verification|security code|card (number|code)|"
    r"密码|口令|验证码|校验码|卡号|安全码|动态码|银行账户", re.I,
)
SENSITIVE_VALUE = re.compile(r"^(?:\d[ -]?){13,19}$")
RISKY = re.compile(r"delete|remove|reset|publish|post|send|save|apply|confirm|account|security|install|"
                   r"删除|移除|重置|发布|发帖|发送|保存|应用|确定|账号|账户|安全|安装|卸载", re.I)
ACTIONABLE = {"Button", "Hyperlink", "MenuItem", "CheckBox", "ComboBox", "Edit", "Document", "RadioButton",
              "ListItem", "TabItem", "TreeItem", "Slider", "ScrollBar", "Spinner"}
ACTIONS = {"click": "点击", "type": "输入文字", "key": "按键", "scroll": "滚动", "open": "打开应用"}
ACTIONS.update(click_at="点击截图坐标", drag="按截图坐标拖动")
ACTIONS["fill_form"] = "批量填写表单"
STOPPED = "电脑操作已停下，这一轮不会再操作。"
NOTICE = "艾拉在操作电脑，按 Esc 或者动一下鼠标停下"
BACKGROUND_NOTICE = "艾拉在后台操作，按 Esc 停下"
VALUE_PATTERN = "ValuePatternIdentifiers.Pattern"
CLICK_PATTERNS = frozenset(f"{name}PatternIdentifiers.Pattern" for name in
                           ("Invoke", "Toggle", "SelectionItem", "ExpandCollapse"))
FOREGROUND_REQUIRED = "这个控件需要前台键鼠操作。艾拉没有接管鼠标。"
MAX_FORM_FIELDS = 12
LIMIT = 80


def protected_window(app: str, title: str) -> bool:
    return not app or bool(PROTECTED.search(f"{app}\n{title}"))


def safe_label(value: object, limit: int = 140) -> str:
    return redact(" ".join(str(value or "").split()))[:limit]


def sensitive_element(item: dict[str, Any]) -> bool:
    return bool(item.get("sensitive") or SENSITIVE.search(str(item.get("name", ""))))


def contains_sensitive_input(items: list[dict[str, Any]]) -> bool:
    return any(item.get("sensitive") or item.get("kind") in ("Edit", "Document") and sensitive_element(item) for item in items)


def element_rows(items: list[dict[str, Any]], rect: list[int]) -> list[dict[str, Any]]:
    """只列有用的元素，能看见、能操作的排前面，敏感控件不交给模型。"""
    def in_window(item: dict[str, Any]) -> bool:
        x1, y1, x2, y2 = item["rect"]
        return rect[0] <= x1 < x2 <= rect[2] and rect[1] <= y1 < y2 <= rect[3]

    allowed = [item for item in items if not sensitive_element(item) and in_window(item)
               and (item.get("kind") in ACTIONABLE or item.get("name") or item.get("patterns"))]
    allowed.sort(key=lambda it: (not it.get("visible"), not it.get("enabled"), it.get("kind") not in ACTIONABLE))
    return allowed[:LIMIT]


def image_bytes(encoded: str) -> bytes:
    return base64.b64decode(encoded, validate=True)


def preview(image: bytes, window: dict[str, Any], element: dict[str, Any] | None, points: tuple[Point, ...] = ()) -> str:
    """给确认窗口画框，仅返回给本地界面。"""
    from PIL import Image, ImageDraw

    with Image.open(io.BytesIO(image)) as raw:
        shot = raw.convert("RGB")
    if element is not None:
        x1, y1, x2, y2 = element["rect"]
        left, top, _, _ = window["rect"]
        rect = (x1 - left, y1 - top, x2 - left - 1, y2 - top - 1)
    else:
        rect = (0, 0, shot.width - 1, shot.height - 1)
    draw = ImageDraw.Draw(shot)
    draw.rectangle(rect, outline="black", width=8)
    draw.rectangle(rect, outline="#ffda49", width=4)
    if points:
        mark_points(shot, tuple(window["rect"]), points)
    shot.thumbnail((900, 700))
    result = io.BytesIO()
    shot.save(result, "JPEG", quality=75)
    return "data:image/jpeg;base64," + base64.b64encode(result.getvalue()).decode("ascii")


def ocr_elements(image: bytes, window_rect: list[int]) -> list[dict[str, Any]]:
    import numpy as np
    from PIL import Image
    from ..screen.ocr import Ocr

    with Image.open(io.BytesIO(image)) as shot:
        pixels = np.ascontiguousarray(np.asarray(shot.convert("RGB"))[:, :, ::-1])
    left, top, _, _ = window_rect
    rows = []
    for points, value, score in Ocr().boxes(pixels):
        if score < 0.75 or not str(value).strip():
            continue
        xs, ys = zip(*points)
        rows.append({"name": str(value), "kind": "OCR", "rect": [left + int(min(xs)), top + int(min(ys)),
                     left + int(max(xs)), top + int(max(ys))], "visible": True, "enabled": True})
    return rows


def keyboard(keys: object) -> tuple[int, bool]:
    allowed = {"enter": 13, "tab": 9, "backspace": 8, "up": 38, "down": 40, "left": 37, "right": 39,
               "pageup": 33, "pagedown": 34, "home": 36, "end": 35}
    key = str(keys or "").strip().lower()
    if re.fullmatch(r"ctrl\+[asfz]", key):
        return ord(key[-1].upper()), True
    if key in allowed:
        return allowed[key], False
    raise DesktopUnavailable("只支持窗口内的常用按键，例如 Ctrl+S、Enter 和方向键。")


def window_identity(window: dict[str, Any]) -> tuple[Any, ...]:
    return (window["hwnd"], window["pid"], window["started"], window["process"], window["title"])


def recent_actions(path: Path) -> list[dict[str, str]]:
    try:
        with path.open("rb") as log:
            start = max(0, log.seek(0, 2) - 64_000)
            log.seek(start)
            if start:
                log.readline()
            lines = log.read(64_000).splitlines()
    except OSError:
        return []
    rows: list[dict[str, str]] = []
    keys = ("at", "action", "app", "window", "element")
    for line in reversed(lines[-30:]):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and all(isinstance(row.get(key), str) for key in keys):
            rows.append({key: row[key][:160] for key in keys})
    return rows


@dataclass(frozen=True)
class Action:
    mode: str
    options: dict[str, Any]
    window: dict[str, Any] | None = None
    element: dict[str, Any] | None = None
    app: dict[str, str] | None = None
    points: tuple[Point, ...] = ()
    fields: tuple["Action", ...] = ()

    def background(self) -> bool:
        return self.mode in ("fill_form", "scroll") or (
            self.mode in ("click", "type") and not self.options.get("foreground") and not self.options.get("submit")
        )

    def allows_window_grant(self) -> bool:
        if self.mode == "fill_form" or self.options.get("foreground"):
            return False
        if self.mode == "key":
            return self.options["key"] in (33, 34, 35, 36, 37, 38, 39, 40) and not self.options["control"]
        return bool(self.element and self.element.get("kind") != "OCR" and not RISKY.search(self.element.get("name", ""))
                    and (self.mode == "scroll" or self.mode == "type" and not self.options["submit"]
                         or self.mode == "click" and self.element.get("kind") in ("TabItem", "TreeItem", "ComboBox")))

    def detail(self) -> str:
        if self.app:
            return f"程序：{safe_label(self.app['Name'])}\n来自 Windows 开始菜单"
        assert self.window is not None
        lines = [f"程序：{safe_label(self.window['process'])}", f"窗口：{safe_label(self.window['title'])}"]
        if self.element is not None:
            lines.append(f"控件：{safe_label(self.element.get('name')) or self.element['kind']}")
        if self.mode == "type":
            lines.append(f"{"输入并提交" if self.options['submit'] else "输入"}：{self.options['text']}")
        if self.mode == "fill_form":
            lines.extend(f"{safe_label(field.element['name']) or '输入框'}：{field.options['text']}"
                         for field in self.fields if field.element)
        if not self.background():
            lines.append("这一步会使用前台键鼠。")
        if self.mode == "key":
            lines.append(f"按键：{self.options['keys']}")
        if self.mode == "scroll":
            lines.append("向上滚动" if self.options["direction"] == "up" else "向下滚动")
        if self.points:
            lines.append("屏幕坐标：" + " → ".join(str(point) for point in self.points))
        return "\n".join(lines)


_INPUT = asyncio.Lock()  # 同一桌面一次只交给一个对话，普通读窗口不抢占输入。


class DesktopTurn:
    def __init__(self, backend: WindowsDesktop | None = None) -> None:
        self.backend = backend or WindowsDesktop()
        self.window: dict[str, Any] | None = None
        self.frame: Screenshot | None = None
        self.frame_windows: list[dict[str, Any]] = []
        self.windows: list[dict[str, Any]] = []
        self.items: list[dict[str, Any]] = []
        self.apps: list[dict[str, str]] = []
        self.granted: tuple[Any, ...] | None = None
        self.prepared: tuple[Action, dict[str, Any]] | None = None
        self.stopped = False
        self.armed = False
        self.background = False
        self.own_input = False
        self.stop_message = STOPPED

    async def call(self, op: str, **kwargs: Any) -> Any:
        if self.stopped:
            raise DesktopUnavailable(STOPPED)
        try:
            result = await self.backend.call(op, **kwargs)
        except DesktopUnavailable as err:
            if str(err) == BACKGROUND_FOCUS_CHANGED:
                self.stop_message = BACKGROUND_FOCUS_CHANGED
                self.stopped = True
            raise
        if result == {"stopped": True}:
            self.stopped = True
            raise DesktopUnavailable(STOPPED)
        return result

    async def close(self) -> None:
        try:
            await self.backend.close()
        finally:
            if self.own_input:
                self.own_input = False
                _INPUT.release()

    async def list_windows(self) -> str:
        self.windows = [w for w in await self.call("windows") if not protected_window(w["process"], w["title"])]
        window_rows = [f"[{n}] {safe_label(w['title'])}（{safe_label(w['process'])}）"
                       for n, w in enumerate(self.windows, 1)]
        return "打开的窗口：\n" + ("\n".join(window_rows) or "没有可操作的窗口。")

    async def read(self, target: object = None) -> str:
        self.frame = None
        if target is None:
            return await self.list_windows()
        if not self.windows or not isinstance(target, int):
            await self.list_windows()
        if type(target) is int and 1 <= target <= len(self.windows):
            window = self.windows[target - 1]
        elif isinstance(target, str):
            wanted = target.strip().casefold()
            matches = [win for win in self.windows if wanted in (win["title"].casefold(), win["process"].casefold())]
            if len(matches) != 1:
                raise DesktopUnavailable("找不到唯一且可操作的窗口，有些窗口需要你自己操作。")
            window = matches[0]
        else:
            raise DesktopUnavailable("先列出窗口，再用窗口编号查看。")
        if self.window and window_identity(window) != window_identity(self.window):
            self.granted = None
        return await self.snapshot(window)

    async def snapshot(self, window: dict[str, Any]) -> str:
        self.window, self.items = None, []
        if protected_window(window["process"], window["title"]):
            raise DesktopUnavailable("这个窗口需要你自己操作。")
        raw = await self.call("read", window=window)
        if contains_sensitive_input(raw):
            raise DesktopUnavailable("这个窗口含有敏感输入框，需要你自己操作。")
        items = element_rows(raw, window["rect"])
        if not any(item["kind"] in ACTIONABLE and item["visible"] and item["enabled"] for item in items):
            try:
                shot = image_bytes(await self.call("shot", window=window))
                text_boxes = await asyncio.to_thread(ocr_elements, shot, window["rect"])
                if any(sensitive_element(item) or protected_window(window["process"], item["name"]) for item in text_boxes):
                    raise DesktopUnavailable("这个窗口含有敏感内容，需要你自己操作。")
                items = element_rows(items + text_boxes, window["rect"])
            except (ValueError, OSError, ImportError):
                pass
        self.window, self.items = window, items
        from ..tools import UNTRUSTED_NOTE

        rows = [f"[{n}] {item['kind']} 「{safe_label(item.get('name'))}」 {tuple(item['rect'])}"
                f"{'（可后台填写）' if VALUE_PATTERN in item.get('patterns', ()) and item['visible'] and item['enabled'] else ''}"
                f"{'' if item['visible'] and item['enabled'] else '（不可操作）'}"
                for n, item in enumerate(items, 1)]
        return f"窗口：{safe_label(window['title'])}\n{UNTRUSTED_NOTE}\n" + ("\n".join(rows) or "没有可识别的控件。")

    async def screenshot(self, target: object) -> tuple[str, str]:
        from ..tools import UNTRUSTED_NOTE

        self.frame, self.frame_windows = None, []
        if isinstance(target, str) and target.strip().casefold() == "screen":
            self.window, self.items, self.granted = None, [], None
            picture = await self.call("screen_shot")
            raw = image_bytes(picture["image"])
            bounds = tuple(picture["rect"])
            windows, blocked = await self.screen_windows(picture["before"], picture["after"])
            elements = "整屏截图。需要按编号操作时，先用 desktop_read 查看窗口。"
        else:
            if target is None:
                window = self.window or await self.call("foreground")
                if not window:
                    raise DesktopUnavailable("先用 desktop_read 选一个可操作的窗口。")
                elements = await self.snapshot(window)
            else:
                elements = await self.read(target)
                window = self.window
            assert window is not None
            raw = image_bytes(await self.call("shot", window=window))
            bounds = tuple(window["rect"])
            windows, blocked = [window], ()
        frame, jpeg = await asyncio.to_thread(render, raw, bounds, blocked)
        self.frame, self.frame_windows = frame, windows
        width, height = frame.size
        return (f"{UNTRUSTED_NOTE}\n截图尺寸 {width}×{height}。不能按编号时，使用本图左上角为原点的像素坐标。\n{elements}", jpeg)

    async def screen_windows(self, before: list[dict[str, Any]], after: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], tuple[Rect, ...]]:
        """只允许截图前后可核实、能读到是否有敏感输入的窗口接受坐标动作。"""
        def key(window: dict[str, Any]) -> tuple[Any, ...]:
            return (*window_identity(window), *window["rect"])

        if {key(win) for win in before} != {key(win) for win in after}:
            raise DesktopUnavailable("截图过程中桌面上的窗口发生变化，重新截图再试。")
        windows, masked = [], []
        for win in before:
            blocked = not win["title"] or not win["started"] or protected_window(win["process"], win["title"])
            if not blocked:
                try:
                    blocked = contains_sensitive_input(await self.call("read", window=win))
                except DesktopUnavailable:
                    if self.stopped:
                        raise
                    blocked = True
            if blocked:
                masked.append(tuple(win["rect"]))
            else:
                windows.append(win)
        return windows, tuple(masked)

    async def coordinate_action(self, mode: str, args: dict[str, Any]) -> Action:
        if self.frame is None:
            raise DesktopUnavailable("先用 desktop_screenshot 获取当前界面。")
        candidates = [args] if mode == "click_at" else [args.get("from"), args.get("to")]
        if not all(isinstance(point, dict) for point in candidates):
            raise DesktopUnavailable("请使用最新截图上的像素坐标。")
        points = tuple(self.frame.resolve(point.get("x"), point.get("y")) for point in candidates)
        if len(points) == 2 and points[0] == points[1]:
            raise DesktopUnavailable("拖动的起点和终点必须不同。")
        targets = [await self.call("at", x=x, y=y) for x, y in points]
        window = targets[0]
        if not window or window not in self.frame_windows or any(target != window for target in targets):
            raise DesktopUnavailable("目标窗口不在这张截图里，或拖动跨过了不同的窗口。重新截图再试。")
        x, y = points[0]
        options = {"x": x, "y": y}
        if len(points) == 2:
            options.update(end_x=points[1][0], end_y=points[1][1])
        return Action(mode, options, window, points=points)

    async def application(self, name: object) -> Action:
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise DesktopUnavailable("用开始菜单里的程序名打开应用。")
        self.apps = [app for app in await self.call("apps") if not protected_window(app["AppID"], app["Name"])]
        aliases = {"notepad": "记事本", "记事本": "notepad"}
        literal = name.strip().casefold()
        matched = [app for app in self.apps if app["Name"].casefold() in (literal, aliases.get(literal))]
        if len(matched) != 1:
            names = "、".join(safe_label(app["Name"]) for app in self.apps[:25])
            raise DesktopUnavailable("找不到唯一且可打开的开始菜单程序。可选：" + names)
        return Action("open", {}, app=matched[0])

    async def action(self, mode: str, args: dict[str, Any]) -> Action:
        if mode == "open":
            return await self.application(args.get("app"))
        if mode in ("click_at", "drag"):
            return await self.coordinate_action(mode, args)
        window = self.window
        if window is None:
            raise DesktopUnavailable("先用 desktop_read 看清目标窗口。")
        return self.window_action(mode, args, window)

    def window_action(self, mode: str, args: dict[str, Any], window: dict[str, Any]) -> Action:
        if mode == "key":
            key, control = keyboard(args.get("keys"))
            return Action(mode, {"key": key, "control": control, "keys": args.get("keys")}, window)
        if mode == "fill_form":
            entries = args.get("fields")
            if (not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FORM_FIELDS
                    or any(not isinstance(field, dict) or set(field) != {"id", "text"} for field in entries)):
                raise DesktopUnavailable("一次填 1 到 12 个普通字段，每项要有控件编号和文字。")
            fields = tuple(self.window_action("type", field, window) for field in entries)
            if len({field["id"] for field in entries}) != len(entries):
                raise DesktopUnavailable("同一个控件只能填一次。")
            return Action(mode, {}, window, fields=fields)
        ref = args.get("id")
        if type(ref) is not int or not 1 <= ref <= len(self.items):
            raise DesktopUnavailable("这个控件编号不存在，重新查看窗口。")
        element = self.items[ref - 1]
        if sensitive_element(element) or not element["visible"] or not element["enabled"]:
            raise DesktopUnavailable("这个控件需要你自己操作。")
        options = {}
        if mode == "type":
            value = args.get("text")
            if (element["kind"] not in ("Edit", "Document") or not isinstance(value, str) or not 0 < len(value) <= 2000
                or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value) or SENSITIVE_VALUE.fullmatch(value.strip())):
                raise DesktopUnavailable("只能向普通编辑框输入文字，密码、卡号和验证码要自己填。")
            foreground = args.get("foreground") is True
            submit = args.get("submit") is True
            if not (foreground or submit or VALUE_PATTERN in element.get("patterns", ())):
                raise DesktopUnavailable(FOREGROUND_REQUIRED)
            options = {"text": value, "submit": submit, "foreground": foreground}
        if mode == "scroll":
            if args.get("direction") not in ("up", "down") or "ScrollPatternIdentifiers.Pattern" not in element.get("patterns", []):
                raise DesktopUnavailable("请选择能滚动的控件，给出 up 或 down。")
            options = {"direction": args["direction"]}
        if mode == "click":
            if element["kind"] != "OCR" and element["kind"] not in ACTIONABLE:
                raise DesktopUnavailable("这个元素没有可点的控件。")
            foreground = args.get("foreground") is True
            if not foreground and not CLICK_PATTERNS.intersection(element.get("patterns", ())):
                raise DesktopUnavailable(FOREGROUND_REQUIRED)
            options["foreground"] = foreground
        return Action(mode, options, window, element)

    def needs_confirmation(self, mode: str, args: dict[str, Any]) -> bool:
        window = self.window
        if mode in ("open", "click_at", "drag", "fill_form") or window is None or self.granted != window_identity(window) or not self.armed:
            return True
        try:
            return not self.window_action(mode, args, window).allows_window_grant()
        except DesktopUnavailable:
            return True

    async def prepare(self, mode: str, args: dict[str, Any]) -> tuple[Action, str | None]:
        self.prepared = None
        action = await self.action(mode, args)
        if self.armed:
            # 真正等待卡片时可以移动鼠标回答，已停的状态不会被恢复。
            await self.call("pause")
            self.armed = False
        image = None
        if action.window is not None:
            current = await self.call("read", window=action.window)
            if contains_sensitive_input(current):
                raise DesktopUnavailable("这个窗口含有敏感输入框，需要你自己操作。")
            if action.element is not None and action.element["kind"] != "OCR" and action.element not in current:
                raise DesktopUnavailable("控件已变，重新查看窗口。")
            if any(field.element not in current for field in action.fields):
                raise DesktopUnavailable("控件已变，重新查看窗口。")
            shot = image_bytes(await self.call("shot", window=action.window))
            if action.element is not None and action.element["kind"] == "OCR":
                if action.element not in await asyncio.to_thread(ocr_elements, shot, action.window["rect"]):
                    raise DesktopUnavailable("屏幕文字已变，重新查看窗口。")
            image = await asyncio.to_thread(preview, shot, action.window, action.element, action.points)
        self.prepared = (action, args)
        return action, image

    async def stopped_now(self) -> bool:
        if self.stopped:
            return True
        if self.own_input:
            try:
                await self.call("status")
            except DesktopUnavailable:
                self.stopped = True
        return self.stopped

    async def wait_stop(self) -> None:
        while not await self.stopped_now():
            await asyncio.sleep(0.12)

    async def execute(self, mode: str, args: dict[str, Any], remember: bool, audit: Path) -> str:
        prepared, self.prepared = self.prepared, None
        action = prepared[0] if prepared and prepared[0].mode == mode and prepared[1] == args else None
        if await self.stopped_now():
            raise DesktopUnavailable(STOPPED)
        if action is None:
            if mode in ("click_at", "drag"):
                raise DesktopUnavailable("坐标操作必须先生成确认截图。")
            if mode == "fill_form":
                raise DesktopUnavailable("批量填写前需要确认字段和值。")
            action = await self.action(mode, args)
        self.frame = None
        if not self.own_input:
            if _INPUT.locked():
                raise DesktopUnavailable("另一轮对话正在操作电脑。")
            await _INPUT.acquire()
            self.own_input = True
        background = action.background()
        if not self.armed or self.background != background:
            await self.call("watch", notice=BACKGROUND_NOTICE if background else NOTICE, background=background)
            self.armed = True
            self.background = background
        record = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "action": ACTIONS[mode],
                  "app": safe_label((action.app or {}).get("Name") if action.app else (action.window or {}).get("process")),
                  "window": safe_label((action.window or {}).get("title")),
                  "element": safe_label(" → ".join(str(point) for point in action.points) or (action.element or {}).get("name"))}
        if action.fields:
            record["element"] = safe_label("、".join(safe_label(field.element["name"]) for field in action.fields if field.element))
        audit.parent.mkdir(parents=True, exist_ok=True)
        with audit.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
        if action.app is not None:
            self.granted = None
            await self.call("launch", app=action.app)
            # 应用启动可能较慢，后续窗口仍需要确认。
            await asyncio.sleep(0.65)
            return await self.list_windows()
        assert action.window is not None
        if mode == "fill_form":
            return await self.fill_form(action)
        payload = action.options.copy()
        if action.element and action.element["kind"] == "OCR":
            shot = image_bytes(await self.call("shot", window=action.window))
            if action.element not in await asyncio.to_thread(ocr_elements, shot, action.window["rect"]):
                raise DesktopUnavailable("屏幕文字已变，重新查看窗口。")
            x1, y1, x2, y2 = action.element["rect"]
            payload.update(x=(x1 + x2) // 2, y=(y1 + y2) // 2)
            mode = "ocr"
        await self.call("act", mode=mode, window=action.window, element=action.element, **payload)
        if remember and action.allows_window_grant():
            self.granted = window_identity(action.window)
        await asyncio.sleep(0.12)
        wins = await self.call("windows")
        updated = next((win for win in wins if window_identity(win)[:4] == window_identity(action.window)[:4]), None)
        if updated is None:
            self.granted, self.window, self.items = None, None, []
            return await self.list_windows()
        if window_identity(updated) != window_identity(action.window):
            self.granted = None
        return await self.snapshot(updated)

    async def fill_form(self, action: Action) -> str:
        fields = [{"element": field.element, "text": field.options["text"]} for field in action.fields]
        result = await self.call("fill_form", window=action.window, fields=fields)
        count = result["verified"]
        status = result["status"]
        progress = f"已填并核对 {count}/{len(fields)} 个字段。"
        self.granted = None
        self.window, self.items = None, []
        if status == "stopped":
            self.stopped = True
            self.stop_message = f"{progress}\n{STOPPED}"
            return self.stop_message
        if status == "done":
            return f"{progress}\n表单还没提交。"
        if status == "focused":
            self.stopped = True
            self.stop_message = f"{progress}\n{BACKGROUND_FOCUS_CHANGED}"
            return self.stop_message
        reason = {
            "changed": "表单或控件变了，重新查看窗口再继续。",
            "readonly": "这个字段不能在后台写入，已暂停。",
            "mismatch": "写入后无法核对这个字段，先查看当前值。",
        }[status]
        return f"{progress}\n第 {count + 1} 个字段：{reason}"


TURN: ContextVar[DesktopTurn | None] = ContextVar("aila_desktop_turn", default=None)
