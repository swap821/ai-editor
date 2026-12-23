"""The end of a work answer reaches the operator, and its code is the code.

The gateway holds back the last 64 characters of a streamed answer, so that a
secret split over two pieces is still whole when it is scanned. For structured
turns (``/api/generate``) it forgot which event they belonged to: the ending
was dropped, or it came out in the ``code`` event in place of the program.
Every answer longer than 64 characters lost its last words this way. The older
tests used shorter ones.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aios.agents.tool_agent import _CODE_FENCE
from aios.agents.tool_loop_helpers import finish_code_only, finish_stream
from aios.api.deps import get_ollama_client
from aios.api.main import app
from aios.application.intelligence.gateway import (
    stream_structured_intelligence_request,
)
from aios.core.autonomy import UNGOVERNED_FIXTURE

# Reuses test_api's fixture rather than rebuilding it: it already wires FakeLLM
# (so /generate never reaches live Ollama), a fake executor and a fake indexer.
from tests.test_api import _sse_frames, client  # noqa: F401

PROGRAM = 'print("Hello, World!")'
LONG_PROGRAM = "\n".join(
    f'print("line {number} of a longer program")' for number in range(12)
)
AROUND = (
    "Here is your Python program:\n\n```python\n{program}\n```\n\n"
    "This simple script prints a greeting to the console. You can run it with:\n\n"
    "```bash\npython training_ground/hello_world.py\n```\n\nEnjoy it!"
)


def _through_the_gateway(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = stream_structured_intelligence_request(
        request_id=f"req-{uuid4().hex}",
        operator_identity_digest="operator-digest",
        constitution_digest="c" * 64,
        goal="write a small program",
        desired_outcome="a finished answer",
        target="local",
        delegated_authority_summary="tool calls remain capability-gated",
        model_call=lambda ctx: iter(events),
        emergency_stop=UNGOVERNED_FIXTURE,
    )
    return list(result.events)


def _words(text: str) -> Iterator[dict[str, Any]]:
    for word in re.findall(r"\S+\s*", text):
        yield {"type": "text", "text": word}


def _said(events: list[dict[str, Any]]) -> str:
    return "".join(event["text"] for event in events if event["type"] == "text")


def test_a_long_answer_keeps_its_ending() -> None:
    answer = "The file is written and its test passes. " * 5 + "Nothing else changed."
    events = _through_the_gateway([*_words(answer), {"type": "done"}])
    assert _said(events) == answer
    assert events[-1] == {"type": "done"}


@pytest.mark.parametrize("program", [PROGRAM, LONG_PROGRAM])
def test_the_code_event_holds_the_whole_program_and_nothing_else(program: str) -> None:
    answer = AROUND.format(program=program)
    events = _through_the_gateway(
        [
            *_words(answer),
            {"type": "code_chunk", "code": program, "language": "python"},
            {"type": "code", "code": program, "language": "python"},
            {"type": "done"},
        ]
    )
    assert _said(events) == answer
    # All of the text first, then the program, as one event.
    assert [event["type"] for event in events if event["type"] != "text"] == [
        "code_chunk",
        "code",
        "done",
    ]
    assert events[-2] == {"type": "code", "code": program, "language": "python"}


def test_what_was_said_before_a_question_for_approval_arrives_first() -> None:
    said = "I will write the program into the training ground, and then I will run its test."
    question = {"type": "human_required", "command": "create hello.py"}
    events = _through_the_gateway([*_words(said), question])
    assert _said(events) == said
    assert events[-1] == question


def test_a_secret_in_the_ending_or_in_the_code_stays_hidden() -> None:
    secret = "sk-abcdefghij1234567890ABCDEFGHIJ1234"
    talk = "Some words that make this answer longer than the part that is held back. "
    half = len(secret) // 2
    events = _through_the_gateway(
        [
            *_words(talk),
            {"type": "text", "text": "The key is " + secret[:half]},
            {"type": "text", "text": secret[half:]},
            {"type": "code", "code": f'KEY = "{secret}"', "language": "python"},
            {"type": "done"},
        ]
    )
    assert secret not in repr(events)
    assert secret[half:] not in _said(events)
    assert _said(events).startswith(talk + "The key is ")
    code = next(event["code"] for event in events if event["type"] == "code")
    assert "REDACTED" in code


@pytest.mark.parametrize("finish", [finish_stream, finish_code_only])
def test_the_code_event_only_repeats_the_answer(finish) -> None:
    """The filter scans the text and the code on their own. That is enough as long
    as the code is a copy: a secret can then not be half in one, half in the other."""
    answer = AROUND.format(program=LONG_PROGRAM)
    options = {"preview_limit": 1} if finish is finish_stream else {}
    events = list(finish(answer, code_fence=_CODE_FENCE, **options))
    code = [event["code"] for event in events if event["type"].startswith("code")]
    assert code and all(piece in answer for piece in code)


def test_the_mark_on_an_empty_answer_stays_on_it() -> None:
    """`placeholder` tells the pipeline that the model said nothing."""
    events = _through_the_gateway(
        [
            {"type": "text", "text": "(no ", "placeholder": True},
            {"type": "text", "text": "answer)", "placeholder": True},
            {"type": "done"},
        ]
    )
    assert _said(events) == "(no answer)"
    assert all(event["placeholder"] for event in events if event["type"] == "text")


def test_a_work_request_ends_with_its_last_words(client: TestClient) -> None:  # noqa: F811
    """The whole way: the request the face sends, and what it gets back."""
    answer = AROUND.format(program=PROGRAM)

    class Model:
        host = "http://127.0.0.1:11434"

        def list_models(self) -> dict:
            return {"available": True, "models": ["llama3.2:3b"]}

        def chat(self, messages, *, tools=None, model=None) -> dict:
            return {"role": "assistant", "content": answer}

    app.dependency_overrides[get_ollama_client] = Model
    response = client.post(
        "/api/generate",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"text": "write a python program to print hello world"}
                    ],
                }
            ],
            "modelId": "ollama.llama3.2:3b",
        },
    )
    assert response.status_code == 200
    frames = _sse_frames(response.text)
    said = "".join(
        frame["data"]["text"] for frame in frames if frame["event"] == "text_chunk"
    )
    assert said.endswith(answer)
    code = [frame["data"] for frame in frames if frame["event"] == "code"]
    assert [(block["code"], block["language"]) for block in code] == [
        (PROGRAM, "python")
    ]
    assert frames[-1]["event"] == "done"
