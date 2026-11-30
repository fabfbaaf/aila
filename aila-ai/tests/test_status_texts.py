"""设置页上的几处状态文字：语音模型没下载时说人话；本机 Agent 不能用的原因和办法在英文界面也是英文"""

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import deps
from app.deps import VOICE_MODEL_MISSING, load_error_text
from app.i18n import localize, localize_agent
from app.main import app
from app.routes import agent as agent_route
from app.runtime.localagents import ENGINES, detect


def test_missing_voice_model_files_become_a_plain_instruction() -> None:
    raw = RuntimeError("Load model from C:\\aila\\models\\vits-melo-tts-zh_en\\model.onnx failed. File doesn't exist")
    assert load_error_text("tts", raw) == VOICE_MODEL_MISSING
    assert load_error_text("ears", FileNotFoundError("tokens.txt")) == VOICE_MODEL_MISSING
    # 别的错照原样（还要靠它查问题），向量模型的错也不套语音的话
    assert load_error_text("tts", ValueError("AILA_TTS_ENGINE 只能是 melo")) == "AILA_TTS_ENGINE 只能是 melo"
    assert load_error_text("embed", FileNotFoundError("x")) == "x"


def test_load_keeps_service_running_and_records_the_plain_text() -> None:
    def broken() -> None:
        raise RuntimeError("Load model from /m/model.onnx failed. File doesn't exist")

    assert deps._load("tts", broken) is None
    assert deps.status["tts"] == VOICE_MODEL_MISSING


def nothing_installed(_: str) -> None:
    return None


@pytest.fixture
def english(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deps, "settings", replace(deps.settings, language="en"))


def test_every_local_agent_problem_and_hint_has_english(english: None, tmp_path: Path) -> None:
    # 什么都没装：每个都是「没找到 X」+ 安装说明；再按「还没登录」的样子把登录提示也查一遍
    agents = [localize_agent(a.to_dict()) for a in detect(tmp_path, which=nothing_installed, local_app_data=str(tmp_path), include_profiles=True)]
    assert agents
    for a in agents:
        assert a["problem"] and not any("\u4e00" <= ch <= "\u9fff" for ch in a["problem"]), a["problem"]
        for h in a["hints"]:
            assert not any("\u4e00" <= ch <= "\u9fff" for ch in h), h
    for e in ENGINES.values():
        for text in (f"{e.title} 还没登录", e.login_hint, e.install_hint):
            assert localize(text, "en") != text, text


def test_local_agents_route_follows_language(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(agent_route, "detect", lambda data_dir, include_profiles=False: detect(tmp_path, which=nothing_installed, local_app_data=str(tmp_path)))
    client = TestClient(app)
    monkeypatch.setattr(deps, "settings", replace(deps.settings, language="en"))
    first = client.get("/agent/local").json()[0]
    assert first["problem"].endswith("not found")
    monkeypatch.setattr(deps, "settings", replace(deps.settings, language="zh"))
    assert client.get("/agent/local").json()[0]["problem"].startswith("没找到")


def test_localize_agent_leaves_chinese_alone_and_does_not_mutate(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = {"problem": "Codex 还没登录", "hints": ["在终端里运行 codex login，用 ChatGPT 账号登录"]}
    monkeypatch.setattr(deps, "settings", replace(deps.settings, language="zh"))
    assert localize_agent(agent) is agent
    monkeypatch.setattr(deps, "settings", replace(deps.settings, language="en"))
    out = localize_agent(agent)
    assert out == {"problem": "Codex isn't signed in", "hints": ["Run codex login in a terminal and sign in with your ChatGPT account"]}
    assert agent["problem"] == "Codex 还没登录"
