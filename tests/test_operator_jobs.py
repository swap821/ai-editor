"""The operator's jobs for GAGOS itself (plan step 18, 2026-12-27): "Make it a job" went
into a copy from October and led nowhere. It now goes through GAGOS's own stations, alone
and at once, to a pull request, and says at any moment how far it is."""

from __future__ import annotations

import os
import subprocess
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aios.maintenance import daily_work as dw
from aios.maintenance import goal_intake
from aios.maintenance.sandbox_tests import PASSED, SandboxVerdict
from aios.operations import council_origination, operator_jobs
from aios.operations.operator_jobs import Found, put
from tests.test_gagos_daily import (
    AFTER,
    BEFORE,
    REL,
    _accepted,
    _deliver_args,
    _git,
    origin_and_worktree,  # noqa: F401 - a fixture
)
from tools import gagos_daily as tool
from tools.gagos_daily_parts import missions

LONG_AGO = datetime(2026, 1, 1, tzinfo=timezone.utc)
FOUND = Found("Show five lines instead of three.", (REL,), "The panel has five lines.")


@pytest.fixture()
def led(tmp_path, monkeypatch) -> dw.DailyLedger:
    ledger = dw.DailyLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(tool, "ledger", lambda: ledger)
    return ledger


def _change(led, tid, *, verdict="accept"):
    """What a mission's run leaves in the ledger: the change, its tests, its reviews."""
    pid = led.record_proposal(
        dw.Finding(REL, dw.TASK_RULE, ()),
        base_text=BEFORE,
        base_commit="c" * 40,
        model="claude-fable-5-2",
        new_text=AFTER,
        verdict=dw.StaticVerdict(True, "", 1),
    )
    assert led.take_task(tid, pid)
    led.record_sandbox(
        pid, SandboxVerdict(PASSED, "2 tests pass", tests=(), passed_count=2).to_json()
    )
    for name in dw.REQUIRED_REVIEWERS:
        led.record_review(
            pid, name, model="opus", verdict=verdict, reason="as it was asked"
        )
    return pid


def _stand(led, *, works=True):
    (job,) = operator_jobs.jobs(led, since=LONG_AGO, works=works)
    return job["station"], job["text"]


# ------------------------------------------------------------------- how far it is


def test_a_job_says_at_every_station_how_far_it_is(led, tmp_path) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    told = [_stand(led, works=False), _stand(led)]
    led.record_origination(tid, {"state": operator_jobs.STARTED})
    told.append(_stand(led))
    led.record_origination(tid, {"state": "awaiting_approval", "mission_id": "m-1"})
    told.append(_stand(led))
    pid = led.record_proposal(
        dw.Finding(REL, dw.TASK_RULE, ()),
        base_text=BEFORE,
        base_commit="c" * 40,
        model="m",
        new_text=AFTER,
        verdict=dw.StaticVerdict(True, "", 1),
    )
    led.take_task(tid, pid)
    told.append(_stand(led))
    led.record_sandbox(
        pid, SandboxVerdict(PASSED, "fine", tests=(), passed_count=1).to_json()
    )
    told.append(_stand(led))
    for name in dw.REQUIRED_REVIEWERS:
        led.record_review(pid, name, model="opus", verdict="accept", reason="good")
    told.append(_stand(led))
    led.record_delivery(pid, branch="b", outcome="committed", commit_sha="c")
    led.set_pr([pid], "https://github.com/o/r/pull/991")
    told.append(_stand(led, works=False))

    assert [station for station, _ in told] == [
        "waiting",
        "waiting",
        "council",
        "writer",
        "tests",
        "review",
        "delivery",
        "ready",
    ]
    assert told[-1][1] == (
        "Done: pull request #991. GitHub tests it, then it waits for your merge."
    )


def test_a_first_try_that_did_not_hold_is_no_failure_while_the_job_runs(
    led, tmp_path
) -> None:
    """2026-12-27: its writer is asked once more, so "failed" would be untrue."""
    tid = put(led, FOUND, project_root=tmp_path)
    led.record_origination(tid, {"state": "awaiting_approval", "mission_id": "m-1"})
    _change(led, tid, verdict="reject")
    repairs = ("writer", "The first try did not hold. A writer repairs it.")
    assert _stand(led) == repairs
    # The hour that worked on it is gone: nothing repairs it any more.
    assert _stand(led, works=False)[0] == "failed"
    led.return_task(tid, f"{operator_jobs.AGAIN}: the reviewer rejects: claude: no")
    assert _stand(led) == repairs
    led.record_origination(tid, {"state": "run_failed", "reason": "the sandbox: broke"})
    assert _stand(led)[0] == "failed"


