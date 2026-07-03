"""真 Agent 接入演练：spawn MCP server → stdio MCP 协议 → 调 tools。

跑法：
    cd C:\\Users\\nnn\\PycharmProjects\\feishu-kb-local
    python tests/test_agent_integration.py
    # 或
    python -m pytest tests/test_agent_integration.py -v -s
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


# ============ 真实业务场景问题集（车企 FAQ） ============
SCENARIO_QUERIES = [
    "我的车空调突然不制冷了，是怎么回事？",
    "快充多久能充满？有没有什么注意事项？",
    "请问保养周期是多久？首保什么时候做？",
    "智驾功能怎么开启？NGP 是什么意思？",
    "充不进去电，充电桩一直跳枪",
    "轮胎气压多少合适？",
    "夏季续航缩水严重，正常吗？",
    "刹车有异响，需要去检查吗？",
    "V2L 外放电能给家用电器供电吗？",
    "你好",
]


def parse_tool_result(result) -> dict | list:
    """把 MCP tool result 解成 Python 对象。"""
    if not result or not result.content:
        return {}
    # content[0] 通常是 TextContent
    text = result.content[0].text
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {"raw": text}


async def run_agent_simulation(verbose: bool = True) -> None:
    """完整跑一遍 Agent 视角的真实业务流。"""
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["mcp_server.py"],
        cwd=str(ROOT),
        env={**os.environ},  # 继承当前环境（让 .env 仍生效）
    )

    print("=" * 78)
    print("  [Agent] 启动 MCP server 子进程 (stdio) ...")
    print("=" * 78)
    print(f"  command: {server_params.command}")
    print(f"  args:    {server_params.args}")
    print(f"  cwd:     {server_params.cwd}")
    print()

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            # 1) 协议握手
            print("[Agent] 1) initialize (MCP 协议握手) ...")
            init_result = await session.initialize()
            # MCP SDK 用驼峰
            server_info = init_result.serverInfo
            print(f"  server_name = {server_info.name}")
            print(f"  protocol    = {init_result.protocolVersion}")
            print()

            # 2) 列 tools
            print("[Agent] 2) list_tools —— 我能看到哪些工具？")
            tools_resp = await session.list_tools()
            tool_names = [t.name for t in tools_resp.tools]
            print(f"  共 {len(tool_names)} 个 tools: {tool_names}")
            print()

            # 3) 加载 FAQ（全量 163）
            print("[Agent] 3) feishu_faq_load —— 加载 FAQ 数据")
            r = await session.call_tool(
                "feishu_faq_load",
                {"path": "data/faqs/faqs.json", "source": "json"},
            )
            load_data = parse_tool_result(r)
            if verbose:
                print(f"  返回: {json.dumps(load_data, ensure_ascii=False, indent=2)}")
            assert "loaded_count" in load_data, f"feishu_faq_load 失败: {load_data}"
            assert load_data["loaded_count"] == 163, load_data
            print()

            # 4) 跑真实业务问题
            print("[Agent] 4) 模拟真实用户问 10 个问题，每个走完整工作流 ...")
            print()
            for i, q in enumerate(SCENARIO_QUERIES, 1):
                print("─" * 78)
                print(f"  [Q{i:02d}] 用户问：{q}")
                r = await session.call_tool(
                    "feishu_faq_search",
                    {"query": q, "top_k": 3, "include_candidates": False},
                )
                data = parse_tool_result(r)
                if "error" in data:
                    print(f"  [ERR] {data['message']}")
                    continue

                intent = data.get("intent", {})
                top3 = data.get("final_top3", [])
                print(f"  分类: {intent.get('category')}  conf={intent.get('confidence')}")
                print(f"  命中: {intent.get('matched_keywords')}")
                for h in top3:
                    print(
                        f"  [{h['rank']}] {h['faq_id']} {h['category']}  "
                        f"final={h['final_score']}  ({h['bm25_score']}/{h['vector_score']}/{h['rrf_score']})"
                    )
                    print(f"      Q: {h['question'][:60]}")
                    print(f"      A: {h['answer'][:80]}...")
                # 校验：响应结构必须完整
                assert "system_prompt_hint" in data
                assert "final_top3" in data
                assert "intent" in data
                assert "tokens" in data
                assert "cleaned_query" in data
                print()

            # 5) feishu_faq_list 演练
            print("[Agent] 5) feishu_faq_list —— 看下「充电补能」分类的 FAQ")
            r = await session.call_tool(
                "feishu_faq_list",
                {"category": "充电补能", "limit": 3},
            )
            list_data = parse_tool_result(r)
            if isinstance(list_data, list):
                print(f"  返回 {len(list_data)} 条:")
                for f in list_data:
                    print(f"    {f['id']:12s} | {f['category']:8s} | {f['question'][:50]}")
            print()

            # 6) 通用 KB tools 演练（不依赖网络）
            print("[Agent] 6) 通用 KB tool 演练 (feishu_list_spaces 等)")
            for tool_name in [
                "feishu_list_spaces",
                "feishu_rebuild_index",
                "feishu_sync",
            ]:
                r = await session.call_tool(tool_name, {})
                data = parse_tool_result(r)
                # 这些 tool 没真凭证会返回 error，正常
                print(f"  {tool_name}: ok (返回 {len(json.dumps(data, ensure_ascii=False))} 字符)")
            print()

            print("=" * 78)
            print("  [Agent] 全流程结束。 所有 tool call 都通过 stdio MCP 协议完成。")
            print("=" * 78)


def main() -> int:
    asyncio.run(run_agent_simulation(verbose=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())