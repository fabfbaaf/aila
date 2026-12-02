"""按旁白实测时长排镜头与字幕，把分镜编成可本地播放和渲染的工程。"""

import asyncio
import hashlib
import io
import json
import re
import shutil
from dataclasses import dataclass
from html import escape
from pathlib import Path
from threading import Lock
from typing import Protocol

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .code.fix import atomic_write
from .creation_assets import Format, Scene, Storyboard, clean
from .voice import float_to_wav

IMAGE_LIMIT = 12 * 1024 * 1024
_IMAGES_LOCK = Lock()


def store_image(folder: Path, data: bytes) -> str:
    """把导入图片缩为视频尺寸、去掉元数据。每份相同素材只存一份。"""
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as raw:
            if raw.width * raw.height > 24_000_000:
                raise ValueError("图片分辨率太大。")
            image = ImageOps.exif_transpose(raw).convert("RGB")
            image.thumbnail((1920, 1920))
            result = io.BytesIO()
            image.save(result, format="JPEG", quality=88)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as err:
        raise ValueError("素材需要是可读取的 JPG、PNG 或 WebP 图片。") from err
    normalized = result.getvalue()
    key = hashlib.sha256(normalized).hexdigest()[:32]
    target = folder / f"{key}.jpg"
    with _IMAGES_LOCK:
        if not target.is_file():
            atomic_write(target, normalized)
    return key


class Narrator(Protocol):
    sample_rate: int

    def synthesize(self, text: str, speed: float | None = None) -> np.ndarray | None: ...


@dataclass(frozen=True)
class Cue:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Shot:
    scene: Scene
    start: int
    end: int
    cues: list[Cue]


def _clock(ms: int) -> str:
    seconds, ms = divmod(ms, 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02},{ms:03}"


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.findall(r"[^。！？；!?\n]+[。！？；!?]?", clean(text)) if part.strip()]


async def compose_video(
    folder: Path, draft: Storyboard, frame: Format, voice: Narrator | None,
    assets: dict[str, Path] | None = None, *, speed: float | None = None, target_seconds: int | None = None,
    ai_assets: set[str] | None = None,
) -> None:
    if voice is None and any(scene.narration.strip() for scene in draft.scenes):
        raise ValueError("语音合成还没准备好。可以在设置里检查发声。")
    assets = assets or {}
    images = folder / "images"
    for asset_id in {scene.asset for scene in draft.scenes if scene.asset}:
        source = assets.get(asset_id)
        if not source or not source.is_file() or source.suffix not in (".jpg", ".png", ".webp"):
            raise ValueError("分镜里有找不到的图片。可以重新选素材。")
        images.mkdir(exist_ok=True)
        shutil.copyfile(source, images / (asset_id + source.suffix))

    shots, chunks, clock = [], [], 0
    rate = voice.sample_rate if voice else 24_000

    def add(samples: np.ndarray) -> None:
        nonlocal clock
        chunks.append(samples)
        clock += samples.size

    def silence(ms: int) -> None:
        add(np.zeros(round(rate * ms / 1000), dtype=np.float32))

    def milliseconds() -> int:
        return round(clock * 1000 / rate)

    for scene in draft.scenes:
        start = milliseconds()
        cues: list[Cue] = []
        if voice:
            for line in _sentences(scene.narration):
                samples = await asyncio.to_thread(voice.synthesize, line, speed)
                if samples is None or not samples.size:
                    raise ValueError("有一句旁白没有生成语音。可以修改这句后重试。")
                begin = milliseconds()
                add(samples)
                cues.append(Cue(line, begin, milliseconds()))
                silence(100)
        if cues:
            silence(max(320, 2000 - (milliseconds() - start)))
        else:
            silence(scene.seconds * 1000)
            cues.append(Cue(scene.caption, start, milliseconds()))
        shots.append(Shot(scene, start, milliseconds(), cues))
    if target_seconds is not None and milliseconds() < target_seconds * 1000:
        silence(target_seconds * 1000 - milliseconds())
        last = shots[-1]
        shots[-1] = Shot(last.scene, last.start, milliseconds(), last.cues)
    if milliseconds() > 180_000:
        raise ValueError("成片超过三分钟。可以缩短旁白后重试。")
    if voice:
        (folder / "narration.wav").write_bytes(float_to_wav(np.concatenate(chunks), rate))
    _write_project(folder, draft, frame, shots, voice is not None, assets, ai_assets or set())


def _visual(scene: Scene) -> str:
    if scene.visual in ("steps", "tiles"):
        items = "".join(f'<span class="piece">{escape(clean(label))}</span>' for label in scene.labels)
        return f'<div class="{scene.visual}">{items}</div>'
    if scene.visual == "quote" and scene.labels:
        return f'<blockquote>{escape(clean(scene.labels[0]))}</blockquote>'
    return ""


