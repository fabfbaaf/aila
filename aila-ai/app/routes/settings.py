"""设置：桌面端的设置窗口读写 AI 服务的配置（大模型、搜索、语音）。

改动写回 aila-ai/.env，并当场生效（只重新加载受影响的部分）。密钥只能写不能读：
读的时候只告诉「设没设」，免得密钥出现在界面、日志或别的程序里。
"""

import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import deps
from ..creation_images import image_service_url
from ..deps import get_model, mcp_status, status
from ..llm import ChatModel, classify_error
from ..models_download import missing as missing_models, present
from ..persona import PROFILE_MAX, STYLES, read_profile, save_profile
from ..vision import VisionMode, model_can_see
from ..voice.remote import service_url as tts_service_url

router = APIRouter(prefix="/settings")

TTS_ENGINES = [
    {"id": "melo", "name": "MeloTTS（中英混读，反应快）", "dirs": ["vits-melo-tts-zh_en"]},
    {"id": "kokoro", "name": "Kokoro（音色多，慢一倍）", "dirs": ["kokoro-multi-lang-v1_1", "kokoro-int8-multi-lang-v1_1"]},
    {"id": "matcha", "name": "Matcha（最快，只会中文）", "dirs": ["matcha-icefall-zh-baker"]},
    # 别处的语音服务（voice/remote.py）：不用下载模型，要填地址
    {"id": "cloud", "name": "云端语音（OpenAI 兼容接口，能挑音色、克隆）", "dirs": [], "remote": True},
    {"id": "sovits", "name": "GPT-SoVITS（用一段声音克隆）", "dirs": [], "remote": True},
]


def _imported() -> list[dict[str, Any]]:
    """自己导入的声音（models/voices 里的，models_import.py）：引擎编号是 voice:文件夹名"""
    from ..models_import import VOICE_PREFIX, voices

    return [{"id": VOICE_PREFIX + n, "name": f"{n}（导入的）", "remote": False, "installed": True, "imported": True}
            for n in voices(deps.settings.models_dir)]


def _engines() -> list[dict[str, Any]]:
    s = deps.settings
    bases = [b for b in (s.models_dir, s.bundled_models_dir) if b is not None]  # 下载的、安装包里带的
    return [{"id": e["id"], "name": e["name"], "remote": bool(e.get("remote")),
             "installed": bool(e.get("remote")) or any(present(b / d) for b in bases for d in e["dirs"])}
            for e in TTS_ENGINES]


@router.get("")
def read() -> dict[str, Any]:
    s = deps.settings
    return {
        "llm": {"baseUrl": s.llm_base_url, "model": s.llm_model, "apiKeySet": bool(s.llm_api_key),
                "vision": s.llm_vision,
                "coderModel": s.coder_model, "coderFastModel": s.coder_fast_model,
                "coderPlanModel": s.coder_plan_model, "coderReviewModel": s.coder_review_model},
        "search": {"provider": s.search_provider if s.search_provider in ("bocha", "tavily", "none") else "bocha",
                   "apiKeySet": bool(s.search_api_key)},
        "image": {"baseUrl": s.image_base_url, "model": s.image_model, "apiKeySet": bool(s.image_api_key),
                  "reference": s.image_reference},
        "computer": {"inventory": s.computer_inventory},
        # 订阅链接、授权码都不回显，只说填了没有；邮箱地址显示出来（你要认得是哪个邮箱）
        "agenda": {"calendarSet": bool(s.calendar_url), "mailUser": s.mail_user, "mailPassSet": bool(s.mail_pass),
                   "mailHost": s.mail_host},
        "persona": {"style": s.persona_style if s.persona_style in STYLES else "gentle", "call": s.persona_call,
                    "catchphrase": s.persona_catchphrase, "profile": read_profile(s.data_dir)},
        "language": s.language,
        # 对话的大脑：空 = 上面的大模型；codex / claude = 本机的 Codex / Claude Code
        "chatBrain": s.chat_brain,
        "chatBrainModel": s.chat_brain_model,
        "voice": {
            "enabled": s.voice,
            "ttsEngine": s.tts_engine,
            "ttsEngines": _engines() + _imported(),
            "ttsSpeaker": s.tts_speaker,
            "ttsSpeed": s.tts_speed,
            # 别处的语音服务：密钥不回显，只说填了没有
            "ttsBaseUrl": s.tts_base_url, "ttsApiKeySet": bool(s.tts_api_key), "ttsModel": s.tts_model,
            "ttsVoice": s.tts_voice, "ttsRefText": s.tts_ref_text,
            "wakeThreshold": s.wake_threshold,
            "endSilence": s.end_silence,
            "asrLanguage": s.asr_language,
            # 默认要的语音模型里还没下载的（安装包不带模型，设置页据此显示「下载语音模型」）
            "modelsMissing": missing_models(s.models_dir, s.bundled_models_dir),
        },
        "status": dict(status),
        "mcp": mcp_status(),
        "paths": {"env": str(deps.ENV_FILE), "models": str(s.models_dir), "data": str(s.data_dir), "mcp": str(s.mcp_config)},
    }