def test_a_second_try_that_does_not_hold_has_failed_at_once(led, tmp_path) -> None:
    """2026-12-27, a reviewer of #993: the list went on saying "a writer repairs it"
    until the run was over, and nobody repaired anything any more."""
    tid = put(led, FOUND, project_root=tmp_path)
    led.record_origination(tid, {"state": "awaiting_approval", "mission_id": "m-1"})

    def answer(refusal: str) -> str:
        pid = led.record_proposal(
            dw.Finding(REL, dw.TASK_RULE, ()),
            base_text=BEFORE,
            base_commit="c" * 40,
            model="m",
            new_text=AFTER,
            verdict=None,
            refusal=refusal,
            group_id=tid,
        )
        led.take_task(tid, pid)
        return pid

    first = answer("the proposal's own new tests fail: test_a.py")
    assert _stand(led)[0] == "writer"
    led.set_aside(first, "the proposal's own new tests fail: test_a.py")
    led.return_task(tid, f"{operator_jobs.AGAIN}: test_a.py")
    answer("the proposal's own new tests fail: test_b.py")
    station, text = _stand(led)
    assert station == "failed" and "test_b.py" in text


@pytest.mark.parametrize(
    ("state", "reason", "station", "text"),
    [
        (
            "run_failed",
            "the sandbox: broke: test_doorbell.py::test_three",
            "failed",
            "It did not work: tests fail with the change: test_doorbell.py::test_three.",
        ),
        (
            "run_failed",
            "the reviewer rejects: claude: it changes the wrong list.",
            "failed",
            "It did not work: the reviewer said no: claude: it changes the wrong list.",
        ),
        (
            "blocked",
            "Security denies: it opens a door",
            "failed",
            "It did not work: my council said no: Security denies: it opens a door.",
        ),
        ("run_failed", None, "failed", "It did not work: nobody said why."),
        (
            "refused",
            "today's 10 missions are used",
            "waiting",
            "It waits: today's 10 missions are used.",
        ),
        (
            "failed",
            "the council's deliberation failed: LLMError: Claude Code exited 1: You've "
            "hit your session limit · resets 9:30am",
            "waiting",
            "It waits: my plan has reached its limit. I go on when it lifts.",
        ),
    ],
)
def test_it_says_in_plain_words_why_it_failed_or_waits(
    led, tmp_path, state, reason, station, text
) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    led.record_origination(tid, {"state": state, "reason": reason})
    assert _stand(led, works=False) == (station, text)


def test_a_job_that_is_over_is_told_for_a_while_and_others_goals_never(
    led, tmp_path
) -> None:
    led.add_task(REL, "GAGOS's own", said_by="GAGOS (its self-critic)")
    old = put(led, FOUND, project_root=tmp_path)
    new = put(led, Found("Another.", ("aios/a.py",)), project_root=tmp_path)
    soon = datetime.now(timezone.utc) + timedelta(minutes=1)
    assert [j["id"] for j in operator_jobs.jobs(led, since=soon, works=True)] == [
        new,
        old,
    ], "the newest first; one that is not over is told however old it is"
    led.cancel_task(old)
    told = operator_jobs.jobs(led, since=LONG_AGO, works=True)
    assert [j["text"] for j in told] == ["It waits for its turn.", "You withdrew it."]
    assert [j["id"] for j in operator_jobs.jobs(led, since=soon, works=True)] == [new]


def _asked_by_gagos(led) -> str:
    """A goal of GAGOS's own that its clerk will not let run without the operator."""
    tid = led.add_task(
        REL, "Read longer files.", said_by="GAGOS (its self-critic)", council=True
    )
    led.record_intake(tid, {"state": "escalated", "clerk": {}, "reason": ""})
    return tid


