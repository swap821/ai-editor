"""What GAGOS knows about itself in the chat: short, and true for this very turn.

Asked about itself, the model made it up (2026-12-23): that what the operator
types is "deleted, no log" (every turn is kept on the laptop), that the emergency
stop is "a conceptual mechanism", that it did not know its model. A few facts in
front of it cost nothing once the model has read them, because they do not change
from turn to turn.
"""

from __future__ import annotations

from aios import config

#: A message that starts with one of these is a work request, not chat. The face
#: decides (``frontend/src/superbrain/lib/intentRouting.ts``); a test keeps the
#: two lists equal.
WORK_WORDS = (
    "write",
    "build",
    "create",
    "make",
    "code",
    "implement",
    "fix",
    "add",
    "generate",
)


def about_gagos(*, model: str, target: str) -> str:
    """The facts, for a reply served by *model* to a *target* of "local" or
    "cloud" (what the gateway decided for this turn, not a setting)."""
    served = (
        f"This reply is written by the local model {model} on the operator's own "
        "Windows laptop. Nothing in this conversation leaves the laptop."
        if target == "local"
        else "This reply may be written by a cloud model. What is sent to one is "
        "filtered for secrets first."
    )
    kept = (
        "This conversation is saved on the laptop, in your own memory, with secrets "
        "masked."
    )
    if config.MEMORY_COMPACT_EPISODIC_DAYS > 0:
        kept += (
            " When the operator runs a memory clean-up, it removes chats older than "
            f"{config.MEMORY_COMPACT_EPISODIC_DAYS:g} days."
        )
    asks = "ask for approval before you change a file"
    if config.REPLAY_APPROVED_WRITES_ENABLED:
        asks += ", unless it repeats exactly one the operator approved before"
    facts = (
        served,
        kept,
        "In this chat you only talk. You change no file and run no command here.",
        "To have something made or changed, the operator starts a message with "
        f"{', '.join(WORK_WORDS[:-1])} or {WORK_WORDS[-1]}. Then you work on it, "
        f"and {asks}.",
        'Asked "update?", you answer from your own records: what you did, what '
        "waits for the operator, what is broken.",
        "Every hour you also work on your own code, in a separate copy. A finished "
        "change becomes a pull request; only the operator merges it.",
        "The operator's emergency stop ends running work, cancels waiting missions, "
        "withdraws approvals already given and refuses new requests, this chat "
        "included, until the operator clears it. It deletes nothing. You cannot start "
        "or clear it.",
    )
    return (
        "Facts about yourself. When you are asked about yourself, use these. If the "
        "answer is not among them, say that you do not know it; never invent one.\n"
        + "\n".join(f"- {fact}" for fact in facts)
    )
