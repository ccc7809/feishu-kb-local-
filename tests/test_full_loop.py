"""端到端自动业务闭环（**真跑，零人工**）：

    spawn MCP server  →  initialize  →  faq_load  →
    faq_search（每条 query）  →  composer  →  打印可发飞书的最终消息

跑法：
    python tests/test_full_loop.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from src.agent.composer import compose_reply
from src.faq.schema import FAQSearchResponse, IntentPrediction, FAQHit


# ============ 业务问题集 ============
SCENARIOS = [
    ("故障排查",   "空调突然不制冷了"),
    ("故障排查",   "充不进去电，充电桩一直跳枪"),
    ("故障排查",   "刹车有异响，需要去检查吗？"),
    ("充电补能",   "快充多久能充满"),
    ("充电补能",   "夏季续航缩水严重，正常吗？"),
    ("充电补能",   "V2L 外放电能给家用电器供电吗？"),
    ("产品咨询",   "智驾怎么开启？NGP 是什么意思？"),
    ("产品咨询",   "ACC 是什么？和定速巡航有什么区别？"),
    ("用车指导",   "保养周期是多久？首保什么时候做？"),
    ("用车指导",   "轮胎气压多少合适？"),
    ("问候",       "你好"),
    ("问候",       "hi"),
    ("问候",       "？？？"),
    ("无意图",     "完全不相关的问题：今天天气怎么样"),
]


def _parse_hit(d: dict) -> FAQHit:
    return FAQHit(
        rank=d["rank"],
        faq_id=d["faq_id"],
        category=d["category"],
        question=d["question"],
        answer=d["answer"],
        source_url=d["source_url"],
        bm25_score=d["bm25_score"],
        vector_score=d["vector_score"],
        rrf_score=d["rrf_score"],
        final_score=d["final_score"],
    )


def _parse_response(data: dict) -> FAQSearchResponse:
    intent_d = data["intent"]
    return FAQSearchResponse(
        query=data["query"],
        cleaned_query=data["cleaned_query"],
        tokens=data["tokens"],
        intent=IntentPrediction(
            category=intent_d["category"],
            confidence=intent_d["confidence"],
            matched_keywords=intent_d["matched_keywords"],
        ),
        candidates=[_parse_hit(h) for h in data.get("candidates", []) or []],
        final_top3=[_parse_hit(h) for h in data.get("final_top3", []) or []],
        system_prompt_hint=data.get("system_prompt_hint", ""),
    )


async def run_full_loop() -> None:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["mcp_server.py"],
        cwd=str(ROOT),
        env={**os.environ},
    )

    print("=" * 78)
    print("  端到端全自动业务闭环")
    print("  Agent 视角：spawn MCP → call tools → composer → 飞书消息")
    print("=" * 78)
    print(f"  MCP server:  python mcp_server.py (stdio)")
    print(f"  工作目录:    {ROOT}")
    print()

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"  [1] MCP 协议握手成功: server={init.serverInfo.name}")

            # 加载 FAQ
            r = await session.call_tool(
                "feishu_faq_load",
                {"path": "data/faqs/faqs.json", "source": "json"},
            )
            load = json.loads(r.content[0].text)
            assert load.get("loaded_count") == 163
            print(f"  [2] faq_load: {load['loaded_count']} 条 / 4 大类: {load['categories']}")
            print()

            # 跑每个业务场景
            for i, (label, query) in enumerate(SCENARIOS, 1):
                r = await session.call_tool(
                    "feishu_faq_search",
                    {"query": query, "top_k": 3, "include_candidates": False},
                )
                data = json.loads(r.content[0].text)
                assert "final_top3" in data, f"Q{i}: 响应无 final_top3"
                resp = _parse_response(data)
                # composer 生成最终飞书消息
                msg = compose_reply(resp)

                intent = resp.intent.category
                conf = resp.intent.confidence
                n_top = len(resp.final_top3)
                print("─" * 78)
                print(f"  [Q{i:02d}] 场景={label}  query={query!r}")
                print(f"        分类={intent}  conf={conf}  命中 TopK={n_top}")
                if resp.intent.matched_keywords:
                    print(f"        关键词: {resp.intent.matched_keywords}")
                print()
                print(msg)
                print()
                # 关键断言
                assert len(msg) >= 30, f"Q{i}: 飞书消息过短（{len(msg)} 字）"
                assert not msg.startswith("{"), f"Q{i}: 消息像 JSON，不是可读文本"
                # 按场景断言该有的标记
                if label == "问候":
                    assert "你好" in msg and "智能客服" in msg, f"Q{i}: 问候模板缺标记"
                elif label == "无意图":
                    assert "匹配度" in msg and "客服热线" in msg, f"Q{i}: 低分模板缺标记"
                else:
                    # 4 大类正常模板：必须有来源 + FAQ 引用
                    assert "来源" in msg, f"Q{i}: 缺来源行"
                    assert "FAQ-" in msg, f"Q{i}: 缺 FAQ 引用"

            print("=" * 78)
            print(f"  [OK] {len(SCENARIOS)} 个业务场景全部跑通，零人工、零 LLM 二次处理。")
            print("=" * 78)


def main() -> int:
    asyncio.run(run_full_loop())
    return 0


if __name__ == "__main__":
    sys.exit(main())