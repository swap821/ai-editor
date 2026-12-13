"""The ledger's support: reviewers, refusals, the D15 playbook's rules, where the ledger is."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from aios import config


# --------------------------------------------------------------------- the ledger

#: Who may review. A reject from any of them rejects the proposal.
REVIEWERS: tuple[str, ...] = ("codex", "claude")
#: Whose acceptance a change needs. Both, until the operator's word of
#: 2026-11-02 ("forget codex now we both r available so that's enough"); both
#: again since his word of 2026-12-08: "reviews/critic should be top models of
#: both claude and codex (opus 5.5 and gpt 6.2 sol/astra)". Each reviews every
#: proposal (:meth:`DailyLedger.awaiting`); a reject from either rejects.
REQUIRED_REVIEWERS: tuple[str, ...] = ("claude", "codex")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    created_at TEXT NOT NULL,
    rel TEXT NOT NULL,
    rule TEXT NOT NULL,
    warnings TEXT NOT NULL,
    base_digest TEXT NOT NULL,
    base_commit TEXT NOT NULL,
    base_text TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    refusal TEXT,
    new_text TEXT,
    new_digest TEXT,
    diff TEXT,
    changed_lines INTEGER,
    facts TEXT,
    sandbox TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
    proposal_id TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    model TEXT,
    verdict TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (proposal_id, reviewer)
);
CREATE TABLE IF NOT EXISTS deliveries (
    proposal_id TEXT PRIMARY KEY,
    branch TEXT NOT NULL,
    commit_sha TEXT,
    pr_url TEXT,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS merged_prs (
    pr_url TEXT PRIMARY KEY,
    seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clerk_jobs (
    proposal_id TEXT PRIMARY KEY,
    model TEXT,
    status TEXT NOT NULL,
    summary TEXT,
    crux TEXT,
    reason TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS days (
    day TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    reason TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS day_claims (
    day TEXT PRIMARY KEY,
    claimed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spend (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    model TEXT NOT NULL,
    purpose TEXT NOT NULL,
    usd REAL NOT NULL,
    settled INTEGER NOT NULL DEFAULT 0,
    chars_in INTEGER,
    chars_out INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    rel TEXT NOT NULL,
    text TEXT NOT NULL,
    said_by TEXT NOT NULL,
    status TEXT NOT NULL,
    proposal_id TEXT,
    reason TEXT,
    updated_at TEXT NOT NULL,
    also TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS goal_intake (
    task_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    clerk TEXT NOT NULL,
    reason TEXT,
    mission_request TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goal_missions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    state TEXT NOT NULL,
    reason TEXT,
    mission_id TEXT,
    envelope_id TEXT,
    slot INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS council_goals (
    task_id TEXT PRIMARY KEY,
    held_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS operator_lets (
    task_id TEXT PRIMARY KEY,
    said_at TEXT NOT NULL,
    said_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS colony_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    mission_id TEXT NOT NULL,
    scout TEXT NOT NULL,
    parts TEXT NOT NULL,
    pattern_id INTEGER,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playbook (
    entry_id TEXT PRIMARY KEY,
    rule TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]',
    helpful INTEGER NOT NULL DEFAULT 0,
    harmful INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    retired_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reflections (
    rule TEXT PRIMARY KEY,
    decided_seen INTEGER NOT NULL,
    reflected_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS claims (
    rel TEXT PRIMARY KEY,
    holder TEXT NOT NULL,
    claimed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS measures (
    slot TEXT PRIMARY KEY,
    head TEXT NOT NULL,
    measured_at TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_sign_in (
    family TEXT PRIMARY KEY,
    last_ok_at TEXT,
    failing_since TEXT,
    last_failed_at TEXT,
    failures INTEGER NOT NULL DEFAULT 0,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS plan_limit (
    family TEXT PRIMARY KEY,
    limited_since TEXT NOT NULL,
    last_limited_at TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS parked_changes (
    task_id TEXT PRIMARY KEY,
    proposal_ids TEXT NOT NULL,
    base_commit TEXT NOT NULL,
    reason TEXT,
    parked_at TEXT NOT NULL
);
"""

