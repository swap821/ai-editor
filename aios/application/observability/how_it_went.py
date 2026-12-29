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
#: Its stations on the way, as they are told; of its steps the last one.
_STATIONS = {
    _ONLY_IN_A_JOB: "understood",
    "plan": "planned",
    "route.selected": "model chosen",
    _WORD: "first word",
    "step": "last step",
}
#: A request that began before midnight may end after it.
_MAY_END_LATER = timedelta(hours=2)
#: GAGOS's words for a failure are told up to this many characters.
_WHY = 110
#: So many seconds without a first word of an answer are a long wait.
SLOW_S = 10
TOO_SLOW, LOOP, MEMORY = "too-slow", "loop", "memory"
STOPPED, SIGNED_OUT, AT_ITS_LIMIT = "stopped", "signed-out", "limit"
FAULT = "fault"
#: Its usual failures: the words they are known by, the cause, and what its operator
#: would say. Anything else is a :data:`FAULT` of its own.
_CAUSES = tuple(
    (re.compile(words, re.IGNORECASE), cause, said)
    for words, cause, said in (
        (r"timed out|timeout", TOO_SLOW, "the model took too long"),
        (r"agent loop", LOOP, "I did the same thing three times and stopped"),
        (r"out of memory|enough memory", MEMORY, "the laptop had too little memory"),
        (r"emergency stop", STOPPED, "the emergency stop was on"),
        (
            r"oauth|/login|signed out|not signed in",
            SIGNED_OUT,
            "a model of yours is signed out",
        ),
        (
            r"\b(?:usage|session|weekly|rate) limit",
            AT_ITS_LIMIT,
            "your plan was at its limit",
        ),
    )
)
#: Where a message begins to repeat what it was working on.
_CONTENTS = re.compile(r"[({\[\"'`]")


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
    #: When it reached each of its stations, in seconds, in their order.
    way: tuple[tuple[str, float], ...] = ()

    def _known(self) -> tuple[str, str]:
        for words, cause, said in _CAUSES:
            if words.search(self.why):
                return cause, said
        return FAULT, "a fault of mine"

    @property
    def cause(self) -> str:
        return self._known()[0]

    @property
    def plainly(self) -> str:
        """Why it failed, as its operator would say it."""
        return self._known()[1]

    @property
    def why_without_contents(self) -> str:
        """:attr:`why` for other eyes than the operator's: without the call, the path
        or the text it may repeat."""
        return _CONTENTS.split(self.why, maxsplit=1)[0].strip()

    @property
    def for_a_healer(self) -> str:
        """How it went, for whoever may heal it: where the time went, and nothing of
        what was asked."""
        way = ", ".join(f"{station} after {at:.0f} s" for station, at in self.way)
        if self.ended == FAILED:
            return (
                f"a {self.kind} of my operator failed after {self.took:.0f} s"
                f"{f' ({way})' if way else ''}: {self.why_without_contents}"
            )
        return (
            f"a {self.kind} of my operator waited {self.first_word or 0:.0f} s for its "
            f"first word{f' ({way})' if way else ''}"
        )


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
    if (station := _STATIONS.get(event)) and not request.ended:
        reached = dict(request.way)
        if event == "step":
            reached.pop(station, None)  # the last one counts, at its place
        reached.setdefault(station, since)
        request = replace(request, way=tuple(reached.items()))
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
    receipts_db: Path,
    journal_db: Path,
    start: datetime,
    end: datetime,
    *,
    local_clock: bool = False,
) -> tuple[Request, ...]:
    """The operator's requests between *start* and *end*, the oldest first, by the
    clock *start* carries or the laptop clock. A receipt outlasts the journal, which keeps its newest
    lines only; a request refused before it got a receipt is in the journal alone."""
    zone = None if local_clock else start.tzinfo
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
    wanted = (_BEGAN, _ENDED, _WENT_WRONG, *_STATIONS)
    lines = rows(
        journal_db,
        "SELECT event_type, payload FROM cortex_events WHERE created_at >= ? AND "
        "created_at < ? AND event_type IN (SELECT value FROM json_each(?)) ORDER BY id",
        # The journal's own clock is UTC, without a zone and to the second.
        f"{first - _MAY_END_LATER:%Y-%m-%d %H:%M:%S}",
        f"{last + _MAY_END_LATER:%Y-%m-%d %H:%M:%S}",
        json.dumps(wanted),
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


def long_waits(requests: Iterable[Request]) -> tuple[Request, ...]:
    """The questions whose first word took :data:`SLOW_S` or more. A job shows its
    steps while it works."""
    return tuple(
        r for r in requests if r.kind == QUESTION and (r.first_word or 0) >= SLOW_S
    )


__all__ = [
    "ANSWERED",
    "AT_ITS_LIMIT",
    "FAILED",
    "FAULT",
    "JOB",
    "LOOP",
    "MEMORY",
    "QUESTION",
    "Request",
    "SIGNED_OUT",
    "SLOW_S",
    "STOPPED",
    "TOO_SLOW",
    "failed",
    "long_waits",
    "read_requests",
    "rows",
]
