"""对话：/chat（流式回复）、/chat/confirm（回答工具确认）、/memory/extract（整理记忆）、/skills（技能包）、/health"""

import asyncio
import json
import logging
import secrets
from collections.abc import AsyncIterator
from functools import lru_cache
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from .. import deps
from ..agent import run_agent
from ..confirm import Confirmations
from ..extension_extras import motions_prompt
from ..deps import get_confirmations, get_embedder, get_memory_store, get_model, get_registry, status
from ..llm import ChatModel, ImageToolResult, Message, classify_error
from ..memory import Memory, Turn
from ..memory.extract import extract_turn
from ..discoveries import Discoveries, mock_topics
from .discoveries import get_discoveries
from ..memory.episodes import Line, chat_context, latest_summary
from ..memory.chats import ChatIndexIn
from ..memory.maintenance import Change, maintenance, past_context
from ..memory.recall import MemoryVersion, active
from ..memory.store import EPISODE, MemoryStore, version_json
from ..persona import bond_note, read_profile, system_prompt
from ..brain import SERVER_NAME as BRAIN_SERVER, BrainError
from ..runtime.localagents import LocalAgentError
from ..i18n import localize, localize_event
from ..sse import with_heartbeat
from ..tools import SkillRegistry
from ..tools.memory import RECALL, Recall
from ..memory.recall import describe
from ..memory.notes import core_summary, search_notes
from ..vision import ChatContent, ImagePart, apply_image_budget, as_text, chat_accepts_images, join_content, load_chat_image, prepare_image

log = logging.getLogger("aila")
router = APIRouter()


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: ChatContent
    # 「这段对话不记」时说的（桌面端标）：不写进对话摘要；最新一句是的话，这次不给记忆工具
    private: bool = False


