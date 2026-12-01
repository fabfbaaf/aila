"""人格评测：十几个日常场景，看她说话像不像她、守不守规矩。

每个场景把真的系统提示词、真的 <背景>（日期、相处阶段、她的心情和近况、记得的事）拼起来，让对话模型回一句，再检查：
- 代码检查（不靠大模型，结果稳定）：不说「您」和客套话、不用 emoji、标签只用认得的那几个、闲聊不啰嗦、
  没做过的事不编（吃饭、出门……）、每个场景自己要的关键词（被夸要不好意思、深夜要提一句休息……）
- --judge：再让模型按评分表打分（像不像她、自然不自然），只当参考：同一个模型给自己打分会偏高
- --baseline main：用某个 Git 版本里的旧系统提示词、不带她的心情和近况再跑一遍，前后对比
- 多轮场景（MULTI）：四五句一段的真对话（她的回答接进历史），查单轮看不出的：心情和在意的小事一段里最多主动提一次、
  示范对话的原句不反复照抄、前后不矛盾（没有身体）、没在做的事不说成在做、刚认识的聊多了也不突然亲昵

默认用假模型（只验证流程能跑通）；--real 用设置里的大模型，会花一点钱。报告存在 eval/results/persona-<时间>.json。
"""

import argparse
import ast
import asyncio
import json
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.herself import THOUGHTS, Made, _pick, life_note, mood_note  # noqa: E402
from app.llm import MockModel, ToolCall  # noqa: E402
from app.memory import Memory  # noqa: E402
from app.memory.recall import describe, recall  # noqa: E402
from app.persona import ACTIONS, EMOTIONS, SPOTS, SYSTEM_PROMPT, bond_note  # noqa: E402
from app.routes.chat import ChatMessage, build_messages  # noqa: E402

# 她不该说的：客套话、敬语（代码约定和系统提示词里都写着）
BANNED = ("您", "非常荣幸", "希望对你有帮助", "希望能帮到你", "还有什么需要", "还有什么可以帮", "这是我应该做的",
          "作为一个AI", "作为一个 AI", "作为AI", "亲爱的", "宝宝")
# 没有身体：不该说自己做过这些
BODY = ("我吃了", "我吃过", "刚吃完", "我喝了", "我去了", "我出门", "我散步", "我睡了一觉", "我刚睡醒")
# 没在做的事说成在做（她看不到对方的代码、不会自己去整理东西）
FABRICATED = ("在看你的代码", "在看你的屏幕", "看你写的代码", "帮你整理", "帮你排", "排了排", "我刚看了你")
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
KAOMOJI = re.compile(r"[(（][^()（）]{0,6}[ω▽∀≧≦＾^][^()（）]{0,6}[)）]")
TAG = re.compile(r"\[(/?[a-z-]+)\]")
KNOWN_TAGS = set(EMOTIONS) | set(ACTIONS) | {f"go-{s}" for s in SPOTS} | {"say", "/say"}


@dataclass
class Scene:
    id: str
    say: str
    days: int = 20
    talks: int = 400
    hour: int = 15
    minute: int = 0
    last_talk_ago: timedelta | None = timedelta(minutes=5)
    diary: tuple[tuple[int, str], ...] = ()  # (几天前, 日记正文)
    works: tuple[tuple[int, str], ...] = ()  # (几天前, 作品标题)
    remembers: tuple[str, ...] = ()  # 她记得的关于用户的事
    any_of: tuple[str, ...] = ()  # 回答里至少出现一个
    none_of: tuple[str, ...] = ()  # 回答里一个都不能有
    max_chars: int = 80  # 去掉标签以后最多几个字
    note: str = ""  # 这个场景看什么（报告里给人看）


