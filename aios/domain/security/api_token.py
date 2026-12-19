"""Durable rotation state for the shared API bearer token.

Digest-only: the raw token is never stored, only its SHA-256 hash. The
previous token stays valid until ``previous_expires_at`` so an
already-running process holding the old value is not broken the instant a
new one is issued -- it has a bounded grace period to pick up the new value.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class ApiTokenRotationState:
    current_token_digest: str
    current_issued_at: float
    previous_token_digest: Optional[str] = None
    previous_expires_at: Optional[float] = None
    # Every token an EARLIER rotation superseded, as (digest, grace_expires_at).
    # `previous_*` only remembers the latest one, so without this a second
    # rotation forgets the first superseded token (the env token) and it
    # authenticates again. Once retired, a token stays retired.
    retired: Tuple[Tuple[str, float], ...] = ()


__all__ = ["ApiTokenRotationState"]
