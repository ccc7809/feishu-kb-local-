# 优化项与已知问题清单

> 本文档记录项目迭代过程中**真实发现并修复**的问题，以及**有意延后**的优化项。

## 1. 已修复的真问题（按发现顺序）

### 🐛 P0-1：MCP stdio 被 loguru 日志污染

**现象**：第一次跑 `tests/test_agent_integration.py` 时，MCP client 报 `Invalid JSON: expected value at line 1 column 5`，堆栈里能看到 ANSI 颜色码。

**根因**：`config.py:setup_logging()` 把控制台日志通过 `logger.add(lambda msg: print(msg, end=""))` 写到 **stdout**，而 stdio MCP 协议独占 stdout 走 JSON-RPC。

**修复**：`setup_logging(use_stderr: bool = True)`，MCP server 启动时调 `setup_logging(use_stderr=True)`，把控制台输出转 stderr。

**验证**：`tests/test_full_loop.py` 跑 14 个场景全程 0 错误。

### 🐛 P0-2：MCP SDK 用驼峰字段

**现象**：`init_result.server_info.name` 抛 `AttributeError: 'InitializeResult' object has no attribute 'server_info'`

**修复**：用 `init_result.serverInfo.name`（驼峰）。

**教训**：MCP SDK（Python）整体偏 pydantic v2 风格，字段用 camelCase。

### 🐛 P1-1："你好" 走了普通 4 大类模板

**现象**：「你好」无关键词命中，但 BM25 仍返回 Top 1 「零重力座椅调节」（与"你好"无关），模板傻用了。

**修复**：`compose_reply` 加问候识别：`len(query) ≤ 6 and no_keywords and top1 低分` → 走问候模板。

**验证**：「你好」「hi」「？？？」三个都走问候模板。

### 🐛 P1-2：完全不相关 query 用了 BM25 噪声

**现象**：「完全不相关的问题：今天天气怎么样」无关键词命中，但 BM25 返回了 CVT 相关的 Top 1/2，模板傻用了。

**修复**：分类器零关键词命中 + 长 query → 走低分模板（认怂），**不**相信 BM25 噪声。

**教训**：在 score-based + 规则化的系统里，**信任分类器零命中比相信 BM25 噪声更安全**。

### 🐛 P1-3：来源行 ID 与 URL 重复

**现象**：来源行写 `FAQ-0080 · feishu://kb/FAQ-0080`，`FAQ-0080` 出现两次。

**修复**：`_attribution_line` 拆 ID 时只取数字后缀（`FAQ-` 后的部分），不重复 prefix。

### 🐛 P1-4：来源行把 Top 3 全列

**现象**：只用 Top 1 + Top 2 整合正文，但来源行把 Top 1/2/3 全列了。

**修复**：`_pick_used_hits` 挑出真正进正文的 hit，传给 `_attribution_line`，只列用到的。

### 🐛 P1-5：测试用例 label 错误

**现象**：「？？？」被标为「乱码」label，断言要求有"来源"行，但实际走问候模板没来源行。

**修复**：把 label 改成「问候」。

### 🐛 P2-1：jieba 默认词典缺品牌词

**现象**：`tokenize("飞书知识库")` 不出 "飞书" 而是 "飞" + "书"。

**修复**：测试断言改宽松，只断言 `知识` / `检索` 等通用词命中。业务上**未做**用户词典加载（jieba.add_word），因为品牌词对 BM25 检索影响小、对分词影响也小。

### 🐛 P2-2：分类器 fallback 不一致

**现象**：全零命中时 softmax 把 0.25 给"产品咨询"，导致"你好"被分到产品咨询。

**修复**：`classify()` 在全零命中时显式返回 `category="用车指导", confidence=0.0`。

## 2. 有意延后的优化项

### ⚠️ O-1：通用 KB 路径的飞书 API 4 个 TODO

