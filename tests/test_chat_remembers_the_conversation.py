"""The signed-in chat remembers the conversation (2026-12-22, the 30 days).

Asked "How does a binary search work?" and then "Explain it with a short
example", GAGOS explained its own permissions: a signed-in turn sent the model
its persona, a block of internal digests and ids, and the current message only.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from aios.api import main as api_main
from aios.api.deps import get_identity_service, get_memory_authority
from aios.api.routes import chat as chat_route
from aios.application.intelligence import authenticated_chat
from aios.application.intelligence.authenticated_chat import (
    AuthenticatedChatRepresentation,
)
from aios.core.failover import FailoverChatClient

FIRST = "How does a binary search work?"
ANSWER = "It halves a sorted list again and again."
NEXT = "Explain it with a short example"


class Model:
    """The model server: what it was sent, and one fixed answer."""

    def __init__(self, host: str = "http://127.0.0.1:11434") -> None:
        self.host = host
        self.sent: list[list[dict[str, Any]]] = []

    def stream_chat(self, messages, *, tools=None, model=None) -> Iterator[str]:
        self.sent.append(messages)
        yield from (ANSWER[:10], ANSWER[10:])


@pytest.fixture()
def model():
    served = Model()
    app = api_main.app
    app.dependency_overrides[api_main.get_ollama_client] = lambda: served
    for other in (
        api_main.get_bedrock_client,
        api_main.get_gemini_client,
        api_main.get_openai_client,
        api_main.get_anthropic_client,
    ):
        app.dependency_overrides[other] = lambda: None
    app.dependency_overrides[api_main.get_semantic_indexer] = lambda: None
    try:
        yield served
    finally:
        app.dependency_overrides.clear()


def _say(client: TestClient, text: str) -> str:
    response = client.post("/api/v1/chat", json={"transcript": text})
    assert response.status_code == 200, response.text
    assert "event: done" in response.text, response.text
    return response.text


def _session(client: TestClient) -> str:
    principal = get_identity_service().get_authenticated_principal(
        client.cookies.get("session_id")
    )
    assert principal is not None
    return principal.session_id


def test_the_next_message_carries_the_conversation(model) -> None:
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        _say(client, FIRST)
        _say(client, NEXT)
    first, second = model.sent
    assert [m["role"] for m in first] == ["system", "user"]
    assert second[1:] == [
        {"role": "user", "content": FIRST},
        {"role": "assistant", "content": ANSWER},
        {"role": "user", "content": NEXT},
    ]


def test_the_model_reads_what_is_for_it_and_no_bookkeeping(model) -> None:
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        _say(client, FIRST)
    prompt = model.sent[0][0]["content"]
    assert "do not claim tool or execution authority" in prompt
    for internal in ("digest", "request_id", "forbidden_fields", FIRST):
        assert internal not in prompt


def test_another_session_does_not_see_it(model) -> None:
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        _say(client, FIRST)
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        _say(client, NEXT)
    assert [m["role"] for m in model.sent[1]] == ["system", "user"]


def test_a_cloud_model_never_reads_it_and_is_not_kept(model) -> None:
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        _say(client, FIRST)
        model.host = "https://ollama.example.com"
        _say(client, NEXT)
        kept = get_memory_authority().local_conversation_history(
            _session(client), thread="chat"
        )
    assert ANSWER not in str(model.sent[1])
    assert [m["content"] for m in kept] == [FIRST, ANSWER]


def test_what_claude_answered_belongs_to_the_conversation(model, monkeypatch) -> None:
    """ "Ask Claude" is one question of the same chat (2026-12-27): Claude reads
    nothing of it, but the next message to the local model may mean its answer."""
    claude = type(model)()
    chain = FailoverChatClient([(claude, "claude-sonnet-5-5", "plan")])
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        _say(client, FIRST)
        with monkeypatch.context() as asked:
            asked.setattr(
                chat_route, "_select_chat_client", lambda *a, **k: (chain, "claude")
            )
            _say(client, "And what does Claude say?")
        _say(client, NEXT)
    assert FIRST not in str(claude.sent[0]) and ANSWER not in str(claude.sent[0])
    assert "And what does Claude say?" in [m["content"] for m in model.sent[-1]]


def test_local_work_and_the_chat_keep_their_own_threads(model) -> None:
    """A long chat pushed into Work's prompt would crowd out its small context."""
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        session, memory = _session(client), get_memory_authority()
        memory.record_local_conversation(session, "write it", "written")
        _say(client, FIRST)
        work = memory.local_conversation_history(session)
    assert [m["role"] for m in model.sent[0]] == ["system", "user"]
    assert [m["content"] for m in work] == ["write it", "written"]


def test_a_long_message_leaves_less_room_for_the_conversation(model) -> None:
    """The reply must fit too: the whole prompt is budgeted, not the history."""
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        memory, session = get_memory_authority(), _session(client)
        for n in range(8):
            memory.record_local_conversation(
                session, f"question {n}", "word " * 150, thread="chat"
            )
        _say(client, "short?")
        _say(client, "long " * 390)
    short, long = ([m["content"] for m in sent] for sent in model.sent)
    earlier_read = [sum(map(len, prompt[1:-1])) for prompt in (short, long)]
    assert 0 < earlier_read[1] < earlier_read[0]
    for prompt in (short, long):
        assert sum(map(len, prompt)) <= authenticated_chat._PROMPT_CHARS


# -- how much of it --------------------------------------------------------------


def _reader(conversation) -> AuthenticatedChatRepresentation:
    unused = SimpleNamespace()
    return AuthenticatedChatRepresentation(
        principal=SimpleNamespace(session_id="s"),
        constitution_authority=unused,
        preference_store=unused,
        project_passport_store=unused,
        correction_store=unused,
        conversation_state=unused,
        representative_context_store=unused,
        emergency_stop=unused,
        conversation=conversation,
    )


def _exchange(name: str, size: int) -> list[dict[str, str]]:
    return [
        {"role": "user", "content": name},
        {"role": "assistant", "content": name * (size - 1)},
    ]


def test_the_newest_whole_exchanges_that_fit_are_read(monkeypatch) -> None:
    monkeypatch.setattr(authenticated_chat, "_CONVERSATION_CHARS", 100)
    old, middle, new = _exchange("a", 20), _exchange("b", 60), _exchange("c", 40)
    reader = _reader(lambda session: [*old, *middle, *new])
    assert reader._earlier_messages("local", room=999) == [*middle, *new]
    assert reader._earlier_messages("local", room=50) == new
    assert reader._earlier_messages("local", room=-1) == []
    assert reader._earlier_messages("cloud", room=999) == []
    too_long = _reader(lambda session: [*new, *_exchange("d", 101)])
    assert too_long._earlier_messages("local", room=999) == []


def test_a_conversation_that_cannot_be_read_does_not_stop_the_reply() -> None:
    def broken(session: str):
        raise RuntimeError("no working memory")

    assert _reader(broken)._earlier_messages("local", room=999) == []
    assert _reader(None)._earlier_messages("local", room=999) == []
