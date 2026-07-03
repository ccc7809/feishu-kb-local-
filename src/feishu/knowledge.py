"""飞书知识库 / Wiki 专用操作。

目标接口（下一步会逐个填实现）：
- list_spaces()               列出可访问的知识空间
- list_nodes(space_id)        列空间下的文档节点
- get_node_detail(token)      拉单篇文档元数据
- get_doc_raw_content(token)  拉 Docx 原始纯文本
- get_wiki_node(node_token)   拉 Wiki 节点信息
- iter_all_documents()        全量遍历（懒迭代器）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional

from src.feishu.client import FeishuClient


@dataclass
class KnowledgeSpace:
    space_id: str
    name: str
    description: str = ""


@dataclass
class KnowledgeNode:
    node_token: str
    obj_token: str
    obj_type: str  # doc / docx / sheet / bitable ...
    title: str
    space_id: str


@dataclass
class KnowledgeDocument:
    """同步下来的单篇文档的统一结构。"""

    doc_id: str         # 内部唯一 id（用 obj_token 或 node_token）
    title: str
    obj_type: str
    raw_text: str       # 已转纯文本
    url: Optional[str] = None
    updated_at: Optional[str] = None
    space_id: Optional[str] = None


class KnowledgeBaseClient:
    """知识库门面。聚合 Wiki + Docx + Docx V2 三套 API。"""

    def __init__(self, client: Optional[FeishuClient] = None) -> None:
        self._c = client or FeishuClient()

    # ---- 空间 ----
    def list_spaces(self) -> list[KnowledgeSpace]:
        """TODO: 调 /wiki/v2/spaces，解析 items 列表。"""
        raise NotImplementedError("下一步实现")

    # ---- 节点 / 文档 ----
    def list_nodes(self, space_id: str) -> list[KnowledgeNode]:
        """TODO: 调 /wiki/v2/spaces/{space_id}/nodes（注意分页 page_token）。"""
        raise NotImplementedError("下一步实现")

    def get_node(self, token: str) -> KnowledgeNode:
        """TODO: 调 /wiki/v2/spaces/get_node，参数 token=node_token。"""
        raise NotImplementedError("下一步实现")

    def get_doc_raw_content(self, doc_token: str, obj_type: str = "docx") -> str:
        """TODO: 调 /docx/v1/documents/{doc_token}/raw_content 取纯文本。"""
        raise NotImplementedError("下一步实现")

    # ---- 便利方法 ----
    def iter_all_documents(self, space_id: Optional[str] = None) -> Iterator[KnowledgeDocument]:
        """全量遍历某空间下所有文档（懒迭代）。

        TODO 下一步：
            for node in self.list_nodes(space_id):
                text = self.get_doc_raw_content(node.obj_token, node.obj_type)
                yield KnowledgeDocument(...)
        """
        raise NotImplementedError("下一步实现")


__all__ = [
    "KnowledgeBaseClient",
    "KnowledgeSpace",
    "KnowledgeNode",
    "KnowledgeDocument",
]