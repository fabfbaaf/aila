"""分阶段的模型：出方案、审查那一轮可以换一个模型，实现（平时、按计划做）还用编程的模型"""

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import deps
from app.main import app
from app.runtime.runner import Runtime

from .test_runtime import SHELL, Scripted, call


def named(name: str, steps: list) -> Scripted:
    model = Scripted(steps)
    model.name = name
    return model


@pytest.mark.anyio
async def test_plan_review_and_build_turns_use_their_own_models(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    (root / "a.py").write_text("x = 2\n", encoding="utf-8")  # 有改动，/review 才开得起来
    build = named("deepseek-chat", [["好"]])
    plan = named("deepseek-reasoner", [[call("propose_plan", goal="g", stages=[
        {"title": "一", "goal": "g", "verify": "v"}, {"title": "二", "goal": "g", "verify": "v"}])], ["交了"]])
    review = named("review-model", [["看过了"]])
    rt = Runtime(tmp_path / "data", lambda: build, shell=SHELL, phase_factory=lambda p: {"plan": plan, "review": review}[p])
    sid = rt.create(str(root), "ask").id
    [e async for e in rt.run(sid, "加打折", plan=True)]
    [e async for e in rt.run(sid, "", review=True)]
    [e async for e in rt.run(sid, "随便看看")]
    used = [e["model"] for e in rt.agent(sid).session.events if e["type"] == "user"]
    assert used == ["deepseek-reasoner", "review-model", "deepseek-chat"]
    await rt.shutdown()


def test_no_phase_factory_means_one_model(tmp_path: Path) -> None:
    rt = Runtime(tmp_path / "data", lambda: named("only", [["好"]]), shell=SHELL)
    assert rt._model_for({"plan_request": True}).name == "only" and rt._model_for(None).name == "only"


def test_settings_round_trip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    monkeypatch.setattr(deps, "ENV_FILE", env, raising=False)
    client = TestClient(app)
    before = client.get("/settings").json()["llm"]
    assert "coderPlanModel" in before and "coderReviewModel" in before
