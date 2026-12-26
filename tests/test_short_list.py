"""The short list at the top of HONEST_STATE.md, and GAGOS reading it out.

The operator asked "so everything's completed & done?" fourteen times in July, and
each time somebody had to look it up. Since 2026-12-27 the day's state opens with
three short lists (open, waiting for you, decided), and GAGOS answers from them.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios import config
from aios.application.observability import brief
from tools import health_watch as hw

LIST = """# Honest State of Sovereignty

## In short, 2026-12-27

### Open
- One memory: chat and work know you.
- A window to the internet.

### Waiting for you
- Your 12 sentences.

### Decided
- GAGOS writes no code until 8 January.

## 2026-12-26 UTC: an older day

- Not a line of the list.
"""


def _state(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "HONEST_STATE.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_list_is_read_as_it_stands(tmp_path) -> None:
    assert brief.short_list(_state(tmp_path, LIST)) == {
        "as_of": "2026-12-27",
        "open": ["One memory: chat and work know you.", "A window to the internet."],
        "waiting": ["Your 12 sentences."],
        "decided": ["GAGOS writes no code until 8 January."],
    }


@pytest.mark.parametrize(
    "text", ["", "# Honest State\n\n## 2026-12-26 UTC: a day\n\n- a line\n"]
)
def test_a_state_without_the_list_has_no_plan(tmp_path, text) -> None:
    assert brief.short_list(_state(tmp_path, text)) is None
    assert brief.short_list(tmp_path / "missing.md") is None


def test_the_face_is_told_the_list_and_the_doorbell_never_rings_for_it(
    monkeypatch, tmp_path
) -> None:
    now = datetime.now(timezone.utc)
    told = brief.gather(
        since=now - timedelta(days=1),
        now=now,
        ledger_db=tmp_path / "none.db",
        organ_ledger_path=tmp_path / "none.json",
        mission_envelope={"live": True},
        skill_envelope={"live": True},
        stop_engaged=False,
        state_path=_state(tmp_path, LIST),
    )
    shown = told.as_dict()
    assert shown["plan"]["waiting"] == ["Your 12 sentences."]
    assert "Your 12 sentences." not in shown["waiting"]
    _, findings, _ = hw.check_brief({}, read=lambda: shown)
    assert "sentences" not in str(findings)


def test_the_route_reads_the_list_of_its_own_checkout() -> None:
    from aios.api.routes import gagos_tasks as route

    assert route.get_honest_state_path() == config.PROJECT_ROOT / "HONEST_STATE.md"


def test_the_list_in_this_repository_can_be_read_and_is_short() -> None:
    """Whoever writes the day's state keeps it so: GAGOS reads it out."""
    listed = brief.short_list(config.PROJECT_ROOT / "HONEST_STATE.md")
    assert listed is not None, "HONEST_STATE.md must open with '## In short, <date>'"
    datetime.fromisoformat(listed["as_of"])
    lines = [line for part in ("open", "waiting", "decided") for line in listed[part]]
    assert listed["open"] and listed["decided"]
    assert len(lines) <= 30, "at most 30 lines: the story of a day stands below"
    assert max(map(len, lines)) <= 200, "one line, one thing"