class MemoryVersionIn(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    kind: str
    expiresAt: datetime | None = None
    updatedAt: datetime
    replacedAt: datetime

    def to_version(self) -> MemoryVersion:
        return MemoryVersion(self.content, self.kind, _aware(self.expiresAt), self.updatedAt.astimezone(),
                             self.replacedAt.astimezone())


class MemoryIn(BaseModel):
    """桌面端保存的一条记忆（云端同步过来的）"""

    id: str = Field(min_length=1, max_length=64)
    content: str = Field(min_length=1, max_length=500)
    kind: str = "other"
    expiresAt: datetime | None = None
    updatedAt: datetime | None = None
    archivedAt: datetime | None = None
    history: list[MemoryVersionIn] = Field(default_factory=list, max_length=50)

    def to_memory(self) -> Memory:
        return Memory(self.id, self.content, self.kind, _aware(self.expiresAt), _aware(self.updatedAt),
                      _aware(self.archivedAt), tuple(v.to_version() for v in self.history))


class Bond(BaseModel):
    """认识第几天（从 0 算）、对方说过几句"""

    days: int = Field(ge=0, le=100_000)
    talks: int = Field(ge=0, le=10_000_000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=200)
    # 她记得的所有事：这里挑出和这次话题相关的几条放进提示词
    memories: list[MemoryIn] = Field(default_factory=list, max_length=2000)
    # 用户对技能包的开关（覆盖默认值），比如 {"web": false, "mcp:time": true}
    skills: dict[str, bool] = Field(default_factory=dict)
    # 认识多久了（桌面端算）：她按这个决定拘谨还是放松（persona.bond_note）
    bond: Bond | None = None
    # 记忆怎么用（四种用同一组题比过，见 README「记忆的几种用法」）：
    # core（默认）：背景里常驻一小段「关于你」（身份、喜好、快到的日程，memory/notes.py 的 core_summary），
    #   以前的版本、经历、项目细节她用 recall_memory 自己查，连记忆笔记一起查
    # auto：每句话前面自动带上挑好的记忆；tool：不自动带，只给 recall_memory；notes：tool 再连笔记一起查
    memoryMode: Literal["auto", "tool", "notes", "core"] = "core"
    # 仅桌面端用来移动常驻指针，不进入模型上下文。
    desktopPointer: bool = False

    @model_validator(mode="after")
    def limit_images(self) -> "ChatRequest":
        size = sum(len(p.image_url.url) for m in self.messages if isinstance(m.content, list)
                   for p in m.content if isinstance(p, ImagePart))
        if size > 24_000_000:
            raise ValueError("这段对话带的图片太大了。")
        return self


def _aware(t: datetime | None) -> datetime | None:
    return t.astimezone() if t is not None else None


def window_start(n: int, max_history: int) -> int:
    """对话窗口从第几句开始：太长时一次丢一批（max_history 的四分之一），前面的滑出窗口"""
    if n <= max_history:
        return 0
    chunk = max(2, max_history // 4)
    return -(-(n - max_history) // chunk) * chunk


def build_messages(history: list[ChatMessage], max_history: int, context: str = "", system: str = "", *, vision: bool = False) -> list[Message]:
    """固定的系统提示词 + 最近的对话；日期和记忆放在最后一句话前面的 <背景> 里。

    按 DeepSeek 的前缀缓存来排（和编程 Agent 一样）：
    - 系统提示词一个字不变（以前日期和记忆拼在里面，每次都变，后面的历史全部不命中）
    - 会变的背景只跟着最新一句：之前的对话原样不动，前缀能命中到上一句为止
    - 历史太长时一次丢一批（不是每轮丢最早的一条）：开头隔好几轮才变一次
    连续同一角色的消息合并，有些模型不接受连续两条用户消息。
    """
    recent = history[window_start(len(history), max_history):]
    while recent and recent[0].role != "user":
        recent = recent[1:]  # 截断后要从用户消息开始

    merged: list[Message] = []
    contents = apply_image_budget([m.content if m.role == "user" else as_text(m.content) for m in recent], vision)
    for m, content in zip(recent, contents):
        if merged and merged[-1]["role"] == m.role:
            merged[-1]["content"] = join_content(merged[-1]["content"], content)
        else:
            merged.append({"role": m.role, "content": content})
    if context and merged and merged[-1]["role"] == "user":
        merged[-1]["content"] = join_content(f"<背景>\n{context}\n</背景>\n", merged[-1]["content"])
    return [{"role": "system", "content": system or system_prompt()}, *merged]


async def memory_context(req: ChatRequest, embedder: Any, store: MemoryStore | None = None, herself: str = "") -> str:
    """今天的日期 + 认识多久 + 她自己的心情和近况（app/herself.py）+ 和最近几句话相关的记忆
    + 更早对话的摘要和相关的经历（记忆库里的）"""
    now = datetime.now().astimezone()
    query = "\n".join(as_text(m.content) for m in req.messages if m.role == "user")[-300:]
    memories = [m.to_memory() for m in req.memories]
    if req.memoryMode in ("tool", "notes", "core"):
        # 记忆当工具（tools/memory.py 的 recall_memory）：背景里只留日期，记忆她要用时自己查；
        # core（默认）再常驻一小段「关于你」，和最新一份对话摘要：长对话滑出窗口的那段要接得上（「接着说」），这不是查记忆
        earlier = ""
        if req.memoryMode == "core" and store is not None:
            try:
                earlier = await asyncio.to_thread(latest_summary, store)
            except Exception as err:  # 记忆库坏了也照常聊天
                log.warning("记忆库读不了：%s", err)
        context = describe([], now, earlier)
        if req.memoryMode == "core":
            core = core_summary(memories, now)
            context += f"\n\n{core}" if core else ""
    else:
        try:
            context = await asyncio.to_thread(chat_context, store, memories, query, embedder, now)
        except Exception as err:  # 记忆库坏了也照常聊天：退回到不查库的挑法
            log.warning("记忆库读不了：%s", err)
            context = await asyncio.to_thread(chat_context, None, memories, query, embedder, now)
        # 最新一句可能带图（文字和图的分段）：只拿文字去比
        context += await asyncio.to_thread(past_context, memories, as_text(req.messages[-1].content), embedder)
    # 日期是第一行，认识多久、她自己这边接在它后面
    first, _, rest = context.partition("\n")
    extra = [bond_note(req.bond.days, req.bond.talks)] if req.bond is not None else []
    if herself:
        extra.append(herself)
    if not extra:
        return context
    return "\n".join([first, *extra]) + (f"\n{rest}" if rest else "")


def herself_note() -> str:
    """她今天的心情和近况；读不了就不说（不影响聊天）"""
    try:
        return deps.get_herself().note(datetime.now().astimezone())
    except Exception as err:
        log.warning("她自己的近况读不了：%s", err)
        return ""


def sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(localize_event(event), ensure_ascii=False)}\n\n"  # 英文界面时给人看的字段换成英文


@router.get("/health")
def health(model: ChatModel = Depends(get_model), registry: SkillRegistry = Depends(get_registry)) -> dict[str, object]:
    return {
        "ok": True,
        "model": model.name,
        "tools": registry.toolbox().names,
        "voice": {"ears": status["ears"], "tts": status["tts"]},
        "embed": status["embed"],
    }


@router.get("/skills")
def skills(registry: SkillRegistry = Depends(get_registry)) -> list[dict[str, Any]]:
    """所有技能包和默认开关（桌面端右键菜单里显示）；英文界面时名字和说明换成英文"""
    return [{**s, "name": localize(s["name"]), "description": localize(s["description"])} for s in registry.describe()]


@router.post("/chat")
async def chat(
    req: ChatRequest,
    model: ChatModel = Depends(get_model),
    registry: SkillRegistry = Depends(get_registry),
    embedder: Any = Depends(get_embedder),
    confirms: Confirmations = Depends(get_confirmations),
    store: MemoryStore = Depends(get_memory_store),
) -> StreamingResponse:
    if req.messages[-1].role != "user":
        raise HTTPException(status_code=422, detail="最后一条必须是用户消息")
    deps.get_phone().remember_skills(req.skills)  # 手机上聊天也按桌面端的技能包开关来（见 app/phone）
    s = deps.settings
    # 只把浏览器状态放进这一轮的背景，固定的系统提示词继续命中前缀缓存。
    off_record = req.messages[-1].private
    skill_flags = {**req.skills, "memory": False} if off_record else dict(req.skills)
    # 记忆当工具时给她 recall_memory（auto 不给）；技能包菜单里关了也不给
    skill_flags["memory_lookup"] = req.memoryMode != "auto" and req.skills.get("memory_lookup", True)
    toolbox = await asyncio.to_thread(registry.toolbox, skill_flags)
    context = await memory_context(req, embedder, store, await asyncio.to_thread(herself_note))
    if "browser_read" in toolbox.names and deps.get_browser().is_open:
        context += "\n内置浏览器已打开。继续在网页上操作时先用 browser_read 读取当前标签页。"
    # 扩展包带的动作：系统提示词里列出来（装卸扩展时才变，平时前缀不变），标签解析也认
    motions = deps.get_extensions().motions()
    native_brain = deps.get_chat_brain()
    vision = chat_accepts_images(s, agent_image_input=native_brain.image_input if native_brain else False)
    messages = await asyncio.to_thread(
        build_messages, req.messages, s.max_history, context,
        system_prompt(s.persona_style, s.persona_call, s.persona_catchphrase, s.language, read_profile(s.data_dir))
        + motions_prompt(motions), vision=vision,
    )
    # 滑出对话窗口的那段：后台写成摘要存进记忆库（以后每次带上最新的一份）
    start = window_start(len(req.messages), s.max_history)
    if start:
        try:
            deps.digester.schedule(model, store, [Line(m.role, as_text(m.content)) for m in req.messages[:start] if not m.private])
        except Exception as err:
            log.warning("安排对话摘要失败：%s", err)
    # 对话的大脑：设置里选了本机的 Codex / Claude Code 就交给它想（app/brain.py），流程、工具、确认都不变
    brain = native_brain or model

    # 记忆工具要知道现在记着哪些（同一件事改原来那条、按意思找要忘掉的）。在这里设，不在 events() 里：
    # with_heartbeat 每一步都在新的 task 里推进生成器，生成器里设的上下文变量下一步就没了；这里设的会被那些 task 复制过去
    everything = [m.to_memory() for m in req.memories]
    notes = (lambda q: search_notes(deps.get_knowledge(), q)) if req.memoryMode in ("notes", "core") else None
    RECALL.set(Recall(active(everything, datetime.now().astimezone()), embedder, store, everything, notes))

    pointer_updates: asyncio.Queue[str] | None = asyncio.Queue() if req.desktopPointer else None

    def move_pointer(point: list[int] | None) -> None:
        if pointer_updates is not None:
            pointer_updates.put_nowait(sse({"type": "desktop_pointer", "point": point}))

    async def events() -> AsyncIterator[str]:
        try:
            chat_tools = toolbox
            if "desktop_read" in toolbox.names:
                if native_brain and native_brain.image_input is None:
                    await native_brain.models()  # 先握手，再发布工具列表
                capable = native_brain.image_input is True if native_brain else False
                if chat_accepts_images(s, agent_image_input=capable):
                    chat_tools = await asyncio.to_thread(registry.toolbox, skill_flags, vision=True)
            async for event in run_agent(brain, messages, chat_tools, confirms, frozenset(m.name for m in motions),
                                         on_pointer=move_pointer if pointer_updates is not None else None):
                yield sse(event)
            yield sse({"type": "done"})
        except (BrainError, LocalAgentError) as err:  # 本机 Agent 没登录、额度用完、断开了：原话告诉你
            log.warning("对话的大脑出错：%s", err)
            yield sse({"type": "error", "code": "unknown", "message": str(err)})
        except Exception as err:  # 出错也要告诉桌面端，让艾拉有反应，而不是一直等
            code, message = classify_error(err)
            log.warning("大模型调用失败（%s）：%s", code, err)
            yield sse({"type": "error", "code": code, "message": message})

    # 客户端断开时 Starlette 会取消这个生成器，大模型请求和工具调用也随之停止，等着的确认也作废
    # 等你确认某个操作时可能好一会儿没事件：心跳让连接不被当成断了
    return StreamingResponse(with_heartbeat(events(), updates=pointer_updates),
                             media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class ConfirmAnswer(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    approved: bool
    remember: bool = False


class OcrIn(BaseModel):
    # 粘贴进对话框的截图（PNG / JPEG 的 base64，可以带 data: 前缀）
    image: str = Field(min_length=16, max_length=12_000_000)


OCR_MAX_SIDE = 2400
OCR_MAX_CHARS = 6000


@lru_cache(maxsize=1)
def _ocr() -> Any:
    from ..screen.ocr import Ocr

    return Ocr()


def ocr_text(image: Any) -> str:
    """本机认图里的字，常见的密钥写法打码。"""
    import numpy as np
    from ..screen.detect import redact

    img = image.convert("RGB")
    if max(img.size) > OCR_MAX_SIDE:
        scale = OCR_MAX_SIDE / max(img.size)
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))))
    lines = _ocr().lines(np.asarray(img)[:, :, ::-1].copy())  # RapidOCR 要 BGR
    return redact("\n".join(lines))[:OCR_MAX_CHARS]