class SettingsUpdate(BaseModel):
    """只传要改的项。密钥传空字符串表示清掉"""

    llmBaseUrl: str | None = Field(default=None, max_length=300)
    llmModel: str | None = Field(default=None, min_length=1, max_length=100)
    llmVision: VisionMode | None = None
    llmApiKey: str | None = Field(default=None, max_length=300)
    # 编程 Agent 用的模型；空字符串 = 和对话一样
    coderModel: str | None = Field(default=None, max_length=100)
    # 查资料的子 Agent 用的模型；空字符串 = 和编程用的一样
    coderFastModel: str | None = Field(default=None, max_length=100)
    # 出方案、审查那一轮用的模型；空字符串 = 和编程用的一样
    coderPlanModel: str | None = Field(default=None, max_length=100)
    coderReviewModel: str | None = Field(default=None, max_length=100)
    computerInventory: bool | None = Field(default=None, strict=True)
    # 性格：风格、怎么称呼你、口头禅（空字符串 = 不用）
    personaStyle: Literal["gentle", "lively", "calm", "teasing"] | None = None
    personaCall: str | None = Field(default=None, max_length=12)
    personaCatchphrase: str | None = Field(default=None, max_length=12)
    # 人设补充：几句话，存在数据目录的文件里（不进 .env）
    personaProfile: str | None = Field(default=None, max_length=PROFILE_MAX * 2)
    language: Literal["zh", "en"] | None = None
    chatBrain: Literal["", "codex", "claude", "antigravity", "codebuddy"] | None = None
    chatBrainModel: str | None = Field(default=None, max_length=100, pattern=r"^[\w.\[\]:/-]*$")
    searchProvider: Literal["bocha", "tavily", "none"] | None = None
    searchApiKey: str | None = Field(default=None, max_length=300)
    imageBaseUrl: str | None = Field(default=None, max_length=300)
    imageModel: str | None = Field(default=None, max_length=100, pattern=r"^[\w./:-]*$")
    imageApiKey: str | None = Field(default=None, max_length=300)
    imageReference: bool | None = None
    # 自带的几种，或者导入的声音（voice:文件夹名，models_import.py）
    ttsEngine: str | None = Field(default=None, pattern=r"^(melo|kokoro|matcha|cloud|sovits|voice:[\w.-]{1,60})$")
    # 别处的语音服务（空字符串 = 清掉）：地址、密钥、模型、音色（GPT-SoVITS 是参考音频的路径）、参考音频说的话
    ttsBaseUrl: str | None = Field(default=None, max_length=300)
    ttsApiKey: str | None = Field(default=None, max_length=300)
    ttsModel: str | None = Field(default=None, max_length=200)
    ttsVoice: str | None = Field(default=None, max_length=500)
    ttsRefText: str | None = Field(default=None, max_length=300)
    ttsSpeaker: int | None = Field(default=None, ge=0, le=200)
    ttsSpeed: float | None = Field(default=None, ge=0.5, le=2.0)
    wakeThreshold: float | None = Field(default=None, ge=0.05, le=0.6)
    endSilence: float | None = Field(default=None, ge=0.2, le=1.5)
    asrLanguage: Literal["zh", "auto"] | None = None
    # 日历订阅链接、邮箱、授权码、IMAP 服务器（空字符串 = 清掉）
    calendarUrl: str | None = Field(default=None, max_length=2000)
    mailUser: str | None = Field(default=None, max_length=200)
    mailPass: str | None = Field(default=None, max_length=200)
    mailHost: str | None = Field(default=None, max_length=200)

    @field_validator("calendarUrl")
    @classmethod
    def _calendar(cls, v: str | None) -> str | None:
        if v and not v.strip().startswith(("https://", "http://", "webcal://")):
            raise ValueError("日历订阅链接要以 https:// 或 webcal:// 开头")
        return v.strip() if v is not None else v

    @field_validator("mailUser")
    @classmethod
    def _mail(cls, v: str | None) -> str | None:
        if v and "@" not in v:
            raise ValueError("邮箱地址不对")
        return v.strip() if v is not None else v

    @field_validator("mailPass", "mailHost")
    @classmethod
    def _plain(cls, v: str | None) -> str | None:
        if v is not None and any(c.isspace() for c in v.strip()):
            raise ValueError("里面不应该有空格")
        return v.strip() if v is not None else v

    @field_validator("llmBaseUrl")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith(("http://", "https://")):
            raise ValueError("地址要以 http:// 或 https:// 开头")
        return v.rstrip("/") if v else v

    @field_validator("personaCall", "personaCatchphrase")
    @classmethod
    def _short(cls, v: str | None) -> str | None:
        if v is not None and any(not ch.isprintable() for ch in v):
            raise ValueError("不能有换行或控制字符")
        return v.strip() if v is not None else v

    @field_validator("imageBaseUrl")
    @classmethod
    def _image_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        value = v.strip().rstrip("/")
        if value and not image_service_url(value):
            raise ValueError("生图地址要用 HTTPS，本机地址可用 HTTP。")
        return value

    @field_validator("ttsBaseUrl")
    @classmethod
    def _tts_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        value = v.strip().rstrip("/")
        if value and not tts_service_url(value):
            raise ValueError("语音服务的地址要用 HTTPS，本机、局域网里的可以用 HTTP")
        return value

    @field_validator("ttsModel", "ttsVoice", "ttsRefText")
    @classmethod
    def _line(cls, v: str | None) -> str | None:
        if v is not None and any(not ch.isprintable() for ch in v):
            raise ValueError("不能有换行或控制字符")
        return v.strip() if v is not None else v

    @field_validator("llmApiKey", "searchApiKey", "imageApiKey", "ttsApiKey")
    @classmethod
    def _key(cls, v: str | None) -> str | None:
        if v is not None and any(c.isspace() for c in v.strip()):
            raise ValueError("密钥里不应该有空格")
        return v.strip() if v is not None else v


