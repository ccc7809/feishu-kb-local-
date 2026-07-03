"""feishu-kb-local MCP server。

由上层 Agent（openclaw）通过 stdio MCP 协议调用。

暴露的 tools（**纯确定性 + 无 LLM**，所有推理由 openclaw 完成）：

通用 KB（飞书知识库 / 文档）：
  - feishu_list_spaces()              列出可访问的知识空间
  - feishu_list_documents(space_id)   列出空间下文档节点
  - feishu_pull_document(node_token)  拉取单篇文档纯文本
  - feishu_sync(space_id, reindex)    把飞书 KB 同步到本地 + 可选重建索引
  - feishu_rebuild_index()            从 chunks 重建 BM25 索引
  - feishu_search(query, top_k)       本地检索

FAQ 工作流（200 道车企出海营销 FAQ）：
  - feishu_faq_load(path, source)     加载 FAQ 数据（json 或 csv）
  - feishu_faq_search(query, top_k)   FAQ 主流程：清洗+分词+4类分类+BM25+TF-IDF 双路召回+重排+Top 3
  - feishu_faq_list(category)         按分类浏览 FAQ 列表

启动方式：
    python mcp_server.py
    # 或装包后
    feishu-mcp
"""
from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from loguru import logger

from config import setup_logging, settings
from src.feishu.knowledge import KnowledgeBaseClient
from src.faq.workflow import FAQEngine
from src.pipeline import Pipeline
from src.storage.local_store import LocalStore

# MCP SDK：FastMCP 走 stdio
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("feishu-kb-local")


# ---------------------- 内部辅助 ----------------------


def _pipeline() -> Pipeline:
    """每次工具调用都拿一个新 Pipeline（轻量，KB client 懒构造）。"""
    return Pipeline()


def _kb() -> KnowledgeBaseClient:
    """直接拿 KB client（不查本地）。"""
    return KnowledgeBaseClient()


def _err(msg: str) -> dict:
    """统一错误结构，方便上层 Agent 解析。"""
    return {"error": True, "message": msg}


# ---------------------- FAQ 引擎状态 ----------------------
# FAQEngine 不是无状态对象（持有 faqs + 懒构建索引）。
# 在 MCP server 进程内保持单例，多次 faq_search 复用同一份索引。

_engine: Optional[FAQEngine] = None
_engine_path: Optional[str] = None


def _get_engine(path: str) -> FAQEngine:
    """获取或重新加载 FAQ 引擎。"""
    global _engine, _engine_path
    if _engine is None or _engine_path != path:
        p = Path(path)
        if not p.is_absolute():
            # 相对项目根
            p = Path(__file__).resolve().parent / path
        if not p.exists():
            raise FileNotFoundError(f"FAQ 数据文件不存在: {p}")
        logger.info(f"加载 FAQ 引擎: {p}")
        _engine = FAQEngine.from_json(p)
        _engine_path = str(p)
    return _engine


# ---------------------- Tools：通用 KB ----------------------


@mcp.tool()
def feishu_list_spaces() -> list[dict]:
    """列出当前应用可访问的飞书知识空间。

    Returns:
        [{"space_id": "...", "name": "...", "description": "..."}, ...]
    """
    try:
        return [asdict(s) for s in _kb().list_spaces()]
    except Exception as e:
        logger.exception("feishu_list_spaces failed")
        return [_err(str(e))]


@mcp.tool()
def feishu_list_documents(space_id: str) -> list[dict]:
    """列出指定知识空间下的文档节点（Wiki 树）。

    Args:
        space_id: 飞书知识空间 ID。

    Returns:
        [{"node_token": "...", "obj_token": "...", "obj_type": "docx",
          "title": "...", "space_id": "..."}, ...]
    """
    try:
        nodes = _kb().list_nodes(space_id)
        return [asdict(n) for n in nodes]
    except Exception as e:
        logger.exception("feishu_list_documents failed")
        return [_err(str(e))]


