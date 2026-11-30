"""对话页的两样新东西：她每做完一步推的 step 事件；粘贴进对话框的截图在本机认字（/chat/ocr）"""

import base64
import io
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.agent import STEP_LINKS, step_event
from app.main import app
from app.routes import chat as chat_route


def test_step_label_drops_doing_and_keeps_url_argument_first() -> None:
    ev = step_event(
        "read_url",
        "正在读「https://a.com/x」",
        json.dumps({"url": "https://a.com/x"}),
        "正文里提到 https://b.com/y。还有 https://a.com/x 和（https://c.com/z）",
    )
    assert ev == {
        "type": "step",
        "name": "read_url",
        "label": "读「https://a.com/x」",
        "links": ["https://a.com/x", "https://b.com/y", "https://c.com/z"],
    }


def test_step_links_are_bounded_and_bad_arguments_are_ignored() -> None:
    result = " ".join(f"https://x.com/{i}" for i in range(20)) + " https://long.com/" + "a" * 600
    ev = step_event("web_search", "搜索「x」", "{坏的 json", result)
    assert len(ev["links"]) == STEP_LINKS
    assert all(len(u) <= 500 for u in ev["links"])
    assert step_event("t", "x" * 300, "", "")["label"] == "x" * 120
    assert step_event("t", "做完了", "[1, 2]", "")["links"] == []


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def png_b64(prefix: bool = True) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, format="PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/png;base64,{data}" if prefix else data


class FakeOcr:
    def __init__(self) -> None:
        self.shapes: list[tuple[int, ...]] = []

    def lines(self, bgr: Any) -> list[str]:
        self.shapes.append(bgr.shape)
        return ["Traceback (most recent call last):", "api_key = sk-abcdefghijklmnopqrstuv"]


def test_ocr_reads_text_and_masks_secrets(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeOcr()
    monkeypatch.setattr(chat_route, "_ocr", lambda: fake)
    for image in (png_b64(), png_b64(prefix=False)):
        r = client.post("/chat/ocr", json={"image": image})
        assert r.status_code == 200
        text = r.json()["text"]
        assert text.startswith("Traceback (most recent call last):")
        assert "abcdefghijklmnop" not in text
    assert fake.shapes == [(20, 40, 3), (20, 40, 3)]


def test_ocr_shrinks_huge_screenshots(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeOcr()
    monkeypatch.setattr(chat_route, "_ocr", lambda: fake)
    buf = io.BytesIO()
    Image.new("RGB", (4800, 100), "white").save(buf, format="PNG")
    r = client.post("/chat/ocr", json={"image": base64.b64encode(buf.getvalue()).decode()})
    assert r.status_code == 200
    assert fake.shapes == [(50, chat_route.OCR_MAX_SIDE, 3)]


def test_ocr_rejects_things_that_are_not_images(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_route, "_ocr", FakeOcr)
    bad = base64.b64encode(b"definitely not a picture at all").decode()
    r = client.post("/chat/ocr", json={"image": bad})
    assert r.status_code == 400
    assert "图片" in r.json()["detail"]
    assert client.post("/chat/ocr", json={"image": "!!!! not base64 !!!!"}).status_code == 400
