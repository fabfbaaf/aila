"""配置：从环境变量和 aila-ai/.env 读取"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
# 一般就是 aila-ai/.env；同一台电脑跑两份服务（或测试）时可以指定别的文件
ENV_FILE = Path(os.getenv("AILA_ENV_FILE", str(ROOT / ".env")))
load_dotenv(ENV_FILE)


@dataclass(frozen=True)
class Settings:
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    search_provider: str
    search_api_key: str
    host: str
    port: int
    max_history: int
    voice: bool
    models_dir: Path
    tts_engine: str
    tts_speaker: int
    tts_speed: float
    wake_threshold: float
    end_silence: float
    asr_language: str
    data_dir: Path
    mcp_config: Path
    # 编程 Agent：用的模型（默认和对话一样）、上下文窗口（快满时压缩）、一轮最多几步
    coder_model: str = ""
    # 派出去查资料的子 Agent 用的模型（便宜、快的）；空 = 和 coder_model 一样
    coder_fast_model: str = ""
    # 分阶段的模型：出方案那一轮、/review 那一轮用的；空 = 和 coder_model 一样（实现还用 coder_model）
    coder_plan_model: str = ""
    coder_review_model: str = ""
    coder_context: int | None = None  # 只在用户明确配置时覆盖模型窗口
    coder_max_steps: int = 60
    computer_inventory: bool = True
    # 性格：说话风格（gentle 温柔 / lively 元气 / calm 冷静 / teasing 爱吐槽）、怎么称呼你、口头禅
    persona_style: str = "gentle"
    persona_call: str = ""
    persona_catchphrase: str = ""
    # 界面语言（桌面端设置里选的）：en 时她用英文回答
    language: str = "zh"
    # 对话的大脑：空 = 上面填的大模型；codex / claude = 本机的 Codex / Claude Code（app/brain.py）
    chat_brain: str = ""
    # 对话的大脑用哪个模型（它给的模型编号，比如 gpt-6-luna）；空 = 它自己的默认
    chat_brain_model: str = ""
    # 日历订阅链接（ICS）、邮箱和授权码（只读，见 app/agenda.py、app/mail.py）；都是私密的，不回显
    calendar_url: str = ""
    mail_user: str = ""
    mail_pass: str = ""
    mail_host: str = ""
    # 安装包里带的模型（语音合成 melo，在程序目录的 resources/models）；先找下载的（models_dir），再找这里
    bundled_models_dir: Path | None = None
    rerank_model_dir: str = ""
    # 对话模型图片能力，默认按模型名识别。
    llm_vision: str = "auto"
    image_base_url: str = ""
    image_model: str = ""
    image_api_key: str = ""
    image_reference: bool = False
    # 记忆笔记自己跟着记忆变（memory/notes.py 的 NotesKeeper）；跑记忆评测对比几种用法时关掉，免得笔记自己长回来
    memory_notes: bool = True
    # 别处的语音服务（AILA_TTS_ENGINE 是 cloud / sovits 时用，voice/remote.py）：地址、密钥、模型、音色（sovits 是参考音频路径）、参考音频说的话
    tts_base_url: str = ""
    tts_api_key: str = ""
    tts_model: str = ""
    tts_voice: str = ""
    tts_ref_text: str = ""

    @property
    def mock(self) -> bool:
        """没填密钥时用假模型，整条链路照样能跑通"""
        return not self.llm_api_key


def load_settings() -> Settings:
    coder_context = os.getenv("AILA_CODER_CONTEXT")
    return Settings(
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
        llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
        llm_model=os.getenv("LLM_MODEL", "deepseek-flash"),
        llm_vision=os.getenv("LLM_VISION", "auto").strip().lower(),
        image_base_url=os.getenv("AILA_IMAGE_BASE_URL", "").strip().rstrip("/"),
        image_model=os.getenv("AILA_IMAGE_MODEL", "").strip(),
        image_api_key=os.getenv("AILA_IMAGE_API_KEY", "").strip(),
        image_reference=os.getenv("AILA_IMAGE_REFERENCE", "").strip().lower() in ("on", "1", "true"),
        search_provider=os.getenv("SEARCH_PROVIDER", "bocha").strip().lower(),
        search_api_key=os.getenv("SEARCH_API_KEY", "").strip(),
        host=os.getenv("AILA_HOST", "127.0.0.1"),
        port=int(os.getenv("AILA_PORT", "8765")),
        max_history=int(os.getenv("AILA_MAX_HISTORY", "40")),
        voice=os.getenv("AILA_VOICE", "on").strip().lower() not in ("off", "0", "false"),
        models_dir=Path(os.getenv("AILA_MODELS_DIR", str(ROOT / "models"))),
        tts_engine=os.getenv("AILA_TTS_ENGINE", "melo").strip().lower(),
        tts_speaker=int(os.getenv("AILA_TTS_SPEAKER", "0")),
        tts_speed=float(os.getenv("AILA_TTS_SPEED", "1.0")),
        wake_threshold=float(os.getenv("AILA_WAKE_THRESHOLD", "0.25")),
        end_silence=float(os.getenv("AILA_END_SILENCE", "0.4")),
        asr_language=os.getenv("AILA_ASR_LANGUAGE", "zh").strip().lower(),
        # 知识库等本机数据（不进 Git）
        data_dir=Path(os.getenv("AILA_DATA_DIR", str(ROOT / "data"))),
        # 外部 MCP 服务的配置，参考 mcp.example.json
        mcp_config=Path(os.getenv("AILA_MCP_CONFIG", str(ROOT / "mcp.json"))),
        coder_model=os.getenv("AILA_CODER_MODEL", "").strip(),
        coder_fast_model=os.getenv("AILA_CODER_FAST_MODEL", "").strip(),
        coder_plan_model=os.getenv("AILA_CODER_PLAN_MODEL", "").strip(),
        coder_review_model=os.getenv("AILA_CODER_REVIEW_MODEL", "").strip(),
        coder_context=int(coder_context) if coder_context is not None else None,
        coder_max_steps=int(os.getenv("AILA_CODER_MAX_STEPS", "60")),
        computer_inventory=os.getenv("AILA_COMPUTER_INVENTORY", "on").strip().lower() not in ("off", "0", "false"),
        persona_style=os.getenv("AILA_PERSONA_STYLE", "gentle").strip().lower(),
        persona_call=os.getenv("AILA_PERSONA_CALL", "").strip()[:12],
        persona_catchphrase=os.getenv("AILA_PERSONA_CATCHPHRASE", "").strip()[:12],
        language="en" if os.getenv("AILA_LANGUAGE", "zh").strip().lower() == "en" else "zh",
        chat_brain_model=os.getenv("AILA_CHAT_BRAIN_MODEL", "").strip()[:100],
        chat_brain=os.getenv("AILA_CHAT_BRAIN", "").strip().lower() if os.getenv("AILA_CHAT_BRAIN", "").strip().lower() in ("codex", "claude", "antigravity", "codebuddy") else "",
        calendar_url=os.getenv("AILA_CALENDAR_URL", "").strip(),
        mail_user=os.getenv("AILA_MAIL_USER", "").strip(),
        mail_pass=os.getenv("AILA_MAIL_PASS", "").strip(),
        mail_host=os.getenv("AILA_MAIL_HOST", "").strip(),
        bundled_models_dir=Path(os.environ["AILA_BUNDLED_MODELS_DIR"]) if os.getenv("AILA_BUNDLED_MODELS_DIR") else None,
        rerank_model_dir=os.getenv("AILA_RERANK_MODEL_DIR", "").strip(),
        memory_notes=os.getenv("AILA_MEMORY_NOTES", "on").strip().lower() not in ("off", "0", "false"),
        tts_base_url=os.getenv("AILA_TTS_BASE_URL", "").strip(),
        tts_api_key=os.getenv("AILA_TTS_API_KEY", "").strip(),
        tts_model=os.getenv("AILA_TTS_MODEL", "").strip(),
        tts_voice=os.getenv("AILA_TTS_VOICE", "").strip(),
        tts_ref_text=os.getenv("AILA_TTS_REF_TEXT", "").strip(),
    )
