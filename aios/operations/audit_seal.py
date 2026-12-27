"""One signed record that holds, from a line the operator draws (2026-12-27).

The signed record had said "invalid" since June. Its first 351 entries are older than
the signatures, and every process after them signed with a key it threw away. A record
that is always red tells nobody when somebody really changes it.

:func:`seal` closes that record as it is, in a file of its own, and begins a new one
under the operator's own key. The new one's first entry is the seal: what it closes,
the digest of everything in it, and what was wrong with it. Whoever changes the closed
one changes its digest; whoever changes the new one breaks a signature;
:func:`standing` sees both. The frozen logger signs and checks, unchanged.

A record that no longer holds can be closed the same way. That hides nothing: what was
wrong with it stands in the next one's first line, for good.

The key is ``AIOS_AUDIT_PRIVATE_KEY`` in the operator's key store. Whoever holds the
operator's own Windows login can use it too: against that, only a digest kept outside
this laptop helps.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from aios import config
from aios.operations import keystore
from aios.security.audit_logger import init_audit_db, log_action, verify_chain

RECORD_KEY = "AIOS_AUDIT_PRIVATE_KEY"
#: Who writes the first line.
OPERATOR = "operator"
WHOLE, OPEN, CHANGED = "whole", "open", "changed"


class SealRefused(RuntimeError):
    """The line was not drawn, and nothing was changed."""


@dataclass(frozen=True)
class Standing:
    """How the record stands: ``whole``; ``open``, no line was drawn yet and nothing
    it says can be proven; or ``changed``, with what is wrong."""

    state: str
    entries: int = 0
    wrong: str = ""


def have_key(store: keystore.Keystore | None = None) -> bool:
    """Whether this process can sign. A key it was not started with is taken from the
    operator's key store, into this process's memory only."""
    if not os.environ.get(RECORD_KEY):
        try:
            kept = (store or keystore.default_keystore()).get(RECORD_KEY)
        except Exception:  # noqa: BLE001 - no key store here is no key
            kept = None
        if kept:
            os.environ[RECORD_KEY] = kept
    return bool(os.environ.get(RECORD_KEY))


def _read_only(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)


def _content(db_path: Path) -> tuple[int, str]:
    """(entries, digest of every one of them) as they stand in the file."""
    entries, digest = 0, hashlib.sha256()
    with closing(_read_only(db_path)) as db:
        for row in db.execute(
            "SELECT entry_id, timestamp, actor, action_payload, security_zone, "
            "current_hash, previous_hash, signature FROM tamper_audit_trail "
            "ORDER BY entry_id"
        ):
            digest.update(json.dumps(row).encode("utf-8") + b"\n")
            entries += 1
    return entries, digest.hexdigest()


def _seal_in(db_path: Path) -> dict[str, Any] | None:
    """What the record's first entry seals, or None when it seals nothing."""
    with closing(_read_only(db_path)) as db:
        try:
            row = db.execute(
                "SELECT actor, action_payload FROM tamper_audit_trail "
                "ORDER BY entry_id LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:  # nothing was ever written into it
            return None
    if row is None or row[0] != OPERATOR:
        return None
    try:
        said = json.loads(row[1])["sealed"]
    except (ValueError, KeyError, TypeError):
        return None
    return said if isinstance(said, dict) else None


def _wrong_with_the_closed(db_path: Path) -> str:
    """What is wrong with the records closed before this one, the newest first."""
    seen: set[str] = set()
    while sealed := _seal_in(db_path):
        db_path = db_path.with_name(Path(str(sealed.get("file"))).name)
        if db_path.name in seen or not db_path.is_file():
            return f"the closed record {db_path.name} is gone"
        seen.add(db_path.name)
        if _content(db_path) != (sealed.get("entries"), sealed.get("digest")):
            return f"the closed record {db_path.name} was changed"
    return ""


def _why_open(db_path: Path) -> str:
    """What is wrong with a record without a line, by its hashes alone: under a new key
    the logger would call every old signature a forgery, and it is not."""
    links = verify_chain(db_path=db_path, verify_signatures=False)
    if links.valid:
        return "its entries follow each other unbroken, but nobody kept the keys that signed them"
    at = links.broken_at
    return f"entry {at} does not hold" if at else str(links.reason)


def standing(*, db_path: Path = config.AUDIT_DB_PATH) -> Standing:
    """Whether every entry is as it was written, asked of the record as it is now."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return Standing(OPEN)
    chain = verify_chain(db_path=db_path)
    entries = chain.total_entries
    if chain.valid and chain.trust_anchored:
        wrong = _wrong_with_the_closed(db_path)
        return Standing(CHANGED if wrong else WHOLE, entries, wrong)
    if _seal_in(db_path) is None:
        return Standing(OPEN, entries, _why_open(db_path))
    if chain.trust_anchored is False:
        return Standing(CHANGED, entries, "its key is not in the key store any more")
    at = chain.broken_at or next(iter(chain.invalid_signatures), None)
    return Standing(
        CHANGED, entries, f"entry {at} does not hold" if at else str(chain.reason)
    )


def seal(now: datetime, *, db_path: Path = config.AUDIT_DB_PATH) -> Path:
    """Close the record as it is and begin the next one with its seal. The closed file
    is returned; on any failure everything is as before."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise SealRefused(
            "there is no record yet, so there is nothing to close: with the key stored, "
            "the first entry begins one that holds"
        )
    was = standing(db_path=db_path)
    if was.state == WHOLE:
        raise SealRefused("the record holds; there is nothing to close")
    closed = db_path.with_name(f"{db_path.stem}.sealed-{now:%Y-%m-%dT%H%M%S}.db")
    if closed.exists():
        raise SealRefused(f"{closed.name} is there already")
    with closing(sqlite3.connect(db_path)) as db:
        # What still stands beside the file goes into it: it moves as one file.
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("PRAGMA journal_mode=DELETE")
        first, last, unsigned = db.execute(
            "SELECT MIN(timestamp), MAX(timestamp), SUM(signature IS NULL) "
            "FROM tamper_audit_trail"
        ).fetchone()
    entries, digest = _content(db_path)
    says = {
        "sealed": {
            "file": closed.name,
            "entries": entries,
            "from": first,
            "to": last,
            "digest": digest,
            "wrong": was.wrong,
            "unsigned": unsigned,
        },
        "why": "The record before this line stays as it was and cannot be proven. From "
        "here on every entry is signed with the operator's own key.",
    }
    try:
        os.replace(db_path, closed)
    except OSError as exc:
        raise SealRefused(f"another program has the record open ({exc})") from exc
    try:
        init_audit_db(db_path)
        log_action(OPERATOR, json.dumps(says), "YELLOW", db_path=db_path)
        if (is_now := standing(db_path=db_path)).state != WHOLE:
            raise SealRefused(f"the new record does not hold: {is_now.wrong}")
    except BaseException:
        for part in ("", "-wal", "-shm"):
            db_path.with_name(db_path.name + part).unlink(missing_ok=True)
        os.replace(closed, db_path)
        raise
    closed.chmod(stat.S_IREAD)
    return closed


__all__ = [
    "CHANGED",
    "OPEN",
    "OPERATOR",
    "RECORD_KEY",
    "SealRefused",
    "Standing",
    "WHOLE",
    "have_key",
    "seal",
    "standing",
]
