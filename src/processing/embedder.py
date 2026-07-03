"""BM25 嵌入器。

本项目是 MCP skills，本身不跑任何 LLM / 向量模型，
因此只保留 BM25（rank_bm25 + jieba，零模型、纯 Python、CPU 友好）。

协议（向后兼容）：
- fit(corpus)           —— 喂语料，建 BM25 索引
- embed(corpus)         —— 返回每个 doc 的 token-idf 加权向量（稀疏）
- embed_query(q)        —— 返回 query 的 token-idf 加权向量
- score(query)          —— 返回 query 对每个 doc 的 BM25 分（实际检索用这个）
- save / load           —— 持久化
"""
from __future__ import annotations

import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from rank_bm25 import BM25Okapi

from src.processing.tokenizer import tokenize


@dataclass
class BM25Embedder:
    """BM25 实现。

    训练期：fit() 后内部持有 BM25Okapi 与词表→idf 映射。
    检索期：score(query) 拿每个 doc 的 BM25 分。
    """

    mode: str = "bm25"

    def __post_init__(self) -> None:
        self._bm25: BM25Okapi | None = None
        self._vocab_idf: dict[str, float] = {}
        self._corpus_tokens: list[list[str]] = []

    def fit(self, corpus: list[str]) -> None:
        self._corpus_tokens = [tokenize(doc) for doc in corpus]
        if not self._corpus_tokens:
            self._bm25 = None
            return
        self._bm25 = BM25Okapi(self._corpus_tokens)
        # 重建词表 → idf 映射（rank_bm25 内部按出现顺序维护）
        seen_terms: list[str] = []
        for doc in self._corpus_tokens:
            for tok in doc:
                if tok not in seen_terms:
                    seen_terms.append(tok)
        idf_arr = self._bm25.idf
        self._vocab_idf = {
            term: float(idf_arr[i]) for i, term in enumerate(seen_terms)
        }

    def embed(self, corpus: Iterable[str]) -> list[list[float]]:
        """对每个 doc 返回 token-idf 加权向量（长度 = token 数）。"""
        if self._vocab_idf is None:
            raise RuntimeError("请先调用 fit()")
        out: list[list[float]] = []
        for doc in corpus:
            toks = tokenize(doc)
            out.append([self._vocab_idf.get(t, 0.0) for t in toks])
        return out

    def embed_query(self, query: str) -> list[float]:
        if self._vocab_idf is None:
            raise RuntimeError("请先调用 fit()")
        return [self._vocab_idf.get(t, 0.0) for t in tokenize(query)]

    def score(self, query: str) -> list[float]:
        """对当前已 fit 的 corpus 计算每个 doc 与 query 的 BM25 分。"""
        if self._bm25 is None:
            raise RuntimeError("请先调用 fit()")
        return list(self._bm25.get_scores(tokenize(query)))

    # ---- 持久化 ----
    def save(self, path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump(
                {
                    "mode": self.mode,
                    "vocab_idf": self._vocab_idf,
                    "corpus_tokens": self._corpus_tokens,
                },
                f,
            )

    def load(self, path) -> None:
        path = Path(path)
        with open(path, "rb") as f:
            blob = pickle.load(f)
        self.mode = blob.get("mode", "bm25")
        self._vocab_idf = blob.get("vocab_idf", {})
        self._corpus_tokens = blob.get("corpus_tokens", [])
        self._bm25 = BM25Okapi(self._corpus_tokens) if self._corpus_tokens else None


__all__ = ["BM25Embedder"]