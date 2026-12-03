"""资料库评测脚本：各路分开测、标注检查、指标算法；只用关键词、不连网、不加载向量模型"""

from pathlib import Path

from app.knowledge import store as kstore
from scripts.eval_knowledge_rag import Case, build, label_ok, metrics, only, run


def corpus(tmp_path: Path) -> Path:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "说明.md").write_text("# 安装\n\n双击安装包，提示「已保护你的电脑」时点仍要运行。\n\n# 卸载\n\n安装目录删干净。\n", encoding="utf-8")
    (root / "扩展.md").write_text("# 安全边界\n\n解压时最多 2000 个文件。\n", encoding="utf-8")
    return root


def test_keyword_route_finds_exact_words_and_reports_ranks(tmp_path: Path) -> None:
    kb = build(corpus(tmp_path), tmp_path / "kb.sqlite3", None)
    cases = [
        Case("换说法", "安装包没签名会提示什么", ["已保护你的电脑"], ["说明.md"]),
        Case("换说法", "解压时最多多少个文件", ["2000 个文件"], ["扩展.md"]),  # 关键词要有三字片段对上
        Case("无答案", "红烧肉怎么做", []),
    ]
    assert all(label_ok(kb, c) for c in cases[:2])
    assert not label_ok(kb, Case("x", "q", ["根本没有这句话"]))
    outcomes = run(kb, cases, ["关键词"], None)
    ranks = {o.q: o.rank for o in outcomes}
    assert ranks["安装包没签名会提示什么"] == 1 and ranks["解压时最多多少个文件"] == 1
    assert metrics([o for o in outcomes if o.type != "无答案"]) == {"n": 2, "top1": 1.0, "top3": 1.0, "top5": 1.0, "mrr": 1.0}
    kb.close()


def test_only_one_route_restores_the_store(tmp_path: Path) -> None:
    kb = build(corpus(tmp_path), tmp_path / "kb.sqlite3", None)
    saved = kstore._fts_query
    with only(kb, "向量"):
        assert kstore._fts_query("安装包") == ""  # 只留向量：关键词查询当作空的
        assert kb.search("安装包") == []  # 没有向量模型，也就什么都找不到
    assert kstore._fts_query is saved and kb.search("安装包")
    kb.close()
