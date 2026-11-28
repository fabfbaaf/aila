"""艾拉的手交给本机 Agent：Codex、Claude Code 做任务时，也能用艾拉的浏览器（打开、看、点、填、截图）和「问你一句」。

挂在派工用的同一个本机 MCP 服务上（POST /agent/bridge，只认这个会话的令牌），所以它们看到的是 mcp__aila__browser_open 这些工具。

权限还是艾拉说了算，不因为是别家的 Agent 就放松：
- 每次调用按这个任务的权限模式判断（permissions.Policy，和艾拉自己用浏览器一样：首次访问本机端口要问，只读模式不能点、不能填……）
- 要问你时在任务页弹确认卡片，卡片上的说明由代码按工具算（tool.status / preview），不用它自己的描述
- 「问你一句」只能问是或不是：卡片上写明是它问的（「Codex 问你：……」），你点「可以 / 不行」，它拿到的就是这一句
- 它的工具调用有超时（Codex 默认一分钟），所以一次最多等 WAIT 秒：你还没点，就告诉它过一会儿用同样的参数再调用；
  卡片一直留着，你点了以后它再调用就照你的回答办
浏览器每个任务一个，任务删掉、服务关掉时关上。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .tools import CodingTool, Outcome, _obj, _str

if TYPE_CHECKING:
    from .runner import Runtime
    from .session import Session

WAIT = 45.0
MAX_QUESTION = 500
ASK_USER = "ask_user"
BROWSER_PREFIX = "browser_"
NOT_DONE = {"rejected": "用户没同意，没有执行。", "timeout": "等用户确认等超时了，没有执行。"}


def ask_tool() -> CodingTool:
    async def run(args: dict[str, Any]) -> Outcome:  # 真正的问在 Hands.call 里，这里只占个位置
        return Outcome("")

    return CodingTool(
        ASK_USER,
        "向用户问一个是或不是的问题（比如「要不要删掉旧的迁移文件？」），用户在艾拉的任务页里点「可以」或「不行」。"
        "只在真的要用户拿主意时用；用户一时没回答时，过一会儿用同样的问题再调用一次。",
        _obj({"question": _str("要问用户的一句话，能用是或不是回答")}, ["question"]),
        run, lambda _: "ask_user", lambda a: str(a.get("question", ""))[:MAX_QUESTION],
    )


def browser_tools(session: "Session") -> tuple[list[CodingTool], Callable[[], Any]]:
    """这个任务自己的浏览器（和艾拉自己做任务时同一套，browsertools.py）；返回工具和关掉它的函数"""
    from .browsertools import BrowserAccess
    from .workspace import Workspace

    root = session.workdir if session.workdir.is_dir() else session.cwd
    access = BrowserAccess(Workspace(root), session.path)
    return access.tools(), access.close


def spec(tool: CodingTool) -> dict[str, Any]:
    """MCP 的工具定义"""
    return {"name": tool.name, "description": "（艾拉的工具）" + tool.description, "inputSchema": tool.parameters}


class Hands:
    def __init__(self, runtime: "Runtime", make_browser: Callable[["Session"], tuple[list[CodingTool], Callable[[], Any]]] = browser_tools) -> None:
        self.rt = runtime
        self.make_browser = make_browser
        self._browsers: dict[str, tuple[dict[str, CodingTool], Callable[[], Any]]] = {}
        # 还在等你点的卡片：（会话、工具、参数）→（卡片编号、等回答的任务）
        self._waiting: dict[tuple[str, str, str], tuple[str, asyncio.Task[str]]] = {}
        self._ask = ask_tool()
        # 你在卡片上勾了「以后都不用问」：真的执行时记进规则
        self._remember: dict[tuple[str, str], bool] = {}

    @staticmethod
    def names() -> set[str]:
        return {ASK_USER, *(f"{BROWSER_PREFIX}{n}" for n in
                            ("open", "read", "click", "type", "select", "scroll", "back", "press", "tabs", "upload", "screenshot"))}

    def specs(self, sid: str) -> list[dict[str, Any]]:
        session = self.rt.store.get(sid)
        if session is None or session.kind != "project":
            return []
        return [spec(self._ask), *(spec(t) for t in self._tools(session).values())]

    def _tools(self, session: "Session") -> dict[str, CodingTool]:
        if session.id not in self._browsers:
            tools, close = self.make_browser(session)
            self._browsers[session.id] = ({t.name: t for t in tools}, close)
        return self._browsers[session.id][0]

    async def call(self, sid: str, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        """跑一个工具：返回（给它看的结果，是不是出错了）"""
        session = self.rt.store.get(sid)
        if session is None or session.kind != "project":
            return "这个任务不能用艾拉的工具。", True
        agent = self.rt.agent(sid)
        who = getattr(getattr(agent, "engine", None), "title", "它")
        if name == ASK_USER:
            question = " ".join(str(args.get("question", "")).split())[:MAX_QUESTION]
            if not question:
                return "question 要写要问用户的话。", True
            result = await self._confirm(session, name, args, {
                "tool": ASK_USER, "kind": "question", "action": f"{who} 问你：{question}",
                "detail": question, "reason": "这是它问你的，点「可以」或「不行」回答", "can_remember": False})
            if result is None:
                return "用户还没回答。先做别的，过一会儿用同样的问题再调用 ask_user。", False
            return ("用户说：可以。" if result == "approved" else "用户说：不行。" if result == "rejected"
                    else "用户一直没回答，按不行处理。"), False
        tool = self._tools(session).get(name)
        if tool is None:
            return f"没有叫 {name} 的工具。", True
        kind = tool.kind(args)
        key = tool.permission_key(args) if tool.permission_key else ""
        policy = agent.policy
        decision = policy.decide(kind, key)
        if decision.verdict == "deny":
            return decision.reason, True
        if decision.verdict == "ask":
            result = await self._confirm(session, name, args, {
                "tool": name, "kind": kind, "action": f"让 {who}{tool.status(args)}",
                "detail": tool.preview(args) if tool.preview else json.dumps(args, ensure_ascii=False)[:2000],
                "reason": decision.reason, "can_remember": decision.can_remember})
            if result is None:
                return "在等用户在艾拉的任务页里同意。过一会儿用同样的参数再调用一次。", False
            if result != "approved":
                return NOT_DONE.get(result, "没有执行。"), True
            if decision.can_remember and self._remember.pop((sid, name), False):
                policy.remember(kind, key)
            if tool.kind(args) != kind:  # 等你点的时候页面变了
                return "确认期间页面变了，先用 browser_read 看一下再做。", True
        outcome = await tool.run(args)
        return outcome.content, not outcome.ok

    async def _confirm(self, session: "Session", name: str, args: dict[str, Any], card: dict[str, Any]) -> str | None:
        """弹卡片（同样的请求已经有一张就接着等那张），最多等 WAIT 秒；返回 approved / rejected / timeout，还没点是 None"""
        key = (session.id, name, json.dumps(args, sort_keys=True, ensure_ascii=False))
        if key not in self._waiting:
            confirms = self.rt.confirms
            pending = confirms.open()
            self._publish(session, {"type": "confirm", "id": pending.id, "call_id": f"aila-{pending.id}", **card})

            async def wait() -> str:
                try:
                    result = await confirms.wait(pending)
                finally:
                    confirms.close(pending)
                self._remember[(session.id, name)] = bool(pending.remember)
                self._publish(session, {"type": "confirm_end", "id": pending.id, "result": result,
                                        "remember": bool(pending.remember and card.get("can_remember"))})
                return result

            self._waiting[key] = (pending.id, asyncio.ensure_future(wait()))
        _, task = self._waiting[key]
        done, _ = await asyncio.wait({task}, timeout=WAIT)
        if not done:
            return None
        self._waiting.pop(key, None)
        return task.result()

    def _publish(self, session: "Session", event: dict[str, Any]) -> None:
        self.rt._publish(session.id, session.append(event))

    async def close(self, sid: str) -> None:
        found = self._browsers.pop(sid, None)
        if found:
            try:
                await found[1]()
            except Exception:
                pass

    async def shutdown(self) -> None:
        for _, task in list(self._waiting.values()):
            task.cancel()
        self._waiting.clear()
        for sid in list(self._browsers):
            await self.close(sid)


def is_hands_tool(name: str) -> bool:
    return name in Hands.names()


__all__ = ["Hands", "WAIT", "is_hands_tool"]
