# 环境配置说明

> 本项目是 MCP skills，**不持有任何 LLM 凭证**。环境变量只分 3 类：飞书授权 / 本地路径 / 检索参数。

## 1. 必需环境

| 组件 | 最低版本 | 验证命令 |
|---|---|---|
| Python | 3.10+ | `python --version` |
| pip | 23+ | `pip --version` |
| 操作系统 | Windows / macOS / Linux | — |

## 2. 安装

```bash
# 克隆
git clone https://github.com/<your-username>/feishu-kb-local.git
cd feishu-kb-local

# 核心依赖（必装）
pip install -r requirements.txt

# 可选（仅当你想用 sklearn 改 TF-IDF 实现时才用）
# pip install -r requirements-ml.txt   # 该项目已包含此功能在 core 中，无需此文件
```

## 3. 环境变量

复制 `.env.example` 为 `.env` 后按需修改。

```bash
cp .env.example .env
# 编辑 .env（用你最熟悉的编辑器）
```

### 3.1 飞书授权（必需，用于通用 KB 路径）

| 变量 | 是否必填 | 说明 |
|---|---|---|
| `FEISHU_APP_ID` | ✅ | 飞书自建应用的 App ID（形如 `cli_xxxxxxxxxxxxxxxx`） |
| `FEISHU_APP_SECRET` | ✅ | 飞书自建应用的 App Secret |
| `FEISHU_SPACE_ID` | ❌ | 限定同步到哪个知识空间（空 = 拉全部） |

申请步骤：
1. 访问 https://open.feishu.cn/app
2. 创建企业自建应用
3. 在『权限管理』中开通：
   - `wiki:wiki` / `wiki:wiki:readonly`
   - `docx:document:readonly`
4. 把应用添加为飞书知识库的『可访问成员』
5. 把 App ID / App Secret 填入 `.env`

### 3.2 本地路径（可选，有默认值）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATA_DIR` | `./data` | 数据根目录（raw / chunks / index / faqs） |
| `LOG_DIR` | `./logs` | 日志目录 |

### 3.3 检索参数（可选）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CHUNK_SIZE` | 400 | 通用 KB 路径下，文本切块字符数 |
| `CHUNK_OVERLAP` | 60 | 相邻块重叠字符数 |
| `TOP_K` | 5 | `feishu_search` 默认召回条数 |

## 4. 数据准备

FAQ 工作流依赖 `data/faqs/faqs.json` 或 `seed_faqs.json`。仓库已自带种子数据。

如果你有新的 FAQ CSV：

```python
from src.faq.importer import load_faqs_from_csv, stratified_sample, save_faqs_to_json

# 从 GB18030 编码的 CSV 抽取
faqs = load_faqs_from_csv("你的FAQ.csv", id_prefix="FAQ", start_id=1)
print(f"总条数: {len(faqs)}")

# 全量
save_faqs_to_json(faqs, "data/faqs/faqs.json")

# 种子（每类 10 条，用于开发自检）
seed = stratified_sample(faqs, per_category=10)
save_faqs_to_json(seed, "data/faqs/seed_faqs.json")
```

## 5. 自检

```bash
# 跑全部测试（21 个用例）
python -m pytest tests/ -v

# 跑端到端业务闭环（14 个真实场景）
python tests/test_full_loop.py
```

## 6. 部署

### 6.1 本地开发

```bash
python main.py
# stdio MCP server，前台运行
```

### 6.2 给 Claude Desktop 挂载

编辑 `~/Library/Application Support/Claude/claude_desktop_config.json`（macOS）或 `%APPDATA%\Claude\claude_desktop_config.json`（Windows）：

```json
{
  "mcpServers": {
    "feishu-kb-local": {
      "command": "python",
      "args": ["C:/Users/nnn/PycharmProjects/feishu-kb-local/main.py"],
      "env": {
        "FEISHU_APP_ID": "cli_xxx",
        "FEISHU_APP_SECRET": "xxx"
      }
    }
  }
}
```

### 6.3 给 openclaw / 其他 Agent 挂载

```json
{
  "mcpServers": {
    "feishu-kb-local": {
      "command": "python",
      "args": ["<absolute-path-to>/feishu-kb-local/main.py"],
      "env": { "FEISHU_APP_ID": "cli_xxx", "FEISHU_APP_SECRET": "xxx" }
    }
  }
}
```

### 6.4 Docker（可选）

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "main.py"]
```

```bash
docker build -t feishu-kb-local .
docker run -i --rm \
  -e FEISHU_APP_ID=cli_xxx \
  -e FEISHU_APP_SECRET=xxx \
  feishu-kb-local
```

## 7. 常见问题

**Q: 启动时 `FEISHU_APP_ID / FEISHU_APP_SECRET 未配置` 怎么办？**
A: FAQ 路径不需要飞书凭证，**不报错**。只有调 `feishu_list_spaces` / `feishu_sync` 等通用 KB 工具才会校验。先用 FAQ 路径走通，再补凭证。

**Q: 启动后 `Invalid JSON: expected value` 一片红？**
A: 项目早期版本 loguru 把日志写到 stdout，会污染 MCP stdio。已修：控制台走 stderr，stdout 只发 JSON-RPC。

**Q: 全量 faqs.json 怎么生成？**
A: 见 §4，从你的源 CSV 抽。

**Q: 想加新分类怎么办？**
A: 改 `src/faq/schema.py:MARKETING_INTENTS` + `src/faq/classifier.py:INTENT_KEYWORDS` + `src/agent/composer.py` 加新模板。
