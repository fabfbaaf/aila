"""导入语音模型：认得哪些、装到哪里、坏的压缩包和念不出来的声音怎么办、设置页能选导入的声音。

不加载真模型：试念那一步换成假的 check（真的试念在 sherpa-onnx 上手动跑过，见 models_import.py）。
"""

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import deps
from app import models_import as mi
from app.__main__ import main as entry
from app.main import app


def voice_folder(d: Path, kind: str = "vits") -> Path:
    d.mkdir(parents=True)
    (d / "tokens.txt").write_text("a 1\n")
    (d / ("model-steps-3.onnx" if kind == "matcha" else "model.onnx")).write_bytes(b"onnx")
    if kind == "kokoro":
        (d / "voices.bin").write_bytes(b"v")
    return d


def tar_of(path: Path, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:bz2") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def ok_check(model: Path, models_dir: Path) -> None:
    pass


def test_kind_and_names(tmp_path: Path) -> None:
    assert mi.tts_kind(voice_folder(tmp_path / "a")) == "vits"
    assert mi.tts_kind(voice_folder(tmp_path / "b", "kokoro")) == "kokoro"
    assert mi.tts_kind(voice_folder(tmp_path / "c", "matcha")) == "matcha"
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "tokens.txt").write_text("x")
    assert mi.tts_kind(tmp_path / "d") is None  # 没有模型文件
    assert mi.safe_name("我的 声音/../x") == "我的-声音-..-x"
    assert mi.safe_name("...") == "voice"


def test_archive_with_known_package_and_new_voice(tmp_path: Path) -> None:
    """一个包里有下载那几个之一（放到原来的位置）和一个新的声音（放到 voices/），外面还包了一层文件夹"""
    archive = tar_of(tmp_path / "pack.tar.bz2", {
        "wrap/vits-melo-tts-zh_en/model.onnx": b"m", "wrap/vits-melo-tts-zh_en/tokens.txt": b"t",
        "wrap/silero_vad.onnx": b"vad",
        "wrap/Piper 华妍/model.onnx": b"p", "wrap/Piper 华妍/tokens.txt": b"t",
        "wrap/readme.md": b"hi",
    })
    models = tmp_path / "models"
    lines: list[str] = []
    got = mi.run(archive, models, lines.append, ok_check)
    assert sorted(got) == ["silero_vad.onnx", "vits-melo-tts-zh_en", "voice:Piper-华妍"]
    assert (models / "vits-melo-tts-zh_en" / "model.onnx").read_bytes() == b"m"
    assert (models / "silero_vad.onnx").read_bytes() == b"vad"
    assert mi.voices(models) == ["Piper-华妍"]
    assert mi.voice_dir(models, "voice:Piper-华妍") == models / "voices" / "Piper-华妍"
    assert lines[0] == "解压：pack.tar.bz2" and lines[-1] == "全部完成"
    assert sorted(p.name for p in models.iterdir()) == ["silero_vad.onnx", "vits-melo-tts-zh_en", "voices"]  # 临时目录不留


def test_known_packages_go_in_before_voices_are_tried(tmp_path: Path) -> None:
    """同一个包里的 Matcha 声音试念时，一起导入的声码器已经装好了"""
    src = tmp_path / "src"
    voice_folder(src / "baker", "matcha")
    (src / mi.VOCODER).write_bytes(b"voc")
    models = tmp_path / "models"
    seen: list[bool] = []
    mi.run(src, models, lambda _: None, lambda m, d: seen.append((d / mi.VOCODER).exists()))
    assert seen == [True]


def test_folder_is_copied_and_broken_one_is_replaced(tmp_path: Path) -> None:
    src = voice_folder(tmp_path / "my voice")
    models = tmp_path / "models"
    (models / "voices" / "my-voice").mkdir(parents=True)  # 以前留下的坏的
    mi.run(src, models, lambda _: None, ok_check)
    assert (src / "model.onnx").exists()  # 你原来那份不动
    assert (models / "voices" / "my-voice" / "model.onnx").exists()
    assert not (models / "voices" / "my-voice.old").exists()


