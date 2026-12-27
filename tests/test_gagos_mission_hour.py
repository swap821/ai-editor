"""GAGOS's hour runs the missions the council deliberated (2026-11-13).

Move A3 in the hour. A goal GAGOS originated runs inside the operator's
envelope before the workshop's batch, and the batch's writers leave it to the
mission's worker. The worker is the workshop's own writer, sandbox and
reviewer, recorded in the workshop's ledger, so a change the council promoted
and the reviewer accepted is delivered with the hour's work, and anything else
is withdrawn.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aios.domain.missions.mission_state import MissionState
from aios.infrastructure.missions.sqlite_mission_repository import (
    SqliteMissionRepository,
)
from aios.maintenance import sandbox_tests as sb
from aios.maintenance.daily_work import TASK_RULE, DailyLedger, Finding, StaticVerdict
from aios.api.routes import council as council_route
from tests.test_gagos_council_origination import TEST, WORDS, _briefed
from tests import test_gagos_mission_run as run_tests

from tools import gagos_daily as tool

MissionWork = tool.MissionWork  # the real class, before a test stands in for it
BASE, NEW = run_tests.BASE, run_tests.NEW
# The real council mission of the run's tests, as fixtures here too.
repo, world = run_tests.repo, run_tests.world


@pytest.fixture()
def led(tmp_path, monkeypatch) -> DailyLedger:
    ledger = DailyLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(tool, "ledger", lambda: ledger)
    monkeypatch.setattr(tool, "goals_through_clerk", lambda: True)
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, ""))
    # The hour reads its checkout's HEAD, and most tests here hand it tmp_path.
    # tmp_path is made a repository of its own, so no test borrows whatever
    # repository happens to enclose it. Under the repo's own scratch (laptop,
    # CI) one always did; in GAGOS's sandbox the scratch is /tmp with none, and
    # 22 tests here failed there (2026-12-13). A run with tests failing anyway
    # is graded WEAK, so every mission these tests exercise was refused, one of
    # them after both reviewers accepted it.
    run_tests._git(tmp_path, "init", "-q")
    run_tests._git(
        tmp_path,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "--allow-empty",
        "-qm",
        "the hour's checkout",
    )
    return ledger


def _originated(led, mission_id="mission-0123456789ab", state="awaiting_approval"):
    tid = led.add_task(TEST, WORDS, said_by="operator")
    led.record_intake(tid, {**_briefed(), "reason": "", "mission_request": None})
    led.record_origination(
        tid,
        {
            "state": state,
            "reason": "",
            "mission_id": mission_id,
            "envelope_id": "envelope-1",
            "slot": 1,
        },
    )
    return tid


# -- the hour's bookkeeping ----------------------------------------------------------


@pytest.mark.parametrize(
    "said,state",
    [
        ("completed", "completed"),
        ("failed", "run_failed"),
        ("refused", "run_refused"),
    ],
)
def test_each_waiting_mission_runs_once_and_its_end_is_recorded(
    led, tmp_path, said, state
) -> None:
    tid = _originated(led)
    ran = []

    def run(task, mission_id, work):
        ran.append(mission_id)
        return {"state": said, "reason": "" if said == "completed" else "why"}

    for _ in range(2):
        tool.runs_hour(led, tmp_path, region="r", run=run)
    assert ran == ["mission-0123456789ab"]
    assert led.originations()[tid]["state"] == state
    assert tid in tool.council_goals(led)


def test_a_goal_he_cancelled_is_not_run_and_holds_up_no_other(
    led, tmp_path, monkeypatch
) -> None:
    """It was: the writer, the sandbox and both reviewers were paid for work he
    had withdrawn (audit F1759, 2026-12-23)."""
    monkeypatch.setattr(tool, "MISSIONS_PER_HOUR", 1)
    cancelled = _originated(led, "mission-cancelled")
    dropped = _originated(led, "mission-dropped")
    _originated(led, "mission-live")
    assert led.cancel_task(cancelled)
    assert led.drop_task(dropped, "not let in time")
    ran = []

    def run(task, mission_id, work):
        ran.append(mission_id)
        return {"state": "completed", "reason": ""}

    tool.runs_hour(led, tmp_path, region="r", run=run)
    assert ran == ["mission-live"]


def test_a_run_that_raises_is_a_failed_run_said_not_hidden(led, tmp_path) -> None:
    tid = _originated(led)

    def run(task, mission_id, work):
        raise RuntimeError("docker is gone")

    tool.runs_hour(led, tmp_path, region="r", run=run)
    row = led.originations()[tid]
    assert row["state"] == "run_failed" and "docker is gone" in row["reason"]


def test_the_missions_wait_when_the_cloud_may_not_be_asked(
    led, tmp_path, monkeypatch
) -> None:
    _originated(led)
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (False, "revoked"))
    ran = []
    tool.runs_hour(led, tmp_path, region="r", run=lambda *a: ran.append(a))
    assert ran == []


# -- a reviewer that cannot answer now (2026-12-13) -----------------------------------
# 2026-12-09 to 12-12 Claude was at its weekly limit: a mission started then
# spent its writer, its sandbox and its slot on a change no reviewer could
# judge. Now it waits, its slot held, until every required reviewer answers.

CODEX_LIMIT = "You've hit your usage limit. Try again at 3:00 PM."
CLAUDE_SIGNED_OUT = "OAuth token has expired. Please run /login"


@pytest.mark.parametrize(
    "calls,why",
    [
        ([("codex", CODEX_LIMIT)], "codex has been at its plan's usage limit since"),
        (
            [("codex", CODEX_LIMIT), ("claude", CODEX_LIMIT)],
            "claude has been at its plan's usage limit since",
        ),
        (
            [("codex", CODEX_LIMIT), ("claude", CLAUDE_SIGNED_OUT)],
            "claude cannot sign in since",
        ),
    ],
)
def test_the_missions_wait_while_codex_cannot_answer(
    led, tmp_path, capsys, calls, why
) -> None:
    # Claude out alone, the Codex writer writes (below); with Codex out too,
    # nothing could review its change, so the missions wait.
    tid = _originated(led)
    for family, said in calls:
        led.record_plan_call(family, said)
    ran = []
    tool.runs_hour(led, tmp_path, region="r", run=lambda *a: ran.append(a))
    assert ran == []
    # Nothing was spent and nothing given back: the goal still holds its slot.
    assert led.originations()[tid]["state"] == "awaiting_approval"
    assert tid not in led.returned_goals()
    out = capsys.readouterr().out
    assert "missions wait: a mission's change needs every required reviewer" in out
    assert why in out


def _writers_of_the_hour(led, tmp_path) -> list[str]:
    writers = []

    def run(task, mission_id, work):
        writers.append(work.model)
        return {"state": "completed", "reason": ""}

    tool.runs_hour(led, tmp_path, region="r", run=run)
    return writers


@pytest.mark.parametrize(
    "said,why",
    [
        (CODEX_LIMIT, "claude has been at its plan's usage limit since"),
        (CLAUDE_SIGNED_OUT, "claude cannot sign in since"),
    ],
)
def test_while_only_claude_cannot_answer_the_codex_writer_writes(
    led, tmp_path, capsys, said, why
) -> None:
    """2026-12-12, the operator: missions switch to the Codex agent when
    Claude is out. Claude reviews first, so the change the sandbox passes is
    parked for Claude's review (5b) rather than judged by Codex alone."""
    _originated(led)
    led.record_plan_call("claude", said)
    assert _writers_of_the_hour(led, tmp_path) == [tool.MISSION_FALLBACK_WRITER]
    assert tool.MISSION_FALLBACK_WRITER in tool.CODEX_WRITERS
    assert tool.REQUIRED_REVIEWERS[0] == "claude"  # Claude's review is asked first
    out = capsys.readouterr().out
    assert f"missions run with {tool.MISSION_FALLBACK_WRITER}: " in out
    assert why in out


