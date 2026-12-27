"""The health watch says when the disk gets full (2026-12-27).

On 2026-12-01 the operator's disk reached 0 and GAGOS's hour failed; on 12-27 it was at
2 GB, and the watch said nothing was broken. A full disk also takes the memory: Windows
cannot make its paging file larger.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from tools import health_watch as hw

NOON = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
GB = 1024**3


def _run(tmp_path, free_gb: float, now=NOON):
    told: list[tuple[str, str]] = []
    report = hw.run_once(
        data_dir=tmp_path,
        notify=lambda title, body: told.append((title, body)) or True,
        ollama_check=lambda: ({}, []),
        ci_runs=lambda: [],
        recent_runs=lambda: [],
        open_pulls=lambda: [],
        brief=lambda: {},
        sandbox=lambda seen: ({}, [], seen),
        attestation=lambda seen: ({}, [], seen),
        disk=lambda seen: hw.check_disk(seen, free=lambda: int(free_gb * GB), now=now),
        now=now,
    )
    return report, told


def test_a_nearly_full_disk_rings_once_a_day_while_it_lasts(tmp_path) -> None:
    _, told = _run(tmp_path, 2.3)
    ((title, body),) = told
    assert title == "Your laptop's disk is nearly full"
    assert "2.3 GB" in body and "Restart" in body
    assert _run(tmp_path, 2.3)[1] == [], "not every half hour"
    assert len(_run(tmp_path, 2.1, NOON + timedelta(days=1))[1]) == 1


def test_a_disk_with_room_is_only_written_down(tmp_path) -> None:
    report, told = _run(tmp_path, 40)
    assert told == []
    assert report.disk == {"free_gb": 40.0, "low": False}
    line = (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8")
    assert json.loads(line)["disk"] == {"free_gb": 40.0, "low": False}
    assert len(_run(tmp_path, 3)[1]) == 1, "full on the same day: it rings"


def test_the_operators_own_watch_asks_for_the_disk(monkeypatch) -> None:
    asked: dict = {}

    def run_once(**kwargs):
        asked.update(kwargs)
        raise RuntimeError("enough seen")

    monkeypatch.setattr(hw, "run_once", run_once)
    assert hw.main(["--once", "--quiet"]) == 1
    assert asked["disk"] is hw.check_disk


@pytest.mark.parametrize("free_gb", [9.9, 0])
def test_the_line_is_drawn_days_before_it_hurts(free_gb: float) -> None:
    _, findings, _ = hw.check_disk({}, free=lambda: int(free_gb * GB), now=NOON)
    assert len(findings) == 1
    assert hw.check_disk({}, free=lambda: 10 * GB, now=NOON)[1] == []
