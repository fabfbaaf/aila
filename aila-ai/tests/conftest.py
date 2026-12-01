import os
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

# 测试不读你的 aila-ai/.env（里面是真的大模型、搜索、邮箱密钥），和 CI 一样用默认配置：
# 以前在本机跑测试会用你的密钥真的去请求大模型（花钱、连网），留下的连接在后面的测试里关闭时
# 报「Event loop is closed」，测试时好时坏。这几行必须在导入 app 之前（app/config.py 导入时就读 .env）
NO_ENV = Path(tempfile.gettempdir()) / "aila-tests-no-such.env"
NO_ENV.unlink(missing_ok=True)  # 万一哪个测试写过它，下次也不读
os.environ["AILA_ENV_FILE"] = str(NO_ENV)
for _secret in ("LLM_API_KEY", "SEARCH_API_KEY", "AILA_MAIL_PASS"):
    os.environ.pop(_secret, None)

import pytest  # noqa: E402

from app import deps, security, winsock  # noqa: E402
from app.main import app, get_embedder  # noqa: E402

# Windows 上建事件循环偶尔卡死在 socketpair 的 accept 上（见 app/winsock.py），测试一卡就是整个卡住
winsock.install()


@pytest.fixture
def anyio_backend() -> str:
    """异步测试只跑 asyncio"""
    return "asyncio"


@pytest.fixture(autouse=True)
def no_real_embedder(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """测试默认不加载真实的向量模型（慢，还要下载）；需要的测试自己换成假的。
    接口经依赖注入拿，代码库在用到时直接调 deps.get_embedder，两处都换掉"""
    app.dependency_overrides[get_embedder] = lambda: None
    monkeypatch.setattr(deps, "get_embedder", lambda: None)
    yield
    app.dependency_overrides.pop(get_embedder, None)


@pytest.fixture(autouse=True)
def isolated_data(tmp_path: Path) -> Iterator[None]:
    """所有测试的本机数据（资料库）都放临时目录，不碰 aila-ai/data"""
    saved = deps.settings
    deps.settings = replace(saved, data_dir=tmp_path / "data")
    caches = (deps.get_knowledge, deps.get_code_projects, deps.get_registry, deps.get_runtime, deps.get_creations, deps.get_memory_store,
              deps.get_phone, deps.get_phone_server, deps.get_android_settings, deps.get_notifier,
              deps.get_schedules, deps.get_scheduler, deps.get_meetings, deps.get_herself, deps.get_diary, deps.get_studio)
    for cache in caches:
        cache.cache_clear()
    yield
    deps.settings = saved
    for cache in caches:
        cache.cache_clear()


# TestClient 用 testserver、有的测试用 test 当 Host：只在测试进程里认它们（正式运行只认 127.0.0.1、localhost、[::1]）
security.EXTRA_HOSTS.update({"testserver", "test"})
