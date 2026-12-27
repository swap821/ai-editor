"""The first answer after a pause does not wait for the model (2026-12-23).

Loading it takes the operator's laptop about 18 s; the first word follows within
a second once it is there. The encoder that files a finished turn in memory took
another 9 to 27 s after the first answer, in which the face sent no next message.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aios.api import main as api_main
from aios.api.deps import get_emergency_stop, get_semantic_indexer
from aios.api.routes import chat as chat_route
from aios.core import model_calls
from aios.core.llm import LLMError
from aios.memory.embeddings import EmbeddingModel, cached_embedding_loads_enabled
from aios.memory.semantic import SemanticMemory

WARM = "/api/v1/chat/warm"


class Encoder:
    """In place of the one encoder every semantic store shares."""

    def __init__(self) -> None:
        self.loads: list[str] = []
        self.fails = False

    def instance(self) -> object:
        cached = cached_embedding_loads_enabled()
        self.loads.append("from the laptop" if cached else "from a website")
        if self.fails:
            raise OSError("not on this laptop")
        return self


class Model:
    model = "local-model"
    host = "http://127.0.0.1:11434"

    def __init__(self) -> None:
        self.encoder = Encoder()
        self.loads = 0
        self.fails = False
        self.entrances: list = []
        self.read: list[str] = []
        self.cannot_read = False
        self.held = False
        self.asked: list[list[dict]] = []

    def running_model_metrics(self) -> dict:
        held = [{"name": "local-model"}] if self.held else []
        return {"available": True, "models": [{"name": "another"}, *held]}

    def read_ahead(self, system: str) -> None:
        self.entrances.append(model_calls._ENTRANCE.get())
        assert self.encoder.loads == [], "the chat comes first"
        self.read.append(system)
        if self.cannot_read:
            raise LLMError("Ollama could not read ahead: offline")

    def stream_chat(self, messages, **_):
        self.asked.append(messages)
        yield "Hello."

    def load_model(self) -> None:
        # What every adapter does before it sends; it refuses an ungated call.
        self.entrances.append(model_calls._ENTRANCE.get())
        assert self.encoder.loads == [], "the chat model comes first"
        self.loads += 1
        if self.fails:
            raise LLMError("Ollama could not load 'local-model': offline")


@pytest.fixture()
def model(monkeypatch):
    served = Model()
    monkeypatch.setattr(EmbeddingModel, "instance", served.encoder.instance)
    api_main.app.dependency_overrides[api_main.get_ollama_client] = lambda: served
    try:
        yield served
    finally:
        api_main.app.dependency_overrides.clear()


def test_it_loads_the_model_for_the_signed_in_operator(model) -> None:
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        answer = client.post(WARM, json={})
        assert (answer.status_code, model.loads) == (200, 1), answer.text
        assert answer.json() == {"model": "local-model"}
        assert model.entrances == ["complete_compatibility"] * 2, "through the gateway"
        assert model.encoder.loads == ["from the laptop"]
        # What it loaded is what the memory reads and writes with.
        assert SemanticMemory().embedder is model.encoder


def test_it_reads_what_the_first_message_begins_with(model) -> None:
    """The first message read 883 tokens, 5 of the 8 seconds before its first word
    (measured on the operator's first talk, 2026-12-27). All but the last of them are
    the same in every message."""
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 200
        assert "Hello." in client.post("/api/v1/chat", json={"transcript": "Hi"}).text
    (read,), (messages,) = model.read, model.asked
    assert read.startswith(chat_route.CHAT_SYSTEM_PROMPT)
    assert messages[0]["content"].startswith(read)
    assert len(read) > 0.6 * len(messages[0]["content"]), "most of the prompt"


def test_a_model_that_was_there_already_reads_nothing_again(model) -> None:
    """It holds the conversation; this would push that out. A busy one answers late
    too, so Ollama is asked, not the clock."""
    model.held = True
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 200
    assert model.read == []


@pytest.mark.parametrize("host", ["http://ollama:11434", "http://192.168.1.50:11434"])
def test_only_a_model_on_this_laptop_reads_ahead(model, host) -> None:
    """What stands in the prompt of a local chat goes to no other machine."""
    model.host = host
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 200
    assert model.read == []


def test_reading_ahead_may_fail(model) -> None:
    model.cannot_read = True
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 200
    assert len(model.read) == 1 and model.encoder.loads == ["from the laptop"]


def test_without_the_chat_model_nothing_else_is_loaded(model) -> None:
    model.fails = True
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 503
    assert (model.loads, model.encoder.loads) == (1, [])


def test_the_memory_encoder_may_be_missing_or_switched_off(model) -> None:
    """The first turn then loads it, as before. Nobody waits for it here."""
    model.encoder.fails = True
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 200
        api_main.app.dependency_overrides[get_semantic_indexer] = lambda: None
        model.encoder.loads.clear()
        assert client.post(WARM, json={}).status_code == 200
    assert model.encoder.loads == []


def test_nobody_else_can_fill_his_memory(model) -> None:
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        client.cookies.clear()
        assert client.post(WARM, json={}).status_code in (401, 403)
    assert model.loads == 0


def test_the_emergency_stop_refuses_it(model) -> None:
    from aios.application.governance import EmergencyStopError

    class Engaged:
        def assert_operational(self) -> None:
            raise EmergencyStopError("emergency stop is engaged")

    api_main.app.dependency_overrides[get_emergency_stop] = lambda: Engaged()
    with TestClient(api_main.app, client=("127.0.0.1", 12345)) as client:
        assert client.post(WARM, json={}).status_code == 503
    assert model.loads == 0