def test_voice_that_cannot_speak_is_not_installed(tmp_path: Path) -> None:
    src = tmp_path / "src"
    voice_folder(src / "bad")
    voice_folder(src / "good")

    def check(model: Path, models_dir: Path) -> None:
        if model.name == "bad":
            raise ValueError("模型文件坏了")

    lines: list[str] = []
    assert mi.run(src, tmp_path / "m", lines.append, check) == ["voice:good"]
    assert "跳过：bad 念不出来（模型文件坏了）" in lines
    with pytest.raises(mi.ModelImportError, match="bad 念不出来"):
        mi.run(src / "bad", tmp_path / "m2", lambda _: None, check)


def test_nothing_recognised_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(mi.ModelImportError, match="没有认得的语音模型"):
        mi.run(tmp_path / "empty", tmp_path / "m", lambda _: None, ok_check)
    (tmp_path / "a.txt").write_text("x")
    with pytest.raises(mi.ModelImportError, match="认不出这个文件"):
        mi.run(tmp_path / "a.txt", tmp_path / "m", lambda _: None, ok_check)
    (tmp_path / "vad").mkdir()
    (tmp_path / "vad" / "silero_vad.onnx").write_bytes(b"")
    with pytest.raises(mi.ModelImportError, match="silero_vad.onnx 里没有模型文件"):
        mi.run(tmp_path / "vad", tmp_path / "m", lambda _: None, ok_check)


def test_archives_cannot_write_outside(tmp_path: Path) -> None:
    bad_tar = tar_of(tmp_path / "bad.tar.bz2", {"../escape/model.onnx": b"x"})
    with pytest.raises(Exception):
        mi.run(bad_tar, tmp_path / "m", lambda _: None, ok_check)
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("../escape/model.onnx", b"x")
    with pytest.raises(mi.ModelImportError, match="指到外面"):
        mi.run(bad_zip, tmp_path / "m", lambda _: None, ok_check)
    assert not (tmp_path / "escape").exists()


def test_zip_and_single_onnx(tmp_path: Path) -> None:
    z = tmp_path / "v.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("aishell3/model.onnx", b"m")
        f.writestr("aishell3/tokens.txt", b"t")
    assert mi.run(z, tmp_path / "m", lambda _: None, ok_check) == ["voice:aishell3"]
    vad = tmp_path / "silero_vad.onnx"
    vad.write_bytes(b"vad")
    assert mi.run(vad, tmp_path / "m", lambda _: None, ok_check) == ["silero_vad.onnx"]


def test_voice_dir_rejects_odd_names(tmp_path: Path) -> None:
    voice_folder(tmp_path / "voices" / "ok")
    assert mi.voice_dir(tmp_path, "voice:ok") is not None
    for engine in ("voice:", "voice:../voices/ok", "voice:missing", "melo"):
        assert mi.voice_dir(tmp_path, engine) is None


def test_entry_routes_import_flag(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    got: list[tuple[Path, Path]] = []
    monkeypatch.setenv("AILA_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(mi, "run", lambda source, models_dir, say=None, check=None: got.append((source, models_dir)))
    assert entry(["--import-models", str(tmp_path / "x.tar.bz2")]) == 0
    assert got == [(tmp_path / "x.tar.bz2", tmp_path)]
    assert entry(["--import-models"]) == 2

    def boom(*a, **k):
        raise mi.ModelImportError("认不出这个文件")

    monkeypatch.setattr(mi, "run", boom)
    assert entry(["--import-models", "a.txt"]) == 1
    assert "导入失败：认不出这个文件" in capsys.readouterr().err


@pytest.fixture
def settings_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from dataclasses import replace

    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    monkeypatch.setattr(deps, "ENV_FILE", env)
    old = deps.settings
    deps.settings = replace(old, models_dir=tmp_path / "models", bundled_models_dir=None)
    monkeypatch.setattr(deps, "apply", lambda changes: list(changes))
    yield tmp_path / "models"
    deps.settings = old


def test_imported_voice_shows_up_and_can_be_picked(settings_env: Path) -> None:
    client = TestClient(app)
    voice_folder(settings_env / "voices" / "华妍")
    engines = client.get("/settings").json()["voice"]["ttsEngines"]
    mine = next(e for e in engines if e["id"] == "voice:华妍")
    assert mine["installed"] and mine["imported"] and "华妍" in mine["name"]
    assert client.put("/settings", json={"ttsEngine": "voice:华妍"}).status_code == 200
    assert client.put("/settings", json={"ttsEngine": "voice:没有这个"}).status_code == 422
    assert client.put("/settings", json={"ttsEngine": "voice:../x"}).status_code == 422
    assert client.put("/settings", json={"ttsEngine": "espeak"}).status_code == 422
