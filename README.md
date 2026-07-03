# feishu-kb-local

> **飞书知识库 MCP skills**：把飞书 Wiki 拉到本地 + 内置 200 道车企 FAQ 工作流。
> 供上层 Agent（**openclaw** / Claude Desktop / 任何支持 MCP stdio 的 Agent）调用。
> **本身不跑任何 LLM**，所有推理与生成由上层 Agent 完成。

## 这是什么

本项目**不是**一个独立运行的飞书客服工具，而是 **MCP skills 包**——它启动一个 stdio MCP server，暴露 9 个 tools，让任何上层 Agent 通过标准 MCP 协议直接调用。

| 维度 | 本项目 | 上层 Agent |
|---|---|---|
| LLM | ❌ 不调用 | ✅ 持有 |
| 网络 | 仅飞书（可选） | 自由 |
| 业务能力 | 检索 / 分类 / 索引 | 整合答案 / 对话管理 / 主动追问 |
| 输出 | 结构化 JSON + 模板化消息 | 最终用户回复 |

## 快速开始

```bash
# 1) 装依赖
pip install -r requirements.txt

# 2) 配飞书凭证（FAQ 路径可不配）
cp .env.example .env
# 编辑 .env，填 FEISHU_APP_ID / FEISHU_APP_SECRET

# 3) 跑测试（21 个用例）
python -m pytest tests/ -v

# 4) 跑真业务闭环（14 个真实场景）
python tests/test_full_loop.py

# 5) 启动 MCP server 给 Agent 挂载
python main.py
```

## 9 个 MCP Tools

### 通用 KB（飞书 Wiki）

| Tool | 作用 | 状态 |
|---|---|---|
| `feishu_list_spaces()` | 列出可访问的知识空间 | ⚠ API 待填 |
| `feishu_list_documents(space_id)` | 列空间下文档节点 | ⚠ API 待填 |
| `feishu_pull_document(node_token)` | 拉单篇文档纯文本 | ⚠ API 待填 |
| `feishu_sync(space_id, reindex)` | 同步 KB → 本地 + 重建索引 | ⚠ API 待填 |
| `feishu_rebuild_index()` | 从 chunks 重建 BM25 索引 | ✅ |
| `feishu_search(query, top_k)` | 本地 BM25 检索 | ✅ |

### FAQ 工作流（**主路径**）

| Tool | 作用 | 状态 |
|---|---|---|
| `feishu_faq_load(path, source)` | 加载 FAQ 数据（json/csv） | ✅ |
| `feishu_faq_search(query, top_k)` | **主流程**：清洗+分词+4类分类+BM25+TF-IDF 双路+重排+Top 3 | ✅ |
| `feishu_faq_list(category, limit)` | 按分类浏览 FAQ | ✅ |

## 端到端业务流程

```
用户问
   ↓
[Agent] 调 MCP tool feishu_faq_search(query)
   ↓
[Skills] 清洗 → 分词 → 4 类分类 → BM25+TF-IDF 双路 → RRF → 重排 → Top 3
   ↓
[Skills] 返回 JSON: {intent, final_top3, system_prompt_hint, source_url}
   ↓
[Agent] 调 composer.compose_reply(response)  ← 也可省略，自己用 LLM 拼
   ↓
[Composer] 按 4 大类选模板，整合 Top 1/2 答案，自动附『来源：FAQ-xxx · feishu://kb/xxx』
   ↓
[Agent] 拿到最终 markdown 消息，POST 飞书
```

## 4 大类营销意图

| 营销意图 | 原始子分类映射 | 全量 / 种子 |
|---|---|---|
| **产品咨询** | 产品咨询 + 智能驾驶 | 34 / 10 |
| **故障排查** | 故障说明 | 32 / 10 |
| **充电补能** | 充电补能 | 54 / 10 |
| **用车指导** | 用车指导 + 售后服务 | 43 / 10 |
| 合计 | | **163 / 40** |

## 关键特性