def test_a_goal_they_said_yes_to_is_a_job_from_then_on(led) -> None:
    tid = _asked_by_gagos(led)
    rests, begin = date(2026, 12, 28), date(2027, 1, 8)

    def told(today):
        return operator_jobs.jobs(
            led, since=LONG_AGO, works=True, begin=begin, today=today
        )

    assert told(rests) == [], "it waits for their word: a question, no job yet"
    assert led.let_goal(tid, said_by="the operator") is None
    (job,) = told(rests)
    assert (job["id"], job["job"], job["asked"]) == (tid, "Read longer files.", "me")
    assert (job["station"], job["over"]) == ("waiting", False)
    assert job["text"] == "I begin on 8 January: until then my own work rests."
    (job,) = told(begin)
    assert job["text"] == "It waits for its turn."


def test_a_yes_is_told_when_the_work_really_begins() -> None:
    """The operator said yes on 2026-12-27 and was promised one of the next working
    hours. GAGOS's own work rested until 8 January."""
    begin = date(2027, 1, 8)
    said = operator_jobs.begins(begin, date(2027, 1, 7))
    assert said == "I begin on 8 January: until then my own work rests."
    assert "next working hours" in operator_jobs.begins(begin, begin)


def test_a_finished_job_is_told_until_its_change_is_merged(led, tmp_path) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    led.record_origination(tid, {"state": "awaiting_approval"})
    pid = _change(led, tid)
    url = "https://github.com/x/y/pull/77"
    led.record_delivery(pid, branch="b", commit_sha="c" * 40, pr_url=url, outcome="ok")
    later = datetime.now(timezone.utc) + timedelta(days=2)

    def told(**more):
        jobs = operator_jobs.jobs(led, since=later, works=False, **more)
        return [(j["station"], j["asked"], j["pr_url"]) for j in jobs]

    assert told() == [], "nobody knows that it still waits"
    assert told(open_pulls={77}) == [("ready", "you", url)]
    assert told(open_pulls={78}) == [], "closed without a merge"
    led.record_merged(url)
    (job,) = operator_jobs.jobs(led, since=LONG_AGO, works=False, open_pulls={77})
    assert (job["station"], job["over"]) == ("merged", True)
    assert job["text"] == "It is part of me now."


def test_a_merged_change_is_part_of_it_from_its_next_start(led, tmp_path) -> None:
    """The ledger hears of a merge only in GAGOS's next hour. Till then the room would
    say "waits for your merge", up to an hour after GAGOS told that the merge is live."""
    tid = put(led, FOUND, project_root=tmp_path)
    led.record_origination(tid, {"state": "awaiting_approval"})
    url = "https://github.com/x/y/pull/77"
    led.record_delivery(
        _change(led, tid), branch="b", commit_sha="c" * 40, pr_url=url, outcome="ok"
    )

    def told(running):
        (job,) = operator_jobs.jobs(led, since=LONG_AGO, works=False, running=running)
        return job["station"], job["text"]

    assert told({76})[0] == "ready"
    assert told({77}) == ("merged", "It is part of me now.")


def test_the_running_code_says_which_pull_requests_are_in_it(
    tmp_path, monkeypatch
) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q", "-b", "master")
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("switch", "-qc", "work")
    git("commit", "-q", "--allow-empty", "-m", "Merge pull request #5 says a commit")
    git("switch", "-q", "master")
    git("merge", "-q", "--no-ff", "-m", "Merge pull request #7 from a/b", "work")
    assert operator_jobs.merges_in(tmp_path) == {7}
    assert operator_jobs.merges_in(tmp_path / "nowhere") == set()

    def gone(root):
        raise operator_jobs.StaticCheckUnavailable("git is not installed")

    monkeypatch.setattr(operator_jobs, "main_line", gone)
    assert operator_jobs.merges_in(tmp_path / "without-git") == set()


def test_the_page_may_ask_every_five_seconds(led, tmp_path, monkeypatch) -> None:
    """On 2026-12-28 one question took 2.4 seconds on the operator's laptop: for each of
    177 tasks it read the table of all changes, which holds their whole texts."""
    reads: list[str] = []
    really = led._db

    def watched():
        db = really()
        db.__enter__().set_trace_callback(reads.append)
        return db

    for n in range(12):
        led.add_task(REL, f"Goal {n}.", said_by="GAGOS (its self-critic)")
        assert led.let_goal(_asked_by_gagos(led), said_by="the operator") is None
    put(led, FOUND, project_root=tmp_path)
    monkeypatch.setattr(led, "_db", watched)
    told = operator_jobs.jobs(led, since=LONG_AGO, works=True)
    assert len(told) == 13
    changes = [r for r in reads if "FROM proposals" in r and "group_id" in r]
    assert len(changes) == 1, changes


