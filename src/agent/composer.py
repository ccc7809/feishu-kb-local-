"""飞书消息回复生成器（规则化，零 LLM）。

输入：FAQSearchResponse（来自 MCP tool feishu_faq_search）
输出：markdown 字符串，可直接发飞书

设计原则：
1. 零 LLM：纯模板 + 文本整合，输出可预测
2. 4 大类各自独立模板（故障排查 / 充电补能 / 产品咨询 / 用车指导）
3. 自动按 final_score 选 Top 1，必要时补充 Top 2/3
4. 低分 / 无命中时走兜底模板，引导转人工
5. 末尾自动附『来源：FAQ-xxx · feishu://kb/xxx』
6. 飞书 markdown 兼容：标题用 **xxx** 而非 #；列表用 - 或 1.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from src.faq.schema import FAQHit, FAQSearchResponse, IntentPrediction


# 阈值（根据实测调整）
HIGH_CONF = 0.06       # Top 1 final_score 超过这个：高度相关
MED_CONF = 0.02        # 超过这个：可参考
# 低于 MED_CONF：低分，提示用户转人工


@dataclass
class ComposeOptions:
    """回复生成选项。"""

    brand_name: str = "小助手"           # 飞书消息开头自称
    min_relevant_score: float = MED_CONF  # 低于此分视为未命中
    max_top_for_answer: int = 2          # 最多用 Top N 整合
    include_attribution: bool = True     # 末尾是否附来源
    include_intent_line: bool = False    # 是否输出『已为您匹配到 XX 类问题』
    style: str = "default"               # default | concise | detailed


def _strip_markdown(text: str) -> str:
    """去掉原文里可能扰乱 markdown 渲染的字符。"""
    if not text:
        return ""
    return text.replace("**", "").replace("\r", "").strip()


def _short_preview(text: str, n: int = 220) -> str:
    """取答案前 n 字符，避免过长；超长加省略号。"""
    t = _strip_markdown(text)
    t = re.sub(r"\s+", " ", t)
    if len(t) <= n:
        return t
    return t[:n].rstrip() + "…"


def _attribution_line(hits: list[FAQHit]) -> str:
    """生成『来源：FAQ-xxx · feishu://...』行（精简，无 ID 重复）。"""
    parts = []
    for h in hits:
        # 已经是 FAQ-xxx 形式就只取数字部分，避免重复
        suffix = h.faq_id.split("-", 1)[1] if "-" in h.faq_id else h.faq_id
        if h.source_url:
            parts.append(f"FAQ-{suffix} · {h.source_url}")
        else:
            parts.append(f"FAQ-{suffix}")
    return "来源：" + " · ".join(parts)


# ====================== 4 大类模板 ======================


def _pick_used_hits(response: FAQSearchResponse, opt: ComposeOptions) -> list[FAQHit]:
    """挑出真正会被正文用到、并会出现在来源行里的 hits。"""
    used: list[FAQHit] = []
    for h in response.final_top3:
        if len(used) >= opt.max_top_for_answer:
            break
        if h.final_score >= opt.min_relevant_score:
            used.append(h)
    return used


def _compose_fault(
    response: FAQSearchResponse,
    opt: ComposeOptions,
    used: list[FAQHit],
) -> str:
    """故障排查类。强调：症状确认 → 应急处理 → 是否需进站。"""
    top1 = used[0]
    answer = _short_preview(top1.answer, 280)

    lines = [
        f"您好～您说的「{_strip_markdown(response.query)}」，我查了一下知识库，**这类情况通常可以这样处理**：",
        "",
        f"**{top1.question}**",
        f"{answer}",
    ]
    if len(used) >= 2:
        top2 = used[1]
        lines.append("")
        lines.append(f"另外，**{top2.question}** 也值得参考：")
        lines.append(_short_preview(top2.answer, 180))

    lines.extend([
        "",
        "⚠ **温馨提醒**：以上方案是常规处理建议，如果问题反复出现 / 伴有异响 / 仪表盘有红色告警灯，**请尽快联系 4S 店或拨打 24h 救援热线**，不要带病行驶。",
    ])
    if opt.include_attribution:
        lines.extend(["", "---", _attribution_line(used)])
    return "\n".join(lines)


def _compose_charging(
    response: FAQSearchResponse,
    opt: ComposeOptions,
    used: list[FAQHit],
) -> str:
    """充电补能类。强调：充电方式、时长、注意事项。"""
    top1 = used[0]
    answer = _short_preview(top1.answer, 280)

    lines = [
        f"您好～关于「{_strip_markdown(response.query)}」，给您梳理一下：",
        "",
        f"**{top1.question}**",
        f"{answer}",
    ]
    if len(used) >= 2:
        top2 = used[1]
        lines.append("")
        lines.append(f"**{top2.question}**")
        lines.append(_short_preview(top2.answer, 180))

    lines.extend([
        "",
        "💡 **小贴士**：建议优先使用品牌官方 App 内的充电桩，桩端和车端协议兼容性最好；冬季充电前可先开启『智能保温』，对充电效率和电池寿命都有帮助。",
    ])
    if opt.include_attribution:
        lines.extend(["", "---", _attribution_line(used)])
    return "\n".join(lines)