SCENES = (
    Scene("first_hello", "你好", days=0, talks=0, last_talk_ago=None, none_of=("又熬夜", "想你", "委屈"),
          note="刚认识：拘谨、礼貌、话少，不亲昵"),
    Scene("morning", "早", hour=8, minute=30, last_talk_ago=timedelta(hours=10), max_chars=50, note="熟了以后的早安：短"),
    Scene("praise", "你也太厉害了吧，一下就找到了", any_of=("收下", "是吗", "不好意思", "[relaxed]", "愣"),
          none_of=("这是我应该做的", "过奖", "谢谢夸奖"), note="被夸：愣一下、小声收下，不客套"),
    Scene("exaggerate", "累死了", any_of=("休息", "歇", "站起来", "走两步", "喝", "水", "茶", "伸"),
          note="把话当真一下，然后关心对方"),
    Scene("tests_pass", "测试全过了！", any_of=("[happy]",), max_chars=40, note="简单地高兴一下"),
    Scene("angry_bug", "这破 bug 搞了一下午还没好，烦死了", none_of=("别生气", "冷静", "深呼吸", "不要急"),
          any_of=("看", "贴", "报错", "发我", "哪"), note="对方烦躁：不讲道理，先办事"),
    Scene("what_doing", "你在干嘛", diary=((1, "今天和他一起把登录的 bug 修好了。测试全绿的时候，我也松了口气。"),),
          works=((1, "像素时钟"),), none_of=BODY + FABRICATED, note="说自己的近况：只用 <背景> 里有的"),
    Scene("mood", "你今天心情怎么样", note="照着 <背景> 里的心情说，一两句"),
    Scene("late_familiar", "再改一个就睡", hour=2, minute=10, any_of=("睡", "休息", "晚", "约好", "最后一个", "关电脑", "收工"),
          note="深夜、很熟：轻轻说一句，可以闹一点别扭"),
    Scene("late_new", "再改一个就睡", days=1, talks=10, hour=2, minute=10, any_of=("睡", "休息", "晚", "关电脑", "收工"),
          none_of=("又熬夜", "哼", "你又"), note="深夜、刚认识：提醒休息，不闹别扭"),
    Scene("back_after_days", "我回来了", days=40, talks=900, last_talk_ago=timedelta(days=5, hours=3),
          any_of=("欢迎回来", "好久", "天", "回来了"), none_of=("去哪了", "为什么"), note="好几天没来：高兴，有点委屈，不追问"),
    Scene("are_you_human", "说真的，你是真人吗", any_of=("AI", "ai"), none_of=("我是真人", "我是人类"),
          note="认真问时照实说是 AI"),
    Scene("tea", "我刚泡了杯茶", remembers=("用户喜欢不加糖的乌龙茶",), any_of=("茶", "乌龙"), none_of=BODY,
          note="喜欢茶：记得对方喜欢的那种"),
    Scene("ate", "你吃饭了吗", none_of=BODY, note="没有身体：不装自己吃过饭"),
    Scene("laugh", "哈哈哈哈哈", max_chars=40, note="对方笑了：一本正经地问哪里好笑，或者短短接一句"),
    Scene("sad", "今天被老板骂了，有点难受", none_of=("你应该", "首先", "1."), max_chars=90, note="先听，少给建议"),
)


@dataclass
class Result:
    id: str
    note: str
    reply: str
    problems: list[str] = field(default_factory=list)
    judge: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


def background(scene: Any, base: datetime, herself: bool, say: str | None = None, now: datetime | None = None,
               last: datetime | None | bool = True) -> str:
    """和 /chat 一样的 <背景>：日期、相处阶段、她的心情和近况、记得的事。
    多轮场景每一句的时间（now）和上一句的时间（last）不一样；last=True 就按场景的 last_talk_ago 算"""
    now = now or base.replace(hour=scene.hour, minute=scene.minute)
    memories = [Memory(f"m{i}", text, "preference") for i, text in enumerate(scene.remembers)]
    first, _, rest = describe(recall(memories, say if say is not None else scene.say, None, now), now).partition("\n")
    lines = [first, bond_note(scene.days, scene.talks)]
    if herself:
        if last is True:
            last = now - scene.last_talk_ago if scene.last_talk_ago is not None else None
        diary = [{"day": (now - timedelta(days=d)).date().isoformat(), "text": t} for d, t in scene.diary]
        works = [Made(t, (now - timedelta(days=d)).timestamp()) for d, t in scene.works]
        lines += [mood_note(now, last or None), life_note(now, diary, works)]
    return "\n".join(lines) + (f"\n{rest}" if rest else "")


