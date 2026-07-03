"""BM25 索引。

只保留 BM25 后端（项目无 LLM 依赖）。
- build(chunks)   把所有 chunk 喂给 BM25Okapi
- search(query)   返回 Top-K Hit
- save / load     持久化（pickle）
"""
from __future__ import annotations

import pickle
from dataclasses import dataclass
from pathlib import Path

from rank_bm25 import BM25Okapi

from src.processing.chunker import Chunk
from src.processing.tokenizer import tokenize


@dataclass
class Hit:
    chunk: Chunk
    score: float


class BM25Index:
    mode: str = "bm25"

    def __init__(self) -> None:
        self._bm25: BM25Okapi | None = None
        self._chunks: list[Chunk] = []
        self._corpus_tokens: list[list[str]] = []

    def build(self, chunks: list[Chunk]) -> None:
        self._chunks = list(chunks)
        self._corpus_tokens = [tokenize(c.text) for c in chunks]
        if not self._corpus_tokens:
            self._bm25 = None
            return
        self._bm25 = BM25Okapi(self._corpus_tokens)

    def search(self, query: str, top_k: int = 5) -> list[Hit]:
        if self._bm25 is None or not self._chunks:
            return []
        scores = self._bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [
            Hit(chunk=self._chunks[i], score=float(scores[i]))
            for i in order[: max(top_k, 0)]
        ]

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump(
                {
                    "mode": self.mode,
                    "chunks": self._chunks,
                    "corpus_tokens": self._corpus_tokens,
                },
                f,
            )

    def load(self, path: Path) -> None:
        path = Path(path)
        with open(path, "rb") as f:
            blob = pickle.load(f)
        self.mode = blob.get("mode", "bm25")
        self._chunks = blob["chunks"]
        self._corpus_tokens = blob["corpus_tokens"]
        self._bm25 = BM25Okapi(self._corpus_tokens) if self._corpus_tokens else None


__all__ = ["BM25Index", "Hit"]