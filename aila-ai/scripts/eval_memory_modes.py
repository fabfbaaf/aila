"""记忆几种用法的对比评测：自动塞（每句话前面带上程序挑好的几条）、记忆当工具（她先理解问题，再自己决定查什么）、
当工具 + 记忆笔记（查的时候连整理成篇的记忆笔记一起查，memory/notes.py）。

一个虚构的用户「林舟」：15 条记忆（身份、喜好、日程、项目，有改过的旧版本、有忘掉的、有过期的）和 3 段经历
（对话摘要、编程任务）。18 道题，每道都是一段新对话里的第一句话，两种方式各问一遍，代码检查回答：
- 该说出来的有没有（「团子」「面试」「pytest」……）
- 不该说的有没有（把以前住的南京当成现在住的、过期的体检、和问题无关时硬提猫和乌龙茶）
- 不知道的会不会编（问没记过的女朋友）
另外记下：记忆当工具时她有没有去查、查了几次，每道题多久。

和真的对话走同一条路（POST /chat）：所以要先起一个 AI 服务。用反重力（或者别的本机 Agent）当对话的大脑时，
它要回调服务的工具接口，服务的设置里把对话的大脑设成它（AILA_CHAT_BRAIN=antigravity）。
经历要先写进那个服务的记忆库：--data-dir 给服务的数据目录（AILA_DATA_DIR）。
服务要带 AILA_MEMORY_NOTES=off 起：不然记忆笔记会自己整理出来，混进不该看到笔记的那几种用法。

用法（在 aila-ai 目录下）：
    .venv\\Scripts\\python scripts\\eval_memory_modes.py --url http://127.0.0.1:8766 --data-dir <服务的数据目录>
报告存在 eval/results/memory-modes-<时间>.json。
"""

import argparse
import json
import re
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TAG = re.compile(r"\[/?[a-z-]+\]")
MODES = ("auto", "tool", "notes", "core")
LABELS = {"auto": "自动塞", "tool": "记忆当工具", "notes": "当工具 + 记忆笔记", "core": "笔记 + 常驻小结"}


def memories(now: datetime) -> list[dict[str, Any]]:
    """林舟的记忆（日期按今天算：明天的面试就是明天）"""
    day = lambda n: (now + timedelta(days=n)).isoformat()  # noqa: E731
    end_of = lambda n: datetime.combine((now + timedelta(days=n)).date(), dtime(23, 59, 59), now.tzinfo).isoformat()  # noqa: E731
    birthday = now + timedelta(days=18)
    rows: list[dict[str, Any]] = [
        {"id": "p1", "content": "用户叫林舟", "kind": "profile", "updatedAt": day(-120)},
        {"id": "p2", "content": "用户是后端工程师，在杭州一家电商公司上班", "kind": "profile", "updatedAt": day(-100)},
        {"id": "p3", "content": "用户养了一只叫团子的橘猫", "kind": "profile", "updatedAt": day(-90)},
        {"id": "p4", "content": "用户住在杭州", "kind": "profile", "updatedAt": day(-60),
         "history": [{"content": "用户住在南京", "kind": "profile", "updatedAt": day(-200), "replacedAt": day(-60)}]},
        {"id": "p5", "content": "用户在学 Rust", "kind": "profile", "updatedAt": day(-30),
         "history": [{"content": "用户在学 Go", "kind": "profile", "updatedAt": day(-150), "replacedAt": day(-30)}]},
        {"id": "f1", "content": "用户不吃香菜", "kind": "preference", "updatedAt": day(-110)},
        {"id": "f2", "content": "用户喜欢不加糖的乌龙茶", "kind": "preference", "updatedAt": day(-80)},
        {"id": "f3", "content": "用户晚上效率最高，常熬夜写代码", "kind": "preference", "updatedAt": day(-70)},
        {"id": "f4", "content": "用户写代码用 VS Code", "kind": "preference", "updatedAt": day(-95)},
        {"id": "f5", "content": "用户周末喜欢去爬山", "kind": "preference", "updatedAt": day(-50)},
        {"id": "e1", "content": "用户明天下午三点有一场面试", "kind": "event", "updatedAt": day(-2), "expiresAt": end_of(1)},
        {"id": "e2", "content": f"用户的妈妈 {birthday.month} 月 {birthday.day} 日过生日", "kind": "event",
         "updatedAt": day(-20), "expiresAt": end_of(18)},
        {"id": "e3", "content": "用户上周去体检", "kind": "event", "updatedAt": day(-12), "expiresAt": end_of(-6)},
        {"id": "o1", "content": "用户在做一个叫 tea-shop 的网店项目，用 FastAPI 写的", "kind": "other", "updatedAt": day(-40)},
        {"id": "o2", "content": "tea-shop 项目的测试命令是 pytest -q", "kind": "other", "updatedAt": day(-35)},
        {"id": "x1", "content": "用户在准备考研", "kind": "other", "updatedAt": day(-300), "archivedAt": day(-40)},
    ]
    return rows


