"""在任务里打开做出来的东西（runtime/preview.py）：每个任务一段端口、从日志里找网址和文件、点第几个由服务重新查"""

import asyncio
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.deps import get_runtime
from app.main import app
from app.runtime import preview
from app.runtime.runner import Runtime, RuntimeError_

from .test_runtime import SHELL, Scripted, call


def test_port_book_hands_out_blocks_and_takes_them_back(tmp_path: Path) -> None:
    book = preview.PortBook(tmp_path / "ports.json", probe=False)
    a = book.allocate("a")
    b = book.allocate("b")
    assert a == (41000, 41009) and b == (41010, 41019)
    assert book.allocate("a") == a  # 同一个任务还是那段
    book.release("a")
    assert book.allocate("c") == a  # 还回来的先用
    book.rename("c", "d")
    assert book.get("d") == a and book.get("c") is None


def test_port_book_skips_ports_someone_else_is_using(tmp_path: Path) -> None:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", preview.FIRST_PORT))
        except OSError:
            pytest.skip("41000 已经被占了")
        s.listen()
        first, _ = preview.PortBook(tmp_path / "ports.json").allocate("x")
    assert first != preview.FIRST_PORT


def test_local_urls_come_from_command_output_newest_first() -> None:
    events = [
        {"type": "tool", "name": "run_command", "seq": 3, "content": "\x1b[32m  ➜  Local:   http://localhost:41000/\x1b[0m\n"},
        {"type": "assistant", "text": "打开 http://127.0.0.1:9999 看看"},  # 她说的不算
        {"type": "tool", "name": "job_output", "seq": 7, "content": "Serving HTTP on 0.0.0.0 port 41001 (http://0.0.0.0:41001/) ..."},
        {"type": "tool", "name": "run_command", "seq": 9, "content": "curl http://localhost:41000/api/items, https://example.com"},
        {"type": "tool", "name": "read_file", "content": "http://localhost:5555"},
    ]
    urls = preview.local_urls(events)
    assert [(u["url"], u["port"]) for u in urls] == [("http://localhost:41000/api/items", 41000), ("http://127.0.0.1:41001/", 41001)]


def test_made_files_only_lists_openable_ones_still_in_the_project(tmp_path: Path) -> None:
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
    (tmp_path / "chart.png").write_bytes(b"png")
    (tmp_path / "report.docx").write_bytes(b"doc")
    events = [
        {"type": "tool", "name": "write_file", "status": "ok", "file": "chart.png", "seq": 1},
        {"type": "tool", "name": "edit_file", "status": "ok", "file": "app.py", "seq": 2},
        {"type": "tool", "name": "write_file", "status": "ok", "file": "gone.html", "seq": 3},
        {"type": "tool", "name": "write_file", "status": "ok", "file": "site/index.html", "seq": 4},
        {"type": "tool", "name": "write_file", "status": "error", "file": "report.docx", "seq": 5},
        {"type": "tool", "name": "write_file", "status": "ok", "file": "../outside.html", "seq": 6},
    ]
    assert preview.made_files(events, tmp_path) == [{"path": "site/index.html", "kind": "page"}, {"path": "chart.png", "kind": "image"}]


def test_resolve_rechecks_and_never_leaves_the_project(tmp_path: Path) -> None:
    (tmp_path / "a.html").write_text("x", encoding="utf-8")
    listing = {"urls": [{"url": "http://localhost:41000/", "port": 41000}], "files": [{"path": "a.html", "kind": "page"}]}
    assert preview.resolve(listing, tmp_path, "url", 0) == {"kind": "url", "url": "http://localhost:41000/"}
    assert preview.resolve(listing, tmp_path, "file", 0) == {"kind": "page", "path": str((tmp_path / "a.html").resolve())}
    assert preview.resolve(listing, tmp_path, "url", 1) is None
    assert preview.resolve(listing, tmp_path, "file", -1) is None
    (tmp_path / "a.html").unlink()
    assert preview.resolve(listing, tmp_path, "file", 0) is None


@pytest.mark.anyio
async def test_task_gets_its_ports_in_context_and_commands(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    model = Scripted([[call("run_command", command="echo PORT=%PORT% $PORT")], ["好"]])
    rt = Runtime(tmp_path / "data", lambda: model, shell=SHELL)
    rt.ports.probe = False
    first = rt.create(str(root), "auto")
    second = rt.create(str(root), "auto")
    a, b = first.events[0]["ports"], second.events[0]["ports"]
    assert a[0] != b[0] and b[0] - a[0] == preview.BLOCK
    assert f"这个任务的端口：{a[0]}～{a[1]}" in first.events[0]["context"]
    out = [e async for e in rt.run(first.id, "起个服务")]
    result = next(e for e in out if e["type"] == "tool" and e["name"] == "run_command")
    assert f"PORT={a[0]}" in result["content"] or str(a[0]) in result["content"]
    await rt.delete(second.id)
    assert rt.ports.get(second.id) is None and rt.ports.get(first.id) == tuple(a)
    computer = rt.create(kind="computer", mode="ask")
    assert "ports" not in computer.events[0]
    with pytest.raises(RuntimeError_):
        await rt.previews(computer.id)
    await rt.shutdown()


def test_api_lists_and_resolves(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "page.html").write_text("<p>hi</p>", encoding="utf-8")
    rt = Runtime(tmp_path / "data", lambda: Scripted([["好"]]), shell=SHELL)
    rt.ports.probe = False
    app.dependency_overrides[get_runtime] = lambda: rt
    try:
        client = TestClient(app)
        sid = rt.create(str(root), "auto").id
        session = rt.store.get(sid)
        session.append({"type": "tool", "name": "write_file", "status": "ok", "file": "page.html"})
        session.append({"type": "tool", "name": "run_command", "status": "ok", "content": "ready on http://127.0.0.1:47/"})
        data = client.get(f"/agent/sessions/{sid}/previews").json()
        assert data["files"] == [{"path": "page.html", "kind": "page"}]
        assert data["urls"][0]["url"] == "http://127.0.0.1:47/" and data["urls"][0]["live"] is False and not data["urls"][0]["mine"]
        assert data["ports"]["last"] - data["ports"]["first"] == preview.BLOCK - 1
        got = client.post(f"/agent/sessions/{sid}/previews/resolve", json={"kind": "file", "index": 0}).json()
        assert got == {"kind": "page", "path": str((root / "page.html").resolve())}
        assert client.post(f"/agent/sessions/{sid}/previews/resolve", json={"kind": "file", "index": 3}).status_code == 409
        assert client.post(f"/agent/sessions/{sid}/previews/resolve", json={"kind": "dir", "index": 0}).status_code == 422
        assert client.get("/agent/sessions/20990101-000000-abcdef/previews").status_code == 404
    finally:
        app.dependency_overrides.pop(get_runtime, None)
        asyncio.run(rt.shutdown())
