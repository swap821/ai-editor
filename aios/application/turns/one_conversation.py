"""One conversation for the chat box (2026-12-23).

The face sends a question to the chat and a request to Work, and each kept its own
thread: right after GAGOS had made a file, the chat said it had made nothing, and
"write it" reached Work without a word of what "it" was. The chat's thread is now
the conversation. Work adds what it did, and reads its newest part when a request
refers to it. It stays in memory, screened, and is read by a model on this
machine only.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

#: What Work reads of it: enough for "write it", little enough for a small model.
_EXCHANGES = 2
_CHARS = 2_000
#: What is kept of a work answer. A longer one would not be kept at all.
_ANSWER_CHARS = 2_000

_DID = {"create_file": "created", "edit_file": "changed"}
_CHECKS = {
    "passed": "Its test passed.",
    "failed": "Its test failed.",
    "none": "It was not checked by a test.",
}


_BEFORE = "it|them|these|those|that|this|the same|isko|isse|usko|wahi|yahi|yeh|woh"
#: "write it", "make that shorter": what is meant follows the first verb.
_AT_ONCE = re.compile(
    rf"\W*(?:(?:please|ok|okay|yes|now)\W+)*\w+\W+(?:{_BEFORE})\b", re.I
)
#: "write a test for it". Not "write a function that adds": there it means itself.
_LATER = re.compile(
    r"\b(?:it|them|isko|isse|usko|wahi|yahi)\b|\b(?:that|this|these|those)\W*$", re.I
)


def refers_back(request: str) -> bool:
    """Whether a short work request means something said before it.

    Only then does it get the chat. Measured with the operator's local model on
    2026-12-23: with a chat in front of an ordinary request ("write a python
    program to print hello world") it only talked, 0 of 4 times it asked to write
    the file; without it 4 of 4, and 4 of 4 for "write it" with it.
    """
    request = request.strip()
    if len(request) > 120:
        return False
    short = len(request.split()) <= 8
    return bool(_AT_ONCE.match(request) or (short and _LATER.search(request)))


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


def _keep(memory: Any, session_id: str, request: str, text: str, thread: str) -> None:
    try:
        memory.record_local_conversation(session_id, request, text, thread=thread)
    except Exception as exc:  # noqa: BLE001 - the work is done and stays done
        logger.warning("Finished work was not remembered: %s", type(exc).__name__)


def remember_work(memory: Any, session_id: str, request: str, answer: str) -> None:
    """Add a finished work request and its answer to the conversation."""
    answer = answer.strip()
    if len(answer) > _ANSWER_CHARS:
        answer = answer[:_ANSWER_CHARS].rstrip() + " ..."
    if answer:
        _keep(memory, session_id, request, answer, "chat")


class FilesWritten:
    """The files one turn really wrote, taken from its own tool events.

    The chat's model is told of them as a fact. A note in the answer was not enough:
    right after the file was made it said "I can't create files" (2026-12-23).
    """

    def __init__(self) -> None:
        self._asked: dict[str, tuple[str, str]] = {}
        self._written: list[tuple[str, str]] = []

    def see(self, event: dict[str, Any]) -> None:
        """Note a write that was carried out: the call names the file, and only a
        result that was not blocked says that it happened."""
        done = _DID.get(str(event.get("tool")))
        if done is None:
            return
        call = str(event.get("id"))
        if event.get("type") == "tool_call":
            path = str((event.get("input") or {}).get("filepath") or "")
            self._asked[call] = (done, path)
        elif event.get("type") == "tool_result" and call in self._asked:
            write = self._asked.pop(call)
            if write[1] and write not in self._written:
                self._written.append(write)

    def remember(self, memory: Any, session_id: str, request: str, check: str) -> None:
        """Put them on the record of work done, with whether a test passed."""
        if self._written:
            files = ", ".join(f"{done} {path}" for done, path in self._written)
            _keep(memory, session_id, request, f"{files}. {_CHECKS[check]}", "done")