def test_with_every_reviewer_answering_claudes_writer_writes(led, tmp_path) -> None:
    _originated(led)
    assert _writers_of_the_hour(led, tmp_path) == [tool.MISSION_WRITER]


@pytest.mark.parametrize(
    "resting,writer",
    [
        ([], "MISSION_WRITER"),
        (
            ["claude has been at its plan's usage limit since x"],
            "MISSION_FALLBACK_WRITER",
        ),
        (["claude cannot sign in since x"], "MISSION_FALLBACK_WRITER"),
        (["codex has been at its plan's usage limit since x"], None),
        (
            [
                "claude has been at its plan's usage limit since x",
                "codex has been at its plan's usage limit since x",
            ],
            None,
        ),
    ],
)
def test_who_writes_given_who_rests(resting, writer) -> None:
    expected = getattr(tool, writer) if writer else None
    assert tool.mission_writer(resting) == expected


def test_an_answer_since_lets_the_missions_run(led, tmp_path) -> None:
    _originated(led)
    led.record_plan_call("codex", CODEX_LIMIT)
    led.record_plan_call("codex", None)
    ran = []

    def run(task, mission_id, work):
        ran.append(mission_id)
        return {"state": "completed", "reason": ""}

    tool.runs_hour(led, tmp_path, region="r", run=run)
    assert ran == ["mission-0123456789ab"]


def test_a_limit_not_heard_within_the_window_does_not_hold_them(led) -> None:
    """Past the brief's window nothing has asked the plan lately: a mission's
    own review asks again, rather than waiting on an old record for ever."""
    from aios.application.observability.brief import LIMIT_FRESH
    from datetime import datetime, timedelta, timezone

    from tools.gagos_daily_parts.missions import reviewers_resting

    led.record_plan_call("codex", CODEX_LIMIT)
    now = datetime.now(timezone.utc)
    assert reviewers_resting(led, now=now)
    later = now + LIMIT_FRESH + timedelta(minutes=1)
    assert reviewers_resting(led, now=later) == []


