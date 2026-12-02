"""对话图像只接收本地 data URL。保留最近两张的图，其余用本机识字结果表示。"""

import base64
import io
import re
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, Field

from .config import Settings

MAX_SIDE = 1568
MAX_IMAGE_URL = 12_000_000
MAX_IMAGE_PIXELS = 40_000_000
MAX_RECENT_IMAGES = 2

VisionMode = Literal["auto", "on", "off"]
VISION_MODEL_PATTERNS = (
    r"gemini-", r"gpt-(?:4o|4\.1|5)(?:[a-z0-9.-]*$)", r"claude-", r"qwen.*-vl(?:-|$)", r"glm-4(?:\.\d+)?v(?:-|$)",
)


def model_can_see(model: str, mode: str = "auto") -> bool:
    if mode in ("on", "off"):
        return mode == "on"
    name = model.strip().lower().rsplit("/", 1)[-1]
    return any(re.match(pattern, name) for pattern in VISION_MODEL_PATTERNS)


def chat_accepts_images(settings: Settings, *, agent_image_input: bool | None = False) -> bool:
    """还没握手时可以在本地留图，实际发图由 ACP 能力决定。"""
    if settings.chat_brain:
        return agent_image_input is not False
    return not settings.mock and model_can_see(settings.llm_model, settings.llm_vision)


class TextPart(BaseModel):
    type: Literal["text"]
    text: str = Field(max_length=8000)


class ImageURL(BaseModel):
    url: str = Field(max_length=MAX_IMAGE_URL, pattern=r"^data:image/(?:png|jpeg|webp|gif|bmp);base64,")


class ImagePart(BaseModel):
    type: Literal["image_url"]
    image_url: ImageURL
    ocr: str = Field(default="", max_length=6000)


ContentPart = Annotated[TextPart | ImagePart, Field(discriminator="type")]
ChatContent = Annotated[str, Field(min_length=1, max_length=8000)] | Annotated[list[ContentPart], Field(min_length=1, max_length=16)]


def image_note(ocr: str) -> str:
    return f"[图片：{ocr.strip()}]" if ocr.strip() else "[图片]"


def as_text(content: ChatContent) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(p.text if isinstance(p, TextPart) else image_note(p.ocr) for p in content)


def load_chat_image(data: str) -> Image.Image:
    """解析剪贴板图片或兼容旧 OCR 客户端的裸 base64。"""
    payload = data.partition(",")[2] if data.startswith("data:") else data
    try:
        with Image.open(io.BytesIO(base64.b64decode(payload, validate=True))) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError("图片尺寸太大。")
            return image.copy()
    except Exception as err:
        raise ValueError("这不是一张能打开的图片。") from err


def image_data_url(image: Image.Image, format: Literal["JPEG", "PNG"] = "JPEG") -> str:
    output = io.BytesIO()
    image.save(output, format=format, quality=80)
    return f"data:image/{format.lower()};base64," + base64.b64encode(output.getvalue()).decode("ascii")


def prepare_image(image: Image.Image) -> str:
    """缩小长边、压成 JPEG，去掉原图的元数据。透明区铺白，保留文字的可读性。"""
    image = image.copy()
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    else:
        image = image.convert("RGB")
    image.info.clear()
    return image_data_url(image)


def apply_image_budget(contents: list[ChatContent], can_see: bool) -> list[str | list[dict]]:
    """顺着历史倒数图片，图外的 OCR 始终保留，交给模型的图块只含标准字段。"""
    budget = MAX_RECENT_IMAGES if can_see else 0
    result: list[str | list[dict]] = []
    for content in reversed(contents):
        if isinstance(content, str) or not budget:
            result.append(as_text(content))
            continue
        projected = []
        has_image = False
        for part in reversed(content):
            if isinstance(part, TextPart):
                projected.append({"type": "text", "text": part.text})
                continue
            if budget:
                try:
                    url = prepare_image(load_chat_image(part.image_url.url))
                except ValueError:
                    pass
                else:
                    budget -= 1
                    projected.append({"type": "image_url", "image_url": {"url": url}})
                    has_image = True
            projected.append({"type": "text", "text": image_note(part.ocr)})
        result.append(list(reversed(projected)) if has_image else as_text(content))
    return list(reversed(result))


def join_content(left: str | list[dict], right: str | list[dict]) -> str | list[dict]:
    if isinstance(left, str) and isinstance(right, str):
        return f"{left}\n{right}"
    before = [{"type": "text", "text": left + "\n"}] if isinstance(left, str) else left
    after = [{"type": "text", "text": "\n" + right}] if isinstance(right, str) else right
    return [*before, *after]
