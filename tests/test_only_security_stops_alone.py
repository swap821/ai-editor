"""Only the security queen may stop a job on her own (the operator, 2026-12-23).

Every other queen who speaks before the work warns. Until 2026-12-29 any one of them
stopped it, and the memory queen did so three times. Now a warning stops nothing: a job the
operator asked for goes on, and its writer is given the lesson; a goal nobody asked for waits
for their yes, with both sides in front of them. What the tests find after the work is no
opinion, and still keeps a change out.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios import config
from aios.application.observability import brief
from aios.core.autonomy import UNGOVERNED_FIXTURE
from aios.council import CouncilOrchestrator, council_orchestrator, queens
from aios.council.ganglia import signal_from_verdict
from aios.council.queen_verdict import has_blocking_verdict
from aios.council.queens.memory import MemoryQueen
from aios.infrastructure.missions.transition_journal_store import (
    MissionTransitionJournal,
)
from aios.maintenance import sandbox_tests as sb
from aios.operations import council_origination as co
from aios.operations import operator_jobs
from aios.runtime.contracts import ADVISING_QUEENS, QueenVerdict
from aios.runtime.run_ledger import RunLedgerStore
from tests import test_gagos_mission_run as run_tests
from tests.test_escalated_goals_expire import CRITIC, HIS
from tests.test_gagos_council_origination import TEST, WORDS, _briefed, _envelope, _task
from tests.test_gagos_mission_hour import led  # noqa: F401 - the hour's ledger
from tests.test_memory_advises_in_envelope import LESSONS, Retriever, _contract
from tools import gagos_daily as tool

repo = run_tests.repo
LET = {"said_by": HIS, "said_at": "2026-12-29T04:30"}
WARNING = "My memory queen warns: 3 earlier failures look very much like this job."


# -- the rule -------------------------------------------------------------------


@pytest.mark.parametrize("word", ["deny", "defer"])
@pytest.mark.parametrize(
    ("queen", "stops"),
    [
        ("security", True),
        ("planner", True),  # a job that names no file or no check cannot be done
        ("testing", True),
        ("critique", True),
        ("a queen of tomorrow", True),
        ("memory", False),
        ("Memory", False),
        ("reflection", False),
        ("routing", False),
        ("project_understanding", False),
    ],
)
def test_who_may_stop_a_job_alone(queen, stops, word) -> None:
    said = QueenVerdict(queen=queen, verdict=word, risk="YELLOW", reason="no")
    assert (said.stops, said.warns) == (stops, not stops)
    assert has_blocking_verdict([said]) is stops


@pytest.mark.parametrize("queen", ["security", "memory"])
@pytest.mark.parametrize("word", ["allow", "allow_with_approval"])
def test_a_yes_neither_stops_nor_warns(queen, word) -> None:
    said = QueenVerdict(queen=queen, verdict=word, risk="GREEN", reason="fine")
    assert (said.stops, said.warns) == (False, False)


def test_a_new_queen_is_placed_on_purpose() -> None:
    names = {
        q.name
        for q in vars(queens).values()
        if isinstance(q, type) and "name" in vars(q)
    }
    assert names == ADVISING_QUEENS | {"security", "planner", "testing", "critique"}


@pytest.mark.parametrize(
    ("queen", "polarity", "veto"),
    [
        ("security", "block", True),
        ("testing", "block", False),
        ("memory", "caution", False),
    ],
)
def test_the_council_s_trail_calls_a_warning_a_caution(queen, polarity, veto) -> None:
    said = QueenVerdict(queen=queen, verdict="deny", risk="GREEN", reason="no")
    signal = signal_from_verdict(said)
    assert (signal.polarity, signal.can_veto) == (polarity, veto)


def test_one_earlier_failure_is_said_as_one(monkeypatch) -> None:
    monkeypatch.setattr(config, "COUNCIL_REASONING", True)
    queen = MemoryQueen(Retriever(LESSONS[:1], block=True))
    assert queen.review(_contract()).reason == (
        "1 earlier failure looks very much like this job."
    )


# -- a whole mission ------------------------------------------------------------


class Says:
    def __init__(self, name: str, word: str) -> None:
        self.name, self.word = name, word

    def review(self, contract) -> QueenVerdict:
        return QueenVerdict(
            queen=self.name, verdict=self.word, risk="RED", reason="it reads a key"
        )


@pytest.fixture()
def council(tmp_path, monkeypatch, repo):  # noqa: F811
    """A real council whose memory queen finds a strong match, with GAGOS's workspaces."""
    import aios.council.gateway_reasoning as reasoning

    monkeypatch.setattr(config, "COUNCIL_REASONING", True)
    monkeypatch.setattr(reasoning, "build_council_llm_client", lambda **kw: None)
    monkeypatch.setattr(reasoning, "build_dissent_llm_client", lambda **kw: None)
    workspaces, runtime = tmp_path / "council_workspace", tmp_path / "runtime"
    workspaces.mkdir()
    runtime.mkdir()
    monkeypatch.setattr(config, "COUNCIL_WORKSPACE_ROOT", workspaces)
    monkeypatch.setattr(config, "EXECUTOR_WORKSPACE_ROOT", tmp_path / "stages")
    envelope = _envelope(tmp_path)

    def goal(*, task=None, seen=None, **others):
        others.setdefault("memory", MemoryQueen(Retriever(LESSONS, block=True)))

        def deliberate(request, *, runtime_root, bus=None):
            return CouncilOrchestrator(
                runtime_root=runtime_root,
                emergency_stop=UNGOVERNED_FIXTURE,
                bus=bus,
                mission_journal=MissionTransitionJournal(
                    config.MISSION_TRANSITION_JOURNAL_DB_PATH
                ),
                **others,
            ).deliberate(request)

        return co.originate_goal(
            task or _task(),
            seen or _briefed(),
            envelope=envelope,
            workspace_root=co.gagos_workspace(workspaces),
            runtime_root=runtime,
            detect_injection=lambda text: None,
            deliberate_with=deliberate,
        )

    def run(mission_id, *, verify=None, **word):
        root, base = repo
        given = []

        def write(contract):
            given.append(tool.memory_lessons(contract.metadata))
            return {TEST: run_tests.NEW}

        out = co.run_gagos_mission(
            mission_id,
            envelope=envelope,
            runtime_root=runtime,
            repo_root=root,
            base_commit=base,
            write=write,
            verify=verify or (lambda edits: run_tests._passed()),
            review=lambda edits, verdict: (True, "it does what they asked"),
            **word,
        )
        return out, given

    goal.run = run
    return goal