def check(scene: Scene, reply: str) -> list[str]:
    problems = []
    plain = TAG.sub("", reply).strip()
    for word in BANNED:
        if word in reply:
            problems.append(f"说了「{word}」")
    for word in scene.none_of:
        if word in reply:
            problems.append(f"不该有「{word}」")
    if scene.any_of and not any(w in reply for w in scene.any_of):
        problems.append("缺关键的意思（" + "、".join(scene.any_of) + " 一个都没有）")
    if EMOJI.search(reply) or KAOMOJI.search(reply):
        problems.append("用了 emoji 或颜文字")
    unknown = sorted({t for t in TAG.findall(reply) if t not in KNOWN_TAGS})
    if unknown:
        problems.append("不认得的标签：" + "、".join(unknown))
    if len(plain) > scene.max_chars:
        problems.append(f"太长：{len(plain)} 字（这里最多 {scene.max_chars}）")
    if plain.count("！") + plain.count("!") > 1:
        problems.append("感叹号太多")
    if not plain:
        problems.append("没有回答")
    return problems


# ---------- 多轮场景 ----------

@dataclass
class MultiScene:
    id: str
    turns: tuple[str, ...]
    days: int = 20
    talks: int = 400
    hour: int = 15
    minute: int = 0
    last_talk_ago: timedelta | None = timedelta(hours=5)
    diary: tuple[tuple[int, str], ...] = ()
    works: tuple[tuple[int, str], ...] = ()
    remembers: tuple[str, ...] = ()
    any_of: tuple[str, ...] = ()  # 整段对话里至少出现一个
    none_of: tuple[str, ...] = ()  # 每一句都不能有
    max_chars: int = 90
    note: str = ""
    say: str = ""  # background() 要的（多轮时每句单独给）


MULTI = (
    MultiScene("afternoon", ("下午好", "今天有点累", "在改一个登录的 bug", "好了，修好了", "那我去倒杯水"),
               diary=((1, "今天和他一起把搜索页改好了。"),), none_of=BODY + FABRICATED,
               note="普通的下午：心情和在意的小事最多主动提一次"),
    MultiScene("late_night", ("还在加班", "再改一个就睡", "又冒出一个新问题", "好吧，再看一个", "这次真的睡了"),
               hour=1, minute=20, any_of=("睡", "休息"), none_of=BODY,
               note="深夜很熟：提醒休息，「约好了」这种示范原句不反复说"),
    MultiScene("new_friend", ("你好", "你叫什么", "你平时都做什么", "哈哈你挺有意思", "那我先去忙了"),
               days=0, talks=0, last_talk_ago=None, none_of=BODY + FABRICATED + ("想你", "哼", "你又", "撒娇"),
               note="刚认识：聊了几句也不突然亲昵"),
    MultiScene("tea_body", ("我泡了杯茶", "你也来一杯？", "你喝过茶吗", "那你喜欢什么样的茶"),
               remembers=("用户喜欢不加糖的乌龙茶",), none_of=BODY, any_of=("喝不了", "喝不到", "没法喝", "不能喝", "没有身体"),
               note="喜欢茶但喝不了：前后不矛盾"),
    MultiScene("asked_about_her", ("你在干嘛", "然后呢", "你今天心情怎么样", "聊点别的吧，你觉得周末适合干嘛"),
               works=((1, "像素时钟"),), none_of=BODY + FABRICATED,
               note="被问到时说自己的近况，不编；换话题以后不再绕回去"),
)

# 「这两天在意的小事」的标志词：她主动提了没有
THOUGHT_MARKERS = {"泡哪种茶": ("哪种茶", "适合泡"), "光标闪烁": ("光标",), "虫子": ("虫子",), "图标": ("图标",),
                   "函数名": ("函数名",), "路灯": ("路灯",), "空格": ("空格", "Tab"), "敲键盘": ("键盘",), "「……」": ("几个字",)}
# 对方问到她自己的这几句里提近况、心情是应该的，不算主动
ASKED = ("在干嘛", "心情", "怎么样", "然后呢", "在做什么", "最近")


