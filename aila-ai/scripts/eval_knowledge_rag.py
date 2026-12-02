"""资料库检索评测：把一份固定的语料放进一个临时资料库，用人工标注的问题分别测每一路检索和合起来的效果。

为什么这样测：
- 语料是冻结的一份（eval/knowledge/corpus/，项目自己的六份中文文档），文档以后改了，标注不会跟着失效
- 标注不按「第几块」，按「答案里一定有的那句话」：切块方式改了（块大小、重叠）照样能比
- 各路分开测（只用关键词、只用向量、两路合并、合并后再本地重排），看出每一路的长处、短处和合并值不值
- 先查标注：答案那句话在语料切出来的块里根本找不到，算标注问题，不算检索没找到
- 「无答案」的题看她会不会硬给：资料库里没有的，最好什么也不返回

用法（在 aila-ai 目录下）：
    .venv\\Scripts\\python scripts\\eval_knowledge_rag.py
    .venv\\Scripts\\python scripts\\eval_knowledge_rag.py --rerank-model-dir D:\\models\\bge-reranker   # 加上重排对照
    .venv\\Scripts\\python scripts\\eval_knowledge_rag.py --report eval\\results\\kb.json

指标：Top-1 / Top-3 / Top-5（第一条 / 前三 / 前五条里有没有对的），MRR（对的那条排第几的倒数取平均）。
"""

import argparse
import json
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.knowledge import store as kstore  # noqa: E402
from app.knowledge.rerank import local_reranker, rank  # noqa: E402
from app.knowledge.store import Hit, KnowledgeBase  # noqa: E402

CORPUS = ROOT / "eval" / "knowledge" / "corpus"
CASES = ROOT / "scripts" / "knowledge_cases.json"
K = 5
ROUTES = ("关键词", "向量", "两路合并", "两路 + 重排")


@dataclass
class Case:
    type: str
    q: str
    answer: list[str]
    doc: list[str] | None = None


@dataclass
class Outcome:
    q: str
    type: str
    route: str
    rank: int | None  # 第几条对（从 1 算），没找到是 None；无答案的题：None 表示没乱给
    returned: int
    top: list[str] = field(default_factory=list)  # 前几条的出处和怎么命中的


def load_cases(path: Path) -> list[Case]:
    return [Case(c["type"], c["q"], list(c.get("answer", [])), c.get("doc")) for c in json.loads(path.read_text(encoding="utf-8"))]


def build(corpus: Path, db: Path, embedder: Any) -> KnowledgeBase:
    kb = KnowledgeBase(db, lambda: embedder)
    for f in sorted(corpus.iterdir()):
        if f.is_file():
            kb.add(f.name, f.read_bytes())
    return kb


def is_hit(case: Case, hit: Hit) -> bool:
    return (not case.doc or hit.document in case.doc) and any(a in hit.text for a in case.answer)


def label_ok(kb: KnowledgeBase, case: Case) -> bool:
    """答案那句话在切出来的某一块里（文档对得上）：不然是标注写错了，不怪检索"""
    rows = kb._db.execute("select d.name, c.text from chunks c join documents d on d.id = c.doc_id").fetchall()
    return any((not case.doc or name in case.doc) and any(a in text for a in case.answer) for name, text in rows)


@contextmanager
def only(kb: KnowledgeBase, route: str) -> Iterator[None]:
    """只留一路：关键词（向量模型当作没有）、向量（关键词查询当作空的）"""
    saved_embedder, saved_fts = kb._get_embedder, kstore._fts_query
    try:
        if route == "关键词":
            kb._get_embedder = lambda: None
        elif route == "向量":
            kstore._fts_query = lambda query: ""
        yield
    finally:
        kb._get_embedder, kstore._fts_query = saved_embedder, saved_fts


def search(kb: KnowledgeBase, route: str, query: str, reranker: Callable[..., Any] | None) -> list[Hit]:
    if route == "两路 + 重排":
        hits = kb.search(query, kstore.CANDIDATES)
        order = rank(reranker, query, [h.text for h in hits])
        return [hits[i] for i in order][:K] if order else hits[:K]
    with only(kb, route):
        return kb.search(query, K)


def run(kb: KnowledgeBase, cases: list[Case], routes: list[str], reranker: Callable[..., Any] | None) -> list[Outcome]:
    out = []
    for case in cases:
        for route in routes:
            hits = search(kb, route, case.q, reranker)
            r = next((i for i, h in enumerate(hits, 1) if is_hit(case, h)), None) if case.answer else None
            top = [f"{h.source}（{'+'.join(h.matches) or '重排'}）" for h in hits[:3]]
            out.append(Outcome(case.q, case.type, route, r, len(hits), top))
    return out