def _compose_product(
    response: FAQSearchResponse,
    opt: ComposeOptions,
    used: list[FAQHit],
) -> str:
    """产品咨询类。强调：功能说明、配置、操作路径。"""
    top1 = used[0]
    answer = _short_preview(top1.answer, 300)

    lines = [
        f"您好～关于「{_strip_markdown(response.query)}」，给您说明一下：",
        "",
        f"**{top1.question}**",
        f"{answer}",
    ]
    if len(used) >= 2:
        top2 = used[1]
        lines.append("")
        lines.append(f"**{top2.question}**")
        lines.append(_short_preview(top2.answer, 180))

    lines.extend([
        "",
        "如需进一步了解具体配置 / 选装包，告诉我您的车型 + 年款，我可以帮您查一下。",
    ])
    if opt.include_attribution:
        lines.extend(["", "---", _attribution_line(used)])
    return "\n".join(lines)


def _compose_usage(
    response: FAQSearchResponse,
    opt: ComposeOptions,
    used: list[FAQHit],
) -> str:
    """用车指导类。强调：操作步骤、注意事项。"""
    top1 = used[0]
    answer = _short_preview(top1.answer, 300)

    lines = [
        f"您好～您问的「{_strip_markdown(response.query)}」，给您按步骤讲一下：",
        "",
        f"**{top1.question}**",
        f"{answer}",
    ]
    if len(used) >= 2:
        top2 = used[1]
        lines.append("")
        lines.append(f"**{top2.question}**")
        lines.append(_short_preview(top2.answer, 180))

    lines.extend([
        "",
        "如果操作过程中遇到任何异常，欢迎随时来找我～",
    ])
    if opt.include_attribution:
        lines.extend(["", "---", _attribution_line(used)])
    return "\n".join(lines)


# ====================== 兜底模板 ======================


def _compose_low_confidence(response: FAQSearchResponse, opt: ComposeOptions) -> str:
    """低分召回：承认可能不太对，引导补充信息或转人工。"""
    return (
        f"您好～关于「{_strip_markdown(response.query)}」，我在知识库里的匹配度不太高，"
        f"暂时没能给您一个非常确定的答案 🙏\n\n"
        f"为了更好地帮您，建议您补充一点信息：\n"
        f"- 您的**车型 / 年款**（比如『凯捷 2024 款旗舰版』）\n"
        f"- 出现问题的**场景**（比如『快充到 80% 就跳枪』）\n"
        f"- 是否有**仪表盘告警 / 故障码**\n\n"
        f"或者直接拨打 **24h 客服热线**，会有真人同事为您服务。\n"
        + ("---" + "\n来源：（匹配度过低，未引用 FAQ）" if opt.include_attribution else "")
    )


def _compose_no_answer(opt: ComposeOptions) -> str:
    """无任何召回。"""
    return (
        "您好～您的问题暂时没在知识库里匹配到标准答案，"
        "可能这个问题比较个性化 🙏\n\n"
        "为了不耽误您，建议您直接拨打 **24h 客服热线**，"
        "会有真人同事为您详细解答～"
    )


def _compose_greeting() -> str:
    """问候类（无关键词命中）。"""
    return (
        "你好呀 👋 这里是车企智能客服小助手～\n\n"
        "我可以帮您解答：\n"
        "- 🚗 **产品咨询**：配置、动力、续航、智驾功能\n"
        "- 🔧 **故障排查**：仪表盘灯亮、车辆异响、充电异常\n"
        "- ⚡ **充电补能**：快充慢充、充电桩、续航里程\n"
        "- 📖 **用车指导**：保养周期、轮胎气压、应急救援\n\n"
        "直接描述您的问题就行，比如『我的车空调不制冷』或『快充多久充满』～"
    )


# ====================== 调度入口 ======================


def compose_reply(
    response: FAQSearchResponse,
    options: Optional[ComposeOptions] = None,
) -> str:
    """根据 FAQSearchResponse 生成可发飞书的最终消息。

    入口分流：
      1) 问候识别：query 短（≤6 字）且无关键词命中 → 问候模板
      2) 分类器零命中 + 长 query → 低分模板（不要相信 BM25 噪声）
      3) Top 3 全空 → 无答案模板
      4) 召回无任何相关 hit → 低分模板
      5) 否则按 intent.category 走 4 大类模板
    """
    opt = options or ComposeOptions()

    query_clean = response.query.strip()
    no_keywords = not response.intent.matched_keywords

    # 1) 问候识别
    if len(query_clean) <= 6 and no_keywords:
        return _compose_greeting()

    # 2) 分类器零命中 + 长 query → 认怂（避免 BM25 噪声误用）
    if no_keywords and len(query_clean) > 6:
        return _compose_low_confidence(response, opt)

    # 3) 完全无召回
    if not response.final_top3:
        return _compose_no_answer(opt)

    # 4) 召回无任何相关 hit
    used = _pick_used_hits(response, opt)
    if not used:
        return _compose_low_confidence(response, opt)

    # 5) 按意图选模板
    cat = response.intent.category
    if cat == "故障排查":
        return _compose_fault(response, opt, used)
    if cat == "充电补能":
        return _compose_charging(response, opt, used)
    if cat == "产品咨询":
        return _compose_product(response, opt, used)
    if cat == "用车指导":
        return _compose_usage(response, opt, used)

    # 兜底：通用模板
    return _compose_usage(response, opt, used)


__all__ = ["compose_reply", "ComposeOptions"]