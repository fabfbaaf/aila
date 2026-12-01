"""历史聊天的增量数据和带日期的原话片段。原始记录仍由桌面端保管。"""

import hashlib
import re
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from .store import MESSAGE, Entry, MemoryStore

MESSAGE_ID = r"^[\w-]{1,64}$"
RESULTS = 5


def entry_id(message_id: str) -> str:
    # 单独的编号范围，避免和用户记忆、经历的编号撞上。
    return "message:" + hashlib.sha256(message_id.encode()).hexdigest()


class MessageIn(BaseModel):
    id: str = Field(pattern=MESSAGE_ID, max_length=64)
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=60_000)
    createdAt: datetime
    private: bool = False

    def entry(self) -> Entry:
        return Entry(entry_id(self.id), MESSAGE, "", self.content, {"message": self.id, "role": self.role}, self.createdAt.timestamp())


class ChatIndexIn(BaseModel):
    upsert: list[MessageIn] = Field(default_factory=list, max_length=100)
    remove: list[str] = Field(default_factory=list, max_length=20_000)
    keep: list[str] | None = Field(default=None, max_length=20_000)

    def sync(self, store: MemoryStore) -> int:
        excluded = {entry_id(i) for i in self.remove}
        excluded.update(entry_id(m.id) for m in self.upsert if m.private)
        entries = [m.entry() for m in self.upsert if not m.private]
        keep = None if self.keep is None else {entry_id(i) for i in self.keep}
        return store.sync_messages(entries, excluded, keep)


def dates(when: str) -> tuple[float | None, float | None]:
    if not when:
        return None, None
    if re.fullmatch(r"\d{4}-\d{2}", when):
        start = date.fromisoformat(when + "-01")
        stop = (start + timedelta(days=31)).replace(day=1)
    else:
        first, _, last = when.partition("..")
        start = date.fromisoformat(first)
        stop = date.fromisoformat(last or first) + timedelta(days=1)
        if stop <= start:
            raise ValueError("日期范围的结束日期不能早于开始日期。")
    return datetime.combine(start, time.min).timestamp(), datetime.combine(stop, time.min).timestamp()


def excerpts(store: MemoryStore, query: str, bounds: tuple[float | None, float | None]) -> tuple[list[str], list[str]]:
    since, until = bounds
    hits = store.search(query, [MESSAGE], k=15, since=since, until=until)
    used: set[str] = set()
    chunks, references = [], []
    for hit in hits:
        e = hit.entry
        if e.id in used or (not hit.keyword and (hit.similarity or 0) < 0.25):
            continue
        rows = store.around_message(e)
        used.update(row.id for row in rows)
        lines = [f"{'命中 ' if row.id == e.id else ''}[{datetime.fromtimestamp(row.updated_at):%Y-%m-%d %H:%M}] "
                 f"{'用户' if row.meta.get('role') == 'user' else '艾拉'}：{row.content[:600]}" for row in rows]
        chunks.append("\n".join(lines))
        references.append(str(e.meta["message"]))
        if len(chunks) >= RESULTS:
            break
    return chunks, references
