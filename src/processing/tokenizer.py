"""中文分词封装。

设计：
- 全部走 jieba（轻量、CPU）。
- 对英文 / 数字做基础归一化（小写、半角）。
- 统一返回 `list[str]`，下游不感知实现。
"""
from __future__ import annotations

import re
from functools import lru_cache

import jieba

# 过滤掉纯空白与单字符标点
_PUNCT_RE = re.compile(r"^[\s\W_]+$", re.UNICODE)
# 合并连续空白
_WS_RE = re.compile(r"\s+")


@lru_cache(maxsize=1)
def _jieba_initialized() -> bool:
    """首次调用时初始化自定义词典（目前用默认词典）。"""
    jieba.initialize()
    return True


def tokenize(text: str, lower: bool = True) -> list[str]:
    """对一段文本做分词。

    Args:
        text: 原文。
        lower: 是否对英文 / 数字做小写化（BM25 推荐开启）。

    Returns:
        分词结果（已过滤纯标点）。
    """
    if not text:
        return []
    _jieba_initialized()
    text = _WS_RE.sub(" ", text).strip()
    if lower:
        text = text.lower()

    tokens: list[str] = []
    for tok in jieba.cut(text):
        tok = tok.strip()
        if not tok or _PUNCT_RE.match(tok):
            continue
        tokens.append(tok)
    return tokens


def tokenize_batch(texts: list[str], lower: bool = True) -> list[list[str]]:
    return [tokenize(t, lower=lower) for t in texts]


__all__ = ["tokenize", "tokenize_batch"]