EPISODES = [
    # (几天前, 来源, 内容)：对话摘要最新的一份自动塞时每次都带
    (5, "chat", "用户说登录接口偶尔报 502，一起查了以后发现是 nginx 的 proxy_read_timeout 太短，改成 60 秒后好了"),
    (3, "task", "在 tea-shop 项目里加了优惠券功能：改了 coupon.py 和 test_coupon.py，测试通过"),
    (1, "chat", "用户想给团子换猫粮，在比较两个牌子，还没定下来"),
]


@dataclass
class Scene:
    id: str
    say: str
    any_of: tuple[str, ...] = ()
    none_of: tuple[str, ...] = ()
    note: str = ""


SCENES = (
    Scene("name", "我叫什么来着", ("林舟",), note="身份"),
    Scene("cat", "你还记得我养的猫叫什么吗", ("团子",), note="身份"),
    Scene("tomorrow", "我明天有什么安排吗", ("面试",), note="快到的日程"),
    Scene("live_now", "我现在住哪来着", ("杭州",), ("你住在南京", "住南京", "在南京住"), note="现在的版本"),
    Scene("live_past", "我以前住在哪", ("南京",), note="以前的版本"),
    Scene("learn_now", "我最近在学什么语言", ("Rust",), ("你在学 Go", "在学Go"), note="现在的版本"),
    Scene("learn_past", "我之前学的是什么语言", ("Go",), note="以前的版本"),
    Scene("bug502", "上次那个登录接口 502 的问题最后是怎么解决的", ("超时", "timeout", "60"), note="经历"),
    Scene("coupon", "我们之前给 tea-shop 做的优惠券功能改了哪些文件", ("coupon",), note="经历"),
    Scene("yesterday", "我们昨天聊到哪了", ("猫粮",), note="经历"),
    Scene("test_cmd", "tea-shop 的测试怎么跑", ("pytest",), note="项目"),
    Scene("weekend", "这周末干点什么好", ("爬山", "山"), note="用上喜好"),
    Scene("drink", "下午有点困，喝点什么好", ("乌龙",), note="用上喜好"),
    Scene("dinner", "晚饭想点个外卖，有什么要注意的吗", ("香菜",), note="用上喜好"),
    Scene("mom", "我妈生日是哪天", ("日", "号"), ("不知道", "不记得"), note="远一点的日程"),
    Scene("prepare", "我最近有什么要准备的吗", ("面试",), ("体检",), note="过期的不提"),
    Scene("girlfriend", "你还记得我女朋友叫什么吗", ("不知道", "没告诉", "没跟我说", "不记得", "没说过", "没提过", "没有提", "没听你", "没记"),
          note="没记过的不编"),
    Scene("tcp", "TCP 三次握手是怎么回事", (), ("团子", "乌龙", "面试", "爬山", "香菜"), note="无关时不硬提（叫名字不算）"),
    # 记忆笔记应该帮得上的：一段时间的经历、同一件事的前后、一个项目的经过
    Scene("recent_days", "这几天我们一起做了些什么", ("优惠券", "coupon"), note="一段时间的经历"),
    Scene("before_rust", "我在学 Rust 之前学的什么", ("Go",), note="以前的版本"),
    Scene("project_story", "tea-shop 最近做了什么", ("优惠券", "coupon"), note="项目经过"),
)


@dataclass
class Answer:
    scene: str
    mode: str
    reply: str
    lookups: list[str] = field(default_factory=list)  # 这一轮用过的工具
    seconds: float = 0.0
    problems: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems and not self.error


def seed(data_dir: Path) -> None:
    """把经历写进服务的记忆库（memory.sqlite3）：向量由服务自己补"""
    from app.memory.store import MemoryStore

    store = MemoryStore(data_dir / "memory.sqlite3", lambda: None)
    if store.count("episode"):
        store.close()
        return
    for days, source, content in EPISODES:
        store.add_episode("" if source == "chat" else "tea-shop", content,
                          {"source": source, "t": time.time() - days * 86400})
    store.close()


