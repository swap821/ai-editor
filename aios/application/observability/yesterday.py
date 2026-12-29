"""Yesterday, in three sentences, each with its proof: what broke, what GAGOS did, and
what it did with its operator (plan step 13, approved 2026-12-24).

The operator, 2026-12-23: GAGOS keeps its own diary, and tells them in the morning.
This is its first form. No model writes it, so nothing in it is made up: every
sentence is counted from GAGOS's own records, bad news first, and says what it rests
on. The third is the one their 30 days are measured by: whether they used GAGOS at all.

:func:`three` is pure; :func:`read_day` reads the stores, read-only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

from aios.application.observability.brief import watch_runs
from aios.application.observability.how_it_went import (
    FAILED,
    JOB,
    QUESTION,
    Request,
    failed,
    long_waits,
    read_requests,
    rows,
)

#: How the health watch titles what only waits; everything else it rings is trouble.
_WAITS = "waiting on you"
#: A title that says nothing by itself, so what is told is the detail.
_SOMETHING = "something broke"
_LINK = re.compile(r"\s*https?://\S+")
_PR_NUMBER = re.compile(r"/pull/(\d+)$")


@dataclass(frozen=True)
class Day:
    """What the stores hold of one day of the operator's clock."""

    start: datetime
    #: ``(when, what)`` of each ring of the health watch that was trouble.
    trouble: tuple[tuple[datetime, str], ...] = ()
    #: When each of GAGOS's hours ended, and whether it ran.
    hours: tuple[tuple[datetime, str], ...] = ()
    #: GAGOS's changes of the day: ``(proposal id, status)``.
    changes: tuple[tuple[str, str], ...] = ()
    delivered: tuple[str, ...] = ()
    merged: tuple[str, ...] = ()
    #: What they asked of GAGOS, and how it went.
    requests: tuple[Request, ...] = ()
    #: GAGOS's questions they said yes to: ``(id, when)``.
    answered: tuple[tuple[str, datetime], ...] = ()
    #: The first and the last line it signed in the operator's record that day.
    signed: tuple[int, int] | None = None
    #: Whether the health watch ran at all: it does every half hour the laptop is on.
    awake: bool = True


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else (many or one + 's')}"


def _listed(parts: Sequence[str]) -> str:
    return " and ".join(filter(None, (", ".join(parts[:-1]), parts[-1])))


def _times(moments: Sequence[datetime], most: int = 6) -> str:
    shown = ", ".join(f"{m:%H:%M}" for m in moments[:most])
    more = len(moments) - most
    return shown + (f" and {more} more" if more > 0 else "")


def _trouble(day: Day) -> dict[str, Any]:
    if not day.trouble:
        return {
            "text": "Nothing broke that I know of.",
            "proof": [
                "My health watch rang for no trouble."
                if day.awake
                else "My health watch did not run that day."
            ],
        }
    when, what = day.trouble[0]
    more = len(day.trouble) - 1
    first = re.split(r"(?<=[.!?])\s", " ".join(what.split()), maxsplit=1)[0]
    if first[-1:] not in (".", "!", "?"):
        first += "."
    return {
        "text": f"At {when:%H:%M} my watch rang: {first}"
        + (f" It rang {_n(more, 'more time')} for trouble." if more else ""),
        "proof": [f"{at:%H:%M} {said}" for at, said in day.trouble[:6]],
    }


def _mine(day: Day) -> dict[str, Any]:
    ran = [when for when, status in day.hours if status == "ran"]
    ids = [pid for pid, _ in day.changes]
    rejected = sum(status == "rejected" for _, status in day.changes)
    refused = sum(status == "refused" for _, status in day.changes)
    lost = [
        *([f"{rejected} rejected by a reviewer"] if rejected else ()),
        *([f"{refused} refused before review"] if refused else ()),
    ]
    if day.delivered:
        text = f"I delivered {_listed(day.delivered)}" + (
            f"; of my {_n(len(ids), 'change')}, {_listed(lost)}." if lost else "."
        )
    elif ids:
        text = f"I wrote {_n(len(ids), 'change')} and delivered none" + (
            f": {_listed(lost)}." if lost else "."
        )
    elif ran:
        text = f"My hour ran {_n(len(ran), 'time')}, and I wrote no code."
    elif day.awake:
        text = "None of my hours ran."
    else:
        text = "The laptop slept all day, and so did I."
    proof = [f"Hours that ran: {len(ran)}" + (f" ({_times(ran)})" if ran else "")]
    if ids:
        proof.append(f"My changes: {', '.join(ids[:8])}")
    if day.signed:
        first, last = day.signed
        lines = f"line {first}" if first == last else f"lines {first} to {last}"
        proof.append(f"Signed in the record: {lines}")
    return {"text": text, "proof": proof}


def _how(request: Request) -> str:
    if request.ended == FAILED:
        went = f"failed after {request.took:.0f} s ({request.why})"
    else:
        went = request.ended or "no ending"
        if request.first_word is not None:
            went += f", first word after {request.first_word:.1f} s"
    return f"{request.at:%H:%M} {went}"


def _what_went_wrong(day: Day) -> str:
    """What of their requests failed, and the longest wait when it was long."""
    said, lost = "", failed(day.requests)
    if lost and len(day.requests) == 1:
        said = f" It failed: {lost[0].plainly}."
    elif lost:
        said = (
            f" {len(lost)} of your {len(day.requests)} requests failed, the first at "
            f"{lost[0].at:%H:%M}: {lost[0].plainly}."
        )
    if waits := long_waits(day.requests):
        longest = max(r.first_word or 0 for r in waits)
        said += f" The longest wait for a first word was {longest:.0f} seconds."
    return said