def test_other_failures_of_a_reviewer_do_not_hold_the_missions(led, tmp_path) -> None:
    """A timeout is one call's failure, not a plan at rest: #860 gives back a
    goal whose review it stopped."""
    _originated(led)
    led.record_plan_call("claude", "timed out after 300s")
    ran = []
    tool.runs_hour(
        led,
        tmp_path,
        region="r",
        run=lambda task, mission_id, work: (
            ran.append(mission_id) or {"state": "completed", "reason": ""}
        ),
    )
    assert ran == ["mission-0123456789ab"]


def test_the_batch_leaves_the_councils_goals_to_their_missions(
    led, tmp_path, monkeypatch
) -> None:
    with_council = _originated(led)
    free = led.add_task("frontend/src/superbrain/lib/other.ts", "x", said_by="operator")
    made = []

    def build(root, head, task, **kw):
        made.append(task["task_id"])
        return "wait", "not now"

    monkeypatch.setattr(tool, "build_task_job", build)
    tool.task_jobs(led, tmp_path, "head", set(), (), (), budget=5)
    # Each task is made for both routes (#651); the council's never.
    assert set(made) == {free} and with_council not in made


def test_a_goal_the_council_ran_is_never_originated_again(led, tmp_path) -> None:
    _originated(led, state="completed")
    asked = []
    tool.missions_hour(
        led,
        tmp_path,
        envelope=object(),
        originate=lambda task, seen: asked.append(task),
    )
    assert asked == []


# -- the worker is the workshop's own --------------------------------------------------


def _job(led, tid):
    return (
        Finding(TEST, TASK_RULE, ()),
        BASE,
        BASE,
        {},
        "the prompt",
        "the system",
        dict(base_text=BASE, base_commit="head", facts=()),
        tid,
        None,
    )


class _NoKeystore:
    def get(self, name):
        return None


@pytest.fixture()
def workshop(led, monkeypatch):
    """The workshop's steps with no model, no linter and no container: the
    writer answers NEW, the static checks pass, the tests pass."""
    # A real mission signs with organ 15's and 16's keys. These tests bring
    # their own, as CI does, and an empty keystore. On the laptop they read
    # the operator's keystore and left his keys in the test process; in
    # GAGOS's sandbox, with no keystore, the hour waited for keys and three
    # tests here failed (2026-12-13).
    for name in tool.MISSION_KEYS:
        monkeypatch.setenv(name, f"test-{name.lower()}-at-least-32-bytes")
    monkeypatch.delenv(tool.LEARNING_KEY, raising=False)
    monkeypatch.setattr(
        "aios.operations.keystore.default_keystore", lambda: _NoKeystore()
    )
    built = []

    def build(root, head, task, **kw):
        built.append(kw.get("plan"))
        return "job", _job(led, task["task_id"])

    monkeypatch.setattr(tool, "build_task_job", build)
    monkeypatch.setattr(tool, "project_facts", lambda root: ())

    def record_one_file(led_, root, lint, job, *, model, raw, took, started):
        f, text, *_ = job
        took(
            led_.record_proposal(
                f,
                **job[6],
                model=model,
                new_text=raw,
                verdict=StaticVerdict(True, "", 1),
            )
        )

    monkeypatch.setattr(tool, "record_one_file", record_one_file)
    tested = []

    def run_change_tests(trees, *, base_commit, changes):
        tested.append(dict(changes))
        return sb.SandboxVerdict(
            sb.PASSED, "2 tests in 1 files pass", tests=(TEST,), passed_count=2
        )

    monkeypatch.setattr(tool, "run_change_tests", run_change_tests)
    monkeypatch.setattr(tool, "review_evidence", lambda p, finding: "evidence")
    return tested, built


def _work(led, tid, root, *, word="accept"):
    return MissionWork(
        led,
        root,
        "head",
        led.task(tid),
        region="r",
        complete=lambda prompt, system, rid: NEW,
        reviewer=lambda prompt: (word, "it does what he asked", "claude-opus"),
    )


def test_the_hour_runs_a_real_mission_and_its_change_is_delivered(
    world, led, workshop, monkeypatch
) -> None:
    envelope, runtime, mission_id, (root, base) = world
    tid = _originated(led, mission_id=mission_id)
    monkeypatch.setattr(tool, "_git", lambda r, *a: base)
    monkeypatch.setattr(tool.config, "COUNCIL_RUNTIME_DIR", runtime)
    monkeypatch.setattr(
        tool,
        "MissionWork",
        lambda led_, root_, head, task, region, model: _work(
            led_, task["task_id"], root_
        ),
    )
    tool.runs_hour(led, root, region="r", envelope=envelope)
    assert led.originations()[tid]["state"] == "completed"
    record = SqliteMissionRepository(runtime / council_route.MISSIONS_DB_NAME).get(
        mission_id
    )
    assert record.state is MissionState.COMPLETED
    (p,) = led.proposals()
    assert p["status"] == "accepted" and p["new_text"] == NEW
    assert sb.SandboxVerdict.from_json(p["sandbox"]).outcome == sb.PASSED
    assert led.reviews(p["proposal_id"])["claude"]["verdict"] == "accept"
    assert led.task(tid)["status"] == "taken"
    tested, built = workshop
    assert tested == [{TEST: NEW}]
    # The mission's writer is on the operator's plan: its route's build (#651).
    assert built == [True]
    assert Path(record.contract.workspace_root, TEST).read_text(encoding="utf-8") == NEW


