"""项目顶层入口。

现在本项目只作为 MCP skills 存在，启动 stdio MCP server。
开发者自检请用 `python tests/test_smoke.py` 或 `pytest`。

用法：
    python main.py                # 启动 MCP server (stdio)
    feishu-mcp                    # 等价（装包后）
"""
from __future__ import annotations

import sys

from config import setup_logging


def main() -> int:
    setup_logging()
    # 直接转给 mcp_server
    from mcp_server import main as run_mcp

    return run_mcp()


if __name__ == "__main__":
    sys.exit(main())