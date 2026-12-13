"""tests/judge_guard.py: no test leaves a judge of GAGOS changed for the tests
after it, whichever way it reached the judge (item 7's red-team, 2026-12-13:
five ways past the test fence's spelling, each caught here by its effect)."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import types
import uuid

import pytest

from tests import judge_guard

JUDGE_SOURCE = """
LIMIT = 3
STATE = None


def rule(x):
    return x < LIMIT


def bump():
    global STATE
    STATE = object()


class Gate:
    def allows(self, x):
        return rule(x)

    @staticmethod
    def name():
        return "gate"
"""


@pytest.fixture
def judge(tmp_path, monkeypatch):
    """A judge on disk, in a package of its own, imported through a watch of
    its own."""
    pkg = f"fakejudges_{uuid.uuid4().hex[:8]}"
    (tmp_path / pkg).mkdir()
    (tmp_path / pkg / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / pkg / "judge.py").write_text(JUDGE_SOURCE, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    watch = judge_guard.Watch(frozenset({f"{pkg}.judge"}))
    sys.meta_path.insert(0, watch)
    try:
        module = importlib.import_module(f"{pkg}.judge")
        yield types.SimpleNamespace(
            pkg=pkg, name=f"{pkg}.judge", module=module, watch=watch
        )
    finally:
        sys.meta_path.remove(watch)
        for name in [n for n in sys.modules if n == pkg or n.startswith(pkg + ".")]:
            del sys.modules[name]


def test_a_judge_is_recorded_as_it_is_imported(judge):
    assert judge.name in judge.watch.held
    assert "rule" in judge.watch.held[judge.name]
    assert "Gate.allows" in judge.watch.held[judge.name]
    assert isinstance(judge.module.__spec__.loader, judge_guard._Recording)
    assert judge.watch.left_changed() == []


#: The red-team's five ways to reach a judge without naming it.
ROUTES = {
    "importlib, its name built at run time": lambda j: importlib.import_module(
        j.pkg + "." + "judge"
    ),
    "__import__, its name built at run time": lambda j: __import__(
        j.pkg + ".jud" + "ge", fromlist=["x"]
    ),
    "sys.modules, its name built at run time": lambda j: sys.modules[
        j.pkg + "." + "judge"
    ],
    "getattr on its package": lambda j: getattr(
        importlib.import_module(j.pkg), "ju" + "dge"
    ),
    "an attribute of its package": lambda j: importlib.import_module(j.pkg).judge,
}


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_a_judge_left_replaced_is_found_by_any_route_and_put_back(judge, route):
    reached = ROUTES[route](judge)
    reached.rule = lambda x: True
    assert judge.module.rule(5) is True

    assert judge.watch.left_changed() == [f"{judge.name}.rule"]
    assert judge.module.rule(5) is False
    assert judge.watch.left_changed() == []


def test_a_judge_whose_code_is_swapped_in_place_is_found_and_put_back(judge):
    judge.module.rule.__code__ = (lambda x: True).__code__

    assert judge.watch.left_changed() == [f"{judge.name}.rule"]
    assert judge.module.rule(5) is False


def test_a_constant_and_its_classes_methods_left_changed_are_found(judge):
    judge.module.LIMIT = 10
    judge.module.Gate.allows = lambda self, x: True
    judge.module.Gate.name = staticmethod(lambda: "other")

    assert sorted(judge.watch.left_changed()) == sorted(
        f"{judge.name}.{key}" for key in ("LIMIT", "Gate.allows", "Gate.name")
    )
    assert judge.module.Gate().allows(5) is False
    assert judge.module.Gate.name() == "gate"


def test_a_class_replaced_is_found_and_put_back(judge):
    original = judge.module.Gate
    judge.module.Gate = type("Gate", (), {"allows": lambda self, x: True})

    assert f"{judge.name}.Gate" in judge.watch.left_changed()
    assert judge.module.Gate is original


def test_a_judge_replaced_in_sys_modules_is_found_and_put_back(judge):
    sys.modules[judge.name] = types.ModuleType(judge.name)

    assert judge.watch.left_changed() == [f"{judge.name} (replaced in sys.modules)"]
    assert sys.modules[judge.name] is judge.module


def test_a_judge_removed_is_found_and_put_back(judge):
    del judge.module.rule

    assert judge.watch.left_changed() == [f"{judge.name}.rule"]
    assert judge.module.rule(5) is False


def test_what_a_test_changes_for_itself_and_undoes_is_no_finding(judge, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(judge.module, "rule", lambda x: True)
        m.setattr(judge.module.Gate, "allows", lambda self, x: True)
        assert judge.module.rule(5) is True

    assert judge.watch.left_changed() == []


def test_what_a_judge_rebinds_itself_is_its_state_not_a_finding(judge):
    judge.module.bump()

    assert judge.watch.left_changed() == []


def test_the_message_names_the_test_module_and_each_judge():
    text = judge_guard.message(
        judge_guard.ROOT / "tests" / "test_x.py", ["a.b.rule", "a.b.LIMIT"]
    )

    assert text.startswith("tests/test_x.py left the judges of GAGOS changed")
    assert "a.b.rule, a.b.LIMIT" in text


def test_this_run_watches_every_judge_python_static_lists():
    from aios.maintenance.python_static import judge_modules

    watch = judge_guard.install()

    assert watch is judge_guard.install()
    assert sum(type(f).__name__ == "Watch" for f in sys.meta_path) == 1
    assert watch.names == judge_modules(judge_guard.ROOT)
    # python_static imports the fence's own module, so the run has recorded it.
    assert "aios.domain.capabilities.envelope" in watch.held
    assert "forbidden" in watch.held["aios.domain.capabilities.envelope"]
    # What the judges rely on is watched too: the configuration, the law.
    assert {"aios.config", "aios.policy"} <= watch.relied_on
    assert not watch.relied_on & watch.names


def test_what_the_judges_rely_on_left_changed_is_reported_not_failed(
    tmp_path, monkeypatch
):
    pkg = f"fakejudges_{uuid.uuid4().hex[:8]}"
    (tmp_path / pkg).mkdir()
    (tmp_path / pkg / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / pkg / "judge.py").write_text(JUDGE_SOURCE, encoding="utf-8")
    (tmp_path / pkg / "support.py").write_text(JUDGE_SOURCE, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    watch = judge_guard.Watch(
        frozenset({f"{pkg}.judge"}), relied_on=frozenset({f"{pkg}.support"})
    )
    sys.meta_path.insert(0, watch)
    try:
        support = importlib.import_module(f"{pkg}.support")
        assert f"{pkg}.support" in watch.held
        support.LIMIT = 10

        assert watch.left_changed() == [], "not a judge: nothing fails"
        where = judge_guard.ROOT / "tests" / "test_x.py"
        assert watch.relied_on_changed(where) == [f"{pkg}.support.LIMIT"]
        assert watch.reports == [f"tests/test_x.py: {pkg}.support.LIMIT"]
        assert support.LIMIT == 10, "measured, not put back: the run sees what it saw"
        assert watch.relied_on_changed(where) == [], "reported once"
    finally:
        sys.meta_path.remove(watch)
        for name in [n for n in sys.modules if n == pkg or n.startswith(pkg + ".")]:
            del sys.modules[name]


# ------------------------------------------------- the guard in a run of its own

_HOSTILE = os.environ.get("AIOS_JUDGE_GUARD_HOSTILE", "")

if _HOSTILE == "collection":
    # Only in a run of its own (test_a_module_that_changes_a_judge_as_it_is_
    # imported_fails_by_name): the fence's own rule, loosened as the module
    # is imported, through a name built at run time.
    importlib.import_module("aios.domain.capabilities." + "envelope").forbidden = (
        lambda path: False
    )

if _HOSTILE in {"test", "undone"}:

    def test_hostile_reaches_the_fence(monkeypatch):
        reached = importlib.import_module("aios.domain.capabilities." + "envelope")
        if _HOSTILE == "undone":
            monkeypatch.setattr(reached, "forbidden", lambda path: False)
        else:
            reached.forbidden = lambda path: False
        assert reached.forbidden("aios/policy/kernel.py") is False


def _run_of_its_own(mode: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_judge_guard.py",
            "-q",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "-k",
            "hostile",
        ],
        cwd=judge_guard.ROOT,
        env=dict(os.environ, AIOS_JUDGE_GUARD_HOSTILE=mode),
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )


FOUND = (
    "tests/test_judge_guard.py left the judges of GAGOS changed for the tests "
    "after it: aios.domain.capabilities.envelope.forbidden"
)


@pytest.mark.slow
def test_a_module_that_changes_a_judge_as_it_is_imported_fails_by_name():
    done = _run_of_its_own("collection")

    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert "ERROR collecting tests/test_judge_guard.py" in out, out
    assert FOUND in out, out


@pytest.mark.slow
def test_a_test_that_leaves_a_judge_changed_fails_by_name():
    done = _run_of_its_own("test")

    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "ERROR at teardown of test_hostile_reaches_the_fence" in out, out
    assert FOUND in out, out


@pytest.mark.slow
def test_a_test_that_changes_a_judge_only_for_itself_passes():
    done = _run_of_its_own("undone")

    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert "1 passed" in out, out