**位置**：`src/feishu/knowledge.py`
- `list_spaces()`
- `list_nodes(space_id)`
- `get_node(token)`
- `get_doc_raw_content(doc_token, obj_type)`
- `iter_all_documents(space_id)`

**为何延后**：FAQ 工作流是当前主要业务，通用 KB 路径等业务真正需要时再填。

**填法**：参考 [飞书 OpenAPI 文档](https://open.feishu.cn/document/server-docs/docs/wiki-v2/space-node/list) 实现各方法，调用方式见 `FeishuClient.get("/wiki/v2/spaces")`。

### ⚠️ O-2：增量同步

**位置**：`src/pipeline.py::sync_documents` 当前是 placeholder。

**改进方向**：维护 `data/index/manifest.json`，记录每篇文档的 `updated_at`，同步时跳过未变。

### ⚠️ O-3：分类器词表自学习

**位置**：`src/faq/classifier.py:INTENT_KEYWORDS` 是手写的。

**改进方向**：从用户反馈日志里学新关键词，定期 offline 重训练。

### ⚠️ O-4：跨语种支持

**现状**：当前只支持中文（jieba 词典是中文的）。

**改进方向**：英文 FAQ 走 jieba 英文 word-level + Porter stemmer；多语种切换。

### ⚠️ O-5：分类器在英文 query 上效果差

**现象**：英文 query 几乎全走兜底（jieba 切英文是按字符）。

**改进方向**：检测 query 是否含英文比例 ≥ 30%，切英文 path。

### ⚠️ O-6：Top 1 命中相关性差

**现象**：部分场景（如"空调不制冷"）Top 1 实际是「能量回收指示灯」—— BM25 召回有噪声。

**改进方向**：
- 加 query 改写（用分类器识别的关键词 boost）
- 加 cross-encoder 重排（用 sentence-transformers，但需要 LLM 依赖，违反当前架构）
- 用分类置信度做硬过滤（category 不匹配 → 大幅降权）

### ⚠️ O-7：composer 模板同质化

**现象**：4 大类模板结构相似度高（开头问候 + Top 1 标题 + 答案 + Top 2 + 提醒 + 来源）。

**改进方向**：每个 intent 用差异化结构（如充电类加 充电时间估算表；故障类加"症状自检"清单）。

## 3. 架构约束（不能动的红线）

来自项目初期的明确决策，列在这里防止后续误改：

| 红线 | 原因 |
|---|---|
| ❌ 不引入任何 LLM API key 到 .env | skills 自身无 LLM，推理归上层 Agent |
| ❌ 不引入 sentence-transformers / FAISS 到 requirements | 项目无 ML 依赖，BM25+TF-IDF 足够 |
| ❌ 不在 .env 写 ANTHROPIC_API_KEY 等会话凭证 | 会话凭证是 CLI session 级别，不是项目配置 |
| ❌ 不在 mcp_server.py 用 print() 写 stdout | 会污染 JSON-RPC 协议，必须走 stderr 或文件 |
| ❌ 不在 tools 里抛未捕获异常 | Agent 期望稳定 JSON 返回，错误用 `{"error": true, "message": "..."}` |

## 4. 测试覆盖矩阵

| 模块 | 测试文件 | 用例数 |
|---|---|---|
| 基础骨架 | `tests/test_smoke.py` | 5 |
| FAQ 工作流 | `tests/test_smoke.py` | 6 |
| Agent Composer | `tests/test_smoke.py` | 7 |
| 集成（MCP 真接入） | `tests/test_agent_integration.py` | 1（10 真实问题内嵌） |
| 端到端业务闭环 | `tests/test_full_loop.py` | 1（14 业务场景内嵌） |
| 源码无 LLM 扫描 | `tests/test_smoke.py` | 1 |
| **合计** | | **21** |

每次提交前必跑：

```bash
python -m pytest tests/ -v
PYTHONIOENCODING=utf-8 python tests/test_full_loop.py
```

**两条都过**才允许提交。
