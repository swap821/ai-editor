"""Embedding model + FAISS vector index for the semantic memory layer.

Two collaborators live here:

* :class:`EmbeddingModel` — a thread-safe lazy singleton around a
  sentence-transformers encoder. The ~90 MB ``all-MiniLM-L6-v2`` weights are
  loaded on first use (not at import), so importing this module stays cheap and
  test collection is fast. Embeddings are L2-normalised, so inner product
  equals cosine similarity.

* :class:`VectorIndex` — a persistent HNSW FAISS index wrapped in an
  ``IndexIDMap`` so each vector is bound explicitly to its owning
  ``semantic_memory.id``. This removes the fragile positional coupling the
  legacy implementation relied on (where the FAISS ordinal was assumed to equal
  the SQLite row id). Inner-product metric over normalised vectors means search
  scores ARE cosine similarities in ``[-1, 1]``.
"""

from __future__ import annotations

import os
import tempfile
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Sequence, Union

import faiss
import numpy as np

from aios import config

#: HNSW neighbour count (graph connectivity). 32 matches the legacy index.
_HNSW_M: int = 32
#: Build-time and query-time search breadth (higher = more accurate, slower).
_HNSW_EF_CONSTRUCTION: int = 200
_HNSW_EF_SEARCH: int = 128


@dataclass
class _CachedEmbeddingLoad:
    busy: bool = False


_cached_embedding_loads: ContextVar[_CachedEmbeddingLoad | None] = ContextVar(
    "cached_embedding_loads",
    default=None,
)


def cached_embedding_loads_enabled() -> bool:
    return _cached_embedding_loads.get() is not None


@contextmanager
def cached_embedding_loads() -> Iterator[_CachedEmbeddingLoad]:
    """Allow encoder construction from already available files during Local-only Work."""
    scope = _CachedEmbeddingLoad()
    token = _cached_embedding_loads.set(scope)
    try:
        yield scope
    finally:
        _cached_embedding_loads.reset(token)


class EmbeddingModelBusy(RuntimeError):
    """The optional encoder is still being initialized by another request."""


class EmbeddingModel:
    """Thread-safe lazy singleton wrapping a sentence-transformers encoder."""

    _instance: Optional["EmbeddingModel"] = None
    _lock: threading.Lock = threading.Lock()

    def __init__(self) -> None:
        cached_only = cached_embedding_loads_enabled()
        if cached_only:
            from huggingface_hub import constants as hub_constants

            # Recent Hub clients can fetch an agent registry while building
            # headers, before honoring local_files_only. Opt this process out
            # of optional SDK telemetry without changing model download policy.
            hub_constants.HF_HUB_DISABLE_TELEMETRY = True

        # Imported lazily so that importing this module does not pull in torch.
        from sentence_transformers import SentenceTransformer

        if cached_only:
            self._model = SentenceTransformer(
                config.EMBEDDING_MODEL, local_files_only=True
            )
        else:
            self._model = SentenceTransformer(config.EMBEDDING_MODEL)
        self.dim: int = config.EMBEDDING_DIM

    @classmethod
    def instance(cls) -> "EmbeddingModel":
        """Return the singleton without making Local-only wait for another load."""
        ready = cls._instance
        if ready is not None:
            return ready
        scope = _cached_embedding_loads.get()
        if not cls._lock.acquire(blocking=scope is None):
            ready = cls._instance
            if ready is not None:
                return ready
            if scope is not None:
                scope.busy = True
            raise EmbeddingModelBusy(
                "The local embedding encoder is still initializing"
            )
        try:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance
        finally:
            cls._lock.release()

    def encode(self, texts: Union[str, Sequence[str]]) -> np.ndarray:
        """Encode text(s) into L2-normalised float32 embeddings.

        Args:
            texts: A single string or a sequence of strings.

        Returns:
            A ``(n, dim)`` float32 array of unit-norm row vectors, where ``n``
            is 1 for a single string input.
        """
        batch = [texts] if isinstance(texts, str) else list(texts)
        vectors = self._model.encode(batch, normalize_embeddings=True)
        return np.asarray(vectors, dtype="float32")


