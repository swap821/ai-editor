"""Two things at once must not damage what GAGOS remembers.

His chat, his requests and GAGOS's hours write into the same files. Each test
lets a second writer in at the worst moment (audit 2026-12-15).
"""

from __future__ import annotations

import ast
import sqlite3
import threading
from pathlib import Path

import pytest

from aios.infrastructure.identity.sqlite_store import IdentityStore
from aios.infrastructure.missions import transition_journal_store as journals
from aios.memory import embeddings
from aios.memory.db import get_connection, init_memory_db

ROOT = Path(__file__).resolve().parents[1]


def _let_in(monkeypatch, owner, name: str, writer) -> threading.Thread:
    """Start *writer* the first time *name* is called. One that has to wait for
    the caller is left waiting after 0.3 s, and finishes later."""
    real = getattr(owner, name)
    second = threading.Thread(target=writer)

    def interrupted(*args, **kwargs):
        if second.ident is None:
            second.start()
            second.join(timeout=0.3)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, interrupted)
    return second


@pytest.fixture()
def two_journals(tmp_path):
    path = tmp_path / "journal.db"
    return journals.MissionTransitionJournal(path), journals.MissionTransitionJournal(
        path
    )


def test_two_missions_at_once_keep_one_chain(two_journals, monkeypatch) -> None:
    """Both linked to the same last entry, and the check then called a journal
    nobody had touched tampered with (F0869)."""
    one, two = two_journals
    second = _let_in(
        monkeypatch,
        journals,
        "_entry_digest",
        lambda: two.append("m-2", "MISSION_CREATED"),
    )
    one.append("m-1", "MISSION_CREATED")
    second.join()
    assert one.verify_chain().verified == 2


def test_a_mission_never_gets_two_next_steps(two_journals, monkeypatch) -> None:
    """Approved and failed, both as step 1: recovery could not tell which (F0867)."""
    one, two = two_journals
    one.append("m-1", "MISSION_CREATED")
    second = _let_in(
        monkeypatch, one, "_validate_next", lambda: two.append("m-1", "FAILED")
    )
    one.append("m-1", "APPROVED")
    second.join()
    assert [(e.sequence, e.transition) for e in one.history("m-1")] == [
        (0, "MISSION_CREATED"),
        (1, "APPROVED"),
        (2, "FAILED"),
    ]


def test_two_sign_ins_at_once_never_share_a_generation(tmp_path, monkeypatch) -> None:
    """The older session stayed valid beside the newer one (F0855)."""
    path = tmp_path / "identity.db"
    one, two = IdentityStore(path), IdentityStore(path)
    other: list[int] = []

    class Interrupted(sqlite3.Connection):
        def commit(self) -> None:
            super().commit()
            if not other:
                other.append(two.bump_session_generation("operator"))

    monkeypatch.setattr(
        one, "_connect", lambda: sqlite3.connect(path, factory=Interrupted)
    )
    assert (one.bump_session_generation("operator"), other) == (1, [2])


def test_two_processes_never_write_the_index_into_one_file(
    tmp_path, monkeypatch
) -> None:
    """A mix of both could become the index (F0954)."""
    used: list[str] = []
    real = embeddings.faiss.write_index

    def write(index, name) -> None:
        used.append(name)
        real(index, name)

    monkeypatch.setattr(embeddings.faiss, "write_index", write)
    for _ in range(2):
        embeddings.VectorIndex(path=tmp_path / "x.index").persist()
    assert len(set(used)) == 2
    assert [p.name for p in tmp_path.iterdir()] == ["x.index"]


def test_an_index_that_cannot_be_written_leaves_the_old_one(
    tmp_path, monkeypatch
) -> None:
    index = embeddings.VectorIndex(path=tmp_path / "x.index")
    index.persist()
    before = index.path.read_bytes()

    def full(_index, name) -> None:
        Path(name).write_bytes(b"half")
        raise RuntimeError("disk full")

    monkeypatch.setattr(embeddings.faiss, "write_index", full)
    with pytest.raises(RuntimeError, match="disk full"):
        index.persist()
    assert index.path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["x.index"]


def test_opening_the_memory_again_writes_nothing(tmp_path) -> None:
    """Every opening rewrote every memory, several times per message, and
    everyone else had to wait for it (F0948)."""
    db = tmp_path / "memory.db"
    init_memory_db(db)
    with get_connection(db) as conn:
        for text in ("one", "two"):
            conn.execute(
                "INSERT INTO semantic_memory (text_content) VALUES (?)", (text,)
            )
        conn.commit()
    init_memory_db(db)  # fills in what the rows lack
    watcher = sqlite3.connect(db)
    try:
        assert watcher.execute(
            "SELECT COUNT(*) FROM semantic_memory WHERE content_hash IS NULL"
        ).fetchone() == (0,)
        before = watcher.execute("PRAGMA data_version").fetchone()
        init_memory_db(db)
        assert watcher.execute("PRAGMA data_version").fetchone() == before
    finally:
        watcher.close()


def test_every_store_waits_for_a_busy_database() -> None:
    """SQLite gives up after 5 seconds by itself; a chat answer whose receipt
    could not be written then failed (F0857). Not the two that every request asks
    on the web server's only loop: waiting there stops everything."""
    hasty = [
        path.relative_to(ROOT / "aios/infrastructure").as_posix()
        for path in sorted((ROOT / "aios/infrastructure").rglob("*.py"))
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(call, ast.Call)
        and ast.unparse(call.func) == "sqlite3.connect"
        and ":memory:" not in ast.unparse(call)
        and "timeout" not in {k.arg for k in call.keywords}
    ]
    assert hasty == ["identity/sqlite_store.py", "security/api_token_store.py"]
