"""When delivery is held for a reviewer that cannot judge, the doorbell says so.

2026-12-09 to 12-12 Codex judged every change of GAGOS's, and every one of
them waited three days for Claude Code's review: Claude Code was at its
plan's weekly limit, and since #847 each change needs both reviewers to
accept it. The brief said "Claude Code has been at your plan's usage limit"
and, apart, "GAGOS's changes have waited more than 6 hours to be judged",
never that the one held the other, or until when. The operator's decision
(2026-12-12): keep both reviewers required, and have the doorbell say plainly
that delivery is held, why, and until when.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aios.application.observability import brief
from aios.maintenance import daily_work as dw
from tools import health_watch as watch

NOW = datetime(2026, 12, 11, 17, 14, tzinfo=timezone.utc)
MADE = datetime(2026, 12, 8, 19, 5, tzinfo=timezone.utc)
#: What each plan CLI said in GAGOS's hours of 2026-12-09.
CLAUDE_SAID = (
    "Claude Code is at a usage limit: You've hit your weekly limit · resets "
    "Dec 12, 9:30pm (Asia/Kolkata) · out of usage credits"
)
CODEX_SAID = (
    "ERROR: You’ve hit your usage limit. Upgrade to Pro "
    "(https://chatgpt.com/explore/pro), visit https://chatgpt.com/settings/usage "
    "to purchase more credits or try again at 10:22 PM."
)


def _limit(family: str, said: str) -> dict:
    return {
        "family": family,
        "limited_since": (NOW - timedelta(days=2)).isoformat(),
        "last_limited_at": (NOW - timedelta(minutes=20)).isoformat(),
        "calls": 40,
        "detail": said,
    }


def _facts(*, reviewed: str | None, **kw) -> brief.Facts:
    return brief.Facts(
        since=NOW - timedelta(hours=24),
        now=NOW,
        hours=(
            {
                "day": "2026-12-11T16",
                "status": "ran",
                "reason": None,
                "updated_at": NOW.isoformat(),
            },
        ),
        unjudged=(
            {
                "rel": "tests/test_bandit_gate.py",
                "created_at": MADE.isoformat(),
                "reviewed": reviewed,
            },
        ),
        **kw,
    )


def _stall(facts: brief.Facts) -> str:
    [line] = [b for b in brief.compose(facts).broke if "to be judged" in b]
    return line


def test_a_wait_held_by_a_limited_reviewer_says_so_and_until_when() -> None:
    line = _stall(_facts(reviewed="codex", limits=(_limit("claude", CLAUDE_SAID),)))
    assert line == (
        "GAGOS's changes have waited more than 6 hours to be judged (the oldest, "
        "test_bandit_gate.py, since 2026-12-08 19:05 UTC). Delivery is held: "
        "every change needs Claude Code and Codex to accept it, and Claude Code "
        "is at your plan's usage limit (resets Dec 12, 9:30pm (Asia/Kolkata))."
    )


def test_codex_says_when_in_its_own_words() -> None:
    line = _stall(_facts(reviewed="claude", limits=(_limit("codex", CODEX_SAID),)))
    assert line.endswith(
        "and Codex is at your plan's usage limit (try again at 10:22 PM)."
    )


def test_both_out_names_both() -> None:
    line = _stall(
        _facts(
            reviewed=None,
            limits=(_limit("claude", CLAUDE_SAID), _limit("codex", CODEX_SAID)),
        )
    )
    assert "Claude Code is at your plan's usage limit (resets" in line
    assert "; Codex is at your plan's usage limit (try again at 10:22 PM)." in line


def test_a_reviewer_that_cannot_sign_in_holds_it_too() -> None:
    sign_in = {
        "family": "claude",
        "failing_since": (NOW - timedelta(days=1)).isoformat(),
        "failures": 9,
        "detail": "Failed to authenticate: OAuth session expired",
    }
    line = _stall(_facts(reviewed="codex", sign_in=(sign_in,)))
    assert line.endswith(
        "and Claude Code cannot sign in until you run /login in Claude Code."
    )


def test_a_limit_without_its_time_says_until_it_lifts() -> None:
    line = _stall(
        _facts(
            reviewed="codex", limits=(_limit("claude", "You've hit your weekly limit"),)
        )
    )
    assert line.endswith(
        "and Claude Code is at your plan's usage limit, until it lifts."
    )


def test_a_limited_reviewer_that_already_judged_it_is_not_the_hold() -> None:
    line = _stall(_facts(reviewed="codex", limits=(_limit("codex", CODEX_SAID),)))
    assert line.endswith("since 2026-12-08 19:05 UTC).")
    assert "held" not in line


def test_with_every_reviewer_able_the_wait_is_said_as_before() -> None:
    assert _stall(_facts(reviewed="codex")) == (
        "GAGOS's changes have waited more than 6 hours to be judged "
        "(the oldest, test_bandit_gate.py, since 2026-12-08 19:05 UTC)."
    )


def test_the_brief_reads_who_has_judged_each_change_from_the_ledger(tmp_path) -> None:
    led = dw.DailyLedger(tmp_path / "l.db")
    finding = dw.Finding(
        rel="tests/test_bandit_gate.py", rule="F401", warnings=((3, 1, "x"),)
    )
    pid = led.record_proposal(
        finding,
        base_text="import pytest\n",
        base_commit="c" * 40,
        model="gpt-6-luna",
        new_text="\n",
        verdict=None,
    )
    with led._db() as db:
        db.execute(
            "UPDATE proposals SET status = 'proposed' WHERE proposal_id = ?", (pid,)
        )
    led.record_review(
        pid, "codex", model="gpt-6.2-astra", verdict="accept", reason="unused"
    )
    [row] = brief.ledger_facts(led.path, NOW - timedelta(days=30))["unjudged"]
    assert row["rel"] == "tests/test_bandit_gate.py"
    assert row["reviewed"] == "codex"
    assert brief.Facts(since=NOW, now=NOW).required_reviewers == dw.REQUIRED_REVIEWERS


def test_the_doorbell_rings_once_for_the_hold() -> None:
    def told(now: datetime) -> dict:
        facts = _facts(reviewed="codex", limits=(_limit("claude", CLAUDE_SAID),))
        facts = brief.Facts(**{**facts.__dict__, "now": now})
        return {"broke": list(brief.compose(facts).broke), "waiting": []}

    _, rang, seen = watch.check_brief({}, read=lambda: told(NOW))
    assert any("Delivery is held" in f.detail for f in rang)
    _, again, _ = watch.check_brief(seen, read=lambda: told(NOW + timedelta(hours=1)))
    assert again == [], "the same hold, an hour later, rings once"