def _write_project(folder: Path, draft: Storyboard, frame: Format, shots: list[Shot],
                   narrated: bool, assets: dict[str, Path], ai_assets: set[str]) -> None:
    width, height = (1920, 1080) if frame == "landscape" else (1080, 1920)
    duration = shots[-1].end / 1000
    cards, subtitle_tracks, srt = [], [], []
    for i, shot in enumerate(shots, 1):
        scene = shot.scene
        order = f"{i:02} / {len(shots):02}"
        credits = ""
        if i == len(shots) and draft.sources:
            credits = '<aside>' + " · ".join(escape(clean(s)) for s in draft.sources) + '</aside>'
        timing = (f'data-start="{shot.start / 1000:.3f}" '
                  f'data-duration="{(shot.end - shot.start) / 1000:.3f}" data-track-index="0"')
        image = assets.get(scene.asset)
        if image:
            credit = '<span class="image-credit">AI 插画</span>' if scene.asset in ai_assets else ""
            title = f'<h1 class="film-title">{escape(clean(draft.title))}</h1>' if i == 1 else ""
            cards.append(
                f'<section class="shot clip photo-shot" {timing} data-camera="{scene.camera}">'
                f'<img class="cinema-picture" src="images/{scene.asset}{image.suffix}" alt="" data-layout-allow-overflow>'
                f'<div class="vignette"></div>{credit}{title}{credits}</section>'
            )
        else:
            cards.append(
                f'<section class="shot clip" {timing}>'
                f'<header><span>{escape(clean(draft.title))}</span><span>{order}</span></header>'
                f'<div class="content"><h1>{escape(clean(scene.title))}</h1>'
                f'{_visual(scene)}<p>{escape(clean(scene.caption))}</p>{credits}</div></section>'
            )
        for cue in shot.cues:
            text = clean(cue.text)
            srt.append(f"{len(srt) + 1}\n{_clock(cue.start)} --> {_clock(cue.end)}\n{text}\n")
            if narrated:
                subtitle_tracks.append(
                    f'<div class="subtitle clip" data-start="{cue.start / 1000:.3f}" '
                    f'data-duration="{(cue.end - cue.start) / 1000:.3f}" data-track-index="2">{escape(text)}</div>'
                )
    audio = (
        f'<audio id="voice" class="clip" src="narration.wav" data-start="0" data-duration="{duration:.3f}" data-track-index="3"></audio>'
        if narrated else ""
    )
    (folder / "index.html").write_text(
        f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(clean(draft.title))}</title><style>{_CSS}</style></head>
