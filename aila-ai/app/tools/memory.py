"""「记忆」技能包：对话里当场记住、忘掉（remember / forget）。

平时她记什么由后台整理（app/memory/extract.py，每轮对话后）；用户明确说「记住……」「忘掉……」时，
等后台不够直接，用户也看不到到底记成了什么。这两个工具当场做，桌面端在对话里显示「记下了：……」并能撤销。

和提醒一样，AI 服务不存用户数据：工具只算出一个记忆操作（和 extract 返回的同一种格式），
推一个 memory 事件给桌面端，桌面端执行、同步、显示。要知道用户现在记着哪些（同一件事改原来那条、
按意思找要忘掉的），对话接口在调工具前把这次请求带来的记忆放进 RECALL。

不记的：证件号、银行卡、密码这些（memory/sensitive.py，代码判断）。「这段对话不记」时这个技能包不给大模型（routes/chat.py）。
"""

from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np

from ..memory.extract import KINDS, MAX_CONTENT, _expires
from ..memory.recall import Memory
from ..memory.sensitive import sensitive_reason
from . import Skill, Tool, emit


@dataclass
class Recall:
    """这次请求带来的记忆，和算相似度用的向量模型（没有就按字重合算）"""

    memories: list[Memory]
    embedder: Any = None
    # 记忆库（memory/store.py）和全部记忆（含以前的版本、忘掉的）：「记忆当工具」的 recall_memory 用
    store: Any = None
    everything: list[Memory] | None = None
    # 记忆笔记（memory/notes.py）：给了就连笔记一起查（memoryMode="notes"）
    notes: Any = None


RECALL: ContextVar[Recall | None] = ContextVar("aila_memory_recall", default=None)

# 相似度门槛：向量模型的余弦和字重合的比例尺度不同，分开定
SAME = {"vector": 0.93, "chars": 0.97}  # 几乎一样：已经记着了（按字算时差一个字也算新的说法）
TOPIC = {"vector": 0.8, "chars": 0.6}  # 说的是同一件事：改原来那条
FORGET = {"vector": 0.6, "chars": 0.6}  # 要忘掉的就是这条（按字算时：要忘掉的那几个字大半在这条里）
# 按字找要忘掉的那条时不算的字：「我的」「那个」这种哪句都有
FILLER = set("我你的了是在那这个把吧呢啊用户")


def _chars(a: str, b: str) -> float:
    """字重合：两句去掉「用户」以后共有的字占较长那句的比例"""
    x, y = set(a.removeprefix("用户")), set(b.removeprefix("用户"))
    return len(x & y) / max(1, len(x), len(y))


def _covers(query: str, content: str) -> float:
    """要找的那几个字（去掉「我的」这种）有多少在这条里"""
    want = set(query) - FILLER
    return len(want & set(content)) / max(1, len(want))


def ranked(text: str, memories: list[Memory], embedder: Any = None, cover: bool = False) -> tuple[str, list[tuple[Memory, float]]]:
    """按和 text 的相近程度排好的记忆（最像的在前），和用的是哪种算法。cover：按字算时看 text 被这条盖住多少（找要忘掉的）"""
    if not memories:
        return "chars", []
    if embedder is not None:
        try:
            scores = embedder.embed([m.content for m in memories]) @ embedder.embed_query(text)
            pairs = sorted(zip(memories, (float(s) for s in np.asarray(scores).ravel())), key=lambda p: -p[1])
            return "vector", pairs
        except Exception:  # noqa: BLE001  向量模型还没加载好、出错：退回字重合
            pass
    score = _covers if cover else _chars
    return "chars", sorted(((m, score(text, m.content)) for m in memories), key=lambda p: -p[1])


