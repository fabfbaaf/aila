"""对话里当场记住、忘掉：新加、改原来那条、已经记着、找不到不删、敏感内容不记、「这段不记」时不给工具"""

import asyncio
import json
from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient

from app import deps
from app.agent import run_agent
from app.llm import ToolCall
from app.main import app
from app.memory.extract import _clean
from app.memory.recall import Memory
from app.memory.sensitive import sensitive_reason
from app.tools import SkillRegistry
from app.tools.memory import RECALL, Recall, clean_content, memory_skill, plan_forget, plan_remember

NOW = datetime(2026, 12, 1, 15, 0).astimezone()
MEMS = [
    Memory("a", "用户住在北京"),
    Memory("b", "用户喜欢不加糖的乌龙茶", "preference"),
    Memory("c", "用户养了一只叫团子的猫", "profile"),
]


def test_sensitive_things_are_never_remembered() -> None:
    for text, kind in [
        ("用户的身份证是 11010119900307123X", "证件号"),
        ("用户的卡号 6222 0212 3456 7890 123", "银行卡号"),
        ("用户手机 13812345678", "手机号"),
        ("用户邮箱密码是 abc123", "密码"),
        ("用户的 key 是 sk-abcdefghijklmnop1234", "密钥"),
        ("刚才的验证码 4821", "验证码"),
    ]:
        assert sensitive_reason(text) == kind, text
    assert sensitive_reason("用户喜欢乌龙茶") is None and sensitive_reason("用户 2026 年搬到上海") is None
    assert _clean("用户的银行卡尾号 1234") is None  # 后台整理也走同一道
    said = clean_content("用户手机 13812345678")
    assert said.startswith("×") and "手机号" in said


def test_remember_adds_updates_or_says_it_is_known() -> None:
    op, said = plan_remember("用户对花生过敏", "profile", None, MEMS, None, NOW)
    assert op == {"op": "add", "content": "用户对花生过敏", "kind": "profile", "expiresAt": None} and "记下了" in said
    op, said = plan_remember("用户住在北京", "profile", None, MEMS, None, NOW)
    assert op is None and "已经记着了" in said
    op, said = plan_remember("用户养了一只叫团子的橘猫", "profile", None, MEMS, None, NOW)
    assert op is not None and op["op"] == "update" and op["id"] == "c" and "原来记的是" in said
    op, _ = plan_remember("用户周五下午去体检", "event", "2026-12-05", MEMS, None, NOW)
    assert op is not None and op["expiresAt"].startswith("2026-12-05T23:59:59")
    op, _ = plan_remember("用户喜欢跑步", "weird", "2026-12-05", MEMS, None, NOW)
    assert op is not None and op["kind"] == "other" and op["expiresAt"] is None  # 不是 event 不带过期


def test_forget_finds_the_closest_or_deletes_nothing() -> None:
    hits, said = plan_forget("乌龙茶", MEMS, None)
    assert [m.id for m in hits] == ["b"] and "忘掉了" in said
    hits, said = plan_forget("我的银行账户", MEMS, None)
    assert hits == [] and "没找到" in said


class FakeEmbedder:
    """按关键词给向量：同一个话题的句子向量一样"""

    TOPICS = ("住", "茶", "猫")

    def _vec(self, text: str) -> list[float]:
        v = [1.0 if t in text else 0.0 for t in self.TOPICS] + [0.5 if "上海" in text else 0.0, 0.1]  # 同话题、细节不同
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]

    def embed(self, texts: list[str]) -> Any:
        import numpy as np

        return np.array([self._vec(t) for t in texts])

    def embed_query(self, text: str) -> Any:
        import numpy as np

        return np.array(self._vec(text))


def test_vector_matching_updates_the_same_topic() -> None:
    op, _ = plan_remember("用户搬到上海住了", "profile", None, MEMS, FakeEmbedder(), NOW)
    assert op is not None and op["op"] == "update" and op["id"] == "a"
    hits, _ = plan_forget("我住哪", MEMS, FakeEmbedder())
    assert [m.id for m in hits] == ["a"]


