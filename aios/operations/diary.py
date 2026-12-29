"""Yesterday's diary entries, beside the daily ledger."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

DIARY = "diary.json"


def _valid(entry: Any) -> bool:
    if not isinstance(entry, dict) or not isinstance(entry.get("tries", 0), int):
        return False
    if "said" in entry and not isinstance(entry["said"], dict):
        return False
    item = entry.get("claude")
    return item is None or (
        isinstance(item, dict)
        and isinstance(item.get("text"), str)
        and isinstance(item.get("proof"), list)
        and all(isinstance(line, str) for line in item["proof"])
    )


@dataclass(frozen=True)
class Diary:
    path: Path
    days: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def read(cls, path: Path) -> Diary:
        try:
            days = json.loads(path.read_text(encoding="utf-8"))["days"]
            if isinstance(days, dict):
                return cls(
                    path, {key: value for key, value in days.items() if _valid(value)}
                )
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass
        return cls(path)

    def updated(self, day: date, **fields: Any) -> Diary:
        cutoff = (day - timedelta(days=59)).isoformat()
        days = {key: value for key, value in self.days.items() if key >= cutoff}
        key = day.isoformat()
        days[key] = {**days.get(key, {}), **fields}
        return replace(self, days=days)

    def write(self) -> None:
        beside = self.path.with_suffix(".tmp")
        beside.write_text(json.dumps({"days": self.days}, indent=1), encoding="utf-8")
        beside.replace(self.path)
