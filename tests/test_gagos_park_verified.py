"""A change the sandbox passed is kept when a reviewer cannot answer (2026-12-13).

5b of the operator's 12-13 plan. A mission needs every required reviewer
(2026-12-08). When one could not answer (its plan at a usage limit, signed out,
timed out), the run judged nothing and its goal is given back, once; until
now the writer's change went with it, and the goal's next run asked a writer
anew. Pinned here:

- the change is parked only when the sandbox passed that very change, and
  only for a goal that will run again;
- the goal's next run judges it again unchanged, on the new base, with no
  writer asked: the sandbox runs again, and every reviewer judges it anew;
- it is set aside when its files changed since, or when the checks a
  writer's text meets refuse it now, and it is taken once;
- its parking ends in the transaction that proposes it again;
- a reviewer's rejection is a verdict and parks nothing.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from aios.maintenance import sandbox_tests as sb
from aios.maintenance.daily_work import (
    MISSING_TEST,
    OP_CREATE,
    TASK_RULE,
    Finding,
    StaticVerdict,
)
from tests import test_gagos_mission_hour as hour_tests
from tests.test_gagos_council_origination import TEST
from tools import gagos_daily as tool
from tools.gagos_daily_parts.missions import MissionWork
from tools.gagos_daily_parts.review import ReviewUnavailable

led, workshop = hour_tests.led, hour_tests.workshop
BASE, NEW = hour_tests.BASE, hour_tests.NEW
LIMIT = "Claude Code is at a usage limit: You've hit your weekly limit"
TIMED_OUT = "Claude Code timed out after 900s"
CONTRACT = SimpleNamespace(mission_id="mission-0123456789ab", metadata={})


@pytest.fixture()
def hour(led, workshop, tmp_path, monkeypatch):
    """The goal's file at its base in the hour's checkout; the council's run
    as write, verify, review; reviewers answering in the order a test sets
    ("accept", "reject", or no answer: "limit" or "timeout"); nothing learned
    from a completed run."""
    (tmp_path / TEST).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / TEST).write_bytes(BASE.encode("utf-8"))
    monkeypatch.setattr(tool, "load_direction", lambda path: SimpleNamespace(notes=()))
    # The workshop's static checks pass (hour_tests.workshop); so do they when a
    # parked change is checked again (its own tests are below).
    monkeypatch.setattr(tool, "_checked_again", lambda work, rows: None)
    for name in ("mission_trajectory", "mission_memory", "mission_skill"):
        monkeypatch.setattr(tool, name, lambda *a, **k: None)
    said: list[str] = []
    wrote: list[str] = []

    def complete(prompt, system, rid):
        wrote.append(prompt)
        return NEW

    def reviewer(prompt):
        word = said.pop(0)
        if word in ("limit", "timeout"):
            raise ReviewUnavailable(LIMIT if word == "limit" else TIMED_OUT)
        return word, f"it says {word}", "claude-opus"

    monkeypatch.setattr(
        tool,
        "MissionWork",
        lambda led_, root, head, task, region, model: MissionWork(
            led_,
            root,
            head,
            task,
            region=region,
            model=model,
            complete=complete,
            reviewer=reviewer,
        ),
    )

    def run(task, mission_id, work):
        edits = work.write(CONTRACT)
        verdict = work.verify(edits)
        if verdict.outcome != sb.PASSED:
            return {"state": "failed", "reason": verdict.reason}
        try:
            ok, why = work.review(edits, verdict)
        except ReviewUnavailable as exc:
            # The writer backend's own words for it (aios/runtime/gagos_writer.py).
            return {"state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        return {"state": "completed" if ok else "failed", "reason": None if ok else why}

    return SimpleNamespace(said=said, wrote=wrote, run=run, tested=workshop[0])


def _run(led, tmp_path, hour, *answers):
    hour.said[:] = list(answers)
    tool.runs_hour(led, tmp_path, region="r", run=hour.run)


def _second_slot(led, tmp_path):
    tool.missions_hour(
        led,
        tmp_path,
        envelope=hour_tests._Live(),
        originate=lambda task, seen: {
            "state": "awaiting_approval",
            "mission_id": "mission-second00000",
        },
    )


def test_a_change_the_sandbox_passed_waits_out_a_reviewer_that_could_not_answer(
    led, hour, tmp_path, capsys
):
    tid = hour_tests._originated(led)
    # The first reviewer accepts; the second cannot answer.
    _run(led, tmp_path, hour, "accept", "limit")
    assert led.originations()[tid]["state"] == tool.RETURNED
    assert led.task(tid)["status"] == "open"
    (first,) = led.proposals()
    # Withdrawn as before: nothing of it is delivered by this run.
    assert first["status"] == "refused"
    assert led.parked_change(tid)["proposal_ids"] == [first["proposal_id"]]
    assert "kept for the goal's next run" in capsys.readouterr().out
    assert len(hour.wrote) == 1 and len(hour.tested) == 1

    _second_slot(led, tmp_path)
    _run(led, tmp_path, hour, "accept", "accept")
    assert led.originations()[tid]["state"] == "completed"
    assert len(hour.wrote) == 1, "no writer is asked again"
    assert len(hour.tested) == 2, "the sandbox runs again, on this run's base"
    assert hour.said == [], "every reviewer judged it anew"
    first, again = led.proposals()
    assert again["new_text"] == first["new_text"] == NEW
    assert again["base_digest"] == first["base_digest"]
    assert again["status"] == "accepted"
    # The first run's one accept does not carry over: each verdict is this run's.
    assert set(led.reviews(again["proposal_id"])) == set(tool.REQUIRED_REVIEWERS)
    assert led.task(tid)["status"] == "taken"
    assert led.task(tid)["proposal_id"] == again["proposal_id"]
    assert led.parked_change(tid) is None
    assert "judged again, unchanged; no writer is asked" in capsys.readouterr().out


def test_a_parked_change_whose_file_changed_since_is_written_anew(
    led, hour, tmp_path, capsys
):
    tid = hour_tests._originated(led)
    _run(led, tmp_path, hour, "limit")
    (tmp_path / TEST).write_bytes(b"it('was changed by another merge', () => {});\n")
    _second_slot(led, tmp_path)
    _run(led, tmp_path, hour, "accept", "accept")
    assert len(hour.wrote) == 2
    assert led.parked_change(tid) is None
    assert "set aside, its files changed since" in capsys.readouterr().out


def test_a_goal_given_back_once_already_parks_nothing(led, hour, tmp_path, capsys):
    tid = hour_tests._originated(led)
    _run(led, tmp_path, hour, "timeout")
    _second_slot(led, tmp_path)
    # The parked change is judged again, and a reviewer times out again: the
    # goal is not given back a second time, so nothing is kept for it.
    _run(led, tmp_path, hour, "timeout")
    assert led.originations()[tid]["state"] == "run_failed"
    assert led.parked_change(tid) is None
    assert len(hour.wrote) == 1
    assert all(p["status"] == "refused" for p in led.proposals())
    assert "given back once already" in capsys.readouterr().out


def test_a_usage_limit_parks_the_change_each_time(led, hour, tmp_path):
    """A goal a usage limit failed is given back each time (#877): its change
    is kept each time too, to be judged when the limit lifts."""
    tid = hour_tests._originated(led)
    _run(led, tmp_path, hour, "limit")
    _second_slot(led, tmp_path)
    _run(led, tmp_path, hour, "accept", "limit")
    parked = led.parked_change(tid)
    assert parked is not None and LIMIT in parked["reason"]
    assert parked["proposal_ids"] == [led.proposals()[-1]["proposal_id"]]
    assert len(hour.wrote) == 1


def test_a_reviewer_that_rejects_parks_nothing(led, hour, tmp_path):
    tid = hour_tests._originated(led)
    _run(led, tmp_path, hour, "reject", "accept")
    assert led.originations()[tid]["state"] == "run_failed"
    assert led.parked_change(tid) is None


@pytest.mark.parametrize(
    "outcome, edits",
    [
        (sb.BROKE, {TEST: NEW}),
        (sb.UNAVAILABLE, {TEST: NEW}),
        # The sandbox passed another change than the one under review.
        (sb.PASSED, {TEST: "another change\n"}),
    ],
)
def test_only_the_change_the_sandbox_passed_is_parked(led, tmp_path, outcome, edits):
    tid = hour_tests._originated(led)
    pid = led.record_proposal(
        Finding(TEST, TASK_RULE, ()),
        base_text=BASE,
        base_commit="head",
        facts=(),
        model="m",
        new_text=NEW,
        verdict=StaticVerdict(True, "", 1),
    )
    work = MissionWork(led, tmp_path, "head", led.task(tid), region="r")
    work.proposal_ids = [pid]
    work._verified = (edits, sb.SandboxVerdict(outcome, "said", tests=(TEST,)))
    assert tool.park_verified(work, LIMIT) is False
    assert led.parked_change(tid) is None


def test_a_parked_proposal_is_proposed_again_unjudged(led):
    pid = led.record_proposal(
        Finding(TEST, TASK_RULE, ()),
        base_text=BASE,
        base_commit="old",
        facts=("a fact",),
        model="claude-sonnet-5-5",
        new_text=NEW,
        verdict=StaticVerdict(True, "", 1),
        group_id="gt-0123456789",
    )
    led.record_sandbox(pid, '{"outcome": "passed"}')
    led.record_prescreen(pid, '{"word": "ok"}')
    led.refuse(pid, "the council's mission: withdrawn")
    (new,) = led.repropose([pid], base_commit="new")
    old, p = sorted(led.proposals(), key=lambda r: r["proposal_id"] != pid)
    assert p["proposal_id"] == new != pid
    assert (p["status"], p["refusal"], p["sandbox"], p["prescreen"], p["credited"]) == (
        "proposed",
        None,
        None,
        None,
        0,
    )
    assert p["base_commit"] == "new"
    for kept in ("rel", "rule", "base_text", "base_digest", "new_text", "diff"):
        assert p[kept] == old[kept]
    assert (p["model"], p["group_id"], p["facts"]) == (
        old["model"],
        old["group_id"],
        old["facts"],
    )
    assert led.reviews(new) == {}
    assert old["status"] == "refused"


def _proposal(rel, *, base=BASE, rule=TASK_RULE, op=None):
    from aios.maintenance.daily_work import digest

    return {"rel": rel, "rule": rule, "op": op, "base_digest": digest(base)}


def test_a_parked_proposal_is_fresh_only_while_its_file_is_as_it_was(tmp_path):
    crlf = "first line\r\nsecond line\r\n"
    (tmp_path / "kept.py").write_bytes(crlf.encode("utf-8"))
    (tmp_path / "there.py").write_bytes(b"already here\n")
    fresh = tool._still_fresh
    # Read as the writer read it: bytes, so a CRLF file matches its own base.
    assert fresh(tmp_path, _proposal("kept.py", base=crlf))
    assert not fresh(tmp_path, _proposal("kept.py", base="first line\nsecond line\n"))
    assert not fresh(tmp_path, _proposal("gone.py"))
    assert fresh(tmp_path, _proposal("new.py", base="", op=OP_CREATE))
    assert not fresh(tmp_path, _proposal("there.py", base="", op=OP_CREATE))
    # Only a task's proposal is parked; anything else is written anew.
    assert not fresh(tmp_path, _proposal("kept.py", base=crlf, rule=MISSING_TEST))


def test_a_parked_change_the_checks_refuse_now_is_written_anew(
    led, hour, tmp_path, monkeypatch, capsys
):
    tid = hour_tests._originated(led)
    _run(led, tmp_path, hour, "limit")
    assert led.parked_change(tid) is not None
    # While it waited, the rules moved: its file was fenced, say.
    monkeypatch.setattr(
        tool, "_checked_again", lambda work, rows: f"{TEST}: behind the fence now"
    )
    _second_slot(led, tmp_path)
    _run(led, tmp_path, hour, "accept", "accept")
    assert len(hour.wrote) == 2, "a writer writes anew"
    assert led.parked_change(tid) is None
    out = capsys.readouterr().out
    assert "the checks a writer's text meets refuse it now" in out
    assert "behind the fence now" in out


def _parked(led, tid="gt-0123456789"):
    pid = led.record_proposal(
        Finding(TEST, TASK_RULE, ()),
        base_text=BASE,
        base_commit="old",
        model="claude-sonnet-5-5",
        new_text=NEW,
        verdict=StaticVerdict(True, "", 1),
        group_id=tid,
    )
    led.park_change(tid, [pid], base_commit="old", reason=LIMIT)
    return tid, pid


def test_its_parking_ends_in_the_transaction_that_proposes_it_again(led):
    tid, pid = _parked(led)
    (new,) = led.repropose([pid], base_commit="new", unpark=tid)
    assert led.parked_change(tid) is None
    assert new in {p["proposal_id"] for p in led.proposals()}


def test_a_reproposal_stopped_half_way_leaves_it_parked_and_proposes_nothing(led):
    tid, pid = _parked(led)
    # The second proposal is not there: the first one's copy is rolled back
    # with the parking's end.
    with pytest.raises(KeyError):
        led.repropose([pid, "gd-0000000000"], base_commit="new", unpark=tid)
    assert led.parked_change(tid)["proposal_ids"] == [pid]
    assert [p["proposal_id"] for p in led.proposals()] == [pid]


def test_an_error_proposing_it_again_ends_its_parking(led, tmp_path, monkeypatch):
    (tmp_path / TEST).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / TEST).write_bytes(BASE.encode("utf-8"))
    tid, _pid = _parked(led)
    monkeypatch.setattr(tool, "_checked_again", lambda work, rows: None)

    def broken(*args, **kwargs):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(led, "repropose", broken)
    work = SimpleNamespace(
        task={"task_id": tid}, led=led, root=tmp_path, head="new", proposal_ids=[]
    )
    with pytest.raises(RuntimeError):
        tool.take_parked(work)
    assert led.parked_change(tid) is None, "taken once: an error never brings it back"


def test_the_checks_a_writers_text_meets_are_run_again():
    from pathlib import Path

    root = Path(tool.__file__).resolve().parents[1]
    rel = "tests/test_parked_change_checked_again.py"
    assert not (root / rel).exists()
    clean = {
        "rel": rel,
        "op": OP_CREATE,
        "base_text": "",
        "new_text": "def test_it():\n    assert 1 + 1 == 2\n",
    }
    work = SimpleNamespace(root=root, _agent_refusal=lambda files: None)
    assert tool._checked_again(work, [clean]) is None

    # The fence on the tests GAGOS writes, as at writing time.
    naming = dict(
        clean,
        new_text="from tools import gagos_daily\n\n\ndef test_it():\n    assert gagos_daily\n",
    )
    why = tool._checked_again(work, [naming])
    assert why is not None and "names tools.gagos_daily" in why

    # Which files GAGOS may change, as they stand now.
    bounded = SimpleNamespace(
        root=root,
        _agent_refusal=lambda files: f"{files[0]} is not a file GAGOS may edit",
    )
    assert (
        tool._checked_again(bounded, [clean]) == f"{rel} is not a file GAGOS may edit"
    )


def test_with_claude_out_the_codex_writers_change_waits_for_claudes_review(
    led, hour, tmp_path, capsys
):
    """2026-12-12, the operator: with Claude out, missions switch to the Codex
    writer. Claude, asked first, cannot answer: the change the sandbox passed
    is kept, its goal is not asked again while Claude is out (no slot spent),
    and once Claude answers it is judged, with no writer asked anew."""
    tid = hour_tests._originated(led)
    led.record_plan_call("claude", LIMIT)
    _run(led, tmp_path, hour, "limit")
    (first,) = led.proposals()
    assert first["model"] == tool.MISSION_FALLBACK_WRITER
    assert led.parked_change(tid)["proposal_ids"] == [first["proposal_id"]]
    assert led.originations()[tid]["state"] == tool.RETURNED
    assert (
        f"missions run with {tool.MISSION_FALLBACK_WRITER}" in capsys.readouterr().out
    )

    _second_slot(led, tmp_path)  # Claude still out: not asked again
    assert led.originations()[tid]["state"] == tool.RETURNED

    led.record_plan_call("claude", None)  # Claude answers again
    _second_slot(led, tmp_path)
    _run(led, tmp_path, hour, "accept", "accept")
    assert led.originations()[tid]["state"] == "completed"
    assert len(hour.wrote) == 1, "the Codex writer's change is the one judged"
    assert led.parked_change(tid) is None
