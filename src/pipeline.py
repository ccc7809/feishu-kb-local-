"""流水线编排：把拉取 / 处理 / 索引 / 检索串成一个 Pipeline。

当前为骨架：
- sync_documents : 占位（依赖 KnowledgeBaseClient 真实接口）
- build_index    : 已经能跑（纯本地，从 data/chunks 读 chunk 建 BM25 索引）
- search         : 已经能跑（基于已建好的 BM25 索引）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from loguru import logger

from config import settings
from src.feishu.knowledge import KnowledgeBaseClient
from src.processing.chunker import Chunk, chunk_text
from src.storage.local_store import LocalStore
from src.storage.vector_index import BM25Index


@dataclass
class SearchResult:
    chunk: Chunk
    score: float
    doc_title: str = ""
    doc_url: str | None = None


class Pipeline:
    """端到端编排（被 MCP tools 间接调用）。

    用法：
        pipe = Pipeline()
        pipe.sync_documents(space_id="...")   # 拉飞书 -> 落盘
        pipe.build_index()                     # 从 chunks 重建 BM25 索引
        results = pipe.search("怎么配置权限")  # 检索
    """

    def __init__(
        self,
        store: Optional[LocalStore] = None,
        kb: Optional[KnowledgeBaseClient] = None,
        index: Optional[BM25Index] = None,
    ) -> None:
        self.store = store or LocalStore(
            raw_dir=settings.paths.raw_dir,
            chunks_dir=settings.paths.chunks_dir,
            index_dir=settings.paths.index_dir,
        )
        # KB client 按需懒构造：未配凭证 / 不联网场景下不应抛错
        self._kb: Optional[KnowledgeBaseClient] = kb
        self.index = index or BM25Index()

    @property
    def kb(self) -> KnowledgeBaseClient:
        if self._kb is None:
            self._kb = KnowledgeBaseClient()
        return self._kb

    # ---------------------- 拉取 ----------------------
    def sync_documents(self, space_id: Optional[str] = None) -> int:
        """把飞书知识库里所有文档拉到本地 raw/。

        TODO 下一步：
            space_id = space_id or settings.feishu.space_id
            for doc in self.kb.iter_all_documents(space_id):
                self.store.save_raw(asdict(doc))
                chunks = chunk_text(doc.doc_id, doc.raw_text, ...)
                self.store.save_chunks(doc.doc_id, chunks)
                self.store.upsert_manifest(doc.doc_id, {...})
        """
        logger.warning("sync_documents 尚未实现 — 等 KnowledgeBaseClient 接口填实")
        return 0

    # ---------------------- 建索引 ----------------------
    def build_index(self) -> int:
        """从 `data/chunks/` 重建索引并落盘到 `data/index/<mode>.pkl`。"""
        logger.info("从 data/chunks 读 chunk ...")
        chunks = self.store.load_all_chunks()
        if not chunks:
            logger.warning("没有 chunk；请先 sync_documents()")
            return 0
        logger.info(f"开始 build 索引，共 {len(chunks)} chunks")
        self.index.build(chunks)
        out_path = settings.paths.index_dir / f"{self.index.mode}.pkl"
        self.index.save(out_path)
        logger.info(f"索引已保存: {out_path}")
        return len(chunks)

    def load_index(self) -> None:
        """从磁盘恢复索引。"""
        path = settings.paths.index_dir / f"{self.index.mode}.pkl"
        if not path.exists():
            raise FileNotFoundError(f"索引不存在: {path}，请先 build_index()")
        self.index.load(path)
        logger.info(f"索引已加载: {path}")

    # ---------------------- 检索 ----------------------
    def search(self, query: str, top_k: int = 5) -> list[SearchResult]:
        """基于内存中或磁盘上的索引做检索。"""
        try:
            self.load_index()
        except FileNotFoundError:
            logger.error("索引不存在，请先 feishu-sync + feishu-index")
            return []
        hits = self.index.search(query, top_k=top_k)
        results: list[SearchResult] = []
        for hit in hits:
            raw = self.store.load_raw(hit.chunk.doc_id) or {}
            results.append(
                SearchResult(
                    chunk=hit.chunk,
                    score=hit.score,
                    doc_title=raw.get("title", ""),
                    doc_url=raw.get("url"),
                )
            )
        return results


__all__ = ["Pipeline", "SearchResult"]