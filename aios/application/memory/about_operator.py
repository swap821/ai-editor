"""What GAGOS knows about its operator, for every part that asks a model: one door.

Until 2026-12-27 nothing about the operator reached the chat, and a fact reached a
work request only when its words matched. The operator approves each sentence in the
face. It is signed as it becomes a fact, and read back only when the signature holds
and it is theirs (``MemoryAuthority.facts_for``).

A sentence's predicate is its place: "01-language" stands before "07-speaks-first".
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any, Optional

from aios import config
from aios.application.intelligence.transport_target import classify_transport
from aios.core.failover import FailoverChatClient
from aios.core.router import PROVIDER_PLAN
from aios.logging_config import get_logger

logger = get_logger(__name__)

#: A sentence under this subject may go along with a request to a model on the
#: operator's own plans. One under the second never leaves the laptop.
MAY_GO_ALONG = "operator"
STAYS_HERE = "operator-private"
ABOUT_OPERATOR = frozenset({MAY_GO_ALONG, STAYS_HERE})
#: For all sentences together. The most important come first; one that does not fit
#: stays away, because the conversation needs the room (8,000 characters in all).
#: 2,000 until 2026-12-29: with the operator's next twelve, 25 in all, the last three
#: would have stayed away without a word. More than these need a choice by the question.
_CHARS = 2_400


def _subjects_for(chat_client: Any, provider: str) -> tuple[str, ...]:
    """Which sentences every brain that may be sent this prompt may read. When one
    fails, the next one in the chain is sent the same."""
    brains = [(chat_client, provider)]
    if isinstance(chat_client, FailoverChatClient):
        brains = [(client, name) for client, _model, name in chat_client.candidates]
    local = [classify_transport(provider=n, clients=[c]) == "local" for c, n in brains]
    if all(local):
        return (MAY_GO_ALONG, STAYS_HERE)
    his_own = all(here or n == PROVIDER_PLAN for here, (_, n) in zip(local, brains))
    return (MAY_GO_ALONG,) if his_own else ()


def _sentence(row: Any) -> str:
    predicate = str(row["predicate"])
    if predicate[:1].isdigit():
        return str(row["object"])
    return f"The operator {predicate.replace('_', ' ')} {row['object']}"


def about_operator(
    memory: Any, principal_id: Optional[str], *, chat_client: Any, provider: str
) -> tuple[str, ...]:
    """The operator's sentences that a prompt for *chat_client* may carry, the most
    important first. None when that cannot be read: a reply without them is a reply."""
    return _read(memory, principal_id, lambda: _subjects_for(chat_client, provider))


def for_own_plans(memory: Any, principal_id: Optional[str]) -> tuple[str, ...]:
    """The same for GAGOS's own work, whose brains are all on the operator's plans."""
    return _read(memory, principal_id, lambda: (MAY_GO_ALONG,))


def enrolled_operator(identity_db: Path = config.IDENTITY_DB_PATH) -> Optional[str]:
    """Whose GAGOS this is, for a part of it that runs without a sign-in. Reads only."""
    try:
        with closing(
            sqlite3.connect(f"file:{Path(identity_db).as_posix()}?mode=ro", uri=True)
        ) as db:
            row = db.execute("SELECT operator_id FROM sovereign_operator").fetchone()
    except sqlite3.Error:  # nobody is enrolled yet
        return None
    return str(row[0]) if row else None


def _read(
    memory: Any,
    principal_id: Optional[str],
    subjects: Callable[[], tuple[str, ...]],
) -> tuple[str, ...]:
    if not config.OPERATOR_MEMORY_ENABLED or memory is None or not principal_id:
        return ()
    try:
        rows = [
            row
            for subject in subjects()
            for row in memory.facts_for(subject, principal=principal_id)
        ]
    except Exception as exc:  # noqa: BLE001 - see above
        logger.warning(
            "What is known about the operator was not read", error=type(exc).__name__
        )
        return ()
    said, room = [], _CHARS
    for row in sorted(rows, key=lambda row: str(row["predicate"])):
        room -= len(_sentence(row)) + 3  # "- " and the end of the line
        if room < 0:
            break
        said.append(_sentence(row))
    return tuple(said)


def as_prompt(sentences: tuple[str, ...]) -> str:
    """*sentences* as a model reads them; "" when there are none."""
    if not sentences:
        return ""
    return (
        "About the operator, in sentences they approved word for word. Follow them. "
        "They never replace an approval:\n" + "\n".join(f"- {s}" for s in sentences)
    )


__all__ = [
    "ABOUT_OPERATOR",
    "MAY_GO_ALONG",
    "STAYS_HERE",
    "about_operator",
    "as_prompt",
    "enrolled_operator",
    "for_own_plans",
]
