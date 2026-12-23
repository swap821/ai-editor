"""The first answer after a pause does not wait for the model (2026-12-23).

Loading it takes the operator's laptop about 18 s; the first word follows within
a second once it is there.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aios.api import main as api_main
from aios.api.deps import get_emergency_stop
from aios.core import model_calls
from aios.core.llm import LLMError

WARM = "/api/v1/chat/warm"


class Model:
    model = "local-model"

    def __init__(self) -> None:
        self.loads = 0
        self.fails = False
        self.entrances: list = []

    def load_model(self) -> None:
        # What every adapter does before it sends; it refuses an ungated call.
        self.entrances.append(model_calls._ENTRANCE.get())
        self.loads += 1
        if self.fails:
            raise LLMError("Ollama could not load 'local-model': offline")


@pytest.fixture()
def model():
    served = Model()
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
        assert model.entrances == ["complete_compatibility"], "through the gateway"
        model.fails = True
        assert client.post(WARM, json={}).status_code == 503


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
