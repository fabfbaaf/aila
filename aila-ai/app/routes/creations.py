"""作品页的两个制作流程：审稿、导出和下载。"""

import asyncio
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..creation_assets import FILES, Kind
from ..creation_video import IMAGE_LIMIT
from ..creations import Brief, Creation, CreationError, Creations, ImageAsset
from ..deps import get_creations
from ..i18n import localize

router = APIRouter(prefix="/studio/creations")


class Revision(BaseModel):
    feedback: str = Field(default="", max_length=4000)


class SceneEdit(BaseModel):
    narration: str = Field(max_length=280)
    caption: str = Field(max_length=140)
    visual: Literal["title", "steps", "tiles", "quote"]
    labels: list[str] = Field(default_factory=list, max_length=8)
    asset: str = ""
    image_prompt: str | None = Field(default=None, max_length=780)
    camera: Literal["push", "pull", "left", "right", "still"] | None = None


def _item(operation: Callable[[], Creation], status: int = 409) -> Creation:
    try:
        item = operation()
    except CreationError as err:
        raise HTTPException(status, localize(str(err))) from err
    return item.model_copy(update={"error": localize(item.error)}) if item.error else item


@router.get("")
async def list_creations(kind: Kind, service: Creations = Depends(get_creations)) -> list[Creation]:
    return [_item(lambda: item) for item in service.recent(kind)]


@router.post("", status_code=202)
async def start(brief: Brief, service: Creations = Depends(get_creations)) -> Creation:
    return _item(lambda: service.start(brief))


@router.post("/images", status_code=201)
async def import_image(request: Request, name: str, service: Creations = Depends(get_creations)) -> ImageAsset:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > IMAGE_LIMIT:
            raise HTTPException(413, localize("图片素材不能超过 12 MB。"))
        data.extend(chunk)
    try:
        return await asyncio.to_thread(service.import_image, name, bytes(data))
    except CreationError as err:
        raise HTTPException(422, localize(str(err))) from err


@router.get("/image-service")
async def image_service(service: Creations = Depends(get_creations)) -> dict[str, bool]:
    return {"available": service.image_available()}


@router.get("/{key}")
async def get(key: str, service: Creations = Depends(get_creations)) -> Creation:
    return _item(lambda: service.get(key), 404)


@router.post("/{key}/action")
async def act(
    key: str, action: Literal["approve", "revise", "stop", "preview"], revision: Revision,
    service: Creations = Depends(get_creations),
) -> Creation:
    _item(lambda: service.get(key), 404)
    if action == "revise":
        return _item(lambda: service.revise(key, revision.feedback))
    return _item(lambda: getattr(service, action)(key))


@router.post("/{key}/illustrations", status_code=202)
async def illustrate(key: str, scene: int | None = None, service: Creations = Depends(get_creations)) -> Creation:
    _item(lambda: service.get(key), 404)
    return _item(lambda: service.illustrate(key, scene))


@router.get("/{key}/illustrations/{asset}")
async def illustration(key: str, asset: str, service: Creations = Depends(get_creations)) -> FileResponse:
    try:
        path = service.illustration_file(key, asset)
    except CreationError as err:
        raise HTTPException(404, localize(str(err))) from err
    return FileResponse(path, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})


@router.get("/{key}/files/{filename}")
async def download(key: str, filename: str, service: Creations = Depends(get_creations)) -> FileResponse:
    try:
        path = service.file(key, filename)
    except CreationError as err:
        raise HTTPException(404, str(err)) from err
    return FileResponse(path, filename=filename, media_type="application/octet-stream")


@router.post("/{key}/scenes/{index}")
async def edit_scene(key: str, index: int, edit: SceneEdit, service: Creations = Depends(get_creations)) -> Creation:
    return _item(lambda: service.edit_scene(key, index, **edit.model_dump()))


@router.get("/{key}/preview/{name:path}")
async def preview_file(key: str, name: str, service: Creations = Depends(get_creations)) -> FileResponse:
    try:
        path = service.preview_file(key, name)
    except CreationError as err:
        raise HTTPException(404, localize(str(err))) from err
    media = {"index.html": "text/html", "narration.wav": "audio/wav"}.get(name, "image/jpeg")
    return FileResponse(path, media_type=media, headers={
        "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                   "img-src 'self'; media-src 'self'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })


@router.get("/{key}/location")
async def location(key: str, filename: str | None = None, service: Creations = Depends(get_creations)) -> dict[str, str]:
    try:
        item = service.get(key)
        path = service.file(key, filename or FILES[item.brief.kind][0])
    except CreationError as err:
        raise HTTPException(404, str(err)) from err
    return {"path": str(path if filename else path.parent)}
