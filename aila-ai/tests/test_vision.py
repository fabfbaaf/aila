"""视觉消息、压缩和连接探针，只走本机假传输。"""

import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
from openai import AsyncOpenAI
from PIL import Image
import pytest

from app import deps
from app.llm import OpenAICompatibleModel
from app.main import app, get_model
from app.routes.chat import ChatMessage, build_messages
from app.routes import chat as chat_route
from app.routes.settings import test_llm as settings_test_llm
from app.vision import chat_accepts_images, image_data_url, load_chat_image, model_can_see, prepare_image


@pytest.mark.parametrize("name", ["gemini-3.1-pro", "openrouter/openai/gpt-4o-mini", "GPT-4.1", "gpt-5.4", "claude-sonnet-4", "Qwen/Qwen3-VL-8B", "glm-4v-plus"])
def test_vision_models_and_override(name: str) -> None:
    assert model_can_see(name)
    assert not model_can_see(name, "off")
    assert not model_can_see("deepseek-chat")
    assert model_can_see("relay-alias", "on")


def test_local_agent_uses_acp_capability_without_api_key() -> None:
    s = replace(deps.settings, llm_model="gemini-test", llm_api_key="placeholder")
    assert chat_accepts_images(s)
    assert not chat_accepts_images(replace(s, llm_api_key=""))
    native = replace(s, chat_brain="codex", llm_api_key="")
    assert chat_accepts_images(native, agent_image_input=True)
    assert chat_accepts_images(native, agent_image_input=None)
    assert not chat_accepts_images(native, agent_image_input=False)


def picture(name: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": image_data_url(Image.new("RGB", (8, 8), "blue"))}, "ocr": name}


def test_picture_history_budget_and_background() -> None:
    history = [ChatMessage.model_validate({"role": "user", "content": [
        {"type": "text", "text": "看图"}, picture("旧图"), picture("上张"), picture("这张"),
    ]})]
    vision = build_messages(history, 20, "背景文字", vision=True)[-1]["content"]
    assert vision[0]["text"].startswith("<背景>\n背景文字\n</背景>")
    imgs = [p for p in vision if p["type"] == "image_url"]
    assert len(imgs) == 2
    assert all(p.keys() == {"type", "image_url"} for p in imgs)
    assert [p["text"] for p in vision if p["type"] == "text"][1:] == ["看图", "[图片：旧图]", "[图片：上张]", "[图片：这张]"]
    assert build_messages(history, 20)[-1]["content"] == "看图\n[图片：旧图]\n[图片：上张]\n[图片：这张]"


def test_vision_resize_and_reencode() -> None:
    image = Image.new("RGBA", (2000, 1000), (100, 100, 100, 0))
    output = load_chat_image(prepare_image(image))
    assert output.size == (1568, 784)
    assert output.mode == "RGB" and output.getpixel((0, 0)) == (255, 255, 255)


def test_paste_prepares_image_only_for_vision_model(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.setattr(chat_route, "ocr_text", lambda _: "识别结果")
    image = image_data_url(Image.new("RGB", (2000, 80), "white"), "PNG")
    assert client.post("/chat/ocr", json={"image": image}).json() == {"text": "识别结果"}
    monkeypatch.setattr(deps, "settings", replace(deps.settings, llm_model="gemini-pro", llm_api_key="placeholder"))
    result = client.post("/chat/ocr", json={"image": image}).json()
    assert result["text"] == "识别结果"
    assert result["image"].startswith("data:image/jpeg;base64,")
    assert load_chat_image(result["image"]).width == 1568


@pytest.mark.anyio
async def test_settings_vision_probe_checks_png_and_color(monkeypatch: pytest.MonkeyPatch) -> None:
    s = replace(deps.settings, llm_model="gemini-pro", llm_api_key="placeholder")
    model = OpenAICompatibleModel(s)
    monkeypatch.setattr(deps, "settings", s)
    monkeypatch.setattr("app.llm.secrets.choice", lambda _: "green")
    create = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="green"))]))
    monkeypatch.setattr(model._client.chat.completions, "create", create)
    result = await settings_test_llm(model)
    assert result["ok"] and result["vision"] is True
    sent = create.call_args.kwargs["messages"][0]["content"]
    img = load_chat_image(sent[1]["image_url"]["url"])
    assert img.size == (8, 8) and img.getpixel((0, 0)) == (0, 128, 0)

    create.return_value.choices[0].message.content = "red"
    assert (await settings_test_llm(model))["vision"] is False
    monkeypatch.setattr(deps, "settings", replace(s, llm_vision="off"))
    create.reset_mock()
    assert "vision" not in await settings_test_llm(model)
    create.assert_awaited_once()


