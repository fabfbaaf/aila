"""按分镜调用可选的图片服务。服务地址来自设置，图片输出只接受有界的 Base64。"""

import base64
import json
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from .creation_assets import Format
from .creation_video import IMAGE_LIMIT


class ImageGenerator(Protocol):
    async def generate(self, prompt: str, frame: Format, reference: bytes | None = None) -> bytes: ...


def image_service_url(value: str) -> bool:
    if any(c.isspace() or not c.isprintable() for c in value):
        return False
    try:
        url = urlsplit(value)
        port = url.port
        return bool(url.hostname and port != 0 and url.username is None and not (url.query or url.fragment)
                    and (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1"))))
    except ValueError:
        return False


class ImageEndpoint:
    def __init__(self, client: httpx.AsyncClient, base_url: str, model: str, key: str, use_reference: bool) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.key = key
        self.use_reference = use_reference

    async def generate(self, prompt: str, frame: Format, reference: bytes | None = None) -> bytes:
        if not image_service_url(self.base_url):
            raise ValueError("生图服务地址无效。")
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        request = {
            "model": self.model, "prompt": prompt, "n": 1,
            "size": "1536x1024" if frame == "landscape" else "1024x1536",
        }
        edit = self.use_reference and bool(reference)
        url = f"{self.base_url}/images/{'edits' if edit else 'generations'}"
        if edit:
            fields = {"data": request, "files": {"image": ("style.jpg", reference, "image/jpeg")}}
        else:
            fields = {"json": request}
        data = bytearray()
        async with self.client.stream("POST", url, headers=headers, timeout=180, follow_redirects=False, **fields) as response:
            if response.status_code in (401, 403):
                raise ValueError("生图服务拒绝了请求。可以检查密钥和模型权限。")
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > IMAGE_LIMIT * 4 // 3 + 8192:
                    raise ValueError("生图服务返回的图片太大。")
                data.extend(chunk)
        try:
            output = base64.b64decode(json.loads(data)["data"][0]["b64_json"], validate=True)
        except (KeyError, IndexError, ValueError, TypeError) as err:
            raise ValueError("生图服务没有返回可用的 Base64 图片。") from err
        if not output:
            raise ValueError("生图服务没有返回可用的 Base64 图片。")
        if len(output) > IMAGE_LIMIT:
            raise ValueError("生图服务返回的图片太大。")
        return output
