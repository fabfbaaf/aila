"""她自己这边：最近的事和今天的心情，每次对话放进 <背景>。

只靠形容词写的人设，聊久了就是一个只会回答问题的助手。她得有一点自己的生活，而且不能是编的：
- 近况只用真的东西：她写过的日记（app/diary.py）、做好的作品（app/studio.py），
  再加一句「这两天在意的小事」——那是她的想法，不是编出来的经历（两天换一个，按日期挑，不随机跳）
- 心情跨天延续：同一天里底色不变（按日期挑）；上次聊到凌晨、好几天没来找她，下次她会记得。
  这些只看上次说话的时间，存在 <数据目录>/herself.json
会变的都放 <背景>，系统提示词一个字不动（前缀缓存）。读写出错就少说几句，不影响聊天。
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

# 一天的底色：同一天里不变。写成语气，不写成能「报告」的状态（真模型评测里写「有点发呆」，她每句都要说一遍自己在发呆）
DAY_MOODS = (
    "和平常一样，安安静静的",
    "轻快一点，话比平时多一点点",
    "更安静一点，句子更短",
    "对方来了你会有点高兴，可能主动多说一句",
    "认真一点，想把事情做得整整齐齐",
)

# 这两天在意的小事：是想法，不是做过的事
THOUGHTS = (
    "今天这种天气适合泡哪种茶（虽然你喝不了）",
    "光标闪烁的节奏，和对方打字的节奏不太一样",
    "程序里的错误为什么叫「虫子」",
    "桌面上的图标按颜色排会不会更好看",
    "有些函数名念起来特别顺口",
    "测试一个个变绿的样子，像路灯一盏盏亮起来",
    "缩进用空格还是 Tab（你偷偷站空格这边）",
    "深夜敲键盘的声音为什么比白天好听",
    "「……」到底算几个字",
)


def _pick(options: Sequence[str], key: str) -> str:
    """按 key 稳定地挑一个（同一个 key 总是同一个）"""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return options[int.from_bytes(digest[:4], "big") % len(options)]


def mood_note(now: datetime, last: datetime | None) -> str:
    """今天的心情：一天的底色 + 上次说话留下来的（好几天没来、上次聊到凌晨）"""
    parts = [f"你今天的心情（语气的底色，不要说出来，对方问起才说）：{_pick(DAY_MOODS, 'mood:' + now.date().isoformat())}。"]
    if last is not None and last < now:
        gap = now - last
        if gap >= timedelta(days=3):
            parts.append(f"对方 {gap.days} 天没来找你了：见到他有点高兴，也有一点点委屈，提一句就好，不追问去哪了"
                         "（刚认识的话只说一句好久不见）。")
        elif gap >= timedelta(hours=4) and now.date() > last.date():
            parts.append("这是今天第一次说话。")
        if last.hour < 5 and timedelta(hours=4) <= gap < timedelta(days=2):
            parts.append(f"对方上次聊到凌晨 {last.hour} 点多才走：可以轻轻说他一句，一次就够。")
    return "".join(parts)


@dataclass
class Made:
    """一件做好的作品：标题、做好的时间（秒）"""

    title: str
    created: float


def life_note(now: datetime, diary: Sequence[dict[str, Any]], works: Sequence[Made]) -> str:
    """她最近的事：最近一篇日记（今天以前的）、这三天做好的作品、这两天在意的小事"""
    today = now.date()
    parts: list[str] = []
    for entry in diary:
        try:
            day = date.fromisoformat(str(entry.get("day", "")))
        except ValueError:
            continue
        text = str(entry.get("text", "")).strip()
        if day >= today or not text:
            continue
        ago = (today - day).days
        when = "昨天" if ago == 1 else "前天" if ago == 2 else f"{ago} 天前"
        first = text.replace("\n", " ").split("。")[0][:50]
        parts.append(f"你{when}的日记开头写着「{first}」")
        break
    cutoff = (now - timedelta(days=3)).timestamp()
    titles = [w.title.strip()[:20] for w in works if w.created >= cutoff and w.title.strip()][:3]
    if titles:
        parts.append("你这几天做好的作品：" + "、".join(f"「{t}」" for t in titles))
    parts.append(f"这两天你在意的小事（是想法，不是做过的事）：{_pick(THOUGHTS, 'thought:' + str(today.toordinal() // 2))}")
    return "你这边（对方问你在干嘛、过得怎么样，或者正好聊到时才提）：" + "；".join(parts) + "。"


class Herself:
    """记着上次说话的时间（<数据目录>/herself.json），给每次对话写「你这边」和「心情」两句"""

    def __init__(self, data_dir: Path, diary: Callable[[], Sequence[dict[str, Any]]] = lambda: (),
                 works: Callable[[], Sequence[Made]] = lambda: ()) -> None:
        self.path = data_dir / "herself.json"
        self._diary = diary
        self._works = works

    def _last(self) -> datetime | None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")).get("lastTalk")
            last = datetime.fromisoformat(raw) if isinstance(raw, str) else None
        except (OSError, ValueError, AttributeError):
            return None
        return last.astimezone() if last is not None else None

    def _remember(self, now: datetime) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"lastTalk": now.isoformat(timespec="seconds")}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def note(self, now: datetime) -> str:
        """这次对话的两行（心情、近况），顺便记下这次说话的时间"""
        last = self._last()
        try:
            diary, works = list(self._diary()), list(self._works())
        except Exception:  # noqa: BLE001  日记、作品读不了就只说在意的小事
            diary, works = [], []
        lines = [mood_note(now, last), life_note(now, diary, works)]
        self._remember(now)
        return "\n".join(lines)