def prepare_paste(data: str, vision: bool) -> dict[str, str]:
    image = load_chat_image(data)
    try:
        text = ocr_text(image)
    except ImportError:
        if not vision:
            raise
        text = ""  # 能看图时，没有本机 OCR 也能把图发出去。
    return {"text": text, "image": prepare_image(image)} if vision else {"text": text}


@router.post("/chat/ocr")
async def chat_ocr(req: OcrIn) -> dict[str, str]:
    """粘贴截图在本机预处理，等用户发出消息才会调用模型。"""
    brain = deps.get_chat_brain()
    vision = chat_accepts_images(deps.settings, agent_image_input=brain.image_input if brain else False)
    try:
        return await asyncio.to_thread(prepare_paste, req.image, vision)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except ImportError as err:
        raise HTTPException(status_code=503, detail="这台电脑上认不了图里的字：缺少本地文字识别组件。") from err


@router.post("/chat/confirm")
async def chat_confirm(ans: ConfirmAnswer, confirms: Confirmations = Depends(get_confirmations)) -> dict[str, bool]:
    """用户对工具确认的回答（桌面端的「好 / 不要」）。要在事件循环里执行，所以是 async"""
    if not confirms.answer(ans.id, ans.approved, ans.remember):
        raise HTTPException(status_code=404, detail="这个确认已经结束了")
    return {"ok": True}


