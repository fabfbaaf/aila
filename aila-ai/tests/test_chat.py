import json
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from typing import Any, Literal

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.llm import MockModel, OpenAICompatibleModel, ToolCall
from app.main import ChatMessage, app, build_messages, get_model, get_registry
from app.persona import SYSTEM_PROMPT
from app.tools import SkillRegistry, Toolbox
from app.tools.search import MockSearch
from app.tools.web import web_skill


class FakeModel:
    name = "fake"

    def __init__(self, chunks: list[str], fail: Exception | None = None) -> None:
        self.chunks = chunks
        self.fail = fail
        self.received: list[dict[str, Any]] = []

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> AsyncIterator[str | ToolCall]:
        self.received = messages
        for c in self.chunks:
            yield c
        if self.fail:
            raise self.fail


def offline_registry() -> SkillRegistry:
    """不联网的技能包：假搜索；读网页时任何请求都返回 404"""
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(404)))

    async def resolve(_: str) -> list[str]:
        return ["93.184.216.34"]

    return SkillRegistry([web_skill(client, MockSearch(), resolve)])


def offline_toolbox() -> Toolbox:
    return offline_registry().toolbox()


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_registry] = offline_registry
    yield TestClient(app)
    app.dependency_overrides.clear()


def use_model(model: object) -> None:
    app.dependency_overrides[get_model] = lambda: model


def parse_sse(body: str) -> list[dict[str, str]]:
    return [json.loads(line[len("data: ") :]) for line in body.splitlines() if line.startswith("data: ")]


def test_stream_emits_text_emotion_action_and_done(client: TestClient) -> None:
    use_model(FakeModel(["[hap", "py]你好。[nod]", "很高兴见到你。"]))
    res = client.post("/chat", json={"messages": [{"role": "user", "content": "你好"}]})

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert parse_sse(res.text) == [
        {"type": "emotion", "name": "happy"},
        {"type": "text", "text": "你好。", "spoken": True},
        {"type": "action", "name": "nod"},
        {"type": "text", "text": "很高兴见到你。", "spoken": True},
        {"type": "done"},
    ]


def test_system_prompt_is_sent_first(client: TestClient) -> None:
    model = FakeModel(["好的"])
    use_model(model)
    client.post("/chat", json={"messages": [{"role": "user", "content": "在吗"}]})

    assert model.received[0]["role"] == "system"
    assert "艾拉" in model.received[0]["content"]
    assert model.received[0]["content"] == SYSTEM_PROMPT  # 日期、记忆不进系统提示词
    assert model.received[-1]["role"] == "user"
    assert model.received[-1]["content"].endswith("</背景>\n\n在吗")


def test_background_includes_past_memories_only_on_relevant_historical_questions(client: TestClient) -> None:
    """自动塞（memoryMode auto）时的挑法；默认的 core 以前的版本要她自己查（test_memory_modes.py）"""
    model = FakeModel(["知道了"])
    use_model(model)
    stamp = "2026-11-19T12:00:00Z"
    version = {"content": "用户在甲公司上班", "kind": "profile", "updatedAt": stamp, "replacedAt": stamp}
    memories = [
        {"id": "job", "content": "用户在乙公司上班", "kind": "profile", "history": [version]},
        {"id": "older-job", "content": "用户在丙公司上班", "archivedAt": stamp},
        {"id": "past-pet", "content": "用户养了一只金毛", "archivedAt": stamp},
    ]
    for question in ("我在哪上班", "我以前养过什么宠物", "提交之前检查上班记录", "我以前住在哪"):
        response = client.post("/chat", json={"messages": [{"role": "user", "content": question}], "memories": memories, "memoryMode": "auto"})
        assert response.status_code == 200
        background = model.received[-1]["content"].split("</背景>", 1)[0]
        assert "甲公司" not in background and "丙公司" not in background

    response = client.post("/chat", json={"messages": [{"role": "user", "content": "我以前在哪上班"}], "memories": memories, "memoryMode": "auto"})
    assert response.status_code == 200
    background = model.received[-1]["content"].split("</背景>", 1)[0]
    assert "乙公司" in background
    assert "以前的记忆" in background
    assert "甲公司" in background and "丙公司" in background
    assert "金毛" not in background

    facts = client.get("/memory/facts").json()["memories"]
    assert next(m for m in facts if m["id"] == "job")["history"][0]["content"] == version["content"]
    assert next(m for m in facts if m["id"] == "older-job")["archivedAt"]


