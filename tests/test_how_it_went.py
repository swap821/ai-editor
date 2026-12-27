"""How the operator's requests went, read from GAGOS's journal (2026-12-27)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios import config
from aios.api import main as api_main
from aios.api.deps import get_ollama_client
from aios.api.main import app
from aios.application.observability.how_it_went import (
    ANSWERED,
    FAILED,
    JOB,
    QUESTION,
    Request,
    failed,
    read_requests,
)
from aios.core.events import CanonicalEvent
from aios.core.llm import LLMError
from aios.runtime.cortex_bus import CortexBus

# A fake executor and a fake indexer, and no live Ollama.
from tests.test_api import client  # noqa: F401

INDIA = timezone(timedelta(hours=5, minutes=30))
START = datetime(2026, 12, 27, tzinfo=INDIA)
END = START + timedelta(days=1)


def _at(hour: int, minute: int = 0, second: float = 0) -> datetime:
    return START + timedelta(hours=hour, minutes=minute, seconds=second)


@pytest.fixture()
def stores(tmp_path: Path) -> tuple[Path, Path]:
    receipts = tmp_path / "receipts.db"
    with closing(sqlite3.connect(receipts)) as db, db:
        db.execute(
            "CREATE TABLE representative_context_receipts "
            "(request_id TEXT, recorded_at TEXT, receipt_json TEXT)"
        )
    return receipts, tmp_path / "journal.db"


def _receipt(stores, turn: str, when: datetime, scope: str) -> None:
    with closing(sqlite3.connect(stores[0])) as db, db:
        db.execute(
            "INSERT INTO representative_context_receipts VALUES (?, ?, ?)",
            (
                turn,
                when.astimezone(timezone.utc).isoformat(),
                json.dumps({"consent_scope": [scope, "target:local"]}),
            ),
        )


def _journal(stores, turn: str, *lines: tuple[str, datetime, dict]) -> None:
    """Written by the real journal; only its clock is set back."""
    bus = CortexBus(db_path=stores[1])
    for event, when, said in lines:
        utc = when.astimezone(timezone.utc)
        bus.append(
            CanonicalEvent(
                event_type=event,
                phase="narrative",
                status="in_progress",
                trust="advisory",
                source="aios.api.main.sse",
                session_id=turn,
                turn_id=turn,
                payload=said,
                occurred_at=utc.isoformat(),
            )
        )
        with closing(sqlite3.connect(stores[1])) as db, db:
            db.execute(
                "UPDATE cortex_events SET created_at = ? "
                "WHERE id = (SELECT MAX(id) FROM cortex_events)",
                (f"{utc:%Y-%m-%d %H:%M:%S}",),
            )


def _read(stores) -> tuple[Request, ...]:
    return read_requests(*stores, START, END)


def test_an_answer_its_first_word_and_its_end(stores) -> None:
    _receipt(stores, "a", _at(9, 0, 1), "authenticated-chat")
    _journal(
        stores,
        "a",
        ("turn.started", _at(9), {}),
        ("text_chunk", _at(9, 0, 2.6), {"text": "private words"}),
        ("text_chunk", _at(9, 0, 3), {"text": "more of them"}),
        ("turn.completed", _at(9, 0, 7.25), {}),
    )
    assert _read(stores) == (
        Request(
            _at(9), QUESTION, ANSWERED, "", 2.6, took=7.2, way=(("first word", 2.6),)
        ),
    )
    assert "private words" not in repr(_read(stores))


def test_a_failure_stays_one_although_it_is_closed_after_it(stores) -> None:
    said = "Local inference error: Ollama chat failed: timed out. Try again later."
    _receipt(stores, "b", _at(0, 13), "authenticated-forge")
    _journal(
        stores,
        "b",
        ("turn.started", _at(0, 13), {}),
        ("alignment", _at(0, 13, 50), {"text": "what they asked"}),
        ("step", _at(0, 14, 10), {}),
        ("step", _at(0, 15, 1), {}),
        ("turn.failed", _at(0, 17), {"text": said}),
        ("turn.completed", _at(0, 17, 1), {}),
    )
    (request,) = _read(stores)
    assert (request.kind, request.ended, request.took) == (JOB, FAILED, 240)
    assert request.why == "Local inference error: Ollama chat failed: timed out"
    assert request.plainly == "the model took too long"
    assert failed([request, Request(_at(1))]) == (request,)
    assert request.for_a_healer == (
        "a job of my operator failed after 240 s (understood after 50 s, last step "
        "after 121 s): Local inference error: Ollama chat failed: timed out"
    )


def test_one_that_never_got_a_receipt_is_told_too(stores) -> None:
    """The emergency stop refuses a question before anything goes out."""
    _journal(
        stores,
        "c",
        ("turn.started", _at(10), {}),
        ("turn.failed", _at(10, 0, 1), {"text": "The emergency stop is engaged"}),
    )
    assert [r.plainly for r in _read(stores)] == ["the emergency stop was on"]


def test_without_an_ending_it_is_not_called_answered(stores) -> None:
    _receipt(stores, "d", _at(11), "authenticated-chat")
    _journal(stores, "d", ("turn.started", _at(11), {}))
    assert [r.ended for r in _read(stores)] == [""]


def test_only_the_day_by_the_operators_clock_with_an_end_after_midnight(stores) -> None:
    _journal(stores, "before", ("turn.started", _at(-1), {}))
    _journal(stores, "after", ("turn.started", _at(24), {}))
    _journal(
        stores,
        "late",
        ("turn.started", _at(23, 59), {}),
        ("turn.completed", _at(24, 1), {}),
    )
    assert [(r.at, r.ended) for r in _read(stores)] == [(_at(23, 59), ANSWERED)]


def test_what_the_journal_no_longer_has_is_counted_from_the_receipt(stores) -> None:
    _receipt(stores, "e", _at(8), "authenticated-chat")
    assert _read(stores) == (Request(_at(8), QUESTION),)


@pytest.mark.parametrize(
    ("why", "plainly"),
    [
        ("Agent loop detected: the same call", "I did the same thing three times"),
        ("Claude Code: run /login", "a model of yours is signed out"),
        ("You have hit your weekly limit", "your plan was at its limit"),
        ("Internal error: tool_agent.py", "a fault of mine"),
    ],
)
def test_a_failure_in_plain_words(why, plainly) -> None:
    assert Request(_at(1), why=why).plainly.startswith(plainly)


# -- from a real conversation ------------------------------------------------------------


class _Model:
    """The model server; ``answers`` may raise."""

    host = "http://127.0.0.1:11434"

    def __init__(self) -> None:
        self.answers = lambda: iter(["Hello", " there"])

    def list_models(self) -> dict:
        return {"available": True, "models": ["llama3.2:3b"]}

    def stream_chat(self, messages, *, tools=None, model=None):
        yield from self.answers()

    def chat(self, messages, *, tools=None, model=None) -> dict:
        return {"role": "assistant", "content": "Done."}


def test_the_real_chat_and_the_real_work_leave_what_is_read_here(
    client,  # noqa: F811
    monkeypatch,
    tmp_path,
) -> None:
    def timed_out():
        raise LLMError("Ollama chat failed: timed out")
        yield

    model, journal = _Model(), tmp_path / "journal.db"
    app.dependency_overrides[get_ollama_client] = lambda: model
    monkeypatch.setattr(api_main, "_cortex_bus", CortexBus(db_path=journal))
    start = datetime.now(INDIA)

    ask = {"json": {"transcript": "how are you?"}}
    assert "event: done" in client.post("/api/v1/chat", **ask).text
    model.answers = timed_out
    assert "event: error" in client.post("/api/v1/chat", **ask).text
    job = [{"role": "user", "content": [{"text": "write a program that says hello"}]}]
    body = {"messages": job, "modelId": "ollama.llama3.2:3b"}
    assert "event: done" in client.post("/api/generate", json=body).text

    receipts = Path(config.REPRESENTATIVE_CONTEXT_DB_PATH)
    asked = read_requests(receipts, journal, start, datetime.now(INDIA))
    went = [(r.kind, r.ended) for r in asked]
    assert went == [(QUESTION, ANSWERED), (QUESTION, FAILED), (JOB, ANSWERED)]
    assert asked[0].first_word is not None and asked[0].took is not None
    assert asked[1].plainly == "the model took too long"
