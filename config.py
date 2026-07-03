"""全局配置加载。

本项目是 MCP skills，不持有任何 LLM 凭证。
配置仅含：飞书授权 / 本地路径 / 检索参数。

优先级：环境变量 > .env 文件 > 默认值。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent

# 加载 .env（不存在不报错）
load_dotenv(PROJECT_ROOT / ".env")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class FeishuConfig:
    app_id: str = field(default_factory=lambda: os.getenv("FEISHU_APP_ID", ""))
    app_secret: str = field(default_factory=lambda: os.getenv("FEISHU_APP_SECRET", ""))
    space_id: str = field(default_factory=lambda: os.getenv("FEISHU_SPACE_ID", ""))


@dataclass(frozen=True)
class PathConfig:
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / os.getenv("DATA_DIR", "./data"))
    raw_dir: Path = field(default_factory=lambda: PROJECT_ROOT / os.getenv("DATA_DIR", "./data") / "raw")
    chunks_dir: Path = field(default_factory=lambda: PROJECT_ROOT / os.getenv("DATA_DIR", "./data") / "chunks")
    index_dir: Path = field(default_factory=lambda: PROJECT_ROOT / os.getenv("DATA_DIR", "./data") / "index")
    log_dir: Path = field(default_factory=lambda: PROJECT_ROOT / os.getenv("LOG_DIR", "./logs"))


@dataclass(frozen=True)
class RetrievalConfig:
    chunk_size: int = field(default_factory=lambda: int(os.getenv("CHUNK_SIZE", "400")))
    chunk_overlap: int = field(default_factory=lambda: int(os.getenv("CHUNK_OVERLAP", "60")))
    top_k: int = field(default_factory=lambda: int(os.getenv("TOP_K", "5")))


@dataclass(frozen=True)
class Settings:
    feishu: FeishuConfig = field(default_factory=FeishuConfig)
    paths: PathConfig = field(default_factory=PathConfig)
    retrieval: RetrievalConfig = field(default_factory=RetrievalConfig)
    debug: bool = field(default_factory=lambda: _bool("DEBUG", False))

    def ensure_dirs(self) -> None:
        for p in (
            self.paths.data_dir,
            self.paths.raw_dir,
            self.paths.chunks_dir,
            self.paths.index_dir,
            self.paths.log_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)


settings = Settings()


def setup_logging(use_stderr: bool = True) -> None:
    """统一日志格式；MCP server 启动时调用。

    Args:
        use_stderr: True 把控制台输出到 stderr（std MCP server 推荐），
                    False 走 stdout。MCP stdio 协议独占 stdout，
                    所以 server 进程必须 use_stderr=True，避免污染 JSON-RPC。
    """
    import sys

    from loguru import logger

    settings.ensure_dirs()
    logger.remove()
    # 文件：始终写
    logger.add(
        settings.paths.log_dir / "app.log",
        rotation="10 MB",
        retention="14 days",
        enqueue=True,
        encoding="utf-8",
        level="DEBUG" if settings.debug else "INFO",
    )
    # 控制台：std MCP server 必须走 stderr
    sink = sys.stderr if use_stderr else sys.stdout
    logger.add(
        sink,
        level="INFO",
        colorize=True,
        enqueue=True,
    )


__all__ = ["settings", "setup_logging", "PROJECT_ROOT"]