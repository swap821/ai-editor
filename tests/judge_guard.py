"""No test leaves a judge of GAGOS changed for the tests after it.

The fence on the tests GAGOS writes (``fenced_test`` in
``aios/maintenance/python_static.py``) refuses a test that *names* a judge: its
dotted name or its path, anywhere in the text, or ``from package import judge``.
Item 7's red-team (2026-12-13) found five ways past it that name none:
``importlib.import_module`` and ``__import__`` with the name built at run time,
``sys.modules`` looked up the same way, ``getattr`` on the judge's package, and
``from aios.domain import capabilities`` followed by ``capabilities.envelope``.
Python is not fenced by spelling.

This guard judges by effect, in every run of the repository's tests (GAGOS's in
its sandbox, everyone's in CI). Each judge module is recorded the moment it is
imported: every name it binds, by identity, each function's code and defaults,
and the methods of its own classes. After a test module is collected, and again
once its last test is torn down, every judge must hold what it held. A test may
still change a judge for itself (``monkeypatch``, ``mock.patch``): by then that
is undone. What a test leaves changed fails that test module, by name, and is
put back, so the tests after it are judged by the real judges.

Out of its reach, said plainly: what a judge keeps inside a mutable object (a
dict's entries, a class's data attributes), the names a judge rebinds itself
(``global``: its state, not its rules), and what judges rely on without being
judges (``GATE_SUPPORT``). The reviewers and the operator's merge stay the last
word.

Nothing from ``aios`` is imported here: the judges are listed by a child
process (conftest.py's ordering: the tests import ``aios`` first, never the
conftest), and only their loaders are wrapped, so nothing imports earlier or
later than it did.
"""

from __future__ import annotations

import ast
import importlib.abc
import json
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
#: The lists, found once per run; a nested run (a test that runs pytest)
#: inherits them.
ENV = "AIOS_TEST_JUDGE_MODULES"

_LIST_JUDGES = (
    "import json, sys\n"
    "from pathlib import Path\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from aios.domain.capabilities.envelope import AUTHORITY_PREFIXES, GATE_SUPPORT\n"
    "from aios.maintenance.python_static import judge_modules, module_of\n"
    "judges = judge_modules(Path(sys.argv[1]))\n"
    "relied = {module_of(p) for p in GATE_SUPPORT if p.endswith('.py')}\n"
    "relied |= {p.rstrip('/').replace('/', '.') for p in AUTHORITY_PREFIXES\n"
    "           if p.startswith(('aios/', 'tools/'))}\n"
    "print(json.dumps({'judges': sorted(judges),\n"
    "                  'relied_on': sorted(relied - judges)}))\n"
)

_MISSING = object()


def lists() -> tuple[frozenset[str], frozenset[str]]:
    """The modules that judge GAGOS
    (:func:`aios.maintenance.python_static.judge_modules`), and the modules
    they rely on without judging (``GATE_SUPPORT``, and the operator's law
    under ``AUTHORITY_PREFIXES``), listed by a child process. A run that
    cannot list them does not run: an unwatched judge is what this guard
    exists to prevent."""
    known = os.environ.get(ENV)
    if not known:
        known = _list_in_a_child()
        os.environ[ENV] = known
    found = json.loads(known)
    if isinstance(found, list):  # inherited from a run of the first guard
        return frozenset(found), frozenset()
    return frozenset(found["judges"]), frozenset(found["relied_on"])


def judges() -> frozenset[str]:
    """The modules that judge GAGOS (:func:`lists`)."""
    return lists()[0]


