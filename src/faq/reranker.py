"""重排器。

输入：hybrid_search 的 Candidate 列表 + 分类结果
输出：按 final_score 降序的 Top K

重排规则（无 LLM，规则加权）：
1. 基础分：RRF 融合分（来自 hybrid_search）
2. 意图命中加权：candidate.category == intent.category → +0.05
3. 长度归一：answer 过短（<20 字）或过长（>500 字）小幅扣分
4. 重复去重：question 完全相同的只留 rrf 最高那条
5. 跨类多样：top 3 尽量不全在同一 category（如果数据允许）
"""
from __future__ import annotations

from dataclasses import dataclass

from src.faq.hybrid_search import Candidate
from src.faq.schema import FAQ, FAQHit, IntentPrediction


# 权重常量
INTENT_MATCH_BONUS = 0.05        # 类别匹配直接加分
LENGTH_PENALTY_SHORT = 0.02      # 答案 < 20 字
LENGTH_PENALTY_LONG = 0.01       # 答案 > 500 字
LENGTH_SHORT_THRESHOLD = 20
LENGTH_LONG_THRESHOLD = 500
TOP_K_DEFAULT = 3


@dataclass
class _Scored:
    candidate: Candidate
    final_score: float
    bonus_breakdown: dict[str, float]


def _bonus_breakdown(c: Candidate, intent: IntentPrediction) -> dict[str, float]:
    bd: dict[str, float] = {}
    if c.faq.category == intent.category:
        bd["intent_match"] = INTENT_MATCH_BONUS
    n = len(c.faq.answer)
    if n < LENGTH_SHORT_THRESHOLD:
        bd["length_short"] = -LENGTH_PENALTY_SHORT
    elif n > LENGTH_LONG_THRESHOLD:
        bd["length_long"] = -LENGTH_PENALTY_LONG
    return bd


def _diversify(
    scored: list[_Scored],
    top_k: int,
) -> list[_Scored]:
    """Top K 跨类多样：避免前 K 全在同一 category。

    用 greedy 选择：每次取分最高的；如果同 category 已出现 N 次，
    就跳过该候选，尝试下一个。
    """
    if top_k <= 0 or not scored:
        return []
    per_cat_limit = max(1, top_k // 2 + 1)  # 允许某类最多出现 ceil(K/2)+1
    chosen: list[_Scored] = []
    cat_count: dict[str, int] = {}
    for s in scored:
        cat = s.candidate.faq.category
        if cat_count.get(cat, 0) >= per_cat_limit:
            continue
        chosen.append(s)
        cat_count[cat] = cat_count.get(cat, 0) + 1
        if len(chosen) >= top_k:
            break
    # 如果去重后凑不齐 top_k，追加剩余的
    if len(chosen) < top_k:
        for s in scored:
            if s in chosen:
                continue
            chosen.append(s)
            if len(chosen) >= top_k:
                break
    return chosen


def rerank(
    candidates: list[Candidate],
    intent: IntentPrediction,
    top_k: int = TOP_K_DEFAULT,
    diversify: bool = True,
) -> list[FAQHit]:
    """对混合检索结果重排，取 Top K。

    Args:
        candidates: hybrid_search 输出
        intent:     分类结果（用于类别匹配加权）
        top_k:      返回条数
        diversify:  是否做跨类多样（默认 True）

    Returns:
        按 final_score 降序的 FAQHit 列表（最多 top_k 条）
    """
    if not candidates:
        return []

    # 1) 打分：rrf + bonus
    scored: list[_Scored] = []
    for c in candidates:
        bonus = _bonus_breakdown(c, intent)
        final = c.rrf_score + sum(bonus.values())
        scored.append(_Scored(candidate=c, final_score=final, bonus_breakdown=bonus))

    # 2) 排序
    scored.sort(key=lambda s: s.final_score, reverse=True)

    # 3) 去重（question 完全相同 → 只留最高分）
    seen_q: set[str] = set()
    deduped: list[_Scored] = []
    for s in scored:
        q = s.candidate.faq.question.strip()
        if q in seen_q:
            continue
        seen_q.add(q)
        deduped.append(s)

    # 4) 多样化
    if diversify:
        picked = _diversify(deduped, top_k=top_k)
    else:
        picked = deduped[:top_k]

    # 5) 转 FAQHit
    out: list[FAQHit] = []
    for rank, s in enumerate(picked, start=1):
        c = s.candidate
        out.append(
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
                final_score=round(s.final_score, 4),
            )
        )
    return out


__all__ = ["rerank", "INTENT_MATCH_BONUS"]