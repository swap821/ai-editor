"""A colony keeps a test file with the code it tests (2026-12-14, the operator's
choice). Item 4a's mission (mission-c22a98716247) was split by the decomposer
into ``self_model.py`` and its new test file, each written by a writer that never
sees the other part's file; the test's writer guessed the function's arguments
and all 11 new tests failed in the sandbox. Pinned here, without a model:

* a part of only test files joins the part with the code it tests (by name,
  else the first code part), for the decomposer's split and a remembered one;
* a split left with one part is worked as one;
* a split with no test-only part, or of only tests, is left as it is;
* the decomposer is told so.
"""

from __future__ import annotations

import threading

import pytest

from aios.agents import swarm
from aios.agents.swarm import ColonyPart, is_test_file, keep_tests_with_code
from aios.agents.swarm_patterns import SwarmPatternMemory
from aios.core.verification_strength import VerificationStrength

CODE = "aios/operations/self_model.py"
TEST = "tests/test_self_model_refusal_groups.py"
OTHER_CODE = "aios/operations/model_availability.py"
GOAL = "Name the causes of the refusals my self-model counts as other."


@pytest.mark.parametrize(
    ("path", "test"),
    [
        (TEST, True),
        ("tests/self_model_test.py", True),
        ("frontend/src/x/CognitiveGrasp.test.tsx", True),
        ("frontend/src/x/lattice.spec.ts", True),
        ("frontend/src/x/thing.test.mjs", True),
        (CODE, False),
        ("frontend/src/x/CognitiveGrasp.tsx", False),
        ("frontend/src/x/testing.ts", False),
        ("aios/testkit.py", False),
    ],
)
def test_what_a_test_file_is(path, test) -> None:
    assert is_test_file(path) is test


def test_a_test_only_part_joins_the_code_it_tests() -> None:
    parts = [ColonyPart((CODE,), "add the groups"), ColonyPart((TEST,), "test them")]
    (one,) = keep_tests_with_code(parts, [CODE, TEST])
    assert one.files == (CODE, TEST)
    assert one.work == "add the groups; test them"


def test_it_joins_the_part_whose_file_its_name_names() -> None:
    files = [OTHER_CODE, CODE, TEST]
    parts = [
        ColonyPart((OTHER_CODE,), "a"),
        ColonyPart((CODE,), "b"),
        ColonyPart((TEST,), "c"),
    ]
    got = keep_tests_with_code(parts, files)
    assert [p.files for p in got] == [(OTHER_CODE,), (CODE, TEST)]


def test_a_frontend_test_joins_its_component_not_a_longer_name() -> None:
    comp = "frontend/src/x/CognitiveGrasp.tsx"
    trail = "frontend/src/x/cognitiveGraspTrail.ts"
    test = "frontend/src/x/CognitiveGrasp.test.tsx"
    parts = [
        ColonyPart((trail,), "a"),
        ColonyPart((comp,), "b"),
        ColonyPart((test,), "c"),
    ]
    got = keep_tests_with_code(parts, [comp, trail, test])
    assert [p.files for p in got] == [(trail,), (comp, test)]


def test_a_test_naming_no_code_joins_the_first_code_part() -> None:
    files = [CODE, OTHER_CODE, "tests/test_unrelated.py"]
    parts = [ColonyPart((f,), f) for f in files]
    got = keep_tests_with_code(parts, files)
    assert [p.files for p in got] == [(CODE, "tests/test_unrelated.py"), (OTHER_CODE,)]


@pytest.mark.parametrize(
    "parts",
    [
        [ColonyPart((CODE,), "a"), ColonyPart((OTHER_CODE,), "b")],
        [ColonyPart((TEST,), "a"), ColonyPart(("tests/test_other.py",), "b")],
        [ColonyPart((CODE, TEST), "a"), ColonyPart((OTHER_CODE,), "b")],
        [],
    ],
)
def test_other_splits_are_left_as_they_are(parts) -> None:
    files = [f for p in parts for f in p.files]
    assert keep_tests_with_code(parts, files) == parts


def _admit(log: list):
    lock = threading.Lock()

    def admit(caste, run):
        with lock:
            log.append(caste)
        return run()

    return admit


def test_the_decomposers_code_and_test_split_is_worked_as_one() -> None:
    written: list = []
    admitted: list = []
    run = swarm.run_writer_colony(
        GOAL,
        [CODE, TEST],
        decompose=lambda: "1. files 1: add the groups\n2. files 2: test them",
        write_part=lambda part: written.append(part.files),
        admit=_admit(admitted),
    )
    assert run.scout == "single"
    assert written == [(CODE, TEST)]
    assert admitted == ["decomposer", "worker"]


def test_a_remembered_code_and_test_split_is_not_reused_apart(tmp_path) -> None:
    memory = SwarmPatternMemory(tmp_path / "memory.db")
    memory.record_attempt(
        GOAL,
        [f"{CODE}: add the groups", f"{TEST}: test them"],
        success=True,
        strength=VerificationStrength.STRONG,
    )
    written: list = []
    run = swarm.run_writer_colony(
        GOAL,
        [CODE, TEST],
        decompose=lambda: "1. files 1,2: all of it",
        write_part=lambda part: written.append(part.files),
        admit=_admit([]),
        pattern_memory=memory,
    )
    assert run.scout != "reused"
    assert written == [(CODE, TEST)]


def test_the_decomposer_is_told() -> None:
    assert (
        "a test file stays in the part with the code it tests"
        in swarm.COLONY_DECOMPOSER_SYSTEM
    )
