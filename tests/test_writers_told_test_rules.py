"""Every writer that writes tests is told the rule its reviewers hold tests to
(2026-12-15). Reviewers rejected new tests whose names left out what they
asserted (GAGOS's self-critic, goal gt-b3f3b15623), and no writer had been
told the rule."""

from __future__ import annotations

from aios.maintenance import daily_work as dw
from tools import gagos_daily as tool

PY = "aios/operations/example.py"
TS = "frontend/src/superbrain/lib/example.ts"
RULE = "says in its name what its assertions check"


def test_the_writers_note_and_the_reviewers_rule_name_the_same_check() -> None:
    assert RULE in dw.TEST_INTENT
    assert RULE in dw.TASK_TEST_INTENT
    assert RULE in dw.TEST_WRITING_NOTE
    assert RULE in dw.TASK_TEST_WRITING_NOTE


def test_a_tasks_writer_keeps_the_operators_exception_its_reviewers_keep() -> None:
    clause = "unless the operator's task asks for exactly that behaviour"
    assert clause in dw.TASK_TEST_INTENT
    assert clause in dw.TASK_TEST_WRITING_NOTE
    assert "unless" not in dw.TEST_WRITING_NOTE


def test_the_note_asks_for_one_behaviour_per_test_and_an_assertion_in_each() -> None:
    for note in (dw.TEST_WRITING_NOTE, dw.TASK_TEST_WRITING_NOTE):
        assert "one behaviour per test" in note
        assert "Every test asserts something" in note


def test_a_python_tasks_writer_is_told_the_note() -> None:
    assert dw.TASK_TEST_WRITING_NOTE in dw.task_system(PY)


def test_a_frontend_tasks_writer_is_told_the_note() -> None:
    assert dw.TASK_TEST_WRITING_NOTE in dw.task_system(TS)


def test_the_writer_of_a_task_over_several_files_is_told_the_note() -> None:
    assert dw.TASK_TEST_WRITING_NOTE in dw.task_files_system([PY, TS])


def test_a_first_tests_writer_is_told_the_note() -> None:
    assert dw.TEST_WRITING_NOTE in dw.TESTER_SYSTEM


def test_an_agent_writing_a_first_test_is_told_the_note() -> None:
    names = {
        TS: "example.ts",
        "frontend/src/superbrain/lib/example.test.ts": "example.test.ts",
    }
    goal = tool.first_test_goal(names, "frontend/src/superbrain/lib/example.test.ts")
    assert dw.TEST_WRITING_NOTE in goal
    assert "Write it with your file tools, beside its module." in goal


def test_an_agent_worker_on_a_goal_is_told_the_note() -> None:
    prompt = tool.agent_prompt("Make the change.", [PY])
    assert dw.TASK_TEST_WRITING_NOTE in prompt
