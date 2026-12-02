"""用剧本模型检查独立入口、审稿、导出和恢复。"""

import asyncio
import json
import wave
from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
import pytest
from docx import Document
from PIL import Image
from pptx import Presentation

from app import deps
from app.creations import Brief, CreationError, Creations
from app.main import app
from app.tools.search import SearchResult

@pytest.fixture
def anyio_backend():
    return "asyncio"


pytestmark = pytest.mark.anyio


PROPOSAL = {
    "title": "试点方案", "summary": "用两个小组先跑一轮",
    "sections": [{"title": "步骤", "text": "周一启动"}, {"title": "验收", "text": "检查错误率"}],
    "slides": [
        {"title": "先做什么", "bullets": ["选两个小组"], "notes": "讲稿"},
        {"title": "怎么验收", "bullets": ["量化错误率"]},
    ],
}
STORYBOARD = {
    "title": "订单流转",
    "scenes": [
        {"title": "下单 <script>alert(1)</script>", "caption": "用户提交订单", "seconds": 3},
        {"title": "审核", "caption": "主管确认", "seconds": 5},
    ],
}


class Writer:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def step(self, messages, tools, max_tokens):
        assert tools is None and max_tokens > 0
        self.calls.append(messages)
        yield json.dumps(self.result, ensure_ascii=False)


async def finish(service: Creations, key: str) -> None:
    await asyncio.wait_for(asyncio.shield(service.jobs[key]), 8)


async def test_proposal_routes_review_and_office_files(tmp_path, monkeypatch):
    writer = Writer(PROPOSAL)
    selected = []

    def model(name):
        selected.append(name)
        return writer

    monkeypatch.chdir(tmp_path)
    service = Creations(Path("library"), model)
    monkeypatch.setitem(app.dependency_overrides, deps.get_creations, lambda: service)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        route = "/studio/creations"
        response = await client.post(route, json={"kind": "proposal", "goal": "给两个小组做试点", "model": "chosen"})
        assert response.status_code == 202, response.text
        key = response.json()["id"]
        item = f"{route}/{key}"
        await finish(service, key)
        assert (await client.get(item)).json()["status"] == "review"
        assert (await client.get(item + "/files/proposal.docx")).status_code == 404
        result = await client.post(item + "/action?action=revise", json={"feedback": "加上负责人"})
        assert result.json()["status"] == "drafting"
        await finish(service, key)
        assert "加上负责人" in writer.calls[-1][-1]["content"]
        assert selected == ["chosen", "chosen"]
        approved = await client.post(item + "/action?action=approve", json={})
        assert approved.json()["status"] == "exporting"
        await finish(service, key)
        assert (await client.get(item)).json()["status"] == "done"
        office_file = await client.get(item + "/files/proposal.docx")
        assert office_file.status_code == 200 and office_file.content.startswith(b"PK")
        assert "attachment" in office_file.headers["content-disposition"]
        assert (await client.get(route + "?kind=video")).json() == []
        assert (await client.get(item + "/files/demo.mp4")).status_code == 404
        assert (await client.get(item + "/files/creation.json")).status_code == 404
        assert "错误率" in " ".join(p.text for p in Document(service.file(key, "proposal.docx")).paragraphs)
        deck = Presentation(service.file(key, "presentation.pptx"))
        assert len(deck.slides) == 2
        assert any(shape.text == "先做什么" for shape in deck.slides[0].shapes if shape.has_text_frame)
        assert deck.slides[0].notes_slide.notes_text_frame.text == "讲稿"
        location = await client.get(item + "/location")
        assert Path(location.json()["path"]) == service.file(key, "proposal.docx").parent


async def test_video_render_retry_and_exports(tmp_path, monkeypatch):
    service = Creations(tmp_path, lambda _: Writer(STORYBOARD))
    item = service.start(Brief(kind="video", goal="用竖屏演示订单审核", frame="portrait"))
    key = item.id
    await finish(service, key)

    async def fails(project, output):
        output.write_bytes(b"partial")
        raise ValueError("视频渲染没完成，可以重试。")

    monkeypatch.setattr(service.video, "render", fails)
    service.approve(key)
    await finish(service, key)
    assert service.get(key).status == "review"
    assert service.get(key).error == "视频渲染没完成，可以重试。"
    assert not (service.folder(key) / "output").exists()

    async def succeeds(project, output):
        html = (project / "index.html").read_text(encoding="utf-8")
        assert 'data-width="1080"' in html and 'data-height="1920"' in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
        captions = (output.parent / "captions.srt").read_text(encoding="utf-8")
        assert "00:00:03,000 --> 00:00:08,000" in captions
        output.write_bytes(b"mp4")

    monkeypatch.setattr(service.video, "render", succeeds)
    service.approve(key)
    await finish(service, key)
    assert service.get(key).status == "done"
    assert service.file(key, "demo.mp4").read_bytes() == b"mp4"
    assert service.file(key, "storyboard.json").is_file()
    assert service.recent("proposal") == []
    assert service.recent("video")[0].id == key
    with pytest.raises(CreationError):
        service.file(key, "../creation.json")


