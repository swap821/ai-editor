"""Asked what it made, the chat names the files that Work really wrote.

The whole way, with real files: a request, two approvals, two files, and then a
question in the chat. A first version of this passed its own unit test and never
worked: the list of written files was kept for Local-only Work alone (2026-12-23).
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.test_approval_resume_continuation import (  # noqa: F401
    _extract_approval_token,
    client,
)

REQUEST = "create test_a.py, then create test_b.py, then verify both"


def test_both_files_of_one_request_are_on_its_record(client: TestClient) -> None:  # noqa: F811
    model = client._fake_ollama
    model.host = "http://127.0.0.1:11434"
    asked: list[list[dict[str, Any]]] = []

    def stream_chat(messages, *, tools=None, model=None):
        asked.append(messages)
        yield "ok"

    model.stream_chat = stream_chat

    def chat() -> str:
        answer = client.post("/api/v1/chat", json={"transcript": "What did you make?"})
        assert "event: done" in answer.text, answer.text
        return asked[-1][0]["content"]

    def work(tokens: list[str]) -> str:
        body = {
            "messages": [{"role": "user", "content": [{"text": REQUEST}]}],
            "modelId": "ollama.llama3.2:3b",
            "approvalTokens": tokens,
        }
        answer = client.post("/api/generate", json=body)
        assert answer.status_code == 200, answer.text
        return answer.text

    first = _extract_approval_token(work([]))
    assert "really done" not in chat(), "nothing was written yet"
    second = _extract_approval_token(work([first]))
    assert 'created "training_ground/test_a.py"' in chat(), "it waits, but one is there"
    assert "event: done" in work([second])
    facts = chat()
    assert 'created "training_ground/test_b.py" (its test passed)' in facts
    assert facts.count("training_ground/test_a.py") == 1
    said = [m["content"] for m in asked[-1] if m["role"] == "assistant"]
    assert "Both files are in place and verified." in said

    # Asked again, both are there already and nothing is written. That was put on
    # the record as made, too.
    model.calls.clear()
    assert "event: done" in work([])
    assert chat().count("asked to") == facts.count("asked to")
