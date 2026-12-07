"""GAGOS's daily pipeline as files and source text.

Since 2026-12-07 it is ``tools/gagos_daily.py`` (the switchboard) and its parts
in ``tools/gagos_daily_parts/``, split under GAGOS's own file bound. A rule
about what the pipeline's code says holds for every file of it, so a test that
reads its source reads all of them through here.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pipeline_files() -> list[Path]:
    """The switchboard, then its parts in name order."""
    parts = sorted((ROOT / "tools" / "gagos_daily_parts").glob("*.py"))
    return [ROOT / "tools" / "gagos_daily.py", *parts]


def pipeline_source() -> str:
    """Every file of the pipeline, one after the other."""
    return "\n".join(p.read_text(encoding="utf-8") for p in pipeline_files())


def pipeline_modules() -> list:
    """The switchboard and its parts as imported modules (for
    ``tests.source_rules.executable_source``)."""
    import importlib

    return [
        importlib.import_module(
            "tools.gagos_daily"
            if path.name == "gagos_daily.py"
            else f"tools.gagos_daily_parts.{path.stem}"
        )
        for path in pipeline_files()
        if path.name != "__init__.py"
    ]
