"""设置接口：读的时候不泄露密钥、写回 .env 并当场生效、参数检查；以及只接受本机请求"""

import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import deps, envfile
from app.llm import MockModel, OpenAICompatibleModel
from app.main import app

EXAMPLE = """# 大模型
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
# 留空时用假模型
LLM_API_KEY=

SEARCH_PROVIDER=bocha
"""


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """设置写到临时的 .env；测完把进程环境变量、配置和缓存都恢复"""
    path = tmp_path / ".env"
    path.write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.setattr(deps, "ENV_FILE", path)
    monkeypatch.setattr(deps, "get_voice", lambda: None)  # 别在测试里真的去加载语音模型
    monkeypatch.setattr(deps, "get_ears", lambda: None)
    saved_env, saved_settings = dict(os.environ), deps.settings
    # 真的 aila-ai/.env 在导入时已经读进环境变量：模型这些也要去掉，不然你在设置里改过模型，这里就跟着变
    for key in ("LLM_API_KEY", "SEARCH_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "AILA_CODER_MODEL", "AILA_CODER_FAST_MODEL",
                "SEARCH_PROVIDER"):
        os.environ.pop(key, None)
    # 固定用例里的对话模型，避免测试结果受本机配置影响。
    monkeypatch.setenv("LLM_MODEL", "deepseek-chat")
    monkeypatch.setenv("AILA_DATA_DIR", str(tmp_path / "data"))  # 别在 aila-ai/data 里建资料库
    # 改设置时是按环境变量重新加载的：照 EXAMPLE 放进去，不跟着默认值或真的 .env 走
    monkeypatch.setenv("LLM_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("LLM_MODEL", "deepseek-chat")
    monkeypatch.setenv("SEARCH_PROVIDER", "bocha")
    deps.settings = replace(deps.settings, llm_api_key="", search_api_key="", data_dir=tmp_path / "data",
                            llm_base_url="https://api.deepseek.com", llm_model="deepseek-chat", coder_model="", coder_fast_model="")
    for cached in (deps.get_model, deps.get_registry, deps.get_knowledge):
        cached.cache_clear()
    yield path
    os.environ.clear()
    os.environ.update(saved_env)
    deps.settings = saved_settings
    for cached in (deps.get_model, deps.get_registry, deps.get_knowledge):
        cached.cache_clear()


def test_api_key_is_write_only(env: Path) -> None:
    client = TestClient(app)
    res = client.put("/settings", json={"llmApiKey": "sk-test-123", "llmModel": "deepseek-reasoner"})
    assert res.status_code == 200
    assert "model" in res.json()["reloaded"]

    body = client.get("/settings").text
    assert "sk-test-123" not in body  # 读的时候只告诉设没设
    assert client.get("/settings").json()["llm"] == {"baseUrl": "https://api.deepseek.com", "model": "deepseek-reasoner", "apiKeySet": True, "vision": "auto", "coderModel": "", "coderFastModel": "", "coderPlanModel": "", "coderReviewModel": ""}

    text = env.read_text(encoding="utf-8")
    assert "LLM_API_KEY=sk-test-123" in text
    assert "# 留空时用假模型" in text  # 注释原样保留

    model = deps.get_model()
    assert isinstance(model, OpenAICompatibleModel) and model.name == "deepseek-reasoner"  # 当场生效


def test_image_service_has_independent_write_only_key(env: Path) -> None:
    client = TestClient(app)
    assert client.put("/settings", json={"imageBaseUrl": "http://example.test"}).status_code == 422
    assert client.put("/settings", json={"imageBaseUrl": "https://key@example.test"}).status_code == 422
    update = client.put("/settings", json={
        "imageBaseUrl": "http://127.0.0.1:9000/v1/", "imageModel": "images-v1",
        "imageApiKey": "only-image-test-key", "imageReference": True,
    })
    assert update.status_code == 200
    assert "only-image-test-key" not in update.text
    assert client.get("/settings").json()["image"] == {
        "baseUrl": "http://127.0.0.1:9000/v1", "model": "images-v1", "apiKeySet": True, "reference": True,
    }
    endpoint = deps.get_image_service()
    assert endpoint is not None and endpoint.model == "images-v1" and endpoint.use_reference
    assert client.put("/settings", json={"imageBaseUrl": "", "imageApiKey": ""}).status_code == 200
    assert deps.get_image_service() is None


def test_coder_model_can_differ_from_chat(env: Path) -> None:
    client = TestClient(app)
    client.put("/settings", json={"llmApiKey": "sk-test-123", "coderModel": "deepseek-reasoner"})
    assert client.get("/settings").json()["llm"]["coderModel"] == "deepseek-reasoner"
    assert deps.get_coder_model().name == "deepseek-reasoner" and deps.get_model().name == "deepseek-chat"
    client.put("/settings", json={"coderModel": ""})  # 清空：和对话用同一个
    assert deps.get_coder_model().name == "deepseek-chat"


def test_fast_model_for_sub_agents(env: Path) -> None:
    client = TestClient(app)
    client.put("/settings", json={"llmApiKey": "sk-test-123", "coderModel": "deepseek-reasoner"})
    assert deps.get_coder_fast_model().name == "deepseek-reasoner"  # 没单独设：和编程用的一样
    client.put("/settings", json={"coderFastModel": "deepseek-chat"})
    assert client.get("/settings").json()["llm"]["coderFastModel"] == "deepseek-chat"
    assert deps.get_coder_fast_model().name == "deepseek-chat" and deps.get_coder_model().name == "deepseek-reasoner"


def test_clearing_the_key_goes_back_to_the_mock_model(env: Path) -> None:
    client = TestClient(app)
    client.put("/settings", json={"llmApiKey": "sk-test-123"})
    client.put("/settings", json={"llmApiKey": ""})
    assert isinstance(deps.get_model(), MockModel)
    assert client.post("/settings/test").json() == {"ok": False, "message": "还没有填大模型密钥，现在用的是内置的假模型"}


def test_search_provider_and_voice_settings(env: Path) -> None:
    client = TestClient(app)
    res = client.put("/settings", json={"searchProvider": "none", "ttsSpeed": 1.2, "endSilence": 0.6, "asrLanguage": "auto"})
    assert set(res.json()["reloaded"]) == {"search", "tts", "ears"}
    voice = res.json()["settings"]["voice"]
    assert (voice["ttsSpeed"], voice["endSilence"], voice["asrLanguage"]) == (1.2, 0.6, "auto")
    assert "web_search" not in deps.get_registry().toolbox().names  # 关掉搜索后只剩读网页


@pytest.mark.parametrize(
    "body",
    [
        {"llmBaseUrl": "ftp://example.com"},
        {"llmApiKey": "sk with space"},
        {"ttsSpeed": 3},
        {"wakeThreshold": 0},
        {"searchProvider": "google"},
        {"asrLanguage": "fr"},
    ],
)
def test_validation(env: Path, body: dict[str, object]) -> None:
    assert TestClient(app).put("/settings", json=body).status_code == 422
    assert env.read_text(encoding="utf-8") == EXAMPLE  # 不合法的一个字都不写


def test_engine_must_be_downloaded(env: Path, tmp_path: Path) -> None:
    deps.settings = replace(deps.settings, models_dir=tmp_path / "no-models")
    res = TestClient(app).put("/settings", json={"ttsEngine": "kokoro"})
    assert res.status_code == 422 and "还没下载" in res.json()["detail"]


def test_empty_model_folder_is_not_installed(env: Path, tmp_path: Path) -> None:
    """模型文件被挪走、只剩空文件夹：设置页说没下载、不让选，「还缺的模型」里有它（以前只看文件夹在不在）"""
    models = tmp_path / "models"
    (models / "vits-melo-tts-zh_en").mkdir(parents=True)
    deps.settings = replace(deps.settings, models_dir=models, bundled_models_dir=None)
    voice = TestClient(app).get("/settings").json()["voice"]
    assert next(e for e in voice["ttsEngines"] if e["id"] == "melo")["installed"] is False
    assert "tts" in voice["modelsMissing"]
    (models / "vits-melo-tts-zh_en" / "model.onnx").write_bytes(b"x")
    voice = TestClient(app).get("/settings").json()["voice"]
    assert next(e for e in voice["ttsEngines"] if e["id"] == "melo")["installed"] is True
    assert "tts" not in voice["modelsMissing"]


def test_envfile_update(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    (tmp_path / ".env.example").write_text(EXAMPLE, encoding="utf-8")
    envfile.update(path, {"LLM_MODEL": "qwen-plus", "AILA_TTS_SPEED": "1.1", "NOTE": "有 空格 # 和井号"})
    text = path.read_text(encoding="utf-8")
    assert "LLM_MODEL=qwen-plus" in text and "LLM_MODEL=deepseek-chat" not in text
    assert text.endswith('AILA_TTS_SPEED=1.1\nNOTE="有 空格 # 和井号"\n')

    from dotenv import dotenv_values

    assert dotenv_values(path)["NOTE"] == "有 空格 # 和井号"  # 能原样读回来


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost.evil.example", "http://192.168.1.5:5180"])
def test_other_websites_cannot_call_the_service(origin: str) -> None:
    client = TestClient(app)
    assert client.get("/health", headers={"origin": origin}).status_code == 403
    assert client.put("/settings", json={"llmModel": "x"}, headers={"origin": origin}).status_code == 403


@pytest.mark.parametrize("origin", [None, "http://localhost:5173", "http://127.0.0.1:5180", "file://"])
def test_local_callers_are_fine(origin: str | None) -> None:
    headers = {"origin": origin} if origin else {}
    assert TestClient(app).get("/settings", headers=headers).status_code == 200