async def test_narrated_video_research_preview_edit_and_export(tmp_path, monkeypatch):
    calls = []

    class Voice:
        sample_rate = 8000

        def synthesize(self, text, speed=None):
            calls.append(text)
            return np.full(8000, 0.05, dtype=np.float32)

    class Search:
        async def search(self, query, count):
            assert "沈括" in query and count == 5
            return [SearchResult("梦溪笔谈", "https://example.org/book", "活字印刷记载")]

    writer = Writer(STORYBOARD)
    service = Creations(tmp_path, lambda model: writer if model == "picked" else pytest.fail("用错了模型"),
                        voice=Voice, search=Search)
    monkeypatch.setitem(app.dependency_overrides, deps.get_creations, lambda: service)
    route = "/studio/creations"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        image = BytesIO()
        Image.new("RGB", (70, 50), "darkgreen").save(image, "PNG")
        uploaded = await client.post(route + "/images?name=书影.png", content=image.getvalue())
        assert uploaded.status_code == 201, uploaded.text
        asset = uploaded.json()
        writer.result = {
            "title": "活字", "sources": ["不可信的来源"],
            "scenes": [
                {"title": "发明", "caption": "关于毕昇", "seconds": 8, "narration": "沈括写下了这段记录。",
                 "asset": asset["id"]},
                {"title": "拆分", "caption": "字模", "seconds": 10, "narration": "字模可以重排。",
                 "visual": "tiles", "labels": ["字", "模"]},
            ],
        }
        started = await client.post(route, json={"kind": "video", "goal": "沈括和活字",
                                               "model": "picked", "narrated": True, "research": True, "assets": [asset]})
        assert started.status_code == 202, started.text
        key = started.json()["id"]
        item = f"{route}/{key}"
        await finish(service, key)
        review = (await client.get(item)).json()
        assert review["status"] == "review"
        assert review["draft"]["sources"] == ["梦溪笔谈"]
        assert review["references"][0]["url"] == "https://example.org/book"
        prompt = writer.calls[-1][-1]["content"]
        assert "活字印刷记载" in prompt and asset["id"] in prompt

        prepared = await client.post(item + "/action?action=preview", json={})
        assert prepared.json()["status"] == "preparing-preview"
        await finish(service, key)
        page = await client.get(item + "/preview/index.html")
        assert page.status_code == 200 and "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert "narration.wav" in page.text and f'images/{asset["id"]}.jpg' in page.text
        assert (await client.get(item + f'/preview/images/{asset["id"]}.jpg')).content.startswith(b"\xff\xd8")
        assert (await client.get(item + "/preview/storyboard.json")).status_code == 404

        edit = {"narration": "每枚字模都能再次使用。", "caption": "字模可重排", "visual": "tiles",
                "labels": ["活", "字"], "asset": ""}
        revised = await client.post(item + "/scenes/1", json=edit)
        assert revised.json()["draft"]["scenes"][0] == review["draft"]["scenes"][0]
        assert revised.json()["draft"]["scenes"][1]["narration"] == edit["narration"]
        assert (await client.get(item + "/preview/index.html")).status_code == 404
        await client.post(item + "/action?action=preview", json={})
        await finish(service, key)
        assert calls[-1] == edit["narration"]

        async def render(project, output, *, require_audio=False):
            assert require_audio
            with wave.open(str(project / "narration.wav"), "rb") as audio:
                assert audio.getnframes() == 32000
            caption = (project / "captions.srt").read_text(encoding="utf-8")
            assert "00:00:02,000 --> 00:00:03,000" in caption
            assert edit["narration"] in caption
            output.write_bytes(b"validated mp4")

        monkeypatch.setattr(service.video, "render", render)
        before = list(calls)
        assert (await client.post(item + "/action?action=approve", json={})).status_code == 200
        await finish(service, key)
        assert calls == before
        assert (await client.get(item + "/files/demo.mp4")).content == b"validated mp4"


@pytest.mark.parametrize("engine", ["codex-alt", "qwen"])
async def test_cli_engine_and_model_pass_through(tmp_path, monkeypatch, engine):
    calls = []

    class FakeAgent:
        def __init__(self, session, selected, policy, confirms, data_dir):
            assert selected == engine and policy.mode == "read_only" and confirms is None
            assert session.cwd.is_relative_to(tmp_path / "creations")
            assert any(event["type"] == "engine_initial_model" and event["value"] == "my-model" for event in session.events)
            calls.append("created")

        async def turn(self, prompt, extra):
            assert extra["creation_draft"] and "不调用工具" in prompt
            yield {"type": "assistant", "text": json.dumps(PROPOSAL, ensure_ascii=False)}
            yield {"type": "turn_end", "reason": "done"}

        async def close(self):
            calls.append("closed")

    monkeypatch.setattr("app.creations.ExternalAgent", FakeAgent)
    service = Creations(tmp_path, lambda _: pytest.fail("用错了模型"))
    item = service.start(Brief(kind="proposal", goal="试点", engine=engine, model="my-model"))
    await finish(service, item.id)
    assert service.get(item.id).status == "review"
    assert calls == ["created", "closed"]


async def test_stopping_export_preserves_draft(tmp_path, monkeypatch):
    service = Creations(tmp_path, lambda _: Writer(STORYBOARD))
    item = service.start(Brief(kind="video", goal="做一个演示"))
    await finish(service, item.id)
    started = asyncio.Event()

    async def slow(project, output):
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(service.video, "render", slow)
    service.approve(item.id)
    await asyncio.wait_for(started.wait(), 2)
    service.stop(item.id)
    await service.shutdown()
    loaded = Creations(tmp_path, lambda _: Writer(STORYBOARD)).get(item.id)
    assert loaded.status == "review" and loaded.draft is not None
    assert not (service.folder(item.id) / "output").exists()