def test_chat_routes_keep_images_for_api_and_according_to_agent_capability(monkeypatch: pytest.MonkeyPatch) -> None:
    class Fake:
        sent: Any = None
        image_input: bool | None = None

        async def stream(self, messages, tools=None):
            self.sent = messages
            yield "收到。"

    model, brain = Fake(), Fake()
    monkeypatch.setitem(app.dependency_overrides, get_model, lambda: model)
    s = replace(deps.settings, llm_model="gemini-pro", llm_api_key="placeholder")
    monkeypatch.setattr(deps, "settings", s)
    monkeypatch.setattr(deps, "get_chat_brain", lambda: None)
    client = TestClient(app)
    payload = {"messages": [{"role": "user", "content": [picture("菜单文字")]}]}
    assert client.post("/chat", json=payload).status_code == 200
    assert {"type": "text", "text": "[图片：菜单文字]"} in model.sent[-1]["content"]
    assert any(p["type"] == "image_url" for p in model.sent[-1]["content"])

    monkeypatch.setattr(deps, "settings", replace(s, chat_brain="codex", llm_api_key=""))
    monkeypatch.setattr(deps, "get_chat_brain", lambda: brain)
    monkeypatch.setattr(chat_route, "ocr_text", lambda _: "菜单文字")
    pasted = {"image": picture("")["image_url"]["url"]}
    assert "image" in client.post("/chat/ocr", json=pasted).json()
    assert brain.sent is None  # 粘贴时还没有启动 Agent 或调用模型
    assert client.post("/chat", json=payload).status_code == 200
    assert any(p["type"] == "image_url" for p in brain.sent[-1]["content"])
    brain.image_input = False
    assert client.post("/chat/ocr", json=pasted).json() == {"text": "菜单文字"}
    assert client.post("/chat", json=payload).status_code == 200
    assert isinstance(brain.sent[-1]["content"], str) and brain.sent[-1]["content"].endswith("[图片：菜单文字]")


def test_chat_posts_image_to_openai_compatible_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证正式客户端的 HTTP 请求保留图像和 OCR，传输层用本机替身。"""
    calls: list[dict] = []

    def provider(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        chunk = {"id": "test", "object": "chat.completion.chunk", "created": 0, "model": "gemini-pro",
                 "choices": [{"index": 0, "delta": {"content": "收到图片。"}, "finish_reason": "stop"}]}
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                              text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    s = replace(deps.settings, llm_base_url="https://vision.invalid/v1", llm_model="gemini-pro", llm_api_key="placeholder")
    model = OpenAICompatibleModel(s)
    model._client = AsyncOpenAI(base_url=s.llm_base_url, api_key=s.llm_api_key,
                                http_client=httpx.AsyncClient(transport=httpx.MockTransport(provider)))
    monkeypatch.setitem(app.dependency_overrides, get_model, lambda: model)
    monkeypatch.setattr(deps, "settings", s)
    monkeypatch.setattr(deps, "get_chat_brain", lambda: None)
    monkeypatch.setattr(chat_route, "ocr_text", lambda _: "菜单文字")
    client = TestClient(app)
    pasted = client.post("/chat/ocr", json={"image": picture("")["image_url"]["url"]}).json()
    assert calls == []
    image = {"type": "image_url", "image_url": {"url": pasted["image"]}, "ocr": pasted["text"]}
    response = client.post("/chat", json={"messages": [{"role": "user", "content": [image]}]})
    assert response.status_code == 200 and "收到图片。" in response.text
    assert len(calls) == 1 and calls[0]["stream"] is True
    content = calls[0]["messages"][-1]["content"]
    assert {"type": "text", "text": "[图片：菜单文字]"} in content
    part, = [p for p in content if p["type"] == "image_url"]
    assert part.keys() == {"type", "image_url"} and load_chat_image(part["image_url"]["url"]).size == (8, 8)
