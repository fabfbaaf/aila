"""验证 Gemini 网关只让用户授权的客户端给指定项目派工，任务进入艾拉原有权限流程。"""

import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient

from app import gemini
from app.deps import get_runtime
from app.gemini_auth import GeminiAuthorization
from app.main import app
from app.runtime.runner import Runtime
from app.runtime.session import SessionStore

from .test_runtime import SHELL, Scripted, call


ORIGIN = "https://aila.example.com"
CALLBACK = "https://oauth-redirect.googleusercontent.com/r/test-connector"
CHAT = "https://gemini.google.com/app/abcdef123456"


def test_gateway_oauth_and_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    def local(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1"
        assert request.url.port == 8765
        assert request.headers.get("authorization") is None
        if request.method == "POST":
            assert request.url.path == "/agent/gemini/tasks"
            assert json.loads(request.content) == {"cwd": "owner-project", "text": "Review tests", "url": CHAT}
        else:
            assert request.url.path == "/agent/gemini/tasks/20261126-120000-ab12cd"
            assert request.url.params["cwd"] == "owner-project"
        return httpx.Response(200, json={"task_id": "20261126-120000-ab12cd", "running": True,
                                         "waiting": None, "outcome": None})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(gemini.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(local), **kw))
    auth = GeminiAuthorization(ORIGIN)
    with TestClient(gemini.create_gateway(auth, "owner-project", 8765), base_url=ORIGIN) as client:
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}

        def request(method: str, params: dict | None = None) -> httpx.Response:
            return client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
            })

        assert request("tools/list").status_code == 401
        assert client.get("/agent/sessions").status_code == 404
        assert client.get("/.well-known/oauth-protected-resource/mcp").json()["resource"] == f"{ORIGIN}/mcp"
        assert client.post("/register", json={"redirect_uris": ["https://example.org/callback"]}).status_code == 400
        registration = client.post("/register", json={
            "redirect_uris": [CALLBACK], "token_endpoint_auth_method": "client_secret_post",
            "grant_types": ["authorization_code", "refresh_token"],
        })
        assert registration.status_code == 201, registration.text
        credentials = {key: registration.json()[key] for key in ("client_id", "client_secret")}
        verifier = "v" * 43
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        consent = client.get("/authorize", params={
            "client_id": credentials["client_id"], "redirect_uri": CALLBACK, "response_type": "code",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "state",
        }, follow_redirects=False)
        assert consent.status_code in (302, 303, 307), consent.text
        link_url = consent.headers["location"]
        assert client.post(link_url, data={"code": "wrong"}).status_code == 200
        approved = client.post(link_url, data={"code": auth.link_code}, follow_redirects=False)
        assert approved.status_code == 303
        query = parse_qs(urlsplit(approved.headers["location"]).query)
        assert query["state"] == ["state"]
        assert client.get(link_url).status_code == 404
        grant = {**credentials, "grant_type": "authorization_code", "code": query["code"][0],
                 "redirect_uri": CALLBACK, "code_verifier": verifier}
        assert client.post("/token", data={**grant, "code_verifier": "x" * 43}).status_code == 400
        token = client.post("/token", data=grant)
        assert token.status_code == 200, token.text
        assert client.post("/token", data=grant).status_code == 400
        headers["Authorization"] = f"Bearer {token.json()['access_token']}"
        hello = request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                       "clientInfo": {"name": "测试", "version": "1"}})
        assert hello.json()["result"]["protocolVersion"] == "2025-11-25"
        tools = request("tools/list").json()["result"]["tools"]
        assert {tool["name"]: tool["annotations"]["readOnlyHint"] for tool in tools} == {
            "create_task": False, "task_status": True,
        }
        started = request("tools/call", {"name": "create_task", "arguments": {
            "task": "Review tests", "conversation_url": CHAT,
        }}).json()["result"]
        assert not started.get("isError"), started
        status = request("tools/call", {"name": "task_status", "arguments": {
            "task_id": "20261126-120000-ab12cd",
        }}).json()["result"]
        assert not status.get("isError"), status
        renewed = client.post("/token", data={**credentials, "grant_type": "refresh_token",
                                             "refresh_token": token.json()["refresh_token"]})
        assert renewed.is_success, renewed.text
        assert request("tools/list").status_code == 401
        headers["Authorization"] = f"Bearer {renewed.json()['access_token']}"
        assert request("tools/list").is_success
        assert client.post("/revoke", data={**credentials, "token": renewed.json()["refresh_token"]}).is_success
        assert request("tools/list").status_code == 401


@pytest.mark.anyio
async def test_local_dispatch_link_and_approval(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    model = Scripted([[call("write_file", path="result.txt", content="测试")], ["结束"]])
    runtime = Runtime(tmp_path / "runtime", lambda: model, shell=SHELL)
    app.dependency_overrides[get_runtime] = lambda: runtime
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            req = {"cwd": str(project), "text": "写出结果", "url": CHAT}
            assert (await client.post("/agent/gemini/tasks", json=req)).status_code == 400
            existing = runtime.create(str(project))
            assert (await client.get(f"/agent/gemini/tasks/{existing.id}", params={"cwd": project})).status_code == 404
            assert (await client.post("/agent/gemini/tasks", json={**req, "url": CHAT.replace(
                "gemini.google.com", "gemini.google.com.example.org"
            )})).status_code == 422
            assert (await client.post("/agent/gemini/tasks", json=req, headers={"Origin": ORIGIN})).status_code == 403
            response = await client.post("/agent/gemini/tasks", json={**req, "url": f"{CHAT}?hl=en"})
            assert response.status_code == 201, response.text
            sid = response.json()["task_id"]
            task = runtime.agent(sid).session
            assert task.mode == "ask"
            assert task.gemini_url == CHAT
            saw_confirm = False
            async for event in runtime.subscribe(sid, -1):
                if event["type"] == "confirm":
                    saw_confirm = True
                    progress = (await client.get(f"/agent/gemini/tasks/{sid}", params={"cwd": project})).json()
                    assert progress == {"task_id": sid, "running": True, "waiting": "confirm", "outcome": None}
                    assert not (project / "result.txt").exists()
                    assert runtime.confirms.answer(event["id"], False, False)
            assert saw_confirm
            assert not (project / "result.txt").exists()
            assert (await client.get(f"/agent/gemini/tasks/{sid}", params={"cwd": tmp_path})).status_code == 404
            assert (await client.get(f"/agent/sessions/{sid}")).json()["gemini_url"] == CHAT
            assert (await client.put(f"/agent/sessions/{sid}/gemini", json={"url": None})).json()["gemini_url"] is None
            assert SessionStore(runtime.store.root).get(sid).gemini_url is None
    finally:
        await runtime.shutdown()
        app.dependency_overrides.pop(get_runtime, None)