ENV_NAMES = {
    "llmBaseUrl": "LLM_BASE_URL", "llmModel": "LLM_MODEL", "llmApiKey": "LLM_API_KEY", "llmVision": "LLM_VISION",
    "coderModel": "AILA_CODER_MODEL", "coderFastModel": "AILA_CODER_FAST_MODEL",
    "coderPlanModel": "AILA_CODER_PLAN_MODEL", "coderReviewModel": "AILA_CODER_REVIEW_MODEL",
    "computerInventory": "AILA_COMPUTER_INVENTORY",
    "personaStyle": "AILA_PERSONA_STYLE", "personaCall": "AILA_PERSONA_CALL", "personaCatchphrase": "AILA_PERSONA_CATCHPHRASE", "language": "AILA_LANGUAGE", "chatBrain": "AILA_CHAT_BRAIN", "chatBrainModel": "AILA_CHAT_BRAIN_MODEL",
    "searchProvider": "SEARCH_PROVIDER", "searchApiKey": "SEARCH_API_KEY",
    "imageBaseUrl": "AILA_IMAGE_BASE_URL", "imageModel": "AILA_IMAGE_MODEL",
    "imageApiKey": "AILA_IMAGE_API_KEY", "imageReference": "AILA_IMAGE_REFERENCE",
    "calendarUrl": "AILA_CALENDAR_URL", "mailUser": "AILA_MAIL_USER", "mailPass": "AILA_MAIL_PASS", "mailHost": "AILA_MAIL_HOST",
    "ttsEngine": "AILA_TTS_ENGINE", "ttsSpeaker": "AILA_TTS_SPEAKER", "ttsSpeed": "AILA_TTS_SPEED",
    "ttsBaseUrl": "AILA_TTS_BASE_URL", "ttsApiKey": "AILA_TTS_API_KEY", "ttsModel": "AILA_TTS_MODEL",
    "ttsVoice": "AILA_TTS_VOICE", "ttsRefText": "AILA_TTS_REF_TEXT",
    "wakeThreshold": "AILA_WAKE_THRESHOLD", "endSilence": "AILA_END_SILENCE", "asrLanguage": "AILA_ASR_LANGUAGE",
}


@router.put("")
def write(update: SettingsUpdate) -> dict[str, Any]:
    changes = update.model_dump(exclude_none=True)
    if "personaProfile" in changes:
        save_profile(deps.settings.data_dir, changes.pop("personaProfile"))
    picked = next((e for e in _engines() + _imported() if e["id"] == changes.get("ttsEngine")), None)
    if "ttsEngine" in changes and picked is None:
        raise HTTPException(status_code=422, detail="没有这个导入的声音：去设置 → 语音重新导入")
    if "ttsEngine" in changes and not picked["installed"]:
        raise HTTPException(status_code=422, detail="这个语音引擎的模型还没下载（scripts/download_models.py）")
    reloaded = deps.apply({ENV_NAMES[k]: str(v) for k, v in changes.items()})
    return {"reloaded": reloaded, "settings": read()}


@router.post("/test")
async def test_llm(model: ChatModel = Depends(get_model)) -> dict[str, Any]:
    """测试大模型能不能连上：密钥、地址、模型名都对才算通"""
    if not hasattr(model, "ping"):
        return {"ok": False, "message": "还没有填大模型密钥，现在用的是内置的假模型"}
    t0 = time.perf_counter()
    try:
        await model.ping()
    except Exception as err:
        _, message = classify_error(err)
        return {"ok": False, "message": f"{message}（{type(err).__name__}）"}
    result = {"ok": True, "message": f"连上了，用时 {round((time.perf_counter() - t0) * 1000)} 毫秒"}
    if hasattr(model, "ping_vision") and model_can_see(model.name, deps.settings.llm_vision):
        try:
            result["vision"] = await model.ping_vision()
        except Exception:
            result["vision"] = False
    return result
