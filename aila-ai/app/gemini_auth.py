"""给 Gemini 连接单个本机项目。OAuth 和 PKCE 校验用 MCP SDK，本机连接码代表用户同意。"""

import re
import secrets
import time
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError, RefreshToken,
    RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

SCOPE = "aila.tasks"
_LINK_TTL = 600
_ACCESS_TTL = 3600
_REFRESH_TTL = 30 * 86400
_GOOGLE_CALLBACKS = {
    "oauth-redirect.googleusercontent.com",
    "oauth-redirect-sandbox.googleusercontent.com",
    "oauth-redirect-test.googleusercontent.com",
}


class GeminiAuthorization:
    """一次启动可以绑定一个 Google 账号。授权留在进程内，关掉网关就回收。"""

    def __init__(self, origin: str) -> None:
        self.origin = origin
        self.resource = f"{origin}/mcp"
        self.link_code = secrets.token_urlsafe(18)
        self.link_until = time.time() + _LINK_TTL
        self.clients: dict[str, OAuthClientInformationFull] = {}
        self.pending: dict[str, tuple[str, AuthorizationParams]] = {}
        self.code: AuthorizationCode | None = None
        self.access: AccessToken | None = None
        self.refresh: RefreshToken | None = None

    def link_open(self) -> bool:
        return bool(self.link_code) and time.time() < self.link_until

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if not self.link_open() or len(self.clients) >= 64 or not client_info.client_id:
            raise RegistrationError("unapproved_software_statement", "在本机重新开启 Gemini 配对。")
        for redirect in client_info.redirect_uris or []:
            url = urlsplit(str(redirect))
            if (url.scheme != "https" or url.netloc not in _GOOGLE_CALLBACKS or url.query or url.fragment
                    or not re.fullmatch(r"/[ar]/[a-zA-Z0-9_./~-]+", url.path)):
                raise RegistrationError("invalid_redirect_uri", "只接受 Google Gemini 的回调地址。")
        self.clients[client_info.client_id] = client_info

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if not self.link_open() or len(self.pending) >= 64:
            raise AuthorizeError("access_denied", "本机的 Gemini 连接码已用过或过期。")
        if params.resource not in (None, self.resource):
            raise AuthorizeError("invalid_target", "授权地址和这个 MCP 网关不匹配。")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", params.code_challenge):
            raise AuthorizeError("invalid_request", "Gemini 配对需要 PKCE S256。")
        nonce = secrets.token_urlsafe(24)
        self.pending[nonce] = (client.client_id or "", params)
        return f"{self.origin}/link/{nonce}"

    def approve(self, nonce: str, link_code: str) -> str | None:
        pending = self.pending.get(nonce)
        if not pending or not self.link_open() or not secrets.compare_digest(
            link_code.strip().encode(), self.link_code.encode()
        ):
            return None
        self.link_code = ""
        self.pending.clear()
        client_id, params = pending
        self.code = AuthorizationCode(
            code=secrets.token_urlsafe(32), scopes=[SCOPE], client_id=client_id,
            expires_at=time.time() + 120, code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri, redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=self.resource, subject="local-owner",
        )
        return construct_redirect_uri(str(params.redirect_uri), code=self.code.code, state=params.state)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        code = self.code
        if code and code.client_id == client.client_id and code.code == authorization_code and code.expires_at > time.time():
            return code
        return None

    def _issue_tokens(self, client_id: str) -> OAuthToken:
        now = int(time.time())
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        self.access = AccessToken(token=access, client_id=client_id, scopes=[SCOPE], expires_at=now + _ACCESS_TTL,
                                  resource=self.resource, subject="local-owner")
        self.refresh = RefreshToken(token=refresh, client_id=client_id, scopes=[SCOPE], expires_at=now + _REFRESH_TTL,
                                    resource=self.resource, subject="local-owner")
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=_ACCESS_TTL,
                          token_type="Bearer", scope=SCOPE)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        if await self.load_authorization_code(client, authorization_code.code) is None:
            raise TokenError("invalid_grant", "连接授权已过期。")
        self.code = None
        return self._issue_tokens(authorization_code.client_id)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        refresh = self.refresh
        if (refresh and refresh.client_id == client.client_id and refresh.token == refresh_token
                and (refresh.expires_at or 0) > time.time()):
            return refresh
        return None

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        if await self.load_refresh_token(client, refresh_token.token) is None:
            raise TokenError("invalid_grant", "Gemini 授权已过期。")
        return self._issue_tokens(refresh_token.client_id)

    async def load_access_token(self, token: str) -> AccessToken | None:
        access = self.access
        if access and access.token == token and (access.expires_at or 0) > time.time():
            return access
        return None

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        if token in (self.access, self.refresh):
            self.access = None
            self.refresh = None
