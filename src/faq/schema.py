"""FAQ 数据模型与 4 大营销意图分类定义。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterable


# 4 大营销意图分类（数据驱动：从源 CSV 的 6 子分类聚合而来）
#
# 原始子分类：充电补能 / 故障说明 / 用车指导 / 产品咨询 / 售后服务 / 智能驾驶
# 聚合后 4 类：见 src/faq/importer.py:SUBCATEGORY_TO_INTENT
MARKETING_INTENTS: tuple[str, ...] = (
    "产品咨询",     # specs / features / 智驾
    "故障排查",     # 异常 / 故障
    "充电补能",     # 充电 / 续航 / 补能
    "用车指导",     # 怎么用 / 维护 / 售后
)


@dataclass
class FAQ:
    """一条 FAQ。

    id          业务侧唯一编号（FAQ-001）
    category    4 大类营销意图之一
    question    问题
    answer      答案
    source_url  飞书原文链接（用于上层 Agent 标注来源）
    """

    id: str
    category: str
    question: str
    answer: str
    source_url: str = ""
    # 内部字段
    tokens: list[str] = field(default_factory=list)
    combined_text: str = ""  # 用于索引的 question + answer 拼接

    def to_dict(self) -> dict:
        d = asdict(self)
        # tokens / combined_text 不需要序列化到 JSON 给上层 Agent
        d.pop("tokens", None)
        d.pop("combined_text", None)
        return d


@dataclass
class IntentPrediction:
    """意图分类结果。"""

    category: str               # 4 大类之一
    confidence: float           # 0~1
    matched_keywords: list[str] # 命中关键词


@dataclass
class FAQHit:
    """单个 FAQ 命中。"""

    rank: int
    faq_id: str
    category: str
    question: str
    answer: str
    source_url: str
    bm25_score: float
    vector_score: float
    rrf_score: float
    final_score: float


@dataclass
class FAQSearchResponse:
    """结构化素材输出（给上层 Agent）。"""

    query: str
    cleaned_query: str
    tokens: list[str]
    intent: IntentPrediction
    candidates: list[FAQHit] = field(default_factory=list)  # 融合后的全量候选
    final_top3: list[FAQHit] = field(default_factory=list)  # 重排后的 Top 3
    system_prompt_hint: str = ""  # 给上层 Agent 的回复指引

    def to_dict(self) -> dict:
        d = asdict(self)
        d["candidates"] = [asdict(h) for h in self.candidates]
        d["final_top3"] = [asdict(h) for h in self.final_top3]
        d["intent"] = asdict(self.intent)
        return d


def validate_faqs(faqs: Iterable[FAQ]) -> list[str]:
    """返回校验错误信息列表（空 = 通过）。"""
    errs: list[str] = []
    faqs_list = list(faqs)
    if not faqs_list:
        errs.append("FAQ 列表为空")
    seen_ids: set[str] = set()
    for f in faqs_list:
        if f.id in seen_ids:
            errs.append(f"重复 id: {f.id}")
        seen_ids.add(f.id)
        if f.category not in MARKETING_INTENTS:
            errs.append(f"{f.id}: 未知 category '{f.category}'，应为 {MARKETING_INTENTS}")
        if not f.question.strip():
            errs.append(f"{f.id}: question 为空")
        if not f.answer.strip():
            errs.append(f"{f.id}: answer 为空")
    return errs


__all__ = [
    "FAQ",
    "IntentPrediction",
    "FAQHit",
    "FAQSearchResponse",
    "MARKETING_INTENTS",
    "validate_faqs",
]