def test_the_scouts_briefing_stands_in_for_the_clerks(led, tmp_path) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    seen = led.intakes()[tid]
    assert council_origination.admitted(seen)
    assert goal_intake.writer_briefing(seen) == "Done when: The panel has five lines."
    assert tid in led.held_for_council(), "no writer of the batch takes it"


def test_the_hour_is_started_at_once(tmp_path) -> None:
    asked = []

    def run(argv, **how):
        asked.append(argv)
        return SimpleNamespace(returncode=0)

    assert not operator_jobs.start_the_hour(run, tmp_path), "a copy has no hour"
    (tmp_path / "gagos_daily" / "logs").mkdir(parents=True)
    assert operator_jobs.start_the_hour(run, tmp_path)
    assert asked == [["schtasks", "/Run", "/TN", "\\GAGOS\\daily"]]

    def no_windows(argv, **how):
        raise FileNotFoundError("schtasks")

    assert not operator_jobs.start_the_hour(no_windows, tmp_path)

    assert not operator_jobs.hour_works(tmp_path)
    lock = tmp_path / "gagos_daily" / "job.lock"
    lock.write_text("42")
    assert operator_jobs.hour_works(tmp_path)
    os.utime(lock, (0, 0))
    assert not operator_jobs.hour_works(tmp_path), "the lock of a run that died"


# ------------------------------------------------------------------- through the hour


@pytest.fixture()
def hour(led, monkeypatch, origin_and_worktree):  # noqa: F811 - the fixture
    """GAGOS's hour with a council that passes every goal and a run whose change is
    accepted; GitHub is a folder, and what `gh` is told is kept."""
    from aios.application.promotion import smoke

    _seed, work = origin_and_worktree
    seen = SimpleNamespace(root=work, council=[], ran=[], pulls=[], rang=[])
    seen.outcome = {"state": "awaiting_approval", "mission_id": "m-1", "slot": 1}

    def originate(task, intake, **how):
        seen.council.append(task["task_id"])
        seen.told = how["about_operator"]
        return dict(seen.outcome)

    def run_mission(mission_id, *, write, **how):
        tid = write.__self__.task["task_id"]
        seen.ran.append(tid)
        _change(led, tid)
        return {"state": "completed", "reason": ""}

    seen.envelope = SimpleNamespace(status=lambda: {"live": True})
    monkeypatch.setattr(tool, "_envelope_authority", lambda: seen.envelope)
    monkeypatch.setattr(council_origination, "originate_goal", originate)
    monkeypatch.setattr(council_origination, "run_gagos_mission", run_mission)
    monkeypatch.setattr(tool, "goals_through_clerk", lambda: True)
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, ""))
    monkeypatch.setattr(tool, "mission_keys_missing", lambda: [])
    monkeypatch.setattr(tool, "cortex_bus", lambda: None)
    monkeypatch.setattr(tool, "_github_app", lambda root: None)
    monkeypatch.setattr(tool, "_branch_prs", lambda root, branch, app: [])
    monkeypatch.setattr(tool, "_pr_state", lambda url: "OPEN")
    monkeypatch.setattr(tool, "ring", seen.rang.append)
    monkeypatch.setattr(tool, "operator_sentences", lambda: ("Short answers.",))
    for after in ("colony_trail", "mission_memory", "mission_trajectory"):
        monkeypatch.setattr(tool, after, lambda *a, **k: None)
    monkeypatch.setattr(tool, "skill_outcome", lambda *a, **k: None)
    monkeypatch.setattr(tool, "mission_skill", lambda *a, **k: None)
    monkeypatch.setattr(smoke, "frontend_smoke", lambda *a, **k: None)
    monkeypatch.setattr(tool, "editable_frontend_files", lambda root: [REL])
    real = subprocess.run

    def run(argv, *a, **how):
        if argv[0] != "gh":
            return real(argv, *a, **how)
        told = dict(zip(argv[3::2], argv[4::2]))
        with open(told["--body-file"], encoding="utf-8") as body:
            seen.pulls.append((told["--head"], told["--title"], body.read()))
        return SimpleNamespace(stdout=f"https://github.com/o/r/pull/{len(seen.pulls)}")

    monkeypatch.setattr(subprocess, "run", run)
    return seen