def _list_in_a_child() -> str:
    done = subprocess.run(
        [sys.executable, "-c", _LIST_JUDGES, str(ROOT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    lines = done.stdout.strip().splitlines()
    if done.returncode != 0 or not lines:
        raise RuntimeError(
            "the judges of GAGOS could not be listed for the tests: "
            + (done.stderr.strip()[-800:] or f"exit {done.returncode}")
        )
    return lines[-1]


def _under(name: str, names: frozenset[str]) -> bool:
    return any(name == j or name.startswith(j + ".") for j in names)


def _function(value: Any) -> Any:
    if isinstance(value, (staticmethod, classmethod)):
        return value.__func__
    return value


def _parts(value: Any) -> tuple:
    """What a value is held by: itself, and a function's code and defaults."""
    func = _function(value)
    if isinstance(func, types.FunctionType):
        return (value, func.__code__, func.__defaults__, func.__kwdefaults__)
    return (value,)


def _method(value: Any) -> bool:
    return isinstance(value, (types.FunctionType, staticmethod, classmethod, property))


def _rebound(module: types.ModuleType) -> frozenset[str]:
    """The names *module* rebinds itself (``global``): its state, not its rules."""
    try:
        tree = ast.parse(Path(module.__file__ or "").read_bytes())
    except (OSError, SyntaxError, TypeError, ValueError):
        return frozenset()
    return frozenset(
        name
        for node in ast.walk(tree)
        if isinstance(node, ast.Global)
        for name in node.names
    )


def snapshot(module: types.ModuleType) -> dict[str, tuple]:
    """Every name *module* binds (``Class.method`` for its own classes' methods),
    with what holds it."""
    rebound = _rebound(module)
    held: dict[str, tuple] = {}
    for name, value in list(vars(module).items()):
        if name.startswith("__") or name in rebound:
            continue
        held[name] = _parts(value)
        if isinstance(value, type) and value.__module__ == module.__name__:
            for attr, inner in list(vars(value).items()):
                if not attr.startswith("__") and _method(inner):
                    held[f"{name}.{attr}"] = _parts(inner)
    return held


def _now(module: types.ModuleType, key: str) -> tuple:
    name, _, attr = key.partition(".")
    value = vars(module).get(name, _MISSING)
    if attr and value is not _MISSING:
        value = vars(value).get(attr, _MISSING) if isinstance(value, type) else _MISSING
    return (_MISSING,) if value is _MISSING else _parts(value)


def changed(module: types.ModuleType, held: dict[str, tuple]) -> list[str]:
    """The names of *held* that *module* no longer holds as it did."""
    out = []
    for key, parts in held.items():
        now = _now(module, key)
        if len(now) != len(parts) or any(a is not b for a, b in zip(now, parts)):
            out.append(key)
    return out


def restore(module: types.ModuleType, held: dict[str, tuple], keys: list[str]) -> None:
    """Put back what *module* held under *keys*: a module's names first, then
    the methods of the classes it held."""
    for key in sorted(keys, key=lambda k: "." in k):
        parts = held[key]
        name, _, attr = key.partition(".")
        if attr:
            setattr(
                held[name][0] if name in held else getattr(module, name), attr, parts[0]
            )
        else:
            setattr(module, name, parts[0])
        if len(parts) == 4:
            func = _function(parts[0])
            func.__code__, func.__defaults__, func.__kwdefaults__ = parts[1:]


class _Recording(importlib.abc.Loader):
    """A judge's own loader, which records the judge once it has run."""

    def __init__(self, inner: Any, record) -> None:
        self._inner = inner
        self._record = record

    def create_module(self, spec):
        return self._inner.create_module(spec)

    def exec_module(self, module: types.ModuleType) -> None:
        self._inner.exec_module(module)
        self._record(module)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class Watch(importlib.abc.MetaPathFinder):
    """Records each judge, and each module the judges rely on, as it is
    imported, and says what a test left changed: a judge fails it
    (:meth:`left_changed`); what the judges rely on is, for now, reported
    (:meth:`relied_on_changed`) until the leaks of the existing tests are
    known and fixed."""

    def __init__(
        self, names: frozenset[str], relied_on: frozenset[str] = frozenset()
    ) -> None:
        self.names = names
        self.relied_on = relied_on
        self.modules: dict[str, types.ModuleType] = {}
        self.held: dict[str, dict[str, tuple]] = {}
        self.reports: list[str] = []
        self._finding: set[str] = set()
        for name, module in list(sys.modules.items()):
            if self.watches(name) and isinstance(module, types.ModuleType):
                self.record(module)

    def watches(self, name: str) -> bool:
        return _under(name, self.names) or _under(name, self.relied_on)

    def judges(self, name: str) -> bool:
        return _under(name, self.names)

    def record(self, module: types.ModuleType) -> None:
        self.modules[module.__name__] = module
        self.held[module.__name__] = snapshot(module)

    def find_spec(self, fullname, path, target=None):
        if fullname in self._finding or not self.watches(fullname):
            return None
        self._finding.add(fullname)
        try:
            for finder in sys.meta_path:
                find = getattr(finder, "find_spec", None)
                if finder is self or find is None:
                    continue
                spec = find(fullname, path, target)
                if spec is not None:
                    break
            else:
                return None
        finally:
            self._finding.discard(fullname)
        if spec.loader is not None and hasattr(spec.loader, "exec_module"):
            spec.loader = _Recording(spec.loader, self.record)
        return spec

    def left_changed(self) -> list[str]:
        """What is changed in every judge recorded so far, each put back."""
        found = []
        for name, module in list(self.modules.items()):
            if not self.judges(name):
                continue
            if sys.modules.get(name, module) is not module:
                sys.modules[name] = module
                found.append(f"{name} (replaced in sys.modules)")
            keys = changed(module, self.held[name])
            if keys:
                restore(module, self.held[name], keys)
                found.extend(f"{name}.{key}" for key in keys)
        return found

    def relied_on_changed(self, where: Path | str) -> list[str]:
        """What is changed in the modules the judges rely on, reported against
        *where* and taken as their new state: nothing is put back yet, so the
        run measures the leaks of today's tests without changing what they
        see. A later change is reported against its own test module."""
        found = []
        for name, module in list(self.modules.items()):
            if self.judges(name):
                continue
            current = sys.modules.get(name, module)
            if current is not module and isinstance(current, types.ModuleType):
                found.append(f"{name} (replaced in sys.modules)")
                self.record(current)
                continue
            keys = changed(module, self.held[name])
            if keys:
                found.extend(f"{name}.{key}" for key in keys)
                self.record(module)
        if found:
            self.reports.append(f"{_relative(where)}: " + ", ".join(found))
        return found


def _relative(where: Path | str) -> str:
    try:
        return Path(where).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(where)


def message(where: Path | str, left: list[str]) -> str:
    return (
        f"{_relative(where)} left the judges of GAGOS changed for the tests after it: "
        + ", ".join(left)
        + ". A test may change a judge for itself (monkeypatch undoes it), never "
        "leave it changed; each is put back (tests/judge_guard.py)."
    )


def install() -> Watch:
    """The run's one watch, first on ``sys.meta_path``."""
    for finder in sys.meta_path:
        # By name: a second import of this file under another name is the same
        # watch, never a second one.
        if type(finder).__name__ == "Watch" and hasattr(finder, "left_changed"):
            return finder
    watch = Watch(*lists())
    sys.meta_path.insert(0, watch)
    return watch
