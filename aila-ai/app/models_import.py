"""导入语音模型：别处下好的模型压缩包、文件夹或单个文件，装进 AILA_MODELS_DIR。

两种用处：
- GitHub 下不动：从镜像、网盘、别的电脑拿到「下载语音模型」要的那几个包（sherpa-onnx 发布页的 .tar.bz2，
  或者解压好的文件夹），导进来就顶替下载，放到下载会放的位置
- 换声音：别的 sherpa-onnx 语音合成模型（VITS、Kokoro、Matcha），导进来是一个「导入的声音」，
  放在 models/voices/名字，设置页「语音引擎」里能选（AILA_TTS_ENGINE=voice:名字）

为什么和下载一样在单独的进程里做（python -m app --import-models 路径）：模型几百 MB，解压、试念一句要几十秒，
期间服务照常用；装完桌面端借重启把语音引擎重新加载一遍。进度行的格式和下载一样，桌面端用同一套解析。

压缩包按「数据」过滤解压（拒绝绝对路径、../、链接），zip 也一样检查；先放在模型目录下的临时目录里，
认出来、新的声音试念过一句才挪进去，念不出来的不装，不会留下一个选了就报错的声音。
"""

import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

from .models_download import ASSETS, OPTIONAL, Say, _say, present

VOICES_DIR = "voices"
VOICE_PREFIX = "voice:"
KNOWN = {a.target: a for a in ASSETS + OPTIONAL}
ARCHIVES = (".tar.bz2", ".tbz2", ".tar.gz", ".tgz", ".tar", ".zip")
VOCODER = "vocos-22khz-univ.onnx"
# 导入的声音的名字：进 .env（AILA_TTS_ENGINE=voice:名字）和文件夹名，只留字母、数字、汉字、点和横线
_NAME = re.compile(r"[^\w.-]+")

Check = Callable[[Path, Path], None]


class ModelImportError(ValueError):
    """导入不了：原因写给人看"""


def tts_kind(d: Path) -> str | None:
    """这个文件夹是哪种语音合成模型：kokoro（有 voices.bin）、matcha（声学模型 model-steps-*.onnx）、vits；都不是返回 None"""
    if not d.is_dir() or not (d / "tokens.txt").is_file() or not present(d):
        return None
    if (d / "voices.bin").is_file():
        return "kokoro"
    if any(d.glob("model-steps*.onnx")):
        return "matcha"
    return "vits"


def safe_name(name: str) -> str:
    cleaned = _NAME.sub("-", name).strip(".-")[:60]
    return cleaned or "voice"


def voices(models_dir: Path) -> list[str]:
    """已经导入的声音（文件夹名），按名字排"""
    base = models_dir / VOICES_DIR
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if tts_kind(p) and _NAME.sub("", p.name) == p.name)


def voice_dir(models_dir: Path, engine: str) -> Path | None:
    """voice:名字 → 那个声音的文件夹；不是导入的声音、名字不对、没有这个文件夹都返回 None"""
    if not engine.startswith(VOICE_PREFIX):
        return None
    name = engine[len(VOICE_PREFIX):]
    if not name or safe_name(name) != name:
        return None
    d = models_dir / VOICES_DIR / name
    return d if tts_kind(d) else None


