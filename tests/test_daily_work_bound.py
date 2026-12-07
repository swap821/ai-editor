"""GAGOS's daily work fits GAGOS's own file bound (2026-12-07).

A writer is handed a whole file, so a file over ``MAX_FILE_CHARS`` is one GAGOS
cannot change. Until 2026-12-07 ``aios/maintenance/daily_work.py`` was 155,896
characters, four times the bound, with ``DailyLedger`` alone 61,778. It is now
a switchboard and its parts in ``aios/maintenance/daily_work_parts/``, each
within the bound as GAGOS's Windows checkout counts it (CRLF), and
``DailyLedger`` is the union of four parts' classes, its methods moved verbatim.
Pinned here:

* every file of it fits the bound;
* the switchboard holds every name of its parts, as the same object, so a test
  that replaces a name on it replaces it for every part;
* every name a part reaches through the switchboard (``_dw.<name>``) is there;
* ``DailyLedger`` has every method its parts define, each from its own part.
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

from aios.maintenance import daily_work as dw
from tools.gagos_daily import MAX_FILE_CHARS

ROOT = Path(__file__).resolve().parents[1]


def _files() -> list[Path]:
    parts = sorted((ROOT / "aios" / "maintenance" / "daily_work_parts").glob("*.py"))
    return [ROOT / "aios" / "maintenance" / "daily_work.py", *parts]


def _parts():
    for path in _files()[1:]:
        if path.name != "__init__.py":
            module = importlib.import_module(
                f"aios.maintenance.daily_work_parts.{path.stem}"
            )
            yield path, module, ast.parse(path.read_text(encoding="utf-8"))


def _chars_on_windows(text: str) -> int:
    text = text.replace("\r\n", "\n")
    return len(text) + text.count("\n")


def _top_level_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                names |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
    return names


def test_every_file_of_the_daily_work_fits_gagoss_bound() -> None:
    sizes = {
        path.name: _chars_on_windows(path.read_text(encoding="utf-8"))
        for path in _files()
    }
    over = {name: size for name, size in sizes.items() if size > MAX_FILE_CHARS}
    assert not over, f"over GAGOS's bound of {MAX_FILE_CHARS}: {over}"


def test_the_switchboard_holds_every_name_of_its_parts() -> None:
    for path, module, tree in _parts():
        for name in _top_level_names(tree):
            assert getattr(dw, name, None) is getattr(module, name), (
                f"{path.name}: {name} is not the switchboard's own"
            )


def test_every_name_a_part_reaches_through_the_switchboard_is_there() -> None:
    for path, _module, _tree in _parts():
        for name in set(re.findall(r"\b_dw\.(\w+)", path.read_text(encoding="utf-8"))):
            assert hasattr(dw, name), f"{path.name} reaches _dw.{name}, not there"


def test_the_ledger_is_the_union_of_its_parts() -> None:
    defined = {}
    for path, module, tree in _parts():
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("_Ledger"):
                assert getattr(module, node.name) in dw.DailyLedger.__mro__, node.name
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        assert item.name not in defined, (
                            f"{item.name} in {path.name} and {defined.get(item.name)}"
                        )
                        defined[item.name] = path.name
    assert len(defined) > 70  # all of them, not a part of them
    for name in defined:
        assert hasattr(dw.DailyLedger, name), name
