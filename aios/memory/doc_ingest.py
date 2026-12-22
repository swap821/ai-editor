"""Document ingestion pipeline for grounding answers in user-uploaded docs.

Chunks uploaded documents (plain text, markdown, PDF) into sized fragments,
stores them in the knowledge tables, and exposes them as a CRAG external source
so the conversational endpoint can ground answers in user docs.

Privacy: ingested content stays local (SQLite + optional FAISS). The pipeline
never sends doc content to any external service.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aios import config
from aios.memory.db import get_connection, init_memory_db

#: Words that are in nearly every question and every chunk: they rank nothing.
_COMMON_WORDS = frozenset(
    "and are can did does for from had has have how its not should that the their "
    "them then there these they this was were what when where which who why will "
    "with you your".split()
)


@dataclass(frozen=True)
class Chunk:
    """A sized fragment of a document."""

    text: str
    index: int
    source_offset: int


def chunk_text(
    text: str,
    *,
    max_tokens: int = 300,
    overlap_tokens: int = 40,
) -> list[Chunk]:
    """Split *text* into overlapping chunks of approximately *max_tokens* words.

    Uses whitespace tokenisation (word count) as a cheap proxy for token count.
    Overlap ensures continuity across chunk boundaries.
    """
    words = text.split()
    if not words:
        return []

    chunks: list[Chunk] = []
    start = 0
    idx = 0
    while start < len(words):
        end = min(start + max_tokens, len(words))
        chunk_words = words[start:end]
        chunk_text = " ".join(chunk_words)
        source_offset = len(" ".join(words[:start]))
        chunks.append(Chunk(text=chunk_text, index=idx, source_offset=source_offset))
        idx += 1
        step = max_tokens - overlap_tokens
        if step <= 0:
            step = max_tokens
        start += step
    return chunks


def extract_text(filename: str, raw: bytes, mime_type: str) -> str:
    """Extract plain text from an uploaded file.

    Supports:
      - text/plain, text/markdown: decode as UTF-8
      - application/pdf: extract via pypdf (optional dependency)

    Raises ValueError for unsupported types.
    """
    if mime_type in ("text/plain", "text/markdown", "text/x-markdown"):
        return raw.decode("utf-8", errors="replace")

    if mime_type == "application/pdf" or filename.lower().endswith(".pdf"):
        try:
            from pypdf import PdfReader  # type: ignore[import-untyped]
        except ImportError as e:
            raise ValueError(
                "PDF ingestion requires the 'pypdf' package. "
                "Install with: pip install pypdf"
            ) from e
        import io

        reader = PdfReader(io.BytesIO(raw))
        pages: list[str] = []
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                pages.append(page_text)
        return "\n\n".join(pages)

    raise ValueError(f"Unsupported document type: {mime_type} ({filename})")


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class DocumentIngestor:
    """Manages document ingestion into the knowledge tables."""

    def __init__(self, db_path: Path = config.MEMORY_DB_PATH) -> None:
        self.db_path = db_path

    def ingest(
        self,
        filename: str,
        raw: bytes,
        mime_type: str,
    ) -> dict[str, Any]:
        """Ingest a document: extract text, chunk, and store.

        Returns metadata about the ingested source.
        """
        if len(raw) > config.KNOWLEDGE_MAX_UPLOAD_BYTES:
            raise ValueError(
                f"File too large: {len(raw)} bytes "
                f"(max {config.KNOWLEDGE_MAX_UPLOAD_BYTES})"
            )

        text = extract_text(filename, raw, mime_type)
        if not text.strip():
            raise ValueError("Document contains no extractable text")

        doc_hash = _content_hash(text)
        chunks = chunk_text(
            text,
            max_tokens=config.KNOWLEDGE_CHUNK_MAX_TOKENS,
            overlap_tokens=config.KNOWLEDGE_CHUNK_OVERLAP_TOKENS,
        )

        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            # Check for duplicate
            existing = conn.execute(
                "SELECT id FROM knowledge_sources WHERE content_hash = ?",
                (doc_hash,),
            ).fetchone()
            if existing:
                return {
                    "source_id": existing["id"],
                    "filename": filename,
                    "chunks": 0,
                    "duplicate": True,
                }

            now = datetime.now(timezone.utc).isoformat()
            cursor = conn.execute(
                "INSERT INTO knowledge_sources "
                "(filename, mime_type, content_hash, chunk_count, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (filename, mime_type, doc_hash, len(chunks), now),
            )
            source_id = cursor.lastrowid

            for chunk in chunks:
                conn.execute(
                    "INSERT INTO knowledge_chunks "
                    "(source_id, chunk_index, text_content, source_offset) "
                    "VALUES (?, ?, ?, ?)",
                    (source_id, chunk.index, chunk.text, chunk.source_offset),
                )

        return {
            "source_id": source_id,
            "filename": filename,
            "chunks": len(chunks),
            "duplicate": False,
        }

    def replace(self, filename: str, raw: bytes, mime_type: str) -> dict[str, Any]:
        """Keep *filename* in the knowledge tables as *raw* says it is now: the
        same text is left alone (``unchanged``); a changed text replaces every
        earlier source of that name, chunks and all. For documents a producer
        keeps current, as an upload is not (2026-11-13: GAGOS's own docs)."""
        text = extract_text(filename, raw, mime_type)
        doc_hash = _content_hash(text)
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, content_hash FROM knowledge_sources WHERE filename = ?",
                (filename,),
            ).fetchall()
        if len(rows) == 1 and rows[0]["content_hash"] == doc_hash:
            return {"source_id": rows[0]["id"], "filename": filename, "unchanged": True}
        for row in rows:
            self.delete_source(row["id"])
        return {**self.ingest(filename, raw, mime_type), "unchanged": False}

    def list_sources(self) -> list[dict[str, Any]]:
        """List all ingested document sources."""
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, filename, mime_type, chunk_count, created_at "
                "FROM knowledge_sources ORDER BY id DESC"
            ).fetchall()
        return [
            {
                "id": row["id"],
                "filename": row["filename"],
                "mime_type": row["mime_type"],
                "chunk_count": row["chunk_count"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def delete_source(self, source_id: int) -> bool:
        """Delete a knowledge source and its chunks. Returns True if found."""
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            existing = conn.execute(
                "SELECT id FROM knowledge_sources WHERE id = ?", (source_id,)
            ).fetchone()
            if not existing:
                return False
            conn.execute(
                "DELETE FROM knowledge_chunks WHERE source_id = ?", (source_id,)
            )
            conn.execute("DELETE FROM knowledge_sources WHERE id = ?", (source_id,))
        return True

    def search_chunks(self, query: str, *, limit: int = 5) -> list[str]:
        """Keyword search over knowledge chunks for CRAG integration.

        Chunks holding more of the question's words come first. Every word gets
        its own parameter: until 2026-12-22 only the first five did, so any
        longer question raised and was answered without the documents. A future
        version could use FAISS vector search on chunk embeddings.
        """
        init_memory_db(self.db_path)
        words = re.findall(r"[a-z0-9_-]{3,}", query.lower())
        keywords = [w for w in dict.fromkeys(words) if w not in _COMMON_WORDS][:12]
        if not keywords:
            return []

        hits = " + ".join("(LOWER(text_content) LIKE ?)" for _ in keywords)
        params = [f"%{kw}%" for kw in keywords]

        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                f"SELECT text_content, {hits} AS hits "  # noqa: S608
                "FROM knowledge_chunks WHERE hits > 0 "
                "ORDER BY hits DESC, id LIMIT ?",
                (*params, limit),
            ).fetchall()
        return [row["text_content"] for row in rows]
