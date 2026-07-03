"""4 大类营销意图分类器。

设计：
- 纯规则 + 关键词权重，不依赖任何模型
- 关键词按 4 大类组织（产品咨询 / 故障排查 / 充电补能 / 用车指导）
- 分类逻辑：
    1) 对 query 分词后逐 token 匹配每类关键词
    2) 累加命中权重（关键词长度 / 出现位置加权）
    3) 取权重最大的类；如无命中则用 fallback 类
- 返回 IntentPrediction(category, confidence, matched_keywords)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from src.faq.cleaner import preprocess
from src.faq.schema import MARKETING_INTENTS, IntentPrediction


# 4 大类关键词词典
# 设计原则：
#   - 越具体、越长的词，权重越高
#   - 行业黑话 / 故障现象词权重最高
#   - 通用词（"怎么"/"为什么"）不参与打分（让更具体的词决定类别）
INTENT_KEYWORDS: dict[str, dict[str, float]] = {
    "产品咨询": {
        # 车型 / 配置
        "车型": 1.0, "配置": 1.2, "版本": 1.0, "动力": 1.2, "续航": 1.0,
        "马力": 1.2, "扭矩": 1.3, "百公里加速": 1.8, "电池容量": 1.5,
        "长续航": 1.3, "标准续航": 1.3, "颜色": 0.6, "外观": 0.8,
        "内饰": 0.8, "空间": 0.9, "轴距": 1.2, "尺寸": 0.9,
        # 智驾
        "智驾": 1.5, "智能驾驶": 1.6, "辅助驾驶": 1.5, "自动驾驶": 1.5,
        "车道保持": 1.6, "自动泊车": 1.6, "ACC": 1.3, "自适应巡航": 1.4,
        "L2": 1.2, "LCC": 1.2, "NGP": 1.4, "高速NOA": 1.6, "城市NOA": 1.6,
        # 智能座舱
        "车机": 1.2, "车机系统": 1.3, "中控屏": 1.2, "语音": 0.8,
        "OTA": 1.2, "导航": 0.6,
    },
    "故障排查": {
        # 故障现象
        "故障": 1.4, "报错": 1.5, "故障码": 1.6, "报警": 1.4, "异响": 1.6,
        "抖动": 1.4, "顿挫": 1.6, "失速": 1.8, "无法启动": 1.6,
        "打不着火": 1.6, "启动不了": 1.5, "不能启动": 1.5, "无法行驶": 1.6,
        "黑屏": 1.3, "死机": 1.2, "卡顿": 0.9, "重启": 1.0,
        "动力丢失": 1.8, "动力中断": 1.8, "刹车": 0.9, "制动": 1.0,
        "跑偏": 1.4, "方向": 0.8, "转向": 0.9, "方向盘": 1.0,
        "空调不制冷": 1.6, "不制冷": 1.4, "空调": 0.7, "漏水": 1.5, "漏油": 1.7,
        "异响": 1.6, "震动": 1.3, "噪音": 1.1, "噪音大": 1.3,
        "烧机油": 1.8, "冒烟": 1.5, "排气管": 1.2,
        "充不进去电": 1.8, "充不进电": 1.8, "充不上电": 1.8,
        "充电慢": 1.4, "跳枪": 1.6,
    },
    "充电补能": {
        # 充电
        "充电": 1.2, "快充": 1.5, "慢充": 1.4, "充电桩": 1.6, "充电枪": 1.5,
        "家用充电": 1.5, "公共充电": 1.4, "充电站": 1.4, "充电时间": 1.4,
        "充满": 1.0, "充满电": 1.1, "充电功率": 1.5, "充电接口": 1.4,
        "直流": 1.2, "交流": 1.0, "7kW": 1.4, "11kW": 1.4, "120kW": 1.4,
        "电池": 1.0, "电池保养": 1.5, "电池寿命": 1.4, "电池衰减": 1.5,
        "续航": 1.0, "实际续航": 1.3, "续航里程": 1.2, "冬季续航": 1.5,
        "夏季续航": 1.4, "低温": 1.2, "高温": 1.0,
        "预约充电": 1.5, "定时充电": 1.5, "V2L": 1.4, "外放电": 1.4,
        "充电盖": 1.2, "充电口": 1.3,
    },
    "用车指导": {
        # 怎么用 / 维护
        "怎么开": 1.4, "怎么用": 1.3, "如何使用": 1.3, "怎么操作": 1.3,
        "使用方法": 1.3, "开启方式": 1.2, "怎么设置": 1.3,
        "保养": 1.4, "保养周期": 1.6, "首保": 1.5, "二保": 1.5,
        "维护": 1.3, "更换": 1.0, "换胎": 1.4, "轮胎": 1.0,
        "雨刮": 1.2, "玻璃水": 1.2, "机油": 1.3, "机油尺": 1.4,
        "刹车油": 1.4, "防冻液": 1.4, "冷却液": 1.3,
        "钥匙": 1.0, "遥控": 0.9, "解锁": 0.9, "锁车": 0.9,
        "儿童锁": 1.4, "安全座椅": 1.4, "ISO FIX": 1.4, "isofix": 1.4,
        "拖车": 1.3, "牵引": 1.1, "搭电": 1.4, "电瓶": 1.3,
        "轮胎气压": 1.4, "胎压": 1.4, "加玻璃水": 1.3,
        # 售后
        "质保": 1.5, "三包": 1.5, "保修": 1.4, "保养手册": 1.5,
        "4S店": 1.3, "售后": 1.2, "服务站": 1.2, "维修": 1.2,
        "救援": 1.4, "道路救援": 1.5, "拖车救援": 1.5,
    },
}


@dataclass
class _CategoryScore:
    category: str
    score: float
    matched: list[str]


def _score_category(text: str, keywords: dict[str, float]) -> _CategoryScore:
    """对单个类别打分。关键词作为子串在 cleaned 文本里命中。

    关键：匹配原始 cleaned 文本（不是空格分隔的 token 序列），
    这样多字关键词（"空调不制冷"）可以完整匹配。
    """
    matched: list[str] = []
    total = 0.0
    text_lower = text.lower()
    for kw, weight in keywords.items():
        kw_lower = kw.lower()
        if kw_lower and (kw_lower in text_lower):
            matched.append(kw)
            total += weight
    return _CategoryScore(category="", score=total, matched=matched)


def _softmax(scores: list[float]) -> list[float]:
    """把多类分数归一到 0-1 区间。"""
    if not scores:
        return []
    if max(scores) <= 0:
        # 全 0：均分
        return [1.0 / len(scores)] * len(scores)
    m = max(scores)
    exps = [pow(2.0, s / m) - 1.0 if s > 0 else 0.0 for s in scores]  # 平滑 softmax
    s = sum(exps) or 1.0
    return [e / s for e in exps]


def classify(query: str) -> IntentPrediction:
    """对用户原句做意图分类。

    Returns:
        IntentPrediction(category, confidence, matched_keywords)
        category 必然是 MARKETING_INTENTS 之一
    """
    cleaned, tokens = preprocess(query)
    if not cleaned or not tokens:
        # 没分出任何词：兜底「用车指导」（最常见的杂类）
        return IntentPrediction(category="用车指导", confidence=0.0, matched_keywords=[])

    scored: list[_CategoryScore] = []
    for cat in MARKETING_INTENTS:
        kw = INTENT_KEYWORDS[cat]
        s = _score_category(cleaned, kw)  # 用 cleaned 文本做子串匹配
        s.category = cat
        scored.append(s)

    raw = [s.score for s in scored]
    # 全部 0 命中：兜底「用车指导」
    if max(raw) <= 0:
        return IntentPrediction(category="用车指导", confidence=0.0, matched_keywords=[])
    probs = _softmax(raw)
    best_idx = max(range(len(scored)), key=lambda i: raw[i])
    best = scored[best_idx]

    # 置信度规则：top1 概率 vs top2 概率之差 + 绝对分数
    sorted_probs = sorted(probs, reverse=True)
    margin = sorted_probs[0] - sorted_probs[1] if len(sorted_probs) > 1 else sorted_probs[0]
    abs_score_norm = min(best.score / 3.0, 1.0)  # score=3 时置信度 = 1
    confidence = min(0.5 * margin + 0.5 * abs_score_norm + 0.1, 0.99)

    return IntentPrediction(
        category=best.category,
        confidence=round(confidence, 3),
        matched_keywords=best.matched,
    )


__all__ = ["classify", "INTENT_KEYWORDS"]