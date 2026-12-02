"""从经过验证的草稿制作 Office 文件和本地视频工程。用户文字只作为内容。"""

import json
import re
from html import escape
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=90)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1600)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Caption = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
Format = Literal["landscape", "portrait"]
Kind = Literal["proposal", "video"]

FILES = {
    "proposal": ("proposal.docx", "presentation.pptx"),
    "video": ("demo.mp4", "captions.srt", "index.html", "storyboard.json"),
}


class Section(BaseModel):
    title: Label
    text: Body


class Slide(BaseModel):
    title: Label
    bullets: list[Line] = Field(min_length=1, max_length=5)
    notes: str = Field(default="", max_length=800)


class Proposal(BaseModel):
    title: Label
    summary: Body
    sections: list[Section] = Field(min_length=2, max_length=10)
    slides: list[Slide] = Field(min_length=2, max_length=12)


class Scene(BaseModel):
    title: Label
    caption: Caption
    seconds: int = Field(ge=2, le=20, strict=True)
    narration: str = Field(default="", max_length=280)
    visual: Literal["title", "steps", "tiles", "quote"] = "title"
    labels: list[Line] = Field(default_factory=list, max_length=8)
    asset: str = Field(default="", pattern=r"^(|[a-f0-9]{32})$")
    image_prompt: str = Field(default="", max_length=780)
    camera: Literal["push", "pull", "left", "right", "still"] = "push"


class Storyboard(BaseModel):
    title: Label
    scenes: list[Scene] = Field(min_length=2, max_length=12)
    sources: list[Label] = Field(default_factory=list, max_length=6)


def clean(text: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)


def office(folder: Path, proposal: Proposal) -> None:
    from docx import Document
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Inches, Pt

    doc = Document()
    doc.add_heading(clean(proposal.title), 0)
    doc.add_paragraph(clean(proposal.summary))
    for section in proposal.sections:
        doc.add_heading(clean(section.title), level=1)
        for paragraph in section.text.splitlines():
            if paragraph.strip():
                doc.add_paragraph(clean(paragraph))
    doc.save(folder / "proposal.docx")

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.3333), Inches(7.5)

    def text(slide, x: float, y: float, width: float, height: float, content: str, size: int, color: RGBColor,
             *, bold: bool = False) -> None:
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height)).text_frame
        box.word_wrap = True
        box.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        line = box.paragraphs[0]
        line.text = clean(content)
        line.font.name = "Microsoft YaHei"
        line.font.size = Pt(size)
        line.font.color.rgb = color
        line.font.bold = bold

    for slide_info in proposal.slides:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor(18, 27, 45)
        text(slide, .8, .6, 11.7, 1.6, slide_info.title, 34, RGBColor(239, 244, 255), bold=True)
        for index, bullet in enumerate(slide_info.bullets):
            text(slide, 1.0, 2.3 + index * .92, 11.1, .87, "•  " + bullet, 22, RGBColor(210, 226, 241))
        if slide_info.notes:
            slide.notes_slide.notes_text_frame.text = clean(slide_info.notes)
    deck.core_properties.title = clean(proposal.title)
    deck.save(folder / "presentation.pptx")


def _srt(seconds: int) -> str:
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02},000"


def video_project(folder: Path, storyboard: Storyboard, frame: Format) -> None:
    width, height = (1920, 1080) if frame == "landscape" else (1080, 1920)
    total = sum(scene.seconds for scene in storyboard.scenes)
    sections, captions, start = [], [], 0
    for index, scene in enumerate(storyboard.scenes, 1):
        title = " ".join(clean(scene.title).split())
        caption = " ".join(clean(scene.caption).split())
        sections.append(
            f'<section id="scene-{index}" class="clip" data-start="{start}" data-duration="{scene.seconds}" '
            f'data-track-index="0" {"hidden" if index > 1 else ""}>'
            f'<h2 style="--size:{54 if len(title) > 45 else 74}px">{escape(title)}</h2>'
            f'<p style="--size:{36 if len(caption) > 85 else 44}px">{escape(caption)}</p></section>'
        )
        captions.append(f"{index}\n{_srt(start)} --> {_srt(start + scene.seconds)}\n{caption}\n")
        start += scene.seconds
    (folder / "index.html").write_text(
        f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(clean(storyboard.title))}</title>
<style>
* {{box-sizing:border-box}} body {{margin:0;background:#101a2b;color:#eff5ff;font-family:system-ui,sans-serif}}
#demo {{position:relative;width:{width}px;height:{height}px;overflow:hidden}}
.clip[hidden] {{display:none}}
.clip {{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:6vh 10%;gap:4%;
background:radial-gradient(ellipse at 80% 20%,#263c60,#101a2b 68%)}}
h2,p {{margin:0;overflow-wrap:anywhere;white-space:pre-line}}
h2 {{font-size:var(--size);line-height:1.2}}
h2::before {{content:"";display:block;width:2em;height:.12em;background:#89dbd0;margin-bottom:.65em}}
p {{font-size:var(--size);line-height:1.48;color:#c2d3ef}}
</style></head><body>
<main id="demo" data-composition-id="demo" data-start="0" data-width="{width}" data-height="{height}" data-duration="{total}">
{"".join(sections)}</main>
<script>
const cards = Array.from(document.querySelectorAll(".clip"));
function seek(t) {{
  for (const card of cards) {{
    const start = Number(card.dataset.start), elapsed = t - start;
    card.hidden = elapsed < 0 || elapsed >= Number(card.dataset.duration);
    const entrance = start === 0 ? 1 : Math.max(0, Math.min(elapsed / .25, 1));
    card.style.opacity = .55 + entrance * .45;
    card.firstElementChild.style.transform = "translateY(" + (1 - entrance) * 24 + "px)";
  }}
}}
window.__timelines = window.__timelines || {{}};
window.__timelines["demo"] = {{seek, duration: () => {total}, pause() {{}}}};
seek(0);
</script>
</body></html>""", encoding="utf-8",
    )
    (folder / "captions.srt").write_text("\n".join(captions), encoding="utf-8")
    (folder / "storyboard.json").write_text(json.dumps(storyboard.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
