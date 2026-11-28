"""并行任务的冲突预警（runtime/conflicts.py）：和合并时判冲突的规则一样，提前看出来"""

import asyncio
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.deps import get_runtime
from app.main import app
from app.runtime.branch import BranchInfo, merge
from app.runtime.conflicts import Branch, ConflictWatch, branch_files, changed_in_project, warnings
from app.runtime.runner import Runtime

from .test_runtime import SHELL, Scripted


def repo(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    (root / "README.md").write_text("# 小商店\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    return root


def test_warnings_pair_up_tasks_in_the_same_repo() -> None:
    a = Branch("a", "后端", "r", {"src/cart.py", "README.md"})
    b = Branch("b", "文档", "r", {"README.md"}, yours=["README.md"])
    c = Branch("c", "别的仓库", "other", {"README.md"})
    out = warnings([a, b, c])
    assert out["a"] == [{"kind": "task", "with": "b", "title": "文档", "files": ["README.md"], "count": 1}]
    assert out["b"][0] == {"kind": "yours", "files": ["README.md"], "count": 1}
    assert out["b"][1]["with"] == "a"
    assert "c" not in out


def test_branch_files_and_project_changes_are_read_only(tmp_path: Path) -> None:
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL)
    root = repo(tmp_path)
    s = rt.create(str(root), "auto", isolate=True)
    info = BranchInfo.of(s.branch)
    wt = Path(info.worktree)
    (wt / "src" / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (wt / "src" / "new.py").write_text("x = 1\n", encoding="utf-8")
    assert branch_files(info) == {"src/cart.py", "src/new.py"}
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=wt, capture_output=True, text=True).stdout
    assert staged == ""  # 没动分支上的暂存区
    assert changed_in_project(info, branch_files(info)) == []
    (root / "src" / "cart.py").write_text("def total(items):\n    return sum(items) + 1\n", encoding="utf-8")  # 你这边也改了
    assert changed_in_project(info, branch_files(info)) == ["src/cart.py"]
    # 和合并时的判断一样
    report = merge(info, run_tests=False)
    assert not report.merged and report.conflicts == ["src/cart.py"]
    asyncio.run(rt.shutdown())


def test_two_tasks_touching_the_same_file_are_flagged_until_one_is_discarded(tmp_path: Path) -> None:
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL)
    root = repo(tmp_path)
    first = rt.create(str(root), "auto", isolate=True)
    second = rt.create(str(root), "auto", isolate=True)
    rt.rename(first.id, "后端")
    rt.rename(second.id, "文档")
    for s, text in ((first, "# 小商店 v2\n"), (second, "# 小商店（文档）\n")):
        (Path(BranchInfo.of(s.branch).worktree) / "README.md").write_text(text, encoding="utf-8")
    (Path(BranchInfo.of(first.branch).worktree) / "src" / "only_mine.py").write_text("y = 2\n", encoding="utf-8")
    watch = ConflictWatch(rt.store, ttl=60)
    found = watch.get()
    assert found[first.id] == [{"kind": "task", "with": second.id, "title": "文档", "files": ["README.md"], "count": 1}]
    assert found[second.id][0]["with"] == first.id
    assert watch.get() is found  # 缓存着
    asyncio.run(rt.discard(second.id))
    watch.invalidate()
    assert watch.get() == {}
    asyncio.run(rt.shutdown())


def test_api_and_cache_is_dropped_when_a_turn_ends(tmp_path: Path) -> None:
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL)
    root = repo(tmp_path)
    s = rt.create(str(root), "auto", isolate=True)
    (Path(BranchInfo.of(s.branch).worktree) / "README.md").write_text("# 改了\n", encoding="utf-8")
    app.dependency_overrides[get_runtime] = lambda: rt
    try:
        client = TestClient(app)
        assert client.get("/agent/conflicts").json() == {}
        (root / "README.md").write_text("# 你也改了\n", encoding="utf-8")
        assert client.get("/agent/conflicts").json() == {}  # 还在缓存里
        rt._publish(s.id, s.append({"type": "turn_end", "reason": "done"}))
        assert client.get("/agent/conflicts").json() == {s.id: [{"kind": "yours", "files": ["README.md"], "count": 1}]}
    finally:
        app.dependency_overrides.pop(get_runtime, None)
        asyncio.run(rt.shutdown())
