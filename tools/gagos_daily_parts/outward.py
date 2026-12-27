"""GAGOS's look outward in its hour (2026-12-27): once a day by the laptop's clock, how
others dealt with one weakness of its own. What it asks, and what it takes from an
answer, is in :mod:`aios.operations.looks_outward`; here is when it looks, on which plan
and through which gateway. It changes nothing: what it read stands in the operator's
morning message."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, Callable

from aios.operations import looks_outward as lo
from tools import gagos_daily as _g

OUTWARD_MODEL = "claude-sonnet-5-5"
#: Tries a day. Each may cost four sessions of the operator's plan.
OUTWARD_TRIES = 3
OUTWARD_PURPOSE = (
    "Read on the public web how others dealt with one weakness of GAGOS's own work; "
    "ideas only, nothing is changed by them."
)


def outward_on() -> bool:
    """Whether GAGOS looks outward: on unless ``AIOS_GAGOS_LOOKS_OUTWARD=0``."""
    return os.environ.get("AIOS_GAGOS_LOOKS_OUTWARD", "1").strip() != "0"


def outward_path() -> Path:
    """Where its looks are kept, beside the daily ledger."""
    return _g.ledger_path().parent / lo.LOOKS


class _ReadsUp:
    """The reader of the web as one model call: a question in, its ideas out."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def complete(self, prompt: str, *, system: str | None = None) -> str:
        from aios.core.web_reader import read_up

        reading = read_up(
            prompt,
            rules=lo.idea_rules,
            form=lo.IDEAS_FORM,
            ask=partial(self._client.web_session, model=OUTWARD_MODEL),
        )
        return json.dumps(lo.taken(reading))


def outward_completer() -> Callable[[str, str], str]:
    """``complete(question, request_id) -> str``: the reader on the operator's plan, one
    governed call through organ 32's gateway, which asks the emergency stop first."""
    from aios.core.plan_cli import PlanCliClient

    client = PlanCliClient(claude_models=(OUTWARD_MODEL,))
    complete = _g._governed(_ReadsUp(client), OUTWARD_PURPOSE)

    def recorded(question: str, request_id: str) -> str:
        try:
            answer = complete(question, "", request_id)
        except Exception as exc:
            _g.note_plan_call("claude", exc)
            raise
        _g.note_plan_call("claude", None)
        return answer

    return recorded


def outward_hour(
    model: Any,
    *,
    complete: Callable[[str, str], str] | None = None,
    now: datetime | None = None,
    path: Path | None = None,
) -> dict[str, Any] | None:
    """The look outward of the day, once: *model* is the self-model of this hour."""
    from aios.operations.self_model import GAGOS

    if not outward_on():
        return None
    now = (now or datetime.now()).astimezone()
    today = now.date().isoformat()
    kept = lo.Looks.read(path or outward_path())
    if kept.day == today and (kept.done or kept.tries >= OUTWARD_TRIES):
        return None
    allowed, why = _g.cloud_coding_allowed()
    if not allowed:
        print(f"  outward: not asked -- GAGOS's egress law: {why}")
        return None
    weakness = lo.choose(model.owned(GAGOS), kept.looks, now)
    if weakness is None:
        print("  outward: every weakness was asked about in the last two weeks")
        return None
    kept = kept.tried(today)
    kept.write()
    complete = complete or _g.outward_completer()
    request_id = f"gagos:outward:{today}:{uuid.uuid4().hex[:8]}"
    try:
        ideas = json.loads(complete(lo.question(weakness), request_id))
    except Exception as exc:  # the next hour tries again, three times a day
        print(f"  outward: no answer ({type(exc).__name__}: {exc})"[:400])
        return None
    look = {
        "at": now.isoformat(timespec="seconds"),
        "key": weakness.key,
        "weakness": weakness.what,
        "ideas": ideas,
    }
    kept.added(look).write()
    print(f'  outward: asked about "{weakness.what[:120]}": {len(ideas)} idea(s)')
    for one in ideas:
        print(f"    - {one['idea'][:200]} ({one['sources'][0][0][:120]})")
    return look
