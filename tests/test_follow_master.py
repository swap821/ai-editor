"""After the operator's merge GAGOS updates itself, and only when it may."""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path

import pytest

from aios import config
from tools import daily_backend, follow_master
from tools.follow_master import REQUIRED, Step, back, next_step, take

NOW = 1_800_000_000.0


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _commit(repo: Path, name: str, text: str = "x") -> str:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", f"change {name}")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """GitHub, the checkout that runs, and a pull request merged into master."""
    github, live, data = tmp_path / "github", tmp_path / "live", tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", data)
    for name in ("REPRESENTATIVE_CONTEXT_DB_PATH", "CORTEX_BUS_DB", "APPROVAL_DB_PATH"):
        monkeypatch.setattr(config, name, data / getattr(config, name).name)
    github.mkdir()
    data.mkdir()
    _git(github, "init", "-q", "-b", "master")
    _commit(github, "a.py")
    _git(tmp_path, "clone", "-q", str(github), str(live))
    _git(github, "switch", "-qc", "work")
    pull = _commit(github, "b.py")
    _git(github, "switch", "-q", "master")
    # As GitHub writes it: the pull request's own title in the second paragraph.
    said = ("-m", "Merge pull request #7 from work", "-m", "One sign-in a day")
    _git(github, "merge", "-q", "--no-ff", *said, "work")
    return github, live, data, pull


def _checks(**said: str | None):
    """GitHub's answer for the commit given: every check says the same."""
    return lambda _repo, sha: [
        {"name": n, "conclusion": said[sha]} for n in REQUIRED if sha in said
    ]


def _passed(_repo, _sha):
    return [{"name": n, "conclusion": "success"} for n in REQUIRED]


def _ask(live, checks=_passed, at: float = NOW, **more):
    return next_step(live, checks=checks, now=lambda: at, **more)


def test_it_takes_his_merge_and_can_go_back(world) -> None:
    github, live, data, _ = world
    step, why = _ask(live)
    assert why == "" and step.titles == ("One sign-in a day",)
    assert take(live, step) and (live / "b.py").exists()
    assert _git(live, "rev-parse", "HEAD") == _git(github, "rev-parse", "HEAD")
    assert _ask(live) == (None, "up to date")
    assert back(live, step) and not (live / "b.py").exists()
    assert _ask(live, refused=step.after)[1].endswith("that is for a person")


def test_the_tests_of_the_pull_request_count_for_its_merge(world) -> None:
    """Master's own run ends an hour later, on the same files."""
    github, live, data, pull = world
    assert _ask(live, _checks(**{pull: "success"}))[0] is not None
    assert _ask(live, _checks(**{pull: "failure"}))[1].startswith(
        "GitHub's checks failed: backend"
    )
    assert _ask(live, _checks(**{pull: None}))[1] == (
        "GitHub has not finished testing it"
    )
    assert _ask(live, lambda *_: None)[1] == "GitHub did not answer"
    # Something came in beside it: then its tests do not speak for the merge.
    _git(github, "switch", "-qc", "more", pull)
    second = _commit(github, "c.py")
    _git(github, "switch", "-q", "master")
    _commit(github, "d.py")
    _git(github, "merge", "-q", "--no-ff", "-m", "Merge pull request #8", "more")
    assert _ask(live, _checks(**{second: "success"}))[0] is None


def test_it_waits_for_a_better_moment(world) -> None:
    _, live, data, _ = world
    lock = data / "gagos_daily" / "job.lock"
    lock.parent.mkdir()
    lock.write_text("1")
    assert _ask(live)[1] == "GAGOS works its hour"
    lock.unlink()

    def fill(db: Path, table: str, value: object) -> None:
        with sqlite3.connect(db) as conn:
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute(
                f"CREATE TABLE {table} (recorded_at, created_at, expires_at, event_type)"
            )
            conn.execute(
                f"INSERT INTO {table} VALUES (?, ?, ?, 'turn.started')", (value,) * 3
            )
        conn.close()

    chat = (config.REPRESENTATIVE_CONTEXT_DB_PATH, "representative_context_receipts")
    work = (config.CORTEX_BUS_DB, "cortex_events")
    fill(*chat, "2027-01-15T07:55:00+00:00")  # five minutes ago
    assert _ask(live)[1] == "GAGOS was used just now"
    fill(*chat, "2027-01-15T07:00:00+00:00")
    fill(*work, "2027-01-15 07:55:00")  # SQLite's own form, in UTC
    assert _ask(live)[1] == "GAGOS was used just now"
    fill(*work, "2027-01-15 07:00:00")
    fill(config.APPROVAL_DB_PATH, "approval_pending", NOW + 60)
    assert _ask(live)[1] == "a permission is open"
    fill(config.APPROVAL_DB_PATH, "approval_pending", NOW - 60)
    assert _ask(live)[0] is not None
    config.CORTEX_BUS_DB.write_bytes(b"no database at all" * 100)
    assert _ask(live)[1].startswith("it cannot be told")


