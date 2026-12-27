"""The line the operator draws: the old record is closed as it is, and from there every
entry can be proven (plan step 17, 2026-12-27)."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios.operations.audit_seal import (
    CHANGED,
    OPEN,
    RECORD_KEY,
    WHOLE,
    SealRefused,
    Standing,
    have_key,
    seal,
    standing,
)
from aios.operations.keystore import MemoryKeystore
from aios.security import audit_logger
from aios.security.audit_logger import log_action, verify_chain

NOW = datetime(2026, 12, 27, 7, 30, tzinfo=timezone.utc)
CLOSED = "aios_audit.sealed-2026-12-27T073000.db"


@pytest.fixture(autouse=True)
def _own_process(monkeypatch):
    """The logger remembers its key for each file, once in a process."""
    monkeypatch.setattr(audit_logger, "_signing_cache", {})
    monkeypatch.setattr(audit_logger, "_initialized", set())
    monkeypatch.delenv(RECORD_KEY, raising=False)
    monkeypatch.delenv("AIOS_AUDIT_PUBLIC_KEY", raising=False)


def _another_process() -> None:
    audit_logger._signing_cache.clear()


def _change(db: Path, sql: str) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(sql)


def _first_line(db: Path) -> tuple[str, dict]:
    with closing(sqlite3.connect(db)) as conn:
        actor, said = conn.execute(
            "SELECT actor, action_payload FROM tamper_audit_trail ORDER BY entry_id"
        ).fetchone()
    return actor, json.loads(said)["sealed"]


@pytest.fixture()
def old(tmp_path: Path) -> Path:
    """A record like the operator's: entries before the signatures, then others, each
    process with a key of its own that it threw away."""
    db = tmp_path / "aios_audit.db"
    for n in range(4):
        log_action("executor", f"step {n}", "GREEN", db_path=db)
        _another_process()
    _change(db, "UPDATE tamper_audit_trail SET signature = NULL WHERE entry_id < 3")
    return db


@pytest.fixture()
def key(monkeypatch) -> str:
    value = secrets.token_hex(32)
    monkeypatch.setenv(RECORD_KEY, value)
    _another_process()
    return value


def test_the_old_record_cannot_be_proven_and_the_new_one_can(old, key) -> None:
    assert standing(db_path=old).state == OPEN
    with closing(sqlite3.connect(old)) as db:
        entries = db.execute("SELECT * FROM tamper_audit_trail").fetchall()

    closed = seal(NOW, db_path=old)

    assert (closed.name, standing(db_path=old)) == (CLOSED, Standing(WHOLE, 1))
    log_action("gagos", "an hour's work", "GREEN", db_path=old)
    chain = verify_chain(db_path=old)
    assert chain.valid and chain.trust_anchored and chain.total_entries == 2
    with closing(sqlite3.connect(f"file:{closed.as_posix()}?mode=ro", uri=True)) as db:
        kept = db.execute("SELECT * FROM tamper_audit_trail").fetchall()
    assert kept == entries, "the old one is kept, entry by entry"
    assert not os.access(closed, os.W_OK)


def test_the_first_line_says_what_was_closed_and_what_was_wrong(old, key) -> None:
    seal(NOW, db_path=old)
    actor, sealed = _first_line(old)
    assert (actor, sealed["file"]) == ("operator", CLOSED)
    assert (sealed["entries"], sealed["unsigned"]) == (4, 2)
    assert len(sealed["digest"]) == 64, "the secret filter left it alone"
    assert sealed["wrong"].startswith("its entries follow each other unbroken")


def test_a_broken_old_record_is_closed_as_broken(old, key) -> None:
    _change(old, "UPDATE tamper_audit_trail SET actor = 'x' WHERE entry_id = 2")
    seal(NOW, db_path=old)
    assert _first_line(old)[1]["wrong"] == "entry 2 does not hold"


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE tamper_audit_trail SET action_payload = 'nothing' WHERE entry_id = 1",
        "UPDATE tamper_audit_trail SET signature = NULL WHERE entry_id = 3",
        "DELETE FROM tamper_audit_trail WHERE entry_id = 4",
    ],
)
def test_a_change_in_the_closed_record_is_seen(old, key, sql) -> None:
    closed = seal(NOW, db_path=old)
    closed.chmod(0o600)
    _change(closed, sql)
    assert standing(db_path=old) == Standing(
        CHANGED, 1, f"the closed record {CLOSED} was changed"
    )
    closed.unlink()
    assert standing(db_path=old).wrong == f"the closed record {CLOSED} is gone"


def test_a_change_in_the_new_record_is_seen(old, key) -> None:
    seal(NOW, db_path=old)
    log_action("gagos", "I delivered none", "GREEN", db_path=old)
    _change(
        old,
        "UPDATE tamper_audit_trail SET action_payload = 'I delivered all' "
        "WHERE entry_id = 2",
    )
    assert standing(db_path=old) == Standing(CHANGED, 2, "entry 2 does not hold")


def test_an_entry_under_another_key_is_seen_and_never_hidden(
    old, key, monkeypatch
) -> None:
    """A program that writes without the operator's key breaks the record. It can be
    closed again, and the next one's first line says for good what was wrong."""
    seal(NOW, db_path=old)
    monkeypatch.delenv(RECORD_KEY)
    _another_process()
    log_action("somebody", "me too", "GREEN", db_path=old)
    assert standing(db_path=old).wrong == "its key is not in the key store any more"
    monkeypatch.setenv(RECORD_KEY, key)
    _another_process()
    broken = standing(db_path=old)
    assert broken.state == CHANGED

    later = seal(NOW + timedelta(days=1), db_path=old)

    assert standing(db_path=old) == Standing(WHOLE, 1)
    _, sealed = _first_line(old)
    assert (sealed["entries"], sealed["wrong"]) == (2, broken.wrong)
    first = later.with_name(CLOSED)
    first.chmod(0o600)
    _change(first, "UPDATE tamper_audit_trail SET actor = 'x' WHERE entry_id = 1")
    assert standing(db_path=old).wrong == f"the closed record {CLOSED} was changed"


def test_a_record_that_holds_is_not_closed(old, key) -> None:
    seal(NOW, db_path=old)
    with pytest.raises(SealRefused, match="there is nothing to close"):
        seal(NOW + timedelta(days=1), db_path=old)


def test_without_the_key_everything_stays_as_it_was(old) -> None:
    """The first line would be signed with a key that is thrown away."""
    with pytest.raises(SealRefused, match="the new record does not hold"):
        seal(NOW, db_path=old)
    assert [p.name for p in old.parent.glob("*.db")] == [old.name]
    assert standing(db_path=old).entries == 4


def test_with_the_key_a_first_record_needs_no_line(tmp_path, key) -> None:
    db = tmp_path / "aios_audit.db"
    assert standing(db_path=db).state == OPEN
    with pytest.raises(SealRefused, match="nothing to close"):
        seal(NOW, db_path=db)
    log_action("gagos", "the first hour", "GREEN", db_path=db)
    assert standing(db_path=db).state == WHOLE


def test_the_key_is_taken_from_the_operators_store_when_needed(monkeypatch) -> None:
    monkeypatch.setenv(RECORD_KEY, "")
    assert not have_key(), "no test reads the operator's own keys (conftest)"
    assert have_key(MemoryKeystore({RECORD_KEY: "ab" * 32}))
    assert os.environ[RECORD_KEY] == "ab" * 32
    assert have_key(), "a key this process already has is kept"
