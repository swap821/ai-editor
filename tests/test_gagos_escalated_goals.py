"""A council goal the clerk escalates waits for the operator's word (2026-12-08).

The self-critic's goals are the council's alone, and until this change a
mission took only a goal the clerk briefed. On 2026-12-08 the clerk escalated
the critic's first two goals of the day, so no one took them: open for good,
unseen by him, holding their files from the critic. His choice that morning
(A): an escalated goal waits for his word (``task let``); his brief and each
hour say so; with his word it runs as a mission in a slot of his envelope, the
clerk's escalation and his word riding with it.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

import pytest

from aios.application.observability import brief
from aios.maintenance import goal_intake
from aios.maintenance.daily_work import DailyLedger
from aios.operations import council_origination as co
from tests.test_gagos_council_goals_and_intent import Live
from tests.test_gagos_council_origination import (
    TEST,
    WORDS,
    Council,
    _briefed,
    _envelope,
    _originate,
)
from tools import gagos_daily as tool

OTHER = "frontend/src/superbrain/lib/other.ts"
HIS_WORD = {"said_by": "the operator (command line)", "said_at": "2026-12-08T03:30"}


def _escalated(severity="high", area="backend"):
    return {
        "state": goal_intake.ESCALATED,
        "clerk": {
            "triage": {"escalate": True, "severity": severity, "area": area},
            "briefing": {"constraints": ["keep it small"], "done_when": "tests pass"},
        },
        "reason": f"the clerk's triage escalates it ({severity}, {area})",
        "mission_request": None,
    }


@pytest.fixture()
def led(tmp_path, monkeypatch) -> DailyLedger:
    ledger = DailyLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(tool, "ledger", lambda: ledger)
    monkeypatch.setattr(tool, "goals_through_clerk", lambda: True)
    return ledger


def _council_goal(led, rel=TEST, intake=None, council=True):
    tid = led.add_task(rel, WORDS, said_by="the self-critic", council=council)
    led.record_intake(tid, intake or _escalated())
    return tid


# -- the one check ------------------------------------------------------------


def test_the_states_are_the_clerks() -> None:
    assert co.BRIEFED_STATE == goal_intake.BRIEFED
    assert co.ESCALATED_STATE == goal_intake.ESCALATED


@pytest.mark.parametrize(
    ("seen", "admitted"),
    [
        (_briefed(), True),
        (_escalated(), False),
        ({**_escalated(), "operator_let": None}, False),
        ({**_escalated(), "operator_let": HIS_WORD}, True),
        ({"state": goal_intake.AWAITING_CLERK, "operator_let": HIS_WORD}, False),
        ({}, False),
        (None, False),
    ],
)
def test_only_a_briefed_goal_or_an_escalated_one_he_let_run_is_admitted(
    seen, admitted
) -> None:
    assert co.admitted(seen) is admitted


def test_an_escalated_goal_he_let_run_goes_to_the_council_with_both(tmp_path) -> None:
    envelope, council = _envelope(tmp_path), Council()
    out = _originate(
        tmp_path, envelope, council, seen={**_escalated(), "operator_let": HIS_WORD}
    )
    assert out["state"] == "awaiting_approval" and out["slot"] == 1
    (request,) = council.asked
    assert request.goal == WORDS
    assert request.metadata["clerk_escalation"] == {
        "severity": "high",
        "area": "backend",
        "operator_let": HIS_WORD,
    }
    assert request.metadata["clerk_briefing"]["constraints"] == ["keep it small"]


def test_without_his_word_an_escalated_goal_takes_no_slot(tmp_path) -> None:
    envelope, council = _envelope(tmp_path), Council()
    out = _originate(tmp_path, envelope, council, seen=_escalated())
    assert out["state"] == "refused"
    assert "the operator let run" in out["reason"]
    assert council.asked == [] and envelope.status()["missionsUsed"] == 0


def test_a_briefed_goal_carries_no_escalation(tmp_path) -> None:
    council = Council()
    _originate(tmp_path, _envelope(tmp_path), council)
    assert council.asked[0].metadata["clerk_escalation"] is None


# -- his word, in the ledger ----------------------------------------------------


def test_his_word_is_recorded_once_for_an_escalated_council_goal(led) -> None:
    tid = _council_goal(led)
    assert led.let_goal(tid, said_by="the operator (command line)") is None
    assert led.let_goal(tid, said_by="again") is None  # said once, kept once
    (word,) = led.operator_lets().values()
    assert word["task_id"] == tid and word["said_by"] == "the operator (command line)"


def test_his_word_is_refused_where_it_is_not_needed(led) -> None:
    briefed = _council_goal(
        led, intake={**_briefed(), "reason": "", "mission_request": None}
    )
    writers = _council_goal(led, rel=OTHER, council=False)
    gone = _council_goal(led, rel="frontend/src/superbrain/lib/gone.ts")
    led.cancel_task(gone)
    fresh = led.add_task(
        "frontend/src/superbrain/lib/fresh.ts", WORDS, said_by="x", council=True
    )
    said = "the operator (command line)"
    assert led.let_goal("gt-nothing", said_by=said) == "no such task"
    assert "not escalated" in led.let_goal(briefed, said_by=said)
    assert "the writers take it" in led.let_goal(writers, said_by=said)
    assert led.let_goal(gone, said_by=said) == "it is cancelled, not open"
    assert "not taken in yet" in led.let_goal(fresh, said_by=said)
    assert led.operator_lets() == {}


def test_the_goals_waiting_for_his_word(led) -> None:
    waiting = _council_goal(led)
    _council_goal(led, rel=OTHER, council=False)  # the writers take it
    _council_goal(
        led,
        rel="frontend/src/superbrain/lib/b.ts",
        intake={**_briefed(), "reason": "", "mission_request": None},
    )
    let = _council_goal(led, rel="frontend/src/superbrain/lib/let.ts")
    led.let_goal(let, said_by="the operator (command line)")
    gone = _council_goal(led, rel="frontend/src/superbrain/lib/gone.ts")
    led.cancel_task(gone)
    later = _council_goal(
        led,
        rel="frontend/src/superbrain/lib/later.ts",
        intake=_escalated("low", "frontend"),
    )
    found = led.escalated_waiting()
    assert [g["task_id"] for g in found] == [waiting, later]
    assert (found[0]["severity"], found[0]["area"]) == ("high", "backend")
    # The brief reads the same set from the ledger, read-only: the two agree.
    read = brief.ledger_facts(led.path, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert [
        (g["task_id"], g["rel"], g["severity"], g["area"]) for g in read["escalated"]
    ] == [(g["task_id"], g["rel"], g["severity"], g["area"]) for g in found]


# -- the hour -------------------------------------------------------------------


def test_the_hour_says_who_waits_and_sends_only_what_he_let_run(led, tmp_path, capsys):
    waits = _council_goal(led)
    let = _council_goal(led, rel="frontend/src/superbrain/lib/let.ts")
    led.let_goal(let, said_by="the operator (command line)")
    asked = []
    tool.missions_hour(
        led,
        tmp_path,
        envelope=Live(),
        originate=lambda task, seen: (
            asked.append((task["task_id"], seen.get("operator_let")))
            or {"state": "awaiting_approval"}
        ),
    )
    assert [tid for tid, _ in asked] == [let]
    assert asked[0][1]["said_by"] == "the operator (command line)"
    out = capsys.readouterr().out
    assert f"goal {waits} waits for the operator's word" in out
    assert f"`task let {waits}`" in out
    assert f"goal {let} waits" not in out


# -- his command ----------------------------------------------------------------


def _task_cli(command, task_id=None):
    return tool.cmd_task(argparse.Namespace(task_command=command, task_id=task_id))


def test_task_let_records_his_word_and_list_shows_what_waits(led, capsys) -> None:
    tid = _council_goal(led)
    assert _task_cli("list") == 0
    assert "escalated by the clerk: waits for your word" in capsys.readouterr().out
    assert _task_cli("let", tid) == 0
    assert "let run" in capsys.readouterr().out
    assert tid in led.operator_lets()
    _task_cli("list")
    assert "waits for your word" not in capsys.readouterr().out


def test_task_let_says_why_not(led, capsys) -> None:
    assert _task_cli("let", "gt-nothing") == 2
    assert "not let run, no such task" in capsys.readouterr().out


# -- his brief --------------------------------------------------------------------


def test_his_brief_asks_about_each_goal_waiting_for_his_word(led, tmp_path) -> None:
    """In the face with a yes and a no beside it (2026-12-27); on the doorbell, which
    has no buttons, as a line that waits."""
    now = datetime(2026, 12, 8, 4, tzinfo=timezone.utc)
    tid = _council_goal(led)
    found = brief.ledger_facts(tmp_path / "ledger.db", now - timedelta(days=1))
    assert found["escalated"] == (
        {
            "task_id": tid,
            "rel": TEST,
            "text": WORDS,
            "severity": "high",
            "area": "backend",
            "warning": "",
        },
    )
    told = brief.compose(brief.Facts(since=now - timedelta(days=1), now=now, **found))
    (asked,) = told.questions
    assert (asked["kind"], asked["id"], asked["detail"]) == ("goal", tid, WORDS)
    assert asked["text"].startswith("May I work on tabStore.test.ts? ")
    assert not told.quiet

    shown, rung = told.as_dict(), told.as_dict(whole=True)
    assert shown["questions"] == [asked]
    line = f"GAGOS asks: {asked['text']}"
    assert line not in shown["waiting"] and line in rung["waiting"]

    led.let_goal(tid, said_by="the operator (command line)")
    after = brief.ledger_facts(tmp_path / "ledger.db", now - timedelta(days=1))
    assert after["escalated"] == ()


def test_a_long_goal_is_asked_in_its_first_sentence(led, tmp_path) -> None:
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    goals = (
        {"task_id": "gt-1", "rel": "a/b.py", "text": "Fix the bell.\nIt rings twice."},
        {"task_id": "gt-2", "rel": "c.py", "text": "word " * 200},
        {"task_id": "gt-3", "rel": "d.py", "text": None},
    )
    asked = brief.compose(brief.Facts(since=now, now=now, escalated=goals)).questions
    assert asked[0]["text"] == "May I work on b.py? Fix the bell."
    assert asked[0]["detail"] == "Fix the bell.\nIt rings twice."
    assert len(asked[1]["text"]) < 220 and asked[1]["text"].endswith("…")
    assert asked[2]["text"] == "May I work on d.py?"
