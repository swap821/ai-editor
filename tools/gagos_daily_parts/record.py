"""GAGOS signs what it did (2026-12-27): one line in the signed record for each of its
hours, with every goal, mission, change, review, delivery and merge its ledger gained
since the line before. The ledger can be rewritten; a line cannot without being seen
(:mod:`aios.operations.audit_seal`)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aios import config
from aios.operations import audit_seal
from aios.security.audit_logger import log_action

#: Who writes these lines.
SIGNED_BY = "gagos"
#: What of its ledger is its work: what a line calls it, the table, which one, what
#: became of it, and when that was written.
_ROWS = (
    ("hours", "days", "day", "status", "updated_at"),
    ("goals", "tasks", "task_id", "status", "updated_at"),
    ("yes", "operator_lets", "task_id", "'yes'", "said_at"),
    (
        "missions",
        "goal_missions",
        "COALESCE(mission_id, task_id)",
        "state",
        "created_at",
    ),
    ("changes", "proposals", "proposal_id", "status", "created_at"),
    ("reviews", "reviews", "proposal_id || ' ' || reviewer", "verdict", "created_at"),
    ("deliveries", "deliveries", "COALESCE(pr_url, branch)", "outcome", "created_at"),
    ("merges", "merged_prs", "pr_url", "'merged'", "seen_at"),
)


def _signed_until(db_path: Path) -> str | None:
    """How far its last line reaches."""
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT action_payload, timestamp FROM tamper_audit_trail WHERE actor = ? "
            "ORDER BY entry_id DESC LIMIT 1",
            (SIGNED_BY,),
        ).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row[0])["until"]
    except (ValueError, KeyError):  # the secret filter took something out of it
        return row[1]


def work_between(ledger_db: Path, since: str, until: str) -> dict[str, list[list[str]]]:
    """What the ledger gained after *since* and up to *until*, by kind."""
    done = {}
    with closing(
        sqlite3.connect(f"file:{ledger_db.as_posix()}?mode=ro", uri=True)
    ) as db:
        for kind, table, which, became, at in _ROWS:
            rows = db.execute(
                f"SELECT {which}, {became} FROM {table} "  # noqa: S608 - the names above
                f"WHERE {at} > ? AND {at} <= ? ORDER BY {at}",
                (since, until),
            ).fetchall()
            if rows:
                done[kind] = [list(row) for row in rows]
    return done


def record_hour(
    ledger_db: Path,
    code: str,
    *,
    now: datetime | None = None,
    db_path: Path = config.AUDIT_DB_PATH,
) -> int | None:
    """Sign what was done since the last line: the new line's number, or None."""
    stands = audit_seal.Standing(audit_seal.OPEN)
    if audit_seal.have_key():
        stands = audit_seal.standing(db_path=db_path)
    if stands.state == audit_seal.OPEN:
        print("  record: not signed -- the operator has not drawn the line yet")
        return None
    if stands.state == audit_seal.CHANGED:
        print(f"  record: NOT SIGNED -- {stands.wrong}")
        return None
    end = now or datetime.now(timezone.utc)
    until = end.isoformat()
    since = _signed_until(db_path) or (end - timedelta(hours=1)).isoformat()
    line = {"since": since, "until": until, "code": code}
    line |= work_between(ledger_db, since, until)
    entry = log_action(SIGNED_BY, json.dumps(line), "GREEN", db_path=db_path)
    print(f"  record: signed as line {entry.entry_id}")
    return entry.entry_id