class Scripted:
    """先调一个工具，再说一句话"""

    name = "scripted"

    def __init__(self, call: ToolCall) -> None:
        self.call = call
        self.turn = 0

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> Any:
        self.turn += 1
        if self.turn == 1:
            yield self.call
        else:
            yield "[nod]好。"


def _run(call: ToolCall) -> list[dict[str, Any]]:
    async def go() -> list[dict[str, Any]]:
        RECALL.set(Recall(MEMS))
        toolbox = SkillRegistry([memory_skill()]).toolbox()
        return [e async for e in run_agent(Scripted(call), [{"role": "user", "content": "x"}], toolbox, None, frozenset())]

    return asyncio.run(go())


def test_the_tools_push_memory_events_instead_of_a_plain_step() -> None:
    events = _run(ToolCall("1", "remember", json.dumps({"content": "用户对花生过敏", "kind": "profile"})))
    memory = [e for e in events if e.get("type") == "memory"]
    assert memory == [{"type": "memory", "op": {"op": "add", "content": "用户对花生过敏", "kind": "profile", "expiresAt": None},
                       "before": None}]
    assert not [e for e in events if e.get("type") == "step"]  # 不再多一条「记一件事」
    events = _run(ToolCall("2", "forget", json.dumps({"what": "乌龙茶"})))
    assert [e for e in events if e.get("type") == "memory"] == [
        {"type": "memory", "op": {"op": "delete", "id": "b"}, "before": "用户喜欢不加糖的乌龙茶"}]
    events = _run(ToolCall("3", "remember", json.dumps({"content": "用户的密码是 123456"})))
    assert not [e for e in events if e.get("type") == "memory"]


def test_chat_route_lets_remember_see_current_memories() -> None:
    """走完整的 /chat（心跳包着生成器）：已经记着的不再加一条"""
    from app.llm import MockModel

    app.dependency_overrides[deps.get_model] = lambda: MockModel(delay=0)
    try:
        client = TestClient(app)
        body = {"messages": [{"role": "user", "content": "记住我对花生过敏"}]}
        fresh = client.post("/chat", json=body).text
        known = client.post("/chat", json={**body, "memories": [{"id": "m1", "content": "用户对花生过敏", "kind": "profile"}]}).text
    finally:
        app.dependency_overrides.clear()
    assert '"type": "memory"' in fresh and "用户对花生过敏" in fresh
    assert '"type": "memory"' not in known


def test_off_record_request_has_no_memory_tools_and_no_digest(monkeypatch: Any) -> None:
    seen: list[list[str]] = []
    digested: list[list[str]] = []

    class Spy:
        name = "spy"

        async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> Any:
            seen.append([t["function"]["name"] for t in tools or []])
            yield "嗯。"

    app.dependency_overrides[deps.get_model] = lambda: Spy()
    monkeypatch.setattr(deps.digester, "schedule", lambda model, store, lines: digested.append([l.content for l in lines]))
    try:
        client = TestClient(app)
        history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"第{i}句", "private": i < 4} for i in range(200)]
        history[0]["content"] = [{"type": "text", "text": "第0句"}, {
            "type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA=="}, "ocr": "不记的图片文字",
        }]
        history[-1] = {"role": "user", "content": "这段别记", "private": True}
        assert client.post("/chat", json={"messages": history}).status_code == 200
        history[-1] = {"role": "user", "content": "现在记吧", "private": False}
        assert client.post("/chat", json={"messages": history}).status_code == 200
    finally:
        app.dependency_overrides.clear()
    assert "remember" not in seen[0] and "forget" not in seen[0]
    assert "remember" in seen[1]
    assert digested and all("第0句" not in d and "第3句" not in d for d in digested)  # 不记的那几句不写进摘要
    assert all("不记的图片文字" not in "\n".join(d) for d in digested)
    assert any("第4句" in d for d in digested)
