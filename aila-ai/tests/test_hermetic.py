"""测试不碰你的 aila-ai/.env：不读里面的密钥（不会用真的大模型、不连网），改设置也写不到它（conftest.py 开头）"""
import os
from pathlib import Path

from app import config, deps


def test_tests_do_not_read_the_real_env_file() -> None:
    real = Path(config.__file__).resolve().parents[1] / ".env"
    assert Path(os.environ["AILA_ENV_FILE"]) != real
    assert config.ENV_FILE != real and deps.ENV_FILE != real
    assert not config.ENV_FILE.exists()


def test_no_real_keys_in_settings() -> None:
    s = config.load_settings()
    assert not s.llm_api_key
    assert not os.environ.get("LLM_API_KEY") and not os.environ.get("SEARCH_API_KEY") and not os.environ.get("AILA_MAIL_PASS")


def test_startup_preload_uses_the_swappable_embedder(monkeypatch) -> None:  # noqa: ANN001
    """启动时预热向量模型走 deps.get_embedder：测试换成假的就不会真的加载（CI 上没模型时会去 Hugging Face 下载）"""
    from fastapi.testclient import TestClient

    from app.main import app

    called: list[int] = []
    monkeypatch.setattr(deps, "get_embedder", lambda: called.append(1))
    with TestClient(app):
        pass
    assert called == [1]
