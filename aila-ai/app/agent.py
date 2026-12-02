"""对话主循环：大模型说话 → 需要的话调用工具 → 把结果给它 → 继续说，直到给出最终回答。

每一轮的文字都边收边解析标签、边推给桌面端，所以她会先说「我查一下」，
然后气泡里显示「正在搜索……」，查完再接着说结论。

会改东西的工具（打开网页、发消息……）执行前先推送 confirm 事件，等用户回答：
同意了才执行，不同意或者一直没回答就告诉大模型「没有执行」。

每个工具做完推一条 step 事件（做了什么、相关的网址）：对话页上每句回答下面能展开看她查了什么、读了哪些网页。
网址只取工具参数里的和结果里出现的 http(s) 地址，桌面端打开前再查一遍（只开公网地址）。
"""

import json
import re
from collections.abc import AsyncIterator
from typing import Any

from .confirm import Confirmations, Result
from .llm import ChatModel, Message, ToolCall
from .tags import Event, TagParser
from .tools import EMIT, Toolbox

# 最多调用几轮工具；最后一轮不再提供工具，逼它根据已有信息直接回答。
# 网页操作一步一轮（打开 → 搜索 → 点结果 → 看内容），所以给得比较宽
MAX_TOOL_ROUNDS = 8

# 没执行时交给大模型的话：明确告诉它别换个办法绕过去
NOT_DONE: dict[Result, str] = {
    "rejected": "用户没有同意，这个操作没有执行。不要再试，也不要换别的工具或办法去做；简单回应一句就好。",
    "timeout": "用户一直没有回应，这个操作没有执行。不要再试；简单说一句就好。",
}


async def run_agent(
    model: ChatModel, messages: list[Message], toolbox: Toolbox, confirms: Confirmations | None = None,
    extra_actions: frozenset[str] = frozenset(),
) -> AsyncIterator[Event]:
    """confirms 为 None 时没法问用户，要确认的工具一律不执行。extra_actions：扩展包带的动作名"""
    # 只往后追加，不改前面的（旧网页快照也原样留着）：每一轮发给大模型的前缀和上一轮一样，能命中缓存。
    # 一次回复最多 MAX_TOOL_ROUNDS 轮，留着旧快照多出来的那点长度，按缓存价算比改写后整段重算便宜
    convo = list(messages)
    parser = TagParser(extra_actions)

    def add_result(call: ToolCall, content: str) -> None:
        convo.append({"role": "tool", "tool_call_id": call.id, "content": content})

    for round_no in range(MAX_TOOL_ROUNDS + 1):
        tools = toolbox.specs if round_no < MAX_TOOL_ROUNDS else None
        text = ""
        calls: list[ToolCall] = []

        async for item in model.stream(convo, tools):
            if isinstance(item, ToolCall):
                calls.append(item)
            else:
                text += item
                for event in parser.feed(item):
                    yield event
        final = not calls or tools is None
        for event in parser.flush(final=final):
            yield event

        if final:
            return  # 最后一轮没给工具，个别模型还是会要，不再执行

        convo.append(_assistant_tool_message(text, calls))
        for call in calls:
            approved = False
            ask = toolbox.confirmation(call) if confirms is not None else None
            if ask is not None and confirms is not None:
                pending = confirms.open()
                try:
                    yield {"type": "confirm", "id": pending.id, "skill": ask.skill, "action": ask.action, "detail": ask.detail}
                    result = await confirms.wait(pending)
                finally:
                    confirms.close(pending)  # 回复被取消时也要清掉
                yield {"type": "confirm_end", "id": pending.id, "result": result}
                if result != "approved":
                    convo.append({"role": "tool", "tool_call_id": call.id, "content": NOT_DONE[result]})
                    continue
                approved = True
            yield {"type": "status", "text": toolbox.status(call)}
            side: list[dict[str, Any]] = []
            token = EMIT.set(side.append)
            try:
                result = await toolbox.run(call, approved)
            finally:
                EMIT.reset(token)
            add_result(call, result)
            if call.name == "search_chats":
                step = step_event(call.name, toolbox.status(call), call.arguments, result)
                refs = next((event["ids"] for event in side if event.get("type") == "chat_refs"), [])
                step.update(label=step["label"].replace("翻以前的对话", "翻了以前的对话", 1), links=[])
                if refs:
                    step["chatRefs"] = refs
                yield step
            # 记忆工具自己推「记下了：……」（桌面端显示成能撤销的一条），不再重复一条「记一件事」
            elif not any(e.get("type") == "memory" for e in side):
                yield step_event(call.name, toolbox.status(call), call.arguments, result)
            for event in side:  # 工具想告诉桌面端的事（比如打开工作窗口）
                if event.get("type") != "chat_refs":
                    yield event  # type: ignore[misc]


def _assistant_tool_message(text: str, calls: list[ToolCall]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": text,
        "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}} for c in calls
        ],
    }


STEP_LINKS = 6
_URL = re.compile(r"https?://[^\s<>\"'`)\]}，。、；：！？（）「」『』【】《》]+", re.IGNORECASE)


def step_event(name: str, status: str, arguments: str, result: str) -> dict[str, Any]:
    """一个工具做完：给对话页看的一步。label 去掉「正在」（做完了），链接先放参数里的，再放结果里出现的"""
    label = status[2:] if status.startswith("正在") else status
    links: list[str] = []
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        args = {}
    candidates = [str(args.get("url", ""))] if isinstance(args, dict) else []
    candidates += _URL.findall(result or "")
    for url in candidates:
        url = url.rstrip(".,;:!?")
        if _URL.fullmatch(url) and url not in links and len(url) <= 500:
            links.append(url)
        if len(links) >= STEP_LINKS:
            break
    return {"type": "step", "name": name, "label": label[:120], "links": links}
