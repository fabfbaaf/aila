"""并行任务的冲突预警：几个任务同时在各自的分支上改，合并之前就先看出来会不会对不上。

艾拉的合并（branch.merge）是把分支上改过的文件按字节写回你的项目，写之前看你的项目里这个文件从开分支以来变没变：
变了就不合并（免得覆盖）。所以「会冲突」按同一条规则算，不用 git merge-tree 那套逐行合并的标准：
- 你这边：分支改过的文件，在你的项目里也变了（你自己改的，或者别的任务已经合并进来了）→ 现在合并会被拦下
- 别的任务：两个还开着的分支改了同一个文件 → 先合并的那个会让另一个合不进来
只看还开着的分支（没放弃、没交给别的任务）；同一个仓库的才比。

为什么不在合并时才说：几个任务并行做了半天，到最后一步才发现撞了，返工更多。这里每隔一会儿看一次（结果缓存 TTL 秒，
任务列表刷新时顺便拿），只读：git 用 --no-optional-locks，不 git add，不动分支上的暂存区，她在分支上跑 git 也不会被锁住。
"""

from __future__ import annotations

import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..code.fix import NO_WINDOW
from .branch import BranchInfo, _at, _same

if TYPE_CHECKING:
    from .session import SessionStore

TTL = 20.0
MAX_SESSIONS = 60
MAX_FILES = 300
SHOWN = 8


@dataclass
class Branch:
    sid: str
    title: str
    repo: str
    files: set[str] = field(default_factory=set)
    yours: list[str] = field(default_factory=list)  # 你的项目里也变了的


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(["git", "--no-optional-locks", *args], cwd=cwd, capture_output=True, creationflags=NO_WINDOW)
    if out.returncode != 0:
        raise OSError(out.stderr.decode("utf-8", "replace").strip() or "git 出错了")
    return out.stdout.decode("utf-8", "replace")


def branch_files(info: BranchInfo) -> set[str]:
    """分支上相对基线改过的文件（提交了的、没提交的、新建的），只读"""
    wt = Path(info.worktree)
    links = {Path(link).relative_to(wt).as_posix() for link in info.links if Path(link).is_relative_to(wt)}
    tracked = _git(wt, "diff", "--name-only", "--no-renames", "-z", info.base)
    untracked = _git(wt, "ls-files", "--others", "--exclude-standard", "-z")
    names = {p for p in (tracked + "\0" + untracked).split("\0") if p}
    return {p for p in names if not any(p == link or p.startswith(link + "/") for link in links)}


def changed_in_project(info: BranchInfo, files: set[str]) -> list[str]:
    """这些文件在你的项目里从开分支以来变了的（和 branch.merge 判冲突的规则一样）"""
    repo, wt = Path(info.repo), Path(info.worktree)
    out = []
    for path in sorted(files):
        now = (repo / path).read_bytes() if (repo / path).is_file() else None
        if not _same(now, _at(wt, info.base, path)):
            out.append(path)
    return out


def warnings(branches: list[Branch]) -> dict[str, list[dict[str, Any]]]:
    """每个任务的预警：yours（你这边变了）、task（和别的任务改了同一个文件）"""
    out: dict[str, list[dict[str, Any]]] = {}
    for b in branches:
        found: list[dict[str, Any]] = []
        if b.yours:
            found.append({"kind": "yours", "files": b.yours[:SHOWN], "count": len(b.yours)})
        for other in branches:
            if other.sid == b.sid or other.repo != b.repo:
                continue
            both = sorted(b.files & other.files)
            if both:
                found.append({"kind": "task", "with": other.sid, "title": other.title, "files": both[:SHOWN], "count": len(both)})
        if found:
            out[b.sid] = found
    return out


class ConflictWatch:
    """缓存一会儿的预警结果；几个请求同时来只算一次"""

    def __init__(self, store: "SessionStore", ttl: float = TTL) -> None:
        self.store = store
        self.ttl = ttl
        self._lock = threading.Lock()
        self._at = 0.0
        self._result: dict[str, list[dict[str, Any]]] = {}

    def invalidate(self) -> None:
        self._at = 0.0

    def get(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            if time.monotonic() - self._at < self.ttl:
                return self._result
            self._result = warnings(self._branches())
            self._at = time.monotonic()
            return self._result

    def _branches(self) -> list[Branch]:
        out = []
        for row in self.store.list(limit=MAX_SESSIONS):
            if not row.get("branch") or row.get("kind") != "project":
                continue
            session = self.store.get(row["id"])
            # 放弃了、交给接手的任务了（算在那个任务上）都是 None
            if session is None or session.branch is None:
                continue
            info = BranchInfo.of(session.branch)
            if not Path(info.worktree).is_dir():
                continue
            try:
                files = branch_files(info)
                if len(files) > MAX_FILES:
                    continue
                yours = changed_in_project(info, files)
            except OSError:
                continue
            out.append(Branch(session.id, session.title, str(Path(info.repo).resolve()).lower(), files, yours))
        return out