def metrics(outcomes: list[Outcome]) -> dict[str, float]:
    n = len(outcomes) or 1
    ranks = [o.rank for o in outcomes]
    return {
        "n": len(outcomes),
        "top1": sum(1 for r in ranks if r == 1) / n,
        "top3": sum(1 for r in ranks if r is not None and r <= 3) / n,
        "top5": sum(1 for r in ranks if r is not None and r <= 5) / n,
        "mrr": sum(1 / r for r in ranks if r) / n,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--models-dir", type=Path, default=ROOT / "models", help="向量模型所在目录（models/embed）")
    parser.add_argument("--no-vector", action="store_true", help="不加载向量模型，只测关键词")
    parser.add_argument("--rerank-model-dir", default="", help="本地重排模型（BGE reranker 的 INT8 ONNX 快照）：加上「两路 + 重排」对照")
    parser.add_argument("--report", type=Path, help="把每一题的结果写成 JSON")
    args = parser.parse_args()

    embedder = None
    if not args.no_vector:
        from app.memory.embedder import FastEmbedder

        embedder = FastEmbedder(args.models_dir)
    reranker = local_reranker(args.rerank_model_dir) if args.rerank_model_dir else None
    routes = ["关键词"] if embedder is None else ["关键词", "向量", "两路合并"]
    if reranker is not None:
        routes.append("两路 + 重排")

    cases = load_cases(args.cases)
    with tempfile.TemporaryDirectory() as tmp:
        t0 = time.time()
        kb = build(args.corpus, Path(tmp) / "kb.sqlite3", embedder)
        chunks = kb._db.execute("select count(*) from chunks").fetchone()[0]
        print(f"语料：{len(kb.documents())} 份文档，切成 {chunks} 块，建库 {time.time() - t0:.1f} 秒")
        bad = [c for c in cases if c.answer and not label_ok(kb, c)]
        for c in bad:
            print(f"  标注问题（答案那句话在切出来的块里找不到）：{c.q} → {c.answer}")
        cases = [c for c in cases if c not in bad]
        t1 = time.time()
        outcomes = run(kb, cases, routes, reranker)
        seconds = time.time() - t1
        kb.close()

    positives = [o for o in outcomes if o.type != "无答案"]
    print(f"\n{len({o.q for o in positives})} 道有答案的题（每路一遍，用时 {seconds:.1f} 秒）：")
    print(f"| {'方式':<8} | Top-1 | Top-3 | Top-5 | MRR  |")
    print("|---|---|---|---|---|")
    summary: dict[str, Any] = {}
    for route in routes:
        m = metrics([o for o in positives if o.route == route])
        summary[route] = m
        print(f"| {route:<8} | {m['top1']:.0%} | {m['top3']:.0%} | {m['top5']:.0%} | {m['mrr']:.2f} |")

    main_route = routes[-1] if len(routes) > 1 else routes[0]
    print(f"\n按题型（{'、'.join(routes)} 的 Top-5）：")
    types = list(dict.fromkeys(o.type for o in positives))
    by_type: dict[str, dict[str, float]] = {}
    for ty in types:
        cells = []
        for route in routes:
            m = metrics([o for o in positives if o.route == route and o.type == ty])
            by_type.setdefault(ty, {})[route] = m["top5"]
            cells.append(f"{route} {m['top5']:.0%}")
        print(f"  {ty}（{metrics([o for o in positives if o.route == routes[0] and o.type == ty])['n']} 题）：" + "；".join(cells))

    negatives = [o for o in outcomes if o.type == "无答案"]
    if negatives:
        print("\n无答案的题（最好什么也不返回）：")
        for route in routes:
            group = [o for o in negatives if o.route == route]
            quiet = sum(1 for o in group if o.returned == 0)
            print(f"  {route}：{quiet}/{len(group)} 题没乱给")

    misses = [o for o in positives if o.route == main_route and (o.rank is None or o.rank > 1)]
    if misses:
        print(f"\n{main_route} 没排第一的：")
        for o in misses:
            where = f"排第 {o.rank}" if o.rank else "前 5 没找到"
            print(f"  [{o.type}] {o.q} —— {where}；第一条是 {o.top[0] if o.top else '（什么也没返回）'}")

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({"summary": summary, "by_type": by_type, "bad_labels": [asdict(c) for c in bad],
                                           "outcomes": [asdict(o) for o in outcomes]}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n报告：", args.report)


if __name__ == "__main__":
    main()
