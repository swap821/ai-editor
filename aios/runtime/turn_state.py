"""Process-local context for a paused generation, keyed by its next approval.

The tail is model context. The grant IDs reference already-consumed capabilities
and must be revalidated by the authority before use. Neither is sent to the
client. If this state is absent or expires, a successfully redeemed capability
can still apply its own exact action without the earlier context or grants.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from aios import config


@dataclass(frozen=True)
class TurnContinuation:
    tail: list[dict[str, Any]]
    grant_ids: tuple[str, ...]


class TurnStateStore:
    """Thread-safe, expiring, single-use state for each pending approval."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._store: dict[tuple[str, str], tuple[TurnContinuation, float]] = {}

    def _timeout_s(self) -> float:
        # Resolved FRESH on every call (never cached as a constructor default or
        # module-level constant) so a test's ``monkeypatch.setattr(config,
        # "YELLOW_APPROVAL_TIMEOUT_MS", ...)`` actually takes effect -- the exact
        # staleness trap already present in ApprovalStore.__init__'s default arg.
        return max(config.YELLOW_APPROVAL_TIMEOUT_MS, 1) / 1000.0

    def _sweep_locked(self) -> None:
        """Drop expired entries. Caller must hold ``self._lock``."""
        now = self._clock()
        expired = [key for key, (_, exp) in self._store.items() if exp <= now]
        for key in expired:
            del self._store[key]

    def stash(
        self,
        session_id: str,
        tail: list[dict[str, Any]],
        *,
        approval_digest: str,
        grant_ids: tuple[str, ...] = (),
    ) -> None:
        expires_at = self._clock() + self._timeout_s()
        with self._lock:
            self._sweep_locked()
            self._store[session_id, approval_digest] = (
                TurnContinuation(list(tail), grant_ids),
                expires_at,
            )

    def take(self, session_id: str, *, approval_digest: str) -> TurnContinuation | None:
        with self._lock:
            self._sweep_locked()
            entry = self._store.pop((session_id, approval_digest), None)
            return entry[0] if entry is not None else None

    def clear(self, session_id: str) -> None:
        """Discard any stashed tail for ``session_id`` without returning it."""
        with self._lock:
            for key in [key for key in self._store if key[0] == session_id]:
                del self._store[key]


#: Module-level singleton, matching the codebase's established convention for
#: this durability class (see ``ApprovalStore``/``_APPROVALS`` in
#: ``aios/api/main.py``, plus ``_bedrock_lock``/``_gemini_lock``).
_TURN_STATE = TurnStateStore()


def stash(
    session_id: str,
    tail: list[dict[str, Any]],
    *,
    approval_digest: str,
    grant_ids: tuple[str, ...] = (),
) -> None:
    _TURN_STATE.stash(
        session_id, tail, approval_digest=approval_digest, grant_ids=grant_ids
    )


def take(session_id: str, *, approval_digest: str) -> TurnContinuation | None:
    return _TURN_STATE.take(session_id, approval_digest=approval_digest)


def clear(session_id: str) -> None:
    _TURN_STATE.clear(session_id)
