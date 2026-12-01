"""Rollback engine tests — snapshot/restore over an isolated temp git repo."""

from __future__ import annotations

import threading

import pytest

from aios import config
from aios.agents.rollback_engine import RollbackEngine, RollbackError


def test_refuses_to_manage_project_root() -> None:
    with pytest.raises(RollbackError):
        RollbackEngine(repo_dir=config.PROJECT_ROOT)


def test_snapshot_then_rollback_restores_state(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    work = tmp_path / "work.txt"

    work.write_text("v1", encoding="utf-8")
    snap1 = engine.create_snapshot("v1 state")

    work.write_text("v2 BROKEN", encoding="utf-8")
    engine.create_snapshot("v2 state")
    assert work.read_text(encoding="utf-8") == "v2 BROKEN"

    result = engine.rollback(snap1.sha)
    assert result.restored is True
    assert work.read_text(encoding="utf-8") == "v1"


def test_rollback_without_sha_reverts_previous_snapshot(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    work = tmp_path / "work.txt"

    work.write_text("good", encoding="utf-8")
    engine.create_snapshot("good state")
    work.write_text("bad", encoding="utf-8")
    engine.create_snapshot("bad state")

    engine.rollback()  # defaults to the previous snapshot
    assert work.read_text(encoding="utf-8") == "good"


def test_rollback_cleans_untracked_files(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "keep.txt").write_text("keep", encoding="utf-8")
    snap = engine.create_snapshot("baseline with keep")

    # An untracked file created after the snapshot should be swept on rollback.
    (tmp_path / "garbage.txt").write_text("junk", encoding="utf-8")
    engine.rollback(snap.sha)
    assert not (tmp_path / "garbage.txt").exists()


def test_list_snapshots_newest_first(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    engine.create_snapshot("first")
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    engine.create_snapshot("second")

    snaps = engine.list_snapshots(limit=5)
    assert len(snaps) >= 3  # baseline + first + second
    assert "second" in snaps[0].message


def test_concurrent_snapshot_workers_share_repository_lock(tmp_path) -> None:
    first = RollbackEngine(repo_dir=tmp_path)
    second = RollbackEngine(repo_dir=tmp_path)
    barrier = threading.Barrier(2)
    errors = []

    def snapshot(engine: RollbackEngine, name: str) -> None:
        try:
            (tmp_path / name).write_text(name, encoding="utf-8")
            barrier.wait()
            engine.create_snapshot(name)
        except Exception as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    threads = [
        threading.Thread(target=snapshot, args=(first, "one.txt")),
        threading.Thread(target=snapshot, args=(second, "two.txt")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert first.list_snapshots()


# --------------------------------------------------------------------------- #
# FIX #3 — the rollback git DATABASE lives out of the tracked sandbox work-tree
# --------------------------------------------------------------------------- #
def test_default_engine_keeps_git_db_out_of_the_tracked_worktree(
    tmp_path, monkeypatch
) -> None:
    # The default engine (no repo_dir) snapshots the sandbox work-tree but stores
    # its git DATABASE under the gitignored ROLLBACK_DIR — so no .git database
    # lands inside the main-repo-tracked training_ground/, only a gitdir pointer.
    work = tmp_path / "sandbox"
    gitdb = tmp_path / "data" / "rollback"
    monkeypatch.setattr(config, "SCOPE_ROOTS", (work,))
    monkeypatch.setattr(config, "ROLLBACK_DIR", gitdb)

    engine = RollbackEngine()  # uses the (patched) default sandbox + ROLLBACK_DIR

    pointer = work / ".git"
    assert pointer.is_file(), "the sandbox must hold a gitdir pointer, not a .git dir"
    assert "gitdir:" in pointer.read_text(encoding="utf-8")
    assert not (work / ".git").is_dir()
    # The actual git database (HEAD + objects) lives under ROLLBACK_DIR.
    assert (gitdb / "HEAD").exists() and (gitdb / "objects").is_dir()

    # Snapshot/rollback still works end-to-end through the external database.
    f = work / "work.txt"
    f.write_text("v1", encoding="utf-8")
    snap = engine.create_snapshot("v1 state")
    f.write_text("v2 BROKEN", encoding="utf-8")
    engine.create_snapshot("v2 state")
    assert engine.rollback(snap.sha).restored is True
    assert f.read_text(encoding="utf-8") == "v1"


def test_default_engine_reopens_existing_db_via_pointer(tmp_path, monkeypatch) -> None:
    # A second engine over the same sandbox reopens the external DB via the
    # pointer file (no re-init), so prior snapshot history is preserved.
    work = tmp_path / "sandbox"
    gitdb = tmp_path / "data" / "rollback"
    monkeypatch.setattr(config, "SCOPE_ROOTS", (work,))
    monkeypatch.setattr(config, "ROLLBACK_DIR", gitdb)

    first = RollbackEngine()
    (work / "a.txt").write_text("a", encoding="utf-8")
    snap = first.create_snapshot("first")

    second = RollbackEngine()
    assert any(s.sha == snap.sha for s in second.list_snapshots(limit=5)), (
        "a reopened engine must see snapshots from the external database"
    )


def test_injected_repo_dir_keeps_db_in_tree(tmp_path) -> None:
    # An explicitly injected repo_dir (a temp dir, already isolated) keeps its git
    # database in-tree — preserving the original behaviour the other tests rely on.
    engine = RollbackEngine(repo_dir=tmp_path)
    assert (tmp_path / ".git").is_dir(), (
        "an injected repo_dir uses an in-tree .git database"
    )
    assert engine.repo_dir == tmp_path.resolve()


# SQLite's side files and files that vanish mid-scan (2026-12-01). In CI two
# concurrent approval replays failed one approved write: the pre-create
# snapshot's `git add -A` listed `test.db-wal`, the database checkpointed it
# away, and git died with "unable to index file", so the write was refused.


def test_sqlite_side_files_are_never_snapshotted(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "work.txt").write_text("content", encoding="utf-8")
    for name in ("data.db-wal", "data.db-shm", "nested/old.sqlite3-journal"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("transient", encoding="utf-8")

    snap = engine.create_snapshot("with side files present")

    tree = engine.repo.git.ls_tree("-r", "--name-only", snap.sha).splitlines()
    assert "work.txt" in tree
    assert not [path for path in tree if path.endswith(("-wal", "-shm", "-journal"))]


def test_a_rollback_leaves_a_live_databases_side_file_alone(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "work.txt").write_text("v1", encoding="utf-8")
    snap = engine.create_snapshot("v1")
    (tmp_path / "app.db-wal").write_text("live journal", encoding="utf-8")
    (tmp_path / "work.txt").write_text("v2", encoding="utf-8")

    engine.rollback(snap.sha)

    assert (tmp_path / "work.txt").read_text(encoding="utf-8") == "v1"
    assert (tmp_path / "app.db-wal").read_text(encoding="utf-8") == "live journal"


def test_a_repo_that_already_tracked_a_side_file_untracks_it(tmp_path) -> None:
    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "app.db-wal").write_text("tracked before the fix", encoding="utf-8")
    engine.repo.git.add("--force", "app.db-wal")
    engine.repo.index.commit("an older snapshot that tracked it")

    reopened = RollbackEngine(repo_dir=tmp_path)

    assert reopened.repo.git.ls_files("--", "app.db-wal") == ""
    assert (tmp_path / "app.db-wal").exists(), "only untracked, never deleted"


def test_a_file_vanishing_mid_scan_is_retried(tmp_path, monkeypatch) -> None:
    from git import Git, GitCommandError

    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "work.txt").write_text("content", encoding="utf-8")
    calls = []

    def add_once_racing(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise GitCommandError(
                ["git", "add", "-A"],
                128,
                stderr='error: open("editor.swp"): No such file or directory',
            )
        return self._call_process("add", *args, **kwargs)

    # GitPython's Git uses __slots__, so the command is patched on the class.
    monkeypatch.setattr(Git, "add", add_once_racing, raising=False)
    snap = engine.create_snapshot("after one vanished file")

    assert len(calls) == 2
    assert "work.txt" in engine.repo.git.ls_tree("-r", "--name-only", snap.sha)


def test_a_file_changing_while_hashed_is_retried(tmp_path, monkeypatch) -> None:
    # CI on master c0761c63: the other replay was writing its file while this
    # snapshot hashed it, git died with "unstable object source data", and the
    # approved write was refused.
    from git import Git, GitCommandError

    engine = RollbackEngine(repo_dir=tmp_path)
    (tmp_path / "work.txt").write_text("content", encoding="utf-8")
    calls = []

    def add_once_racing(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise GitCommandError(
                ["git", "add", "-A"],
                128,
                stderr="fatal: confused by unstable object source data for d4ab00c7",
            )
        return self._call_process("add", *args, **kwargs)

    monkeypatch.setattr(Git, "add", add_once_racing, raising=False)
    snap = engine.create_snapshot("after one file changed mid-hash")

    assert len(calls) == 2
    assert "work.txt" in engine.repo.git.ls_tree("-r", "--name-only", snap.sha)


def test_a_race_that_never_settles_still_fails_closed(tmp_path, monkeypatch) -> None:
    from git import Git, GitCommandError

    engine = RollbackEngine(repo_dir=tmp_path)
    calls = []

    def add_always_racing(self, *args, **kwargs):
        calls.append(1)
        raise GitCommandError(
            ["git", "add", "-A"],
            128,
            stderr="fatal: confused by unstable object source data",
        )

    monkeypatch.setattr(Git, "add", add_always_racing, raising=False)
    with pytest.raises(RollbackError, match="unstable object source data"):
        engine.create_snapshot("never settles")
    assert len(calls) == 3


def test_any_other_git_failure_is_not_retried(tmp_path, monkeypatch) -> None:
    from git import Git, GitCommandError

    engine = RollbackEngine(repo_dir=tmp_path)
    calls = []

    def add_fails(self, *args, **kwargs):
        calls.append(1)
        raise GitCommandError(["git", "add", "-A"], 128, stderr="fatal: index locked")

    monkeypatch.setattr(Git, "add", add_fails, raising=False)
    with pytest.raises(RollbackError, match="index locked"):
        engine.create_snapshot("fails closed")
    assert len(calls) == 1