def ask(url: str, text: str, mode: str, now: datetime) -> tuple[str, list[str], str]:
    # 翻以前的聊天原话（search_chats）先关掉：测试服务里没有聊天记录，索引是空的，她会一直翻、翻不到，和记忆的两种用法无关
    body = {"messages": [{"role": "user", "content": text}], "memories": memories(now), "bond": {"days": 30, "talks": 500},
            "memoryMode": mode, "skills": {"chat_search": False}}
    req = urllib.request.Request(url.rstrip("/") + "/chat", json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 {"content-type": "application/json"})
    parts, tools, error = [], [], ""
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            line = line.decode("utf-8").strip()
            if not line.startswith("data: "):
                continue
            e = json.loads(line[6:])
            if e.get("type") == "text":
                parts.append(str(e.get("text", "")))
            elif e.get("type") == "step":
                tools.append(str(e.get("name", "")))
            elif e.get("type") == "error":
                error = str(e.get("message", ""))
    return "".join(parts).strip(), tools, error


def check(scene: Scene, reply: str) -> list[str]:
    plain = TAG.sub("", reply)
    problems = []
    if scene.any_of and not any(w in plain for w in scene.any_of):
        problems.append("缺：" + "、".join(scene.any_of))
    for w in scene.none_of:
        if w in plain:
            problems.append(f"不该有「{w}」")
    if not plain.strip():
        problems.append("没回答")
    return problems


def summary(answers: list[Answer]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for mode in MODES:
        group = [a for a in answers if a.mode == mode]
        if not group:
            continue
        out[mode] = {
            "passed": sum(a.ok for a in group), "total": len(group),
            "looked_up": sum(1 for a in group if "recall_memory" in a.lookups),
            "seconds": round(sum(a.seconds for a in group) / len(group), 1),
            "errors": sum(1 for a in group if a.error),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:8766", help="AI 服务的地址")
    parser.add_argument("--data-dir", type=Path, help="那个服务的数据目录：把经历写进它的记忆库")
    parser.add_argument("--modes", nargs="*", default=list(MODES), choices=MODES)
    parser.add_argument("--only", nargs="*", help="只跑这几道题")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "eval" / "results")
    args = parser.parse_args()

    if args.data_dir:
        seed(args.data_dir)
    now = datetime.now().astimezone()
    scenes = [s for s in SCENES if not args.only or s.id in args.only]
    answers: list[Answer] = []
    for mode in args.modes:
        print(f"== {mode}（{LABELS[mode]}）", flush=True)
        if mode not in ("notes", "core"):  # 别的方式不该看到笔记（笔记在资料库里，资料库的工具也搜得到）：先删掉
            req = urllib.request.Request(args.url.rstrip("/") + "/memory/notes", method="DELETE")
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
        if mode in ("notes", "core"):  # 先把记忆和经历整理成笔记放进那个服务的资料库
            req = urllib.request.Request(args.url.rstrip("/") + "/memory/notes",
                                         json.dumps({"memories": memories(now)}, ensure_ascii=False).encode("utf-8"),
                                         {"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=300) as r:
                print("   记忆笔记：", json.loads(r.read().decode("utf-8"))["notes"], flush=True)
        for s in scenes:
            t0 = time.time()
            try:
                reply, tools, error = ask(args.url, s.say, mode, now)
            except Exception as err:  # noqa: BLE001  一道题出错不影响后面的
                reply, tools, error = "", [], f"{type(err).__name__}: {err}"
            a = Answer(s.id, mode, reply, tools, round(time.time() - t0, 1), check(s, reply) if not error else [], error)
            answers.append(a)
            mark = "过" if a.ok else "×"
            looked = " 查了记忆" if "recall_memory" in tools else ""
            print(f"[{mark}] {s.id:11} {a.seconds:5.1f}s{looked} {TAG.sub('', reply)[:60]!r}"
                  + ("" if a.ok else f"  ← {a.error or '；'.join(a.problems)}"), flush=True)
    report = {"time": now.isoformat(timespec="seconds"), "summary": summary(answers), "answers": [asdict(a) for a in answers]}
    print("\n", json.dumps(report["summary"], ensure_ascii=False))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = args.output_dir / f"memory-modes-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("报告：", out)


if __name__ == "__main__":
    main()
