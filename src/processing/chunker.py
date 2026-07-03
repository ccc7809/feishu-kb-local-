"""文本切块。

策略：
- paragraph : 按 `\n\n` 分段，再合并到目标大小（适合结构化文档）。
- sentence   : 按中英文句末标点切分，再合并到目标大小（适合流水文）。
- fixed      : 固定窗口 + 重叠（兜底，对超长无段落文本最稳）。

所有策略返回 `list[Chunk]`，附带 doc_id 与 char 区间，便于回溯。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

PARA_SPLIT = re.compile(r"\n\s*\n")
# 中英文常见句末标点
SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])\s*")


@dataclass
class Chunk:
    doc_id: str
    chunk_id: str       # 形如 {doc_id}#{i:04d}
    text: str
    char_start: int
    char_end: int
    meta: dict | None = None

    def short_preview(self, n: int = 80) -> str:
        s = self.text.strip().replace("\n", " ")
        return s if len(s) <= n else s[: n - 1] + "…"


def _split_paragraphs(text: str) -> Iterable[tuple[str, int]]:
    """按空行分段，返回 (段落, 起始 char offset)。"""
    cursor = 0
    for para in PARA_SPLIT.split(text):
        para = para.strip("\n").strip()
        if not para:
            continue
        idx = text.find(para, cursor)
        if idx == -1:
            idx = cursor
        yield para, idx
        cursor = idx + len(para)


def _merge_to_size(parts: list[tuple[str, int]], size: int, overlap: int) -> list[Chunk]:
    """把若干 (text, offset) 段落累加合并到 ≤ size 的 chunk。"""
    chunks: list[Chunk] = []
    buf_text: list[str] = []
    buf_start: int | None = None
    buf_end: int = 0

    def flush() -> None:
        nonlocal buf_text, buf_start, buf_end
        if not buf_text or buf_start is None:
            return
        text = "\n".join(buf_text).strip()
        if text:
            chunks.append((buf_start, buf_end, text))
        buf_text = []
        buf_start = None
        buf_end = 0

    for text, off in parts:
        if buf_start is None:
            buf_start = off
            buf_end = off + len(text)
            buf_text = [text]
            continue
        # 累加后会超过 size 就先 flush
        projected = (buf_end - buf_start) + 2 + len(text)
        if projected > size and buf_text:
            flush()
            buf_start = max(off - overlap, off)  # 重叠从上一段末尾回退
            buf_end = off + len(text)
            buf_text = [text]
        else:
            buf_text.append(text)
            buf_end = off + len(text)
    flush()
    return chunks


def chunk_paragraph(doc_id: str, text: str, size: int = 400, overlap: int = 60) -> list[Chunk]:
    """按段落切；段落累加到不超过 size。"""
    parts = list(_split_paragraphs(text))
    raw = _merge_to_size(parts, size=size, overlap=overlap)
    return [
        Chunk(
            doc_id=doc_id,
            chunk_id=f"{doc_id}#{i:04d}",
            text=t,
            char_start=s,
            char_end=e,
            meta={"strategy": "paragraph"},
        )
        for i, (s, e, t) in enumerate(raw)
    ]


def chunk_sentence(doc_id: str, text: str, size: int = 400, overlap: int = 60) -> list[Chunk]:
    """按句子切；句子累加到不超过 size。"""
    sents: list[tuple[str, int]] = []
    cursor = 0
    for sent in SENT_SPLIT.split(text):
        sent = sent.strip()
        if not sent:
            continue
        idx = text.find(sent, cursor)
        if idx == -1:
            idx = cursor
        sents.append((sent, idx))
        cursor = idx + len(sent)
    raw = _merge_to_size(sents, size=size, overlap=overlap)
    return [
        Chunk(
            doc_id=doc_id,
            chunk_id=f"{doc_id}#{i:04d}",
            text=t,
            char_start=s,
            char_end=e,
            meta={"strategy": "sentence"},
        )
        for i, (s, e, t) in enumerate(raw)
    ]


def chunk_fixed(doc_id: str, text: str, size: int = 400, overlap: int = 60) -> list[Chunk]:
    """固定窗口 + 重叠，最后一段可能短于 size。"""
    if size <= 0:
        raise ValueError("size 必须 > 0")
    overlap = min(overlap, size - 1)
    chunks: list[Chunk] = []
    i = 0
    n = 0
    while i < len(text):
        j = min(i + size, len(text))
        seg = text[i:j].strip()
        if seg:
            chunks.append(
                Chunk(
                    doc_id=doc_id,
                    chunk_id=f"{doc_id}#{n:04d}",
                    text=seg,
                    char_start=i,
                    char_end=j,
                    meta={"strategy": "fixed"},
                )
            )
            n += 1
        if j == len(text):
            break
        i = max(j - overlap, i + 1)
    return chunks


def chunk_text(
    doc_id: str,
    text: str,
    strategy: str = "paragraph",
    size: int = 400,
    overlap: int = 60,
) -> list[Chunk]:
    """统一入口。strategy: paragraph | sentence | fixed。"""
    strategy = strategy.lower()
    if strategy == "paragraph":
        return chunk_paragraph(doc_id, text, size=size, overlap=overlap)
    if strategy == "sentence":
        return chunk_sentence(doc_id, text, size=size, overlap=overlap)
    if strategy == "fixed":
        return chunk_fixed(doc_id, text, size=size, overlap=overlap)
    raise ValueError(f"未知切块策略: {strategy}")


__all__ = ["Chunk", "chunk_text", "chunk_paragraph", "chunk_sentence", "chunk_fixed"]