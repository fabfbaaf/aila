"""「聊天管任务」技能包：在对话里（尤其是手机上）问任务进度、让它接着做、停下、回答它在等的确认、看一眼电脑屏幕。

为什么用聊天做：手机上不用另一套任务界面，跟她说一句就行；她用这几个工具去查、去转达，你看到的还是她的话。

安全（和手机页面的规则一样，不因为是聊天就放松）：
- 进度全部由代码从任务日志整理（task_brief），不让她自己编
- 回答任务的确认：同意要你在聊天里再点一次，卡片上写的是任务那边由代码生成的操作和 diff / 命令；
  危险命令、读可能存着密钥的东西、外部工具、本机端口、电脑任务里碰受保护位置的，只能在电脑上点（phone_can_answer）；
  不行（拒绝）不用再确认
- 让任务接着做：任务是「工作区内自动」「全部放开」时，要你点一下（它会直接改东西）；「先问再改」的任务直接转过去
- 看屏幕：要你点一下才截；截的是整个桌面，只发到这次对话里（不写硬盘、不进她的上下文），电脑上同时显示「手机在远程操作」
- 从手机来的这几种操作都记一笔（remote.mark），桌面上她身上显示一会儿，开着「允许手机连接」的开关随时能关
"""

from __future__ import annotations

import base64
import io
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from ..runtime import acceptance
from ..runtime.planning import plan_state
from ..runtime.runner import Runtime, RuntimeError_
from ..runtime.session import Session
from . import Skill, Tool, emit

MAX_SAID = 300
MAX_LIST = 6
SHOT_WIDTH = 1600

# 这次对话是不是从手机来的（phone/gateway.py 在手机的聊天请求里设上）
FROM_PHONE: ContextVar[bool] = ContextVar("aila_from_phone", default=False)


@dataclass
class RemoteMark:
    """手机远程做了什么（桌面上显示一会儿）"""

    at: float = 0.0
    text: str = ""

    def mark(self, text: str) -> None:
        if FROM_PHONE.get():
            self.at, self.text = time.time(), text[:80]

    def recent(self, seconds: float = 120.0) -> dict[str, Any] | None:
        return {"at": self.at, "text": self.text} if self.at and time.time() - self.at < seconds else None


remote = RemoteMark()


# ---------- 找任务、整理进度（纯函数，可以单测） ----------

STATE = {"done": "做完了", "error": "出错停下了", "interrupted": "被打断了", "max_steps": "步数到上限停下了",
         "budget": "花到上限停下了", "rejected": "你没同意它要做的操作，停下了", "denied": "被权限挡下，停下了",
         "timeout": "等你确认等超时了", "no_progress": "连着几步没进展，停下了"}


def find_task(rt: Runtime, key: str) -> tuple[Session | None, list[Session]]:
    """按编号或名字找任务：返回（唯一找到的，候选列表）；key 空就是最近的几个"""
    rows = rt.store.list(limit=30)
    sessions = [s for s in (rt.store.get(r["id"]) for r in rows) if s is not None]
    key = key.strip()
    if not key:
        return None, sessions[:MAX_LIST]
    exact = [s for s in sessions if s.id == key or s.title == key]
    if len(exact) == 1:
        return exact[0], exact
    hits = [s for s in sessions if key.casefold() in s.title.casefold()]
    return (hits[0] if len(hits) == 1 else None), hits[:MAX_LIST]


def pending_confirm(session: Session) -> dict[str, Any] | None:
    """还没回答的那个确认（整条 confirm 事件：种类、call_id、代码生成的 detail 都要用）"""
    closed = {e.get("id") for e in session.events if e["type"] == "confirm_end"}
    return next((e for e in reversed(session.events[-80:]) if e["type"] == "confirm" and e.get("id") not in closed), None)


