"""How the operator's own requests went: answered or not, and how long they waited.

Until 2026-12-27 GAGOS counted that its operator had asked, never whether an answer
came: "You asked me 3 questions" was told the same way when all three had failed. The
journal knew it all along. Each request leaves its beginning, its first word and its
end there, and nobody read them: of the 56 requests of October to December, 8 had
failed and 25 had no ending.

What was asked and what was answered is never read here, only when, how long, and
GAGOS's own words for what went wrong.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

QUESTION, JOB = "question", "job"
ANSWERED, FAILED = "answered", "failed"
#: What a receipt of the operator's request is for (its consent scope).
_SCOPES = {"authenticated-forge": JOB, "authenticated-chat": QUESTION}
#: The journal's lines that say how a request went. ``alignment`` is only in a job's.
_BEGAN, _WORD, _ENDED = "turn.started", "text_chunk", "turn.completed"
_WENT_WRONG, _ONLY_IN_A_JOB = "turn.failed", "alignment"
#: A request that began before midnight may end after it.
_MAY_END_LATER = timedelta(hours=2)
#: GAGOS's words for a failure are told up to this many characters.
_WHY = 110
#: Its usual failures as its operator would say them; anything else is a fault of
#: its own.
_PLAINLY = tuple(
    (re.compile(words, re.IGNORECASE), said)
    for words, said in (
        (r"timed out|timeout", "the model took too long"),
        (r"agent loop", "I did the same thing three times and stopped"),
        (r"out of memory|enough memory", "the laptop had too little memory"),
        (r"emergency stop", "the emergency stop was on"),
        (r"oauth|/login|signed out|not signed in", "a model of yours is signed out"),
        (r"\b(?:usage|session|weekly|rate) limit", "your plan was at its limit"),
    )
)


@dataclass(frozen=True)
class Request:
    """One question or job of the operator."""

    at: datetime
    kind: str = QUESTION
    #: :data:`ANSWERED`, :data:`FAILED`, or "" without an ending: it broke off, or a job
    #: waits for a permission.
    ended: str = ""
    #: What went wrong, in GAGOS's own words.
    why: str = ""
    #: Seconds until the first word, and until the end.
    first_word: float | None = None
    took: float | None = None

    @property
    def plainly(self) -> str:
        """Why it failed, as its operator would say it."""
        for words, said in _PLAINLY:
            if words.search(self.why):
                return said
        return "a fault of mine"


def _in_short(text: Any) -> str:
    """GAGOS's own words for a failure, the first sentence of them."""
    said = re.split(r"(?<=[.!?;])\s", " ".join(str(text or "").split()), maxsplit=1)[0]
    said = said.rstrip(".;")
    return said if len(said) <= _WHY else said[: _WHY - 1].rstrip() + "…"


def _with(request: Request, event: str, at: datetime, said: dict[str, Any]) -> Request:
    """*request* after one more line of the journal, read in their order."""
    since = round((at - request.at).total_seconds(), 1)
    if event == _BEGAN:
        return replace(request, at=at)
    if event == _ONLY_IN_A_JOB:
        return replace(request, kind=JOB)
    if event == _WORD and request.first_word is None:
        return replace(request, first_word=since)
    if event == _WENT_WRONG:
        why = _in_short((said.get("payload") or {}).get("text"))
        return replace(request, ended=FAILED, why=why, took=since)
    if event == _ENDED and not request.ended:  # a failed one is closed after it too
        return replace(request, ended=ANSWERED, took=since)
    return request


def rows(path: Path, sql: str, *values: Any) -> list[sqlite3.Row]:
    """The rows, or none when the store or its table is not there."""
    if not path.is_file():
        return []
    uri = f"file:{path.as_posix()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(sql, values).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return []
            raise


def read_requests(
    receipts_db: Path, journal_db: Path, start: datetime, end: datetime
) -> tuple[Request, ...]:
    """The operator's requests between *start* and *end*, the oldest first, by the
    clock *start* carries. A receipt outlasts the journal, which keeps its newest
    lines only; a request refused before it got a receipt is in the journal alone."""
    zone = start.tzinfo
    first, last = (m.astimezone(timezone.utc) for m in (start, end))
    found: dict[str, Request] = {}
    for turn, at, receipt in rows(
        receipts_db,
        "SELECT request_id, recorded_at, receipt_json FROM representative_context_receipts "
        "WHERE recorded_at >= ? AND recorded_at < ? ORDER BY recorded_at",
        first.isoformat(),
        last.isoformat(),
    ):
        for scope in json.loads(receipt).get("consent_scope") or ():
            if scope in _SCOPES:
                when = datetime.fromisoformat(at).astimezone(zone)
                found.setdefault(turn, Request(when, _SCOPES[scope]))
    lines = rows(
        journal_db,
        "SELECT event_type, payload FROM cortex_events WHERE created_at >= ? AND "
        "created_at < ? AND event_type IN (?, ?, ?, ?, ?) ORDER BY id",
        # The journal's own clock is UTC, without a zone and to the second.
        f"{first - _MAY_END_LATER:%Y-%m-%d %H:%M:%S}",
        f"{last + _MAY_END_LATER:%Y-%m-%d %H:%M:%S}",
        _BEGAN,
        _WORD,
        _ENDED,
        _WENT_WRONG,
        _ONLY_IN_A_JOB,
    )
    for event, payload in lines:
        said = json.loads(payload)
        turn, at = said.get("turnId"), datetime.fromisoformat(said["occurredAt"])
        at = at.astimezone(zone)
        if event == _BEGAN and start <= at < end:
            found.setdefault(turn, Request(at))
        if turn in found:
            found[turn] = _with(found[turn], event, at, said)
    return tuple(sorted(found.values(), key=lambda request: request.at))


def failed(requests: Iterable[Request]) -> tuple[Request, ...]:
    return tuple(r for r in requests if r.ended == FAILED)


__all__ = [
    "ANSWERED",
    "FAILED",
    "JOB",
    "QUESTION",
    "Request",
    "failed",
    "read_requests",
    "rows",
]
