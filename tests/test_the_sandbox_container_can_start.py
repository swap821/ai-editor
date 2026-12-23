"""The sandbox service starts with the packages its container has (2026-12-23).

Dockerfile.executor installs only requirements-executor.txt. An import of anything
else in the code it loads works on every developer's machine and in every test,
and stops the container from starting. A log line in ``aios/core/executor.py``
did exactly that; only the last CI job, which starts the real container, saw it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

START = """
import importlib.abc, sys

missing = set(sys.argv[1].split(","))


class Container(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in missing:
            raise ModuleNotFoundError(f"No module named {name!r} in the container")


sys.meta_path.insert(0, Container())
import aios.executor_service
"""


def _package(requirement: str) -> str:
    name = re.match(r"[A-Za-z0-9._-]+", requirement.strip())
    assert name, requirement
    return name[0].lower().replace("_", "-")


def _installed_in_the_container() -> set[str]:
    """The packages of requirements-executor.txt, and what they need."""
    lines = (ROOT / "requirements-executor.txt").read_text("utf-8").splitlines()
    todo = [_package(line) for line in lines if line.strip() and line[0] != "#"]
    found: set[str] = set()
    while todo:
        package = todo.pop()
        if package in found:
            continue
        found.add(package)
        try:
            needs = metadata.requires(package) or []
        except metadata.PackageNotFoundError:
            continue
        todo += [_package(need) for need in needs if "extra ==" not in need]
    return found


def test_the_service_needs_nothing_its_container_lacks() -> None:
    compose = (ROOT / "docker-compose.yml").read_text("utf-8")
    assert '["python", "-m", "aios.executor_service"]' in compose
    has = _installed_in_the_container()
    assert "fastapi" in has and "structlog" not in has
    lacks = [
        top
        for top, owners in metadata.packages_distributions().items()
        if top.isidentifier()
        and top not in {"aios", "tests"}
        and not has & {owner.lower().replace("_", "-") for owner in owners}
    ]
    started = subprocess.run(
        [sys.executable, "-c", START, ",".join(lacks)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert started.returncode == 0, started.stderr[-1500:]
