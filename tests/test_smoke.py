"""冒烟测试：模块能 import、配置能加载、本地检索链路走通。

不需要联网，也不依赖可选 ML 包。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 让 `python -m pytest` 与 `python tests/test_smoke.py` 都能跑
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_imports() -> None:
    from src import feishu, processing, storage  # noqa: F401
    from src.feishu import auth, client, knowledge  # noqa: F401
    from src.processing import chunker, embedder, tokenizer  # noqa: F401
    from src.storage import local_store, vector_index  # noqa: F401
    from src.pipeline import Pipeline  # noqa: F401
    from config import settings  # noqa: F401


def test_config_loads() -> None:
    from config import settings

    # 默认值合理
    assert settings.retrieval.chunk_size > 0
    assert settings.retrieval.chunk_overlap >= 0
    assert settings.retrieval.top_k > 0
    # 已确认：项目不持有任何 LLM 凭证
    assert not hasattr(settings, "llm"), "settings 不应包含 llm 字段"
    # 路径都存在
    settings.ensure_dirs()
    assert settings.paths.data_dir.exists()
    assert settings.paths.raw_dir.exists()
    assert settings.paths.chunks_dir.exists()
    assert settings.paths.index_dir.exists()
    assert settings.paths.log_dir.exists()


def test_tokenizer_basic() -> None:
    from src.processing.tokenizer import tokenize

    toks = tokenize("飞书知识库本地检索")
    # jieba 默认词典不带品牌词「飞书」，会切成单字；我们只断言「知识」「检索」等通用词命中
    assert any("知识" in t for t in toks)
    assert any("检索" in t for t in toks)
    assert all(t.strip() for t in toks)
    assert len(toks) >= 3


def test_chunker_strategies() -> None:
    from src.processing.chunker import chunk_text

    text = "第一段。\n\n第二段内容稍微长一点。\n\n第三段。"
    for strat in ("paragraph", "sentence", "fixed"):
        chunks = chunk_text("doc1", text, strategy=strat, size=20, overlap=5)
        assert chunks, f"{strat} 切块为空"
        assert all(c.doc_id == "doc1" for c in chunks)


def test_pipeline_local_search_smoke(tmp_path) -> None:
    """不联网：用合成数据走通 build_index → search 整条链路。"""
    from src.pipeline import Pipeline
    from src.processing.chunker import chunk_text
    from src.storage.local_store import LocalStore

    # 用临时目录做 LocalStore
    raw_dir = tmp_path / "raw"
    chunks_dir = tmp_path / "chunks"
    index_dir = tmp_path / "index"
    store = LocalStore(raw_dir=raw_dir, chunks_dir=chunks_dir, index_dir=index_dir)

    docs = {
        "doc1": "飞书知识库本地化检索使用 BM25 + jieba",
        "doc2": "本项目作为 MCP skills，被上层 Agent 调用",
        "doc3": "数据库索引原理与 B 树",
    }
    for doc_id, text in docs.items():
        store.save_raw({"doc_id": doc_id, "title": doc_id, "raw_text": text})
        chunks = chunk_text(doc_id, text, strategy="sentence", size=60, overlap=10)
        store.save_chunks(doc_id, chunks)

    pipe = Pipeline(store=store)
    n = pipe.build_index()
    assert n >= 3

    # 跑通整条检索
    results = pipe.search("MCP skills", top_k=3)
    assert isinstance(results, list)


def test_mcp_tools_registered() -> None:
    """MCP server 暴露的 tools 必须齐全。"""
    from mcp_server import mcp

    tool_names = set()
    # FastMCP 内部维护 tool manager；遍历其注册项
    # 不同 mcp 版本接口略不同，做最稳妥的探测
    tm = getattr(mcp, "_tool_manager", None) or getattr(mcp, "tool_manager", None)
    if tm is not None and hasattr(tm, "_tools"):
        tool_names = set(tm._tools.keys())
    elif hasattr(mcp, "list_tools"):
        import asyncio

        async def _collect():
            res = await mcp.list_tools()
            return {t.name for t in res.tools}

        tool_names = set(asyncio.run(_collect()))

    expected = {
        "feishu_list_spaces",
        "feishu_list_documents",
        "feishu_pull_document",
        "feishu_sync",
        "feishu_rebuild_index",
        "feishu_search",
        # FAQ 工作流
        "feishu_faq_load",
        "feishu_faq_search",
        "feishu_faq_list",
    }
    missing = expected - tool_names
    assert not missing, f"MCP server 缺 tools: {missing}"


def test_faq_cleaner() -> None:
    """文本清洗 + 分词。"""
    from src.faq.cleaner import clean, tokenize, preprocess

    cleaned = clean("我的<strong>车</strong>🚗 充不进去电？https://x.com/a")
    assert "<" not in cleaned
    assert "🚗" not in cleaned
    assert "https://" not in cleaned

    c, t = preprocess("空调突然不制冷了，😭 怎么破？")
    assert "空调" in c
    assert "不制冷" in c
    assert "?" in c
    assert isinstance(t, list)
    assert len(t) > 0


def test_faq_classifier_basic() -> None:
    """4 大类分类器基础覆盖。"""
    from src.faq.classifier import classify

    cases = [
        ("空调突然不制冷了", "故障排查"),
        ("快充多久能充满？", "充电补能"),
        ("保养周期是多久？", "用车指导"),
        ("智驾怎么开启？", "产品咨询"),
        ("充不进去电怎么回事？", "故障排查"),
        ("车道保持怎么用？", "产品咨询"),
    ]
    for q, expected in cases:
        p = classify(q)
        assert p.category == expected, f"{q!r}: 期望 {expected}, 实际 {p.category}"
        assert 0.0 <= p.confidence <= 1.0


def test_faq_hybrid_search() -> None:
    """BM25 + TF-IDF 双路召回 + RRF 融合。"""
    from src.faq.hybrid_search import hybrid_search
    from src.faq.importer import load_faqs_from_json

    faqs = load_faqs_from_json("data/faqs/seed_faqs.json")
    cands = hybrid_search(faqs, "空调突然不制冷了", top_n=5)
    assert len(cands) > 0
    # 至少有一条命中
    assert any(c.bm25_score > 0 or c.vector_score > 0 for c in cands)
    # 融合分降序
    scores = [c.rrf_score for c in cands]
    assert scores == sorted(scores, reverse=True)


def test_faq_rerank_top3() -> None:
    """重排取 Top 3，含去重 + 多样。"""
    from src.faq.classifier import classify
    from src.faq.hybrid_search import hybrid_search
    from src.faq.importer import load_faqs_from_json
    from src.faq.reranker import rerank

    faqs = load_faqs_from_json("data/faqs/seed_faqs.json")
    intent = classify("智驾怎么开启？")
    cands = hybrid_search(faqs, "智驾怎么开启？", top_n=10)
    top3 = rerank(cands, intent=intent, top_k=3)
    assert len(top3) <= 3
    if top3:
        # rank 必填且从 1 开始
        assert top3[0].rank == 1
        # final_score 降序
        scores = [h.final_score for h in top3]
        assert scores == sorted(scores, reverse=True)
        # 溯源字段齐全
        for h in top3:
            assert h.faq_id
            assert h.question
            assert h.answer
            assert h.source_url


def test_faq_engine_e2e() -> None:
    """端到端：FAQEngine.search 返回结构化响应。"""
    from src.faq.workflow import FAQEngine

    engine = FAQEngine.from_json("data/faqs/seed_faqs.json")
    resp = engine.search("空调突然不制冷了", top_k=3)

    # 字段齐全
    assert resp.query
    assert resp.cleaned_query
    assert isinstance(resp.tokens, list)
    assert resp.intent.category in (
        "产品咨询", "故障排查", "充电补能", "用车指导",
    )
    assert 0.0 <= resp.intent.confidence <= 1.0
    assert isinstance(resp.intent.matched_keywords, list)

    # 至少有 final_top3
    assert 0 <= len(resp.final_top3) <= 3
    for h in resp.final_top3:
        assert h.faq_id.startswith("FAQ-")
        assert h.source_url

    # system_prompt_hint 给上层 Agent 用，必填
    assert resp.system_prompt_hint
    assert "Top 3" in resp.system_prompt_hint or "未召回" in resp.system_prompt_hint


def test_faq_seed_data_integrity() -> None:
    """种子数据完整性：4 大类都有 + ID 唯一。"""
    from src.faq.importer import load_faqs_from_json
    from src.faq.schema import MARKETING_INTENTS

    faqs = load_faqs_from_json("data/faqs/seed_faqs.json")
    assert len(faqs) >= 30
    seen = {f.id for f in faqs}
    assert len(seen) == len(faqs), "种子数据 ID 有重复"
    cats = {f.category for f in faqs}
    assert cats == set(MARKETING_INTENTS), f"种子数据 4 大类不全: {cats}"


def test_faq_full_data_categories() -> None:
    """全量数据 4 大类分布检查。"""
    from collections import Counter
    from src.faq.importer import load_faqs_from_json

    faqs = load_faqs_from_json("data/faqs/faqs.json")
    assert len(faqs) >= 100
    counts = Counter(f.category for f in faqs)
    # 全量数据 4 大类都应该有
    for c in ("产品咨询", "故障排查", "充电补能", "用车指导"):
        assert counts.get(c, 0) > 0, f"{c} 在全量数据中为空"


# ============ Agent Composer（4 大类 + 兜底） ============


def _run_query(q: str) -> str:
    from src.agent.composer import compose_reply
    from src.faq.workflow import FAQEngine

    engine = FAQEngine.from_json("data/faqs/faqs.json")
    resp = engine.search(q, top_k=3)
    return compose_reply(resp)


def test_composer_fault() -> None:
    """故障排查模板：含 ⚠ 提醒 + 来源。"""
    msg = _run_query("空调突然不制冷了")
    assert "您好" in msg
    assert "来源" in msg
    assert "FAQ-" in msg
    # 故障模板特有
    assert "⚠" in msg or "4S 店" in msg


def test_composer_charging() -> None:
    """充电补能模板：含 💡 小贴士。"""
    msg = _run_query("快充多久能充满")
    assert "您好" in msg
    assert "来源" in msg
    assert "💡" in msg


def test_composer_product() -> None:
    """产品咨询模板：询问车型/选装包。"""
    msg = _run_query("智驾怎么开启")
    assert "您好" in msg
    assert "来源" in msg
    assert "车型" in msg or "选装" in msg


def test_composer_usage() -> None:
    """用车指导模板。"""
    msg = _run_query("轮胎气压多少合适")
    assert "您好" in msg
    assert "来源" in msg


def test_composer_greeting() -> None:
    """问候模板（短 query + 无关键词）。"""
    msg = _run_query("你好")
    assert "你好呀" in msg
    assert "智能客服" in msg
    # 问候不应有 FAQ 引用
    assert "FAQ-" not in msg
    # 4 大类引导
    for cat in ("产品咨询", "故障排查", "充电补能", "用车指导"):
        assert cat in msg


def test_composer_low_confidence() -> None:
    """低分模板（长 query + 无关键词）：引导转人工。"""
    msg = _run_query("完全不相关的问题：今天天气怎么样")
    assert "匹配度" in msg
    assert "客服热线" in msg
    # 缺来源引用（或用占位）
    assert "FAQ-" not in msg or "未引用" in msg


def test_composer_output_is_postable() -> None:
    """所有消息必须满足：可读 + 长度合理 + 不含 JSON 原始格式。"""
    queries = [
        "空调不制冷",
        "快充多久充满",
        "智驾怎么开",
        "保养周期",
        "你好",
        "今天天气怎么样",
    ]
    for q in queries:
        msg = _run_query(q)
        assert len(msg) >= 30, f"{q!r}: 消息过短（{len(msg)}）"
        assert not msg.startswith("{"), f"{q!r}: 像 JSON 原文"
        assert not msg.startswith("["), f"{q!r}: 像 list 原文"


def test_no_llm_imports_in_source() -> None:
    """确保源码里没有引入 LLM / 模型相关包。"""
    import re
    from pathlib import Path

    forbidden = [
        r"\bopenai\b",
        r"\banthropic\b",
        r"\bsentence_transformers\b",
        r"\bfaiss\b",
        r"\btiktoken\b",
        r"\btransformers\b",
    ]
    src = Path(__file__).resolve().parent.parent / "src"
    pattern = re.compile("|".join(forbidden))
    for py in src.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        assert not pattern.search(text), f"{py.name} 含有 LLM/模型相关 import"


if __name__ == "__main__":
    import pytest

    sys.exit(pytest.main([__file__, "-v"]))