@mcp.tool()
def feishu_pull_document(node_token: str) -> dict:
    """拉取单篇文档的标题 + 纯文本内容。

    Args:
        node_token: Wiki 节点 token（来自 feishu_list_documents 的 node_token）。

    Returns:
        {"node_token": "...", "title": "...", "obj_type": "...",
         "raw_text": "...", "url": "...", "updated_at": "..."}
    """
    try:
        node = _kb().get_node(node_token)
        text = _kb().get_doc_raw_content(node.obj_token, node.obj_type)
        return {
            "node_token": node.node_token,
            "obj_token": node.obj_token,
            "obj_type": node.obj_type,
            "title": node.title,
            "space_id": node.space_id,
            "raw_text": text,
        }
    except Exception as e:
        logger.exception("feishu_pull_document failed")
        return _err(str(e))


@mcp.tool()
def feishu_sync(space_id: Optional[str] = None, reindex: bool = True) -> dict:
    """把飞书知识库同步到本地（拉原文 + 切块），可选重建 BM25 索引。

    Args:
        space_id: 限定同步到哪个空间；空则用 .env 里的 FEISHU_SPACE_ID。
        reindex: 同步后是否立即重建索引。

    Returns:
        {"synced_count": int, "indexed_count": int, "index_path": "..."}
    """
    try:
        pipe = _pipeline()
        target = space_id or settings.feishu.space_id or None
        n = pipe.sync_documents(space_id=target)
        idx_n = 0
        idx_path = None
        if reindex or n > 0:
            idx_n = pipe.build_index()
            idx_path = str(settings.paths.index_dir / "bm25.pkl")
        return {
            "synced_count": n,
            "indexed_count": idx_n,
            "index_path": idx_path,
        }
    except Exception as e:
        logger.exception("feishu_sync failed")
        return _err(str(e))


@mcp.tool()
def feishu_rebuild_index() -> dict:
    """从 data/chunks/ 重建本地 BM25 索引并落盘。

    Returns:
        {"indexed_count": int, "index_path": "..."}
    """
    try:
        pipe = _pipeline()
        n = pipe.build_index()
        return {
            "indexed_count": n,
            "index_path": str(settings.paths.index_dir / "bm25.pkl"),
        }
    except Exception as e:
        logger.exception("feishu_rebuild_index failed")
        return _err(str(e))


@mcp.tool()
def feishu_search(query: str, top_k: int = 5) -> list[dict]:
    """在本地 BM25 索引上做检索。

    Args:
        query: 查询语句（中文按 jieba 切词 + BM25 打分）。
        top_k: 返回条数。

    Returns:
        [{"score": float, "chunk_id": "...", "doc_id": "...",
          "doc_title": "...", "doc_url": "...", "preview": "..."}, ...]
    """
    try:
        pipe = _pipeline()
        top_k = max(1, min(int(top_k), 50))
        results = pipe.search(query, top_k=top_k)
        return [
            {
                "score": r.score,
                "chunk_id": r.chunk.chunk_id,
                "doc_id": r.chunk.doc_id,
                "doc_title": r.doc_title,
                "doc_url": r.doc_url,
                "preview": r.chunk.short_preview(160),
                "char_start": r.chunk.char_start,
                "char_end": r.chunk.char_end,
            }
            for r in results
        ]
    except Exception as e:
        logger.exception("feishu_search failed")
        return [_err(str(e))]


# ---------------------- Tools：FAQ 工作流 ----------------------


@mcp.tool()
def feishu_faq_load(
    path: str = "./data/faqs/seed_faqs.json",
    source: str = "json",
) -> dict:
    """加载 FAQ 数据到内存（懒构建 BM25+TF-IDF 索引）。

    Args:
        path:   FAQ 文件路径。相对路径以项目根为基准。
        source: 'json'（已抽取好的 JSON）或 'csv'（原始 CSV）。
                CSV 模式会用 GB18030 解析，自动按 6 子分类 → 4 营销意图映射。

    Returns:
        {"loaded_count": int, "categories": {cat: count, ...}, "path": "..."}
    """
    try:
        global _engine, _engine_path
        p = Path(path)
        if not p.is_absolute():
            p = Path(__file__).resolve().parent / path
        if not p.exists():
            return _err(f"文件不存在: {p}")
        if source == "csv":
            _engine = FAQEngine.from_csv(p)
        else:
            _engine = FAQEngine.from_json(p)
        _engine_path = str(p)
        return {
            "loaded_count": len(_engine.faqs),
            "categories": _engine.categories_summary(),
            "path": _engine_path,
        }
    except Exception as e:
        logger.exception("feishu_faq_load failed")
        return _err(str(e))


