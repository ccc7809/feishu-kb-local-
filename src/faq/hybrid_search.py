"""BM25 + TF-IDF 向量 双层混合检索。

设计：
- 双路召回：BM25 走关键词匹配，TF-IDF 走稀疏向量相似度
- 融合：Reciprocal Rank Fusion (RRF)
    rrf_score(d) = Σ_r  1 / (k + rank_r(d))   其中 r 遍历每路召回
- 冷启动友好：纯 Python / numpy / sklearn，无模型权重
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from rank_bm25 import BM25Okapi
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from src.faq.cleaner import clean, tokenize
from src.faq.schema import FAQ


@dataclass
class Candidate:
    """混合检索的单个候选。"""

    faq: FAQ
    bm25_score: float
    vector_score: float
    rrf_score: float


@dataclass
class FAQIndex:
    """对一份 FAQ 集合构建的双层索引。"""

    faqs: list[FAQ]
    bm25: Optional[BM25Okapi]
    corpus_tokens: list[list[str]]
    tfidf_vectorizer: TfidfVectorizer
    tfidf_matrix: Optional["object"]  # scipy sparse, 泛型避免硬导入


def build_index(faqs: list[FAQ]) -> FAQIndex:
    """构建 BM25 + TF-IDF 双层索引。

    同时把 cleaned combined_text 与 tokens 写回 FAQ 实例，
    供上层观察 / 持久化用。
    """
    cleaned_docs: list[str] = []
    for f in faqs:
        text = (clean(f.question) + " " + clean(f.answer)).strip()
        f.combined_text = text
        cleaned_docs.append(text)

    corpus_tokens = [tokenize(d) for d in cleaned_docs]
    for f, toks in zip(faqs, corpus_tokens):
        f.tokens = toks

    bm25 = BM25Okapi(corpus_tokens) if any(corpus_tokens) else None

    vectorizer = TfidfVectorizer(
        token_pattern=r"(?u)\S+",   # 整词匹配（已分好词）
        lowercase=True,
        min_df=1,
    )
    tokenized_for_tfidf = [" ".join(toks) for toks in corpus_tokens]
    tfidf_matrix = None
    if any(t.strip() for t in tokenized_for_tfidf):
        try:
            tfidf_matrix = vectorizer.fit_transform(tokenized_for_tfidf)
        except ValueError:
            tfidf_matrix = None

    return FAQIndex(
        faqs=faqs,
        bm25=bm25,
        corpus_tokens=corpus_tokens,
        tfidf_vectorizer=vectorizer,
        tfidf_matrix=tfidf_matrix,
    )


def _bm25_search(idx: FAQIndex, query: str, top_n: int) -> list[tuple[int, float]]:
    """BM25 单路召回。返回 [(corpus_idx, score), ...] 按分数降序。"""
    if idx.bm25 is None:
        return []
    q_tokens = tokenize(query)
    if not q_tokens:
        return []
    scores = np.asarray(idx.bm25.get_scores(q_tokens), dtype="float32")
    if scores.size == 0:
        return []
    order = np.argsort(-scores)[:top_n]
    return [(int(i), float(scores[i])) for i in order if scores[i] > 0]


def _vector_search(idx: FAQIndex, query: str, top_n: int) -> list[tuple[int, float]]:
    """TF-IDF 向量余弦相似度召回。返回 [(corpus_idx, sim), ...] 按相似度降序。"""
    if idx.tfidf_matrix is None:
        return []
    q_tokens = tokenize(query)
    if not q_tokens:
        return []
    q_text = " ".join(q_tokens)
    try:
        q_vec = idx.tfidf_vectorizer.transform([q_text])
    except ValueError:
        return []
    sims = linear_kernel(q_vec, idx.tfidf_matrix).flatten()
    if sims.size == 0:
        return []
    order = np.argsort(-sims)[:top_n]
    return [(int(i), float(sims[i])) for i in order if sims[i] > 0]


def _rrf_fuse(
    bm25_results: list[tuple[int, float]],
    vector_results: list[tuple[int, float]],
    faqs: list[FAQ],
    rrf_k: int = 60,
) -> list[Candidate]:
    """Reciprocal Rank Fusion。

    公式：rrf(d) = Σ  1 / (k + rank)
    k 默认 60 是经典 RRF 论文值。
    """
    by_idx: dict[int, Candidate] = {}

    for rank, (i, raw) in enumerate(bm25_results, start=1):
        c = by_idx.setdefault(
            i,
            Candidate(
                faq=faqs[i],
                bm25_score=0.0,
                vector_score=0.0,
                rrf_score=0.0,
            ),
        )
        c.bm25_score = raw
        c.rrf_score += 1.0 / (rrf_k + rank)

    for rank, (i, raw) in enumerate(vector_results, start=1):
        c = by_idx.setdefault(
            i,
            Candidate(
                faq=faqs[i],
                bm25_score=0.0,
                vector_score=0.0,
                rrf_score=0.0,
            ),
        )
        c.vector_score = raw
        c.rrf_score += 1.0 / (rrf_k + rank)

    return sorted(by_idx.values(), key=lambda x: x.rrf_score, reverse=True)


def hybrid_search(
    faqs: list[FAQ],
    query: str,
    top_n: int = 20,
    rrf_k: int = 60,
) -> list[Candidate]:
    """主入口：双路召回 + RRF 融合。

    Args:
        faqs:  完整 FAQ 列表
        query: 已清洗或未清洗的 query（内部会再 clean + tokenize）
        top_n: 每路召回的条数（融合后也最多 top_n）
        rrf_k: RRF 公式 k 参数
    """
    if not faqs or not query.strip():
        return []
    cleaned = clean(query)
    if not cleaned:
        return []
    idx = build_index(faqs)
    bm25_res = _bm25_search(idx, cleaned, top_n=top_n)
    vector_res = _vector_search(idx, cleaned, top_n=top_n)
    return _rrf_fuse(bm25_res, vector_res, faqs=idx.faqs, rrf_k=rrf_k)


__all__ = ["Candidate", "FAQIndex", "build_index", "hybrid_search"]