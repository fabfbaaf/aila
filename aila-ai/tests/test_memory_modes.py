"""记忆的两种用法：自动塞（每句话前面带上挑好的几条）、当工具（背景里不放，她自己用 recall_memory 查）"""

import json
from datetime import datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from app import deps
from app.llm import ToolCall
from app.main import app

NOW = datetime.now().astimezone()
MEMORIES = [
    {"id": "a", "content": "用户养了一只叫团子的橘猫", "kind": "profile"},
    {"id": "b", "content": "用户住在杭州", "kind": "profile",
     "history": [{"content": "用户住在南京", "kind": "profile", "updatedAt": (NOW - timedelta(days=90)).isoformat(),
                  "replacedAt": (NOW - timedelta(days=60)).isoformat()}]},
    {"id": "c", "content": "用户不吃香菜", "kind": "preference"},
]


class Spy:
    """记下每次收到的消息和工具；第一次按剧本调一个工具，之后说一句话"""

    name = "spy"

    def __init__(self, call: ToolCall | None = None) -> None:
        self.call = call
        self.seen: list[tuple[list[dict[str, Any]], list[str]]] = []

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> Any:
        self.seen.append(([dict(m) for m in messages], [t["function"]["name"] for t in tools or []]))
        if self.call is not None and len(self.seen) == 1:
            yield self.call
        else:
            yield "嗯。"


def chat(model: Spy, text: str, mode: str | None) -> str:
    app.dependency_overrides[deps.get_model] = lambda: model
    try:
        body: dict[str, Any] = {"messages": [{"role": "user", "content": text}], "memories": MEMORIES}
        if mode:
            body["memoryMode"] = mode
        return TestClient(app).post("/chat", json=body).text
    finally:
        app.dependency_overrides.clear()


def test_auto_mode_puts_memories_in_the_background_and_has_no_lookup_tool() -> None:
    model = Spy()
    chat(model, "我的猫叫什么", "auto")
    messages, tools = model.seen[0]
    assert "团子" in str(messages[-1]["content"])
    assert "recall_memory" not in tools


def test_default_is_core() -> None:
    """默认是第四种（笔记 + 常驻小结）：桌面端、手机都不用带 memoryMode"""
    model = Spy()
    chat(model, "我的猫叫什么", None)
    messages, tools = model.seen[0]
    assert "团子" in str(messages[-1]["content"]) and "recall_memory" in tools


def test_tool_mode_keeps_the_background_clean_and_lets_her_look_up() -> None:
    model = Spy(ToolCall("1", "recall_memory", json.dumps({"query": "用户的猫"}, ensure_ascii=False)))
    out = chat(model, "我的猫叫什么", "tool")
    first, tools = model.seen[0]
    assert "recall_memory" in tools
    assert "团子" not in str(first[-1]["content"]) and "今天是" in str(first[-1]["content"])  # 背景里只有日期
    second, _ = model.seen[1]
    result = next(m for m in second if m.get("role") == "tool")
    assert "团子" in str(result["content"])  # 她查到了
    assert '"type": "done"' in out


def test_lookup_finds_past_versions_when_asked_about_the_past() -> None:
    model = Spy(ToolCall("1", "recall_memory", json.dumps({"query": "我以前住在哪"}, ensure_ascii=False)))
    chat(model, "我以前住哪来着", "tool")
    result = next(m for m in model.seen[1][0] if m.get("role") == "tool")
    assert "南京" in str(result["content"])


def test_core_mode_keeps_a_short_summary_and_still_lets_her_look_up() -> None:
    """常驻一小段：身份、喜好在背景里（不爱调工具的模型也知道你不吃香菜）；以前的版本不在，要她自己查"""
    model = Spy()
    chat(model, "晚饭点外卖要注意什么", "core")
    messages, tools = model.seen[0]
    background = str(messages[-1]["content"])
    assert "不吃香菜" in background and "团子" in background and "recall_memory" in tools
    assert "南京" not in background  # 以前的版本不常驻
