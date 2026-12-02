"""记忆笔记：把零散的记忆定期整理成几篇按主题的笔记，放进资料库，查记忆时连笔记一起查。

为什么要有：记忆一条一句（「用户在学 Rust」），经历一段一小段（对话摘要、编程任务每一轮）。时间长了攒很多，
问「这阵子我们一起做了什么」「那个项目一路是怎么过来的」「我在学 Rust 之前学的什么」，零散的短句拼不出来。
整理成几篇笔记，同一件事的前后、同一个月做过的事、同一个项目的经过放在一起，检索到一块就是一段完整的上下文。

规矩：
- 短句是正本，笔记是算出来的：每次整篇重新生成（旧的整篇换掉），不往上追加；记忆改了、删了，下一版跟着变
- 先由代码整理（不花钱、不会编）：《关于你》（现在的按种类分，「以前」一节把改过的、忘掉的前后放一起）、
  《一起做过的事 · 某年某月》（经历按天排）、《项目笔记 · 项目名》（这个项目做过的任务）
- 敏感的（密码、证件号……）不进；「这段不记」时说的本来就不会成为记忆和经历
- 放在资料库里（只在本机），借资料库的「项目资料」范围（NOTES_SCOPE）圈出这几篇：查记忆时只在这几篇里找，
  资料页里也看得到（名字带「记忆笔记」）。记忆全部忘掉时笔记一起删掉
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from .recall import Memory, active
from .sensitive import sensitive_reason

NOTES_SCOPE = "memory-notes"
PREFIX = "记忆笔记 · "
KIND_TITLES = (("profile", "身份和经历"), ("preference", "喜好和习惯"), ("event", "接下来的日程"), ("other", "其他"))


def _day(t: datetime | None) -> str:
    return f"{t.year} 年 {t.month} 月 {t.day} 日" if t else "不知道哪天"


def about_note(memories: list[Memory], now: datetime) -> str:
    """《关于你》：现在的按种类分；「以前」一节把改过的、忘掉的和现在的放在一起"""
    alive = [m for m in active(memories, now) if not sensitive_reason(m.content)]
    lines = [f"# 关于你（{_day(now)}整理）", ""]
    for kind, title in KIND_TITLES:
        group = [m for m in alive if (m.kind if m.kind in dict(KIND_TITLES) else "other") == kind]
        if not group:
            continue
        lines += [f"## {title}", ""]
        for m in group:
            when = f"（到 {_day(m.expires_at)}）" if kind == "event" and m.expires_at else ""
            lines.append(f"- {m.content}{when}")
        lines.append("")
    past: list[str] = []
    for m in memories:
        for v in m.history:
            if sensitive_reason(v.content):
                continue
            now_text = "已经不记着了" if m.archived_at else f"现在：{m.content}"
            past.append(f"- 以前：{v.content}；{_day(v.replaced_at)}改了，{now_text}")
        if m.archived_at and not sensitive_reason(m.content):
            past.append(f"- 以前：{m.content}；{_day(m.archived_at)}起不再是这样了")
    if past:
        lines += ["## 以前（已经变了的，不是现在的情况）", "", *past, ""]
    return "\n".join(lines).strip() + "\n"


def _when(entry: Any) -> datetime:
    return datetime.fromtimestamp(float(entry.meta.get("t") or entry.updated_at)).astimezone()


def together_notes(episodes: Iterable[Any]) -> dict[str, str]:
    """《一起做过的事 · 某年某月》：对话摘要和编程任务按天排"""
    by_month: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for e in sorted(episodes, key=_when):
        if sensitive_reason(e.content):
            continue
        t = _when(e)
        label = "编程任务" + (f" · {e.scope}" if e.scope else "") if e.meta.get("source") == "task" else "聊天"
        by_month[f"{t.year} 年 {t.month} 月"][f"{t.month} 月 {t.day} 日"].append(f"- （{label}）{e.content}")
    notes = {}
    for month, days in by_month.items():
        lines = [f"# 一起做过的事 · {month}", ""]
        for day, items in days.items():
            lines += [f"## {day}", "", *items, ""]
        notes[f"一起做过的事 · {month}"] = "\n".join(lines).strip() + "\n"
    return notes


def project_notes(episodes: Iterable[Any]) -> dict[str, str]:
    """《项目笔记 · 项目名》：这个项目做过的任务，按时间排"""
    by_project: dict[str, list[Any]] = defaultdict(list)
    for e in episodes:
        if e.meta.get("source") == "task" and e.scope and not sensitive_reason(e.content):
            by_project[e.scope].append(e)
    notes = {}
    for project, items in by_project.items():
        name = project.replace("\\", "/").rstrip("/").split("/")[-1] or project
        lines = [f"# 项目笔记 · {name}", "", "## 做过的任务", ""]
        lines += [f"- {_day(_when(e))}：{e.content}" for e in sorted(items, key=_when)]
        notes[f"项目笔记 · {name}"] = "\n".join(lines).strip() + "\n"
    return notes


def build_notes(memories: list[Memory], episodes: list[Any], now: datetime) -> dict[str, str]:
    """全部笔记：名字 → Markdown。没有记忆也没有经历时是空的"""
    notes: dict[str, str] = {}
    if memories:
        notes["关于你"] = about_note(memories, now)
    notes.update(together_notes(episodes))
    notes.update(project_notes(episodes))
    return notes


def rebuild(kb: Any, memories: list[Memory], episodes: list[Any], now: datetime) -> list[str]:
    """整篇重新生成：先删掉上一版，再放进这一版。返回这一版的笔记名"""
    for doc_id in kb.project_documents(NOTES_SCOPE):
        kb.delete(doc_id)
    ids, names = [], []
    for name, text in build_notes(memories, episodes, now).items():
        doc = kb.add(f"{PREFIX}{name}.md", text.encode("utf-8"))
        ids.append(doc.id)
        names.append(name)
    kb.set_project_documents(NOTES_SCOPE, ids)
    return names


def search_notes(kb: Any, query: str, k: int = 3) -> list[str]:
    """在笔记里找和这句话相关的几段（给 recall_memory 用）"""
    return [f"《{h.document.removeprefix(PREFIX).removesuffix('.md')}》{h.heading}：{h.text}"
            for h in kb.search(query, k, project_id=NOTES_SCOPE)]


# ---------- 常驻的一小段「关于你」（memoryMode="core"） ----------
#
# 记忆当工具时，不爱调工具的模型（DeepSeek）问到「喝点什么」「外卖要注意什么」这种要看你喜好的建议，常常不查就答。
# 所以把最基本的一小段一直放在背景里（Claude 也是这样：一段记忆摘要常驻，细节再查）：身份、喜好、快到的日程，只要现在的。
# 以前的版本、经历、项目这些量大、又不是每句话都用得上的，还是她自己查（recall_memory，连笔记一起）。

CORE_KINDS = ("profile", "event", "preference")
CORE_LIMIT = 30


def core_summary(memories: list[Memory], now: datetime, limit: int = CORE_LIMIT) -> str:
    """背景里常驻的那一小段：身份 → 快到的日程（按日子先后）→ 喜好，最多 limit 条，敏感的不放"""
    alive = [m for m in active(memories, now) if m.kind in CORE_KINDS and not sensitive_reason(m.content)]
    profile = [m for m in alive if m.kind == "profile"]
    events = sorted((m for m in alive if m.kind == "event"), key=lambda m: m.expires_at or now)
    prefs = [m for m in alive if m.kind == "preference"]
    picked = (profile + events + prefs)[:limit]
    if not picked:
        return ""
    lines = [f"- {m.content}" + (f"（到 {_day(m.expires_at)}）" if m.kind == "event" and m.expires_at else "") for m in picked]
    return "你记得的关于用户的基本情况（常驻；以前的事、你们做过的事、项目细节要用 recall_memory 查）：\n" + "\n".join(lines)
