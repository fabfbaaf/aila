"""别处的语音服务（voice/remote.py）：请求的样子、换采样率、出错给人看的话、地址规矩、设置里密钥只写不读"""

import io
import json
import wave
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import deps
from app.main import app
from app.voice.remote import SAMPLE_RATE, RemoteConfig, RemoteTtsError, RemoteVoice, decode_wav, service_url
from tests.test_settings import env  # noqa: F401  设置写到临时的 .env


def wav(seconds: float = 0.5, rate: int = 16000, channels: int = 1) -> bytes:
    t = np.linspace(0, seconds, round(seconds * rate), endpoint=False)
    tone = (np.sin(2 * np.pi * 220 * t) * 0.3 * 32767).astype("<i2")
    if channels > 1:
        tone = np.repeat(tone, channels)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(tone.tobytes())
    return buf.getvalue()


def voice(cfg: RemoteConfig, handler: object) -> tuple[RemoteVoice, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)  # type: ignore[operator]

    return RemoteVoice(cfg, httpx.Client(transport=httpx.MockTransport(respond))), seen


CLOUD = RemoteConfig("cloud", "https://api.example.test/v1", "sk-tts", "FunAudioLLM/CosyVoice2-0.5B",
                     "FunAudioLLM/CosyVoice2-0.5B:anna")
SOVITS = RemoteConfig("sovits", "http://127.0.0.1:9880", voice="D:/voices/aila.wav", ref_text="今天天气真好。")


def test_cloud_asks_the_openai_way_and_comes_back_at_24k() -> None:
    """OpenAI 兼容：POST /audio/speech，带密钥、模型、音色，要 wav；16kHz 的声音换成 24kHz（和本机引擎一样，做视频配音也能用）"""
    v, seen = voice(CLOUD, lambda r: httpx.Response(200, content=wav(0.5, 16000)))
    samples = v.synthesize("**你好**，我是艾拉！https://x.test", speed=1.2)
    req = seen[0]
    assert str(req.url) == "https://api.example.test/v1/audio/speech"
    assert req.headers["authorization"] == "Bearer sk-tts"
    body = json.loads(req.content)
    assert body == {"model": "FunAudioLLM/CosyVoice2-0.5B", "input": "你好，我是艾拉！", "voice": "FunAudioLLM/CosyVoice2-0.5B:anna",
                    "response_format": "wav", "speed": 1.2}  # 念出来很怪的（Markdown、网址）先去掉
    assert samples is not None and samples.dtype == np.float32 and abs(samples.size - SAMPLE_RATE // 2) <= 1
    assert v.sample_rate == SAMPLE_RATE and v.synthesize("……") is None and len(seen) == 1  # 没有能念的不去请求


def test_sovits_sends_the_reference_audio() -> None:
    v, seen = voice(SOVITS, lambda r: httpx.Response(200, content=wav(0.2, 32000, channels=2)))
    samples = v.synthesize("你好呀")
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "http://127.0.0.1:9880/tts" and "authorization" not in seen[0].headers
    assert (body["text"], body["ref_audio_path"], body["prompt_text"], body["media_type"]) == ("你好呀", "D:/voices/aila.wav", "今天天气真好。", "wav")
    assert samples is not None and abs(samples.size - round(0.2 * SAMPLE_RATE)) <= 1  # 双声道 32kHz 也行


@pytest.mark.parametrize(("handler", "words"), [
    (lambda r: httpx.Response(401, json={"message": "Invalid token"}), "密钥不对"),
    (lambda r: httpx.Response(404), "检查一下地址"),
    (lambda r: httpx.Response(429), "额度"),
    (lambda r: httpx.Response(400, json={"message": "voice not found"}), "voice not found"),
    (lambda r: httpx.Response(200, content=b"ID3 not a wav"), "不是 WAV"),
])
def test_errors_say_what_happened(handler: object, words: str) -> None:
    v, _ = voice(CLOUD, handler)
    with pytest.raises(RemoteTtsError, match=words):
        v.synthesize("你好")


def test_cannot_connect() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    v, _ = voice(SOVITS, down)
    with pytest.raises(RemoteTtsError, match="连不上"):
        v.synthesize("你好")


def test_address_rules_and_required_fields() -> None:
    """HTTPS，或者本机、局域网里的 HTTP（密钥不在公网上明着传）"""
    for ok in ("https://api.siliconflow.cn/v1", "http://127.0.0.1:9880", "http://localhost:9880", "http://192.168.1.20:9880"):
        assert service_url(ok), ok
    for bad in ("http://api.example.test/v1", "ftp://127.0.0.1", "https://key@x.test", "https://x.test/?a=1", "", "http://8.8.8.8"):
        assert not service_url(bad), bad
    with pytest.raises(ValueError, match="模型和音色"):
        RemoteVoice(RemoteConfig("cloud", "https://x.test/v1", model="m"))
    with pytest.raises(ValueError, match="参考音频"):
        RemoteVoice(RemoteConfig("sovits", "http://127.0.0.1:9880", voice="a.wav"))
    with pytest.raises(RemoteTtsError):
        decode_wav(b"")


def test_tts_endpoint_turns_remote_errors_into_502(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        sample_rate = SAMPLE_RATE

        def synthesize(self, text: str, speed: float | None = None) -> None:
            raise RemoteTtsError("语音服务说密钥不对或者没有权限：检查一下密钥")

    app.dependency_overrides[deps.get_voice] = lambda: Broken()
    try:
        res = TestClient(app).post("/tts", json={"text": "你好"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 502 and "密钥不对" in res.json()["detail"]


def test_settings_keep_the_tts_key_write_only(env: Path) -> None:  # noqa: F811
    client = TestClient(app)
    assert client.put("/settings", json={"ttsBaseUrl": "http://api.example.test/v1"}).status_code == 422
    assert client.put("/settings", json={"ttsRefText": "第一行\n第二行"}).status_code == 422
    res = client.put("/settings", json={
        "ttsEngine": "cloud", "ttsBaseUrl": "https://api.example.test/v1/", "ttsApiKey": "sk-only-tts",
        "ttsModel": "FunAudioLLM/CosyVoice2-0.5B", "ttsVoice": "FunAudioLLM/CosyVoice2-0.5B:anna",
    })
    assert res.status_code == 200 and "tts" in res.json()["reloaded"] and "sk-only-tts" not in res.text
    got = client.get("/settings").json()["voice"]
    assert (got["ttsEngine"], got["ttsBaseUrl"], got["ttsApiKeySet"], got["ttsVoice"]) == \
        ("cloud", "https://api.example.test/v1", True, "FunAudioLLM/CosyVoice2-0.5B:anna")
    assert next(e for e in got["ttsEngines"] if e["id"] == "sovits")["installed"]  # 别处的服务不用下载模型
    assert "AILA_TTS_API_KEY=sk-only-tts" in env.read_text(encoding="utf-8")