def test_a_rejected_change_is_withdrawn_and_the_mission_fails(
    world, led, workshop, monkeypatch
) -> None:
    envelope, runtime, mission_id, (root, base) = world
    tid = _originated(led, mission_id=mission_id)
    monkeypatch.setattr(tool, "_git", lambda r, *a: base)
    monkeypatch.setattr(tool.config, "COUNCIL_RUNTIME_DIR", runtime)
    monkeypatch.setattr(
        tool,
        "MissionWork",
        lambda led_, root_, head, task, region, model: _work(
            led_, task["task_id"], root_, word="reject"
        ),
    )
    tool.runs_hour(led, root, region="r", envelope=envelope)
    row = led.originations()[tid]
    assert row["state"] == "run_failed" and "the reviewer rejects" in row["reason"]
    # It was written once more (2026-12-27), and the second no is the last.
    assert "; the first try: the reviewer rejects" in row["reason"]
    assert [p["status"] for p in led.proposals()] == ["refused"] * 2  # never delivered
    record = SqliteMissionRepository(runtime / council_route.MISSIONS_DB_NAME).get(
        mission_id
    )
    assert record.state is MissionState.FAILED


def test_a_missions_change_needs_both_top_reviewers(
    world, led, workshop, monkeypatch
) -> None:
    """2026-12-08, the operator: "reviews/critic should be top models of both
    claude and codex (opus 5.5 and gpt 6.2 sol/astra)". Each reviews on its
    named model, each verdict is recorded, and one reject withdraws it."""
    envelope, runtime, mission_id, (root, base) = world
    tid = _originated(led, mission_id=mission_id)
    monkeypatch.setattr(tool, "_git", lambda r, *a: base)
    monkeypatch.setattr(tool.config, "COUNCIL_RUNTIME_DIR", runtime)
    asked: dict = {}

    def reviewer(name, word):
        def run(prompt, *, model, timeout_s):
            asked[name] = model
            return word, f"{name} says {word}", model

        return run

    monkeypatch.setitem(tool.REVIEWER_RUNNERS, "claude", reviewer("claude", "accept"))
    monkeypatch.setitem(tool.REVIEWER_RUNNERS, "codex", reviewer("codex", "reject"))
    monkeypatch.setattr(
        tool,
        "MissionWork",
        lambda led_, root_, head, task, region, model: MissionWork(
            led_,
            root_,
            "head",
            task,
            region="r",
            complete=lambda prompt, system, rid: NEW,
        ),
    )
    tool.runs_hour(led, root, region="r", envelope=envelope)
    assert tool.REQUIRED_REVIEWERS == ("claude", "codex")
    assert asked == {"claude": "claude-opus-5-5", "codex": "gpt-6.2-astra"}
    tries = led.proposals()
    assert len(tries) == 2, "written once more after the no, and no third time"
    for p in tries:
        reviews = led.reviews(p["proposal_id"])
        assert reviews["claude"]["verdict"] == "accept"
        assert reviews["codex"]["verdict"] == "reject"
        assert reviews["codex"]["model"] == "gpt-6.2-astra"
        assert p["status"] == "refused"  # never delivered
    row = led.originations()[tid]
    assert row["state"] == "run_failed" and "codex says reject" in row["reason"]


# -- the keys a run signs with -------------------------------------------------------


class _Store:
    def __init__(self, **values) -> None:
        self.values, self.asked = values, []

    def get(self, name):
        self.asked.append(name)
        return self.values.get(name)


def test_a_run_loads_only_its_keys_from_the_keystore(monkeypatch) -> None:
    # Set empty through monkeypatch, so what the load puts in the environment
    # is taken out again after the test.
    for name in tool.SKILL_KEYS:
        monkeypatch.setenv(name, "")
    store = _Store(
        AIOS_VERIFICATION_AUTHORITY_KEY="v" * 40,
        AIOS_PROMOTION_AUTHORITY_KEY="p" * 40,
        AIOS_LEARNING_KEY_LIVE="l" * 64,
        AWS_BEARER_TOKEN_BEDROCK="never asked",
    )
    assert tool.mission_keys_missing(store) == []
    assert sorted(store.asked) == sorted(tool.SKILL_KEYS)


