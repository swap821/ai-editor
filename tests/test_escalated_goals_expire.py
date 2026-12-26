"""An escalated goal GAGOS set itself does not wait for good (2026-12-13).

Since 2026-12-08 a goal the clerk escalates waits for the operator's word, and
each hour says so. The self-critic's goals of 2026-12-10 had waited three days
on 2026-12-13, said every hour with no end, and more would join them. His yes
that day to "a rule so escalated goals stop piling up": one of GAGOS's own
waits ESCALATED_WAIT_DAYS, each hour says the day it is dropped, and then it is
dropped, said in the hour and not as his withdrawal. A goal he or Claude wrote
still waits for him; one he let run is his, never dropped.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from aios.application.observability import brief
from aios.maintenance.daily_work import DailyLedger
from aios.operations import self_critic, self_goals
from tests.test_gagos_council_goals_and_intent import Live
from tests.test_gagos_council_origination import TEST, WORDS
from tests.test_gagos_escalated_goals import _escalated
from tools import gagos_daily as tool

CRITIC = f"{self_critic.SAID_BY} (gpt-6.2-astra), citing E19, E20"
SELF_MODEL = f"{self_goals.SAID_BY}, base 3d32a9be33b3"
HIS = "the operator (command line)"
CLAUDE = "Claude (chief reviewer), filed 08:04Z"
NOW = datetime(2026, 12, 20, 6, 50, tzinfo=timezone.utc)


@pytest.fixture()
def led(tmp_path, monkeypatch) -> DailyLedger:
    ledger = DailyLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(tool, "ledger", lambda: ledger)
    monkeypatch.setattr(tool, "goals_through_clerk", lambda: True)
    return ledger


@pytest.fixture(autouse=True)
def awake(monkeypatch) -> None:
    """GAGOS's coding rest is over long before these goals were set."""
    monkeypatch.setattr(tool, "CODING_RESTS_UNTIL", NOW - timedelta(days=60))


def test_a_goal_set_before_the_rest_ends_waits_its_days_after_it(
    led, monkeypatch
) -> None:
    """A goal cannot run while the coding rests: its days begin afterwards."""
    monkeypatch.setattr(tool, "CODING_RESTS_UNTIL", NOW + timedelta(days=1))
    old = _goal(led, CRITIC, age_days=20)
    days = timedelta(days=1 + tool.ESCALATED_WAIT_DAYS)
    assert tool.drop_unlet(led, now=NOW + days - timedelta(hours=1)) == []
    assert tool.drop_unlet(led, now=NOW + days) == [old]


def _goal(led, said_by, *, age_days, rel=TEST, now=NOW) -> str:
    tid = led.add_task(rel, WORDS, said_by=said_by, council=True)
    led.record_intake(tid, _escalated("medium", "backend"))
    with led._db() as db:
        db.execute(
            "UPDATE tasks SET created_at = ? WHERE task_id = ?",
            ((now - timedelta(days=age_days)).isoformat(), tid),
        )
    return tid


def _hour(led, tmp_path, capsys) -> str:
    tool.missions_hour(
        led,
        tmp_path,
        envelope=Live(),
        originate=lambda task, seen: {"state": "awaiting_approval"},
    )
    return capsys.readouterr().out


def test_an_own_escalated_goal_is_dropped_after_its_days(led, capsys) -> None:
    old = _goal(led, CRITIC, age_days=tool.ESCALATED_WAIT_DAYS + 1)
    assert tool.drop_unlet(led, now=NOW) == [old]
    task = led.task(old)
    assert task["status"] == "cancelled"
    assert f"within {tool.ESCALATED_WAIT_DAYS} days" in task["reason"]
    # Dropped by GAGOS, not withdrawn by him: the record does not say it was his.
    assert "by the operator" not in task["reason"]
    out = capsys.readouterr().out
    assert f"goal {old} is dropped" in out and "(medium, backend)" in out
    assert led.escalated_waiting() == []


def test_the_self_models_goals_are_its_own_too(led) -> None:
    old = _goal(led, SELF_MODEL, age_days=30)
    assert tool.drop_unlet(led, now=NOW) == [old]


@pytest.mark.parametrize("said_by", [HIS, CLAUDE, "the self-critic"])
def test_a_goal_gagos_did_not_set_itself_waits_for_him(led, said_by) -> None:
    tid = _goal(led, said_by, age_days=30)
    assert tool.drop_unlet(led, now=NOW) == []
    assert led.task(tid)["status"] == "open"
    assert tool.escalated_until(led.task(tid)) is None


def test_a_goal_he_let_run_is_never_dropped(led) -> None:
    tid = _goal(led, CRITIC, age_days=30)
    assert led.let_goal(tid, said_by=HIS) is None
    assert tool.drop_unlet(led, now=NOW) == []
    assert led.task(tid)["status"] == "open"


def test_the_day_it_is_dropped_is_the_seventh_after_it_was_set(led) -> None:
    # gt-909d09f40e, the self-critic's, set 2026-12-10T00:50:51Z.
    tid = led.add_task(TEST, WORDS, said_by=CRITIC, council=True)
    led.record_intake(tid, _escalated("medium", "backend"))
    with led._db() as db:
        db.execute(
            "UPDATE tasks SET created_at = ? WHERE task_id = ?",
            ("2026-12-10T00:50:51.957277+00:00", tid),
        )
    until = tool.escalated_until(led.task(tid))
    assert until == datetime(2026, 12, 17, 0, 50, 51, 957277, tzinfo=timezone.utc)
    assert tool.drop_unlet(led, now=until - timedelta(minutes=1)) == []
    assert tool.drop_unlet(led, now=until) == [tid]


def test_a_time_that_cannot_be_read_keeps_it_waiting(led) -> None:
    tid = _goal(led, CRITIC, age_days=30)
    with led._db() as db:
        db.execute("UPDATE tasks SET created_at = 'soon' WHERE task_id = ?", (tid,))
    assert tool.drop_unlet(led, now=NOW) == []
    assert led.task(tid)["status"] == "open"


def test_the_hour_says_the_day_and_drops_what_is_due(led, tmp_path, capsys) -> None:
    # The hour reads the clock itself.
    now = datetime.now(timezone.utc)
    young = _goal(
        led, CRITIC, age_days=3, rel="frontend/src/superbrain/lib/a.ts", now=now
    )
    due = _goal(
        led, CRITIC, age_days=40, rel="frontend/src/superbrain/lib/b.ts", now=now
    )
    his = _goal(led, HIS, age_days=40, rel="frontend/src/superbrain/lib/c.ts", now=now)
    out = _hour(led, tmp_path, capsys)
    assert led.task(due)["status"] == "cancelled"
    assert f"goal {due} is dropped" in out
    until = tool.escalated_until(led.task(young))
    assert f"goal {young} waits for the operator's word" in out
    assert f"without his word it is dropped on {until:%Y-%m-%d}" in out
    assert f"goal {due} waits" not in out
    his_line = next(line for line in out.splitlines() if his in line)
    assert "waits for the operator's word" in his_line and "dropped" not in his_line


def test_the_brief_no_longer_shows_a_dropped_goal(led) -> None:
    due = _goal(led, CRITIC, age_days=40)
    keep = _goal(led, HIS, age_days=40, rel="frontend/src/superbrain/lib/c.ts")
    tool.drop_unlet(led, now=NOW)
    read = brief.ledger_facts(led.path, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert [g["task_id"] for g in read["escalated"]] == [keep]
    assert due not in [g["task_id"] for g in read["escalated"]]
