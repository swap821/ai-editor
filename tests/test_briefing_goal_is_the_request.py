"""read_briefing refuses a goal that restates the briefing job."""

from __future__ import annotations

import pytest

from aios.domain.local_workforce.goal_jobs import BRIEFING_ANSWER, read_briefing

RESTATED_REASON = "the goal restates the job, not the request"


@pytest.mark.parametrize(
    "goal",
    [
        "Prepare a briefing for a stronger model from the given request.",
        "Prepare a briefing for a stronger model based on the provided request.",
        "Prepare a briefing to improve test-writing instructions for the recurring failure",
    ],
)
def test_goal_restating_the_job_is_refused(goal: str) -> None:
    data = dict(BRIEFING_ANSWER, goal=goal)
    assert read_briefing(data) == (False, RESTATED_REASON)


def test_the_qualification_answer_is_accepted() -> None:
    assert read_briefing(BRIEFING_ANSWER) == (True, "")


def test_an_ordinary_goal_is_accepted() -> None:
    data = dict(BRIEFING_ANSWER, goal="Fix the login page so it shows errors once.")
    assert read_briefing(data) == (True, "")
