"""打包：app 里不是 .py 的文件（手机页面、使用说明……）都要写进 scripts/build_service.py 的 --add-data，
不然安装包里没有它们（PyInstaller 只收 Python 模块），装好以后那个功能就坏了"""

from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import build_service

ROOT = Path(__file__).resolve().parents[1]


def test_every_data_file_is_bundled() -> None:
    script = (ROOT / "scripts" / "build_service.py").read_text(encoding="utf-8")
    missing = []
    for f in (ROOT / "app").rglob("*"):
        if not f.is_file() or f.suffix in (".py", ".pyc") or "__pycache__" in f.parts:
            continue
        rel = f.relative_to(ROOT)
        # 整个目录打包时，PyInstaller 也会收下其中的子目录。
        parts = [f"'{p}'" for p in rel.parts]
        if not any("ROOT / " + " / ".join(parts[:i]) + "}" in script for i in range(1, len(parts) + 1)):
            missing.append(rel.as_posix())
    assert missing == [], f"这些文件没打进安装包：{missing}"


def test_bundled_models_count_as_present(tmp_path: Path) -> None:
    """安装包带着语音合成（melo）：设置页不说缺、下载时跳过、合成时找得到；你自己下了新的就用下载的"""
    from app.models_download import ASSETS, download, find, missing

    models, bundled = tmp_path / "models", tmp_path / "bundled"
    models.mkdir()
    (bundled / "vits-melo-tts-zh_en").mkdir(parents=True)
    (bundled / "vits-melo-tts-zh_en" / "model.onnx").write_bytes(b"x")
    assert "tts" in missing(models) and "tts" not in missing(models, bundled)
    assert find(models, bundled, "vits-melo-tts-zh_en") == bundled
    (models / "vits-melo-tts-zh_en").mkdir()
    assert find(models, bundled, "vits-melo-tts-zh_en") == bundled  # 下载的那个是空文件夹：还用带着的
    (models / "vits-melo-tts-zh_en" / "model.onnx").write_bytes(b"x")
    assert find(models, bundled, "vits-melo-tts-zh_en") == models  # 下载的优先
    assert find(models, None, "kokoro-multi-lang-v1_1") == models
    said: list[str] = []
    tts = next(a for a in ASSETS if a.group == "tts")
    (models / "vits-melo-tts-zh_en" / "model.onnx").unlink()
    (models / "vits-melo-tts-zh_en").rmdir()
    download(tts, models, client=None, say=said.append, bundled=bundled)  # 带着的不下载（client 都用不到）
    assert said == ["安装包里带着，跳过：vits-melo-tts-zh_en"]


def test_smoke_reaches_a_noisy_service_even_with_a_proxy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """大段启动输出和本机代理设置都不应该拦住安装包的健康检查。"""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "example.invalid")
    monkeypatch.setattr(build_service, "SMOKE_TIMEOUT", 8)
    service = """
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

server = HTTPServer(("127.0.0.1", int(os.environ["AILA_PORT"])), Health)
sys.stdout.buffer.write(b"x" * 262144)
sys.stdout.buffer.flush()
server.serve_forever()
"""
    process = None

    def launch(_command, **kwargs):
        nonlocal process
        process = subprocess.Popen([sys.executable, "-c", service], **kwargs)
        return process

    def stop(_command, **_kwargs):
        assert process is not None
        process.terminate()

    monkeypatch.setattr(build_service, "subprocess", SimpleNamespace(Popen=launch, STDOUT=subprocess.STDOUT, run=stop))
    assert build_service.smoke(build_service.isolated_env(tmp_path, port)) < 8


def test_smoke_timeout_shows_last_probe_and_log_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """健康检查超时时，日志要说明最后一次探测和服务最后说了什么。"""
    stopped = []
    process = SimpleNamespace(poll=lambda: None, pid=123, wait=lambda **_: None)

    def launch(_command, *, stdout, **_kwargs):
        stdout.write(b"old log\n" + b"x" * build_service.SMOKE_LOG_BYTES + "\n还在加载配置\n".encode())
        return process

    def probe(_url, **_kwargs):
        raise OSError("模拟连接未建立")

    clock = iter((0, 0, build_service.SMOKE_TIMEOUT))
    monkeypatch.setattr(build_service, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None))
    monkeypatch.setattr(build_service.urllib.request, "build_opener", lambda *_: SimpleNamespace(open=probe))
    monkeypatch.setattr(build_service, "subprocess", SimpleNamespace(
        Popen=launch, STDOUT=subprocess.STDOUT, run=lambda command, **_: stopped.append(command),
    ))
    with pytest.raises(RuntimeError) as raised:
        build_service.smoke(build_service.isolated_env(tmp_path))
    assert "120 秒内 /health 没有返回 ok" in str(raised.value)
    assert "模拟连接未建立" in str(raised.value)
    assert "还在加载配置" in str(raised.value)
    assert "old log" not in str(raised.value)
    assert stopped == [["taskkill", "/PID", "123", "/T", "/F"]]
