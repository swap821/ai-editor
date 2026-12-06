"""The doorbell names a plan CLI that cannot sign in (2026-12-06).

From 2026-12-01 03:02 to 12-06 every Claude call of GAGOS's hours (writers,
reviewer, reflector) failed with "Failed to authenticate: OAuth session expired
and could not be refreshed". The cause reached only the hourly log. The brief
said once that changes waited to be judged, and the doorbell rang once, at
17:44 on 12-01, without the cause. Now each call's end is recorded in GAGOS's
ledger, and the brief says since when, why, and what brings it back (only the
operator can sign in), again each day it lasts.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aios.application.observability import brief
from aios.core.model_availability import is_usage_limit_error, needs_sign_in
from aios.maintenance import daily_work as dw
from tests.test_gagos_daily import _proposal
from tools import gagos_daily as tool
from tools import health_watch as watch

SAID = (
    "Claude Code exited 1: Failed to authenticate: OAuth session expired and "
    "could not be refreshed"
)


def test_the_real_message_is_a_sign_in_and_nothing_else_is() -> None:
    assert needs_sign_in(SAID)
    assert needs_sign_in("Not logged in · Please run /login")
    assert not is_usage_limit_error(SAID)
    assert not needs_sign_in(
        "Claude Code is at a usage limit: You've hit your session limit"
    )
    assert not needs_sign_in("Claude Code exited 1: model refused")


def test_the_ledger_keeps_since_when_and_an_answer_clears_it(tmp_path) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    led.record_plan_call("claude", RuntimeError(SAID))
    first = led.plan_sign_in()["claude"]["failing_since"]
    led.record_plan_call("claude", RuntimeError(SAID))
    led.record_plan_call("claude", RuntimeError("model refused"))  # not this record's
    row = led.plan_sign_in()["claude"]
    assert row["failing_since"] == first and row["failures"] == 2
    assert "OAuth session expired" in row["detail"]
    led.record_plan_call("claude", None)
    row = led.plan_sign_in()["claude"]
    assert row["failing_since"] is None and row["failures"] == 0 and row["last_ok_at"]


def test_a_writers_call_is_recorded_both_ways(tmp_path, monkeypatch) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    model = next(m for m in tool.PLAN_WRITERS if m.startswith("claude-"))
    outcome: dict[str, object] = {"error": RuntimeError(SAID)}

    def complete(prompt, system, request_id):
        if outcome["error"]:
            raise outcome["error"]
        return "an answer"

    monkeypatch.setattr(tool, "plan_writer", lambda m: object())
    monkeypatch.setattr(tool, "_governed", lambda provider, outcome_text: complete)
    write = tool.governed_completer(model, "r")
    with pytest.raises(RuntimeError):
        write("p", "s", "r1")
    assert led.plan_sign_in()["claude"]["failing_since"]
    outcome["error"] = None
    assert write("p", "s", "r2") == "an answer"
    assert led.plan_sign_in()["claude"]["failing_since"] is None


def test_a_reviewer_that_cannot_sign_in_is_recorded_and_the_rest_wait(
    tmp_path, monkeypatch
) -> None:
    led = dw.DailyLedger(tmp_path / "ledger.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    for _ in range(3):
        _proposal(led)
    calls: list[str] = []

    def signed_out(prompt, *, model, timeout_s):
        calls.append(prompt)
        raise tool.ReviewUnavailable(SAID)

    monkeypatch.setitem(tool.REVIEWER_RUNNERS, "claude", signed_out)
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, ""))
    args = SimpleNamespace(reviewer="claude", limit=10, model=None, timeout=5)
    tool.cmd_review(args)
    assert len(calls) == 1, "each later review would fail the same way"
    assert led.plan_sign_in()["claude"]["failing_since"]


NOW = datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc)


def _facts(**kw) -> brief.Facts:
    hour = {"day": "2026-12-06T05", "status": "ran", "reason": None}
    return brief.Facts(
        since=NOW - timedelta(hours=24),
        now=NOW,
        hours=({**hour, "updated_at": NOW.isoformat()},),
        **kw,
    )


def _row(since: datetime, family: str = "claude") -> dict:
    return {
        "family": family,
        "failing_since": since.isoformat(),
        "failures": 945,
        "detail": SAID,
    }


def test_the_brief_says_the_cause_and_what_brings_it_back() -> None:
    [line] = brief.compose(
        _facts(sign_in=(_row(datetime(2026, 12, 1, 3, 2, tzinfo=timezone.utc)),))
    ).broke
    assert line == (
        "GAGOS cannot sign in to Claude Code since 2026-12-01 03:02 UTC, 5 days "
        "(945 calls refused: Failed to authenticate: OAuth session expired and "
        "could not be refreshed); its writers and reviewer wait until you run "
        "/login in Claude Code."
    )
    [codex] = brief.compose(
        _facts(sign_in=(_row(NOW - timedelta(hours=2), "codex"),))
    ).broke
    assert "sign in to Codex since 2026-12-06 04:00 UTC (" in codex
    assert codex.endswith("until you run codex login.")


def test_the_brief_reads_it_from_the_ledger_and_an_old_ledger_has_none(
    tmp_path,
) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    led.record_plan_call("claude", RuntimeError(SAID))
    [row] = brief.ledger_facts(led.path, NOW - timedelta(days=30))["sign_in"]
    assert row["family"] == "claude" and row["failures"] == 1
    led.record_plan_call("claude", None)
    assert brief.ledger_facts(led.path, NOW)["sign_in"] == ()
    with led._db() as db:
        db.execute("DROP TABLE plan_sign_in")
    assert brief.ledger_facts(led.path, NOW)["sign_in"] == ()


def test_the_doorbell_rings_when_it_starts_and_once_a_day_while_it_lasts() -> None:
    since = NOW - timedelta(hours=1)

    def told(now: datetime) -> dict:
        facts = _facts(sign_in=(_row(since),))
        facts = brief.Facts(**{**facts.__dict__, "now": now})
        return {"broke": list(brief.compose(facts).broke), "waiting": []}

    _, rang, seen = watch.check_brief({}, read=lambda: told(NOW))
    assert [f.title for f in rang] == ["GAGOS: something broke"]
    assert "run /login in Claude Code" in rang[0].detail
    _, again, seen = watch.check_brief(
        seen, read=lambda: told(NOW + timedelta(hours=1))
    )
    assert again == [], "the same outage the same day rings once"
    _, next_day, _ = watch.check_brief(seen, read=lambda: told(NOW + timedelta(days=1)))
    assert [f.title for f in next_day] == ["GAGOS: something broke"]
