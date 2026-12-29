"""Yesterday in three sentences, each with its proof (plan step 13, 2026-12-27)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios.application.observability.how_it_went import JOB, QUESTION, Request
from aios.application.observability.yesterday import Day, read_day, three
from aios.maintenance.daily_work import DailyLedger
from tests.test_gagos_brief import brief_env  # noqa: F401 - the route, isolated
from tools import health_watch as hw

INDIA = timezone(timedelta(hours=5, minutes=30))
MORNING = datetime(2026, 12, 27, 7, 0, tzinfo=INDIA)
START = datetime(2026, 12, 26, tzinfo=INDIA)


def _at(hour: int, minute: int = 0) -> datetime:
    return START + timedelta(hours=hour, minutes=minute)


def _said(**day) -> list[str]:
    return [sentence["text"] for sentence in three(Day(start=START, **day))]


def test_a_day_without_anything_is_told_as_it_was() -> None:
    assert _said() == [
        "Nothing broke that I know of.",
        "None of my hours ran.",
        "You did not talk to me.",
    ]


def test_a_day_the_laptop_slept_is_told_as_that() -> None:
    broke, mine, _ = three(Day(start=START, awake=False))
    assert mine["text"] == "The laptop slept all day, and so did I."
    assert broke["proof"] == ["My health watch did not run that day."]


def test_what_broke_comes_first_and_every_sentence_has_its_proof() -> None:
    day = Day(
        start=START,
        trouble=(
            (_at(9, 5), "GAGOS's hourly job was silent. It is back."),
            (_at(18), "CI failed on master: CI"),
        ),
        hours=((_at(1, 20), "ran"), (_at(2, 20), "blocked")),
        changes=(("gd-1", "delivered"), ("gd-2", "rejected"), ("gd-3", "refused")),
        delivered=("#981", "#982"),
        merged=("#981",),
        requests=(
            Request(_at(10), QUESTION, "answered", first_word=2.61, took=9.0),
            Request(_at(10, 4), QUESTION, "failed", "It timed out", took=60.2),
            Request(_at(11), JOB),
        ),
        answered=(("gt-1", _at(12)),),
    )
    broke, mine, together = three(day)
    assert broke["text"] == (
        "At 09:05 my watch rang: GAGOS's hourly job was silent. "
        "It rang 1 more time for trouble."
    )
    assert broke["proof"][1] == "18:00 CI failed on master: CI"
    assert mine["text"] == (
        "I delivered #981 and #982; of my 3 changes, 1 rejected by a reviewer "
        "and 1 refused before review."
    )
    assert mine["proof"] == [
        "Hours that ran: 1 (01:20)",
        "My changes: gd-1, gd-2, gd-3",
    ]
    assert together["text"] == (
        "You asked me 2 questions, gave me 1 job, said yes to 1 question of mine "
        "and merged #981 of mine. 1 of your 3 requests failed, the first at 10:04: "
        "the model took too long."
    )
    assert together["proof"][:2] == [
        "Your questions: 10:00 answered, first word after 2.6 s; "
        "10:04 failed after 60 s (It timed out)",
        "Your jobs: 11:00 no ending",
    ]


def test_one_request_that_failed_and_a_long_wait_are_said_plainly() -> None:
    lost = Request(_at(0, 13), JOB, "failed", "Ollama timed out", took=240.3)
    assert _said(requests=(lost,))[2] == (
        "You gave me 1 job. It failed: the model took too long."
    )
    slow = Request(_at(9), QUESTION, "answered", first_word=14.2, took=20.0)
    assert _said(requests=(slow,))[2] == (
        "You asked me 1 question. The longest wait for a first word was 14 seconds."
    )


@pytest.mark.parametrize(
    ("day", "told"),
    [
        (
            {"changes": (("gd-1", "rejected"), ("gd-2", "refused"))},
            "I wrote 2 changes and delivered none: 1 rejected by a reviewer and "
            "1 refused before review.",
        ),
        ({"changes": (("gd-1", "proposed"),)}, "I wrote 1 change and delivered none."),
        (
            {"hours": ((_at(1), "ran"), (_at(2), "ran"))},
            "My hour ran 2 times, and I wrote no code.",
        ),
        (
            {"delivered": ("#9",), "changes": (("gd-1", "delivered"),)},
            "I delivered #9.",
        ),
    ],
)
def test_its_own_work_is_never_dressed_up(day, told) -> None:
    assert _said(**day)[1] == told


# -- from the stores --------------------------------------------------------------


@pytest.fixture()
def stores(tmp_path):
    ledger = DailyLedger(tmp_path / "ledger.db")
    receipts = tmp_path / "receipts.db"
    with sqlite3.connect(receipts) as db:
        db.execute(
            "CREATE TABLE representative_context_receipts "
            "(request_id TEXT, recorded_at TEXT, receipt_json TEXT)"
        )
    log = tmp_path / "health_watch.jsonl"
    log.write_text("", encoding="utf-8")
    return ledger, receipts, log


def _asked(receipts: Path, when: datetime, scope: str) -> None:
    with sqlite3.connect(receipts) as db:
        db.execute(
            "INSERT INTO representative_context_receipts VALUES (?, ?, ?)",
            (
                when.isoformat(),
                when.astimezone(timezone.utc).isoformat(),
                json.dumps({"consent_scope": [scope, "target:local"]}),
            ),
        )


def _rang(log: Path, when: datetime, *found: tuple[str, str]) -> None:
    run = {
        "ts": when.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "findings": [{"kind": "x", "title": t, "detail": d} for t, d in found],
    }
    with log.open("a", encoding="utf-8") as lines:
        lines.write(json.dumps(run) + "\n")


def _read(stores) -> Day:
    ledger, receipts, log = stores
    return read_day(
        MORNING,
        ledger_db=ledger.path,
        receipts_db=receipts,
        journal_db=receipts.with_name("journal.db"),
        watch_log=log,
        record_db=log.with_name("record.db"),
    )


def test_the_day_is_the_operators_not_the_one_of_the_stores(stores) -> None:
    """Their midnight is 18:30 in the stores, which write UTC."""
    _, receipts, _ = stores
    for when in (_at(-1), _at(0), _at(23, 59), _at(24)):
        _asked(receipts, when, "authenticated-chat")
    _asked(receipts, _at(12), "authenticated-forge")
    day = _read(stores)
    asked = [(f"{r.at:%H:%M}", r.kind) for r in day.requests]
    assert asked == [("00:00", QUESTION), ("12:00", JOB), ("23:59", QUESTION)]


def test_what_it_signed_that_day_is_part_of_its_proof(stores) -> None:
    *_, log = stores
    assert _read(stores).signed is None
    with sqlite3.connect(log.with_name("record.db")) as db:
        db.execute(
            "CREATE TABLE tamper_audit_trail "
            "(entry_id INTEGER PRIMARY KEY, actor TEXT, timestamp TEXT)"
        )
        for who, when in (
            ("gagos", _at(-1)),
            ("gagos", _at(1)),
            ("operator", _at(2)),
            ("gagos", _at(3)),
            ("gagos", _at(24)),
        ):
            utc = when.astimezone(timezone.utc).isoformat()
            db.execute(
                "INSERT INTO tamper_audit_trail (actor, timestamp) VALUES (?, ?)",
                (who, utc),
            )
    day = _read(stores)
    assert day.signed == (2, 4)
    assert three(day)[1]["proof"][-1] == "Signed in the record: lines 2 to 4"


def test_trouble_is_told_and_what_only_waits_is_not(stores) -> None:
    *_, log = stores
    _rang(log, _at(-2), ("GAGOS: something broke", "The day before."))
    _rang(log, _at(8), ("GAGOS: waiting on you", "Pull request #1 is ready."))
    _rang(
        log,
        _at(9),
        ("GAGOS: something broke", "The hour failed. https://x.example/1"),
        ("CI failed on master: CI", "failure at 7fec https://x.example/2"),
    )
    log.open("a", encoding="utf-8").write('{"findings": [{"cut off\n')
    assert [what for _, what in _read(stores).trouble] == [
        "The hour failed.",
        "CI failed on master: CI",
    ]


def test_the_watch_tells_whether_the_laptop_slept(stores) -> None:
    *_, log = stores
    for when in (_at(-3), _at(24, 10)):
        _rang(log, when)
    assert not _read(stores).awake, "it ran the evening before and this morning only"
    _rang(log, _at(23, 40))
    assert _read(stores).awake


def test_missing_stores_are_an_empty_day_and_a_broken_one_is_not(tmp_path) -> None:
    names = ["ledger_db", "receipts_db", "journal_db", "watch_log", "record_db"]
    nowhere = dict.fromkeys(names, tmp_path / "no")
    assert read_day(MORNING, **nowhere).awake, "without a watch, nothing says it slept"
    assert _said_of(read_day(MORNING, **nowhere))[2] == "You did not talk to me."
    broken = tmp_path / "broken.db"
    broken.write_text("not a database, and long enough to be read as one" * 40)
    with pytest.raises(sqlite3.DatabaseError):
        read_day(MORNING, **{**nowhere, "ledger_db": broken})


def _said_of(day: Day) -> list[str]:
    return [sentence["text"] for sentence in three(day)]


# -- where it is told ---------------------------------------------------------------


def test_the_face_gets_it_with_the_first_look_of_a_day(brief_env, monkeypatch) -> None:  # noqa: F811
    from aios.api.routes import gagos_tasks

    told = [{"text": "I ran.", "proof": ["09:12"]}]
    monkeypatch.setattr(gagos_tasks, "yesterday", lambda now, ledger_db: told)

    def brief(since: datetime) -> dict:
        answer = brief_env.get("/api/gagos/brief", params={"since": since.isoformat()})
        return answer.json()["brief"]

    now = datetime.now().astimezone()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    assert brief(midnight - timedelta(minutes=1))["yesterday"] == told
    assert brief(now)["yesterday"] == []

    def unreadable(*_):
        raise sqlite3.DatabaseError("malformed")

    monkeypatch.setattr(gagos_tasks, "yesterday", unreadable)
    assert brief(midnight - timedelta(days=2))["yesterday"] == []


def test_the_morning_rings_once_and_only_in_the_morning() -> None:
    told = [{"text": "One."}, {"text": "Two."}]

    def morning(seen: dict, hour: int, day: int = 27):
        now = datetime(2026, 12, day, hour, 10, tzinfo=INDIA)
        return hw.check_morning(seen, read=lambda at: told, now=now)

    assert morning({}, 5)[1] == [] and morning({}, 12)[1] == []
    _, (rung,), seen = morning({}, 6)
    assert (rung.title, rung.detail) == ("Good morning", "One.\nTwo.")
    assert morning(seen, 7)[1] == []
    assert len(morning(seen, 8, day=28)[1]) == 1


def test_route_counts_the_laptops_day_when_the_offset_changes(stores, monkeypatch):
    from aios.api.routes import gagos_tasks
    from aios.application.observability import how_it_went

    before = timezone(timedelta(hours=-5))
    after = timezone(timedelta(hours=-4))
    change = datetime(2026, 3, 8, 7, tzinfo=timezone.utc)

    class LaptopTime(datetime):
        def astimezone(self, tz=None):
            if tz is not None:
                return super().astimezone(tz)
            if self.tzinfo is None:
                tz = before if self < datetime(2026, 3, 8, 2) else after
                return self.replace(tzinfo=tz)
            utc = super().astimezone(timezone.utc)
            return super().astimezone(before if utc < change else after)

    ledger, receipts, _ = stores
    monkeypatch.setattr(gagos_tasks.config, "REPRESENTATIVE_CONTEXT_DB_PATH", receipts)
    for hour, minute in ((4, 59), (5, 0), (12, 0)):
        _asked(
            receipts,
            datetime(2026, 3, 8, hour, minute, tzinfo=timezone.utc),
            "authenticated-chat",
        )
    monkeypatch.setattr(how_it_went, "datetime", LaptopTime)
    morning = LaptopTime(2026, 3, 9, 11, tzinfo=timezone.utc)
    assert gagos_tasks.counted_yesterday(morning, ledger.path)[2] == {
        "text": "You asked me 2 questions.",
        "proof": ["Your questions: 00:00 no ending; 08:00 no ending"],
    }
