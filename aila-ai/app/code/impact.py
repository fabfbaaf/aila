"""这次改动动了哪一片：交付卡上先看影响范围，再看 diff。

输入是代码索引的图（index.graph 经 understand.clean 整理过的）和这次改过的文件，全部由代码算：
- 动到的几块：改过的文件按项目顶层目录（和「看懂」的整体架构同一种分法）归到一起
- 每个改过的文件：谁调用、引用它（上游，改了它可能影响这些地方），它调用谁（下游），
  它在哪些 HTTP 接口、IPC 频道上（连线的 via），哪些测试用到了它
图里没有的文件（新建的、索引还没更新、不是代码）照样列出来，标「索引里还没有」。
测试用到了谁从没整理过的图里找（raw）：understand.clean 会去掉两个顶层目录之间的调用（当成两个程序），
可 Python 项目的 tests/ 和 src/ 常常就是两个顶层目录，测试照样用到被改的代码。
纯函数，方便单测；找项目、取图在 runner.impact 里。
"""

from __future__ import annotations

from typing import Any

from .understand import Graph

MAX_FILES = 30
MAX_NEIGHBOURS = 8


def _top(path: str) -> str:
    return path.split("/", 1)[0] if "/" in path else "（根目录）"


def impact(graph: Graph, changed: list[str], raw: Graph | None = None) -> dict[str, Any]:
    nodes = {str(n["id"]): n for n in graph.get("nodes", [])}
    callers: dict[str, set[str]] = {}
    callees: dict[str, set[str]] = {}
    tests: dict[str, set[str]] = {}
    endpoints: dict[str, set[str]] = {}
    for link in graph.get("links", []):
        s, t = str(link["source"]), str(link["target"])
        if s not in nodes or t not in nodes or s == t:
            continue
        if nodes[s].get("test") or nodes[t].get("test"):
            if nodes[s].get("test") and raw is None:
                tests.setdefault(t, set()).add(s)
            continue
        callers.setdefault(t, set()).add(s)
        callees.setdefault(s, set()).add(t)
        if link.get("kind") in ("http", "ipc"):
            for via in link.get("via") or []:
                endpoints.setdefault(s, set()).add(str(via))
                endpoints.setdefault(t, set()).add(str(via))

    for link in (raw or {}).get("links", []):
        s, t = str(link["source"]), str(link["target"])
        if s in nodes and t in nodes and nodes[s].get("test") and not nodes[t].get("test"):
            tests.setdefault(t, set()).add(s)

    files = []
    areas: dict[str, list[str]] = {}
    changed_set = set(changed)
    for path in changed[:MAX_FILES]:
        areas.setdefault(_top(path), []).append(path)
        node = nodes.get(path)
        up = sorted(callers.get(path, set()) - changed_set)
        files.append({
            "path": path,
            "indexed": node is not None,
            "test": bool(node and node.get("test")),
            "callers": up[:MAX_NEIGHBOURS],
            "more_callers": max(0, len(up) - MAX_NEIGHBOURS),
            "callees": sorted(callees.get(path, set()) - changed_set)[:MAX_NEIGHBOURS],
            "endpoints": sorted(endpoints.get(path, set()))[:MAX_NEIGHBOURS],
            "tests": sorted(tests.get(path, set()))[:MAX_NEIGHBOURS],
        })
    reach = {c for f in files for c in f["callers"]}
    return {
        "areas": [{"id": k, "files": v} for k, v in sorted(areas.items(), key=lambda kv: -len(kv[1]))],
        "files": files,
        # 改过的文件以外、可能受影响的文件有多少（上游）
        "reach": len(reach),
        "endpoints": sorted({e for f in files for e in f["endpoints"]})[:20],
        "tests": sorted({t for f in files for t in f["tests"]})[:20],
        "hidden": max(0, len(changed) - MAX_FILES),
    }
