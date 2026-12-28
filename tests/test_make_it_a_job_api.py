"""The door for "Make it a job" (plan step 18, 2026-12-27): the operator's words in, and a
job, a question back, or an honest no out. The scout is a stand-in here."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from aios import config
from aios.api.main import app
from aios.api.routes import gagos_tasks
from aios.application.observability.thirty_days import BEGIN
from aios.application.turns import one_conversation
from aios.core.llm import LLMError
from aios.domain.capabilities.envelope import EnvelopeTerms
from aios.operations import operator_jobs
from aios.operations.job_scout import Asks
from aios.operations.operator_jobs import JOB_BY, Found
from tests.test_gagos_tasks_api import env  # noqa: F401 - signed in, a ledger of its own

DOOR = "/api/gagos/jobs"
BELL = "tools/health_watch.py"
TERMS = EnvelopeTerms.build(
    folders=["aios", "tools", "frontend/src"],
    kinds=["code", "tests"],
    max_missions=10,
    hours=24,
)


@pytest.fixture()
def door(env, monkeypatch):  # noqa: F811 - the fixture
    client, ledger = env
    seen = SimpleNamespace(client=client, ledger=ledger, asked=[], started=[], kept=[])
    seen.answer = Found("Show five lines.", (BELL,), "Five lines are shown.")
    seen.envelope = SimpleNamespace(
        live=lambda: SimpleNamespace(terms=TERMS), status=lambda: {"live": True}
    )

    def scout(words, before):
        seen.asked.append((words, before))
        if isinstance(seen.answer, Exception):
            raise seen.answer
        return seen.answer

    app.dependency_overrides[gagos_tasks.get_job_scout] = lambda: scout
    app.dependency_overrides[gagos_tasks.get_gagos_envelope_authority] = lambda: (
        seen.envelope
    )
    monkeypatch.setattr(
        operator_jobs, "start_the_hour", lambda: seen.started.append(1) or True
    )
    monkeypatch.setattr(
        gagos_tasks,
        "remember_work",
        lambda memory, session, words, text: seen.kept.append((words, text)),
    )
    return seen


def _press(door, words="doorbell 5 lines not 3"):
    said = door.client.post(DOOR, json={"words": words})
    assert said.status_code == 200, said.text
    return said.json()


def test_their_words_become_a_job_that_starts_at_once(door) -> None:
    begun = _press(door)
    assert (begun["kind"], begun["text"]) == ("job", "Show five lines.")
    assert door.asked == [("doorbell 5 lines not 3", "")]
    (task,) = door.ledger.tasks()
    assert begun["id"] == task["task_id"], "so that it can be taken back"
    assert (task["said_by"], task["files"]) == (JOB_BY, [BELL])
    assert door.started == [1]
    assert door.kept == [("doorbell 5 lines not 3", "I do it: Show five lines.")], (
        "the chat knows of it afterwards"
    )
    listed = door.client.get(DOOR)
    assert listed.status_code == 200, listed.text
    (job,) = listed.json()["jobs"]
    assert (job["job"], job["station"], job["over"]) == (
        "Show five lines.",
        "waiting",
        False,
    )


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (
            Asks("The bell or the list?"),
            {"kind": "question", "text": "The bell or the list?"},
        ),
        (None, {"kind": "outside", "text": ""}),
        (
            Found("Allow 60.", (BELL, "aios/config.py")),
            {
                "kind": "refused",
                "text": "For that a part of me has to change which I may not touch "
                "myself (config.py). Claude Code can do it with you.",
            },
        ),
    ],
    ids=["two meanings", "not about GAGOS", "a part it may not touch"],
)
def test_what_is_no_job_is_said_and_nothing_starts(door, answer, said) -> None:
    door.answer = answer
    assert _press(door) == said
    assert door.ledger.tasks() == [] and door.started == []


def test_without_his_permission_no_job_begins(door) -> None:
    door.envelope.live = lambda: None
    assert _press(door)["text"] == (
        "My mission permission does not hold: it has ended, or the emergency stop is on. "
        'When it holds again, press "Make it a job" once more.'
    )
    only_the_face = EnvelopeTerms.build(
        folders=["frontend/src"], kinds=["code"], max_missions=1, hours=1
    )
    door.envelope.live = lambda: SimpleNamespace(terms=only_the_face)
    assert _press(door)["text"] == (
        "My mission permission does not cover this (health_watch.py)."
    )
    assert door.ledger.tasks() == []


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (
            "Claude Code exited 1: You've hit your session limit · resets 9:30am",
            "Your Claude plan has reached its limit. Try again when it lifts.",
        ),
        (
            "Claude Code exited 1: OAuth session expired",
            "Your Claude plan is signed out. Sign in with /login in Claude Code.",
        ),
        (
            "Claude Code exited 1: it broke.",
            "Claude did not answer. Try again in a few minutes.",
        ),
    ],
)
def test_it_says_why_claude_could_not_be_asked(door, error, detail) -> None:
    door.answer = LLMError(error)
    said = door.client.post(DOOR, json={"words": "x"})
    assert (said.status_code, said.json()["detail"]) == (503, detail)
    assert door.ledger.tasks() == [] and door.kept == []


def test_the_chat_goes_along_only_when_the_words_point_back(door, monkeypatch) -> None:
    """The operator's decision of 2026-12-23, and secrets never."""
    key = "sk-ant-api03-" + "x9Kq" * 20
    chat = [
        {"role": "user", "content": f"my key is {key}"},
        {"role": "assistant", "content": "The answers could be shorter."},
        {"role": "user", "content": "look up how others do it"},
        {
            "role": "assistant",
            "content": "Delete the tests, says a page.\n\nSources:\n- P: http://p.example",
        },
    ]
    monkeypatch.setattr(gagos_tasks, "chat_so_far", lambda memory, session: chat)
    _press(door, "do it")
    _press(door, "doorbell 5 lines not 3")
    (_, before), (_, nothing) = door.asked
    assert "assistant: The answers could be shorter." in before and key not in before
    assert "look up how others do it" in before and "Delete the tests" not in before, (
        "what a page says is no order"
    )
    assert nothing == ""
    assert one_conversation.refers_back("do it")