def test_what_a_mission_learns_is_signed_its_key_loaded_before(monkeypatch) -> None:
    """2026-11-29: the memory authority reads the learning key once, when the
    hour first builds it, and a mission builds it. The key came only at the
    skills' part, after: GAGOS's first skill activated in the operator's
    envelope was left inert, and no mission since 2026-11-14 left a signed
    row. The key now comes with the mission's, and is not required by them."""
    for name in tool.SKILL_KEYS:
        monkeypatch.setenv(name, "")
    store = _Store(
        AIOS_VERIFICATION_AUTHORITY_KEY="v" * 40,
        AIOS_PROMOTION_AUTHORITY_KEY="p" * 40,
        AIOS_LEARNING_KEY_LIVE="l" * 64,
    )
    tool.mission_keys_missing(store)
    assert os.environ[tool.LEARNING_KEY] == "l" * 64

    monkeypatch.setenv(tool.LEARNING_KEY, "")
    without = _Store(
        AIOS_VERIFICATION_AUTHORITY_KEY="v" * 40,
        AIOS_PROMOTION_AUTHORITY_KEY="p" * 40,
    )
    assert tool.mission_keys_missing(without) == [], "a mission runs without it"


def test_without_its_keys_no_mission_runs_and_the_hour_says_which(
    led, tmp_path, monkeypatch, capsys
) -> None:
    _originated(led)
    monkeypatch.setattr(tool, "_git", lambda r, *a: "head")
    monkeypatch.setattr(
        tool, "mission_keys_missing", lambda: ["AIOS_PROMOTION_AUTHORITY_KEY"]
    )
    tool.runs_hour(led, tmp_path, region="r")
    assert "AIOS_PROMOTION_AUTHORITY_KEY" in capsys.readouterr().out
    assert led.originations()  # nothing recorded beyond the origination
    assert {o["state"] for o in led.originations().values()} == {"awaiting_approval"}


# -- the council's events reach the cortex bus ----------------------------------------


def test_the_hours_missions_and_originations_post_to_the_cortex_bus(
    led, tmp_path, monkeypatch
) -> None:
    """2026-11-13: both ran with no bus, so the face's portrait never saw a
    GAGOS mission. They now post where the hour's writers do."""
    from aios.operations import council_origination

    bus = object()
    monkeypatch.setattr(tool, "cortex_bus", lambda: bus)
    monkeypatch.setattr(tool, "mission_keys_missing", lambda: [])
    monkeypatch.setattr(tool, "_git", lambda r, *a: "head")
    seen = {}

    def run_gagos_mission(mission_id, **kw):
        seen["run"] = kw.get("bus")
        return {"state": "completed", "reason": "", "files": {}}

    def originate_goal(task, intake, **kw):
        seen["originate"] = kw.get("bus")
        return {"state": "refused", "reason": "test", "mission_id": None}

    monkeypatch.setattr(council_origination, "run_gagos_mission", run_gagos_mission)
    monkeypatch.setattr(council_origination, "originate_goal", originate_goal)
    _originated(led)
    tool.runs_hour(led, tmp_path, region="r", envelope=object())
    assert seen["run"] is bus

    class Live:
        def status(self):
            return {"live": True}

    fresh = led.add_task(
        "frontend/src/superbrain/lib/other.ts", "x", said_by="operator"
    )
    led.record_intake(fresh, {**_briefed(), "reason": "", "mission_request": None})
    tool.missions_hour(led, tmp_path, envelope=Live())
    assert seen["originate"] is bus


def test_no_slot_is_taken_before_the_councils_keys_are_loaded(
    led, tmp_path, monkeypatch, capsys
) -> None:
    """2026-11-13, the first live envelope: both slots were spent on
    deliberations that failed at once for want of the verification key, which
    the hour loaded only for the runs, one step later."""
    from aios.operations import council_origination

    tid = led.add_task("frontend/src/superbrain/lib/other.ts", "x", said_by="operator")
    led.record_intake(tid, {**_briefed(), "reason": "", "mission_request": None})
    monkeypatch.setattr(
        tool, "mission_keys_missing", lambda: ["AIOS_VERIFICATION_AUTHORITY_KEY"]
    )
    asked = []
    monkeypatch.setattr(
        council_origination, "originate_goal", lambda *a, **k: asked.append(a)
    )

    class Live:
        def status(self):
            return {"live": True}

    tool.missions_hour(led, tmp_path, envelope=Live())
    assert asked == [] and led.originations() == {}
    assert "AIOS_VERIFICATION_AUTHORITY_KEY" in capsys.readouterr().out


# -- a run whose sandbox could not run (2026-11-15) ------------------------------------
#
# The frontend sandbox's /tmp filled, the run failed with the sandbox
# "unavailable", and the operator's goal was closed with his envelope's slot
# spent: the change was never judged. Now the goal goes back to open, once, for
# a later slot; the slot stays spent, and nothing learns from the run.

UNJUDGED = sb.SandboxVerdict(sb.UNAVAILABLE, "ENOSPC: no space left on device")
BROKE = sb.SandboxVerdict(sb.BROKE, "1 test passing without it fails")


