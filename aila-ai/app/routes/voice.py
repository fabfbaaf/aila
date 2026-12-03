"""语音：/tts（一句话转语音）、/voice（麦克风音频进来，唤醒和识别结果出去）、/voice/warmup（提前加载模型）

语音模型占好几百 MB，服务启动时不加载：桌面端开着「说话」或「唤醒」时调 /voice/warmup 在后台先加载，
没调的话第一次用到时加载（那一次会慢几秒）。
"""

import asyncio
import json
import logging
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from ..deps import get_ears, get_voice, status
from ..security import LOCAL_ORIGIN
from ..voice import float_to_wav, pcm16_to_float
from ..voice.remote import RemoteTtsError

log = logging.getLogger("aila")
router = APIRouter()


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    speed: float | None = Field(default=None, ge=0.5, le=2.0)


class Warmup(BaseModel):
    tts: bool = False
    ears: bool = False


@router.post("/voice/warmup")
async def warmup(req: Warmup) -> dict[str, str]:
    """在后台加载要用的语音模型（已经加载好、正在加载的不重复），马上返回现在的状态"""
    for wanted, kind, load in ((req.tts, "tts", get_voice), (req.ears, "ears", get_ears)):
        if wanted and status[kind] == "idle":
            status[kind] = "loading"  # 先占上，免得连着两次请求开两个线程
            threading.Thread(target=load, daemon=True).start()
    return {"tts": status["tts"], "ears": status["ears"]}


@router.post("/tts")
async def tts(req: TtsRequest, voice: Any = Depends(get_voice)) -> Response:
    """一句话转语音。没有能念的内容（只有标点、网址）时返回 204"""
    if voice is None:
        raise HTTPException(status_code=503, detail=f"语音合成不可用：{status['tts']}")
    t0 = time.perf_counter()
    try:
        samples = await asyncio.to_thread(voice.synthesize, req.text, req.speed)
    except RemoteTtsError as err:  # 别处的语音服务没合成出来：桌面端这句只显示文字，试听时把原因给你看
        raise HTTPException(status_code=502, detail=str(err)) from err
    if samples is None:
        return Response(status_code=204)
    ms = round((time.perf_counter() - t0) * 1000)
    return Response(float_to_wav(samples, voice.sample_rate), media_type="audio/wav", headers={"X-Synth-Ms": str(ms)})


@router.websocket("/voice")
async def voice_ws(ws: WebSocket, ears: Any = Depends(get_ears)) -> None:
    """二进制消息：16kHz 单声道 16 位 PCM。文本消息：{"type": "mode", "mode": "off|wake|listen"}

    浏览器里任何网页都能连 ws://127.0.0.1，所以只接受本机页面和桌面端（没有 Origin 或 file://）
    """
    origin = ws.headers.get("origin")
    if origin and not LOCAL_ORIGIN.match(origin):
        log.warning("拒绝了来自 %s 的语音连接", origin)
        await ws.close(code=1008)
        return
    await ws.accept()
    if ears is None:
        await ws.send_json({"type": "error", "message": f"语音识别不可用：{status['ears']}"})
        await ws.close()
        return

    listener = ears.new_listener()
    await ws.send_json({"type": "ready", "mode": listener.mode})
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                # 识别要一两百毫秒，放到线程里；同一条连接按顺序处理
                for event in await asyncio.to_thread(listener.feed, pcm16_to_float(msg["bytes"])):
                    await ws.send_json(event)
            elif msg.get("text"):
                cmd = _parse_command(msg["text"])
                if cmd.get("type") == "mode" and cmd.get("mode") in ("off", "wake", "listen"):
                    listener.set_mode(cmd["mode"])
                    await ws.send_json({"type": "mode", "mode": listener.mode})
    except WebSocketDisconnect:
        pass


def _parse_command(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
