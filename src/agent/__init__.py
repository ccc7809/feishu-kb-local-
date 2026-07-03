"""Agent 端落地层。

- composer : 规则化把 FAQSearchResponse 拼成可发飞书的最终消息
- runner   : 端到端：spawn MCP server → call tool → compose → 打印

本层**不引入 LLM**。所有生成都是规则化模板 + 文本整合。
任何上层 Agent（openclaw / Claude / LangGraph / 自研脚本）
只要拿到 FAQSearchResponse，调一次 composer 就拿到最终消息。
"""
from src.agent.composer import compose_reply, ComposeOptions

__all__ = ["compose_reply", "ComposeOptions"]