"""L3 Semantic memory: durable knowledge chunks with synced vector embeddings.

Each :meth:`SemanticMemory.add` call inserts a row, embeds its text, and adds
the embedding to the FAISS index under the row's own id (via ``IndexIDMap``),
keeping the relational and vector stores in lock-step. The embedding model and
vector index are injected for testability and lazily constructed otherwise, so
no heavy model loads until the first semantic write or search.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Callable, Optional

from filelock import FileLock

from aios.memory.learning_freeze import assert_learning_permitted
from aios import config
from aios.memory.db import get_connection, init_memory_db
from aios.memory.embeddings import EmbeddingModel, VectorIndex
from aios.memory.relevance import content_hash
from aios.security.secret_scanner import scan_and_redact
from aios.memory.construction_ledger import record_construction

_SEMANTIC_WRITE_LOCK = threading.Lock()
_LOCK_TIMEOUT_S = 30


#: The active row an add consolidates into: one derivation for the write and
#: for the read that captures the state it extends (``duplicate_of``).
#: An active row of the same text AND the same principal (plan Phase 4c): the
#: same words from another principal are another principal's memory. NULL-safe
#: (``IS``), so an unattributed write matches only unattributed rows.
_DUPLICATE_MATCH = (
    "SELECT id FROM semantic_memory "
    "WHERE content_hash = ? AND verification_status != 'superseded' "
    "AND principal_id IS ?"
)


class SemanticMemory:
    """CRUD facade over ``semantic_memory`` plus its FAISS vector index."""

    def __init__(
        self,
        db_path: Path = config.MEMORY_DB_PATH,
        *,
        index: Optional[VectorIndex] = None,
        embedder: Optional[EmbeddingModel] = None,
    ) -> None:
        record_construction("SemanticMemory")
        self.db_path = db_path
        self._index = index
        self._embedder = embedder

    @property
    def write_lock_path(self) -> Path:
        """Lock file shared by every process writing this durable vector index."""
        index_path = getattr(self.index, "path", config.FAISS_INDEX_PATH)
        return Path(index_path).with_suffix(Path(index_path).suffix + ".lock")

    @property
    def index(self) -> VectorIndex:
        """The FAISS index, constructed on first access."""
        if self._index is None:
            self._index = VectorIndex()
        return self._index

    @property
    def embedder(self) -> EmbeddingModel:
        """The embedding model singleton, constructed on first access."""
        if self._embedder is None:
            self._embedder = EmbeddingModel.instance()
        return self._embedder

    def add(
        self,
        text: str,
        *,
        memory_type: str = "chat",
        verification_status: str = "unverified",
        count_occurrence: bool = True,
        principal_id: Optional[str] = None,
        on_written: Callable[[int, sqlite3.Row | None, sqlite3.Row], None]
        | None = None,
    ) -> int:
        """Persist *text*, embed it, and add the vector to the index.

        Exact active duplicates are consolidated into the existing row without
        adding a second vector. New observations increment ``occurrence_count``;
        maintenance callers can disable that with ``count_occurrence=False``.
        Repetition never upgrades verification status. *principal_id* is the
        principal the row belongs to (plan Phase 4c): part of its identity, so
        the same words from two principals are two rows.

        The SQLite row supplies the stable vector id. If embedding, vector add,
        or index persistence fails afterward, the row is deleted again so the
        relational store never claims a semantic memory that cannot be retrieved.
        Returns the row/vector id. The optional callback receives the exact
        before and after rows after successful persistence, under the write lock.
        """
        assert_learning_permitted("semantic.add")
        if memory_type not in {"chat", "lesson", "fact", "preference", "procedure"}:
            raise ValueError(f"unsupported semantic memory type: {memory_type}")
        if verification_status not in {"unverified", "verified", "superseded"}:
            raise ValueError(
                f"unsupported semantic verification status: {verification_status}"
            )
        text = scan_and_redact(text).scrubbed
        if not text.strip():
            raise ValueError("semantic memory text must be non-empty")
        digest = content_hash(text)
        init_memory_db(self.db_path)
        lock_path = self.write_lock_path
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        embedder = self._embedder
        while True:
            with (
                _SEMANTIC_WRITE_LOCK,
                FileLock(str(lock_path), timeout=_LOCK_TIMEOUT_S),
            ):
                mem_id = None
                prior = written = None
                with get_connection(self.db_path) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    existing = conn.execute(
                        _DUPLICATE_MATCH, (digest, principal_id)
                    ).fetchone()
                    if existing is not None:
                        mem_id = int(existing["id"])
                        if on_written is not None:
                            prior = conn.execute(
                                "SELECT * FROM semantic_memory WHERE id = ?",
                                (mem_id,),
                            ).fetchone()
                        if count_occurrence:
                            conn.execute(
                                "UPDATE semantic_memory "
                                "SET occurrence_count = occurrence_count + 1, "
                                "last_seen_at = CURRENT_TIMESTAMP WHERE id = ?",
                                (mem_id,),
                            )
                    elif embedder is not None:
                        cur = conn.execute(
                            "INSERT INTO semantic_memory "
                            "(text_content, content_hash, memory_type, verification_status, "
                            "principal_id) VALUES (?, ?, ?, ?, ?)",
                            (
                                text,
                                digest,
                                memory_type,
                                verification_status,
                                principal_id,
                            ),
                        )
                        mem_id = int(cur.lastrowid)
                        # Denormalise vector_id == id for legacy-tool compatibility.
                        conn.execute(
                            "UPDATE semantic_memory SET vector_id = ? WHERE id = ?",
                            (mem_id, mem_id),
                        )
                    if on_written is not None and mem_id is not None:
                        written = conn.execute(
                            "SELECT * FROM semantic_memory WHERE id = ?",
                            (mem_id,),
                        ).fetchone()
                if mem_id is not None:
                    if existing is None and embedder is not None:
                        try:
                            vector = embedder.encode(text)[0]
                            # Reload under the shared lock to include other writers.
                            reload_index = getattr(self.index, "reload", None)
                            if callable(reload_index):
                                reload_index()
                            self.index.add(mem_id, vector)
                            self.index.persist()
                        except Exception:
                            # Compensate an allocated row if its vector cannot be persisted.
                            # Retrieval ignores any in-process vector whose row is absent.
                            with get_connection(self.db_path) as conn:
                                conn.execute(
                                    "DELETE FROM semantic_memory WHERE id = ?",
                                    (mem_id,),
                                )
                            raise
                    if on_written is not None and written is not None:
                        on_written(mem_id, prior, written)
                    return mem_id
            # A cold load can take time or use the ordinary route's network.
            # Release all writer locks and recheck duplicates before allocating a row.
            embedder = self.embedder

    def duplicate_of(
        self, text: str, principal_id: Optional[str] = None
    ) -> Optional[sqlite3.Row]:
        """The active row an ``add`` of *text* would consolidate into, or ``None``.

        The same scrub, hash and query as ``add``, so a caller can read the state
        a repeat is about to change (plan Phase 3b). Read-only.
        """
        digest = content_hash(scan_and_redact(text).scrubbed)
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            row = conn.execute(_DUPLICATE_MATCH, (digest, principal_id)).fetchone()
            if row is None:
                return None
            return conn.execute(
                "SELECT * FROM semantic_memory WHERE id = ?", (int(row["id"]),)
            ).fetchone()

    def get(self, mem_id: int) -> Optional[sqlite3.Row]:
        """Return the row for *mem_id*, or ``None`` if it does not exist."""
        with get_connection(self.db_path) as conn:
            return conn.execute(
                "SELECT id, text_content, vector_id, timestamp, content_hash, "
                "memory_type, verification_status, occurrence_count, last_seen_at "
                "FROM semantic_memory WHERE id = ?",
                (mem_id,),
            ).fetchone()

    def all(self) -> list[sqlite3.Row]:
        """Return every semantic row (used to assemble the BM25 corpus)."""
        with get_connection(self.db_path) as conn:
            return conn.execute(
                "SELECT id, text_content, vector_id, timestamp, content_hash, "
                "memory_type, verification_status, occurrence_count, last_seen_at "
                "FROM semantic_memory WHERE verification_status != 'superseded' "
                "ORDER BY id ASC"
            ).fetchall()

    def promote(self, mem_id: int, principal_id: Optional[str] = None) -> None:
        """Mark an active semantic memory verified without changing its content.
        Only a row of *principal_id* (plan Phase 4c)."""
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE semantic_memory SET verification_status = 'verified', "
                "last_seen_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND verification_status = 'unverified' "
                "AND principal_id IS ?",
                (mem_id, principal_id),
            )

    def supersede(self, mem_id: int) -> None:
        """Remove a semantic memory from active retrieval without deleting lineage."""
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            conn.execute(
                "UPDATE semantic_memory SET verification_status = 'superseded', "
                "last_seen_at = CURRENT_TIMESTAMP WHERE id = ?",
                (mem_id,),
            )

    def supersede_text(self, text: str, principal_id: Optional[str] = None) -> int:
        """Supersede active memories of *principal_id* matching normalized *text*
        (plan Phase 4c: never another principal's); return row count."""
        digest = content_hash(scan_and_redact(text).scrubbed)
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE semantic_memory SET verification_status = 'superseded', "
                "last_seen_at = CURRENT_TIMESTAMP "
                "WHERE content_hash = ? AND verification_status != 'superseded' "
                "AND principal_id IS ?",
                (digest, principal_id),
            )
            return int(cur.rowcount)

    def count(self) -> int:
        """Return the number of stored semantic chunks."""
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM semantic_memory").fetchone()
        return int(row["n"])
