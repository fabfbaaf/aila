"""一份项目约定给所有 Agent（prompt.shared_rules）：本机 Agent 自己不读的说明文件、艾拉的项目记忆，第一句话前面交给它"""

import asyncio
from pathlib import Path

from app.runtime.prompt import shared_rules
from app.runtime.runner import Runtime

from .test_external_agent import Harness
from .test_runtime import SHELL, Scripted


def test_each_engine_gets_the_files_it_does_not_read(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("测试用 pytest -q\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("提交信息用中文\n", encoding="utf-8")
    codex = shared_rules(tmp_path, "codex")
    assert "提交信息用中文" in codex and "pytest -q" not in codex  # Codex 自己读 AGENTS.md
    claude = shared_rules(tmp_path, "claude")
    assert "pytest -q" in claude and "提交信息用中文" not in claude
    other = shared_rules(tmp_path, "codebuddy", "\n<项目记忆>\n- 端口用 41000\n</项目记忆>")
    assert "pytest -q" in other and "提交信息用中文" in other and "端口用 41000" in other
    assert shared_rules(tmp_path / "nothing", "codex") == ""


def test_runtime_records_rules_with_project_memory(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "CLAUDE.md").write_text("先跑测试再提交\n", encoding="utf-8")
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL)
    rt.memory.add(root, "开发服务器用 41000 端口")
    s = rt.create(str(root), "auto", engine="codex")
    rules = s.events[0]["rules"]
    assert "先跑测试再提交" in rules and "开发服务器用 41000 端口" in rules
    plain = rt.create(str(tmp_path / "proj"), "auto", engine="claude")
    assert "开发服务器用 41000 端口" in plain.events[0]["rules"] and "先跑测试再提交" not in plain.events[0]["rules"]
    asyncio.run(rt.shutdown())


def test_rules_go_before_the_first_message_only(tmp_path: Path) -> None:
    h = Harness(tmp_path, "ask", [("say", "好")])
    h.session.events[0]["rules"] = "（艾拉的说明：下面是这个项目的约定）\n- 用中文\n\n"
    asyncio.run(h.turn("第一件事"))
    asyncio.run(h.turn("第二件事"))
    prompts = [arg for conn in h.conns for kind, arg in conn.calls if kind == "prompt"]
    assert "- 用中文" in prompts[0] and prompts[0].endswith("第一件事")
    assert "- 用中文" not in prompts[1]