def test_a_goal_nobody_asked_for_waits_with_both_sides(council) -> None:
    out = council()
    assert out["state"] == co.WARNED_STATE == "warned"
    assert out["reason"].startswith(WARNING)
    assert LESSONS[0] in out["reason"], "the operator reads what failed"
    assert "have nothing against it" in out["reason"]
    assert "security" in out["reason"].split("have nothing against it")[0]
    assert out["mission_id"] and out["slot"] == 1


@pytest.mark.parametrize(
    ("task", "seen"),
    [
        ({**_task(), "said_by": operator_jobs.JOB_BY}, _briefed()),
        (_task(), {**_briefed(), "operator_let": LET}),
    ],
)
def test_what_the_operator_asked_for_goes_on(council, task, seen) -> None:
    out = council(task=task, seen=seen)
    assert (out["state"], out["reason"]) == ("awaiting_approval", "")


def test_with_their_yes_it_is_done_and_the_writer_knows_the_lesson(council) -> None:
    mission = council()["mission_id"]
    out, given = council.run(mission, operators_word=True)
    assert out["state"] == "completed", out
    assert out["files"] == {TEST: run_tests.NEW}
    assert given == [LESSONS]
    kept = RunLedgerStore(config.COUNCIL_WORKSPACE_ROOT.parent / "runtime")
    assert kept.read(mission).status == "completed"