def test_a_job_goes_alone_from_the_council_to_its_own_pull_request(
    led, hour, tmp_path
) -> None:
    others = led.add_task(REL, "GAGOS's own", said_by="GAGOS", council=True)
    led.record_intake(others, {"state": "briefed"})
    daily = _accepted(led)
    tid = put(led, FOUND, project_root=tmp_path)

    tool.jobs_hour(led, hour.root, region="r")

    assert hour.council == hour.ran == [tid], "nothing of GAGOS's own beside it"
    assert hour.told == ("Short answers.",), "the council knows whom it is for"
    ((branch, title, body),) = hour.pulls
    assert (branch, title) == (f"gagos/job-{tid}", "Show five lines instead of three")
    assert "**What you asked for:** Show five lines instead of three." in body
    assert "**Done when:** The panel has five lines." in body
    assert f"- `{REL}`" in body and "2 tests pass" in body and "as it was asked" in body
    assert "D14" not in body, "not the day's report"
    assert [p["status"] for p in led.proposals()] == ["accepted", "delivered"]
    assert led.proposals()[0]["proposal_id"] == daily
    assert _stand(led)[0] == "ready"
    assert hour.rang == [
        "Done: pull request #1. GitHub tests it, then it waits for your merge. "
        "(Show five lines instead of three.)"
    ]
    assert _git(hour.root, "rev-parse", "HEAD") == _git(
        hour.root, "rev-parse", "origin/master"
    )

    tool.jobs_hour(led, hour.root, region="r")
    assert len(hour.council) == len(hour.pulls) == len(hour.rang) == 1, "and only once"


def test_a_jobs_pull_request_says_when_it_is_the_second_try(led, tmp_path) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    ids = [
        led.record_proposal(
            dw.Finding(rel, dw.TASK_RULE, ()),
            base_text=BEFORE,
            base_commit="c" * 40,
            model="m",
            new_text=AFTER,
            verdict=dw.StaticVerdict(True, "", 1),
            group_id=tid,
        )
        for rel in (REL, "frontend/src/workbench/Panel.test.jsx", REL)
    ]
    told = tool.job_pull(led, tid, ids[2:], "the end")[1]
    assert "second try" not in told
    for pid in ids[:2]:
        led.set_aside(pid, "the reviewer rejects: claude: it changes the wrong list")
    told = tool.job_pull(led, tid, ids[2:], "the end")[1]
    assert told.count("**This is the second try.** The first did not hold: ") == 1
    assert "claude: it changes the wrong list\n" in told and "(set aside" not in told
    # What is delivered is the second try alone.
    assert [m["proposal_id"] for m in led.current_members(tid)] == ids[2:]


def test_the_days_pull_request_leaves_a_job_alone(led, hour, tmp_path, capsys) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    _change(led, tid)
    assert tool.cmd_deliver(_deliver_args(hour.root)) == 0
    assert "nothing accepted" in capsys.readouterr().out
    tool.jobs_hour(led, hour.root, region="r")
    assert hour.ran == [] and len(hour.pulls) == 1, "only its last station was missing"


def test_a_jobs_open_pull_request_holds_back_nothing_of_gagoss_own(
    led, hour, tmp_path
) -> None:
    """Found by a reviewer: one unmerged job would have stopped the day's deliveries."""
    tid = put(led, FOUND, project_root=tmp_path)
    tool.jobs_hour(led, hour.root, region="r")
    (url,) = tool.unsettled_prs(led)
    assert tool.job_pulls(led) == {url}
    assert led.rels_in_prs([url]) == {REL}, "its file is still left alone"
    assert _stand(led)[0] == "ready" and tid