@router.get("/desktop/actions")
async def desktop_actions() -> list[dict[str, str]]:
    """桌面端设置回看近 30 步，仅返回动作和已打码的窗口信息。"""
    from ..desktop.session import recent_actions

    return await asyncio.to_thread(recent_actions, deps.settings.data_dir / "desktop-actions.jsonl")


class ExtractMessage(ChatMessage):
    content: str = Field(min_length=1, max_length=8000)
    id: str | None = Field(default=None, max_length=128)
    createdAt: datetime | None = None


class ExtractRequest(BaseModel):
    # 最近几轮对话（通常是刚结束的那一轮，再加上前面一两轮做上下文）
    messages: list[ExtractMessage] = Field(min_length=1, max_length=20)
    memories: list[MemoryIn] = Field(default_factory=list, max_length=2000)
    learnTopics: bool = False


@router.post("/memory/extract")
async def memory_extract(
    req: ExtractRequest,
    model: ChatModel = Depends(get_model),
    embedder: Any = Depends(get_embedder),
    discoveries: Discoveries = Depends(get_discoveries),
) -> dict[str, list[dict[str, Any]]]:
    """返回记忆要做的操作：add（新增）、update（修改，id 是原来那条）、delete（删除）。由桌面端执行并同步"""
    turns = [Turn(m.role, m.content) for m in req.messages]
    now = datetime.now().astimezone()
    memories = active([m.to_memory() for m in req.memories], now)
    watch = [
        {"line": i, "content": m.content, "id": m.id, "day": m.createdAt.astimezone().date().isoformat()}
        for i, m in enumerate(req.messages, 1)
        if req.learnTopics and m.role == "user" and m.id and m.createdAt
    ]
    try:
        ops, topics = await extract_turn(model, turns, memories, embedder, now, [m["line"] for m in watch])
        if watch:
            # 明确指令在假模型下也生效；正常情况下模型能理解更自然的说法。
            discoveries.learn(topics if hasattr(model, "complete") else mock_topics(watch), watch)
    except Exception as err:  # 大模型没连上、超时：告诉桌面端这次没整理成，它过一会儿再试（以前是当成「没什么要记的」）
        log.warning("整理记忆失败：%s", err)
        code, message = classify_error(err)
        raise HTTPException(status_code=502, detail={"code": code, "message": message}) from err
    return {"ops": ops}