def _with_them(day: Day) -> dict[str, Any]:
    did, proof = [], []
    for kind, verb in ((QUESTION, "asked me"), (JOB, "gave me")):
        of_it = [r for r in day.requests if r.kind == kind]
        if of_it:
            did.append(f"{verb} {_n(len(of_it), kind)}")
            proof.append(f"Your {kind}s: " + "; ".join(map(_how, of_it[:6])))
            if len(of_it) > 6:
                proof[-1] += f"; and {len(of_it) - 6} more"
    if day.answered:
        did.append(f"said yes to {_n(len(day.answered), 'question')} of mine")
        proof.append(f"Your yes: {', '.join(i for i, _ in day.answered[:6])}")
    if day.merged:
        did.append(f"merged {_listed(day.merged)} of mine")
        proof.append("Merges as I saw them on GitHub")
    if not did:
        return {
            "text": "You did not talk to me.",
            "proof": ["No question or job of yours in my journal."],
        }
    return {"text": f"You {_listed(did)}.{_what_went_wrong(day)}", "proof": proof}


def three(day: Day) -> list[dict[str, Any]]:
    """The three sentences: ``text`` and ``proof`` (what each rests on)."""
    return [_trouble(day), _mine(day), _with_them(day)]


# -- reading the stores (read-only) ------------------------------------------------


def _pr(url: str) -> str:
    found = _PR_NUMBER.search(url or "")
    return f"#{found[1]}" if found else url


def _trouble_rung(log: Path, start: datetime, end: datetime, zone: tzinfo):
    """What the health watch rang for in the day, waits left out, in its order."""
    if not log.is_file():
        return
    with log.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"findings": [{' not in line:
                continue  # most runs find nothing, and the log is long
            try:
                run = json.loads(line)
                when = datetime.fromisoformat(run["ts"]).astimezone(zone)
            except (ValueError, KeyError, TypeError):
                continue
            if start <= when < end:
                for found in run["findings"]:
                    title = str(found.get("title") or "")
                    detail = _LINK.sub("", str(found.get("detail") or ""))
                    if _WAITS not in title.lower() and found.get("kind") != "morning":
                        vague = _SOMETHING in title.lower() or not title
                        yield when, detail if vague and detail else title


def read_day(
    now: datetime,
    *,
    ledger_db: Path,
    receipts_db: Path,
    journal_db: Path,
    watch_log: Path,
    record_db: Path,
) -> Day:
    """The day before *now*, using the laptop clock when *now* is naive."""
    zone = now.tzinfo
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = (end - timedelta(hours=12)).replace(hour=0)  # also where the clock changes
    if zone is None:
        start, end = start.astimezone(), end.astimezone()
    # Every store writes UTC in ISO form, so text sorts as time does.
    span = tuple(m.astimezone(timezone.utc).isoformat() for m in (start, end))

    def local(value: str) -> datetime:
        return datetime.fromisoformat(value).astimezone(zone)

    watched = watch_runs(watch_log)
    signed = rows(
        record_db,
        "SELECT MIN(entry_id) AS first, MAX(entry_id) AS last FROM tamper_audit_trail "
        "WHERE actor = 'gagos' AND timestamp >= ? AND timestamp < ?",
        *span,
    )
    return Day(
        start=start,
        signed=(signed[0]["first"], signed[0]["last"])
        if signed and signed[0]["first"]
        else None,
        awake=watched is None or any(start <= ran < end for ran in watched),
        trouble=tuple(_trouble_rung(watch_log, start, end, zone)),
        hours=tuple(
            (local(r["updated_at"]), r["status"])
            for r in rows(
                ledger_db,
                "SELECT status, updated_at FROM days "
                "WHERE updated_at >= ? AND updated_at < ? ORDER BY updated_at",
                *span,
            )
        ),
        changes=tuple(
            (r["proposal_id"], r["status"])
            for r in rows(
                ledger_db,
                "SELECT proposal_id, status FROM proposals "
                "WHERE created_at >= ? AND created_at < ? ORDER BY created_at",
                *span,
            )
        ),
        delivered=tuple(
            dict.fromkeys(
                _pr(r["pr_url"])
                for r in rows(
                    ledger_db,
                    "SELECT pr_url FROM deliveries WHERE outcome = 'delivered' "
                    "AND created_at >= ? AND created_at < ? ORDER BY created_at",
                    *span,
                )
                if r["pr_url"]
            )
        ),
        merged=tuple(
            _pr(r["pr_url"])
            for r in rows(
                ledger_db,
                "SELECT pr_url FROM merged_prs "
                "WHERE seen_at >= ? AND seen_at < ? ORDER BY seen_at",
                *span,
            )
        ),
        requests=read_requests(
            receipts_db, journal_db, start, end, local_clock=zone is None
        ),
        answered=tuple(
            (r["task_id"], local(r["said_at"]))
            for r in rows(
                ledger_db,
                "SELECT task_id, said_at FROM operator_lets "
                "WHERE said_at >= ? AND said_at < ? ORDER BY said_at",
                *span,
            )
        ),
    )


__all__ = ["Day", "read_day", "three"]
