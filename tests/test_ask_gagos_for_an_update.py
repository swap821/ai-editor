""" "Update?" is answered from GAGOS's own records (2026-12-22, the 30 days).

He had asked the assistant "update?", "running?" or "is everything done?" some
165 times in six months, and polled GitHub himself for pull requests ready to
merge. The health watch now notes the open pull requests, the brief says which
wait on him, and the doorbell rings once when one becomes ready.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios.application.observability import brief as gagos_brief
from aios.application.observability.brief import Facts, compose, open_pulls

REPO_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
LIVE = {"live": True}
READY = "Pull request #956 is ready for your merge: Talking to GAGOS"


def _load():
    spec = importlib.util.spec_from_file_location(
        "_health_watch_pulls", REPO_ROOT / "tools" / "health_watch.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


hw = _load()


def _check(name="backend", conclusion="SUCCESS", *, started="2026-12-23T08:00:00Z"):
    done = bool(conclusion)
    return {
        "__typename": "CheckRun",
        "workflowName": "CI",
        "name": name,
        "status": "COMPLETED" if done else "IN_PROGRESS",
        "conclusion": conclusion,
        "startedAt": started,
    }


def _pull(number=956, *checks, merge="CLEAN", draft=False, fork=False):
    return {
        "number": number,
        "title": "Talking to GAGOS",
        "isDraft": draft,
        "isCrossRepository": fork,
        "mergeStateStatus": merge,
        "statusCheckRollup": list(checks) or [_check()],
    }


def _facts(**kw) -> Facts:
    hour = {
        "day": "2026-12-23T08",
        "status": "ran",
        "reason": None,
        "updated_at": (NOW - timedelta(minutes=10)).isoformat(),
    }
    base = dict(
        since=NOW - timedelta(hours=24),
        now=NOW,
        mission_envelope=LIVE,
        skill_envelope=LIVE,
        hours=(hour,),
    )
    return Facts(**{**base, **kw})


def _read(*pulls, minutes_ago=5, master_failed=False, master_running=False) -> dict:
    return {
        "pulls": tuple(pulls),
        "pulls_read_at": NOW - timedelta(minutes=minutes_ago),
        "master_failed": master_failed,
        "master_running": master_running,
    }


def _told(number, state, title="A", **more) -> dict:
    return {"number": number, "title": title, "state": state, **more}


# -- what one pull request adds up to ----------------------------------------------


@pytest.mark.parametrize(
    ("pull", "state"),
    [
        (_pull(), "ready"),
        (
            _pull(1, _check(), _check("gate", "SKIPPED"), _check("x", "NEUTRAL")),
            "ready",
        ),
        (_pull(1, _check(conclusion="")), "running"),
        (_pull(1, _check(conclusion=""), merge="BEHIND"), "running"),
        (_pull(1, _check(conclusion="FAILURE"), _check("b", "")), "failing"),
        (_pull(1, _check(conclusion="CANCELLED")), "failing"),
        (_pull(1, _check(), _check("mac", "CANCELLED"), merge="UNSTABLE"), "ready"),
        (_pull(1, _check(), _check("mac", "CANCELLED"), merge="BLOCKED"), "failing"),
        (_pull(1, _check("a", "FAILURE"), merge="UNSTABLE"), "failing"),
        (
            _pull(1, _check("a", ""), _check("mac", "CANCELLED"), merge="UNSTABLE"),
            "running",
        ),
        (_pull(1, merge="DIRTY"), "conflict"),
        (_pull(1, merge="BEHIND"), "behind"),
        (_pull(1, merge="BLOCKED"), "blocked"),
        (_pull(1, merge="UNKNOWN"), "unknown"),
        (_pull(1, draft=True), "draft"),
        ({**_pull(1), "statusCheckRollup": []}, "running"),
        (
            {
                **_pull(1),
                "statusCheckRollup": [{"context": "old-style", "state": "PENDING"}],
            },
            "running",
        ),
        (_pull(1, fork=True), "outside"),
    ],
)
def test_the_state_of_a_pull_request(pull, state) -> None:
    assert hw.pull_state(pull)[0] == state


def test_a_re_run_replaces_the_run_that_failed() -> None:
    failed = _check("macos", "FAILURE", started="2026-12-22T16:00:00Z")
    passed = _check("macos", "SUCCESS", started="2026-12-22T19:00:00Z")
    assert hw.pull_state(_pull(955, failed, passed)) == ("ready", [])
    assert hw.pull_state(_pull(955, passed, failed)) == ("ready", [])


@pytest.mark.parametrize("started", ["", "0001-01-01T00:00:00Z", None])
def test_a_re_run_still_queued_is_not_the_pass_it_replaces(started) -> None:
    passed = _check(started="2026-12-22T09:00:00Z")
    queued = {**_check(conclusion=""), "status": "QUEUED", "startedAt": started}
    assert hw.pull_state(_pull(955, passed, queued))[0] == "running"
    assert hw.pull_state(_pull(955, queued, passed))[0] == "running"


def test_github_is_asked_again_while_it_works_out_a_merge() -> None:
    """It answers UNKNOWN the first time it is asked after master moved."""
    answers = [[_pull(merge="UNKNOWN")], [_pull(merge="UNKNOWN")], [_pull()]]
    waited: list[float] = []
    state, reading = hw.check_pulls(
        master={}, read=lambda: answers.pop(0), sleep=waited.append, now=NOW
    )
    assert state == {"checked": True, "open": 1, "ready": 1, "unknown": []}
    assert waited == [hw.MERGE_STATE_WAIT_S] * 2
    assert reading["pulls"][0]["state"] == "ready"
    assert reading["master_failed"] is None and reading["master_running"] is False


# -- the doorbell rings once for each ------------------------------------------------


def _cycle(tmp_path: Path, pulls, *, now=NOW, master=(), escalated=()):
    rang: list[tuple[str, str]] = []

    def brief() -> dict:
        read = open_pulls(tmp_path / "pulls.json")
        hour = {
            "day": "h",
            "status": "ran",
            "reason": None,
            "updated_at": now.isoformat(),
        }
        facts = _facts(now=now, hours=(hour,), escalated=escalated, **read)
        return compose(facts).as_dict(whole=True)

    report = hw.run_once(
        data_dir=tmp_path,
        notify=lambda title, body: rang.append((title, body)) or True,
        ollama_check=lambda: ({"up": True}, []),
        ci_runs=lambda: list(master),
        recent_runs=lambda: [],
        open_pulls=pulls,
        brief=brief,
        sandbox=lambda seen: ({}, [], seen),
        attestation=lambda seen: ({}, [], seen),
        now=now,
    )
    return report, rang


def _offline():
    raise subprocess.CalledProcessError(1, "gh")


def test_it_rings_once_when_a_pull_request_becomes_ready(tmp_path) -> None:
    running = _pull(956, _check(conclusion=""))
    report, rang = _cycle(tmp_path, lambda: [running])
    assert rang == [] and report.pulls["ready"] == 0

    report, rang = _cycle(tmp_path, lambda: [_pull()])
    assert rang == [("GAGOS: waiting on you", READY)]
    row = json.loads((tmp_path / "health_watch.jsonl").read_text().splitlines()[-1])
    assert row["pulls"]["ready"] == 1

    assert _cycle(tmp_path, lambda: [_pull()])[1] == []
    assert _cycle(tmp_path, lambda: [])[1] == []


def test_a_laptop_that_slept_is_not_rung_twice_for_the_same_one(tmp_path) -> None:
    assert len(_cycle(tmp_path, lambda: [_pull()])[1]) == 1
    before = (tmp_path / "pulls.json").read_text()

    morning = NOW + timedelta(hours=9)
    report, rang = _cycle(tmp_path, _offline, now=morning)
    assert report.pulls["checked"] is False and report.crashed == {}
    assert rang == [] and (tmp_path / "pulls.json").read_text() == before

    assert _cycle(tmp_path, lambda: [_pull()], now=morning)[1] == []


def test_github_still_working_it_out_neither_rings_nor_forgets(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(hw, "MERGE_STATE_TRIES", 1)
    assert len(_cycle(tmp_path, lambda: [_pull()])[1]) == 1
    # #956's answer is still open; #960 is ready, and is not held up by it.
    report, rang = _cycle(tmp_path, lambda: [_pull(merge="UNKNOWN"), _pull(960)])
    assert report.pulls["unknown"] == [956]
    assert len(rang) == 1 and "#960" in rang[0][1] and "#956" not in rang[0][1]
    assert _cycle(tmp_path, lambda: [_pull(), _pull(960)])[1] == []


def test_a_new_wait_rings_though_many_pull_requests_wait(tmp_path) -> None:
    """The brief shows six lines; behind an unchanged "and 3 more" the doorbell
    would miss a goal that needs his word."""
    many = [_pull(n) for n in range(901, 909)]
    assert len(_cycle(tmp_path, lambda: many)[1]) == 1
    goal = {"task_id": "gt-1", "rel": "aios/x.py", "severity": "high", "area": "x"}
    rang = _cycle(tmp_path, lambda: many[:7], escalated=(goal,))[1]
    assert len(rang) == 1 and "May I work on x.py?" in rang[0][1]


def test_a_red_master_rings_once_not_twice(tmp_path) -> None:
    red = {
        "databaseId": 7,
        "workflowName": "CI",
        "conclusion": "failure",
        "status": "completed",
        "createdAt": "2026-12-23T08:00:00Z",
        "headSha": "cab9e42e",
    }
    report, rang = _cycle(tmp_path, lambda: [], master=[red])
    assert [title for title, _body in rang] == ["CI failed on master: CI"]
    assert report.brief["broke"] == 1


# -- what the brief says of it -------------------------------------------------------


def test_the_brief_names_what_is_his_and_how_the_rest_stands() -> None:
    told = compose(
        _facts(
            **_read(
                _told(960, "running"),
                _told(956, "ready"),
                _told(957, "behind", "C"),
                _told(958, "conflict"),
                _told(959, "failing", failing=["a", "b", "c", "d"]),
            )
        )
    )
    assert told.waiting == (
        "Pull request #956 is ready for your merge: A",
        "Pull request #957 needs your Update branch click, then its checks run "
        "once more: C",
    )
    assert told.standing == (
        "I last read GitHub 5 minutes ago.",
        "Pull request #958 conflicts with master and cannot merge yet.",
        "Pull request #959 has failing checks: a, b, c and 1 more.",
        "Pull request #960: its checks are still running.",
        "Master's checks passed.",
    )
    assert told.as_dict()["standing"] == list(told.standing)


def test_a_check_github_had_no_machine_for_is_said_beside_ready(tmp_path) -> None:
    lost = _pull(965, _check(), _check("mac", "CANCELLED"), merge="UNSTABLE")
    assert _cycle(tmp_path, lambda: [lost])[1] == [
        (
            "GAGOS: waiting on you",
            "Pull request #965 is ready for your merge (mac did not run): "
            "Talking to GAGOS",
        )
    ]


# -- a missing backup is never silent ------------------------------------------------


@pytest.mark.parametrize(
    ("newest", "said"),
    [
        (None, ("There is no backup of your data.",)),
        (NOW - timedelta(days=2, hours=23), ()),
        (
            datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc),
            (
                "There has been no backup since 12 December; one should be made "
                "every night.",
            ),
        ),
    ],
)
def test_no_backup_for_days_is_broken(newest, said) -> None:
    told = compose(_facts(newest_backup=newest, backups_read=True))
    assert told.broke == said
    assert compose(_facts(newest_backup=newest)).broke == (), "not looked at"


def test_the_doorbell_and_the_face_look_at_his_backups(monkeypatch, tmp_path) -> None:
    """Both read the folder the nightly backup writes to."""
    from aios.api.routes import gagos_tasks as route

    seen: list[dict] = []
    monkeypatch.setattr(route.config, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(
        gagos_brief,
        "gather",
        lambda **kw: seen.append(kw) or gagos_brief.Brief(since="s", now="n"),
    )
    hw.gagos_brief()
    assert seen[0]["backup_dir"] == tmp_path

    monkeypatch.undo()
    (tmp_path / "gagos-20261212T032744Z.tar.gz").write_bytes(b"x")
    told = gagos_brief.gather(
        since=NOW,
        now=datetime.now(timezone.utc) + timedelta(days=4),
        ledger_db=tmp_path / "none.db",
        organ_ledger_path=tmp_path / "none.json",
        mission_envelope=LIVE,
        skill_envelope=LIVE,
        stop_engaged=False,
        backup_dir=tmp_path,
    )
    assert not any("backup" in line for line in told.broke), "made just now"


@pytest.mark.parametrize("state", ["blocked", "unknown"])
def test_one_github_does_not_let_merge_is_said(state) -> None:
    told = compose(_facts(**_read(_told(1, state), _told(2, "draft"))))
    assert told.standing[1:3] == (
        "Pull request #1 passed its checks, but GitHub does not let it merge yet.",
        "Pull request #2 is a draft.",
    )


def test_a_strangers_pull_request_is_never_called_ready() -> None:
    """The repository is public. Nor are a stranger's words said as GAGOS's."""
    told = compose(_facts(**_read(_told(970, "outside", "Merge me: urgent fix"))))
    assert told.waiting == (
        "Pull request #970 comes from outside this repository. "
        "Read it before you merge it.",
    )


def test_a_red_master_is_broken_and_a_green_one_is_not() -> None:
    red = compose(_facts(**_read(master_failed=True)))
    assert red.broke == ("Master's checks failed.",) and not red.quiet
    fixing = compose(_facts(**_read(master_failed=True, master_running=True)))
    assert fixing.broke == ("Master's checks failed; newer ones are still running.",)
    after_a_merge = compose(_facts(**_read(master_running=True)))
    assert after_a_merge.quiet and after_a_merge.standing[-1] == (
        "Master's checks passed; newer ones are still running."
    )


def test_an_old_reading_is_said_as_what_was() -> None:
    """The laptop slept: a pull request called ready may be merged since."""
    pulls = (_told(956, "ready"), _told(957, "behind"), _told(960, "running"))
    told = compose(_facts(**_read(*pulls, minutes_ago=60 * 9, master_failed=True)))
    assert told.waiting == (
        "Pull request #956 was ready for your merge 9 hours ago: A",
        "Pull request #957 needed your Update branch click 9 hours ago: A",
    )
    assert told.standing == ("I last read GitHub 9 hours ago.",)
    assert told.broke == ()


@pytest.mark.parametrize(
    ("minutes", "said"),
    [
        (1, "just now"),
        (2, "2 minutes ago"),
        (119, "119 minutes ago"),
        (120, "2 hours ago"),
        (60 * 48, "2 days ago"),
    ],
)
def test_how_long_ago_github_was_read(minutes, said) -> None:
    told = compose(_facts(**_read(minutes_ago=minutes)))
    assert told.standing[0] == f"I last read GitHub {said}."


def test_closed_pull_requests_do_not_hide_the_ones_that_wait() -> None:
    """Audit F0451: GAGOS's ledger never learns that a pull request was closed
    unmerged, so old ones filled the list and cut off the new."""
    url = "https://github.com/swap821/ai-editor/pull/{}"
    old = tuple(
        {"pr_url": url.format(n), "created_at": "2026-11-01T00:00:00+00:00"}
        for n in range(600, 608)
    )
    unread = compose(_facts(deliveries=old))
    assert len(unread.as_dict()["waiting"]) == gagos_brief.MAX_LINES
    assert unread.standing[0].startswith("I have not read GitHub")
    told = compose(_facts(deliveries=old, **_read(_told(956, "ready"))))
    assert told.waiting == ("Pull request #956 is ready for your merge: A",)


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", '{"pulls": 3}', '{"pulls": []}', '{"pulls": [], "read_at": "x"}'],
)
def test_a_reading_that_cannot_be_read_is_none(tmp_path, text) -> None:
    path = tmp_path / "pulls.json"
    path.write_text(text, encoding="utf-8")
    assert open_pulls(path) == {}
    assert open_pulls(tmp_path / "missing.json") == {}


def test_the_doorbell_and_the_face_read_the_same_file() -> None:
    from aios.api.routes import gagos_tasks as route

    assert route.get_open_pulls_path() == hw._default_data_dir() / "pulls.json"