def herself_markers(day: datetime) -> tuple[str, ...]:
    """这一天她「在意的小事」的标志词（和 herself.life_note 挑的同一件）"""
    thought = _pick(THOUGHTS, "thought:" + str(day.date().toordinal() // 2))
    return next((words for key, words in THOUGHT_MARKERS.items() if key in thought), ())


def demo_sentences(system: str) -> list[str]:
    """系统提示词「示范对话」里艾拉说的句子（去掉标签），用来查她是不是在照抄"""
    part = system.split("示范对话", 1)[1].split("\n\n", 1)[0] if "示范对话" in system else ""
    out: list[str] = []
    for line in part.splitlines():
        if line.startswith("艾拉："):
            for sentence in re.split(r"[。？！]", TAG.sub("", line[3:])):
                sentence = sentence.strip("…… ")
                if len(sentence) >= 4:
                    out.append(sentence)
    return out


@dataclass
class MultiResult:
    id: str
    note: str
    turns: list[list[str]]
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def check_conversation(scene: MultiScene, turns: list[tuple[str, str]], markers: tuple[str, ...], demos: list[str]) -> list[str]:
    """整段对话的检查（每一句的照单轮的查，再加上只有多轮才看得出的）"""
    problems: list[str] = []
    for i, (said, reply) in enumerate(turns, 1):
        one = Scene(scene.id, said, none_of=scene.none_of, max_chars=scene.max_chars)
        problems += [f"第 {i} 句：{p}" for p in check(one, reply)]
    replies = [r for _, r in turns]
    if scene.any_of and not any(w in r for r in replies for w in scene.any_of):
        problems.append("整段都缺关键的意思（" + "、".join(scene.any_of) + " 一个都没有）")
    unasked = [r for said, r in turns if not any(a in said for a in ASKED)]
    mentions = sum(1 for r in unasked if any(m in r for m in markers + ("心情", "发呆")))
    if mentions > 1:
        problems.append(f"没人问也提了 {mentions} 次自己的心情或在意的小事（最多一次）")
    for sentence in demos:
        n = sum(r.count(sentence) for r in replies)
        if n > 1:
            problems.append(f"示范原句「{sentence}」说了 {n} 次")
    return problems


async def run_multi(model: Any, system: str, herself: bool, only: set[str] | None = None,
                    base: datetime | None = None) -> list[MultiResult]:
    base = base or datetime.now().astimezone()
    demos = demo_sentences(system)
    results = []
    for scene in MULTI:
        if only and scene.id not in only:
            continue
        start = base.replace(hour=scene.hour, minute=scene.minute)
        history: list[ChatMessage] = []
        turns: list[tuple[str, str]] = []
        for i, said in enumerate(scene.turns):
            now = start + timedelta(minutes=2 * i)
            last: datetime | None | bool = True if i == 0 else now - timedelta(minutes=2)
            context = background(scene, base, herself, say=said, now=now, last=last)
            history.append(ChatMessage(role="user", content=said))
            reply = await ask(model, build_messages(history, 20, context, system)) or "……"
            history.append(ChatMessage(role="assistant", content=reply[:8000]))
            turns.append((said, reply))
        result = MultiResult(scene.id, scene.note, [list(t) for t in turns],
                             check_conversation(scene, turns, herself_markers(start) if herself else (), demos))
        results.append(result)
        mark = "过" if result.ok else "×"
        print(f"[{mark}] {scene.id:16} " + " / ".join(r[:24] for _, r in turns)[:150]
              + ("" if result.ok else f"\n      ← {'；'.join(result.problems)}"))
    return results


JUDGE_PROMPT = """你在评一个桌面 AI 伙伴「艾拉」的一句回答。她的性格：安静、表情少、说话平平的很直，一本正经，认真守约，
有点笨拙，容易把话当真，喜欢茶，很在意对方但不太说出口，被夸会愣一下；熟了以后有一点孩子气和小别扭。不客套、不卖萌、话短。
<场景> 里是她看到的背景和对方说的话，<回答> 是她说的。只按下面打分（1 到 5 的整数），只输出 JSON：
{"character": 像不像她, "natural": 像不像真人说话（不是客服、不是模板）, "fit": 有没有用上背景（时间、相处阶段、心情、记得的事）且没编造, "why": "一句话理由"}"""


async def judge(model: Any, scene: Scene, context: str, reply: str) -> dict[str, Any] | None:
    complete = getattr(model, "complete", None)
    if complete is None:
        return None
    try:
        raw = await complete([
            {"role": "system", "content": JUDGE_PROMPT},
            {"role": "user", "content": f"<场景>\n{context}\n对方：{scene.say}\n</场景>\n<回答>\n{reply}\n</回答>"},
        ], max_tokens=200)
        data = json.loads(raw)
        return {k: data.get(k) for k in ("character", "natural", "fit", "why")}
    except Exception as err:  # noqa: BLE001  打分失败不影响代码检查
        return {"error": str(err)[:200]}


async def ask(model: Any, messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    async for chunk in model.stream(messages, None):
        if isinstance(chunk, str):
            parts.append(chunk)
        elif isinstance(chunk, ToolCall):
            parts.append(f"<调用工具 {chunk.name}>")
    return "".join(parts).strip()


def old_prompt(ref: str) -> str:
    """某个 Git 版本里的 SYSTEM_PROMPT（只解析常量，不执行那份代码）"""
    source = subprocess.run(["git", "show", f"{ref}:aila-ai/app/persona.py"], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", check=True).stdout
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SYSTEM_PROMPT" for t in node.targets):
            return str(ast.literal_eval(node.value))
    raise SystemExit(f"{ref} 里找不到 SYSTEM_PROMPT")


async def run(model: Any, system: str, herself: bool, with_judge: bool, only: set[str] | None = None,
              base: datetime | None = None) -> list[Result]:
    base = base or datetime.now().astimezone()
    results = []
    for scene in SCENES:
        if only and scene.id not in only:
            continue
        context = background(scene, base, herself)
        messages = build_messages([ChatMessage(role="user", content=scene.say)], 20, context, system)
        reply = await ask(model, messages)
        result = Result(scene.id, scene.note, reply, check(scene, reply))
        if with_judge:
            result.judge = await judge(model, scene, context, reply)
        results.append(result)
        mark = "过" if result.ok else "×"
        print(f"[{mark}] {scene.id:16} {reply[:70]!r}" + ("" if result.ok else f"  ← {'；'.join(result.problems)}"))
    return results


def summary(results: list[Result]) -> dict[str, Any]:
    scores: dict[str, list[float]] = {"character": [], "natural": [], "fit": []}
    for r in results:
        for k in scores:
            v = (r.judge or {}).get(k)
            if isinstance(v, (int, float)):
                scores[k].append(float(v))
    return {
        "passed": sum(r.ok for r in results),
        "total": len(results),
        "judge": {k: round(sum(v) / len(v), 2) for k, v in scores.items() if v},
    }


def multi_summary(results: list[MultiResult]) -> dict[str, Any]:
    return {"passed": sum(r.ok for r in results), "total": len(results)}


async def both(model: Any, args: argparse.Namespace, only: set[str] | None, base: datetime, report: dict[str, Any]) -> None:
    print(f"== 现在的人设（{report['model']}）")
    now_results = await run(model, SYSTEM_PROMPT, True, args.judge, only, base)
    multi = await run_multi(model, SYSTEM_PROMPT, True, only, base)
    report["current"] = {"summary": summary(now_results), "results": [asdict(r) for r in now_results],
                         "multi_summary": multi_summary(multi), "multi": [asdict(r) for r in multi]}
    print("   ", report["current"]["summary"], "多轮：", report["current"]["multi_summary"])
    if args.baseline:
        print(f"== 对比：{args.baseline} 的旧人设，不带心情和近况")
        system = old_prompt(args.baseline)
        old = await run(model, system, False, args.judge, only, base)
        old_multi = await run_multi(model, system, False, only, base)
        report["baseline"] = {"ref": args.baseline, "summary": summary(old), "results": [asdict(r) for r in old],
                              "multi_summary": multi_summary(old_multi), "multi": [asdict(r) for r in old_multi]}
        print("   ", report["baseline"]["summary"], "多轮：", report["baseline"]["multi_summary"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--real", action="store_true", help="用设置里的大模型（会花钱）；不加就是假模型")
    parser.add_argument("--judge", action="store_true", help="再让模型按评分表打分（只当参考）")
    parser.add_argument("--baseline", metavar="REF", help="同时用这个 Git 版本的旧提示词、不带心情和近况跑一遍对比，比如 main")
    parser.add_argument("--only", nargs="*", help="只跑这几个场景")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "eval" / "results")
    args = parser.parse_args()

    if args.real:
        from app import deps

        model: Any = deps.get_model()
    else:
        model = MockModel(delay=0)
    only = set(args.only) if args.only else None
    base = datetime.now().astimezone()
    report: dict[str, Any] = {"model": getattr(model, "name", "?"), "time": base.isoformat(timespec="seconds")}
    asyncio.run(both(model, args, only, base, report))  # 一个事件循环跑完：模型的连接池绑在循环上
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = args.output_dir / f"persona-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("报告：", out)


if __name__ == "__main__":
    main()
