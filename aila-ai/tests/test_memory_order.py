"""项目记忆的新版本一定排在它替换的那条后面：时钟不前进（Windows 上连着记两条常拿到同一个时间）也一样。
CI 上 test_project_evidence 时好时坏就是因为两条约定时间相同、排不出先后。"""
from pathlib import Path

import pytest

from app.runtime import memory as memory_module
from app.runtime.evidencetool import decision_sources
from app.runtime.memory import ProjectMemory
from app.runtime.session import SessionStore


@pytest.fixture
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memory_module.time, "time", lambda: 1_700_000_000.0)


def test_replacement_is_later_even_when_the_clock_does_not_move(tmp_path: Path, frozen_clock: None) -> None:
    root = tmp_path / "project"
    root.mkdir()
    memory = ProjectMemory(tmp_path / "notes.json")
    first, _ = memory.add(root, "安装包验收用当前 Windows 用户")
    second, _ = memory.add(root, "安装包验收暂停，等干净用户", replaces=first.id)
    third, _ = memory.add(root, "安装包验收用新建的测试用户", replaces=second.id)
    assert first.t < second.t < third.t
    assert [n.text for n in memory.history(root)] == [first.text, second.text, third.text]
    # 某个时刻有效的约定：每个时刻只有一条
    assert [n.id for n in memory.history(root, as_of=second.t)] == [second.id]


def test_decision_timeline_is_newest_first_with_a_frozen_clock(tmp_path: Path, frozen_clock: None) -> None:
    root = tmp_path / "project"
    root.mkdir()
    sessions = SessionStore(tmp_path / "sessions")
    memory = ProjectMemory(tmp_path / "notes.json")
    older, _ = memory.add(root, "安装包验收用当前 Windows 用户")
    newer, _ = memory.add(root, "安装包验收暂停，等干净用户", replaces=older.id)
    timeline = decision_sources(memory, sessions, root, "安装包验收", history=True)
    assert [s.text for s in timeline] == [newer.text, older.text]
