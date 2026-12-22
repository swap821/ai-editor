"""A backup is whole or absent, holds his data and not a browser's cache, and
never waits for ever.

2026-12-23: there was no backup from 12-12 to 12-22. GAGOS's own screenshot
browser kept a database of its profile locked, SQLite's copy waits for ever on a
locked database, and Windows starts no second run while the first one lasts.
"""

from __future__ import annotations

import os
import sqlite3
import tarfile
import time
from contextlib import closing
from pathlib import Path

import pytest

from aios.operations import recovery


@pytest.fixture()
def data(tmp_path) -> Path:
    folder = tmp_path / "data"
    (folder / "gagos_daily").mkdir(parents=True)
    # Closed, not only committed: Windows does not rename a folder in use.
    with closing(sqlite3.connect(folder / "gagos_daily" / "ledger.db")) as db:
        db.execute("CREATE TABLE goals (name TEXT)")
        db.commit()
    (folder / "notes.txt").write_text("his", encoding="utf-8")
    return folder


def _names(bundle: Path) -> set[str]:
    with tarfile.open(bundle) as archive:
        return set(archive.getnames())


def test_a_browser_profile_is_left_out(data, tmp_path) -> None:
    profile = data / "gagos_eye" / "shot-profile"
    (profile / "Default" / "Cache").mkdir(parents=True)
    (profile / "Local State").write_text("{}", encoding="utf-8")
    (profile / "Default" / "Cache" / "data_0").write_bytes(b"x" * 1000)
    (data / "gagos_eye" / "shot.png").write_bytes(b"picture")

    bundle = tmp_path / "gagos-1.tar.gz"
    recovery.create_backup(data_dir=data, destination=bundle)

    assert _names(bundle) == {
        "gagos_daily/ledger.db",
        "notes.txt",
        "gagos_eye/shot.png",
        "manifest.json",
    }


def test_a_locked_database_fails_the_backup_by_name(
    data, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(recovery, "_LOCKED_WAIT_S", 0.2)
    holder = sqlite3.connect(data / "gagos_daily" / "ledger.db", isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    started = time.monotonic()
    try:
        with pytest.raises(recovery.RecoveryError, match=r"ledger\.db locked"):
            recovery.create_backup(data_dir=data, destination=tmp_path / "b.tar.gz")
    finally:
        holder.close()
    assert time.monotonic() - started < 30
    assert [p.name for p in tmp_path.iterdir()] == ["data"], "nothing half-made stays"


def test_a_backup_cut_off_never_takes_the_name(data, tmp_path, monkeypatch) -> None:
    bundle = tmp_path / "gagos-1.tar.gz"
    real, seen = tarfile.TarFile.addfile, []

    def cut_off(self, info, *args, **kwargs):
        seen.append(bundle.exists())
        if info.name == "manifest.json":
            raise OSError("No space left on device")
        return real(self, info, *args, **kwargs)

    monkeypatch.setattr(tarfile.TarFile, "addfile", cut_off)
    with pytest.raises(OSError, match="No space"):
        recovery.create_backup(data_dir=data, destination=bundle)
    assert seen and not any(seen), "the name was free while it was being written"
    assert [p.name for p in tmp_path.iterdir()] == ["data"]


def test_what_a_killed_run_left_is_removed_and_a_running_one_kept(
    data, tmp_path
) -> None:
    folder = tmp_path / "backups"
    killed, running = (folder / f".backup-staging-{n}" for n in ("old", "new"))
    for staging in (killed, running):
        (staging / "sub").mkdir(parents=True)
    ago = time.time() - recovery._STAGING_LEFT_S - 60
    os.utime(killed, (ago, ago))

    recovery.create_backup(data_dir=data, destination=folder / "gagos-1.tar.gz")

    assert not killed.exists() and running.exists()


def test_a_restore_that_cannot_finish_puts_his_data_back(
    data, tmp_path, monkeypatch
) -> None:
    bundle = tmp_path / "gagos-1.tar.gz"
    recovery.create_backup(data_dir=data, destination=bundle)
    (data / "notes.txt").write_text("newer", encoding="utf-8")
    real = Path.rename

    def locked(self, target):
        if ".restore-" in self.name:
            raise PermissionError("in use by another program")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", locked)

    class Stop:
        def assert_operational(self) -> None:
            return None

    with pytest.raises(PermissionError, match="in use by another program"):
        recovery.restore_backup(
            bundle=bundle,
            data_dir=data,
            safety_backup=tmp_path / "safety.tar.gz",
            emergency_stop=Stop(),
        )
    assert (data / "notes.txt").read_text(encoding="utf-8") == "newer"
