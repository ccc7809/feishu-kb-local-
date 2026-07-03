"""本地落盘。

约定：
- 一份文档对应 `raw/{doc_id}.json`，结构：
    {
        "doc_id": str,
        "title": str,
        "obj_type": str,
        "space_id": str | null,
        "url": str | null,
        "updated_at": str | null,
        "raw_text": str,
        "synced_at": iso8601,
    }
- 一份文档的切块存 `chunks/{doc_id}.jsonl`，每行一个 Chunk。
- 元数据索引 `index/manifest.json`：
    {
        "version": 1,
        "documents": {
            doc_id: {
                "title": ..., "updated_at": ..., "chunk_count": ..., ...
            }
        }
    }
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from src.processing.chunker import Chunk


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LocalStore:
    """封装 `data/raw`, `data/chunks`, `data/index` 三个目录。"""

    MANIFEST_NAME = "manifest.json"

    def __init__(self, raw_dir: Path, chunks_dir: Path, index_dir: Path) -> None:
        self.raw_dir = raw_dir
        self.chunks_dir = chunks_dir
        self.index_dir = index_dir
        for d in (raw_dir, chunks_dir, index_dir):
            d.mkdir(parents=True, exist_ok=True)

    # ---- raw ----
    def save_raw(self, doc: dict[str, Any]) -> Path:
        doc_id = doc["doc_id"]
        path = self.raw_dir / f"{doc_id}.json"
        doc = {**doc, "synced_at": _utcnow()}
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def load_raw(self, doc_id: str) -> Optional[dict[str, Any]]:
        path = self.raw_dir / f"{doc_id}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_raw_ids(self) -> list[str]:
        return [p.stem for p in self.raw_dir.glob("*.json")]

    # ---- chunks ----
    def save_chunks(self, doc_id: str, chunks: Iterable[Chunk]) -> int:
        path = self.chunks_dir / f"{doc_id}.jsonl"
        n = 0
        with path.open("w", encoding="utf-8") as f:
            for c in chunks:
                f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")
                n += 1
        return n

    def load_chunks(self, doc_id: str) -> list[Chunk]:
        path = self.chunks_dir / f"{doc_id}.jsonl"
        if not path.exists():
            return []
        out: list[Chunk] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            out.append(Chunk(**d))
        return out

    def load_all_chunks(self) -> list[Chunk]:
        out: list[Chunk] = []
        for p in self.chunks_dir.glob("*.jsonl"):
            doc_id = p.stem
            out.extend(self.load_chunks(doc_id))
        return out

    # ---- manifest ----
    def manifest_path(self) -> Path:
        return self.index_dir / self.MANIFEST_NAME

    def read_manifest(self) -> dict[str, Any]:
        p = self.manifest_path()
        if not p.exists():
            return {"version": 1, "documents": {}}
        return json.loads(p.read_text(encoding="utf-8"))

    def write_manifest(self, manifest: dict[str, Any]) -> None:
        self.manifest_path().write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def upsert_manifest(self, doc_id: str, info: dict[str, Any]) -> None:
        m = self.read_manifest()
        m["documents"][doc_id] = {**m["documents"].get(doc_id, {}), **info}
        self.write_manifest(m)


__all__ = ["LocalStore"]