<body><main id="film" class="{frame}" data-composition-id="film" data-start="0" data-width="{width}" data-height="{height}"
 data-duration="{duration:.3f}" style="width:{width}px;height:{height}px">
{"".join(cards)}{"".join(subtitle_tracks)}{audio}<div class="reading-progress" aria-hidden="true"></div></main>
<script>
const shots = [...document.querySelectorAll(".shot")];
const captions = [...document.querySelectorAll(".subtitle")];
function contains(clip,t) {{
  const elapsed = t - Number(clip.dataset.start);
  return elapsed >= 0 && elapsed < Number(clip.dataset.duration);
}}
function seek(t) {{
  document.querySelector(".reading-progress").style.transform = "scaleX(" + (t / {duration:.3f}) + ")";
  for (const shot of shots) {{
    const active = contains(shot,t);
    shot.style.visibility = active ? "visible" : "hidden";
    if (!active) continue;
    const elapsed = t - Number(shot.dataset.start);
    const image = shot.querySelector(".cinema-picture");
    if (image) {{
      const phase = Math.min(1, elapsed / Number(shot.dataset.duration));
      const ratio = phase * phase * (3 - 2 * phase);
      const move = shot.dataset.camera;
      const zoom = move === "push" ? 1 + ratio * .15 : move === "pull" ? 1.15 - ratio * .15
        : move === "still" ? 1 : 1.12;
      const offset = move === "left" ? 4 - ratio * 8 : move === "right" ? ratio * 8 - 4 : 0;
      image.style.transform = "translateX(" + offset + "%) scale(" + zoom + ")";
      const title = shot.querySelector(".film-title");
      if (title) title.style.opacity = String(Math.max(0, Math.min(1, elapsed * 3, (5 - elapsed) * 1.4)));
      continue;
    }}
    const fade = Math.min(1, 0.25 + elapsed * 3);
    const pieces = [...shot.querySelectorAll(".piece")];
    pieces.forEach((piece,i) => {{
      const step = Math.max(0, Math.min(1,(t - Number(shot.dataset.start) - i * .24) / .5));
      piece.style.opacity = String(.2 + .8 * step);
      piece.style.transform = "translateY(" + ((1 - step) * 26) + "px)";
    }});
    shot.querySelector(".content").style.opacity = String(fade);
  }}
  for (const caption of captions) caption.style.visibility = contains(caption,t) ? "visible" : "hidden";
}}
window.__timelines = {{ film: {{seek, duration: () => {duration:.3f}, pause() {{}}}} }};
seek(0);
if (location.protocol === "file:" || new URLSearchParams(location.search).has("preview")) {{
  const film = document.querySelector("#film");
  const audio = document.querySelector("#voice");
  if (audio) {{
    const player = document.createElement("div");
    player.className = "player";
    player.append(audio);
    document.body.append(player);
    audio.controls = true;
    audio.classList.remove("clip");
    film.classList.add("interactive-preview");
    const fit = () => {{
      const scale = Math.min(innerWidth / {width}, Math.max(120, innerHeight - 58) / {height});
      film.style.transform = "scale(" + scale + ")";
      film.style.marginInline = Math.max(0, (innerWidth - {width} * scale) / 2) + "px";
    }};
    const update = () => seek(Math.min(audio.currentTime, {duration:.3f} - .001));
    for (const event of ["timeupdate", "seeking", "play", "pause"]) audio.addEventListener(event, update);
    addEventListener("resize", fit);
    fit();
    update();
  }}
}}
</script></body></html>""",
        encoding="utf-8",
    )
    (folder / "captions.srt").write_text("\n".join(srt), encoding="utf-8")
    (folder / "storyboard.json").write_text(json.dumps(draft.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")


_CSS = """
* {box-sizing:border-box} body {margin:0;background:#1b2a22;color:#f5e6c6;font-family:system-ui,sans-serif}
#film {position:relative;overflow:hidden;background:#1b2a22}
.shot {position:absolute;inset:0;padding:4.5% 6%;
 background:radial-gradient(ellipse at 77% 11%,#394538 0,transparent 62%),linear-gradient(135deg,#1e2e26,#17231d 78%)}
header {display:flex;justify-content:space-between;border-bottom:1px solid #bba88378;padding-bottom:24px;
 color:#e1caa2;font-size:27px;letter-spacing:3px}
.content {text-align:center;display:grid;justify-items:center;gap:32px;align-content:center;height:81%;padding:40px 0 84px}
h1,p,blockquote {margin:0;overflow-wrap:anywhere}
h1 {font-family:serif;font-size:91px;line-height:1.15;font-weight:700;letter-spacing:6px}
p {color:#d3c0a0;font-size:36px;line-height:1.4}
aside {color:#d3c0a0;font-size:25px;line-height:1.3}
.tiles,.steps {display:flex;flex-wrap:wrap;justify-content:center;gap:25px;margin:14px 0}
.piece {display:grid;place-items:center;min-width:140px;min-height:146px;padding:24px 32px;color:#241c14;
 background:linear-gradient(145deg,#e3c590,#aa7a51);border:1px solid #f4d2a1;border-radius:12px;
 box-shadow:0 13px 0 #5c422c,0 24px 55px #0006;font:700 50px serif}
.steps .piece {min-width:260px;min-height:126px;background:#d5c39c;color:#23382b;border:1px solid #efe0b7;box-shadow:0 8px 0 #8a7956}
blockquote {font:700 56px/1.5 serif;border-inline-start:5px solid #b88859;padding:22px 34px;
 background:#e4ce9411;color:#efd5a8;max-width:88%}
.photo-shot {padding:0;overflow:hidden;background:#151b16}
.cinema-picture,.vignette {position:absolute;inset:0;width:100%;height:100%}
.cinema-picture {object-fit:cover}
.interactive-preview .cinema-picture {transition:transform .23s linear}
.vignette {background:linear-gradient(0deg,#08110cb0,transparent 34%,transparent 85%,#0c151159)}
.film-title {position:absolute;z-index:2;left:7%;bottom:19%;max-width:83%;font-size:82px;
 color:#fff1d7;text-shadow:0 4px 22px #10120c}
.photo-shot aside,.image-credit {position:absolute;z-index:2;font-size:23px;max-width:86%;color:#fff2d9;
 background:#101711cc;padding:9px 14px;border-radius:6px}
.photo-shot aside {left:7%;bottom:19%}.image-credit {top:4%;right:5%}
.subtitle {position:absolute;z-index:5;inset:auto 8% 6%;text-align:center;color:#fff9ec;
 background:#101711e8;border-radius:12px;padding:16px 34px;font-size:36px;line-height:1.4}
.reading-progress {position:absolute;z-index:8;bottom:0;left:0;width:100%;height:6px;background:#bf9f67;
 transform:scaleX(0);transform-origin:left}
.player {position:fixed;z-index:9;inset:auto 0 0;padding:5px;background:#1b2a22;display:flex;justify-content:center}
.player audio {width:min(100%,720px)} #film {transform-origin:top left}
.portrait .content {height:78%;padding-bottom:150px;gap:64px}
.portrait h1 {font-size:80px}.portrait .tiles {max-width:93%}.portrait .steps .piece {min-width:206px}
.portrait .subtitle {bottom:9%;font-size:38px}
"""
