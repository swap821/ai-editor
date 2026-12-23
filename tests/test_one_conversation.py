"""The chat box holds one conversation (2026-12-23).

The face sends a question to the chat and a request to Work, and each kept its
own thread. On that day GAGOS made hello_world.py and, asked "what did you just
make for me?", answered that it had made nothing. The other way round "write it"
reached Work without a word of what "it" was.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aios.api.deps import get_identity_service, get_memory_authority, get_ollama_client
from aios.api.main import app
from aios.application.intelligence.transport_target import classify_transport
from aios.application.turns.one_conversation import (
    FilesWritten,
    chat_so_far,
    refers_back,
    remember_work,
)

from aios.core.failover import FailoverChatClient

# Reuses test_api's fixture rather than rebuilding it: a fake executor and a fake
# indexer, and no live Ollama.
from tests.test_api import client  # noqa: F401

IDEA = "I need a small script that prints the first ten square numbers."
REPLY = "Good idea. Start your message with 'write' and I will make it."
DONE = "The script is written. It prints 1 to 100."


class Model:
    """The model server: every prompt it was sent, and its fixed answers."""

    def __init__(self) -> None:
        self.host = "http://127.0.0.1:11434"
        self.chat_prompts: list[list[dict[str, Any]]] = []
        self.work_prompts: list[list[dict[str, Any]]] = []

    def list_models(self) -> dict:
        return {"available": True, "models": ["llama3.2:3b"]}

    def stream_chat(self, messages, *, tools=None, model=None) -> Iterator[str]:
        self.chat_prompts.append(messages)
        yield REPLY

    def chat(self, messages, *, tools=None, model=None) -> dict:
        self.work_prompts.append(list(messages))
        return {"role": "assistant", "content": DONE}


@pytest.fixture()
def model(client: TestClient) -> Model:  # noqa: F811
    served = Model()
    app.dependency_overrides[get_ollama_client] = lambda: served
    return served


def _ask(client: TestClient, text: str) -> None:  # noqa: F811
    answer = client.post("/api/v1/chat", json={"transcript": text})
    assert answer.status_code == 200 and "event: done" in answer.text, answer.text


def _work(client: TestClient, text: str) -> None:  # noqa: F811
    body = {
        "messages": [{"role": "user", "content": [{"text": text}]}],
        "modelId": "ollama.llama3.2:3b",
    }
    answer = client.post("/api/generate", json=body)
    assert answer.status_code == 200 and "event: done" in answer.text, answer.text


def _said(prompt: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(m["role"], str(m["content"])) for m in prompt if m["role"] != "system"]


def test_write_it_knows_what_it_is(client, model) -> None:  # noqa: F811
    _ask(client, IDEA)
    _work(client, "write it")
    said = _said(model.work_prompts[0])
    assert said[0] == ("user", IDEA)
    assert said[1] == ("assistant", REPLY)
    assert said[2][0] == "user" and "write it" in said[2][1]


def test_an_ordinary_request_is_sent_as_before(client, model) -> None:  # noqa: F811
    """With a chat in front of it the small model only talked, 0 of 4 files."""
    _ask(client, IDEA)
    _work(client, "write a python program to print hello world")
    assert [role for role, _ in _said(model.work_prompts[0])] == ["user"]
    assert IDEA not in str(model.work_prompts[0])


@pytest.mark.parametrize(
    ("request_", "back"),
    [
        ("write it", True),
        ("Write it!", True),
        ("yes, write it in python", True),
        ("make that shorter", True),
        ("fix this", True),
        ("make it print the first twenty instead", True),
        ("write a test for it", True),
        ("add a test for that", True),
        ("make isko chhota", True),
        ("write a python program to print hello world", False),
        ("write a function that adds two numbers", False),
        ("create a folder structure for my project", False),
        ("add a dark mode to the settings page", False),
        ("fix the login page: " + "it fails when the name is empty. " * 5, False),
    ],
)
def test_what_means_something_said_before(request_, back) -> None:
    assert refers_back(request_) is back


def test_the_chat_knows_what_was_made(client, model) -> None:  # noqa: F811
    _work(client, "write a script for square numbers")
    _ask(client, "What did you just make for me?")
    request, answer, question = _said(model.chat_prompts[0])
    assert request == ("user", "write a script for square numbers")
    assert answer == ("assistant", DONE)
    assert question == ("user", "What did you just make for me?")


def test_a_brain_elsewhere_never_gets_the_chat(client, model) -> None:  # noqa: F811
    _ask(client, IDEA)
    model.host = "https://ollama.example.com"
    _work(client, "write it")
    assert IDEA not in str(model.work_prompts[0])


def test_a_chain_that_may_end_in_the_cloud_never_gets_it(client, model) -> None:  # noqa: F811
    """If Ollama fails in mid-request, the next brain is sent the same messages."""
    chain = FailoverChatClient(
        [(model, "llama3.2:3b", "ollama"), (object(), "a-cloud-model", "bedrock")]
    )
    assert classify_transport(provider="ollama", clients=[chain]) == "cloud"


def _memory(client: TestClient):  # noqa: F811
    principal = get_identity_service().get_authenticated_principal(
        client.cookies.get("session_id")
    )
    return get_memory_authority(), principal.session_id


def test_a_long_chat_leaves_the_small_model_room_to_work(client) -> None:  # noqa: F811
    memory, session = _memory(client)
    for n in range(6):
        memory.record_local_conversation(
            session, f"question {n}", "word " * 100, thread="chat"
        )
    read = chat_so_far(memory, session)
    assert [m["content"] for m in read if m["role"] == "user"] == [
        "question 4",
        "question 5",
    ]
    memory.record_local_conversation(session, "a long one", "x " * 1500, thread="chat")
    assert chat_so_far(memory, session) == []


def _wrote(*paths: str, tool: str = "create_file", ended: str = "tool_result"):
    files = FilesWritten()
    for n, path in enumerate(paths):
        files.see(
            {
                "type": "tool_call",
                "tool": tool,
                "id": f"{n}",
                "input": {"filepath": path},
            }
        )
        files.see({"type": ended, "tool": tool, "id": f"{n}"})
    return files


def test_what_the_chat_remembers_of_a_work_request(client) -> None:  # noqa: F811
    memory, session = _memory(client)
    remember_work(memory, session, "write hello world", DONE)
    remember_work(memory, session, "write more", "line\n" * 4000)
    remember_work(memory, session, "write nothing", "  ")
    first, long = (
        m["content"]
        for m in memory.local_conversation_history(session, thread="chat")
        if m["role"] == "assistant"
    )
    assert first == DONE and len(long) < 3000


def test_only_a_write_that_happened_is_on_the_record(client) -> None:  # noqa: F811
    memory, session = _memory(client)
    _wrote("lab/a.py", "lab/b.py").remember(memory, session, "write both", "passed")
    _wrote("lab/a.py", tool="edit_file").remember(memory, session, "fix it", "failed")
    _wrote("lab/c.py", ended="tool_blocked").remember(memory, session, "no", "none")
    _wrote("lab/c.py", tool="read_file").remember(memory, session, "read", "none")
    kept = memory.local_conversation_history(session, thread="done")
    assert [m["content"] for m in kept] == [
        "write both",
        "created lab/a.py, created lab/b.py. Its test passed.",
        "fix it",
        "changed lab/a.py. Its test failed.",
    ]


def test_the_chat_is_told_as_a_fact_what_it_did(client, model) -> None:  # noqa: F811
    """A note at the end of the answer was not enough: "I can't create files"."""
    memory, session = _memory(client)
    for n in range(7):
        _wrote(f"lab/{n}.py").remember(memory, session, f"write {n}", "none")
    _ask(client, "What did you make?")
    facts = model.chat_prompts[0][0]["content"]
    assert 'asked to "write 6": created lab/6.py. It was not checked' in facts
    assert "lab/2.py" in facts and "lab/1.py" not in facts
    model.host = "https://ollama.example.com"
    _ask(client, "And now?")
    assert "lab/" not in str(model.chat_prompts[1])


def test_a_memory_that_fails_never_breaks_the_turn(monkeypatch) -> None:
    class Broken:
        def local_conversation_history(self, *_args, **_kwargs):
            raise RuntimeError("disk")

        record_local_conversation = local_conversation_history

    assert chat_so_far(Broken(), "s") == []
    remember_work(Broken(), "s", "write it", DONE)
    _wrote("lab/a.py").remember(Broken(), "s", "write it", "none")
