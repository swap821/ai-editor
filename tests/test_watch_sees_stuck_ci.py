"""The health watch sees CI that is stuck, not only CI that failed (2026-12-13).

On 2026-12-12 #863's Windows backend-tests crawled through Hugging Face
rate-limit retries for 2 h 47 min; a healthy run takes 50-58 min. On 12-13,
after five merges in five minutes, master's CI sat queued for an hour behind
runs of branches already merged. Both times the watch logged "0 failed, no
findings": a run that has not finished has not failed. Now a run still queued
after 30 minutes, or running past twice its workflow's usual time, rings once.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.test_health_watch import hw

NOW = datetime(2026, 12, 13, 5, 0, tzinfo=timezone.utc)


def _iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def _done(rid: int, minutes: float, name: str = "CI", conclusion: str = "success"):
    """A finished run that took *minutes* from start to finish."""
    return {
        "databaseId": rid,
        "workflowName": name,
        "status": "completed",
        "conclusion": conclusion,
        "createdAt": _iso(600 + minutes),
        "startedAt": _iso(600 + minutes),
        "updatedAt": _iso(600),
        "headBranch": "master",
        "url": f"https://example.invalid/runs/{rid}",
    }


def _open(rid: int, minutes_ago: float, *, status="in_progress", name="CI", branch="b"):
    return {
        "databaseId": rid,
        "workflowName": name,
        "status": status,
        "conclusion": "",
        "createdAt": _iso(minutes_ago),
        "startedAt": _iso(minutes_ago),
        "updatedAt": _iso(1),
        "headBranch": branch,
        "url": f"https://example.invalid/runs/{rid}",
    }


#: CI's usual time here is 55 minutes (the median of three successes).
HISTORY = [_done(1, 50), _done(2, 55), _done(3, 58)]


def _check(listing, seen=None):
    return hw.check_stuck_ci(seen or {}, runs=lambda: listing, now=NOW)


def test_the_12_12_hang_rings() -> None:
    """#863's run: 167 minutes in, where CI usually takes 55."""
    state, findings, seen = _check(
        HISTORY + [_open(863, 167, branch="state/2026-12-12-night")]
    )
    assert state == {"checked": True, "runs": 4, "stuck": 1, "new": 1}
    [finding] = findings
    assert finding.kind == "stuck"
    assert finding.title == "CI is stuck: 1 run(s) far past their usual time"
    assert "CI on state/2026-12-12-night: 167 min, usually 55" in finding.detail
    assert list(seen) == ["863"]


def test_the_12_13_queue_rings() -> None:
    """Master's CI queued an hour behind runs of merged branches."""
    _, findings, _ = _check(
        HISTORY + [_open(864, 60, status="queued", branch="master")]
    )
    [finding] = findings
    assert "CI on master: queued 60 min" in finding.detail


def test_a_healthy_run_is_left_alone() -> None:
    """In progress for 100 minutes of a usual 55: slow, but under twice."""
    state, findings, seen = _check(
        HISTORY + [_open(9, 100), _open(10, 20, status="queued")]
    )
    assert (state["stuck"], findings, seen) == (0, [], {})


def test_one_jam_is_one_doorbell() -> None:
    """A run stuck all evening rings once; a second run joining the jam rings
    again, naming both."""
    _, first, seen = _check(HISTORY + [_open(7, 130)])
    _, again, seen = _check(HISTORY + [_open(7, 160)], seen)
    _, joined, seen = _check(
        HISTORY + [_open(7, 190), _open(8, 45, status="queued")], seen
    )
    assert len(first) == 1 and again == []
    [finding] = joined
    assert finding.title == "CI is stuck: 2 run(s) far past their usual time"
    assert "queued 45 min" in finding.detail and "190 min, usually 55" in finding.detail
    assert sorted(seen) == ["7", "8"]


def test_a_run_that_finishes_leaves_the_memory() -> None:
    """Only runs still stuck are remembered, so the file cannot grow forever."""
    _, _, seen = _check(HISTORY + [_open(7, 130)])
    _, findings, seen = _check(HISTORY, seen)
    assert (findings, seen) == ([], {})


def test_the_usual_time_counts_only_successes() -> None:
    """A cancelled run's short life or a failure is not a workflow's usual time."""
    listing = HISTORY + [
        _done(4, 2, conclusion="cancelled"),
        _done(5, 3, conclusion="cancelled"),
        _done(6, 1, conclusion="failure"),
    ]
    assert hw.usual_minutes(listing) == {"CI": 55}


def test_too_few_successes_fall_back_to_a_generous_bound() -> None:
    """Two samples do not make a usual time: an unknown workflow rings only
    past four hours, so a rare long job is not called stuck."""
    listing = [_done(1, 10, name="Nightly"), _done(2, 12, name="Nightly")]
    assert hw.usual_minutes(listing) == {}
    _, early, _ = _check(listing + [_open(5, 200, name="Nightly")])
    _, late, _ = _check(listing + [_open(5, 250, name="Nightly")])
    assert early == []
    assert "250 min, its usual time unknown" in late[0].detail


def test_each_workflow_has_its_own_usual_time() -> None:
    """CodeQL usually takes 3 minutes: 10 minutes in is stuck for it, and
    would be nothing for CI."""
    codeql = [
        _done(11, 3, name="CodeQL"),
        _done(12, 3, name="CodeQL"),
        _done(13, 4, name="CodeQL"),
    ]
    _, findings, _ = _check(
        HISTORY + codeql + [_open(20, 10, name="CodeQL"), _open(21, 10)]
    )
    [finding] = findings
    assert "CodeQL on b: 10 min, usually 3" in finding.detail
    assert "CI on b" not in finding.detail


def test_not_being_able_to_look_is_logged_not_notified() -> None:
    def gh_missing():
        raise FileNotFoundError("gh")

    state, findings, seen = hw.check_stuck_ci({"7": "x"}, runs=gh_missing, now=NOW)
    assert state["checked"] is False and findings == [] and seen == {"7": "x"}


def test_a_cycle_rings_it_logs_it_and_remembers_it(tmp_path: Path) -> None:
    shown: list[tuple[str, str]] = []
    listing = HISTORY + [_open(863, 60 * 24 * 365, branch="state/2026-12-12-night")]

    def cycle():
        return hw.run_once(
            data_dir=tmp_path,
            notify=lambda t, b: shown.append((t, b)) or True,
            ollama_check=lambda: ({"available": True}, []),
            ci_runs=lambda: [],
            recent_runs=lambda: listing,
            open_pulls=lambda: [],
            brief=lambda: {},
            sandbox=lambda seen: ({}, [], seen),
            attestation=lambda seen: ({}, [], seen),
        )

    cycle()
    cycle()
    assert [t for t, _ in shown] == ["CI is stuck: 1 run(s) far past their usual time"]
    first = json.loads(
        (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert first["stuck"]["stuck"] == 1
    assert list(
        json.loads((tmp_path / "stuck_seen.json").read_text(encoding="utf-8"))
    ) == ["863"]


def test_the_watch_asks_every_branch_not_only_master(monkeypatch) -> None:
    """The 12-12 hang was on a PR branch: the listing must not be master's."""
    import subprocess

    asked: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

    monkeypatch.setattr(hw.subprocess, "run", fake_run)
    assert hw.gh_recent_runs() == []
    [argv] = asked
    assert argv[:3] == ["gh", "run", "list"] and "--branch" not in argv
    fields = argv[argv.index("--json") + 1].split(",")
    assert {"startedAt", "updatedAt", "headBranch", "status"} <= set(fields)
