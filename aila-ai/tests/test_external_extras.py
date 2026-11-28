"""本机 Agent 另外发来的几样（以前丢掉了）：思考过程、它的斜杠命令、用量、建议的下一句"""

import asyncio
from pathlib import Path

from acp import schema

from .test_external_agent import Harness


def text(t: str) -> schema.TextContentBlock:
    return schema.TextContentBlock(type="text", text=t)


def commands(*names: str) -> schema.AvailableCommandsUpdate:
    return schema.AvailableCommandsUpdate(session_update="available_commands_update", available_commands=[
        schema.AvailableCommand(name=n, description=f"{n} 的说明",
                                input=schema.AvailableCommandInput(root=schema.UnstructuredCommandInput(hint="写点什么")) if n == "review" else None)
        for n in names])


def test_thinking_is_streamed_and_kept_on_the_message(tmp_path: Path) -> None:
    script = [("update", schema.AgentThoughtChunk(session_update="agent_thought_chunk", content=text("先看看 "))),
              ("update", schema.AgentThoughtChunk(session_update="agent_thought_chunk", content=text("calc.py"))),
              ("say", "改好了。")]
    h = Harness(tmp_path, "ask", script)
    events = asyncio.run(h.turn("做"))
    assert [e["text"] for e in events if e["type"] == "reasoning_delta"] == ["先看看 ", "calc.py"]
    said = next(e for e in h.session.events if e["type"] == "assistant")
    assert said["text"] == "改好了。" and said["reasoning"] == "先看看 calc.py"


def test_usage_and_suggestions_are_recorded_before_the_turn_ends(tmp_path: Path) -> None:
    usage = schema.UsageUpdate(session_update="usage_update", used=12000, size=200000, cost=schema.Cost(amount=0.12, currency="USD"))
    tips = schema.SessionUpdatePromptSuggestionsUpdate(session_update="prompt_suggestions_update", suggestions=[
        schema.PromptSuggestion(prompt=[text("跑一下测试")]), schema.PromptSuggestion(prompt=[text("")])])
    h = Harness(tmp_path, "ask", [("update", usage), ("say", "好"), ("update", tips)])
    asyncio.run(h.turn("做"))
    kinds = [e["type"] for e in h.session.events]
    assert kinds[-3:] == ["engine_usage", "engine_suggestions", "turn_end"]
    assert h.session.events[-3] | {} == {**h.session.events[-3], "used": 12000, "size": 200000, "cost": 0.12, "currency": "USD"}
    assert h.session.events[-2]["items"] == ["跑一下测试"]


def test_commands_are_recorded_only_when_they_change(tmp_path: Path) -> None:
    h = Harness(tmp_path, "ask", [("update", commands("review", "bad name!", "init")), ("say", "好")])
    asyncio.run(h.turn("做"))
    found = [e for e in h.session.events if e["type"] == "engine_commands"]
    assert found[-1]["commands"] == [{"name": "review", "description": "review 的说明", "hint": "写点什么"},
                                     {"name": "init", "description": "init 的说明"}]
    h.agent.on_update(commands("review", "bad name!", "init"))
    h.agent.on_update(commands("review", "init"))  # 一样的（坏名字不算）：不再记
    assert len([e for e in h.session.events if e["type"] == "engine_commands"]) == 1
    h.agent.on_update(commands("compact"))
    assert [e for e in h.session.events if e["type"] == "engine_commands"][-1]["commands"][0]["name"] == "compact"