def _run_whose_sandbox(verdict, setup=None):
    """A mission run whose writer took the goal with a real proposal and whose
    sandbox said *verdict*, so the council failed it."""

    def run(task, mission_id, work):
        pid = work.led.record_proposal(
            Finding(TEST, TASK_RULE, ()),
            base_text=BASE,
            base_commit="head",
            facts=(),
            model="m",
            new_text=NEW,
            verdict=StaticVerdict(True, "", 1),
        )
        assert work.led.take_task(task["task_id"], pid)
        work.proposal_ids = [pid]
        work._verified = ({TEST: NEW}, verdict)
        if setup is not None:
            setup(work)
        return {"state": "failed", "reason": f"the sandbox: {verdict.outcome}"}

    return run


class _Live:
    def status(self):
        return {"live": True}


def test_a_goal_whose_sandbox_could_not_run_is_given_back_once(
    led, tmp_path, capsys
) -> None:
    tid = _originated(led)
    tool.runs_hour(led, tmp_path, region="r", run=_run_whose_sandbox(UNJUDGED))

    assert led.originations()[tid]["state"] == tool.RETURNED
    assert led.task(tid)["status"] == "open"
    assert "could not run" in led.task(tid)["reason"]
    # The writers still leave it to the council; the council takes it again.
    assert tid in tool.council_goals(led)
    assert "open again for a later slot" in capsys.readouterr().out
    sent = []

    def originate(task, seen):
        sent.append(task["task_id"])
        return {"state": "awaiting_approval", "mission_id": "mission-second00000"}

    tool.missions_hour(led, tmp_path, envelope=_Live(), originate=originate)
    assert sent == [tid]

    # Once: a second unjudged run closes the goal like any failed run.
    tool.runs_hour(led, tmp_path, region="r", run=_run_whose_sandbox(UNJUDGED))
    assert led.originations()[tid]["state"] == "run_failed"
    assert led.task(tid)["status"] == "taken"
    assert "given back once already" in capsys.readouterr().out


def test_a_run_the_sandbox_judged_is_not_given_back(led, tmp_path) -> None:
    tid = _originated(led)
    tool.runs_hour(led, tmp_path, region="r", run=_run_whose_sandbox(BROKE))
    assert led.originations()[tid]["state"] == "run_failed"
    assert led.task(tid)["status"] == "taken"
    assert led.returned_goals() == set()


@pytest.mark.parametrize("verdict,learns", [(UNJUDGED, False), (BROKE, True)])
def test_only_a_run_its_sandbox_judged_teaches_the_trail_and_the_skill(
    led, tmp_path, monkeypatch, verdict, learns
) -> None:
    from types import SimpleNamespace

    _originated(led)
    laid, taught = [], []
    monkeypatch.setattr(
        tool, "_record_skill_outcome", lambda *a, **k: taught.append(a) or []
    )

    def guided_and_split(work):
        work.guided = [{"skill_id": "gagos-mission-x", "version": 1}]
        work.patterns = SimpleNamespace(record_attempt=lambda *a, **k: laid.append(a))
        work.colony = SimpleNamespace(
            scout="fresh",
            pattern_id=None,
            parts=[SimpleNamespace(files=[TEST], subtask=lambda: "part")],
        )

    tool.runs_hour(
        led, tmp_path, region="r", run=_run_whose_sandbox(verdict, guided_and_split)
    )
    assert bool(laid) is learns and bool(taught) is learns
    with led._db() as db:
        outcomes = [r["outcome"] for r in db.execute("SELECT outcome FROM colony_runs")]
    assert outcomes == ["failed" if learns else "unjudged"]


def test_the_report_does_not_count_an_unjudged_run_as_decided(led, tmp_path) -> None:
    _originated(led)
    tool.runs_hour(led, tmp_path, region="r", run=_run_whose_sandbox(UNJUDGED))
    in_all = next(line for line in tool.mission_section(led) if "in all:" in line)
    assert "given back, never judged 1" in in_all
    assert "decided" not in in_all


# -- a run whose model could not be reached (2026-11-24) --------------------------------
#
# The operator's Claude plan ran out of sessions mid-hour: both of the day's
# missions failed at the council's dissent call before any writer wrote, and the
# goals stayed with the council for good. A run that reached no model judged
# nothing: the goal goes back, once, like a run whose sandbox could not run.

OUT_OF_SESSIONS = (
    "LLMError: Claude Code exited 1: You've hit your session limit"
    " · resets 5:20pm (Asia/Kolkata)"
)


def _run_failing(reason):
    def run(task, mission_id, work):
        return {"state": "failed", "reason": reason}

    return run


#: A model that could not be reached for a reason that is not a usage limit.
TIMED_OUT = "LLMError: Claude Code timed out after 900s"
#: GAGOS's own lint goal gt-d58d8e4bd0 failed with these words on 2026-12-08
#: and again on 12-09.
WEEKLY_LIMIT = (
    "LLMError: the agent exited 1: You've hit your weekly limit · resets Dec 12, "
    "9:30pm (Asia/Kolkata) · out of usage credits"
)