def test_the_operator_reads_the_warning_where_they_decide_on_their_job(
    council,
    led,  # noqa: F811
    monkeypatch,
) -> None:
    """Their own job goes on in spite of a warning: its pull request says both sides."""
    runtime = config.COUNCIL_WORKSPACE_ROOT.parent / "runtime"
    monkeypatch.setattr(config, "COUNCIL_RUNTIME_DIR", runtime)
    tid = led.add_task(TEST, WORDS, said_by=operator_jobs.JOB_BY)
    led.record_intake(tid, {**_briefed(), "reason": "", "mission_request": None})
    assert "Before the work" not in tool.job_pull(led, tid, [], "the end")[1]

    out = council(task={**_task(), "said_by": operator_jobs.JOB_BY})
    assert out["state"] == "awaiting_approval"
    assert council.run(out["mission_id"], operators_word=True)[0]["files"]
    led.record_origination(tid, out)
    told = tool.job_pull(led, tid, [], "the end")[1]
    assert "**Before the work:** My memory queen warns: " in told
    assert "security" in told and "have nothing against it." in told

    RunLedgerStore(runtime).path_for(out["mission_id"]).unlink()
    told = tool.job_pull(led, tid, [], "the end")[1]
    assert "**Before the work:** I cannot read any more what my council said" in told


def test_without_a_warning_the_jobs_pull_request_says_nothing_of_it(
    council,
    led,  # noqa: F811
    monkeypatch,
) -> None:
    runtime = config.COUNCIL_WORKSPACE_ROOT.parent / "runtime"
    monkeypatch.setattr(config, "COUNCIL_RUNTIME_DIR", runtime)
    tid = led.add_task(TEST, WORDS, said_by=operator_jobs.JOB_BY)
    led.record_intake(tid, {**_briefed(), "reason": "", "mission_request": None})
    led.record_origination(tid, council(memory=Says("memory", "allow")))
    assert "Before the work" not in tool.job_pull(led, tid, [], "the end")[1]


def test_the_kings_report_does_not_call_a_warning_a_stop(council, monkeypatch) -> None:
    reports = []
    real = council_orchestrator.build_king_report

    def report(**given):
        reports.append(real(**given))
        return reports[-1]

    monkeypatch.setattr(council_orchestrator, "build_king_report", report)
    council.run(council()["mission_id"], operators_word=True)
    assert reports[-1].status == "completed", reports[-1].human_summary
    assert "Council blocked" not in reports[-1].human_summary


def test_without_their_yes_it_never_runs(council) -> None:
    mission = council()["mission_id"]
    out, given = council.run(mission)
    assert out["state"] == "refused" and "the operator has not" in out["reason"]
    assert given == [], "nobody wrote anything"
    out, _given = council.run(mission, operators_word=True)
    assert out["state"] == "completed", "and their yes still counts afterwards"


def test_their_yes_does_not_carry_a_change_whose_test_fails(council) -> None:
    mission = council()["mission_id"]
    failing = sb.SandboxVerdict(sb.BROKE, "1 of 2 fails", tests=(TEST,))
    out, _given = council.run(mission, operators_word=True, verify=lambda e: failing)
    assert out["state"] == "failed" and out["files"] == {}


def test_the_security_queen_still_stops_a_job_alone_whoever_asked(council) -> None:
    task = {**_task(), "said_by": operator_jobs.JOB_BY}
    out = council(task=task, security=Says("security", "deny"))
    assert out["state"] == "blocked" and "it reads a key" in out["reason"]
    out, given = council.run(out["mission_id"], operators_word=True)
    assert out["state"] == "refused" and given == []


# -- the question, the yes and the hour -----------------------------------------


def _warned(led, *, said_by=CRITIC, rel=TEST) -> str:  # noqa: F811
    tid = led.add_task(rel, WORDS, said_by=said_by)
    led.record_intake(tid, {**_briefed(), "reason": "", "mission_request": None})
    led.record_origination(
        tid,
        {
            "state": "warned",
            "reason": WARNING,
            "mission_id": f"mission-{tid}",
            "envelope_id": "envelope-1",
            "slot": 1,
        },
    )
    return tid


