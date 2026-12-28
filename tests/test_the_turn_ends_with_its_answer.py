"""The turn ends with its answer, not with the filing of it (2026-12-28).

At 16:31 the operator had the whole answer after 34 s, and for another 87 s the face
sent no next message: the exchange was filed in semantic memory before "done", and the
encoder for that was still being loaded.
"""

from __future__ import annotations

import threading
from typing import Iterator

import anyio
import pytest
from fastapi.testclient import TestClient

from aios.api.deps import (
    get_bedrock_client,
    get_gemini_client,
    get_ollama_client,
    get_optional_principal,
    get_semantic_facts,
    get_semantic_indexer,
)
from aios.api.main import app


class Model:
    model = "local-model"
    host = "http://127.0.0.1:11434"

    def stream_chat(self, messages, *, tools=None, model=None):
        yield "All is "
        yield "well."


class NoFacts:
    def facts_for(self, *_args, **_kwargs) -> list[dict]:
        return []


class SlowFiling:
    """Semantic memory whose encoder is not loaded yet."""

    def __init__(self) -> None:
        self.loaded = threading.Event()
        self.filed: list[str] = []

    def add(self, text: str) -> int:
        self.loaded.wait(3)
        self.filed.append(text)
        return len(self.filed)


@pytest.fixture()
def filing() -> Iterator[SlowFiling]:
    slow = SlowFiling()
    app.dependency_overrides |= {
        get_ollama_client: Model,
        get_bedrock_client: lambda: None,
        get_gemini_client: lambda: None,
        get_optional_principal: lambda: None,
        get_semantic_facts: NoFacts,
        get_semantic_indexer: lambda: slow,
    }
    yield slow
    app.dependency_overrides.clear()


def talk(filing: SlowFiling) -> tuple[str, list[str]]:
    """One chat as the face has it: it hangs up when it reads "done". Returns what it
    read, and what was filed at that moment."""
    question = TestClient(app, client=("127.0.0.1", 12345)).build_request(
        "POST",
        "/api/v1/chat",
        json={"transcript": "how are you?", "sessionId": "ends"},
    )
    said, filed_at_done = [], []

    async def conversation() -> None:
        done = anyio.Event()
        asked = False

        async def receive() -> dict:
            nonlocal asked
            if not asked:
                asked = True
                body = question.read()
                return {"type": "http.request", "body": body, "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict) -> None:
            text = message.get("body", b"").decode()
            said.append(text)
            if "event: done" in text:
                filed_at_done.extend(filing.filed)
                filing.loaded.set()
                done.set()

        with anyio.fail_after(20):
            await app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0", "spec_version": "2.3"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "http",
                    "path": "/api/v1/chat",
                    "raw_path": b"/api/v1/chat",
                    "query_string": b"",
                    "root_path": "",
                    "headers": [(k.lower(), v) for k, v in question.headers.raw],
                    "client": ("127.0.0.1", 12345),
                    "server": ("testserver", 80),
                    "state": {},
                },
                receive,
                send,
            )

    anyio.run(conversation)
    return "".join(said), filed_at_done


def test_done_does_not_wait_for_the_filing_and_nothing_is_lost(filing) -> None:
    said, filed_at_done = talk(filing)
    assert "All is " in said and "event: done" in said
    assert filed_at_done == [], "he could not send the next message until it was filed"
    assert len(filing.filed) == 1
    assert "how are you?" in filing.filed[0] and "All is well." in filing.filed[0]
