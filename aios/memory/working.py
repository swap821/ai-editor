"""L1 Working memory: in-process, session-scoped, RAM-only state.

Per the blueprint, working memory is a ``RAM dict`` with a ``Session`` TTL: it
holds the active task context, tool variables, and conversation history for the
life of the process and is never persisted. This implementation is thread-safe
so concurrent agent loops can share one instance.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any, Optional
from aios.memory.construction_ledger import record_construction

_LOCAL_EXCHANGE_LIMIT = 24
_LOCAL_HISTORY_CHARS = 12_000


class WorkingMemory:
    """Session-scoped key/value store plus an ordered conversation buffer."""

    def __init__(self) -> None:
        record_construction("WorkingMemory")
        self._kv: dict[str, dict[str, Any]] = defaultdict(dict)
        self._history: dict[str, list[dict[str, str]]] = defaultdict(list)
        #: session -> thread ("work", "chat") -> its finished exchanges.
        self._local_exchanges: dict[str, dict[str, list[tuple[str, str]]]] = {}
        self._lock = threading.RLock()

    def set(self, session_id: str, key: str, value: Any) -> None:
        """Store *value* under *key* for *session_id*."""
        with self._lock:
            self._kv[session_id][key] = value

    def get(self, session_id: str, key: str, default: Optional[Any] = None) -> Any:
        """Return the value for *key* in *session_id*, or *default* if absent."""
        with self._lock:
            return self._kv.get(session_id, {}).get(key, default)

    def append_message(self, session_id: str, role: str, content: str) -> None:
        """Append a turn to the session's in-memory conversation buffer."""
        with self._lock:
            self._history[session_id].append({"role": role, "content": content})

    def history(self, session_id: str) -> list[dict[str, str]]:
        """Return a shallow copy of the session's conversation buffer."""
        with self._lock:
            return list(self._history.get(session_id, []))

    def append_local_exchange(
        self, session_id: str, prompt: str, answer: str, *, thread: str = "work"
    ) -> None:
        """Retain a complete local exchange within its thread's context budget."""
        size = len(prompt) + len(answer)
        if size > _LOCAL_HISTORY_CHARS or not prompt.strip() or not answer.strip():
            return
        with self._lock:
            threads = self._local_exchanges.setdefault(session_id, {})
            retained = threads.setdefault(thread, [])
            retained.append((prompt, answer))
            total = sum(len(question) + len(reply) for question, reply in retained)
            while total > _LOCAL_HISTORY_CHARS or len(retained) > _LOCAL_EXCHANGE_LIMIT:
                oldest_prompt, oldest_answer = retained.pop(0)
                total -= len(oldest_prompt) + len(oldest_answer)

    def local_history(
        self, session_id: str, *, thread: str = "work"
    ) -> list[dict[str, str]]:
        """Return a thread's complete pairs, for a local model only: Local-only
        Work reads "work", the signed-in chat "chat", neither the other's."""
        with self._lock:
            threads = self._local_exchanges.get(session_id, {})
            exchanges = tuple(threads.get(thread, ()))
        messages = []
        for prompt, answer in exchanges:
            messages.extend(
                (
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": answer},
                )
            )
        return messages

    def clear(self, session_id: str) -> None:
        """Drop all working state for a single session."""
        with self._lock:
            self._kv.pop(session_id, None)
            self._history.pop(session_id, None)
            self._local_exchanges.pop(session_id, None)

    def sessions(self) -> list[str]:
        """Return the ids of all sessions with live working state."""
        with self._lock:
            return list({*self._kv, *self._history, *self._local_exchanges})
