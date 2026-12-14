"""GAGOS's Python tests, and the fence around the tests that judge it
(2026-12-08: the operator signed ``tests/`` into GAGOS's envelope, and said
yes to letting it write the tests that prove its backend changes).

GAGOS may change a test module under ``tests/`` that tests what it may
change. It may never change, nor write, a test that judges it:

* a ``conftest.py``, a package file or a helper, which run under every test;
* a test in the red-team, architecture, golden or end-to-end folders;
* an organ's evidence test;
* a test that names a gate, the frozen core, the gates' re-exporters, a
  script that judges changes, CI or the repository's control files.

And it may never change a script that judges changes: what CI runs, every
checker and every prover. Pinned here: the rule on texts it is given, its
reach in the repository as it stands, the files a task may create, and the
three places a written test's new text is held to it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aios.maintenance import python_static as ps
from tools.gagos_daily_parts.task_jobs import creatable

ROOT = Path(__file__).resolve().parents[1]
JUDGES = ps.judge_modules(ROOT)


def test_gagos_python_reach_includes_its_tests() -> None:
    assert ps.TESTS == "tests/"
    assert ps.TESTS in ps.PYTHON_SCOPE


@pytest.mark.parametrize(
    "rel",
    [
        "tests/conftest.py",
        "tests/__init__.py",
        "tests/helpers.py",
        "tests/golden/conftest.py",
        "tests/test_data.json",
    ],
)
def test_only_a_test_module_is_ever_gagos(rel) -> None:
    assert not ps.is_python_test(rel)
    assert "is not a test module" in ps.fenced_test(rel, "x = 1\n", JUDGES)


@pytest.mark.parametrize("folder", ps.GUARD_TEST_FOLDERS)
def test_a_test_in_a_guard_folder_is_never_gagos(folder) -> None:
    rel = f"{folder}test_new.py"
    assert "judge GAGOS" in ps.fenced_test(rel, "def test_a():\n    pass\n", JUDGES)


@pytest.mark.parametrize(
    "text",
    [
        "from tools import gagos_daily as tool\n",
        "import tools.gagos_daily as tool\n",
        "import tools.gagos_daily_parts.writers\n",
        "from tools.gagos_daily_parts import review\n",
        "from aios.maintenance.daily_work_parts import ledger\n",
        "from aios.maintenance import daily_work as dw\n",
        "from aios.maintenance import python_static\n",
        "from aios.core.plan_cli import CodexClient\n",
        "from aios import security\n",
        "import aios.security.secret_scanner\n",
        "def test_a(monkeypatch):\n    monkeypatch.setattr('aios.security.x.y', 1)\n",
        "import importlib\nimportlib.import_module('aios.domain.capabilities.envelope')\n",
        "SOURCE = Path('tools/gagos_daily_parts/review.py').read_text()\n",
        "CI = Path('.github/workflows/ci.yml')\n",
        "REGISTER = ROOT / '.aios' / 'state' / 'CONSISTENCY_REGISTER.json'\n",
        "import pytest\npytestmark = pytest.mark.architecture\n",
        "from tools import check_canon_frozen\n",
        "import tools.learning_redteam_runner as runner\n",
    ],
)
def test_a_test_that_names_what_judges_gagos_is_never_gagos(text) -> None:
    refusal = ps.fenced_test("tests/test_new.py", text, JUDGES)
    assert refusal and "judges GAGOS" in refusal, text


@pytest.mark.parametrize(
    "text",
    [
        "from aios.core import model_availability\n",
        "from aios.core.model_availability import is_usage_limit_error\n",
        "from tools.gagos_daily_parts import propose\n",
        "import aios.securityx\n",
        "NOTE = 'tools/gagos_daily_partsx'\n",
    ],
)
def test_a_test_of_what_gagos_may_change_is_gagos(text) -> None:
    assert ps.fenced_test("tests/test_new.py", text, JUDGES) is None, text


def test_the_written_text_is_held_to_the_rule_new_or_changed() -> None:
    assert ps.fence_refusal(ROOT, "tests/test_new.py", "import aios\n") is None
    refused = ps.fence_refusal(
        ROOT, "tests/test_new.py", "from tools import gagos_daily\n"
    )
    assert refused and "tools.gagos_daily" in refused
    # Outside tests/, the editable list alone decides.
    assert (
        ps.fence_refusal(ROOT, "aios/x.py", "from tools import gagos_daily\n") is None
    )


def test_a_task_creates_only_a_test_module_under_tests(tmp_path) -> None:
    allowed = {"tests/test_a.py"}
    assert creatable(tmp_path, "tests/test_b.py", allowed)
    for rel in ("tests/conftest.py", "tests/__init__.py", "tests/helpers.py"):
        assert not creatable(tmp_path, rel, allowed), rel


def test_ci_scripts_are_read_from_the_workflows(tmp_path) -> None:
    assert ps.ci_scripts(tmp_path) == frozenset()
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "steps:\n  - run: python3 ../tools/some_runner.py --strict\n"
        "  - run: node tools/check-cycles.mjs\n",
        encoding="utf-8",
    )
    assert ps.ci_scripts(tmp_path) == frozenset({"tools/some_runner.py"})


def test_in_the_repository_no_judge_is_gagos_to_change() -> None:
    editable = set(ps.editable_python_files(ROOT))
    judges = ps.judge_scripts(ROOT)
    # The palette canon's two checkers judge every frontend change.
    assert {"tools/check_css_canon.py", "tools/check_canon_frozen.py"} <= judges
    assert editable.isdisjoint(judges)
    assert editable.isdisjoint(ps.organ_tests(ROOT))
    tests = {rel for rel in editable if rel.startswith(ps.TESTS)}
    assert tests, "GAGOS may change some of its Python tests"
    for rel in sorted(tests):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert ps.fenced_test(rel, text, JUDGES) is None, rel
    assert "tests/conftest.py" not in editable


@pytest.mark.parametrize(
    ("rel", "holds", "times"),
    [
        ("tools/gagos_daily_parts/task_jobs.py", "is_python_test(rel)", 1),
        # A task's files, a single file, and a parked change checked again
        # (_checked_again, 2026-12-13).
        ("tools/gagos_daily_parts/task_jobs.py", "or fence_refusal(", 3),
        (
            "tools/gagos_daily_parts/writers.py",
            "or fence_refusal(root, rel, texts[rel])",
            1,
        ),
    ],
)
def test_each_place_a_test_is_written_holds_the_fence(rel, holds, times) -> None:
    assert rel in ps.GATE_FILES
    assert (ROOT / rel).read_text(encoding="utf-8").count(holds) == times
