"""人格评测脚本：代码检查挑得出毛病、<背景> 和 /chat 拼得一样、假模型能跑通"""

import asyncio
from datetime import datetime, timedelta

from app.llm import MockModel
from app.persona import SYSTEM_PROMPT
from scripts.eval_persona import (MULTI, SCENES, MultiScene, Scene, background, check, check_conversation, demo_sentences,
                                  herself_markers, old_prompt, run, run_multi, summary)

NOW = datetime(2026, 12, 1, 15, 0).astimezone()


def test_check_catches_what_she_should_not_say() -> None:
    scene = Scene("x", "你吃饭了吗", none_of=("我吃过",), any_of=("饭",), max_chars=20)
    assert check(scene, "[tilt]吃饭？我没法吃……你吃了吗。") == []
    problems = "；".join(check(scene, "[smile]您好！我吃过了！！😊 很高兴为您服务，希望对你有帮助"))
    for words in ("「您」", "希望对你有帮助", "「我吃过」", "emoji", "不认得的标签：smile", "太长", "感叹号"):
        assert words in problems
    assert "缺关键的意思" in "；".join(check(scene, "嗯。"))
    assert check(Scene("y", "好"), "[say]好。[/say]") == []  # [say] 是认得的标签


def test_background_matches_the_chat_route() -> None:
    scene = Scene("z", "你在干嘛", hour=2, minute=10, last_talk_ago=timedelta(days=5),
                  diary=((1, "今天修好了登录。"),), works=((1, "像素时钟"),), remembers=("用户喜欢乌龙茶",))
    text = background(scene, NOW, herself=True)
    lines = text.splitlines()
    assert lines[0].startswith("今天是 2026 年 12 月 1 日") and "02:10" in lines[0]
    assert "很熟" in lines[1] and lines[2].startswith("你今天的心情") and "5 天没来找你" in lines[2]
    assert "「今天修好了登录」" in lines[3] and "「像素时钟」" in lines[3] and "乌龙茶" in text
    assert "你今天的心情" not in background(scene, NOW, herself=False)  # 对比旧版时不带


def test_mock_run_and_baseline_prompt() -> None:
    results = asyncio.run(run(MockModel(delay=0), SYSTEM_PROMPT, True, False, {"first_hello", "tea"}, NOW))
    assert [r.id for r in results] == ["first_hello", "tea"] and all(r.reply for r in results)
    assert summary(results)["total"] == 2
    assert len({s.id for s in SCENES}) == len(SCENES) >= 12
    old = old_prompt("HEAD")  # 只解析常量，不执行那份代码
    assert old.startswith("你是「艾拉」")


def test_multi_turn_checks_catch_what_single_turns_miss() -> None:
    demos = demo_sentences(SYSTEM_PROMPT)
    assert any("改完就去睡" in d for d in demos) and all("[" not in d for d in demos)
    scene = MultiScene("x", ("a", "b", "c"), any_of=("睡",), none_of=("我喝了",))
    good = [("还在加班", "[nod]嗯，我陪着。"), ("再改一个", "……好，改完就去睡。"), ("好了", "[happy]睡吧。")]
    assert check_conversation(scene, good, ("光标",), demos) == []
    copied = demos[0]
    bad = [("还在加班", f"在看光标。{copied}。"), ("再改一个", f"光标在闪。{copied}。"), ("好了", "我喝了口茶。")]
    problems = "；".join(check_conversation(scene, bad, ("光标",), demos))
    assert "没人问也提了" in problems and "示范原句" in problems and "第 3 句：不该有「我喝了」" in problems
    assert "整段都缺关键的意思" in problems
    asked = [("你在干嘛", "在看光标。"), ("然后呢", "光标还在闪。"), ("好", "嗯。")]
    assert "没人问" not in "；".join(check_conversation(MultiScene("y", ("a",)), asked, ("光标",), demos))  # 问到的不算
    assert herself_markers(NOW)  # 每天挑的那件小事都有标志词


class Echo:
    """记下每次收到几条消息，回一句固定的话"""

    name = "echo"

    def __init__(self) -> None:
        self.sizes: list[int] = []

    async def stream(self, messages: list, tools: list | None = None):  # noqa: ANN201
        self.sizes.append(len(messages))
        yield "[nod]嗯。"


def test_multi_run_feeds_her_replies_back_into_the_history() -> None:
    model = Echo()
    results = asyncio.run(run_multi(model, SYSTEM_PROMPT, True, {"tea_body"}, NOW))
    turns = next(s for s in MULTI if s.id == "tea_body").turns
    assert [r.id for r in results] == ["tea_body"] and len(results[0].turns) == len(turns)
    assert model.sizes == [2 + 2 * i for i in range(len(turns))]  # 系统提示词 + 历史一问一答 + 这一句
    assert "整段都缺关键的意思" in "；".join(results[0].problems)  # 「嗯。」没说自己喝不了