def clean_content(raw: Any) -> str:
    """整理成一句话；不能记的返回以「×」开头的原因（给大模型看）"""
    if not isinstance(raw, str):
        return "×要记的内容是空的。"
    text = " ".join(raw.split()).strip("。 ")
    if len(text) < 4:
        return "×太短了，写成一句完整的话（以「用户」开头）。"
    if len(text) > MAX_CONTENT:
        return f"×太长了：一条最多 {MAX_CONTENT} 个字，挑最要紧的记。"
    reason = sensitive_reason(text)
    if reason:
        return f"×这条没记：{reason}这类东西不进记忆。跟用户说一声这类不记，不用再试。"
    return text


def plan_remember(content: str, kind: str, expires: Any, memories: list[Memory], embedder: Any, now: datetime) -> tuple[dict[str, Any] | None, str]:
    """要记的一句 → 记忆操作（新加 / 改原来那条 / 已经记着了不动）和告诉大模型的话"""
    kind = kind if kind in KINDS else "other"
    when = _expires(expires, now) if kind == "event" else None
    method, pairs = ranked(content, memories, embedder)
    best, score = pairs[0] if pairs else (None, 0.0)
    if best is not None and (best.content == content or score >= SAME[method]):
        return None, f"这件事已经记着了：「{best.content}」。不用再记，简单回一句就好。"
    if best is not None and score >= TOPIC[method]:
        op = {"op": "update", "id": best.id, "content": content, "kind": kind if kind != "other" else best.kind,
              "expiresAt": when.isoformat() if when else None}
        return op, f"改好了：原来记的是「{best.content}」，现在是「{content}」。简单回一句就好。"
    op = {"op": "add", "content": content, "kind": kind, "expiresAt": when.isoformat() if when else None}
    return op, f"记下了：「{content}」。简单回一句就好，不用复述。"


def plan_forget(query: str, memories: list[Memory], embedder: Any) -> tuple[list[Memory], str]:
    """要忘掉的那件事 → 最像的一两条（第二条要和第一条差不多像）；找不到就不删"""
    method, pairs = ranked(query, memories, embedder, cover=True)
    hits = [(m, s) for m, s in pairs[:2] if s >= FORGET[method]]
    if len(hits) == 2 and hits[1][1] < hits[0][1] - 0.05:
        hits = hits[:1]
    if not hits:
        return [], "没找到相关的记忆，什么也没删。跟用户说没找到，问问具体是哪一件。"
    names = "、".join(f"「{m.content}」" for m, _ in hits)
    return [m for m, _ in hits], f"忘掉了：{names}。简单回一句就好。"


def memory_skill() -> Skill:
    async def remember(args: dict[str, Any]) -> str:
        content = clean_content(args.get("content"))
        if content.startswith("×"):
            return content[1:]
        recall = RECALL.get() or Recall([])
        op, said = plan_remember(content, str(args.get("kind", "other")), args.get("expires"), recall.memories,
                                 recall.embedder, datetime.now().astimezone())
        if op is not None:
            before = next((m.content for m in recall.memories if m.id == op.get("id")), None)
            emit({"type": "memory", "op": op, "before": before})
        return said

    async def forget(args: dict[str, Any]) -> str:
        query = " ".join(str(args.get("what", "")).split())[:MAX_CONTENT]
        if len(query) < 2:
            return "要忘掉哪件事？用一句话说清楚。"
        recall = RECALL.get() or Recall([])
        hits, said = plan_forget(query, recall.memories, recall.embedder)
        for m in hits:
            emit({"type": "memory", "op": {"op": "delete", "id": m.id}, "before": m.content})
        return said

    return Skill("memory", "记忆", "对话里当场记住、忘掉一件事（「记住我对花生过敏」「忘掉我的地址」）", [
        Tool(
            "remember",
            "用户明确要你记住一件关于他的事（「记住……」「以后别忘了……」）时用。平时聊到的事不用你记，系统会自己整理。"
            "和已经记着的是同一件事（比如搬家了）会改原来那条。密码、证件号、银行卡、验证码不记。",
            {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "一句话，以「用户」开头，30 字左右，比如「用户对花生过敏」"},
                    "kind": {"type": "string", "enum": list(KINDS),
                             "description": "profile 身份经历；preference 喜好习惯；event 有具体时间的事；other 其他"},
                    "expires": {"type": "string", "description": "kind 是 event 时：过了哪天就不用记了（YYYY-MM-DD）"},
                },
                "required": ["content"],
            },
            remember,
            lambda _: "正在记一件事",
        ),
        Tool(
            "forget",
            "用户要你忘掉某件事（「忘掉……」「别记着……」）时用：按意思找到最像的一两条删掉，找不到就不删。",
            {
                "type": "object",
                "properties": {"what": {"type": "string", "description": "要忘掉的是哪件事，用用户的话，比如「我的住址」"}},
                "required": ["what"],
            },
            forget,
            lambda _: "正在忘掉一件事",
        ),
    ])


