"""A usage limit named by its hours is a usage limit, and the doorbell says it.

2026-12-08 Claude Code began naming its plan's session limit by its hours:
"You've hit your 5-hour limit · resets 2:50pm · out of usage credits". In
GAGOS's 08:50 UTC hour 12 calls (7 writers, 3 agents, 2 reviews) failed with
it. ``is_usage_limit_error`` knew only a session, weekly, daily, usage or
monthly limit, so the 09:50 hour counted the Claude writers as refused instead
of resting, the reviewer reported a plain exit, and the doorbell said nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aios.application.observability import brief
from aios.core.model_availability import (
    is_model_unavailable_error,
    is_usage_limit_error,
    needs_sign_in,
)
from aios.maintenance import daily_work as dw
from tools import health_watch as watch

#: The exact text of GAGOS's 08:50 UTC hour, 2026-12-08.
SAID = (
    "Claude Code exited 1: You've hit your 5-hour limit · resets 2:50pm "
    "(Asia/Kolkata) · out of usage credits"
)
#: Every phrase recognised before.
KNOWN = (
    "Claude Code exited 1: You've hit your session limit · resets 10:20pm",
    "You've hit your weekly limit",
    "You've hit your daily limit",
    "You've hit your usage limit",
    "You've hit your monthly limit",
    "codex: usageLimitExceeded",
    "usage limit exceeded",
)


def test_the_real_message_is_a_usage_limit_and_only_that() -> None:
    assert is_usage_limit_error(SAID)
    assert is_usage_limit_error(RuntimeError(SAID))
    assert is_usage_limit_error("You've hit your 1-hour limit")
    assert is_usage_limit_error("You've hit your 24 hour limit")
    assert not needs_sign_in(SAID)
    assert not is_model_unavailable_error(SAID)


def test_every_phrase_it_knew_is_still_a_usage_limit() -> None:
    for said in KNOWN:
        assert is_usage_limit_error(said), said


def test_no_other_failure_becomes_a_usage_limit() -> None:
    for said in (
        "Claude Code exited 1: model refused",
        "provider outage: HTTP 503 Service Unavailable",
        "You have used all available credits",
        "spending limit reached for this account",
        "Failed to authenticate: OAuth session expired and could not be refreshed",
        "Not logged in · Please run /login",
        "context window limit of 200000 tokens",
        "rate limit: 5 requests per hour",
    ):
        assert not is_usage_limit_error(said), said


def test_the_workshop_counts_a_limited_writer_as_resting_not_refused(
    tmp_path,
) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    finding = dw.Finding(
        rel="frontend/src/a.js", rule="no-unused-vars", warnings=((1, 1, "x"),)
    )
    led.record_proposal(
        finding,
        base_text="x\n",
        base_commit="c" * 40,
        model="claude-sonnet-5-5",
        new_text=None,
        verdict=None,
        refusal=f"model call failed: {SAID}",
    )
    models = ["claude-sonnet-5-5"]
    assert led.resting_writers(models) == models
    assert led.refused_writers(models) == []


def test_the_ledger_keeps_since_when_and_an_answer_clears_it(tmp_path) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    led.record_plan_call("claude", RuntimeError(SAID))
    first = led.plan_limit()["claude"]["limited_since"]
    led.record_plan_call("claude", RuntimeError(SAID))
    led.record_plan_call("claude", RuntimeError("model refused"))  # not this record's
    row = led.plan_limit()["claude"]
    assert row["limited_since"] == first and row["calls"] == 2
    assert "5-hour limit" in row["detail"]
    assert led.plan_sign_in().get("claude", {}).get("failing_since") is None
    led.record_plan_call("claude", None)
    assert led.plan_limit() == {}


def test_a_sign_in_failure_is_not_a_limit(tmp_path) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    led.record_plan_call("claude", RuntimeError("Failed to authenticate: OAuth"))
    assert led.plan_limit() == {}
    assert led.plan_sign_in()["claude"]["failing_since"]


NOW = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)


def _facts(**kw) -> brief.Facts:
    hour = {"day": "2026-12-08T08", "status": "ran", "reason": None}
    return brief.Facts(
        since=NOW - timedelta(hours=24),
        now=NOW,
        hours=({**hour, "updated_at": NOW.isoformat()},),
        **kw,
    )


def _row(since: datetime, last: datetime | None = None, family: str = "claude"):
    return {
        "family": family,
        "limited_since": since.isoformat(),
        "last_limited_at": (last or since).isoformat(),
        "calls": 12,
        "detail": SAID,
    }


def test_the_brief_says_since_when_and_that_it_lifts_by_itself() -> None:
    since = datetime(2026, 12, 8, 8, 52, tzinfo=timezone.utc)
    [line] = brief.compose(_facts(limits=(_row(since),))).broke
    assert line == (
        "Claude Code has been at your plan's usage limit since 2026-12-08 08:52 UTC "
        "(You've hit your 5-hour limit · resets 2:50pm (Asia/Kolkata) · out of "
        "usage credits); GAGOS's work on it rests until the limit lifts."
    )
    [codex] = brief.compose(_facts(limits=(_row(since, family="codex"),))).broke
    assert codex.startswith("Codex has been at your plan's usage limit since")


def test_a_limit_last_met_long_ago_is_not_said() -> None:
    long_ago = NOW - brief.LIMIT_FRESH - timedelta(minutes=1)
    assert brief.compose(_facts(limits=(_row(long_ago),))).broke == ()


def test_the_brief_reads_it_from_the_ledger_and_an_old_ledger_has_none(
    tmp_path,
) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    led.record_plan_call("claude", RuntimeError(SAID))
    [row] = brief.ledger_facts(led.path, NOW - timedelta(days=30))["limits"]
    assert row["family"] == "claude" and row["calls"] == 1
    led.record_plan_call("claude", None)
    assert brief.ledger_facts(led.path, NOW)["limits"] == ()
    with led._db() as db:
        db.execute("DROP TABLE plan_limit")
    assert brief.ledger_facts(led.path, NOW)["limits"] == ()


def test_the_doorbell_rings_once_when_the_limit_starts() -> None:
    since = NOW - timedelta(minutes=40)

    def told(now: datetime, last: datetime) -> dict:
        facts = _facts(limits=(_row(since, last),))
        facts = brief.Facts(**{**facts.__dict__, "now": now})
        return {"broke": list(brief.compose(facts).broke), "waiting": []}

    _, rang, seen = watch.check_brief({}, read=lambda: told(NOW, NOW))
    assert [f.title for f in rang] == ["GAGOS: something broke"]
    assert "usage limit" in rang[0].detail
    later = NOW + timedelta(hours=1)
    _, again, _ = watch.check_brief(seen, read=lambda: told(later, later))
    assert again == [], "the same limit, met again an hour later, rings once"
