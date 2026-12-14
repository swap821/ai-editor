"""The self-model's refusal groups: the causes once counted as other."""

from __future__ import annotations

import pytest

from aios.operations.self_model import (
    GAGOS,
    OPERATOR,
    OUTSIDE,
    compose,
    friction_gaps,
)

PLAN_LIMIT_TEXT = "You've hit your weekly limit · resets 9pm"
UNRELATED_TEXT = "the moon was in the wrong phase"

GROUP_TEXTS = [
    ("unfixed", "the fix was applied but warnings remain"),
    ("unfixed", "the fix was applied but 1 warning remains"),
    ("change-bound", "the change is 40 lines from the nearest warning"),
    ("change-bound", "the 1 warning(s) is too far from the change"),
    ("change-bound", "the change has 300 lines; the bound is 200"),
    ("sandbox-down", "run refused. sandbox: unavailable"),
    ("envelope-full", "all 5 missions are used in this envelope"),
    ("test-shape", "the new test has no test with an expectation"),
    ("test-shape", "the new test reaches outside itself"),
    ("untested", "no test in the project exercises this file"),
]


def _gaps(text: str):
    return friction_gaps([{"text": text, "subject": "a.py"}], days=7)


@pytest.mark.parametrize(("group", "text"), GROUP_TEXTS)
def test_refusal_text_is_found_in_its_group(group: str, text: str) -> None:
    assert [g.key for g in _gaps(text)] == [f"friction:{group}"]


def test_plan_limit_refusal_is_found_in_the_plan_limit_group() -> None:
    assert [g.key for g in _gaps(PLAN_LIMIT_TEXT)] == ["friction:plan-limit"]


def test_plan_limit_refusal_says_the_plans_were_at_their_usage_limits() -> None:
    (gap,) = _gaps(PLAN_LIMIT_TEXT)
    assert "my models' plans were at their usage limits" in gap.what


def test_plan_limit_gap_is_owned_by_outside() -> None:
    model = compose(_gaps(PLAN_LIMIT_TEXT))
    assert len(model.owned(OUTSIDE)) == 1


def test_plan_limit_gap_is_not_owned_by_gagos() -> None:
    model = compose(_gaps(PLAN_LIMIT_TEXT))
    assert model.owned(GAGOS) == ()


@pytest.mark.parametrize(
    "text",
    [
        "run refused. sandbox: unavailable",
        "all 5 missions are used in this envelope",
    ],
)
def test_sandbox_down_and_envelope_full_gaps_are_owned_by_operator(
    text: str,
) -> None:
    model = compose(_gaps(text))
    assert len(model.owned(OPERATOR)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "the fix was applied but warnings remain",
        "the change is 40 lines from the nearest warning",
        "the new test reaches outside itself",
        "no test in the project exercises this file",
    ],
)
def test_other_new_groups_are_owned_by_gagos(text: str) -> None:
    model = compose(_gaps(text))
    assert len(model.owned(GAGOS)) == 1


def test_text_matching_no_group_still_counts_as_other() -> None:
    assert [g.key for g in _gaps(UNRELATED_TEXT)] == ["friction:other"]
