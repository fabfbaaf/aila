"""本机 Agent（Codex、Claude Code）当一个编程会话的「大脑」：通过 ACP 适配器跑一轮，把它的事件翻成艾拉的事件。

任务页、终端、手机看到的还是同一种会话日志：她说的话、工具卡片（命令、改文件、读文件）、待办、确认、一轮结束。
和艾拉自己的 Agent（loop.py）的区别只在谁在想、谁在动手：这里是 Codex / Claude Code 自己的工具在干活。

权限还是艾拉说了算：
- Codex 开在只读沙箱里，并且告诉它「要改东西就请求批准」；Claude Code 开在「每次改动前都问」的模式
- 它们发来的每个批准请求都按艾拉的权限规则（permissions.Policy）决定：允许、拒绝，或者在任务页里问你
- 危险命令（删除、推送、发布……）任何模式都要问；问你时给你看的 diff、命令由这里的代码生成，不用它的描述
- 它在只读沙箱里自己跑的查看类命令不经过我们（和艾拉的「读不用问」一样）

它另外发来的几样也接上（以前丢掉了）：
- 思考过程（agent_thought_chunk）：和艾拉自己的模型一样，边想边推 reasoning_delta，记在那条 assistant 的 reasoning 里
- 它自己的斜杠命令（available_commands_update）：变了就记一条 engine_commands，任务页输入「/」时列出来；
  艾拉自己的命令（/commit 这些）同名时还是艾拉的，别的原样发给它
- 用量（usage_update：上下文用了多少、一共多大、花了多少钱）：一轮结束前记一条 engine_usage
- 它建议的下一句（prompt_suggestions_update）：一轮结束前记一条 engine_suggestions，任务页显示在输入框上面，点了填进去、不直接发
这些都只是它说的数据，不改权限，也不替你发任何东西。

续跑：ACP 会话的编号记在日志里（engine_session），艾拉重启、适配器换了进程以后用「加载会话」接着之前的上下文说；
加载时它会把以前的对话重放一遍，这些不再记进日志。
打断：取消这一轮（session/cancel），进程留着，下次接着用。
"""

from __future__ import annotations

import asyncio
import difflib
import json
import logging
import os
import re
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import acp
from acp import schema

from ..confirm import Confirmations
from .acceptance import test_command, workspace_stamp
from .localagents import ENGINES, AdapterMissing, LocalAgentError, account_home, account_provider, install_adapters, launch
from .permissions import Policy
from .session import Event, Session

# 适配器会发一些我们不处理的通知（比如登录状态 auth/status_update）：SDK 每次都打一大段错误，不是问题，不记
logging.getLogger("acp.connection").addFilter(lambda record: "auth/status_update" not in record.getMessage())

INIT_TIMEOUT = 60
SESSION_TIMEOUT = 120
MAX_OUTPUT = 20_000
MAX_DIFF = 60_000
MAX_THOUGHT = 20_000
MAX_COMMANDS = 80
MAX_SUGGESTIONS = 4

# 告诉 Codex：只读沙箱里要改东西就请求批准，不要直接放弃（不说的话它会回一句「我只有只读权限」就停了）
ASK_NOTE = (
    "（艾拉的说明：你在只读沙箱里运行，这是故意的。要改文件或者运行会写东西的命令时，照常去做，"
    "需要权限就发起批准请求，用户会在艾拉里同意或拒绝；不要因为只读就放弃。用中文回答。）\n\n"
)

# ACP 的停止原因 → 艾拉的一轮怎么结束（fold.ts 的 endText）
STOP = {"end_turn": "done", "max_tokens": "max_steps", "max_turn_requests": "max_steps", "refusal": "error",
        "cancelled": "interrupted"}

# ACP 的工具种类 → 艾拉的工具名（任务页按名字画卡片、权限按种类问）
TOOL_NAMES = {"read": "read_file", "edit": "edit_file", "delete": "edit_file", "move": "edit_file",
              "search": "search", "execute": "run_command", "fetch": "web_fetch"}
# 任务页里能换的设置（按这个顺序显示）：模型、思考深度、快速模式。权限模式、计划模式这些不给换
OPTION_CATEGORIES = ("model", "thought_level", "speed")
POLICY_KINDS = {"read": "read", "search": "read", "fetch": "web", "edit": "edit", "delete": "edit", "move": "edit",
                "execute": "command"}


class _Bridge:
    """ACP 客户端的回调：它说的话、做的事交给 ExternalAgent"""

    def __init__(self, agent: "ExternalAgent | None") -> None:
        self.agent = agent

    async def session_update(self, session_id: str, update: Any, **kw: Any) -> None:
        if self.agent is not None:
            self.agent.on_update(update)

    async def request_permission(self, session_id: str, tool_call: Any, options: list[Any], **kw: Any) -> Any:
        if self.agent is None or self.agent._loading:
            return schema.RequestPermissionResponse(outcome=schema.DeniedOutcome(outcome="cancelled"))
        return await self.agent.on_permission(tool_call, options)

    # 不提供读写文件、终端：它用自己的工具（我们没在 initialize 里声明这些能力）
    async def read_text_file(self, *a: Any, **kw: Any) -> Any:
        raise acp.RequestError.method_not_found("fs/read_text_file")

    async def write_text_file(self, *a: Any, **kw: Any) -> Any:
        raise acp.RequestError.method_not_found("fs/write_text_file")

    async def ext_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        return {}

    async def ext_notification(self, method: str, params: dict[str, Any]) -> None:
        return None