def test_it_does_not_begin_just_before_the_hour(world) -> None:
    _, live, _, _ = world

    def at(minute: int):
        return _ask(live, at=NOW + 60 * minute)[1]  # NOW is a full hour

    assert [at(m) for m in (37, 38, 49)] == ["", *["GAGOS's hour starts soon"] * 2]
    assert at(50) == ""


@pytest.mark.parametrize(
    "name", ["requirements.txt", "frontend/package-lock.json", "Dockerfile.verify"]
)
def test_what_must_be_installed_first_is_for_a_person(world, name) -> None:
    github, live, data, _ = world
    _commit(github, name)
    assert _ask(live)[1] == f"something must be installed first: {name}"


def test_changes_of_his_own_are_never_touched(world) -> None:
    _, live, data, _ = world
    (live / "a.py").write_text("his own")
    assert _ask(live)[1] == follow_master.CHANGED_HERE
    _git(live, "checkout", "-q", "a.py")
    _commit(live, "mine.py")
    assert _ask(live)[1] == follow_master.NOT_CONTINUED
    _git(live, "switch", "-qc", "other")
    assert _ask(live)[1] == follow_master.CHANGED_HERE


# --- the watchdog that uses it ----------------------------------------------


@pytest.fixture()
def watchdog(monkeypatch, tmp_path):
    """``daily_backend.py up`` with a merge waiting; what it did, in order."""
    did: list[str] = []
    step = Step("a" * 40, "b" * 40, ("Merge pull request #7", "One sign-in a day"))
    health = {"now": 200}
    monkeypatch.setattr(daily_backend, "STATE", tmp_path / "daily.json")
    monkeypatch.setattr(daily_backend, "SERVICES", tmp_path)
    monkeypatch.setattr(daily_backend, "_ensure_face", lambda: "answers")
    monkeypatch.setattr(daily_backend, "_docker_answers", lambda: True)
    monkeypatch.setattr(follow_master, "why_not_now", lambda now: "")
    monkeypatch.setattr(daily_backend, "_health", lambda port: health["now"])
    monkeypatch.setattr(daily_backend, "_running_ours", lambda state, name: 5)
    monkeypatch.setattr(daily_backend, "_stop_ours", lambda: did.append("stop"))
    monkeypatch.setattr(daily_backend, "_tell", lambda text: did.append(text))
    monkeypatch.setattr(daily_backend.face_check, "look", lambda: "")
    monkeypatch.setattr(daily_backend, "_face_is_current", lambda: True)
    monkeypatch.setattr(
        follow_master, "take", lambda repo, s: did.append("take") or True
    )
    monkeypatch.setattr(
        follow_master, "back", lambda repo, s: did.append("back") or True
    )
    monkeypatch.setattr(
        follow_master,
        "next_step",
        lambda repo, *, refused: (
            (None, "refused before") if refused == step.after else (step, "")
        ),
    )
    monkeypatch.setattr(daily_backend, "status", lambda args: 0)
    monkeypatch.setattr(daily_backend, "check", lambda args: 0)
    return did, health, step, monkeypatch


def test_the_new_code_starts_itself(watchdog) -> None:
    """The process that updates still runs the old code: its settings are old."""
    did, _, _, monkeypatch = watchdog
    monkeypatch.setattr(
        daily_backend, "_up_again", lambda args: did.append("start") or 0
    )
    assert daily_backend.main(["up"]) == 0
    assert did == [
        "take",
        "stop",
        "start",
        "Your merge is live: Merge pull request #7; One sign-in a day",
    ]


@pytest.mark.parametrize(
    ("look", "added"),
    [
        (
            lambda: "the being is not drawn",
            ". But look at the face: the being is not drawn",
        ),
        (lambda: 1 / 0, ""),
    ],
)
def test_live_is_said_of_the_face_only_when_it_is_there(watchdog, look, added) -> None:
    did, _, _, monkeypatch = watchdog
    monkeypatch.setattr(daily_backend, "_up_again", lambda args: 0)
    monkeypatch.setattr(daily_backend.face_check, "look", look)
    daily_backend.main(["up"])
    assert did[-1] == (
        "Your merge is live: Merge pull request #7; One sign-in a day" + added
    )


