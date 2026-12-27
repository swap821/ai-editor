"""The operator's thirty days: from 8 January 2027 GAGOS is useful to them on 20 of 30
days, or both find out why not (the plan they approved on 2026-12-24).

Whether a day was useful is theirs to say, never GAGOS's own opinion of itself. After a
day on which they used it, GAGOS asks; the answer stands in the signed record. A day
they did not use it counts as not useful, and nobody asks about it.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from aios.application.observability.how_it_went import read_requests, rows

BEGIN = date(2027, 1, 8)
DAYS, GOAL = 30, 20
#: "After 10 days with fewer than 5 useful ones we stop building and find out why."
LOOK_AFTER, AT_LEAST = 10, 5
#: A day is asked about while they can still remember it.
_REMEMBERED = timedelta(days=7)
#: Who answers, and under which name the answer stands in the record.
OPERATOR, ANSWER = "operator", "useful_day"


@dataclass(frozen=True)
class ThirtyDays:
    #: How many of the thirty are over, and on which of them GAGOS was useful.
    over: int
    useful: tuple[date, ...] = ()
    #: The newest day they used it and have not judged.
    ask: date | None = None


def the_days(today: date) -> list[date]:
    """Those of the thirty that are over."""
    every = (BEGIN + timedelta(days=n) for n in range(DAYS))
    return [day for day in every if day < today]


def count(
    used: Collection[date], said: Mapping[date, bool], today: date
) -> ThirtyDays | None:
    """Where the thirty days stand; None before the first is over."""
    over = the_days(today)
    if not over:
        return None
    open_ = [
        d for d in over if d in used and d not in said and today - d <= _REMEMBERED
    ]
    return ThirtyDays(
        over=len(over),
        useful=tuple(day for day in over if said.get(day)),
        ask=max(open_, default=None),
    )


def _named(day: date) -> str:
    return f"{day.day} {day:%B}"


def line(stands: ThirtyDays) -> dict[str, Any]:
    """The line of the morning, with what it rests on."""
    useful = len(stands.useful)
    if stands.over >= DAYS:
        text = f"The {DAYS} days are over. I was useful to you on {useful}; the goal was {GOAL}."
    elif stands.over >= LOOK_AFTER and useful < AT_LEAST:
        text = (
            f"After {stands.over} days I was useful to you on {useful}. We agreed on this: "
            "stop building, and find out why."
        )
    else:
        text = (
            f"Day {stands.over} of {DAYS}: I was useful to you on {useful} so far. "
            f"The goal is {GOAL}."
        )
    days = ", ".join(map(_named, stands.useful)) or "none yet"
    return {"text": text, "proof": [f"The days you said yes to: {days}"]}


def question(day: date, today: date) -> dict[str, str]:
    """What GAGOS asks about *day*."""
    yesterday = day == today - timedelta(days=1)
    when = "yesterday" if yesterday else f"on {day:%A}, {_named(day)}"
    return {
        "kind": "useful",
        "id": day.isoformat(),
        "text": f"Was I useful to you {when}?",
    }


def as_said(day: date, useful: bool) -> str:
    """An answer as the record keeps it."""
    return json.dumps({ANSWER: day.isoformat(), "useful": useful})


# -- reading the stores (read-only) ----------------------------------------------------


def answers(record_db: Path) -> dict[date, bool]:
    """What they said about each day; the last word counts. A record they closed keeps
    its answers (``aios.operations.audit_seal``)."""
    said: dict[date, bool] = {}
    kept = sorted(record_db.parent.glob(f"{record_db.stem}.sealed-*.db"))
    for record in (*kept, record_db):
        for (payload,) in rows(
            record,
            "SELECT action_payload FROM tamper_audit_trail "
            "WHERE actor = ? AND action_payload LIKE ? ORDER BY entry_id",
            OPERATOR,
            f'%"{ANSWER}"%',
        ):
            try:
                told = json.loads(payload)
                said[date.fromisoformat(told[ANSWER])] = told["useful"] is True
            except (ValueError, KeyError, TypeError):
                continue
    return said


def read(
    now: datetime, *, receipts_db: Path, journal_db: Path, record_db: Path
) -> ThirtyDays | None:
    """Where the thirty days stand at *now*, by the operator's clock."""
    today = now.date()
    if not the_days(today):
        return None
    start, end = (datetime.combine(d, time(), now.tzinfo) for d in (BEGIN, today))
    asked = read_requests(receipts_db, journal_db, start, end)
    return count({r.at.date() for r in asked}, answers(record_db), today)


__all__ = [
    "ANSWER",
    "BEGIN",
    "DAYS",
    "GOAL",
    "OPERATOR",
    "ThirtyDays",
    "answers",
    "as_said",
    "count",
    "line",
    "question",
    "read",
    "the_days",
]
