"""艾拉的「嗓子」换成别处的语音服务：音色可以挑、可以克隆（本机的三种引擎只有固定的几种声音）。

两种接法，都是一句一句请求（和本机引擎一样，桌面端会提前请求后面一两句，几句可以同时合成）：
- cloud：OpenAI 兼容的「文字转语音」接口（POST {地址}/audio/speech）。硅基流动（CosyVoice2、fish-speech，
  上传一段声音就能克隆）、OpenAI、各种本机起的兼容服务都是这个格式。要地址、密钥、模型名、音色
- sovits：GPT-SoVITS 的 api_v2（POST {地址}/tts），一般在本机或局域网里跑。给一段几秒的参考音频和里面说的话，
  就用这个声音念。要地址、参考音频的路径（GPT-SoVITS 那台机器上的）、参考音频说的话

为什么返回的还是 float32 采样、固定采样率：和本机引擎一个样子，/tts 接口和做视频配音（creation_video.py）都不用改。
要的是 WAV（PCM16），各家的采样率不一样，统一换成 24kHz。

规矩：
- 她说的话会发到这个服务：设置页上写清楚；地址只许 HTTPS，或者本机、局域网里的 HTTP（密钥不在公网上明着传）
- 密钥只写不读（和大模型密钥一样，存在 .env）
- 出错时给一句能看懂的话（密钥不对、地址连不上、音色不存在……），桌面端试听时显示出来；平时这句就只显示文字
"""

import io
import ipaddress
import wave
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import numpy as np

SAMPLE_RATE = 24_000
REMOTE_ENGINES = ("cloud", "sovits")


class RemoteTtsError(RuntimeError):
    """别处的语音服务没合成出来：message 是给人看的"""


@dataclass(frozen=True)
class RemoteConfig:
    engine: str
    base_url: str
    api_key: str = ""
    model: str = ""
    # cloud：音色（比如 FunAudioLLM/CosyVoice2-0.5B:anna，或者克隆后拿到的编号）；sovits：参考音频的路径
    voice: str = ""
    # sovits：参考音频里说的话
    ref_text: str = ""
    speed: float = 1.0
    timeout: float = 15.0


def service_url(value: str) -> bool:
    """语音服务的地址：HTTPS，或者本机、局域网里的 HTTP（GPT-SoVITS 一般在本机或家里另一台有显卡的电脑上）"""
    if not value or any(c.isspace() or not c.isprintable() for c in value):
        return False
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname or ""
    except ValueError:
        return False
    if not host or port == 0 or url.username is not None or url.query or url.fragment:
        return False
    if url.scheme == "https":
        return True
    if url.scheme != "http":
        return False
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False  # 公网域名要 HTTPS
    return ip.is_loopback or ip.is_private


def decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    """WAV（PCM16，单声道或多声道）→ float32 单声道采样和采样率"""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            width, channels, rate = w.getsampwidth(), w.getnchannels(), w.getframerate()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as err:
        raise RemoteTtsError("语音服务返回的不是 WAV 声音：看看它支不支持 wav 格式") from err
    if width != 2:
        raise RemoteTtsError("语音服务返回的 WAV 不是 16 位的，念不了")
    samples = np.frombuffer(frames[: len(frames) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples[: samples.size // channels * channels].reshape(-1, channels).mean(axis=1)
    return samples, rate


def resample(samples: np.ndarray, rate: int, target: int = SAMPLE_RATE) -> np.ndarray:
    """线性插值换采样率：念出来的话够用，不加依赖"""
    if rate == target or samples.size == 0:
        return samples.astype(np.float32)
    n = max(1, round(samples.size * target / rate))
    x = np.linspace(0, samples.size - 1, n)
    return np.interp(x, np.arange(samples.size), samples).astype(np.float32)


def _why(resp: httpx.Response) -> str:
    """出错时给人看的一句话"""
    code = resp.status_code
    if code in (401, 403):
        return "语音服务说密钥不对或者没有权限：检查一下密钥"
    if code == 404:
        return "语音服务没有这个接口：检查一下地址（OpenAI 兼容的一般以 /v1 结尾）"
    if code == 429:
        return "语音服务说请求太多了或者额度用完了，过一会儿再试"
    detail = ""
    try:
        body = resp.json()
        detail = str(body.get("message") or body.get("detail") or body.get("error") or "")[:120] if isinstance(body, dict) else ""
    except ValueError:
        detail = resp.text[:120]
    return f"语音服务返回 {code}" + (f"：{detail}" if detail else "")


class RemoteVoice:
    """和本机的 Voice 一个样子：synthesize(text) → float32 采样（24kHz）"""

    sample_rate = SAMPLE_RATE

    def __init__(self, cfg: RemoteConfig, client: httpx.Client | None = None) -> None:
        if cfg.engine not in REMOTE_ENGINES:
            raise ValueError(f"不认识的语音服务：{cfg.engine}")
        if not service_url(cfg.base_url):
            raise ValueError("语音服务的地址要用 HTTPS，本机、局域网里的可以用 HTTP")
        if cfg.engine == "cloud" and not (cfg.model and cfg.voice):
            raise ValueError("云端语音要填模型和音色")
        if cfg.engine == "sovits" and not (cfg.voice and cfg.ref_text):
            raise ValueError("GPT-SoVITS 要填参考音频的路径和里面说的话")
        self._cfg = cfg
        # 合成在别处，几句可以同时请求（httpx.Client 可以多个线程一起用），不像本机引擎要排队
        self._client = client or httpx.Client(timeout=cfg.timeout, follow_redirects=False)

    @property
    def name(self) -> str:
        return self._cfg.engine

    def _request(self, text: str, speed: float) -> httpx.Response:
        c = self._cfg
        base = c.base_url.rstrip("/")
        if c.engine == "cloud":
            headers = {"Authorization": f"Bearer {c.api_key}"} if c.api_key else {}
            body = {"model": c.model, "input": text, "voice": c.voice, "response_format": "wav", "speed": speed}
            return self._client.post(f"{base}/audio/speech", json=body, headers=headers)
        body = {"text": text, "text_lang": "auto", "ref_audio_path": c.voice, "prompt_text": c.ref_text,
                "prompt_lang": "auto", "media_type": "wav", "streaming_mode": False, "speed_factor": speed,
                "text_split_method": "cut0"}  # 已经是一句了，不用它再切
        return self._client.post(f"{base}/tts", json=body)

    def synthesize(self, text: str, speed: float | None = None) -> np.ndarray | None:
        """返回 float32 采样（24kHz）；没有能念的内容时返回 None。合成不出来抛 RemoteTtsError"""
        from .tts import clean_for_speech  # tts.py 导入时就加载 sherpa-onnx：设置页只用这里的 service_url，不跟着加载

        cleaned = clean_for_speech(text)
        if not cleaned:
            return None
        try:
            resp = self._request(cleaned, speed or self._cfg.speed)
        except httpx.TimeoutException as err:
            raise RemoteTtsError("语音服务太久没回应：它可能太忙，或者地址不对") from err
        except httpx.HTTPError as err:
            raise RemoteTtsError("连不上语音服务：检查一下地址，GPT-SoVITS 的话看看它开着没有") from err
        if resp.status_code != 200:
            raise RemoteTtsError(_why(resp))
        samples, rate = decode_wav(resp.content)
        samples = resample(samples, rate)
        return samples if samples.size else None