class VectorIndex:
    """Persistent FAISS HNSW index mapping vector ids to ``semantic_memory.id``.

    Loaded from :data:`aios.config.FAISS_INDEX_PATH` if present, otherwise
    created empty. Not internally locked: callers that mutate it concurrently
    must serialise access and reload after acquiring their cross-process lock.
    """

    def __init__(
        self,
        path: Path = config.FAISS_INDEX_PATH,
        dim: int = config.EMBEDDING_DIM,
    ) -> None:
        self.path: Path = path
        self.dim: int = dim
        self._lock = threading.RLock()
        self._index = self._load_or_create()
        self._loaded_mtime_ns = self._mtime_ns()

    def _mtime_ns(self) -> Optional[int]:
        """Current durable index timestamp, or ``None`` when it does not exist."""
        try:
            return self.path.stat().st_mtime_ns
        except FileNotFoundError:
            return None

    def _load_or_create(self) -> "faiss.Index":
        """Read the index from disk, or build a fresh empty IDMap+HNSW index."""
        if self.path.exists():
            return faiss.read_index(str(self.path))
        base = faiss.IndexHNSWFlat(self.dim, _HNSW_M, faiss.METRIC_INNER_PRODUCT)
        base.hnsw.efConstruction = _HNSW_EF_CONSTRUCTION
        base.hnsw.efSearch = _HNSW_EF_SEARCH
        return faiss.IndexIDMap(base)

    def add(self, vector_id: int, vector: np.ndarray) -> None:
        """Add one ``dim``-length vector under an explicit integer id."""
        row = np.ascontiguousarray(vector.reshape(1, -1), dtype="float32")
        ids = np.asarray([vector_id], dtype="int64")
        with self._lock:
            self._index.add_with_ids(row, ids)

    def _new_empty_index(self) -> "faiss.Index":
        """Build a fresh empty IDMap+HNSW index with the same parameters."""
        base = faiss.IndexHNSWFlat(self.dim, _HNSW_M, faiss.METRIC_INNER_PRODUCT)
        base.hnsw.efConstruction = _HNSW_EF_CONSTRUCTION
        base.hnsw.efSearch = _HNSW_EF_SEARCH
        return faiss.IndexIDMap(base)

    def remove(self, vector_ids: Sequence[int]) -> None:
        """Remove the vectors with the given integer ids from the index.

        Rebuilds the index from the surviving rows because the FAISS build used
        here does not implement ``IndexIDMap.remove_ids``. Silently ignores ids
        that do not exist. No-op if the index is empty or *vector_ids* is empty.
        """
        if not vector_ids or self.size == 0:
            return
        remove_set = {int(v) for v in vector_ids}
        with self._lock:
            old_id_map = faiss.vector_to_array(self._index.id_map)
            keep = [
                (int(vid), ordinal)
                for ordinal, vid in enumerate(old_id_map)
                if int(vid) not in remove_set
            ]
            if len(keep) == len(old_id_map):
                return
            new_index = self._new_empty_index()
            if keep:
                base = self._index.index
                vectors: list[np.ndarray] = []
                ids: list[int] = []
                for vid, ordinal in keep:
                    try:
                        vectors.append(base.reconstruct(ordinal))
                        ids.append(vid)
                    except Exception:  # noqa: BLE001 - skip unrecoverable rows
                        continue
                if vectors:
                    new_index.add_with_ids(
                        np.asarray(vectors, dtype="float32"),
                        np.asarray(ids, dtype="int64"),
                    )
            self._index = new_index
            self._loaded_mtime_ns = self._mtime_ns()

    def rebuild_without(self, vector_ids: Sequence[int]) -> None:
        """Persist a fresh index that omits the given ids.

        This is a convenience wrapper for compaction callers: it removes the ids
        and flushes the index atomically.
        """
        self.remove(vector_ids)
        self.persist()

    def reload(self) -> None:
        """Reload the latest durable index while the caller holds its write lock."""
        with self._lock:
            self._index = self._load_or_create()
            self._loaded_mtime_ns = self._mtime_ns()

    def _refresh_if_changed(self) -> None:
        """Make long-lived readers observe an index persisted by another process."""
        if self._mtime_ns() != self._loaded_mtime_ns:
            self.reload()

    def search(self, query_vector: np.ndarray, k: int) -> list[tuple[int, float]]:
        """Return up to ``k`` ``(semantic_memory.id, cosine_similarity)`` pairs.

        Returns an empty list when the index is empty. Sentinel ids of ``-1``
        (FAISS "no result") are filtered out.
        """
        with self._lock:
            self._refresh_if_changed()
            if self.size == 0 or k <= 0:
                return []
            query = np.ascontiguousarray(query_vector.reshape(1, -1), dtype="float32")
            scores, ids = self._index.search(query, min(k, self.size))
            return [
                (int(idx), float(score))
                for idx, score in zip(ids[0], scores[0])
                if idx != -1
            ]

    def persist(self) -> None:
        """Atomically flush the index to its on-disk path."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # A name of its own: two processes wrote into one file before.
            fd, name = tempfile.mkstemp(
                prefix=f"{self.path.name}.", suffix=".tmp", dir=self.path.parent
            )
            os.close(fd)
            try:
                faiss.write_index(self._index, name)
                os.replace(name, self.path)
            finally:
                Path(name).unlink(missing_ok=True)
            self._loaded_mtime_ns = self._mtime_ns()

    @property
    def size(self) -> int:
        """Number of vectors currently stored in the index."""
        with self._lock:
            return int(self._index.ntotal)