def _originate_again(led, tmp_path, tid) -> None:
    sent = []

    def originate(task, seen):
        sent.append(task["task_id"])
        return {"state": "awaiting_approval", "mission_id": f"mission-{len(sent)}again"}

    tool.missions_hour(led, tmp_path, envelope=_Live(), originate=originate)
    assert sent == [tid]


def test_a_goal_whose_model_could_not_be_reached_is_given_back_once(
    led, tmp_path, capsys
) -> None:
    tid = _originated(led)
    tool.runs_hour(led, tmp_path, region="r", run=_run_failing(TIMED_OUT))

    assert led.originations()[tid]["state"] == tool.RETURNED
    assert led.task(tid)["status"] == "open"
    assert tid in tool.council_goals(led), "the council takes it again, not a writer"
    out = capsys.readouterr().out
    assert "open again for a later slot" in out
    assert "a model it needed could not be reached" in out
    assert "given back once" in out

    _originate_again(led, tmp_path, tid)

    tool.runs_hour(led, tmp_path, region="r", run=_run_failing(TIMED_OUT))
    assert led.originations()[tid]["state"] == "run_failed"
    assert "given back once already" in capsys.readouterr().out


@pytest.mark.parametrize("limit", [OUT_OF_SESSIONS, WEEKLY_LIMIT])
def test_a_goal_a_usage_limit_failed_is_given_back_every_time(
    led, tmp_path, capsys, limit
) -> None:
    """A usage limit lifts by itself, and the run judged nothing: the goal is
    given back each time, never closed by it (2026-12-13, gt-d58d8e4bd0)."""
    tid = _originated(led)
    for _ in range(3):
        tool.runs_hour(led, tmp_path, region="r", run=_run_failing(limit))
        assert led.originations()[tid]["state"] == tool.RETURNED
        assert led.task(tid)["status"] == "open"
        out = capsys.readouterr().out
        assert "given back every time" in out
        assert "given back once already" not in out
        _originate_again(led, tmp_path, tid)
    assert tool.never_to_run(led) == []


def test_a_limit_after_another_give_back_still_gives_the_goal_back(
    led, tmp_path
) -> None:
    tid = _originated(led)
    tool.runs_hour(led, tmp_path, region="r", run=_run_failing(TIMED_OUT))
    _originate_again(led, tmp_path, tid)
    tool.runs_hour(led, tmp_path, region="r", run=_run_failing(WEEKLY_LIMIT))
    assert led.originations()[tid]["state"] == tool.RETURNED
    assert led.task(tid)["status"] == "open"


def test_a_sandbox_that_could_not_run_is_still_given_back_once(led, tmp_path) -> None:
    """The every-time rule is a usage limit's alone: a sandbox that could not
    run twice closes the goal, as before."""
    tid = _originated(led)
    tool.runs_hour(led, tmp_path, region="r", run=_run_whose_sandbox(UNJUDGED))
    _originate_again(led, tmp_path, tid)
    tool.runs_hour(led, tmp_path, region="r", run=_run_whose_sandbox(UNJUDGED))
    assert led.originations()[tid]["state"] == "run_failed"


def test_a_model_error_raised_by_the_run_counts_too(led, tmp_path) -> None:
    from aios.core.llm import LLMError

    tid = _originated(led)

    def run(task, mission_id, work):
        raise LLMError("Claude Code exited 1: You've hit your session limit")

    tool.runs_hour(led, tmp_path, region="r", run=run)
    assert led.originations()[tid]["state"] == tool.RETURNED


def _review_could_not_run(said: str) -> str:
    """The reason a mission ends with when its reviewer raised: the writer
    backend's own ``f"{type(exc).__name__}: {exc}"`` (aios/runtime/gagos_writer.py)."""
    from tools.gagos_daily_parts.review import ReviewUnavailable

    exc = ReviewUnavailable(said)
    return f"{type(exc).__name__}: {exc}"


@pytest.mark.parametrize(
    "said",
    [
        # Claude Code's words on 2026-12-09, as its reviewer reports them.
        "Claude Code is at a usage limit: You've hit your weekly limit · resets "
        "Dec 12, 9:30pm (Asia/Kolkata) · out of usage credits",
        # Codex's, the same day; it is asked second.
        "ERROR: You’ve hit your usage limit. Upgrade to Pro or try again at 10:22 PM.",
        "Claude Code timed out after 900s",
    ],
)
def test_a_goal_whose_reviewer_gave_no_verdict_is_given_back_once(
    led, tmp_path, capsys, said
) -> None:
    tid = _originated(led)
    reason = _review_could_not_run(said)
    tool.runs_hour(led, tmp_path, region="r", run=_run_failing(reason))
    assert led.originations()[tid]["state"] == tool.RETURNED
    assert led.task(tid)["status"] == "open"
    assert "open again for a later slot" in capsys.readouterr().out