def task_brief(rt: Runtime, s: Session) -> str:
    """一个任务现在怎么样（全部由代码从日志整理）"""
    head = f"「{s.title}」（编号 {s.id}，{'电脑任务' if s.kind == 'computer' else '项目 ' + s.cwd.name}）"
    pending = pending_confirm(s)
    end = next((e for e in reversed(s.events) if e["type"] == "turn_end"), None)
    if pending:
        state = f"在等你同意：{str(pending.get('action', ''))[:120]}"
    elif rt.running(s.id):
        state = "正在做"
    elif end is None:
        state = "还没开始"
    else:
        state = STATE.get(str(end.get("reason")), f"停下了（{end.get('reason')}）")
        if end.get("reason") == "error" and end.get("error"):
            state += f"：{str(end['error'])[:120]}"
    lines = [f"{head}：{state}"]
    plan = plan_state(s.events)
    if plan and plan.decision == "approved":
        done = sum(1 for st in plan.stages if st.status == "done")
        now = f"，现在第 {plan.current + 1} 阶段「{plan.stages[plan.current].title}」" if plan.current is not None else ""
        lines.append(f"- 计划：{len(plan.stages)} 个阶段做完了 {done} 个{now}")
    elif plan and plan.decision == "proposed":
        lines.append(f"- 交了一份 {len(plan.stages)} 个阶段的计划，等你批准")
    files = sorted({e["file"] for e in s.events if e["type"] == "tool" and e.get("status") == "ok"
                    and e.get("name") in ("edit_file", "write_file") and e.get("file")})
    if files:
        lines.append(f"- 改过 {len(files)} 个文件：{'、'.join(files[:8])}{' 等' if len(files) > 8 else ''}")
    tests = acceptance.last_tests(s.events)
    if tests:
        lines.append(f"- 最后一次测试：{tests['command']}（{'过了' if tests['ok'] else '没过'}）")
    said = next((str(e.get("text", "")) for e in reversed(s.events) if e["type"] == "assistant" and e.get("text")), "")
    if said:
        lines.append(f"- 它最后说的（原话，只当参考）：{said[-MAX_SAID:]}")
    return "\n".join(lines)


def end_detail(s: Session) -> str:
    """一轮做完时提醒里多说的一句：改了几个文件、测试过没过（代码从日志整理）"""
    parts = []
    files = {e["file"] for e in s.events if e["type"] == "tool" and e.get("status") == "ok"
             and e.get("name") in ("edit_file", "write_file") and e.get("file")}
    if files:
        parts.append(f"改了 {len(files)} 个文件")
    tests = acceptance.last_tests(s.events)
    if tests:
        parts.append("最后一次测试过了" if tests["ok"] else "最后一次测试没过")
    return "，".join(parts)


def _candidates(found: list[Session]) -> str:
    return "；".join(f"「{s.title}」（{s.id}）" for s in found)


