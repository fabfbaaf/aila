"""交付卡上的影响范围（code/impact.py）：改过的文件在代码图里连着哪些"""

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.code.impact import impact
from app.code.projects import CodeProjects
from app.deps import get_runtime
from app.main import app
from app.runtime.runner import Runtime

from .test_runtime import SHELL, Scripted

GRAPH = {
    "nodes": [{"id": "api/routes.py"}, {"id": "api/cart.py"}, {"id": "web/app.ts"}, {"id": "api/db.py"},
              {"id": "tests/test_cart.py", "test": True}],
    "links": [
        {"source": "api/routes.py", "target": "api/cart.py", "kind": "call"},
        {"source": "api/cart.py", "target": "api/db.py", "kind": "call"},
        {"source": "web/app.ts", "target": "api/routes.py", "kind": "http", "via": ["GET /cart"]},
        {"source": "tests/test_cart.py", "target": "api/cart.py", "kind": "call"},
    ],
}


def test_callers_callees_endpoints_and_tests() -> None:
    out = impact(GRAPH, ["api/cart.py", "api/routes.py", "README.md"])
    by = {f["path"]: f for f in out["files"]}
    assert by["api/cart.py"]["callers"] == [] and by["api/cart.py"]["callees"] == ["api/db.py"]  # 上游是另一个改过的文件，不重复算
    assert by["api/cart.py"]["tests"] == ["tests/test_cart.py"]
    assert by["api/routes.py"]["callers"] == ["web/app.ts"] and by["api/routes.py"]["endpoints"] == ["GET /cart"]
    assert by["README.md"]["indexed"] is False
    assert out["areas"] == [{"id": "api", "files": ["api/cart.py", "api/routes.py"]}, {"id": "（根目录）", "files": ["README.md"]}]
    assert out["reach"] == 1 and out["endpoints"] == ["GET /cart"] and out["tests"] == ["tests/test_cart.py"]


def test_runtime_finds_the_project_and_maps_subfolder_paths(tmp_path: Path) -> None:
    repo = tmp_path / "shop"
    (repo / "api").mkdir(parents=True)
    (repo / "api" / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    (repo / "api" / "routes.py").write_text("from cart import total\n\ndef show():\n    return total([1])\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_cart.py").write_text("from cart import total\n\ndef test_total():\n    assert total([1]) == 1\n", encoding="utf-8")
    projects = CodeProjects(tmp_path / "data", lambda: None)
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL, code_projects=lambda: projects)
    sid = rt.create(str(repo / "api"), "auto").id
    session = rt.store.get(sid)
    session.append({"type": "tool", "name": "edit_file", "status": "ok", "file": "cart.py"})
    first = asyncio.run(rt.impact(sid))
    assert first["project"] is None and "还没加进" in first["note"] and first["files"] == [{"path": "cart.py"}]
    projects.add(str(repo))
    out = asyncio.run(rt.impact(sid))
    assert out["project"]["name"] == "shop" and out["prefix"] == "api"
    assert out["files"][0]["path"] == "api/cart.py" and out["files"][0]["indexed"]
    assert out["files"][0]["callers"] == ["api/routes.py"]
    assert out["files"][0]["tests"] == ["tests/test_cart.py"]  # 跨顶层目录的测试也算
    app.dependency_overrides[get_runtime] = lambda: rt
    try:
        client = TestClient(app)
        assert client.get(f"/agent/sessions/{sid}/impact").json()["files"][0]["callers"] == ["api/routes.py"]
        assert client.get("/agent/sessions/20990101-000000-abcdef/impact").status_code == 404
    finally:
        app.dependency_overrides.pop(get_runtime, None)
        asyncio.run(rt.shutdown())
    assert json.dumps(out, ensure_ascii=False)
