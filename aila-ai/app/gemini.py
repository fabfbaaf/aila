"""Gemini App 的独立 MCP 网关。公网代理只转这个端口，艾拉服务仍只给本机用。"""

import argparse
import re
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
import uvicorn
from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, Field
from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from .gemini_auth import SCOPE, GeminiAuthorization

_TASK_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")
_PAIR_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


def create_gateway(auth: GeminiAuthorization, project: str, ai_port: int) -> Starlette:
    origin = urlsplit(auth.origin)
    server = MCPServer(
        "Aila", title="艾拉", instructions="Create or check tasks in the local Aila workspace.",
        auth_server_provider=auth,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(auth.origin), resource_server_url=AnyHttpUrl(auth.resource),
            validate_token_resource=True, required_scopes=[SCOPE],
            client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=True),
        ),
    )

    async def local(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{ai_port}", timeout=15, trust_env=False) as client:
                response = await client.request(method, path, **kwargs)
        except httpx.RequestError as err:
            raise ValueError("本机艾拉没有响应。确认她正在运行。") from err
        if response.status_code == 404:
            raise ValueError("没有这个 Gemini 任务。")
        if not response.is_success:
            raise ValueError("本机艾拉没有接受请求。检查项目设置、任务描述和会话链接。")
        return response.json()

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
    async def create_task(
        task: Annotated[str, Field(min_length=1, max_length=8000, description="The user's objective for Aila")],
        conversation_url: Annotated[
            str | None, Field(max_length=512, description="The original Gemini conversation URL, only if the user supplies it")
        ] = None,
    ) -> dict[str, Any]:
        """Start an Aila task in the owner's configured local project and return its task ID."""
        return await local("POST", "/agent/gemini/tasks", json={"cwd": project, "text": task, "url": conversation_url})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def task_status(task_id: Annotated[str, Field(description="Task ID returned by create_task")]) -> dict[str, Any]:
        """Check whether a task is running, waiting for local approval, or finished."""
        if not _TASK_ID.fullmatch(task_id):
            raise ValueError("没有这个 Gemini 任务。")
        return await local("GET", f"/agent/gemini/tasks/{task_id}", params={"cwd": project})

    @server.custom_route("/link/{nonce}", methods=["GET", "POST"])
    async def link(request: Request) -> Response:
        nonce = str(request.path_params["nonce"])
        if not auth.link_open() or nonce not in auth.pending:
            return HTMLResponse("连接已结束。回到本机艾拉，重新开启网关。", status_code=404, headers=_PAIR_HEADERS)
        error = ""
        if request.method == "POST":
            async with request.form(max_fields=1, max_files=0) as form:
                redirect = auth.approve(nonce, str(form.get("code", "")))
            if redirect:
                return RedirectResponse(redirect, status_code=303, headers=_PAIR_HEADERS)
            error = '<p role="alert">连接码不对或已经过期。</p>'
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>连接 Gemini 与艾拉</title><main><h1>连接 Gemini 与艾拉</h1>'
            '<p>允许 Gemini 给指定的本机项目派工和查询进度。</p>'
            f'{error}<form method="post"><label for="code">本机网关显示的连接码</label> '
            '<input id="code" name="code" type="password" required maxlength="64" autocomplete="off"> '
            '<button type="submit">同意连接</button></form></main></html>',
            headers=_PAIR_HEADERS,
        )

    app = server.streamable_http_app(
        json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[origin.netloc], allowed_origins=["https://gemini.google.com", auth.origin],
        ),
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[origin.hostname or ""])
    return app


def https_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise argparse.ArgumentTypeError("填反向代理的 HTTPS 域名，例如 https://aila.example.com。")
    return f"https://{parsed.netloc}"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="让 Gemini App 给本机艾拉派工。")
    parser.add_argument("--public-url", required=True, type=https_origin, help="网关的公开 HTTPS 域名")
    parser.add_argument("--project", required=True, type=Path, help="已在艾拉里登记或做过任务的项目目录")
    parser.add_argument("--port", type=int, default=8774, help="网关监听的本机端口")
    parser.add_argument("--aila-port", type=int, default=8765, help="艾拉 AI 服务的本机端口")
    args = parser.parse_args(argv)
    if not args.project.is_dir():
        parser.error("项目目录不存在。")
    if any(not 1 <= port <= 65535 for port in (args.port, args.aila_port)):
        parser.error("端口要在 1 到 65535 之间。")
    auth = GeminiAuthorization(args.public_url)
    print(f"Gemini MCP 地址：{auth.resource}\n一次性连接码（10 分钟有效）：{auth.link_code}", flush=True)
    uvicorn.run(create_gateway(auth, str(args.project.resolve()), args.aila_port),
                host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
