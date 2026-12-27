"""GAGOS looks outward once a day, about a weakness of its own (plan step 16, 2026-12-27)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios.core.web_page import Page
from aios.core.web_reader import Reading
from aios.operations import looks_outward as lo
from aios.operations.self_model import GAGOS, OPERATOR, Gap, compose
from tools import gagos_daily as _g
from tools import health_watch as hw

NOW = datetime(2026, 12, 27, 0, 20, tzinfo=timezone(timedelta(hours=5, minutes=30)))
APPLY = Gap(
    "does-not-apply",
    "my writers' answers do not apply as written (6 in 7 days: scheduler.py, files.py "
    "and 2 more)",
    "ledger",
    GAGOS,
    6,
    ("edit 1's SEARCH is not in the file", "edit 2's SEARCH matches 2 places"),
)
TESTS = Gap("untested", "10 of my files have no test", "measures", GAGOS, 4)
HIS = Gap("organ-46", "a second machine is missing", "ledger", OPERATOR, 9)
REST = Gap("friction:other", "refused for other reasons", "ledger", GAGOS, 12)
MODEL = compose([TESTS, HIS, APPLY, REST])
IDEA = {
    "idea": "Check that the search text occurs once before a change is tried.",
    "better_when": "fewer than 2 answers in 7 days do not apply",
    "sources": [["https://a.example/post", "How we edit files"]],
}


@pytest.fixture()
def path(tmp_path):
    return tmp_path / lo.LOOKS


class Reader:
    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    def __call__(self, question, request_id):
        self.asked.append(question)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer)


@pytest.fixture(autouse=True)
def _allowed(monkeypatch):
    monkeypatch.setattr(_g, "cloud_coding_allowed", lambda: (True, ""))


def test_it_asks_about_its_heaviest_own_weakness_once_a_day(path, capsys) -> None:
    reader = Reader([IDEA], [])
    look = _g.outward_hour(MODEL, complete=reader, now=NOW, path=path)
    assert look["key"] == "does-not-apply" and look["ideas"] == [IDEA]
    assert "Check that the search text" in capsys.readouterr().out
    later = NOW + timedelta(hours=5)
    assert _g.outward_hour(MODEL, complete=reader, now=later, path=path) is None
    assert len(reader.asked) == 1
    # The next day it takes the next one, and never the operator's.
    tomorrow = NOW + timedelta(days=1)
    look = _g.outward_hour(MODEL, complete=reader, now=tomorrow, path=path)
    assert look["key"] == "untested"
    third = NOW + timedelta(days=2)
    assert _g.outward_hour(MODEL, complete=reader, now=third, path=path) is None
    assert "every weakness was asked about" in capsys.readouterr().out
    assert lo.choose(MODEL.owned(GAGOS), lo.Looks.read(path).looks, NOW + lo.AGAIN)


def test_what_goes_out_is_the_weakness_with_its_messages_and_nobody(path) -> None:
    reader = Reader([])
    _g.outward_hour(MODEL, complete=reader, now=NOW, path=path)
    (question,) = reader.asked
    said = "my writers' answers do not apply as written (6 times in the last 7 days)"
    assert said in question and "\n- edit 2's SEARCH matches 2 places\n" in question
    assert "scheduler" not in question and "GAGOS" not in question
    assert "newest messages" not in lo.question(TESTS)


def test_without_an_answer_it_tries_again_and_not_for_ever(path, monkeypatch) -> None:
    down = [RuntimeError("limit reached")] * 5
    reader = Reader(*down)
    for hour in range(5):
        now = NOW + timedelta(hours=hour)
        assert _g.outward_hour(MODEL, complete=reader, now=now, path=path) is None
    assert len(reader.asked) == _g.OUTWARD_TRIES
    assert lo.Looks.read(path).looks == ()
    monkeypatch.setenv("AIOS_GAGOS_LOOKS_OUTWARD", "0")
    tomorrow = NOW + timedelta(days=1)
    assert _g.outward_hour(MODEL, complete=reader, now=tomorrow, path=path) is None
    monkeypatch.delenv("AIOS_GAGOS_LOOKS_OUTWARD")
    monkeypatch.setattr(_g, "cloud_coding_allowed", lambda: (False, "local only"))
    assert _g.outward_hour(MODEL, complete=reader, now=tomorrow, path=path) is None
    assert len(reader.asked) == _g.OUTWARD_TRIES


def _reading(*ideas) -> Reading:
    reading = Reading("?", ask=None, read=None, now=NOW)
    reading.pages["page 1"] = Page("https://a.example/post", "How we edit files", "...")
    reading.said = {"ideas": list(ideas), "search_for": ""}
    return reading


def test_an_idea_needs_a_page_and_a_sign_that_it_helped() -> None:
    good = {
        "idea": " Look \n twice. ",
        "better_when": "2 fewer",
        "rests_on": ["Page 1"],
    }
    assert lo.taken(_reading(good)) == [
        {
            "idea": "Look twice.",
            "better_when": "2 fewer",
            "sources": [("https://a.example/post", "How we edit files")],
        }
    ]
    for poor in (
        {**good, "rests_on": ["page 7"]},
        {**good, "rests_on": ["search"]},
        {**good, "better_when": " "},
        {**good, "idea": "word " * 100},
    ):
        assert lo.taken(_reading(poor)) == []
    assert len(lo.taken(_reading(good, good, good))) == 2
    assert lo.taken(_reading()) == []


def test_the_reader_goes_through_the_gateway_as_one_call(monkeypatch) -> None:
    seen = {}

    def governed(provider, purpose):
        seen["purpose"] = purpose
        return lambda prompt, system, request_id: provider.complete(
            prompt, system=system
        )

    def read_up(question, *, rules, form, ask):
        assert (rules, form) == (lo.idea_rules, lo.IDEAS_FORM)
        assert ask.keywords == {"model": _g.OUTWARD_MODEL}
        return _reading({"idea": "I", "better_when": "B", "rests_on": ["page 1"]})

    monkeypatch.setattr(_g, "_governed", governed)
    monkeypatch.setattr(
        _g, "note_plan_call", lambda which, exc: seen.update({which: exc})
    )
    monkeypatch.setattr("aios.core.web_reader.read_up", read_up)
    monkeypatch.setattr("aios.core.plan_cli.claude_executable", lambda: "claude-bin")
    answer = json.loads(_g.outward_completer()("a question", "gagos:outward:1"))
    assert [one["idea"] for one in answer] == ["I"]
    assert seen == {"purpose": _g.OUTWARD_PURPOSE, "claude": None}


def test_the_morning_tells_it_with_its_pages(tmp_path, monkeypatch) -> None:
    from aios.api.routes import gagos_tasks

    path = tmp_path / lo.LOOKS
    old = {"at": (NOW - timedelta(days=2)).isoformat(), "key": "x", "weakness": "w"}
    new = {"at": NOW.isoformat(), "key": "y", "weakness": APPLY.what, "ideas": [IDEA]}
    lo.Looks(path).added(old).added(new).write()
    morning = NOW + timedelta(hours=7)
    monkeypatch.setattr(gagos_tasks, "three", lambda day: [{"text": "1", "proof": []}])
    first, idea = gagos_tasks.yesterday(morning, tmp_path / "ledger.db")
    assert first["text"] == "1"
    assert "do not apply as written (6 times in the last 7 days)" in idea["text"]
    assert IDEA["idea"] in idea["text"] and IDEA["better_when"] in idea["text"]
    assert idea["proof"] == ["1. a.example: How we edit files\nhttps://a.example/post"]
    # The notification has room for one line about it, however many ideas there are.
    _, (rung,), _ = hw.check_morning(
        {}, read=lambda at: [first, idea, idea], now=morning
    )
    assert rung.detail == "1\nI read about an idea to improve myself."


def test_a_look_without_an_idea_is_said_and_not_rung() -> None:
    (said,) = lo.sentences([{"weakness": "w (3 in 7 days: a.py)", "ideas": []}])
    assert "Nothing I read fits me." in said["text"] and "a.py" not in said["text"]
    assert said["short"] == "" and said["proof"]


def test_a_broken_file_of_looks_is_a_fresh_start(path) -> None:
    for broken in ("", "{", "[]", '{"looks": 1}'):
        path.write_text(broken, encoding="utf-8")
        assert lo.Looks.read(path).looks == ()
    look = {"at": NOW.isoformat(), "key": "k", "weakness": "w", "ideas": []}
    kept = lo.Looks(path)
    for _ in range(lo.KEPT + 5):
        kept = kept.added(look)
    kept.write()
    assert len(lo.Looks.read(path).looks) == lo.KEPT


def test_the_hour_gives_it_this_hours_picture_of_itself() -> None:
    source = (Path(_g.__file__).parent / "gagos_daily_parts/day.py").read_text(
        encoding="utf-8"
    )
    assert source.index("picture = _g.self_model_hour") < source.index(
        "_g.outward_hour(picture)"
    )
