"""D15 ended at its stopping rule, not met; the playbook is off (2026-12-06).

The 240th decided proposal entered D15's population on 2026-12-01 at 17:34
UTC. Nothing saw it: GAGOS went on assigning arms and showing playbooks for
five more days, and ``d15 --final`` would have analysed every decided proposal,
274 by then, not the 240 of the stopping rule. The one analysis, run on those
240, was not met (ON 61/126, OFF 55/114). As pre-registered, the playbook stays
off by default after the run (docs/learning/PAYOFF_PREREGISTRATION.md, D15).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aios.maintenance import daily_work as dw
from tests.test_gagos_daily import RULE, _decided, _propose_setup
from tools import gagos_daily as tool


def test_the_playbook_is_off_by_default_after_the_run() -> None:
    assert tool.D15_PLAYBOOK_ON is False


def test_with_the_playbook_off_no_writer_is_shown_one_and_no_finding_gets_an_arm(
    tmp_path, monkeypatch
) -> None:
    asked: list[str] = []
    led, args = _propose_setup(tmp_path, monkeypatch, asked)
    led.add_playbook_entries(
        RULE, [("strategy", "Keep the diff to the warned lines.")], sources=[]
    )
    prompts: list[str] = []

    def completer(model, region):
        def complete(prompt, system, request_id):
            prompts.append(prompt)
            return "```jsx\n" + "x" + "```"

        return complete

    monkeypatch.setattr(tool, "governed_completer", completer)
    tool.cmd_propose(args)
    assert prompts, "the writer was asked"
    assert all("Keep the diff to the warned lines." not in p for p in prompts)
    for p in led.proposals():
        assert p["arm"] is None
        assert p["playbook_seen"] in (None, "[]")
    assert tool.d15_counts(led) == {dw.ARM_ON: 0, dw.ARM_OFF: 0}


def test_with_the_playbook_off_a_finding_does_not_wait_for_a_reflection(
    tmp_path, monkeypatch
) -> None:
    asked: list[str] = []
    led, args = _propose_setup(tmp_path, monkeypatch, asked)
    _decided(led, "other.js", outcome=0)  # a verdict, never reflected on
    assert led.awaits_first_reflection(RULE)
    assert tool.cmd_propose(args) == 0
    assert asked == ["m"], "no reflection will come, so nothing waits for one"


def test_with_the_playbook_off_the_reflector_is_not_called(
    tmp_path, monkeypatch
) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    _decided(led, "a.js", outcome=1)
    assert led.rules_awaiting_reflection() == [RULE]

    def never(*a, **k):
        raise AssertionError("the reflector was called")

    monkeypatch.setattr(tool, "governed_completer", never)
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, ""))
    assert tool.cmd_reflect(tool.argparse.Namespace(region="r", limit=None)) == 0


def test_the_report_says_d15_ended_and_shows_no_running_count(tmp_path) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    text = tool.report(led)
    assert "**D15** ended at its stopping rule" in text
    assert "counts only until the stopping rule" not in text


def _row(i: int, at: datetime, arm: str = dw.ARM_ON) -> dict:
    return {
        "proposal_id": f"p{i:04d}",
        "decided_at": at.isoformat(),
        "arm": arm,
        "outcome": 1,
        "rel": f"f{i}.js",
        "rule": RULE,
        "base_digest": "x",
    }


def test_the_one_analysis_takes_the_population_at_its_stopping_point() -> None:
    start = datetime(2026, 11, 11, 3, 54, tzinfo=timezone.utc)
    rows = [_row(i, start + timedelta(hours=i)) for i in range(300)]
    at_stop = tool.d15_at_stop(list(reversed(rows)))
    assert [r["proposal_id"] for r in at_stop] == [r["proposal_id"] for r in rows[:240]]


def test_the_thirty_days_end_it_first_when_fewer_were_decided() -> None:
    start = datetime(2026, 11, 11, 3, 54, tzinfo=timezone.utc)
    rows = [_row(i, start + timedelta(days=i / 2)) for i in range(100)]
    at_stop = tool.d15_at_stop(rows)
    assert len(at_stop) == 61  # day 0 to day 30, in half-days
    assert tool.d15_at_stop([]) == []


def test_the_ledger_orders_the_population_by_when_each_was_decided(tmp_path) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    first = _decided(led, "a.js", outcome=1, arm=dw.ARM_ON, active=1)
    second = _decided(led, "b.js", outcome=0, arm=dw.ARM_OFF, active=1)
    population = led.d15_population()
    assert [p["proposal_id"] for p in population] == [first, second]
    assert all(p["decided_at"] for p in population)
    # Decided when its last required reviewer answered (both, since the
    # operator's word of 2026-12-08).
    reviewed = max(r["created_at"] for r in led.reviews(first).values())
    assert population[0]["decided_at"] == reviewed