class FactsIn(BaseModel):
    memories: list[MemoryIn] = Field(default_factory=list, max_length=2000)


@router.post("/memory/maintain")
async def maintain_memories(req: FactsIn, model: ChatModel = Depends(get_model)) -> dict[str, list[Change]]:
    """根据当前记忆提出整理建议。主进程持有正本，并在写入前保存快照。"""
    try:
        return {"actions": await maintenance(model, [m.to_memory() for m in req.memories], datetime.now().astimezone())}
    except Exception as err:
        log.warning("定期整理记忆失败：%s", type(err).__name__)
        code, message = classify_error(err)
        raise HTTPException(status_code=502, detail={"code": code, "message": message}) from err


@router.put("/memory/chat-index")
async def chat_index(req: ChatIndexIn) -> dict[str, int]:
    """桌面端按增量推送，索引只留在本机。"""
    try:
        changed = await asyncio.to_thread(lambda: req.sync(deps.get_chat_index()))
    except Exception as err:
        log.warning("聊天索引写不进去：%s", type(err).__name__)
        raise HTTPException(status_code=503, detail="聊天索引暂时用不了。") from err
    return {"changed": changed}


@router.post("/memory/notes")
async def memory_notes(req: FactsIn | None = None, store: MemoryStore = Depends(get_memory_store)) -> dict[str, list[str]]:
    """马上把记忆和经历整理成几篇记忆笔记放进资料库（整篇换掉上一版）。平时不用调：记忆变了会自己整理（NotesKeeper）。
    带上记忆的话先对齐到记忆库（和 PUT /memory/facts 一样），评测时这样用"""
    def work() -> list[str]:
        if req is not None and req.memories:
            store.sync_facts([m.to_memory() for m in req.memories])
        return deps.get_notes_keeper().refresh(force=True) or []

    return {"notes": await asyncio.to_thread(work)}


@router.delete("/memory/notes")
async def memory_notes_delete() -> dict[str, int]:
    """删掉记忆笔记（对比记忆的几种用法时用；那时要用 AILA_MEMORY_NOTES=off 起服务，不然记忆一变又整理出来）。
    全部忘掉不用调这个：桌面端推来空的记忆，笔记自己跟着变"""
    def work() -> int:
        from ..memory.notes import NOTES_SCOPE

        kb = deps.get_knowledge()
        ids = kb.project_documents(NOTES_SCOPE)
        for doc_id in ids:
            kb.delete(doc_id)
        kb.set_project_documents(NOTES_SCOPE, [])
        deps.get_notes_keeper().forget()
        return len(ids)

    return {"deleted": await asyncio.to_thread(work)}