def test_a_merge_that_does_not_start_is_undone_once(watchdog) -> None:
    did, health, step, monkeypatch = watchdog
    answers = iter([None, 200])  # the new code stays silent, the old one answers

    def start(_args) -> int:
        did.append("start")
        health["now"] = next(answers)
        return 0

    monkeypatch.setattr(daily_backend, "_up_again", start)
    daily_backend.main(["up"])
    assert did[:6] == ["take", "stop", "start", "stop", "back", "start"]
    assert "did not start" in did[6] and "runs again" in did[6]
    did.clear()
    daily_backend.main(["up"])
    assert did == [], "a quarter-hour later it is not tried again"


def test_what_git_refuses_stops_nothing_and_is_told_once(watchdog) -> None:
    """An untracked file in the way would refuse it at every quarter-hour."""
    did, _, _, monkeypatch = watchdog
    monkeypatch.setattr(follow_master, "take", lambda repo, s: False)
    daily_backend.main(["up"])
    assert len(did) == 1 and did[0].startswith("Your merge is not live: git refused")
    daily_backend.main(["up"])
    assert len(did) == 1
    assert "updating" not in daily_backend._read_state()


def test_what_a_person_must_do_first_is_told_once(watchdog) -> None:
    did, _, step, monkeypatch = watchdog
    waits = {"for": f"{follow_master.INSTALL_FIRST}: requirements.txt"}
    monkeypatch.setattr(
        follow_master, "next_step", lambda repo, *, refused: (None, waits["for"])
    )
    for _ in range(2):
        daily_backend.main(["up"])
    assert did == [
        "Your merge is not live yet: something must be installed first: "
        "requirements.txt. Claude Code can do it."
    ]
    waits["for"] = "GitHub has not finished testing it"
    daily_backend.main(["up"])
    assert len(did) == 1, "what passes by itself is not told"


def test_the_toast_is_loaded_before_the_files_change() -> None:
    """Loaded after the update, it would be new code inside the old process."""
    assert daily_backend.health_watch.windows_toast


@pytest.mark.parametrize("reason", ["not ours", "no docker", "his hour", "late"])
def test_what_it_cannot_start_again_is_not_stopped(watchdog, reason) -> None:
    did, _, _, monkeypatch = watchdog
    if reason == "not ours":
        monkeypatch.setattr(daily_backend, "_running_ours", lambda state, name: None)
    elif reason == "no docker":
        monkeypatch.setattr(daily_backend, "_docker_answers", lambda: False)
    elif reason == "his hour":  # began while GitHub was asked
        monkeypatch.setattr(follow_master, "why_not_now", lambda now: "it works")
    else:  # the starter would end this run in the middle of the update
        monkeypatch.setattr(daily_backend, "UPDATE_BEGINS_WITHIN_S", -1)
    daily_backend.main(["up"])
    assert did == []


@pytest.mark.parametrize("taken", [True, False])
def test_an_update_that_was_cut_off_is_finished(watchdog, taken) -> None:
    """The power fails in the middle. At the next start the new code is tried if it
    is here already; if not, the merge is simply still waiting."""
    did, health, step, monkeypatch = watchdog

    class PowerCut(Exception):
        pass

    def cut(*_args):
        raise PowerCut

    with monkeypatch.context() as failing:
        if taken:
            failing.setattr(daily_backend, "_stop_ours", cut)
        else:
            failing.setattr(follow_master, "take", cut)
        with pytest.raises(PowerCut):
            daily_backend.main(["up"])
    did.clear()
    monkeypatch.setattr(follow_master, "runs_here", lambda repo, s: taken)
    monkeypatch.setattr(
        daily_backend, "_up_again", lambda args: did.append("start") or 0
    )
    daily_backend.main(["up"])
    assert did[:-1] == (["stop", "start"] if taken else ["take", "stop", "start"])
    assert did[-1].startswith("Your merge is live")
    assert "updating" not in daily_backend._read_state()


def test_the_start_an_update_runs_does_not_update(watchdog) -> None:
    did, _, _, monkeypatch = watchdog
    monkeypatch.setenv(daily_backend.STARTING, "1")
    daily_backend.main(["up"])
    assert did == []
