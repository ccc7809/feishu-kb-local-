"""从原始 CSV 导入 FAQ。

源文件结构（GB18030 编码）：
    列0 大类（车型大类，比如"问题宝骏新能源问题"）
    列1 标准问题
    列2 标准答案
    列3 关键词提取（多个关键词用顿号/逗号分隔）
    列5 分类（5 个细分类之一：故障类/指示灯说明/用车指导/产品咨询/综合类/智能驾驶）

5 子分类 → 4 营销意图的映射见 SUBCATEGORY_TO_INTENT。
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from src.faq.schema import FAQ, MARKETING_INTENTS, validate_faqs


# 6 子分类 → 4 营销意图的硬编码映射（数据驱动）
#
# 源 CSV 实际子分类：充电补能 / 故障说明 / 用车指导 / 产品咨询 / 售后服务 / 智能驾驶
# 聚合后 4 大类：
#   - 产品咨询  (34 = 27 + 7)
#   - 故障排查  (32)
#   - 充电补能  (54)
#   - 用车指导  (43 = 30 + 13)
SUBCATEGORY_TO_INTENT: dict[str, str] = {
    "产品咨询": "产品咨询",
    "智能驾驶": "产品咨询",     # 智驾 = 产品功能
    "故障说明": "故障排查",
    "充电补能": "充电补能",
    "用车指导": "用车指导",
    "售后服务": "用车指导",     # 兜底：售后杂项归到用车指导
}


def _split_keywords(text: str) -> list[str]:
    """原始『关键词提取』列用顿号/逗号/分号分隔，做基础归一。"""
    if not text:
        return []
    parts = re.split(r"[、,;；\s]+", text)
    return [p.strip() for p in parts if p.strip()]


def load_faqs_from_csv(
    csv_path: str | Path,
    id_prefix: str = "FAQ",
    start_id: int = 1,
    source_url_template: str = "feishu://kb/{id}",
) -> list[FAQ]:
    """从源 CSV 解析 FAQ 列表，自动分配业务编号。

    Args:
        csv_path: 原始 CSV 路径（GB18030 编码）。
        id_prefix: 业务编号前缀。
        start_id: 编号起始值。
        source_url_template: 飞书链接模板（{id} 会被替换为 faq.id）。

    Returns:
        FAQ 列表，category 字段已映射到 4 大营销意图之一。
    """
    path = Path(csv_path)
    faqs: list[FAQ] = []
    used_subcats: set[str] = set()

    with open(path, "r", encoding="gb18030", newline="") as f:
        reader = csv.reader(f)
        next(reader, None)  # 跳表头
        for i, row in enumerate(reader, start=start_id):
            if not row or len(row) < 5:
                continue
            big_cat, question, answer, kw_text, sub_cat = row[0], row[1], row[2], row[3], row[4]
            question = (question or "").strip()
            answer = (answer or "").strip()
            if not question or not answer:
                continue
            sub_cat = (sub_cat or "").strip()
            used_subcats.add(sub_cat)
            intent = SUBCATEGORY_TO_INTENT.get(sub_cat)
            if intent is None:
                # 未知子分类默认归到用车指导
                intent = "用车指导"
            faq_id = f"{id_prefix}-{i:04d}"
            faqs.append(
                FAQ(
                    id=faq_id,
                    category=intent,
                    question=question,
                    answer=answer,
                    source_url=source_url_template.format(id=faq_id),
                )
            )

    errs = validate_faqs(faqs)
    if errs:
        raise ValueError(f"FAQ 校验失败：{errs[:3]} ...")
    return faqs


def stratified_sample(
    faqs: list[FAQ],
    per_category: int = 10,
    seed: int = 42,
) -> list[FAQ]:
    """按 category 分层抽样，每类最多 per_category 条。

    用 deterministic 抽样（按 id 排序后取前 N），保证结果可复现。
    """
    import random

    rng = random.Random(seed)
    by_cat: dict[str, list[FAQ]] = {c: [] for c in MARKETING_INTENTS}
    for f in faqs:
        by_cat.setdefault(f.category, []).append(f)

    sampled: list[FAQ] = []
    for cat in MARKETING_INTENTS:
        items = sorted(by_cat.get(cat, []), key=lambda x: x.id)
        if not items:
            continue
        if len(items) <= per_category:
            sampled.extend(items)
        else:
            # 均匀步长取样
            step = max(1, len(items) // per_category)
            picked = items[::step][:per_category]
            sampled.extend(picked)
    return sampled


def save_faqs_to_json(faqs: list[FAQ], out_path: str | Path) -> int:
    """把 FAQ 列表写到 JSON（去掉内部字段 tokens / combined_text）。"""
    import json

    out = [f.to_dict() for f in faqs]
    Path(out_path).write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return len(out)


def load_faqs_from_json(path: str | Path) -> list[FAQ]:
    import json

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        FAQ(
            id=r["id"],
            category=r["category"],
            question=r["question"],
            answer=r["answer"],
            source_url=r.get("source_url", ""),
        )
        for r in raw
    ]


__all__ = [
    "SUBCATEGORY_TO_INTENT",
    "load_faqs_from_csv",
    "load_faqs_from_json",
    "save_faqs_to_json",
    "stratified_sample",
]