def test_what_a_job_waits_for_is_kept_and_the_next_hour_goes_on(
    led, hour, tmp_path, monkeypatch
) -> None:
    tid = put(led, FOUND, project_root=tmp_path)

    def says(text, council, ran):
        tool.jobs_hour(led, hour.root, region="r")
        assert _stand(led, works=False) == ("waiting", text)
        assert (len(hour.council), len(hour.ran)) == (council, ran)

    hour.envelope.status = lambda: {"live": False, "reason": "it has expired"}
    says("It waits: my mission permission does not hold (it has expired).", 0, 0)
    hour.envelope.status = lambda: {"live": True}
    hour.outcome = {"state": "refused", "reason": "today's 10 missions are used"}
    says("It waits: today's 10 missions are used.", 1, 0)
    hour.outcome = {"state": "failed", "reason": "You've hit your weekly limit"}
    says("It waits: my plan has reached its limit. I go on when it lifts.", 2, 0)
    hour.outcome = {"state": "awaiting_approval", "mission_id": "m-1", "slot": 1}
    monkeypatch.setattr(missions, "reviewers_resting", lambda led: ["claude rests"])
    monkeypatch.setattr(tool, "mission_writer", lambda resting: None)
    says("It waits: claude rests.", 3, 0)
    assert led.originations()[tid]["mission_id"] == "m-1"
    assert hour.rang == [], "waiting is no news"


def test_a_job_the_council_passed_is_not_weighed_again(
    led, hour, tmp_path, monkeypatch
) -> None:
    tid = put(led, FOUND, project_root=tmp_path)
    led.record_origination(
        tid, {"state": "awaiting_approval", "mission_id": "m-1", "reason": "it rests"}
    )
    tool.jobs_hour(led, hour.root, region="r")
    assert hour.council == [] and hour.ran == [tid] and len(hour.pulls) == 1


def test_a_file_in_an_unmerged_pull_request_comes_after_the_merge(
    led, hour, tmp_path, monkeypatch
) -> None:
    first = put(led, FOUND, project_root=tmp_path)
    second = put(led, Found("Four lines.", (REL,)), project_root=tmp_path)
    tool.jobs_hour(led, hour.root, region="r")
    assert hour.ran == [first]
    told = {
        j["id"]: j["text"] for j in operator_jobs.jobs(led, since=LONG_AGO, works=0)
    }
    assert told[second] == (
        "It waits: https://github.com/o/r/pull/1 changes the same file and waits for "
        "your merge."
    )
    monkeypatch.setattr(tool, "_pr_state", lambda url: "MERGED")
    tool.jobs_hour(led, hour.root, region="r")
    assert hour.ran == [first, second]


def test_a_job_that_failed_rings_once_and_is_not_tried_again(
    led, hour, tmp_path, monkeypatch
) -> None:
    def broke(mission_id, **how):
        return {"state": "failed", "reason": "the sandbox: broke: test_x"}

    monkeypatch.setattr(council_origination, "run_gagos_mission", broke)
    put(led, FOUND, project_root=tmp_path)
    tool.jobs_hour(led, hour.root, region="r")
    tool.jobs_hour(led, hour.root, region="r")
    assert len(hour.council) == 1 and hour.pulls == []
    assert hour.rang == [
        "It did not work: tests fail with the change: test_x. "
        "(Show five lines instead of three.)"
    ]


def test_the_council_weighs_a_job_without_the_sentences_too(
    led, hour, tmp_path, monkeypatch
) -> None:
    def no_memory():
        raise RuntimeError("the memory is locked")

    monkeypatch.setattr(tool, "operator_sentences", no_memory)
    put(led, FOUND, project_root=tmp_path)
    tool.jobs_hour(led, hour.root, region="r")
    assert hour.told == () and len(hour.pulls) == 1


def test_without_a_network_the_job_waits_and_the_hour_goes_on(
    led, hour, tmp_path, monkeypatch, capsys
) -> None:
    put(led, FOUND, project_root=tmp_path)
    real = tool._git

    def no_network(root, *args):
        if args[0] == "fetch":
            raise subprocess.CalledProcessError(128, "git fetch")
        return real(root, *args)

    monkeypatch.setattr(tool, "_git", no_network)
    tool.jobs_hour(led, hour.root, region="r")
    assert _stand(led)[0] == "waiting" and "git fetch" in _stand(led)[1]
    assert "git fetch" in capsys.readouterr().out
    monkeypatch.setattr(tool, "_git", real)
    tool.jobs_hour(led, hour.root, region="r")
    assert len(hour.pulls) == 1
