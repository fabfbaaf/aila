"""作品页的两个制作流程：审稿、导出和下载。"""

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..creation_assets import FILES, Kind
from ..creations import Brief, Creation, CreationError, Creations
from ..deps import get_creations
from ..i18n import localize

router = APIRouter(prefix="/studio/creations")


class Revision(BaseModel):
    feedback: str = Field(default="", max_length=4000)


def _item(operation: Callable[[], Creation], status: int = 409) -> Creation:
    try:
        item = operation()
    except CreationError as err:
        raise HTTPException(status, str(err)) from err
    return item.model_copy(update={"error": localize(item.error)}) if item.error else item


@router.get("")
async def list_creations(kind: Kind, service: Creations = Depends(get_creations)) -> list[Creation]:
    return [_item(lambda: item) for item in service.recent(kind)]


@router.post("", status_code=202)
async def start(brief: Brief, service: Creations = Depends(get_creations)) -> Creation:
    return _item(lambda: service.start(brief))


@router.get("/{key}")
async def get(key: str, service: Creations = Depends(get_creations)) -> Creation:
    return _item(lambda: service.get(key), 404)


@router.post("/{key}/action")
async def act(
    key: str, action: Literal["approve", "revise", "stop"], revision: Revision,
    service: Creations = Depends(get_creations),
) -> Creation:
    _item(lambda: service.get(key), 404)
    if action == "revise":
        return _item(lambda: service.revise(key, revision.feedback))
    return _item(lambda: getattr(service, action)(key))


@router.get("/{key}/files/{filename}")
async def download(key: str, filename: str, service: Creations = Depends(get_creations)) -> FileResponse:
    try:
        path = service.file(key, filename)
    except CreationError as err:
        raise HTTPException(404, str(err)) from err
    return FileResponse(path, filename=filename, media_type="application/octet-stream")


@router.get("/{key}/location")
async def location(key: str, filename: str | None = None, service: Creations = Depends(get_creations)) -> dict[str, str]:
    try:
        item = service.get(key)
        path = service.file(key, filename or FILES[item.brief.kind][0])
    except CreationError as err:
        raise HTTPException(404, str(err)) from err
    return {"path": str(path if filename else path.parent)}