def test_a_reviewer_that_rejects_is_a_verdict_not_given_back(led, tmp_path) -> None:
    tid = _originated(led)
    tool.runs_hour(
        led,
        tmp_path,
        region="r",
        run=_run_failing("the reviewer rejects: codex: it hides the warning"),
    )
    assert led.originations()[tid]["state"] == "run_failed"


def test_a_run_that_failed_for_another_reason_is_not_given_back(led, tmp_path) -> None:
    tid = _originated(led)
    tool.runs_hour(
        led,
        tmp_path,
        region="r",
        run=_run_failing("the council's critique rejected it"),
    )
    assert led.originations()[tid]["state"] == "run_failed"


# -- a goal stranded before the give-back existed (2026-11-29) ----------------------
#
# gt-8639d9d8ce, GAGOS's own lint goal, failed at 10:55Z on 2026-11-24 when the
# operator's plan ran out of sessions; the give-back for that came in the same
# afternoon. Its goal stayed open, briefed and never run again.


def test_a_goal_stranded_before_the_give_back_is_given_back_once(
    led, tmp_path, capsys
) -> None:
    tid = _originated(led, state="run_failed")
    with led._db() as db:
        db.execute(
            "UPDATE goal_missions SET reason = ? WHERE task_id = ?",
            (TIMED_OUT, tid),
        )
    _originate_again(led, tmp_path, tid)
    assert tid in led.returned_goals()
    assert "open again for a later slot" in capsys.readouterr().out

    tool.runs_hour(led, tmp_path, region="r", run=_run_failing(TIMED_OUT))
    assert led.originations()[tid]["state"] == "run_failed"
    assert "given back once already" in capsys.readouterr().out
    assert tool.give_back_stranded(led) == []


def _ended_after_a_give_back(led, reason: str) -> str:
    """gt-d58d8e4bd0's record: a run given back once, then a run that failed
    and, under the rule of the time, was not given back again."""
    tid = _originated(led)
    for state, why in ((tool.RETURNED, WEEKLY_LIMIT), ("awaiting_approval", "")):
        led.record_origination(
            tid,
            {
                "state": state,
                "reason": why,
                "mission_id": "mission-0123456789ab",
                "envelope_id": "envelope-1",
                "slot": 1,
            },
        )
    led.record_origination(
        tid,
        {
            "state": "run_failed",
            "reason": reason,
            "mission_id": "mission-0123456789ab",
            "envelope_id": "envelope-1",
            "slot": 2,
        },
    )
    assert tid in led.returned_goals()
    return tid


def test_a_goal_a_limit_stranded_after_its_give_back_is_given_back_now(
    led, tmp_path, capsys
) -> None:
    tid = _ended_after_a_give_back(led, WEEKLY_LIMIT)
    assert tool.never_to_run(led) == [(tid, "run_failed", WEEKLY_LIMIT)]

    _originate_again(led, tmp_path, tid)
    out = capsys.readouterr().out
    assert f"{tid} is open again for a later slot" in out
    assert "given back every time" in out
    assert "will not run again" not in out
    assert tool.never_to_run(led) == []


def test_a_goal_that_will_not_run_again_is_said_each_hour(
    led, tmp_path, capsys
) -> None:
    tid = _ended_after_a_give_back(led, TIMED_OUT)
    for _ in range(2):
        tool.missions_hour(led, tmp_path, envelope=_Live(), originate=None)
        out = capsys.readouterr().out
        assert f"goal {tid} will not run again: its mission ended run_failed" in out
        assert f"`task cancel {tid}` withdraws it" in out


def test_a_taken_or_waiting_goal_is_not_said_as_never_to_run(led) -> None:
    taken = _originated(led, state="run_failed")
    led.take_task(taken, "gd-0123456789")
    _originated(led, mission_id="mission-waiting00000")
    assert tool.never_to_run(led) == []


def test_a_stranded_goal_a_writer_took_is_left_as_it_is(led, tmp_path) -> None:
    tid = _originated(led, state="run_failed")
    with led._db() as db:
        db.execute(
            "UPDATE goal_missions SET reason = ? WHERE task_id = ?",
            (OUT_OF_SESSIONS, tid),
        )
    led.take_task(tid, "gd-0123456789")
    assert tool.give_back_stranded(led) == []
    assert led.originations()[tid]["state"] == "run_failed"


def test_a_goal_that_failed_for_another_reason_is_not_stranded(led) -> None:
    tid = _originated(led, state="run_failed")
    with led._db() as db:
        db.execute(
            "UPDATE goal_missions SET reason = ? WHERE task_id = ?",
            ("the council's critique rejected it", tid),
        )
    assert tool.give_back_stranded(led) == []


def test_the_hour_signs_with_the_keys_the_backend_loads() -> None:
    """One keystore, two processes: what the hour signs with is what the daily
    backend signs with, so a row learned in the hour verifies as one learned
    at the counter."""
    from tools import daily_backend

    assert set(tool.SKILL_KEYS) <= set(daily_backend.KEYS)
