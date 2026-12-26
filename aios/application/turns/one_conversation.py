"""One conversation for the chat box (2026-12-23).

The face sends a question to the chat and a request to Work, and each kept its own
thread: right after GAGOS had made a file, the chat said it had made nothing, and
"write it" reached Work without a word of what "it" was. The chat's thread is now
the conversation. Work adds what it did, and reads its newest part when a request
refers to it. It stays in memory, screened. A model on this machine may read it;
of the brains elsewhere only Claude on the operator's own plan, only for such a
request, only its last two exchanges, with secrets filtered out. That is the
operator's decision of 2026-12-23.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from aios.application.intelligence.transport_target import classify_transport
from aios.core.failover import FailoverChatClient
from aios.core.router import PROVIDER_PLAN
from aios.runtime.secret_policy import SecretPolicy

logger = logging.getLogger(__name__)

#: What Work reads of it: enough for "write it", little enough for a small model.
_EXCHANGES = 2
_CHARS = 2_000
#: What is kept of a work answer. A longer one would not be kept at all.
_ANSWER_CHARS = 2_000

#: What a tool does, and which of its arguments says to what.
_DID = {
    "create_file": ("created", "filepath"),
    "edit_file": ("changed", "filepath"),
    "execute_terminal": ("ran", "command"),
}
_UNTESTED = "no test has checked it"
_VERDICTS = {"[VERIFY PASS]": "its test passed", "[VERIFY FAIL]": "its test failed"}
#: Kept of one request: enough to answer "what did you make?".
_THINGS = 5
_NAME_CHARS = 80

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


def _may_read_it(client: Any, model: str, provider: str) -> bool:
    claude = provider == PROVIDER_PLAN and str(model).startswith("claude-")
    return claude or classify_transport(provider=provider, clients=[client]) == "local"


def readers_of_the_chat(
    chat_client: Any, *, provider: str, model: str
) -> Optional[Any]:
    """*chat_client* with only the brains that may read the chat; None when it has
    none. When Claude fails, the next brain is sent the same messages: another cloud
    model must not be that next one."""
    if not isinstance(chat_client, FailoverChatClient):
        return chat_client if _may_read_it(chat_client, model, provider) else None
    keep = [member for member in chat_client.candidates if _may_read_it(*member)]
    return chat_client.narrowed(keep) if keep else None


def without_secrets(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """*messages* as they may leave this machine: scrubbed like the request itself.
    The brain's own privacy filter follows on top."""
    policy = SecretPolicy()
    return [
        {**m, "content": policy.inspect_text(m["content"]).scrubbed} for m in messages
    ]


def chat_so_far(memory: Any, session_id: str) -> list[dict[str, str]]:
    """The newest whole exchanges of the conversation, for a work request. Who may
    read them: :func:`readers_of_the_chat`."""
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


def _tests(tested: str, path: str) -> bool:
    """Whether *tested*, a file in a test command, is *path* or the test beside it."""
    folder, _, base = path.rpartition("/")
    beside = f"{folder}/test_{base}" if folder else f"test_{base}"
    for mine in (path, beside):
        long, short = sorted((mine, tested), key=len, reverse=True)
        if long == short or ("/" in short and long.endswith(f"/{short}")):
            return True
    return False


class WorkDone:
    """What one turn really did, taken from its own tool events.

    The chat's model is told of it as a fact. A note in the answer was not enough:
    right after the file was made it said "I can't create files" (2026-12-23).
    """

    def __init__(self) -> None:
        self._asked: dict[str, tuple[str, str]] = {}
        #: A file or a command, with what was done and what its own test said.
        self._did: dict[str, tuple[str, str]] = {}

    def see(self, event: dict[str, Any]) -> None:
        """Note what was carried out: the call names the file or command, and only a
        result that was neither blocked nor "it is there already" says that it
        happened."""
        tool, call = str(event.get("tool")), str(event.get("id"))
        if event.get("type") == "tool_call" and tool in _DID:
            verb, argument = _DID[tool]
            name = str((event.get("input") or {}).get(argument) or "").strip()
            self._asked[call] = (verb, name.replace("\\", "/"))
        elif event.get("type") == "tool_result" and tool == "verify":
            self._note_test(str(event.get("target")), str(event.get("output")))
        elif event.get("type") == "tool_result" and call in self._asked:
            verb, name = self._asked.pop(call)
            if name and event.get("status", "ok") == "ok":
                # Made and then changed is still made; the change needs a new test.
                self._did[name] = (
                    self._did.get(name, (verb,))[0],
                    "" if verb == "ran" else _UNTESTED,
                )

    def _note_test(self, command: str, output: str) -> None:
        verdict = next((v for k, v in _VERDICTS.items() if output.startswith(k)), None)
        if verdict is None:
            return
        tested = re.findall(r"[^\s'\"]+\.py", command.replace("\\", "/").lower())
        for name, (verb, _) in self._did.items():
            if verb != "ran" and any(_tests(file, name.lower()) for file in tested):
                self._did[name] = (verb, verdict)

    def remember(self, memory: Any, session_id: str, request: str) -> None:
        """Put it on the record of the conversation."""
        said = []
        for name, (verb, test) in self._did.items():
            # A model chose the name, and it will stand in front of the chat's
            # model: one short line, in quotes it cannot close.
            line = " ".join(name.replace('"', "'").split())
            if len(line) > _NAME_CHARS:
                line = line[:_NAME_CHARS] + "..."
            said.append(f'{verb} "{line}"' + (f" ({test})" if test else ""))
        if len(said) > _THINGS:
            said[_THINGS:] = [f"and {len(said) - _THINGS} more"]
        if said:
            _keep(memory, session_id, request, "; ".join(said) + ".", "done")
