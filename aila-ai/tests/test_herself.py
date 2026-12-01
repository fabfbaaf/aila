"""她自己这边：心情跨天延续、近况只用真的东西、写进对话的 <背景>"""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from app.herself import DAY_MOODS, THOUGHTS, Herself, Made, life_note, mood_note
from app.persona import SYSTEM_PROMPT
from app.routes.chat import Bond, ChatMessage, ChatRequest, memory_context

NOW = datetime(2026, 12, 1, 10, 30).astimezone()


def test_mood_stays_the_same_all_day_and_changes_across_days() -> None:
    morning = mood_note(NOW.replace(hour=8), None)
    assert morning == mood_note(NOW.replace(hour=23), None)
    assert any(m in morning for m in DAY_MOODS)
    days = {mood_note(NOW + timedelta(days=i), None) for i in range(20)}
    assert len(days) > 1


def test_mood_remembers_a_long_absence_and_a_late_night() -> None:
    assert "5 天没来找你" in mood_note(NOW, NOW - timedelta(days=5, hours=2))
    late = mood_note(NOW, NOW.replace(hour=2, minute=10))  # 今天凌晨两点才走，现在上午十点半
    assert "凌晨 2 点多" in late
    yesterday = mood_note(NOW, (NOW - timedelta(days=1)).replace(hour=21))
    assert "今天第一次说话" in yesterday and "凌晨" not in yesterday
    still_talking = mood_note(NOW, NOW - timedelta(minutes=3))
    assert "第一次" not in still_talking and "没来" not in still_talking


def test_life_only_mentions_real_diary_and_works() -> None:
    diary = [
        {"day": "2026-12-01", "text": "今天的还没过完。"},  # 今天的不算（还在过）
        {"day": "2026-11-30", "text": "今天和他一起修好了登录的 bug。测试全绿。"},
    ]
    works = [Made("像素时钟", (NOW - timedelta(days=1)).timestamp()), Made("很久以前的", (NOW - timedelta(days=30)).timestamp())]
    text = life_note(NOW, diary, works)
    assert "昨天的日记开头写着「今天和他一起修好了登录的 bug」" in text
    assert "「像素时钟」" in text and "很久以前" not in text
    assert any(t in text for t in THOUGHTS)
    bare = life_note(NOW, [], [])
    assert "日记" not in bare and "作品" not in bare and "在意的小事" in bare


def test_herself_keeps_the_last_talk_across_restarts(tmp_path: Path) -> None:
    first = Herself(tmp_path).note(NOW - timedelta(days=4))
    assert "没来找你" not in first
    again = Herself(tmp_path).note(NOW)  # 重启以后还记得上次是四天前
    assert "4 天没来找你" in again


def test_herself_survives_a_broken_file_and_broken_sources(tmp_path: Path) -> None:
    (tmp_path / "herself.json").write_text("{坏了", encoding="utf-8")

    def broken() -> list[dict[str, str]]:
        raise OSError("读不了")

    text = Herself(tmp_path, diary=broken).note(NOW)
    assert "你今天的心情" in text and "你这边" in text


def test_memory_context_puts_herself_after_bond() -> None:
    req = ChatRequest(messages=[ChatMessage(role="user", content="你在干嘛")], bond=Bond(days=20, talks=300))
    lines = asyncio.run(memory_context(req, None, herself="你今天的心情：平静。\n你这边：在意光标。")).splitlines()
    assert "很熟" in lines[1] and lines[2].startswith("你今天的心情") and lines[3].startswith("你这边")
    alone = asyncio.run(memory_context(ChatRequest(messages=[ChatMessage(role="user", content="嗯")]), None, herself="你这边：x。"))
    assert alone.splitlines()[1] == "你这边：x。"


def test_prompt_tells_her_how_to_use_her_own_side_and_shows_demos() -> None:
    assert "示范对话" in SYSTEM_PROMPT and "不要照抄原句" in SYSTEM_PROMPT
    assert "那里没写的事不要编" in SYSTEM_PROMPT
    assert "银紫色" not in SYSTEM_PROMPT  # 样子可以换，人设里不写死长相
