"""One conversation for the chat box (2026-12-23).

The face sends a question to the chat and a request to Work, and each kept its own
thread: right after GAGOS had made a file, the chat said it had made nothing, and
"write it" reached Work without a word of what "it" was. The chat's thread is now
the conversation. Work reads its newest part and adds what it did. It stays in
memory, screened, and is read by a model on this machine only.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

#: What Work reads of it: enough for "write it", little enough for a small model.
_EXCHANGES = 2
_CHARS = 2_000
#: What is kept of a work answer. A longer one would not be kept at all.
_ANSWER_CHARS = 2_000

_DID = {"create": "created", "edit": "changed"}
_CHECKS = {
    "passed": "Its test passed.",
    "failed": "Its test failed.",
    "none": "It was not checked by a test.",
}


def chat_so_far(memory: Any, session_id: str) -> list[dict[str, str]]:
    """The newest whole exchanges of the conversation, for a work request that a
    model on this machine serves. The caller checks that."""
    try:
        messages = memory.local_conversation_history(session_id, thread="chat")
    except Exception as exc:  # noqa: BLE001 - the request still works without it
        logger.warning("The conversation so far was not read: %s", type(exc).__name__)
        return []
    newest = messages[-2 * _EXCHANGES :]
    while newest and sum(len(m["content"]) for m in newest) > _CHARS:
        newest = newest[2:]
    return newest


def remember_work(
    memory: Any,
    session_id: str,
    request: str,
    answer: str,
    writes: list[dict[str, str]],
    check: str,
) -> None:
    """Add a finished work request to the conversation: what was asked, what was
    answered, which files changed, and whether a test (*check*) passed."""
    answer = answer.strip()
    if not answer:
        return
    if len(answer) > _ANSWER_CHARS:
        answer = answer[:_ANSWER_CHARS].rstrip() + " ..."
    files = ", ".join(
        f"{_DID.get(w['action'], w['action'])} {w['filepath']}" for w in writes
    )
    note = (
        f"{answer}\n\n(I did this as a work request. "
        f"Files changed: {files or 'none'}. {_CHECKS[check]})"
    )
    try:
        memory.record_local_conversation(session_id, request, note, thread="chat")
    except Exception as exc:  # noqa: BLE001 - the work is done and stays done
        logger.warning("Finished work was not added to it: %s", type(exc).__name__)
