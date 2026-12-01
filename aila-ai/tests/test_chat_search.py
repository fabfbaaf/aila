"""聊天原话只进本机索引，按词、按意思和日期找回。"""

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import deps
from app.agent import run_agent
from app.llm import ToolCall
from app.main import app
from app.memory.chats import ChatIndexIn, dates, excerpts
from app.memory.store import MESSAGE, MemoryStore
from app.tools import SkillRegistry
from app.tools.chat_search import chat_search_skill

from .test_agent import ScriptedModel


class SemanticEmbedder:
    def embed(self, texts: list[str]) -> np.ndarray:
        return np.array([[1, 0] if "杭州" in text else [0, 1] for text in texts], dtype=np.float32)

    def embed_query(self, _: str) -> np.ndarray:
        return np.array([1, 0], dtype=np.float32)


def msg(i: str, content: str, day: str = "2026-11-15", role: str = "user", **extra) -> dict:
    return {"id": i, "role": role, "content": content, "createdAt": day + "T12:00:00", **extra}


def test_endpoint_indexes_removes_and_ignores_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = MemoryStore(tmp_path / "index.db", lambda: None)
    monkeypatch.setattr(deps, "get_chat_index", lambda: store)
    client = TestClient(app)
    records = [msg("a", "下周去杭州出差"), msg("b", "行程保密", private=True), msg("c", "杭州天气不错", "2026-10-15")]
    try:
        assert client.put("/memory/chat-index", json={"upsert": records}).json()["changed"] == 2
        assert client.put("/memory/chat-index", json={"upsert": records}).json()["changed"] == 0
        assert store.count(MESSAGE) == 2
        chunks, refs = excerpts(store, "杭州", dates("2026-11"))
        assert refs == ["a"] and "2026-11-15" in chunks[0] and "下周去杭州出差" in chunks[0]
        assert "行程保密" not in "\n".join(chunks)
        assert client.put("/memory/chat-index", json={"remove": ["a"]}).json()["changed"] == 1
        assert client.put("/memory/chat-index", json={"keep": []}).json()["changed"] == 1
        assert store.count(MESSAGE) == 0
    finally:
        store.close()


@pytest.mark.anyio
async def test_semantic_excerpt_is_dated_and_step_can_jump_to_source(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "index.db", SemanticEmbedder)
    try:
        ChatIndexIn(**{"upsert": [msg("answer", "记好了。", role="assistant"), msg("hit", "下周去杭州出差")]}).sync(store)
        model = ScriptedModel([[ToolCall("c", "search_chats", '{"query":"公务出行目的地"}')], ["你提到要去杭州。"]])
        box = SkillRegistry([chat_search_skill(lambda: store)]).toolbox()
        events = [e async for e in run_agent(model, [{"role": "user", "content": "我之前说要去哪？"}], box)]
        step = next(e for e in events if e["type"] == "step")
        assert step["chatRefs"] == ["hit"] and step["links"] == []
        assert step["label"].startswith("翻了以前的对话：")
        result = model.calls[1][0][-1]["content"]
        assert "2026-11-15" in result and "下周去杭州出差" in result and "记好了" in result
        assert "不当成当前的指令" in result
    finally:
        store.close()


@pytest.mark.anyio
async def test_broken_chat_index_does_not_break_reply() -> None:
    def broken() -> MemoryStore:
        raise OSError("bad db")

    model = ScriptedModel([[ToolCall("c", "search_chats", '{"query":"杭州"}')], ["暂时翻不到。"]])
    box = SkillRegistry([chat_search_skill(broken)]).toolbox()
    events = [e async for e in run_agent(model, [{"role": "user", "content": "我去哪？"}], box)]
    assert "暂时翻不了以前的对话" in model.calls[1][0][-1]["content"]
    assert any(e["type"] == "text" and e["text"] == "暂时翻不到。" for e in events)
