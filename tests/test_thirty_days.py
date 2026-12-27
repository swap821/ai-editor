"""The operator's thirty days: useful on 20 of 30, in their own word (from 2027-01-08)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone

import pytest

from aios import config
from aios.api.routes import gagos_tasks
from aios.application.observability import thirty_days as td
from aios.application.observability.how_it_went import Request

# Its app, signed in, with stores of its own.
from tests.test_gagos_brief import brief_env  # noqa: F401
from tests.test_api import client  # noqa: F401

FIRST = td.BEGIN


def _day(n: int) -> date:
    return FIRST + timedelta(days=n)


def test_before_the_first_day_is_over_nobody_counts() -> None:
    assert td.count({FIRST}, {}, date(2026, 12, 27)) is None
    assert td.count({FIRST}, {}, FIRST) is None


def test_their_yes_counts_and_a_day_without_use_does_not() -> None:
    used = {_day(0), _day(1), _day(3)}
    stands = td.count(used, {_day(0): True, _day(1): False}, _day(4))
    assert stands == td.ThirtyDays(over=4, useful=(_day(0),), ask=_day(3))
    assert td.line(stands) == {
        "text": "Day 4 of 30: I was useful to you on 1 so far. The goal is 20.",
        "proof": ["The days you said yes to: 8 January"],
    }


def test_only_a_day_they_used_it_and_can_still_remember_is_asked_about() -> None:
    assert td.count({_day(0)}, {}, _day(8)).ask is None
    assert td.count({_day(1)}, {}, _day(8)).ask == _day(1)
    assert td.count(set(), {}, _day(8)).ask is None


def test_after_ten_days_with_fewer_than_five_it_says_what_was_agreed() -> None:
    four = {_day(n): True for n in range(4)}
    assert td.line(td.count(set(), four, _day(10)))["text"] == (
        "After 10 days I was useful to you on 4. We agreed on this: stop building, and "
        "find out why."
    )
    assert "find out why" not in td.line(td.count(set(), four, _day(9)))["text"]
    five = {_day(n): True for n in range(5)}
    assert "find out why" not in td.line(td.count(set(), five, _day(10)))["text"]


def test_the_thirty_days_end() -> None:
    all_of_them = {_day(n): True for n in range(40)}
    stands = td.count(set(), all_of_them, _day(45))
    assert (stands.over, len(stands.useful)) == (30, 30)
    assert td.line(stands)["text"].startswith("The 30 days are over.")


def test_the_question_names_the_day() -> None:
    assert td.question(_day(0), _day(1))["text"] == "Was I useful to you yesterday?"
    asked = td.question(_day(0), _day(3))
    assert asked["text"] == "Was I useful to you on Friday, 8 January?"
    assert (asked["kind"], asked["id"]) == ("useful", "2027-01-08")


def test_the_last_word_counts_and_a_closed_record_keeps_its_answers(tmp_path) -> None:
    def record(name: str, *said: str) -> None:
        with closing(sqlite3.connect(tmp_path / name)) as db, db:
            db.execute(
                "CREATE TABLE tamper_audit_trail "
                "(entry_id INTEGER PRIMARY KEY, actor TEXT, action_payload TEXT)"
            )
            for payload in said:
                db.execute(
                    "INSERT INTO tamper_audit_trail (actor, action_payload) "
                    "VALUES ('operator', ?)",
                    (payload,),
                )

    record("aios_audit.sealed-2027-01-09T080000.db", td.as_said(_day(0), True))
    record(
        "aios_audit.db",
        td.as_said(_day(1), True),
        td.as_said(_day(1), False),
        '{"useful_day": "not a day", "useful": true}',
    )
    assert td.answers(tmp_path / "aios_audit.db") == {_day(0): True, _day(1): False}


# -- through the app ----------------------------------------------------------------------


@pytest.fixture()
def begun(monkeypatch):
    """The thirty days began two days ago, and they asked GAGOS something yesterday."""
    today = datetime.now().astimezone().date()
    monkeypatch.setattr(td, "BEGIN", today - timedelta(days=2))
    asked = datetime.now(timezone.utc).astimezone() - timedelta(days=1)
    monkeypatch.setattr(td, "read_requests", lambda *a: (Request(asked),))
    return today - timedelta(days=1)


def _brief(client) -> dict:  # noqa: F811
    since = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    answer = client.get("/api/gagos/brief", params={"since": since})
    assert answer.status_code == 200, answer.text
    return answer.json()["brief"]


def test_the_morning_after_it_is_asked_and_their_answer_counts(
    brief_env,  # noqa: F811
    begun,
) -> None:
    (asked,) = [q for q in _brief(brief_env)["questions"] if q["kind"] == "useful"]
    assert asked == td.question(begun, begun + timedelta(days=1))
    said = brief_env.post(
        "/api/gagos/useful-day", json={"day": asked["id"], "useful": True}
    )
    assert said.status_code == 200, said.text
    assert said.json()["line"].startswith(
        "Day 2 of 30: I was useful to you on 1 so far."
    )
    after = _brief(brief_env)
    assert [q for q in after["questions"] if q["kind"] == "useful"] == []
    told = [sentence["text"] for sentence in after["yesterday"]]
    assert said.json()["line"] in told
    with closing(sqlite3.connect(config.AUDIT_DB_PATH)) as db:
        actor, payload = db.execute(
            "SELECT actor, action_payload FROM tamper_audit_trail "
            "ORDER BY entry_id DESC LIMIT 1"
        ).fetchone()
    assert (actor, payload) == ("operator", td.as_said(begun, True))


@pytest.mark.parametrize("off", [-3, 1, 2])
def test_a_day_that_is_not_over_or_not_one_of_them_is_not_judged(
    brief_env,  # noqa: F811
    begun,
    off,
) -> None:
    day = (begun + timedelta(days=off)).isoformat()
    said = brief_env.post("/api/gagos/useful-day", json={"day": day, "useful": True})
    assert said.status_code == 422


def test_only_the_operator_may_say_it(client, begun) -> None:  # noqa: F811
    client.cookies.clear()
    said = client.post(
        "/api/gagos/useful-day", json={"day": begun.isoformat(), "useful": True}
    )
    assert said.status_code in (401, 403)


def test_the_doorbell_does_not_ring_for_it(monkeypatch) -> None:
    """The first watch after midnight would wake them with it."""
    from tools import health_watch

    seen = {}

    def gather(**kwargs):
        seen.update(kwargs)
        return gagos_tasks.gagos_brief.Brief(since="s", now="n")

    monkeypatch.setattr(gagos_tasks.gagos_brief, "gather", gather)
    health_watch.gagos_brief()
    assert "was_it_useful" not in seen