class ExternalAgent:
    """和 loop.Agent 一样给 runner 用：session、policy、turn()、repair()"""

    tools = None
    model = None
    deny_hint = ""

    def __init__(self, session: Session, engine_id: str, policy: Policy, confirms: Confirmations | None,
                 data_dir: Path, spawn: Callable[..., Any] = acp.spawn_agent_process,
                 launcher: Callable[[str, Path], tuple[str, list[str], dict[str, str]]] = launch,
                 servers: Callable[[], list[dict[str, Any]]] | None = None,
                 installer: Callable[..., Any] = install_adapters) -> None:
        if engine_id not in ENGINES:
            raise LocalAgentError(f"不认识的 Agent：{engine_id}")
        self.session = session
        self.engine = ENGINES[engine_id]
        self.policy = policy
        self.confirms = confirms
        self.data_dir = data_dir
        self._spawn = spawn
        self._launch = launcher
        self._install = installer
        # 给它挂的 MCP 服务（艾拉的派工工具，dispatch.py）：开会话、加载会话时都带上
        self._servers = servers or (lambda: [])
        self._stack: AsyncExitStack | None = None
        self._conn: Any = None
        self._sid = ""
        self._fresh = False  # 新开的 ACP 会话：第一句话前面加说明
        self._loading = False
        self._replay: list[tuple[str, str]] | None = None
        self._queue: asyncio.Queue[Event] | None = None
        self._text = ""
        self._thought = ""  # 这一步的思考过程（agent_thought_chunk）
        self._usage: dict[str, Any] | None = None  # 这一轮最后一次 usage_update
        self._suggestions: list[str] | None = None  # 这一轮最后一次 prompt_suggestions_update
        self._tools: dict[str, dict[str, Any]] = {}
        self._rejected = ""
        self._said = ""
        self._system_error = False
        self._old: set[str] = set()
        self._busy = False  # 正在做一轮
        self._lock = asyncio.Lock()  # 打开任务页时先连上（看有哪些模型）和发第一句话可能同时来

    @property
    def root(self) -> Path:
        return self.session.workdir if self.session.workdir.is_dir() else self.session.cwd

    # ---------- 一轮 ----------

    async def turn(self, text: str, extra: dict[str, Any] | None = None) -> AsyncIterator[Event]:
        yield self.session.append({"type": "user", "text": text, **(extra or {})})
        self._queue = asyncio.Queue()
        self._old.update(self._tools)  # 上一轮（可能被打断）的工具晚到的消息不算这一轮的
        self._text, self._tools, self._rejected = "", {}, ""
        self._thought, self._usage, self._suggestions = "", None, None
        self._said, self._system_error = "", False
        reason, error, error_code = "done", "", ""
        task: asyncio.Future[Any] | None = None
        try:
            await self._ensure()
            await self._apply_wanted()  # 上一轮做着的时候你换了模型：这一轮开始前换上
            self._busy = True
            model = next((o["current"] for o in self.options if o["category"] == "model"), "")
            if model:
                yield self.session.append({"type": "task_model", "model": model})
            coordination = str((extra or {}).get("collaboration_prompt", ""))
            direct = coordination or (extra or {}).get("creation_draft")
            prefix = (ASK_NOTE if self._fresh and self.engine.ask_note and not direct else "") + self._rules_note() + self._handoff_note()
            prompt = prefix + (coordination + "\n\n" if coordination else "") + text
            self._fresh = False
            task = asyncio.ensure_future(self._conn.prompt(session_id=self._sid,
                                                           prompt=[schema.TextContentBlock(type="text", text=prompt)]))
            async for event in self._drain(task):
                yield event
            result = task.result()
            reason = STOP.get(str(result.stop_reason), "done")
            if self._system_error:
                reason, error = "error", _error_text(self.engine.title, self._said)
                error_code = _quota_code(self._said)
            elif "verification required" in self._said.lower() and len(self._said.strip()) < 80:
                # Antigravity：Google 账号要先验证（服务端 403「Verify your account to continue」），它只回这一句就结束
                reason, error = "error", (f"{self.engine.title} 说要先验证你的账号：在浏览器里打开 "
                                          "https://support.google.com/accounts?p=al_alert 按提示验证，再试")
            if self._rejected:
                reason = self._rejected  # 你没同意它要做的事：和艾拉自己的一样停下等你说
        except asyncio.CancelledError:
            # 打断：让它停下这一轮（进程留着下次用），日志补完整；runner 会把补上的事件发出去
            if task is not None and not task.done():
                await self._cancel(task)
            self._close("interrupted")
            raise
        except LocalAgentError as err:
            reason, error = "error", str(err)
        except acp.RequestError as err:
            # 它常常先把真正的原因说出来（额度用完了、模型不能用），再报一个笼统的「Internal error」：用它说的
            reason, error = "error", (_error_text(self.engine.title, self._said) if self._said.strip()
                                      else _friendly(self.engine.title, str(err)))
            error_code = _quota_code(self._said) or _quota_code(str(err))
            await self.close()
        except (OSError, EOFError, ConnectionError, TimeoutError) as err:
            reason, error = "error", f"{self.engine.title} 的适配器断开了：{err}"
            await self.close()
        for event in self._close(reason, error, error_code):
            yield event

    def _rules_note(self) -> str:
        """第一句话前面：这个项目的约定（它自己不读的说明文件、艾拉的项目记忆；开任务时定下来的，runner._create_external）"""
        if sum(1 for e in self.session.events if e["type"] == "user") != 1:
            return ""
        return str(self.session.events[0].get("rules", ""))

    def _handoff_note(self) -> str:
        """换模型接着做的第一句：前面加上前情（任务页上还是只显示你说的那句）"""
        handoff = next((e for e in self.session.events if e["type"] == "handoff_in"), None)
        if handoff is None or sum(1 for e in self.session.events if e["type"] == "user") != 1:
            return ""
        return str(handoff.get("recap", "")) + "\n\n"

    async def _drain(self, task: "asyncio.Future[Any]") -> AsyncIterator[Event]:
        """它跑这一轮的同时，把回调里攒的事件一个个交出去"""
        assert self._queue is not None
        while True:
            getter = asyncio.ensure_future(self._queue.get())
            done, _ = await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                yield getter.result()
                continue
            getter.cancel()
            while not self._queue.empty():
                yield self._queue.get_nowait()
            return

    async def _cancel(self, task: "asyncio.Future[Any]") -> None:
        try:
            await self._conn.cancel(session_id=self._sid)
            await asyncio.wait_for(asyncio.shield(task), 5)
        except BaseException:
            task.cancel()

    def _close(self, reason: str, error: str = "", error_code: str = "") -> list[Event]:
        """一轮结束：把没说完的话、没结束的工具卡片补上，记一行结束"""
        self._busy = False
        events = []
        flushed = self._flush()
        if flushed:
            events.append(flushed)
        status = reason if reason in ("interrupted", "rejected", "denied", "timeout") else "error"
        for call_id, info in list(self._tools.items()):
            if not info.get("done"):
                info["done"] = True
                events.append(self.session.append({"type": "tool", "id": call_id, "name": info["name"],
                                                   "status": status, "content": "没做完就停了。"}))
        if self._usage:
            events.append(self.session.append({"type": "engine_usage", **self._usage}))
        if self._suggestions and reason == "done":
            events.append(self.session.append({"type": "engine_suggestions", "items": self._suggestions}))
        self._usage, self._suggestions = None, None
        events.append(self.session.append({"type": "turn_end", "reason": reason, **({"error": error} if error else {}),
                                           "cost": None, **({"error_code": error_code} if reason == "error" and error_code else {})}))
        return events

    def _record_commands(self, raw: Any) -> None:
        """它的斜杠命令：和上次记的不一样才记一条（日志只追加）"""
        commands = []
        for c in (raw or [])[:MAX_COMMANDS]:
            name = str(getattr(c, "name", "") or "").strip().lstrip("/")
            if not name or len(name) > 60 or not re.fullmatch(r"[\w:.-]+", name):
                continue
            hint = getattr(getattr(getattr(c, "input", None), "root", None), "hint", "") or ""
            commands.append({"name": name, "description": str(getattr(c, "description", "") or "")[:200],
                             **({"hint": str(hint)[:120]} if hint else {})})
        last = next((e for e in reversed(self.session.events) if e["type"] == "engine_commands"), None)
        if last is None and not commands:
            return
        if last is None or last.get("commands") != commands:
            self.session.append({"type": "engine_commands", "commands": commands})

    def repair(self) -> list[Event]:
        """上次没做完就断了的一轮：补完整，记成被打断"""
        return [self.session.append({"type": "turn_end", "reason": "interrupted", "cost": None})]

    async def close(self) -> None:
        stack, self._stack, self._conn = self._stack, None, None
        if stack is not None:
            try:
                await stack.aclose()
            except BaseException:  # 进程已经没了也算关上了
                pass

    # ---------- 连上适配器、开会话或接着以前的 ----------

    # ---------- 模型、思考深度、快速模式：你在任务页里换 ----------

    @property
    def options(self) -> list[dict[str, Any]]:
        """它给的、你能换的设置（日志里最近一次记的），你选过的值盖在上面（还没连上时也显示你选的）"""
        recorded = next((e["options"] for e in reversed(self.session.events) if e["type"] == "engine_options"), [])
        wanted = self._wanted()
        return [{**o, "current": wanted.get(o["id"], o["current"])} for o in recorded]

    def _wanted(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for e in self.session.events:
            if e["type"] == "engine_config":
                out[str(e["id"])] = str(e["value"])
        return out

    async def prepare(self) -> list[dict[str, Any]]:
        """连上它（还没连的话），返回能换的设置：任务页打开时要知道有哪些模型"""
        if not self._busy:
            await self._ensure()
        return self.options

    async def set_option(self, option_id: str, value: str) -> list[dict[str, Any]]:
        """换模型这类设置：记进日志（重启后接着用），连着的话马上换；正在做的这一轮做完、下一轮开始前换"""
        opt = next((o for o in self.options if o["id"] == option_id), None)
        if opt is None or value not in [c["value"] for c in opt["choices"]]:
            raise LocalAgentError("没有这个选项。")
        self.session.append({"type": "engine_config", "id": option_id, "value": value})
        if self._conn is not None and not self._busy:
            await self._apply_wanted()
        return self.options

    def _record_options(self, config_options: Any) -> None:
        recorded = next((e["options"] for e in reversed(self.session.events) if e["type"] == "engine_options"), None)
        opts = _options_of(config_options)
        if opts and opts != recorded:
            self._emit_or_keep(self.session.append({"type": "engine_options", "options": opts}))

    def _emit_or_keep(self, event: Event) -> None:
        if self._queue is not None and self._busy:
            self._queue.put_nowait(event)

    async def _apply_wanted(self) -> None:
        recorded = {o["id"]: o["current"] for o in
                    next((e["options"] for e in reversed(self.session.events) if e["type"] == "engine_options"), [])}
        for option_id, value in self._wanted().items():
            if option_id in recorded and recorded[option_id] != value:
                try:
                    res = await self._conn.set_config_option(config_id=option_id, session_id=self._sid, value=value)
                    self._record_options(getattr(res, "config_options", None))
                except acp.RequestError:
                    pass  # 它不认了（比如账号换了，没这个模型）：按它现在的

    def _mcp(self) -> list[Any]:
        return [schema.HttpMcpServer(type="http", name=s["name"], url=s["url"],
                                     headers=[schema.HttpHeader(name=h["name"], value=h["value"]) for h in s.get("headers", [])])
                for s in self._servers()]

    async def _ensure(self) -> None:
        async with self._lock:
            if self._conn is None:
                await self._connect()

    async def _connect(self) -> None:
        try:
            node, args, env = await asyncio.to_thread(self._launch, self.engine.id, self.data_dir)
        except AdapterMissing:
            event = self.session.append({"type": "note", "text":
                                        f"第一次用 {self.engine.title}：先装它的适配器（从 npm 下载，要联网，一两分钟）……"})
            if self._queue is not None:
                self._queue.put_nowait(event)
            await self._install(self.data_dir, engines=[self.engine.id])
            node, args, env = await asyncio.to_thread(self._launch, self.engine.id, self.data_dir)
        stack = AsyncExitStack()
        try:
            conn, _proc = await stack.enter_async_context(self._spawn(lambda _a: _Bridge(self), node, *args, env=env,
                                                                       cwd=str(self.root)))
            init = await asyncio.wait_for(conn.initialize(protocol_version=acp.PROTOCOL_VERSION,
                                                          client_capabilities=schema.ClientCapabilities(),
                                                          client_info=schema.Implementation(name="aila", version="0.3")),
                                          INIT_TIMEOUT)
            stored = next((e.get("id") for e in reversed(self.session.events) if e["type"] == "engine_session"), None)
            can_load = bool(getattr(getattr(init, "agent_capabilities", None), "load_session", False))
            imported = any(e["type"] == "native_import" for e in self.session.events)
            session_caps = getattr(getattr(init, "agent_capabilities", None), "session_capabilities", None)
            can_resume = getattr(session_caps, "resume", None) is not None
            if imported and not (stored and (can_load or can_resume)):
                raise LocalAgentError(f"{self.engine.title} 的适配器不支持接着原会话做。")
            if stored and can_load:
                if imported and not any(e["type"] == "native_history" for e in self.session.events):
                    self._replay = []
                self._loading = True
                try:
                    res = await asyncio.wait_for(conn.load_session(cwd=str(self.root), session_id=stored, mcp_servers=self._mcp()),
                                                 SESSION_TIMEOUT)
                finally:
                    self._loading = False
                self._sid = stored
            elif stored and imported and can_resume:
                self._loading = True
                try:
                    res = await asyncio.wait_for(conn.resume_session(cwd=str(self.root), session_id=stored, mcp_servers=self._mcp()),
                                                 SESSION_TIMEOUT)
                finally:
                    self._loading = False
                self._sid = stored
            else:
                res = await asyncio.wait_for(conn.new_session(cwd=str(self.root), mcp_servers=self._mcp()), SESSION_TIMEOUT)
                self._sid = res.session_id
                self._fresh = True
                self.session.append({"type": "engine_session", "engine": self.engine.id, "id": self._sid})
            self._conn = conn  # _configure 里要用
            self._record_options(getattr(res, "config_options", None))
            await self._configure(conn, fresh=self._fresh)
            if self._replay is not None:
                for role, text in self._replay:
                    self.session.append({"type": role, "text": text, "imported": True,
                                         **({"tool_calls": []} if role == "assistant" else {})})
                self.session.append({"type": "native_history", "messages": len(self._replay)})
                self._replay = None
        except acp.RequestError as err:
            self._conn, self._replay = None, None
            await stack.aclose()
            raise LocalAgentError(_friendly(self.engine.title, str(err))) from err
        except BaseException:
            self._conn, self._replay = None, None
            await stack.aclose()
            raise
        self._stack = stack

    async def _configure(self, conn: Any, fresh: bool) -> None:
        """先设置审批模式，再应用任务页选的模型等选项。"""
        mode = self.engine.ask_mode  # 改东西前都先请求批准的那个模式（localagents.Engine）
        if mode:
            try:
                res = await conn.set_config_option(config_id=self.engine.ask_option, session_id=self._sid, value=mode)
                self._record_options(getattr(res, "config_options", None))
            except acp.RequestError:
                if self.engine.ask_option != "mode":
                    raise
                await conn.set_session_mode(session_id=self._sid, mode_id=mode)
        startup = next((e["value"] for e in reversed(self.session.events) if e["type"] == "engine_initial_model"), "")
        model = next((o for o in self.options if o["category"] == "model"), None)
        if startup and (not model or model["id"] not in self._wanted()):
            if not model or not any(c["value"] == startup for c in model["choices"]):
                raise LocalAgentError(f"{self.engine.title} 当前账号没有模型 {startup}。")
            if model["current"] != startup:
                res = await conn.set_config_option(config_id=model["id"], session_id=self._sid, value=startup)
                self._record_options(getattr(res, "config_options", None))
            self.session.append({"type": "engine_config", "id": model["id"], "value": startup})
        if account_provider(self.engine.id) == "codex" and fresh and not startup and "model" not in self._wanted():
            wanted = codex_model(account_home(self.engine.id, self.data_dir))
            models = [c["value"] for o in self.options if o["id"] == "model" for c in o["choices"]]
            current = next((o["current"] for o in self.options if o["id"] == "model"), None)
            if wanted and wanted in models and wanted != current:
                try:
                    res = await conn.set_config_option(config_id="model", session_id=self._sid, value=wanted)
                    self._record_options(getattr(res, "config_options", None))
                except acp.RequestError:
                    pass
        await self._apply_wanted()

    # ---------- 它说的、做的 ----------

    def on_update(self, update: Any) -> None:
        kind = getattr(update, "session_update", "")
        if kind == "config_option_update":  # 它的设置变了（换了模型）：不管在不在一轮里都记
            self._record_options(getattr(update, "config_options", None))
            return
        if kind == "available_commands_update":  # 它的斜杠命令：开会话、加载会话时就会发，不管在不在一轮里都记
            self._record_commands(getattr(update, "available_commands", None))
            return
        if self._loading:
            if self._replay is not None and kind in ("user_message_chunk", "agent_message_chunk"):
                text = getattr(getattr(update, "content", None), "text", None)
                if text:
                    role = "user" if kind == "user_message_chunk" else "assistant"
                    if self._replay and self._replay[-1][0] == role:
                        self._replay[-1] = role, (self._replay[-1][1] + text)[-12000:]
                    else:
                        self._replay.append((role, text[-12000:]))
                        del self._replay[:-60]
            return
        if self._queue is None or not self._busy:
            return
        if kind == "agent_message_chunk":
            text = getattr(getattr(update, "content", None), "text", None)
            if text:
                self._text += text
                self._said = (self._said + text)[-2000:]
                self._queue.put_nowait({"type": "text_delta", "text": text})
        elif kind == "agent_thought_chunk":
            text = getattr(getattr(update, "content", None), "text", None)
            if text:
                self._thought = (self._thought + text)[-MAX_THOUGHT:]
                self._queue.put_nowait({"type": "reasoning_delta", "text": text})
        elif kind == "usage_update":
            cost = getattr(update, "cost", None)
            self._usage = {"used": int(getattr(update, "used", 0) or 0), "size": int(getattr(update, "size", 0) or 0),
                           **({"cost": float(cost.amount), "currency": str(cost.currency)} if cost is not None else {})}
        elif kind == "prompt_suggestions_update":
            self._suggestions = _suggestions(getattr(update, "suggestions", None))
        elif kind == "session_info_update":
            # Codex 这一轮出了系统错误（比如模型不能用）：它照样说「结束」，这里记下来按出错算
            meta = getattr(update, "field_meta", None) or {}
            status = ((meta.get("codex") or {}).get("threadStatus") or {}).get("type") if isinstance(meta, dict) else None
            if status == "systemError":
                self._system_error = True
        elif kind == "tool_call":
            self._tool_start(update)
        elif kind == "tool_call_update":
            self._tool_update(update)
        elif kind == "plan":
            todos = [{"content": getattr(e, "content", ""), "status": _todo_status(getattr(e, "status", ""))}
                     for e in getattr(update, "entries", []) or []]
            call_id = f"plan-{len(self.session.events)}"
            self._emit(self._flush([{"id": call_id, "name": "todo_write", "arguments": "{}"}]))
            self._emit(self.session.append({"type": "tool", "id": call_id, "name": "todo_write", "status": "ok",
                                            "content": "待办清单已更新。", "todos": todos}))

    def _emit(self, event: Event | None) -> None:
        if event is not None and self._queue is not None:
            self._queue.put_nowait(event)

    def _flush(self, calls: list[dict[str, Any]] | None = None) -> Event | None:
        """攒着的话（和这一步要调的工具）记成一条 assistant；什么都没有就不记"""
        if not self._text and not calls and not self._thought:
            return None
        text, self._text = self._text, ""
        thought, self._thought = self._thought, ""
        return self.session.append({"type": "assistant", "text": text, "tool_calls": calls or [],
                                    **({"reasoning": thought} if thought else {})})

    def _tool_start(self, update: Any) -> None:
        call_id = str(getattr(update, "tool_call_id", ""))
        if call_id in self._old:
            return
        if not call_id or call_id in self._tools:
            self._tool_update(update)
            return
        kind = _kind_of(update)
        title = _short(str(getattr(update, "title", "") or ""), self.root)
        name = TOOL_NAMES.get(kind, "run_command" if kind == "execute" else "tool")
        args = _tool_args(name, update, self.root)
        raw = getattr(update, "raw_input", None)
        snapshot = workspace_stamp(self.root) if name == "run_command" and test_command(args.get("command")) else None
        self._tools[call_id] = {"name": name, "kind": kind, "title": title, "full_title": str(getattr(update, "title", "") or ""),
                                "args": args, "output": "", "diffs": [], "raw": raw if isinstance(raw, dict) else None,
                                "test_snapshot": snapshot}
        self._emit(self._flush([{"id": call_id, "name": name, "arguments": json.dumps(args, ensure_ascii=False)}]))
        self._emit({"type": "tool_start", "id": call_id, "name": name, "status": title[:120] or self.engine.title})
        self._collect(call_id, update)

    def _tool_update(self, update: Any) -> None:
        call_id = str(getattr(update, "tool_call_id", ""))
        info = self._tools.get(call_id)
        if info is None:
            if call_id not in self._old and getattr(update, "title", None):  # 没见过开头的：当成新的一张卡片
                self._tool_start(update)
            return
        self._collect(call_id, update)
        status = str(getattr(update, "status", "") or "")
        if status in ("completed", "failed") and not info.get("done"):
            info["done"] = True
            self._emit(self.session.append(self._tool_result(call_id, info, ok=status == "completed")))

    def _collect(self, call_id: str, update: Any) -> None:
        """攒工具的输出：内容块里的文字、终端输出（Codex 放在 _meta 里）、改动（diff 块）"""
        info = self._tools[call_id]
        meta = getattr(update, "field_meta", None) or {}
        delta = (meta.get("terminal_output_delta") or {}).get("data") if isinstance(meta, dict) else None
        if delta:
            info["output"] = (info["output"] + delta)[-MAX_OUTPUT:]
        for block in getattr(update, "content", None) or []:
            if getattr(block, "type", "") == "diff":
                info["diffs"].append((str(getattr(block, "path", "")), getattr(block, "old_text", None) or "",
                                      str(getattr(block, "new_text", "") or "")))
            else:
                text = getattr(getattr(block, "content", None), "text", None)
                if text:
                    info["output"] = (info["output"] + text)[-MAX_OUTPUT:]
        exit_code = (meta.get("terminal_exit") or {}).get("exit_code") if isinstance(meta, dict) else None
        if exit_code is not None:
            info["exit_code"] = exit_code

    def _tool_result(self, call_id: str, info: dict[str, Any], ok: bool) -> Event:
        event: Event = {"type": "tool", "id": call_id, "name": info["name"], "status": "ok" if ok else "error"}
        if info["diffs"]:
            path, diff, added, removed = _unified(info["diffs"], self.root)
            event.update({"content": f"改好了 {path}（+{added} −{removed}）\n{diff}"[:MAX_DIFF], "diff": diff[:MAX_DIFF],
                          "file": path})
        elif info["name"] == "run_command":
            code = info.get("exit_code")
            head = f"退出码 {code}" if code is not None else ("做完了" if ok else "没成功")
            event.update({"content": f"{head}\n{info['output'].strip()}", "exit_code": code})
            if info.get("test_snapshot"):
                event["test_snapshot"] = info["test_snapshot"]
        else:
            event["content"] = (info["output"].strip() or info["title"] or ("做完了" if ok else "没成功"))[:MAX_OUTPUT]
        return event

    # ---------- 批准请求：按艾拉的规则 ----------

    async def on_permission(self, tool_call: Any, options: list[Any]) -> Any:
        allow = _option(options, "allow_once") or _option(options, "allow_always")
        reject = _option(options, "reject_once") or _option(options, "reject_always")
        call_id = str(getattr(tool_call, "tool_call_id", ""))
        info = self._tools.get(call_id)
        inner = _deferred(tool_call, (info or {}).get("full_title") or "")
        if inner is not None:
            tool_call = inner  # 按包在里面的真工具问，不能把所有延后加载的工具都当成一条叫 DeferExecuteTool 的命令
        kind_acp = _kind_of(tool_call, (info or {}).get("kind") or "")
        # 判断危险用完整的原文（多行命令的第二行也算）；给你看的标题才用缩短的
        full_title = str(getattr(tool_call, "title", "") or (info or {}).get("full_title") or "")
        title = _short(full_title, self.root)
        if info is None and call_id:
            self._tool_start(tool_call)
            info = self._tools.get(call_id)
        if info is not None:
            self._collect(call_id, tool_call)
        kind = POLICY_KINDS.get(kind_acp, "command")
        command = _command(tool_call, full_title) if kind == "command" else ""
        if kind == "command" and not command and info is not None:
            command = str(info["args"].get("command") or "")
        if inner is not None and kind == "command" and not _command(tool_call, ""):
            if _is_mcp(full_title):
                kind, command = "mcp", full_title.strip()  # 外部工具：按工具名问、记
            else:
                # 别的延后加载的工具（定时任务之类）：连参数一起当命令问，「以后都不用问」只放过一模一样的这次
                command = f"{full_title.strip()} {json.dumps(getattr(tool_call, 'raw_input', None) or {}, ensure_ascii=False)}"
        if _own_tool(full_title) and not _command(tool_call, "") and kind_acp not in ("edit", "delete", "move") and allow is not None:
            # 调艾拉自己给它的派工工具（dispatch.py）：本身不改东西，合并时艾拉会另外问你
            return _choose(allow)
        decision = self.policy.decide(kind, command)
        if decision.verdict == "allow" and allow is not None:
            return _choose(allow)
        if decision.verdict == "deny" or self.confirms is None or allow is None:
            why = decision.reason or "这个操作需要你确认，但现在没法问你。"
            self._emit(self.session.append({"type": "note", "text": f"没让 {self.engine.title} 做：{why}"}))
            self._rejected = "denied"
            return _choose(reject) if reject is not None else schema.RequestPermissionResponse(
                outcome=schema.DeniedOutcome(outcome="cancelled"))
        pending = self.confirms.open()
        try:
            self._emit(self.session.append({
                "type": "confirm", "id": pending.id, "call_id": call_id, "tool": (info or {}).get("name", "run_command"),
                "kind": kind, "action": _action(kind, title, info, self.root, tool_call),
                "detail": _detail(kind, command, title, info, tool_call, self.root),
                "reason": decision.reason, "can_remember": decision.can_remember,
            }))
            result = await self.confirms.wait(pending)
        finally:
            self.confirms.close(pending)
        remember = pending.remember and decision.can_remember
        self._emit(self.session.append({"type": "confirm_end", "id": pending.id, "result": result, "remember": remember}))
        if result == "approved":
            if remember:
                self.policy.remember(kind, command)
            return _choose(allow)
        self._rejected = result
        return _choose(reject) if reject is not None else schema.RequestPermissionResponse(
            outcome=schema.DeniedOutcome(outcome="cancelled"))


# ---------- 小工具 ----------


def _option(options: list[Any], kind: str) -> Any:
    return next((o for o in options if str(getattr(o, "kind", "")) == kind), None)


def _choose(option: Any) -> Any:
    return schema.RequestPermissionResponse(outcome=schema.AllowedOutcome(option_id=option.option_id, outcome="selected"))


def _suggestions(raw: Any) -> list[str]:
    """它建议的下一句：每条拼成一段文字（只要文字块）"""
    out = []
    for s in (raw or [])[:MAX_SUGGESTIONS]:
        text = "".join(str(getattr(b, "text", "") or "") for b in (getattr(s, "prompt", None) or [])).strip()
        if text:
            out.append(text[:500])
    return out


def _todo_status(status: str) -> str:
    return {"in_progress": "in_progress", "completed": "completed"}.get(str(status), "pending")


DEFER_TOOL = "DeferExecuteTool"


def _deferred(tool_call: Any, known_title: str = "") -> Any:
    """CodeBuddy 把外部工具（MCP）和不常用的工具「延后加载」：先用 ToolSearch 找，调用时标题是 DeferExecuteTool，
    真正的工具名和参数在 raw_input 的 toolName、params 里。是这种的话换成真工具（标题 = 工具名，参数 = params），不是返回 None"""
    raw = getattr(tool_call, "raw_input", None)
    title = str(getattr(tool_call, "title", "") or known_title or "")
    if title.strip() != DEFER_TOOL or not isinstance(raw, dict):
        return None
    name = raw.get("toolName")
    if not isinstance(name, str) or not name.strip():
        return None
    params = raw.get("params") if isinstance(raw.get("params"), dict) else {}
    try:
        return tool_call.model_copy(update={"title": name.strip(), "raw_input": params, "kind": None})
    except AttributeError:
        from types import SimpleNamespace
        return SimpleNamespace(tool_call_id=getattr(tool_call, "tool_call_id", ""), title=name.strip(), raw_input=params,
                               kind=None, locations=None, content=None, status=getattr(tool_call, "status", None))


def _is_mcp(title: str) -> bool:
    name = title.strip()
    return name.startswith("mcp__") or name.startswith("mcp.")


def _own_tool(title: str) -> bool:
    """是不是艾拉给它的工具（派工、浏览器、问你一句）：Codex 叫它「mcp.aila.delegate」，Claude Code 叫「mcp__aila__delegate」。
    这些在艾拉那边按艾拉的规则问过了（dispatch.py、hands.py），它这边不再问一遍"""
    from .dispatch import SERVER_NAME, TOOLS
    from .hands import Hands

    name = title.strip()
    for prefix in (f"mcp.{SERVER_NAME}.", f"mcp__{SERVER_NAME}__"):
        if name.startswith(prefix) and name[len(prefix):] in {t["name"] for t in TOOLS} | Hands.names():
            return True
    return False


def _short(title: str, root: Path) -> str:
    """卡片标题里的项目绝对路径去掉（「Read file 'C:\\…\\proj\\calc.py'」→「Read file 'calc.py'」），多行的只要第一行"""
    first = title.strip().splitlines()[0] if title.strip() else ""
    for prefix in {str(root) + "\\", str(root) + "/", root.as_posix() + "/"}:
        first = first.replace(prefix, "")
    return first


def _rel(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return path


# 有的 Agent（CodeBuddy）不报工具种类，只报 Claude Code 那一套工具名：按名字认
NAME_KINDS = {"edit": "edit", "multiedit": "edit", "write": "edit", "notebookedit": "edit",
              "bash": "execute", "bashoutput": "execute", "killshell": "execute", "powershell": "execute",
              "read": "read", "glob": "search", "grep": "search", "ls": "read",
              "webfetch": "fetch", "websearch": "fetch"}


def _kind_of(update: Any, known: str = "") -> str:
    """工具种类：它报的；没报（或者报 other）就按工具名认；都不认识是 other（按命令问）"""
    kind = str(getattr(update, "kind", "") or "")
    if kind and kind != "other":
        return kind
    if known and known != "other":
        return known
    for name in (getattr(update, "name", None), getattr(update, "title", None)):
        if name:
            found = NAME_KINDS.get(str(name).strip().split(" ")[0].split("(")[0].lower())
            if found:
                return found
    return kind or "other"


def _raw_diffs(tool_call: Any, root: Path) -> list[tuple[str, str, str]]:
    """改文件的参数（Edit 的 old_string/new_string、Write 的 content）→（路径，原文，新文）：
    它没报 diff 块时，问你用的 diff 由这里按文件现在的内容算出来"""
    raw = getattr(tool_call, "raw_input", None)
    if not isinstance(raw, dict):
        return []
    path = str(raw.get("file_path") or raw.get("path") or "")
    if not path:
        return []
    target = Path(path) if Path(path).is_absolute() else root / path
    try:
        old = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        old = ""
    if isinstance(raw.get("content"), str):
        return [(path, old, raw["content"])]
    edits = raw.get("edits") if isinstance(raw.get("edits"), list) else [raw]
    new = old
    for e in edits:
        if not isinstance(e, dict) or not isinstance(e.get("old_string"), str) or not isinstance(e.get("new_string"), str):
            return []
        new = new.replace(e["old_string"], e["new_string"]) if e.get("replace_all") else new.replace(e["old_string"], e["new_string"], 1)
    return [(path, old, new)]


def _raw_diffs_from(info: dict[str, Any] | None, root: Path) -> list[tuple[str, str, str]]:
    """批准请求里没带参数时，用工具开始时记下的参数"""
    raw = (info or {}).get("raw")
    return _raw_diffs(type("R", (), {"raw_input": raw})(), root) if isinstance(raw, dict) else []


def _tool_args(name: str, update: Any, root: Path) -> dict[str, Any]:
    title = str(getattr(update, "title", "") or "")
    locations = [str(getattr(loc, "path", "")) for loc in getattr(update, "locations", None) or []]
    raw = getattr(update, "raw_input", None)
    if not locations and isinstance(raw, dict) and (raw.get("file_path") or raw.get("path")):
        locations = [str(raw.get("file_path") or raw.get("path"))]
    first = _rel(locations[0], root) if locations else ""
    if name == "run_command":
        return {"command": _command(update, title), "description": title[:80]}
    if name in ("read_file", "edit_file"):
        return {"path": first or title}
    if name == "search":
        return {"pattern": title}
    if name == "web_fetch":
        return {"url": title}
    return {"title": title}


def _command(tool_call: Any, title: str) -> str:
    """要跑的命令原文：优先它给的参数（raw_input），没有就用标题"""
    raw = getattr(tool_call, "raw_input", None)
    if isinstance(raw, dict):
        cmd = raw.get("command") or raw.get("cmd")
        if isinstance(cmd, list):
            # Codex 有时给 ["powershell.exe", "-Command", "真正的命令"]：取最后一段
            return str(cmd[-1]) if len(cmd) >= 3 and str(cmd[-2]).lower() in ("-command", "-c", "/c") else " ".join(map(str, cmd))
        if isinstance(cmd, str):
            return cmd
    return title


def _unified(diffs: list[tuple[str, str, str]], root: Path) -> tuple[str, str, int, int]:
    """它报上来的改动（原文、新文）由这里生成 diff：给你看的不用它的描述"""
    parts, added, removed = [], 0, 0
    for path, old, new in diffs:
        rel = _rel(path, root)
        lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{rel}", f"b/{rel}", lineterm=""))
        added += sum(1 for line in lines if line.startswith("+") and not line.startswith("+++"))
        removed += sum(1 for line in lines if line.startswith("-") and not line.startswith("---"))
        parts.append("\n".join(lines))
    first = _rel(diffs[0][0], root) if diffs else ""
    return first, "\n".join(p for p in parts if p), added, removed


def _action(kind: str, title: str, info: dict[str, Any] | None, root: Path, tool_call: Any = None) -> str:
    if kind == "edit":
        # 有的 Agent（CodeBuddy）开始时不带路径，只在来问的时候带：从这次的参数里补
        raw = getattr(tool_call, "raw_input", None)
        raw_path = str(raw.get("file_path") or raw.get("path") or "") if isinstance(raw, dict) else ""
        args_path = (info or {}).get("args", {}).get("path")
        if args_path == title:
            args_path = ""
        path = args_path or (_rel(raw_path, root) if raw_path else "") or title
        return f"改 {path}"
    if kind == "command":
        return f"运行命令 {title[:80]}" if title else "运行一条命令"
    return title[:80] or "做一个操作"


def _detail(kind: str, command: str, title: str, info: dict[str, Any] | None, tool_call: Any, root: Path) -> str:
    """问你时给你看的内容：改文件是代码算出来的 diff，命令是命令原文"""
    if kind == "edit":
        diffs = (info or {}).get("diffs") or _raw_diffs(tool_call, root) or _raw_diffs_from(info, root)
        if diffs:
            return _unified(diffs, root)[1][:MAX_DIFF] or "（内容没有变化）"
        locations = [_rel(str(getattr(loc, "path", "")), root) for loc in getattr(tool_call, "locations", None) or []]
        return "要改的文件：\n" + "\n".join(locations or [title])
    if kind == "command":
        return command
    if kind == "mcp":
        raw = getattr(tool_call, "raw_input", None)
        return title + ("\n" + json.dumps(raw, ensure_ascii=False, indent=1)[:MAX_DIFF] if raw else "")
    return title


def _options_of(config_options: Any) -> list[dict[str, Any]]:
    """它给的设置里你能换的那几种（模型、思考深度、快速模式），整理成 {id, name, category, current, choices}。
    权限模式不在里面：那个由艾拉管"""
    out = []
    for opt in config_options or []:
        o = getattr(opt, "root", opt)
        category = str(getattr(o, "category", "") or "")
        if category not in OPTION_CATEGORIES or str(getattr(o, "type", "")) != "select":
            continue
        choices = []
        for v in getattr(o, "options", None) or []:
            v = getattr(v, "root", v)
            if hasattr(v, "value"):
                choices.append({"value": str(v.value), "name": str(v.name), "description": str(getattr(v, "description", "") or "")})
            for sub in getattr(v, "options", None) or []:  # 分组的选项
                choices.append({"value": str(sub.value), "name": str(sub.name), "description": str(getattr(sub, "description", "") or "")})
        if choices:
            out.append({"id": str(o.id), "name": str(o.name), "category": category, "current": str(o.current_value),
                        "choices": choices})
    out.sort(key=lambda o: OPTION_CATEGORIES.index(o["category"]))
    return out


def codex_model(home: Path | None = None) -> str:
    """你在 Codex 里设的模型（config.toml 的 model 一行）：适配器默认挑的模型 ChatGPT 账号不一定能用"""
    base = home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        for line in (base / "config.toml").read_text(encoding="utf-8").splitlines():
            m = re.match(r'\s*model\s*=\s*"([^"]+)"', line)
            if m:
                return m.group(1)
            if line.strip().startswith("["):
                break  # 只看最前面的全局设置
    except OSError:
        pass
    return ""


def _quota_code(detail: str) -> str:
    """只认适配器报出的额度错误，网络、登录和普通限流交给用户判断。"""
    detail = detail.casefold()
    markers = ("usage limit", "usage_limit_reached", "insufficient_quota", "credit balance is too low",
               "hit your limit", "quota_exceeded", "monthly limit reached")
    return "quota" if any(marker in detail for marker in markers) else ""


async def list_native(engine: str, data_dir: Path, cwd: Path, cursor: str | None = None) -> dict:
    """只查当前账号在这个目录的会话，不打开会话、不发送提示词。"""
    try:
        node, args, env = await asyncio.to_thread(launch, engine, data_dir)
    except AdapterMissing:
        await install_adapters(data_dir, engines=[engine])
        node, args, env = await asyncio.to_thread(launch, engine, data_dir)
    title = ENGINES[engine].title
    try:
        async with acp.spawn_agent_process(lambda _: _Bridge(None), node, *args, env=env, cwd=str(cwd)) as (conn, _):
            init = await asyncio.wait_for(conn.initialize(protocol_version=acp.PROTOCOL_VERSION,
                                                          client_capabilities=schema.ClientCapabilities()), INIT_TIMEOUT)
            capabilities = getattr(init, "agent_capabilities", None)
            session_caps = getattr(capabilities, "session_capabilities", None)
            if not getattr(capabilities, "load_session", False) and getattr(session_caps, "resume", None) is None:
                raise LocalAgentError(f"{title} 的适配器不支持接着原会话做。")
            if getattr(session_caps, "list", None) is None:
                return {"sessions": [], "next_cursor": None, "manual": True}
            result = await asyncio.wait_for(conn.list_sessions(cwd=str(cwd), cursor=cursor), SESSION_TIMEOUT)
            return {"sessions": [{"id": s.session_id, "title": s.title or s.session_id, "cwd": s.cwd,
                                  "updated": s.updated_at} for s in result.sessions],
                    "next_cursor": result.next_cursor, "manual": False}
    except acp.RequestError as err:
        raise LocalAgentError(_friendly(title, str(err))) from err


def _error_text(title: str, said: str) -> str:
    """Codex 把服务端的错误原样（JSON）说出来：挑出里面的 message；额度用完了单独说清楚"""
    m = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"', said)
    detail = m.group(1) if m else said.strip().splitlines()[-1] if said.strip() else "没说原因"
    if "usage limit" in detail.lower():
        return f"{title} 的额度用完了（你账号的用量上限），等它恢复或者在它那边加额度再试。它的原话：{detail[:300]}"
    if "not supported" in detail and "model" in detail:
        return f"{title} 用的模型你的账号不能用：{detail[:200]}。在 {title} 的设置里换一个模型再试。"
    return f"{title} 出错了：{detail[:300]}"


def _friendly(title: str, message: str) -> str:
    if "auth" in message.lower():
        engine = next((e for e in ENGINES.values() if e.title == title), None)
        return f"{title} 还没登录。" + (engine.login_hint if engine else "")
    return f"{title} 出错了：{message[:300]}"


__all__ = ["ASK_NOTE", "ExternalAgent", "codex_model"]