@mcp.tool()
def feishu_faq_search(query: str, top_k: int = 3, include_candidates: bool = False) -> dict:
    """FAQ 端到端工作流。

    流程：清洗 → 分词 → 4 大类意图分类 → BM25+TF-IDF 双路召回 → RRF 融合
        → 类别命中加权 + 跨类多样 + 去重重排 → Top K → 绑定 FAQ 溯源编号

    Args:
        query: 用户原句（未清洗也可以，内部会 clean）。
        top_k: 返回条数（默认 3）。
        include_candidates: 是否把融合后的全量候选也放进响应（用于上层 Agent 调试）。

    Returns:
        {
            "query": "...", "cleaned_query": "...", "tokens": [...],
            "intent": {"category": "...", "confidence": 0.95, "matched_keywords": [...]},
            "candidates": [...] or null,
            "final_top3": [
                {"rank": 1, "faq_id": "FAQ-001", "category": "...",
                 "question": "...", "answer": "...",
                 "bm25_score": ..., "vector_score": ..., "rrf_score": ..., "final_score": ...,
                 "source_url": "..."},
                ...
            ],
            "system_prompt_hint": "..."   # 给上层 Agent 的回复模板指引
        }

    注意：调用前请先用 feishu_faq_load 加载数据；未加载时返回错误。
    """
    try:
        if _engine is None:
            # 尝试默认路径
            default = Path(__file__).resolve().parent / "data" / "faqs" / "seed_faqs.json"
            if default.exists():
                _get_engine(str(default))
            else:
                return _err("FAQ 引擎未初始化，请先调用 feishu_faq_load")
        top_k = max(1, min(int(top_k), 20))
        resp = _engine.search(query, top_k=top_k, return_candidates=include_candidates)
        return resp.to_dict()
    except Exception as e:
        logger.exception("feishu_faq_search failed")
        return _err(str(e))


@mcp.tool()
def feishu_faq_list(category: Optional[str] = None, limit: int = 100) -> list[dict]:
    """浏览 FAQ 列表（按 category 过滤）。

    Args:
        category: 4 大类之一（产品咨询/故障排查/充电补能/用车指导）。None = 全部。
        limit:   最多返回条数。

    Returns:
        [{"id": "FAQ-001", "category": "...", "question": "...", "answer": "...",
          "source_url": "..."}, ...]
    """
    try:
        if _engine is None:
            default = Path(__file__).resolve().parent / "data" / "faqs" / "seed_faqs.json"
            if default.exists():
                _get_engine(str(default))
            else:
                return [_err("FAQ 引擎未初始化，请先调用 feishu_faq_load")]
        limit = max(1, min(int(limit), 1000))
        faqs = _engine.list_by_category(category)[:limit]
        return [f.to_dict() for f in faqs]
    except Exception as e:
        logger.exception("feishu_faq_list failed")
        return [_err(str(e))]


# ---------------------- 入口 ----------------------


def main() -> int:
    """stdio MCP 入口。

    通过 stdio 与上层 Agent 通信；本地日志写到 settings.paths.log_dir/app.log。
    控制台日志走 stderr（避免污染 stdout 上的 JSON-RPC 协议）。
    """
    setup_logging(use_stderr=True)
    logger.info("feishu-kb-local MCP server starting (stdio)")
    try:
        mcp.run()  # 默认 stdio 传输
    except KeyboardInterrupt:
        logger.info("feishu-kb-local MCP server stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())