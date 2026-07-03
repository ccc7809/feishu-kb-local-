"""FAQ 文本清洗与分词预处理。

职责：
1. clean(text)   文本清洗（去 HTML/emoji/多余空白/全角转半角/控制字符）
2. tokenize(text) 中文分词（jieba + 停用词过滤）
3. preprocess(query) 一站式 = clean + tokenize，返回 (cleaned_text, tokens)
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import jieba

# HTML 标签
_HTML_RE = re.compile(r"<[^>]+>")
# 多余空白
_WS_RE = re.compile(r"\s+")
# 控制字符
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# URL
_URL_RE = re.compile(r"https?://[^\s]+|www\.[^\s]+")
# 中文/英文常见标点（全角转半角之前先记一份原文里的标点）
# 表情符号范围（BMP 之外 + 部分 BMP 段）
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "☀-⛿"
    "✀-➿"
    "]"
)

# 全角 → 半角
_FULL2HALF = {
    "，": ",", "。": ".", "；": ";", "：": ":", "？": "?", "！": "!",
    "（": "(", "）": ")", "【": "[", "】": "]", "「": '"', "」": '"',
    "『": "'", "』": "'", "～": "~", "　": " ", "、": ",", "—": "-",
}

# 停用词：常见中文无意义词，对检索贡献低
# 简洁版；如需扩展，放文件里 load
_STOPWORDS: set[str] = {
    "的", "了", "和", "是", "在", "我", "有", "也", "就", "都", "而",
    "及", "与", "或", "等", "之", "为", "于", "对", "上", "下", "中",
    "把", "被", "让", "使", "并", "但", "而", "还", "可", "这", "那",
    "您", "你", "他", "她", "它", "我们", "你们", "他们", "什么", "怎么",
    "啊", "呢", "吗", "吧", "哦", "嗯", "呀", "啦", "哦", "唉", "哎",
    "一个", "一些", "这个", "那个", "这样", "那样", "怎样", "如何",
    "已经", "正在", "可以", "应该", "需要", "进行", "出现", "发生",
    "什么", "哪些", "哪个", "如何", "怎么", "为什么",
}


def _full_to_half(text: str) -> str:
    return "".join(_FULL2HALF.get(ch, ch) for ch in text)


def clean(text: str) -> str:
    """文本清洗：HTML/URL/emoji/控制字符/全角转半角/空白归一。

    输入是用户原句（可能含口语、表情、链接），输出是规范化文本。
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)  # 先 unicode 标准化
    text = _HTML_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    text = _EMOJI_RE.sub(" ", text)
    text = _CTRL_RE.sub(" ", text)
    text = _full_to_half(text)
    text = _WS_RE.sub(" ", text).strip()
    return text


@lru_cache(maxsize=1)
def _jieba_ready() -> bool:
    jieba.initialize()
    return True


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    """对清洗后的文本做中文分词（去掉停用词与纯标点）。"""
    if not text:
        return []
    _jieba_ready()
    text = text.lower()
    out: list[str] = []
    for tok in jieba.cut(text):
        tok = tok.strip()
        if not tok:
            continue
        if drop_stopwords and tok in _STOPWORDS:
            continue
        if re.fullmatch(r"[\W_]+", tok):  # 纯标点
            continue
        out.append(tok)
    return out


def preprocess(query: str) -> tuple[str, list[str]]:
    """一站式：clean + tokenize。

    Returns:
        (cleaned_text, tokens)
    """
    cleaned = clean(query)
    tokens = tokenize(cleaned)
    return cleaned, tokens


def is_meaningful(text: str) -> bool:
    """判断清洗后是否还有有效内容（避免纯标点 / 纯停用词）。"""
    if not text:
        return False
    cleaned = clean(text)
    if not cleaned:
        return False
    toks = tokenize(cleaned)
    return len(toks) > 0


__all__ = ["clean", "tokenize", "preprocess", "is_meaningful"]