def test_model_failure_becomes_error_event(client: TestClient) -> None:
    use_model(FakeModel(["说到一半"], fail=RuntimeError("boom")))
    events = parse_sse(client.post("/chat", json={"messages": [{"role": "user", "content": "hi"}]}).text)

    assert events[0] == {"type": "text", "text": "说到一半", "spoken": True}
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "unknown"


def test_last_message_must_be_from_user(client: TestClient) -> None:
    use_model(FakeModel([]))
    res = client.post("/chat", json={"messages": [{"role": "assistant", "content": "你好"}]})
    assert res.status_code == 422


def test_empty_history_is_rejected(client: TestClient) -> None:
    use_model(FakeModel([]))
    assert client.post("/chat", json={"messages": []}).status_code == 422


def test_build_messages_trims_and_merges() -> None:
    history = [
        ChatMessage(role="user", content="1"),
        ChatMessage(role="assistant", content="2"),
        ChatMessage(role="user", content="3"),
        ChatMessage(role="user", content="4"),
    ]
    # 超过 3 条时从前面丢一批（2 条），剩下的要从用户消息开始；连续两条用户消息合并
    assert build_messages(history, max_history=3)[1:] == [{"role": "user", "content": "3\n4"}]


def test_build_messages_keeps_the_prefix_stable() -> None:
    """系统提示词不带会变的东西；背景跟着最新一句；历史一次丢一批，开头隔几轮才变"""
    roles: list[Literal["user", "assistant"]] = ["user", "assistant"]
    history = [ChatMessage(role=roles[i % 2], content=f"第{i}句") for i in range(41)]
    first = build_messages(history[:21], max_history=20, context="今天是星期一")
    assert first[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert first[-1] == {"role": "user", "content": "<背景>\n今天是星期一\n</背景>\n\n第20句"}

    starts = []
    for n in range(21, 41, 2):  # 10 轮对话
        msgs = build_messages(history[:n], max_history=20, context="今天是星期二")
        assert msgs[1]["role"] == "user"
        starts.append(msgs[1]["content"])
    assert len(set(starts)) == 4  # 每次丢 5 条：10 轮里开头只换了 3 次，而不是每轮都换

    # 开头没变的两轮：除了带背景的最新一句，前面的完全一样
    a = build_messages(history[:23], max_history=20, context="x")
    b = build_messages(history[:25], max_history=20, context="x")
    assert b[: len(a) - 1] == a[:-1]


def test_health(client: TestClient) -> None:
    use_model(FakeModel([]))
    body = client.get("/health").json()
    assert body["ok"] is True
    assert body["model"] == "fake"
    assert body["tools"] == ["web_search", "read_page"]
    assert set(body["voice"]) == {"ears", "tts"}


def test_unreachable_model_is_reported_as_network_error(client: TestClient) -> None:
    # 真的发 HTTP 请求到一个没人监听的端口，验证异常归类
    settings = replace(load_settings(), llm_api_key="test-key", llm_base_url="http://127.0.0.1:9")
    use_model(OpenAICompatibleModel(settings))
    events = parse_sse(client.post("/chat", json={"messages": [{"role": "user", "content": "hi"}]}).text)
    assert events == [{"type": "error", "code": "network", "message": "连不上大模型服务"}]


def test_mock_model_goes_through_the_whole_pipeline(client: TestClient) -> None:
    use_model(MockModel(delay=0))
    events = parse_sse(client.post("/chat", json={"messages": [{"role": "user", "content": "你好"}]}).text)
    types = [e["type"] for e in events]

    assert types[0] == "emotion"
    assert "action" in types
    assert types[-1] == "done"
    assert "[" not in "".join(e.get("text", "") for e in events)
