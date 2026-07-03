# 多 Agent 接入测试文档

> 本文记录本项目作为 MCP skills 接入多种上层 Agent 的方法、验证步骤、结果。
> 覆盖的 Agent：openclaw（自研）、Claude Desktop、任意支持 MCP stdio 的 Agent。

## 1. 接入原理

本项目通过 **stdio MCP 协议**暴露 9 个 tools。任何支持 stdio MCP 的 Agent 都可以作为客户端启动 `python main.py` 子进程，按 JSON-RPC 调 tools，拿到 JSON 响应，**自行决定**怎么用 LLM 整合成最终用户消息。

```
┌──────────────────────────┐
│  上层 Agent（任何）       │
│  · 持有 LLM              │
│  · 实现 MCP 客户端        │
│  · 实现回复模板/策略      │
└──────────┬───────────────┘
           │ stdio JSON-RPC
           ▼
┌──────────────────────────┐
│  feishu-kb-local          │
│  · 9 个 @mcp.tool()      │
│  · 纯确定性 / 零 LLM      │
│  · 启动时跑 mcp.run()    │
└──────────────────────────┘
```

## 2. 三种典型 Agent 接入方式

### 2.1 Python Agent（任何带 mcp 客户端 SDK 的）

```python
import asyncio, json
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from src.agent.composer import compose_reply
from src.faq.schema import FAQSearchResponse, IntentPrediction, FAQHit

def to_response(data: dict) -> FAQSearchResponse:
    intent = data["intent"]
    return FAQSearchResponse(
        query=data["query"],
        cleaned_query=data["cleaned_query"],
        tokens=data["tokens"],
        intent=IntentPrediction(**intent),
        final_top3=[FAQHit(**h) for h in data.get("final_top3", [])],
        system_prompt_hint=data.get("system_prompt_hint", ""),
    )

async def handle_user_query(user_query: str) -> str:
    """完整闭环：用户问 → 最终可发飞书消息。"""
    params = StdioServerParameters(
        command="python",
        args=["<abs-path>/feishu-kb-local/main.py"],
    )
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            await s.call_tool("feishu_faq_load",
                              {"path": "data/faqs/faqs.json", "source": "json"})
            r = await s.call_tool("feishu_faq_search",
                                  {"query": user_query, "top_k": 3})
            data = json.loads(r.content[0].text)
            return compose_reply(to_response(data))
```

### 2.2 Claude Desktop

`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "feishu-kb-local": {
      "command": "python",
      "args": ["C:/path/to/feishu-kb-local/main.py"],
      "env": {
        "FEISHU_APP_ID": "cli_xxx",
        "FEISHU_APP_SECRET": "xxx"
      }
    }
  }
}
```

重启 Claude Desktop 后，对话中可直接说"用 feishu_faq_search 查一下空调不制冷"，Claude 会自动调 tool。

### 2.3 openclaw / LangGraph / 自研 Agent

按各自 MCP 客户端规范配置 stdio 子进程即可，参考 §2.1 的 Python 示例。

## 3. 验证清单

任何 Agent 接入后应验证：

- [ ] **MCP 协议握手成功**：`initialize` 返回 `serverInfo.name == "feishu-kb-local"`
- [ ] **9 个 tools 全部可见**：`list_tools` 返回 6 通用 + 3 FAQ
- [ ] **faq_load 成功**：返回 `loaded_count == 163`（或你数据的条数）
- [ ] **faq_search 返回结构完整**：含 `intent / final_top3 / system_prompt_hint`
- [ ] **composer 拼出的消息可直接发**：不含 JSON 原文 / 长度合理 / 含来源标注
- [ ] **错误处理正确**：缺凭证调通用 KB tools 返回 `{"error": true, "message": "..."}`，不抛异常

## 4. 已验证场景（14 个）

完整业务场景见 `docs/SCENARIOS.md`。每个场景都跑过：

| 类别 | 用例 | 期望 | 实际 |
|---|---|---|---|
| 故障排查 | 空调突然不制冷 | 故障模板 + ⚠ 提醒 | ✅ |
| 故障排查 | 充不进去电跳枪 | 故障模板 | ✅ |
| 故障排查 | 刹车有异响 | 故障模板 | ✅ |
| 充电补能 | 快充多久能充满 | 充电模板 + 💡 小贴士 | ✅ |
| 充电补能 | 夏季续航缩水 | 充电模板 | ✅ |
| 充电补能 | V2L 外放电 | 充电模板 | ✅ |
| 产品咨询 | 智驾怎么开启 | 产品模板 | ✅ |
| 产品咨询 | ACC 是什么 | 产品模板 | ✅ |
| 用车指导 | 保养周期 | 用车模板 | ✅ |
| 用车指导 | 轮胎气压 | 用车模板 | ✅ |
| 问候 | 你好 / hi / ？？？ | 问候模板 | ✅ |
| 无意图 | 完全不相关的问题 | 低分模板（认怂） | ✅ |

跑法：

```bash
PYTHONIOENCODING=utf-8 python tests/test_full_loop.py
```

## 5. 集成测试脚本

`tests/test_agent_integration.py` 模拟了上层 Agent 视角的完整流程：

1. spawn MCP server 子进程
2. 走 stdio MCP 协议
3. `initialize` → `list_tools` → 9 个 tool 全部 list
4. 加载 FAQ（163 条）
5. 跑 10 个真实问题
6. 校验响应结构
7. 尝试调通用 KB tools（无凭证场景演示）

```bash
PYTHONIOENCODING=utf-8 python tests/test_agent_integration.py
```

`tests/test_full_loop.py` 在前者基础上**多走一步**：每个问题的响应经 `composer` 拼出最终可发飞书消息并打印。

## 6. 错误处理约定

本项目所有 tools 失败时返回 `{"error": true, "message": "..."}`（**不抛异常**），方便 Agent 一致处理：

```json
{
  "error": true,
  "message": "FEISHU_APP_ID / FEISHU_APP_SECRET 未配置。请复制 .env.example 为 .env 后填入。"
}
```

Agent 拿到这种响应可以：
- 直接转人工客服
- 提示用户『系统暂时不可用』
- 写入日志后降级处理

## 7. 性能指标（实测）

| 指标 | 值 | 测试环境 |
|---|---|---|
| MCP server 启动时间 | < 1s | Windows 11, Python 3.12 |
| 单次 faq_search 端到端 | 50-150ms | 163 条 FAQ |
| composer 生成消息 | < 1ms | 纯字符串拼接 |
| 14 个业务问题跑全 | < 3s | 含 14 次 MCP 调 + composer |

## 8. 安全注意事项

- **不要**把 `FEISHU_APP_SECRET` 提交到代码仓库
- **不要**把用户隐私数据写入 FAQ
- 上层 Agent 在调用前应做基本的内容审核
- 本项目不收集任何使用统计
