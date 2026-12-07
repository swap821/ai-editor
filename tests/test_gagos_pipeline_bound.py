"""GAGOS's own pipeline fits GAGOS's own file bound (2026-12-07).

A writer is handed a whole file, so a file over ``MAX_FILE_CHARS`` is one GAGOS
cannot change. Until 2026-12-07 ``tools/gagos_daily.py`` was 245,572
characters, six times the bound, and every fix to GAGOS's own pipeline came
from outside it (that morning's, #810, from Claude). It is now a switchboard
and its parts in ``tools/gagos_daily_parts/``, each within the bound as GAGOS's
Windows checkout counts it (CRLF). Pinned here:

* every file of the pipeline fits the bound;
* the switchboard holds every name of its parts, as the same object, so a test
  that replaces a name on it replaces it for every part;
* every name a part reaches through the switchboard (``_g.<name>``) is there.
"""

from __future__ import annotations

import ast
import importlib
import re

from tests.gagos_pipeline_source import pipeline_files
from tools import gagos_daily as tool


def _chars_on_windows(text: str) -> int:
    text = text.replace("\r\n", "\n")
    return len(text) + text.count("\n")


def _parts():
    for path in pipeline_files()[1:]:
        if path.name != "__init__.py":
            yield path, importlib.import_module(f"tools.gagos_daily_parts.{path.stem}")


def _top_level_names(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                names |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
    return names


def test_every_file_of_the_pipeline_fits_gagoss_bound() -> None:
    sizes = {
        path.name: _chars_on_windows(path.read_text(encoding="utf-8"))
        for path in pipeline_files()
    }
    over = {name: size for name, size in sizes.items() if size > tool.MAX_FILE_CHARS}
    assert not over, f"over GAGOS's bound of {tool.MAX_FILE_CHARS}: {over}"


def test_the_switchboard_holds_every_name_of_its_parts() -> None:
    for path, module in _parts():
        for name in _top_level_names(path.read_text(encoding="utf-8")):
            assert getattr(tool, name, None) is getattr(module, name), (
                f"{path.name}: {name} is not the switchboard's own"
            )


def test_every_name_a_part_reaches_through_the_switchboard_is_there() -> None:
    for path, _module in _parts():
        for name in set(re.findall(r"\b_g\.(\w+)", path.read_text(encoding="utf-8"))):
            assert hasattr(tool, name), f"{path.name} reaches _g.{name}, not there"
