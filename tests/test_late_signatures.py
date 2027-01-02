"""A signature given later must never make a changed entry look genuine."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aios import config
from aios.security.audit_logger import (
    AuditError,
    compute_entry_hash,
    log_action,
    retroactively_sign_unsinged_entries,
    verify_chain,
)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "audit.db"


def _old_unsigned(db: Path, count: int) -> None:
    """Entries from before this ledger signed at all."""
    verify_chain(db_path=db)
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM audit_keys")
        previous = config.AUDIT_GENESIS_HASH
        for i in range(count):
            fields = (f"2026-01-01T00:00:0{i}+00:00", "legacy", f"old-{i}", "GREEN")
            current = compute_entry_hash(previous, *fields, version=1)
            conn.execute(
                "INSERT INTO tamper_audit_trail (timestamp, actor, action_payload, "
                "security_zone, previous_hash, current_hash, hash_version) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                (*fields, previous, current),
            )
            previous = current


def _change(db: Path, sql: str) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute(sql)


def _unsigned(db: Path) -> int:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM tamper_audit_trail WHERE signature IS NULL"
        ).fetchone()[0]


def test_old_entries_whose_chain_holds_are_signed(db: Path) -> None:
    _old_unsigned(db, 3)
    assert retroactively_sign_unsinged_entries(db_path=db) == 3
    assert _unsigned(db) == 0


def test_a_changed_entry_is_never_signed(db: Path) -> None:
    _old_unsigned(db, 3)
    _change(db, "UPDATE tamper_audit_trail SET action_payload = 'x' WHERE entry_id = 2")
    with pytest.raises(AuditError, match="entry 2 does not match"):
        retroactively_sign_unsinged_entries(db_path=db)
    assert _unsigned(db) == 3


@pytest.mark.parametrize("where", ["WHERE entry_id = 2", ""])
def test_a_removed_signature_is_not_given_back(db: Path, where: str) -> None:
    for i in range(3):
        log_action("test", f"entry {i}", "GREEN", db_path=db)
    _change(db, f"UPDATE tamper_audit_trail SET signature = NULL {where}")
    gone = _unsigned(db)
    with pytest.raises(AuditError, match="has lost its signature"):
        retroactively_sign_unsinged_entries(db_path=db)
    assert _unsigned(db) == gone
    assert verify_chain(db_path=db).valid is False