def _inside(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
    except ValueError:
        return False
    return True


def unpack(source: Path, into: Path) -> Path:
    """压缩包解压到 into，返回要找模型的根；文件夹原样返回（装的时候再复制）；单个 .onnx 复制进来"""
    if source.is_dir():
        return source
    if not source.is_file():
        raise ModelImportError(f"找不到 {source}")
    name = source.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(source) as z:
            for item in z.infolist():
                if not _inside(into, into / item.filename):
                    raise ModelImportError(f"压缩包里有指到外面的路径：{item.filename}")
            z.extractall(into)
        return into
    if name.endswith(ARCHIVES):
        with tarfile.open(source, "r:*") as tar:
            tar.extractall(into, filter="data")  # data 过滤器：拒绝绝对路径、../ 和链接
        return into
    if name.endswith(".onnx"):
        shutil.copy2(source, into / source.name)
        return into
    raise ModelImportError("认不出这个文件：能导入的是 .tar.bz2、.tar.gz、.zip 压缩包，单个 .onnx 文件，或者解压好的文件夹")


def candidates(root: Path) -> list[Path]:
    """root 和往下两层里认得的模型：下载那几个包的名字，或者像语音合成模型的文件夹。找到一个就不再往它里面找"""
    found: list[Path] = []

    def visit(p: Path, depth: int) -> None:
        if p.name in KNOWN or tts_kind(p):
            found.append(p)
            return
        if depth < 2 and p.is_dir():
            for child in sorted(p.iterdir()):
                visit(child, depth + 1)

    visit(root, 0)
    return found


def speak_test(model: Path, models_dir: Path) -> None:
    """新的声音试念一句：sherpa-onnx 加载得了、念得出声音才算能用"""
    import numpy as np

    from .voice.tts import TtsConfig, Voice

    voice = Voice(TtsConfig(models_dir, engine="voice:test", threads=2), folder=model)
    samples = voice.synthesize("你好，我是艾拉。")
    if samples is None or not np.any(samples):
        raise ModelImportError("试念了一句，没有声音")


def _place(src: Path, dest: Path, copy: bool) -> None:
    """装到 dest：原来有的（坏的、旧版本）先挪走，新的装好了再删，装不上就放回去"""
    old = dest.with_name(dest.name + ".old")
    if old.exists():
        shutil.rmtree(old) if old.is_dir() else old.unlink()
    if dest.exists():
        dest.rename(old)
    try:
        if copy:
            shutil.copytree(src, dest) if src.is_dir() else shutil.copy2(src, dest)
        else:
            src.rename(dest)
    except Exception:
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True) if dest.is_dir() else dest.unlink()
        if old.exists():
            old.rename(dest)
        raise
    if old.exists():
        shutil.rmtree(old) if old.is_dir() else old.unlink()


def run(source: Path, models_dir: Path, say: Say = _say, check: Check = speak_test) -> list[str]:
    """导入 source 里认得的模型，返回装好的（下载那几个用原名，新的声音是 voice:名字）"""
    models_dir.mkdir(parents=True, exist_ok=True)
    installed: list[str] = []
    problems: list[str] = []
    with tempfile.TemporaryDirectory(dir=models_dir, prefix=".import-") as tmp:
        if source.name.lower().endswith(ARCHIVES):
            say(f"解压：{source.name}")
        root = unpack(source, Path(tmp))
        copy = root == source  # 文件夹：复制过去，不动你原来那份
        # 下载那几个先装：同一个包里的 Matcha 声音试念时要用到一起导入的声码器
        for p in sorted(candidates(root), key=lambda c: c.name not in KNOWN):
            if p.name in KNOWN:
                if not present(p):
                    problems.append(f"{p.name} 里没有模型文件")
                    continue
                say(f"导入：{p.name}")
                _place(p, models_dir / p.name, copy)
                installed.append(p.name)
                say(f"完成：{p.name}")
                continue
            name = safe_name(p.name)
            say(f"试念一句：{name}")
            try:
                check(p, models_dir)
            except Exception as err:  # noqa: BLE001 —— 念不出来的不装，原因告诉你
                problems.append(f"{name} 念不出来（{err}）")
                continue
            (models_dir / VOICES_DIR).mkdir(exist_ok=True)
            _place(p, models_dir / VOICES_DIR / name, copy)
            installed.append(VOICE_PREFIX + name)
            say(f"完成：{name}（新的声音，在「语音引擎」里选）")
    if not installed:
        why = "；".join(problems) if problems else (
            "里面没有认得的语音模型：要么是「下载语音模型」的那几个包，要么是有 .onnx 模型和 tokens.txt 的语音合成模型")
        raise ModelImportError(why)
    for problem in problems:
        say(f"跳过：{problem}")
    say("全部完成")
    return installed


def main(argv: list[str]) -> int:
    from .config import load_settings

    if len(argv) != 1:
        print("导入失败：要给一个压缩包、.onnx 文件或文件夹的路径", file=sys.stderr, flush=True)
        return 2
    try:
        run(Path(argv[0]), load_settings().models_dir)
    except Exception as e:  # noqa: BLE001 —— 命令行入口：说清楚哪里错了，返回非零
        print(f"导入失败：{e}", file=sys.stderr, flush=True)
        return 1
    return 0