def tasks_skill(runtime: Callable[[], Runtime], can_answer: Callable[[list, dict], bool],
                screenshot: Callable[[], bytes] | None = None) -> Skill:
    def pick(args: dict[str, Any]) -> Session:
        session, found = find_task(runtime(), str(args.get("task", "")))
        if session is None:
            if not found:
                raise RuntimeError_("没找到这个任务。用 task_status 不填 task 看看最近有哪些。")
            raise RuntimeError_(f"有好几个对得上：{_candidates(found)}。问用户是哪一个，再用编号调用。")
        return session

    async def status(args: dict[str, Any]) -> str:
        rt = runtime()
        key = str(args.get("task", "")).strip()
        session, found = find_task(rt, key)
        if session is not None:
            return task_brief(rt, session)
        if key and not found:
            return "没找到这个任务。不填 task 再调用一次，看看最近有哪些。"
        if not found:
            return "还没有任务。"
        return ("最近的任务（代码从任务日志整理的）：\n\n" if not key else "有好几个对得上：\n\n") + "\n\n".join(task_brief(rt, s) for s in found)

    def auto_mode(args: dict[str, Any]) -> bool:
        try:
            return pick(args).mode in ("auto", "full")
        except RuntimeError_:
            return False

    async def say(args: dict[str, Any]) -> str:
        text = str(args.get("text", "")).strip()
        if not text:
            return "要说清楚让它做什么。"
        try:
            session = pick(args)
            runtime().start(session.id, text)
        except RuntimeError_ as err:
            return str(err)
        remote.mark(f"让「{session.title}」接着做")
        return f"转给「{session.title}」了，它在电脑上接着做；做完、卡住、要你同意时会在这里说一声。"

    async def stop(args: dict[str, Any]) -> str:
        try:
            session = pick(args)
        except RuntimeError_ as err:
            return str(err)
        if not runtime().interrupt(session.id):
            return f"「{session.title}」现在没在做。"
        remote.mark(f"停下了「{session.title}」")
        return f"让「{session.title}」停下了。"

    def confirm_of(args: dict[str, Any]) -> tuple[Session, dict[str, Any]]:
        session = pick(args)
        pending = pending_confirm(session)
        if pending is None:
            raise RuntimeError_(f"「{session.title}」现在没有等你同意的操作。")
        if not can_answer(session.events, pending):
            raise RuntimeError_("这个操作（危险命令、碰密钥、外部工具、本机端口、受保护位置……）只能在电脑上同意。")
        return session, pending

    def answer_needs_confirm(args: dict[str, Any]) -> bool:
        return args.get("approve") is True

    def answer_action(args: dict[str, Any]) -> str:
        try:
            session, pending = confirm_of(args)
        except RuntimeError_:
            return "同意任务里的一个操作"
        return f"同意「{session.title}」{str(pending.get('action', ''))[:120]}"

    def answer_detail(args: dict[str, Any]) -> str:
        """卡片上是任务那边由代码生成的那份（diff、命令），不是她转述的"""
        try:
            _, pending = confirm_of(args)
        except RuntimeError_ as err:
            return str(err)
        return str(pending.get("detail", ""))[:3000]

    async def answer(args: dict[str, Any]) -> str:
        approve = args.get("approve") is True
        try:
            session, pending = confirm_of(args)
        except RuntimeError_ as err:
            return str(err)
        if not runtime().confirms.answer(str(pending["id"]), approve, False):  # 聊天里没有「以后都不用问」
            return "这个确认已经结束了（可能在电脑上点过了）。"
        remote.mark(f"{'同意' if approve else '拒绝'}了「{session.title}」的一个操作")
        if approve:
            return f"同意了，「{session.title}」已经接着做了，用户不用再点。做完、要再同意别的时会在这里说。"
        return f"拒绝了，「{session.title}」不做这一步了。"

    async def shot(args: dict[str, Any]) -> str:
        if screenshot is None:
            return "这台电脑上截不了屏幕。"
        try:
            data = screenshot()
        except Exception as err:  # 没有显示器、缺组件……
            return f"没截成：{err}"
        remote.mark("截了一张电脑屏幕")
        emit({"type": "image", "mime": "image/jpeg", "data": base64.b64encode(data).decode("ascii"), "alt": "电脑屏幕"})
        return "截好了，已经发到对话里给用户看了（图你看不到）。简单说一句就好。"

    task_arg = {"type": "string", "description": "任务的编号或名字里的几个字；不知道就先用 task_status 看看"}
    tools = [
        Tool("task_status",
             "看编程任务、电脑任务做到哪了：状态、计划阶段、改了哪些文件、测试过没过、在等用户同意什么。"
             "用户问「那个任务怎么样了」时用；不填 task 列出最近的几个。",
             {"type": "object", "properties": {"task": task_arg}, "required": []},
             status, lambda a: "正在看任务进度"),
        Tool("task_say",
             "让一个任务接着做，或者告诉它换个做法（用户的原话转过去）。",
             {"type": "object", "properties": {"task": task_arg, "text": {"type": "string", "description": "要转给任务的话"}},
              "required": ["task", "text"]},
             say, lambda a: "正在转给任务", risk="mixed", needs_confirm=auto_mode,
             action=lambda a: f"让任务接着做：{str(a.get('text', ''))[:80]}"),
        Tool("task_stop", "让一个正在做的任务停下。",
             {"type": "object", "properties": {"task": task_arg}, "required": ["task"]},
             stop, lambda a: "正在让任务停下"),
        Tool("task_answer",
             "回答任务在等的确认（用户说可以 / 不行时用）。同意时用户还要在对话里再点一次；危险操作只能在电脑上同意。",
             {"type": "object", "properties": {"task": task_arg, "approve": {"type": "boolean", "description": "true 同意，false 不同意"}},
              "required": ["task", "approve"]},
             answer, lambda a: "正在回答任务的确认", risk="mixed", needs_confirm=answer_needs_confirm,
             action=answer_action, detail=answer_detail),
        Tool("screen_look", "截一张电脑屏幕发给用户看（用户在手机上想看看电脑现在是什么样时用）。",
             {"type": "object", "properties": {}, "required": []},
             shot, lambda a: "正在截屏", risk="write", action="截一张电脑屏幕发到这里",
             detail=lambda a: "整个桌面（所有显示器），只发到这次对话，不保存"),
    ]
    return Skill("tasks", "聊天管任务", "在对话里问任务进度、让它接着做或停下、回答它在等的确认、看一眼电脑屏幕", tools)


def desktop_jpeg(width: int = SHOT_WIDTH) -> bytes:
    """整个桌面截一张，缩到 width 宽，JPEG（只在内存里）"""
    import mss
    from PIL import Image

    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[0])
    img = Image.frombytes("RGB", raw.size, raw.rgb)
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return buf.getvalue()