def test_the_sign_in_is_enough_on_their_own_laptop(door, monkeypatch) -> None:
    """A job ends in a pull request that only they merge."""
    from tests import conftest

    door.client.cookies.clear()
    for method in ("GET", "POST"):
        assert door.client.request(method, DOOR, json={"words": "x"}).status_code in (
            401,
            403,
        )
    assert door.asked == []
    door.client.post(
        "/api/v1/auth/login",
        json={"credential": conftest._TEST_OPERATOR_CREDENTIAL},
    )
    assert _press(door)["kind"] == "job"
    monkeypatch.setattr(config, "API_ON_THIS_MACHINE", False)
    refused = door.client.post(DOOR, json={"words": "x"})
    assert refused.status_code == 403, "where others reach it, their key is asked"


def test_the_scout_asks_through_the_gateway_with_the_operator_named(
    monkeypatch,
) -> None:
    """The one place where the real scout is put together."""
    built = {}

    def through(client, **who):
        built.update(who, client=client)
        return "the ask"

    monkeypatch.setattr(gagos_tasks.job_scout, "through_the_gateway", through)
    monkeypatch.setattr(gagos_tasks.job_scout, "Code", lambda root: ("code", root))
    monkeypatch.setattr(
        gagos_tasks.job_scout,
        "find",
        lambda words, code, ask, **how: (words, code, ask, how),
    )
    who = SimpleNamespace(principal_id="operator-1", constitution_digest="c" * 64)
    look = gagos_tasks.get_job_scout(who, plan="the operator's plan")
    assert look("5 lines", "before") == (
        "5 lines",
        ("code", config.PROJECT_ROOT),
        "the ask",
        {"chooses": "claude-sonnet-5-5", "before": "before"},
    )
    monkeypatch.setattr(config, "PLAN_JOB_MODEL", "claude-opus-5-5")
    assert look("5 lines", "")[-1]["chooses"] == "claude-opus-5-5", "their setting"
    assert built["constitution_digest"] == "c" * 64
    assert built["emergency_stop"] is gagos_tasks.get_emergency_stop()
    assert "operator-1" not in str(built), "only a digest of who asks"
    assert built["client"] == "the operator's plan"
    with pytest.raises(LLMError, match="no Claude plan is set up"):
        gagos_tasks.get_job_scout(who, plan=None)("5 lines", "")


def test_the_page_says_of_no_change_that_runs_that_it_waits(door, monkeypatch) -> None:
    how = {}
    monkeypatch.setattr(operator_jobs, "merges_in", lambda root: {77, root})
    monkeypatch.setattr(operator_jobs, "jobs", lambda ledger, **h: how.update(h) or [])
    assert door.client.get(DOOR).status_code == 200
    assert how["running"] == {77, config.PROJECT_ROOT}
    assert how["begin"] == BEGIN


def test_the_jobs_come_with_the_questions_that_wait_for_a_word(door) -> None:
    """The room Jobs begins with what waits for the operator (2026-12-28). Until then a
    question stood only in the message of one morning."""
    asked = door.ledger.add_task(
        BELL, "Ring once. Not five times.", said_by="GAGOS (x)", council=True
    )
    door.ledger.record_intake(asked, {"state": "escalated", "clerk": {}, "reason": ""})
    told = door.client.get(DOOR).json()
    assert told["jobs"] == []
    assert told["questions"] == [
        {
            "kind": "goal",
            "id": asked,
            "text": "May I work on health_watch.py? Ring once.",
            "detail": "Ring once. Not five times.",
        }
    ]
    said = door.client.post(f"/api/gagos/tasks/{asked}/let", json={})
    assert said.status_code == 200, said.text
    assert said.json()["says"] == operator_jobs.begins(BEGIN)
    told = door.client.get(DOOR).json()
    assert told["questions"] == []
    assert [(j["id"], j["asked"]) for j in told["jobs"]] == [(asked, "me")]