@router.put("/memory/facts")
async def memory_facts(req: FactsIn, store: MemoryStore = Depends(get_memory_store)) -> dict[str, int]:
    """桌面端的全部记忆（正本在桌面端）对齐到记忆库：记忆变了、AI 服务刚启动时推一次。删掉的在这里也删掉"""
    changed = await asyncio.to_thread(store.sync_facts, [m.to_memory() for m in req.memories])
    deps.get_notes_keeper().poke()  # 记忆笔记跟着变（全部忘掉时《关于你》也跟着没了）
    return {"changed": changed, "total": len(req.memories)}


@router.get("/memory/facts")
async def memory_facts_list(store: MemoryStore = Depends(get_memory_store)) -> dict[str, list[dict[str, Any]]]:
    """记忆库里的记忆：桌面端本地的丢了（存不进文件、重启就空了）时从这里取回来，再推回来对齐"""
    facts = await asyncio.to_thread(store.facts)
    return {"memories": [{
        "id": m.id, "content": m.content, "kind": m.kind,
        "expiresAt": m.expires_at.isoformat() if m.expires_at else None,
        "updatedAt": (m.updated_at or datetime.now().astimezone()).isoformat(),
        **({"archivedAt": m.archived_at.isoformat()} if m.archived_at else {}),
        **({"history": [version_json(v) for v in m.history]} if m.history else {}),
    } for m in facts]}


@router.get("/memory/episodes")
def memory_episodes(limit: int = 100, store: MemoryStore = Depends(get_memory_store)) -> list[dict[str, Any]]:
    """她记下的经历（对话摘要、编程任务做了什么），新的在前：记忆页上给你看、给你删"""
    out = []
    for e in store.recent(EPISODE, None, max(1, min(limit, 300))):
        out.append({"id": e.id, "content": e.content, "source": e.meta.get("source", ""), "project": e.scope,
                    "at": datetime.fromtimestamp(e.updated_at).astimezone().isoformat()})
    return out


@router.delete("/memory/episodes/{entry_id}")
def memory_forget_episode(entry_id: str, store: MemoryStore = Depends(get_memory_store)) -> dict[str, bool]:
    if not store.forget_episode(entry_id):
        raise HTTPException(status_code=404, detail="没有这条")
    deps.get_notes_keeper().poke()  # 笔记里的那段也跟着删
    return {"ok": True}


@router.delete("/memory/episodes")
async def memory_forget_episodes(store: MemoryStore = Depends(get_memory_store)) -> dict[str, int]:
    deleted = await asyncio.to_thread(store.forget_episodes)
    deps.get_notes_keeper().poke()
    return {"deleted": deleted}


# ---------- 对话的大脑是本机 Agent 时：艾拉的工具用 MCP 挂给它（app/brain.py） ----------


@router.get("/chat/brain/models")
async def chat_brain_models() -> list[dict[str, Any]]:
    """对话的大脑（本机 Agent）有哪些模型：设置页的下拉。还没开过会话时它要先起来，几秒"""
    brain = deps.get_chat_brain()
    if brain is None:
        raise HTTPException(status_code=409, detail="对话的大脑现在是填的大模型，没有可选的本机模型")
    try:
        return await brain.models()
    except (BrainError, LocalAgentError) as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@router.post("/chat/bridge")
async def chat_bridge(request: Request) -> Response:
    """最小的 MCP（只回 JSON）：tools/list 是这次对话能用的工具，tools/call 交回对话流程去确认、执行"""
    brain = deps.get_chat_brain()
    auth = request.headers.get("authorization", "")
    if brain is None or not auth.lower().startswith("bearer ") or not secrets.compare_digest(auth[7:], brain.token):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        msg = await request.json()
    except ValueError:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}, status_code=400)
    if not isinstance(msg, dict):
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "batch not supported"}}, status_code=400)
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return Response(status_code=202)

    def ok(result: dict) -> JSONResponse:
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": result})

    if method == "initialize":
        return ok({"protocolVersion": params.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": BRAIN_SERVER, "title": "艾拉的工具", "version": "0.3"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": brain.specs})
    if method == "tools/call":
        args = params.get("arguments") or {}
        result = await brain.tool_call(str(params.get("name", "")), args if isinstance(args, dict) else {})
        if isinstance(result, ImageToolResult):
            header, _, data = result.image.partition(",")
            return ok({"content": [{"type": "text", "text": result.text},
                                   {"type": "image", "data": data, "mimeType": header[5:].removesuffix(";base64")}],
                       "isError": False})
        return ok({"content": [{"type": "text", "text": result}], "isError": False})
    return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})
