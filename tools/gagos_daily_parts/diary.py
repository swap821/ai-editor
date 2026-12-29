"""One hour a day keeps yesterday's diary."""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable

from aios.application.observability import claude_code, own_words
from aios.operations.diary import DIARY, Diary
from tools import gagos_daily as _g

DIARY_TRIES = 3
DIARY_RULES = (
    "You are GAGOS and write your diary of yesterday for your operator. Tell each "
    "numbered fact in your own words, one short, lively, plain English sentence each. "
    "I is you, you is the operator, as in the facts. Copy every number and name "
    "exactly as it is written, in digits, with what it counts. Keep bad news. Add "
    "nothing. Return only the numbered sentences.\n\n"
    "Example. Facts:\n"
    "1. My hour ran 21 times, and I wrote no code.\n"
    "2. You asked me 4 questions. The longest wait for a first word was 12 seconds.\n"
    "Diary:\n"
    "1. I woke 21 times for my hour, but no code came out of it.\n"
    "2. You came to me with 4 questions, and the slowest first word took me 12 seconds."
)


def diary_hour(
    now: datetime | None = None,
    path: Path | None = None,
    complete: Callable[[str, str], str] | None = None,
    told: list[dict[str, Any]] | None = None,
) -> dict[str, str] | None:
    """Save the observation first, then ask once for the diary in its own words."""
    now = (now or datetime.now()).astimezone()
    today = now.date()
    day = today - timedelta(days=1)
    ledger = _g.ledger_path()
    kept = Diary.read(path or ledger.parent / DIARY)
    entry = kept.days.get(day.isoformat(), {})
    tries = max(0, entry.get("tries", 0))
    if "said" in entry or tries >= DIARY_TRIES:
        return None

    if "claude" not in entry:
        start, end = (datetime.combine(d, time.min) for d in (day, today))
        entry = {**entry, "claude": claude_code.observed(start, end)}
        kept = kept.updated(day, **entry)
        kept.write()
    kept = kept.updated(day, tries=tries + 1)
    kept.write()
    try:
        if told is None:
            from aios.api.routes.gagos_tasks import counted_yesterday

            told = counted_yesterday(now, ledger)
        if item := entry["claude"]:
            told = [*told, item]
        prompt = "\n".join(f"{i}. {item['text']}" for i, item in enumerate(told, 1))
        request_id = f"gagos:diary:{day}:{uuid.uuid4().hex[:8]}"
        if complete is None:
            from aios import config
            from aios.application.intelligence.gateway import (
                AdvisoryChatCompletionAdapter,
            )
            from aios.core.llm import OllamaClient

            local = OllamaClient(config.LLM_MODEL).for_local_work()
            provider = AdvisoryChatCompletionAdapter(local, model=config.LLM_MODEL)
            governed = _g._governed(
                provider, "Put the daily diary in its own words.", target="local"
            )
            answer = governed(prompt, DIARY_RULES, request_id)
        else:
            answer = complete(prompt, request_id)
        said = own_words.accepted(told, answer)
    except Exception as exc:
        print(f"  diary: no words this hour ({type(exc).__name__})")
        return None
    kept.updated(day, said=said).write()
    return said