#: A task the operator wrote (2026-11-03, asked for "bigger work" in GAGOS's
#: workshop, counter and face): his words and one file GAGOS may edit. Its
#: proposal is recorded under this rule and judged like any other: the checks,
#: the sandbox's tests, the chief reviewer, CI, and his merge.
TASK_RULE = "gagos/task"
#: The longest task text accepted.
MAX_TASK_CHARS = 4_000
#: The most files one task may change (2026-11-03, the operator: "plz honestly
#: do all than we will be ready for D14"): its own file and up to four more,
#: changed together, tested together, reviewed and delivered as one.
MAX_TASK_FILES = 5
#: Task statuses. ``open`` = waiting for a writer; ``taken`` = a writer's
#: proposal is recorded (``proposal_id``), whose own status is the progress;
#: ``refused`` = GAGOS cannot do it (``reason``: a file it may not edit, too
#: long, or one that cannot leave the machine); ``cancelled`` = withdrawn by
#: the operator before a writer took it.
TASK_STATUSES = ("open", "taken", "refused", "cancelled")


def _task_dict(row) -> dict:
    """A task row as a dict, with ``also`` decoded and ``files`` (its own file
    first) added."""
    task = dict(row)
    try:
        also = json.loads(task.get("also") or "[]")
    except ValueError:
        also = []
    task["also"] = [str(r) for r in also] if isinstance(also, list) else []
    task["files"] = [task["rel"], *task["also"]]
    return task


class TaskRefused(ValueError):
    """A task that cannot be queued as given; the message says why."""


