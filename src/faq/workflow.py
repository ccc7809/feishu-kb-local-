"""FAQ 端到端 workflow。

编排：
1. 文本清洗 + 分词（cleaner）
2. 4 大类意图分类（classifier）
3. BM25 + TF-IDF 双层混合检索（hybrid_search）
4. 重排取 Top 3（reranker）
5. 绑定 FAQ 溯源编号
6. 构造结构化输出 + 给上层 Agent 的 system_prompt_hint
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from loguru import logger

from src.faq.classifier import classify
from src.faq.cleaner import preprocess
from src.faq.hybrid_search import Candidate, FAQIndex, build_index, hybrid_search
from src.faq.importer import load_faqs_from_csv, load_faqs_from_json
from src.faq.reranker import rerank
from src.faq.schema import FAQ, FAQHit, FAQSearchResponse


@dataclass
class FAQEngine:
    """FAQ 检索引擎。

    用法：
        engine = FAQEngine.from_json('data/faqs/seed_faqs.json')
        resp = engine.search('空调突然不制冷了')
        for hit in resp.final_top3:
            print(hit.question, hit.answer)
    """

    faqs: list[FAQ]
    index: Optional[FAQIndex] = None  # 懒构建
    last_index_built: int = 0  # 用于 invalidate
    _top_n: int = 20

    @classmethod
    def from_json(cls, path: str | Path, top_n: int = 20) -> "FAQEngine":
        faqs = load_faqs_from_json(path)
        return cls(faqs=faqs, _top_n=top_n)

    @classmethod
    def from_csv(
        cls,
        path: str | Path,
        id_prefix: str = "FAQ",
        start_id: int = 1,
        top_n: int = 20,
    ) -> "FAQEngine":
        faqs = load_faqs_from_csv(
            path, id_prefix=id_prefix, start_id=start_id
        )
        return cls(faqs=faqs, _top_n=top_n)

    def _ensure_index(self) -> FAQIndex:
        if self.index is None or self.last_index_built != len(self.faqs):
            self.index = build_index(self.faqs)
            self.last_index_built = len(self.faqs)
        return self.index

    def search(
        self,
        query: str,
        top_k: int = 3,
        return_candidates: bool = False,
    ) -> FAQSearchResponse:
        """主入口：执行完整工作流，返回结构化响应。

        Args:
            query: 用户原句（未清洗）
            top_k: 返回条数（默认 3）
            return_candidates: 是否把融合后的全量候选也放进响应
        """
        # 1) 清洗 + 分词
        cleaned, tokens = preprocess(query)

        # 2) 意图分类（在 cleaned 上做）
        intent = classify(query)

        # 3) 混合检索
        candidates: list[Candidate] = hybrid_search(
            self.faqs, cleaned, top_n=self._top_n
        )

        # 4) 重排取 Top K
        top_hits = rerank(candidates, intent=intent, top_k=top_k)

        # 5) 构造 system_prompt_hint 喂给上层 Agent
        hint = self._build_system_prompt_hint(query, intent, top_hits)

        # 6) 可选：返回全量候选（便于上层 Agent 看完整召回池）
        cand_hits: list[FAQHit] = []
        if return_candidates:
            for rank, c in enumerate(candidates, start=1):
                cand_hits.append(
                    FAQHit(
                        rank=rank,
                        faq_id=c.faq.id,
                        category=c.faq.category,
                        question=c.faq.question,
                        answer=c.faq.answer,
                        source_url=c.faq.source_url,
                        bm25_score=round(c.bm25_score, 4),
                        vector_score=round(c.vector_score, 4),
                        rrf_score=round(c.rrf_score, 4),
                        final_score=round(c.rrf_score, 4),
                    )
                )

        return FAQSearchResponse(
            query=query,
            cleaned_query=cleaned,
            tokens=tokens,
            intent=intent,
            candidates=cand_hits,
            final_top3=top_hits,
            system_prompt_hint=hint,
        )

    def _build_system_prompt_hint(
        self,
        query: str,
        intent,
        top_hits: list[FAQHit],
    ) -> str:
        """生成给上层 Agent 的回复指引。

        上层 Agent 拿到这个 hint 后，按其格式生成带来源标注的飞书回复。
        """
        if not top_hits:
            return (
                "未召回任何 FAQ。请礼貌告知用户当前问题暂无标准答案，"
                "并引导转人工客服。"
            )
        cat = intent.category
        lines = [
            f"用户问题：{query}",
            f"系统分类：{cat}（置信度 {intent.confidence}，命中关键词：{intent.matched_keywords or '无'}）",
            f"系统已检索 {len(top_hits)} 条相关 FAQ，请你：",
            "  1) 用自然语言整合 Top 3 的答案，**优先用第 1 条**，按需补充第 2、3 条；",
            "  2) 不要逐字复读 FAQ；",
            "  3) 在回复**末尾**附上溯源标注，格式：『来源：{FAQ 编号} · {飞书链接}』，多条用逗号分隔；",
            "  4) 如果第 1 条相关度（final_score）低于 0.01 或问题完全无关，请礼貌回复『该问题暂无标准答案』，并附上人工客服入口；",
            "  5) 回复要像飞书同事的语气，专业、简洁、有人情味。",
            "",
            "Top 3 命中：",
        ]
        for h in top_hits:
            lines.append(
                f"  [{h.rank}] (id={h.faq_id}, category={h.category}, score={h.final_score})"
            )
            lines.append(f"      Q: {h.question}")
            lines.append(f"      A: {h.answer}")
            lines.append(f"      src: {h.source_url}")
        return "\n".join(lines)

    # ------- 其他便利方法 -------

    def list_by_category(self, category: Optional[str] = None) -> list[FAQ]:
        if category is None:
            return list(self.faqs)
        return [f for f in self.faqs if f.category == category]

    def categories_summary(self) -> dict[str, int]:
        from collections import Counter

        return dict(Counter(f.category for f in self.faqs))


__all__ = ["FAQEngine"]