# ---------- 记忆当工具（像 Claude 那样） ----------
#
# 自动塞（memoryMode auto）：每句话前面的 <背景> 里由程序挑好几条记忆放进去（routes/chat.py 的 memory_context）。
# 记忆当工具：<背景> 里最多一小段基本情况（默认的 core），她先理解问题，觉得要用再自己查（recall_memory），查什么词也由她定。
# 查出来的和自动塞的是同一套挑法（chat_context + past_context），再加上记忆笔记（notes、core）。
# 几种用法用同一组题比过（scripts/eval_memory_modes.py），默认 core；auto 时不给这个工具。
# 技能包菜单里能关：关了她只知道常驻的那一小段，以前的事、做过的事查不了。


def memory_lookup_skill() -> Skill:
    async def recall_memory(args: dict[str, Any]) -> str:
        import asyncio

        from ..memory.episodes import chat_context
        from ..memory.maintenance import past_context

        query = " ".join(str(args.get("query", "")).split())[:200]
        if len(query) < 2:
            return "要查什么？写几个关键词或一句话。"
        recall = RECALL.get() or Recall([])
        now = datetime.now().astimezone()

        def look() -> tuple[str, str]:
            try:
                text = chat_context(recall.store, recall.memories, query, recall.embedder, now)
            except Exception:  # noqa: BLE001  记忆库坏了：退回不查库的挑法
                text = chat_context(None, recall.memories, query, recall.embedder, now)
            return text, past_context(recall.everything or recall.memories, query, recall.embedder)

        text, past = await asyncio.to_thread(look)
        body = text.partition("\n")[2].strip()  # 第一行是今天的日期，背景里已经有了
        noted = ""
        if recall.notes is not None:
            try:
                parts = await asyncio.to_thread(recall.notes, query)
            except Exception:  # noqa: BLE001  笔记查不了就只用记忆
                parts = []
            if parts:
                noted = "整理过的记忆笔记里：\n" + "\n".join(f"- {p[:500]}" for p in parts)
        found = "\n".join(part for part in (body, past.strip(), noted) if part)
        return found or "记忆里没有和这个相关的。照实说不知道，不要编。"

    return Skill("memory_lookup", "查记忆", "她要用的时候自己去查对你的记忆：以前的事、你们一起做过的事、项目的经过", [Tool(
        "recall_memory",
        "查你对用户的长期记忆：他是谁、喜好和习惯、日程、你们以前聊过和一起做过的事、他以前的情况（比如搬家前住哪）。"
        "<背景> 里最多只有一小段基本情况，细节不在那里：用户问到他自己、你们以前的事，或者回答要看他的情况（推荐吃什么、安排时间、关心近况）时，先用它查。"
        "query 写要查的事，问以前的情况时写上「以前」。查不到就照实说不知道，不要编。",
        {"type": "object", "properties": {"query": {"type": "string", "description": "要查的事，比如「用户的猫」「上次登录 502 的问题」「以前住哪」"}},
         "required": ["query"]},
        recall_memory,
        lambda _: "正在想你说过的事",
    )])