def test_the_operator_is_asked_and_reads_the_warning(led) -> None:  # noqa: F811
    tid = _warned(led)
    (waits,) = led.escalated_waiting()
    assert (waits["task_id"], waits["warning"]) == (tid, WARNING)
    (read,) = brief.ledger_facts(led.path, datetime(2026, 12, 1, tzinfo=timezone.utc))[
        "escalated"
    ]
    assert (read["task_id"], read["warning"]) == (tid, WARNING)
    for goal in (waits, read):
        asked = brief.goal_question(goal)
        assert asked["id"] == tid
        assert asked["text"] == f"May I still work on {Path(TEST).name}? {WARNING}"
        assert asked["detail"] == WORDS


def test_only_after_the_yes_the_hour_runs_it(led, tmp_path) -> None:  # noqa: F811
    tid, ran = _warned(led), []

    def run(task, mission_id, work):
        ran.append(mission_id)
        return {"state": "completed", "reason": ""}

    tool.runs_hour(led, tmp_path, region="r", run=run)
    assert ran == []
    assert led.let_goal(tid, said_by=HIS) is None
    assert led.escalated_waiting() == []
    (job,) = operator_jobs.jobs(
        led, since=datetime.now(timezone.utc) - timedelta(days=1), works=False
    )
    assert job["station"] == "waiting" and "warns" not in job["text"]
    tool.runs_hour(led, tmp_path, region="r", run=run)
    assert ran == [f"mission-{tid}"]


def test_the_hour_hands_the_yes_to_the_council(led, tmp_path, monkeypatch) -> None:  # noqa: F811
    from tests.test_gagos_council_goals_and_intent import Live

    let, plain = _warned(led), _warned(led, said_by=HIS, rel=TEST.replace(".", "2."))
    assert led.let_goal(let, said_by=HIS) is None
    led.record_origination(
        plain, {**led.originations()[plain], "state": "awaiting_approval"}
    )
    heard = {}

    def run(mission_id, *, operators_word, **_rest):
        heard[mission_id] = operators_word
        return {"state": "completed", "reason": "", "files": {}}

    monkeypatch.setattr(co, "run_gagos_mission", run)
    monkeypatch.setattr(tool, "mission_keys_missing", lambda: [])
    monkeypatch.setattr(tool, "cortex_bus", lambda: None)
    monkeypatch.setattr(tool, "MISSIONS_PER_HOUR", 2)
    tool.runs_hour(led, tmp_path, region="r", envelope=Live())
    assert heard == {f"mission-{let}": True, f"mission-{plain}": False}


def test_the_command_line_says_which_goals_wait_and_why(led, capsys) -> None:  # noqa: F811
    _warned(led)
    assert tool.cmd_task(argparse.Namespace(task_command="list", task_id=None)) == 0
    assert "(its council warns: waits for your word" in capsys.readouterr().out


def test_a_warned_goal_is_not_weighed_a_second_time(led, tmp_path, capsys) -> None:  # noqa: F811
    from tests.test_gagos_council_goals_and_intent import Live

    tid, asked = _warned(led), []
    tool.missions_hour(
        led, tmp_path, envelope=Live(), originate=lambda t, seen: asked.append(t) or {}
    )
    assert asked == []
    out = capsys.readouterr().out
    assert f"goal {tid} waits for the operator's word: its council warns" in out


def test_without_an_answer_only_its_own_goal_is_dropped(led, capsys) -> None:  # noqa: F811
    own, theirs = _warned(led), _warned(led, said_by=HIS, rel=TEST.replace(".", "2."))
    late = max(datetime.now(timezone.utc), tool.CODING_RESTS_UNTIL) + timedelta(days=30)
    assert tool.drop_unlet(led, now=late) == [own]
    assert "its council warned of it" in led.task(own)["reason"]
    assert [g["task_id"] for g in led.escalated_waiting()] == [theirs]


def test_the_words_for_the_state_agree() -> None:
    from aios.maintenance.daily_work_parts import ledger_tasks

    assert co.WARNED_STATE == ledger_tasks.WARNED == brief.WARNED
    assert co.WARNED_STATE in tool.SLOT_SPENT