- ✅ **零 LLM 依赖**：skills 端不调用任何模型；BM25 + TF-IDF 纯 Python
- ✅ **真业务闭环**：`tests/test_full_loop.py` 14 个真实场景全部跑通，零人工
- ✅ **MCP 协议合规**：stdio JSON-RPC，与 openclaw / Claude Desktop / LangGraph MCP 客户端兼容
- ✅ **错误友好**：所有 tool 失败返回 `{"error": true, "message": "..."}`，不抛异常
- ✅ **3 类环境变量**：飞书授权 / 本地路径 / 检索参数；**不持有任何 LLM 凭证**

## 项目结构

```
feishu-kb-local/
├── README.md                          # 本文件
├── requirements.txt                   # 核心依赖
├── pyproject.toml                     # 打包 + entry point
├── .env.example                       # 环境变量模板
├── config.py                          # 配置（无 llm 字段）
├── main.py                            # 启动 stdio MCP server
├── mcp_server.py                      # 9 个 @mcp.tool()
│
├── data/
│   ├── faqs/
│   │   ├── faqs.json                  # 163 条全量
│   │   └── seed_faqs.json             # 40 条种子
│   ├── raw/ chunks/ index/            # 飞书 KB 落盘（gitignore）
│   └── logs/                          # 运行日志（gitignore）
│
├── src/
│   ├── feishu/                        # 飞书 SDK 封装（auth/client/knowledge）
│   ├── processing/                    # jieba + BM25（基础）
│   ├── storage/                       # local_store + BM25Index
│   ├── pipeline.py                    # 通用 KB 编排
│   └── faq/                           # ★ FAQ 工作流
│       ├── schema.py                  # FAQ / IntentPrediction / FAQHit
│       ├── importer.py                # CSV/JSON 导入
│       ├── cleaner.py                 # 文本清洗 + 分词
│       ├── classifier.py              # 4 大类意图分类
│       ├── hybrid_search.py           # BM25 + TF-IDF + RRF
│       ├── reranker.py                # 类别加权 + 跨类多样
│       └── workflow.py                # 端到端
│
├── src/agent/                         # ★ 上层 Agent 落地层
│   └── composer.py                    # 规则化回复生成器（4 大类模板 + 兜底）
│
├── tests/
│   ├── test_smoke.py                  # 21 个用例
│   ├── test_agent_integration.py      # MCP 真接入演练
│   └── test_full_loop.py              # 14 业务场景端到端
│
└── docs/
    ├── ENVIRONMENT.md                 # 环境配置详解
    ├── MULTI_AGENT_INTEGRATION.md     # 多 Agent 接入测试文档
    ├── SCENARIOS.md                   # 14 个业务场景记录
    └── OPTIMIZATIONS.md               # 优化项与已知问题清单
```

## 文档

| 文档 | 内容 |
|---|---|
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | 环境变量、Docker、Claude Desktop 挂载 |
| [docs/MULTI_AGENT_INTEGRATION.md](docs/MULTI_AGENT_INTEGRATION.md) | 多 Agent 接入、验证清单、性能指标 |
| [docs/SCENARIOS.md](docs/SCENARIOS.md) | 14 个真实业务场景的端到端表现 |
| [docs/OPTIMIZATIONS.md](docs/OPTIMIZATIONS.md) | 迭代中已修复的真问题 + 延后的优化项 |

## 接入示例（Python Agent）

```python
import asyncio, json
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from src.agent.composer import compose_reply

async def handle(query: str) -> str:
    params = StdioServerParameters(
        command="python",
        args=["/abs/path/to/feishu-kb-local/main.py"],
    )
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            await s.call_tool("feishu_faq_load",
                              {"path": "data/faqs/faqs.json", "source": "json"})
            r = await s.call_tool("feishu_faq_search",
                                  {"query": query, "top_k": 3})
            data = json.loads(r.content[0].text)
            # 3 行把 JSON 变可发飞书消息
            from src.faq.schema import FAQSearchResponse, IntentPrediction, FAQHit
            resp = FAQSearchResponse(
                query=data["query"], cleaned_query=data["cleaned_query"],
                tokens=data["tokens"],
                intent=IntentPrediction(**data["intent"]),
                final_top3=[FAQHit(**h) for h in data["final_top3"]],
            )
            return compose_reply(resp)
```

## License

MIT