def task_path(rel: str) -> str:
    """*rel* as a project-relative POSIX path, or :class:`TaskRefused`. Only
    its shape is judged here; whether GAGOS may edit the file is judged
    against the project when a writer would take it."""
    raw = (rel or "").strip().replace("\\", "/")
    parts = raw.split("/")
    if (
        not raw
        or len(raw) > 512
        or raw.startswith("/")
        or ":" in raw
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise TaskRefused(f"not a project-relative file path: {rel!r}")
    return raw


#: A proposal that creates a file, or deletes one (2026-11-11, the crew); an
#: edit records no op.
OP_CREATE, OP_DELETE = "create", "delete"

#: Proposal statuses. ``refused`` = failed the unattended checks or the model
#: gave no usable answer; ``proposed`` = awaiting reviews; ``accepted`` = both
#: reviewers accepted; ``rejected`` = a reviewer rejected; ``committed`` = on a
#: daily branch, its push or PR not yet confirmed; ``delivered`` = in a PR that
#: exists; ``stale`` = the file changed before delivery; ``failed`` = the
#: delivery checks (parse, ESLint, the tests that import it) failed on master.
#: The model recorded on a proposal no model was asked for (a file too long to
#: send, or one that cannot leave the machine).
NO_MODEL = "none"
#: How a refusal after the unattended checks begins: the change could not be
#: shown to a reviewer without exposing what may not leave the machine.
UNSHOWABLE = "the change cannot be shown to a reviewer"

STATUSES = (
    "refused",
    "proposed",
    "accepted",
    "rejected",
    "committed",
    "delivered",
    "stale",
    "failed",
)


# --------------------------------------------------------------------- D15: a playbook per rule
#
# docs/learning/PAYOFF_PREREGISTRATION.md D15 (2026-11-11). Each rule GAGOS works
# on keeps a short playbook of strategies and pitfalls, learned by a reflector
# from its own reviewers' verdicts, curated here without a model, credited by
# later outcomes, and shown to the writers of findings in the ON arm only.

#: The two arms, and the arm of the operator's tasks (not randomised).
ARM_ON, ARM_OFF = "on", "off"
#: Active entries a rule's playbook holds at most.
PLAYBOOK_MAX_ACTIVE = 8
#: The longest entry, in characters.
PLAYBOOK_ENTRY_CHARS = 240
#: Entries one reflection may add.
PLAYBOOK_ADDS_PER_REFLECTION = 3
#: Proposals per side (accepted, not accepted) a reflection reads.
REFLECT_PER_SIDE = 6
#: Rules reflected on per batch, the longest waiting first.
REFLECTIONS_PER_BATCH = 3
#: Entry kinds.
PLAYBOOK_KINDS = ("strategy", "pitfall")
#: Supply (D15): a finding never accepted may be tried again, at most this many
#: model-answered attempts in all, the last this long before.
MAX_ATTEMPTS = 3
RETRY_AFTER_HOURS = 24
#: An entry this harmful is retired: harmful at least 3, and at least twice
#: helpful plus one.
RETIRE_HARMFUL_AT = 3

_PATHLIKE = re.compile(r"[\/]|\b[\w.-]+\.(?:py|jsx?|tsx?|json|md|css|ya?ml|toml)\b")
_WORD = re.compile(r"[a-z0-9]+")


def d15_arm(rel: str, rule: str, base_digest: str) -> str:
    """A finding's arm, fixed by its path, rule and base (D15): ON when the
    first byte of SHA-256 of ``d15|<path>|<rule>|<base digest>`` is even."""
    first = hashlib.sha256(f"d15|{rel}|{rule}|{base_digest}".encode("utf-8")).digest()[
        0
    ]
    return ARM_ON if first % 2 == 0 else ARM_OFF


def outcome_of(p: Mapping[str, Any]) -> int | None:
    """One proposal's outcome, the one rule for the writers' records and D15:
    1 accepted (accepted, committed or delivered); 0 rejected by a reviewer,
    failed by the delivery checks, or refused for what the model wrote; None
    when nothing was decided (a failed call, no model asked, still awaiting,
    or stale)."""
    if p.get("model") == NO_MODEL:
        return None
    status, refusal = p.get("status"), p.get("refusal") or ""
    if status in ("accepted", "committed", "delivered"):
        return 1
    if status in ("rejected", "failed") or (
        status == "refused" and not refusal.startswith("model call failed")
    ):
        return 0
    return None


def playbook_lines(entries: Sequence[Mapping[str, str]]) -> list[str]:
    """The writer's prompt section for a rule's playbook (D15's ON arm)."""
    if not entries:
        return []
    return [
        "",
        "What GAGOS has learned about this rule from its reviewers' earlier "
        "verdicts (strategies to follow, pitfalls to avoid):",
        *(f"  - [{e['kind']}] {e['text']}" for e in entries),
    ]


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def entry_refusal(kind: str, text: str) -> str | None:
    """Why a proposed playbook entry is not kept, or None."""
    if kind not in PLAYBOOK_KINDS:
        return f"kind {kind!r} is not one of {PLAYBOOK_KINDS}"
    if not text or len(text) > PLAYBOOK_ENTRY_CHARS:
        return f"entries are 1 to {PLAYBOOK_ENTRY_CHARS} characters"
    if _PATHLIKE.search(text):
        return "an entry names no file and no path"
    return None


def repeats(text: str, others: Iterable[str]) -> bool:
    """Whether *text* says what one of *others* says: most of its words again."""
    mine = _words(text)
    for other in others:
        theirs = _words(other)
        if mine and theirs and len(mine & theirs) / len(mine | theirs) >= 0.8:
            return True
    return False


#: What the reflector is told (D15). Tool-less and sealed, like the writers.
REFLECTOR_SYSTEM = (
    "You keep a short playbook for one kind of code change that an automated "
    "workshop makes to its own repository. You read why earlier changes of this "
    "kind were accepted or not by their reviewer, their tests and their checks, "
    "and you write general strategies to follow and pitfalls to avoid: advice "
    "that would make the next change of this kind accepted. Never name a file, a "
    "path, a function or a variable; write about the kind of change, not about "
    "one case. Each entry is one sentence of at most "
    f"{PLAYBOOK_ENTRY_CHARS} characters. Reply with ONE JSON object and nothing "
    'else: {"add": [{"kind": "strategy" or "pitfall", "text": "..."}], '
    '"retire": ["<id of an entry the evidence shows is wrong or useless>"]}. '
    f"Add at most {PLAYBOOK_ADDS_PER_REFLECTION}; add nothing that repeats an "
    "entry already kept."
)


def reflection_prompt(
    rule: str,
    entries: Sequence[Mapping[str, Any]],
    accepted: Sequence[str],
    not_accepted: Sequence[str],
) -> str:
    """The reflector's prompt: the rule, its playbook, and the reasons behind
    recent outcomes on each side (no code)."""
    lines = [f"The kind of change: {rule}", "", "The playbook kept so far:"]
    lines += [
        f"  - {e['entry_id']} [{e['kind']}] {e['text']} "
        f"(helped {e['helpful']}, harmed {e['harmful']})"
        for e in entries
    ] or ["  (empty)"]
    lines += ["", "Accepted changes, and why:"]
    lines += [f"  - {r}" for r in accepted] or ["  (none yet)"]
    lines += ["", "Changes not accepted, and why:"]
    lines += [f"  - {r}" for r in not_accepted] or ["  (none yet)"]
    return "\n".join(lines)


class ReflectionRefused(ValueError):
    """A reflector's answer that is not the object it was asked for."""


_PAIR = re.compile(
    r'"kind"\s*:\s*"(strategy|pitfall)"\s*,\s*"text"\s*:\s*"((?:[^"\\]|\\.)*)"', re.S
)
_RETIRE_LIST = re.compile(r'"retire"\s*:\s*\[([^\]]*)\]', re.S)
_ENTRY_ID = re.compile(r"pb-[0-9a-f]{8}")


def parse_reflection(raw: str) -> tuple[list[tuple[str, str]], list[str]]:
    """``(adds, retires)`` from the reflector's answer: adds as (kind, text).

    Strict JSON first. Deviation D16 (2026-11-11): the first seed found the
    reflector's JSON malformed in 7 of 9 answers (a stray ``","`` after the
    first entry), so an answer that is not JSON is read pair by pair, each
    ``"kind": ..., "text": ...`` whole or not at all."""
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(raw[start : end + 1])
        except ValueError:
            value = None
        if isinstance(value, dict):
            adds = [
                (str(a.get("kind", "")).strip().lower(), str(a.get("text", "")).strip())
                for a in value.get("add") or []
                if isinstance(a, dict)
            ][:PLAYBOOK_ADDS_PER_REFLECTION]
            retires = [str(r) for r in value.get("retire") or [] if isinstance(r, str)]
            return adds, retires
    adds = []
    for kind, text in _PAIR.findall(raw):
        try:
            adds.append((kind, json.loads(f'"{text}"').strip()))
        except ValueError:
            continue
    found = _RETIRE_LIST.search(raw)
    retires = _ENTRY_ID.findall(found.group(1)) if found else []
    if not adds and not retires:
        raise ReflectionRefused("no entry could be read in the reflector's answer")
    return adds[:PLAYBOOK_ADDS_PER_REFLECTION], retires


#: How long a claim on a file lives: a batch that has not released its claims
#: by then died holding them (the hourly job's own limit is three hours).
CLAIM_TTL_S = 3 * 3600


def _now() -> str:
    # Microseconds: refusal reasons are ordered by time, and seconds tie.
    return datetime.now(timezone.utc).isoformat()


def ledger_path() -> Path:
    """GAGOS's daily ledger, for the workshop and the counter alike."""
    return Path(config.DATA_DIR) / "gagos_daily" / "ledger.db"


#: How long a ledger write waits for another connection's lock before failing.
#: The ledger uses SQLite's rollback journal, so a reader blocks a writer until
#: its read ends, and the daily backup reads the whole ledger in one step
#: (`aios.operations.recovery._snapshot_sqlite`, itself patient for 30 s).
#: On 2026-12-06 the backup ran late, on wake, during GAGOS's hour, and the
#: hour's write failed after SQLite's default 5 s with "database is locked",
#: so the hour was lost. A minute costs the hour nothing.
LEDGER_BUSY_TIMEOUT_S = 60.0
