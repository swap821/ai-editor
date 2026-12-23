"""A model load that crashed is tried once more (2026-12-23).

On the operator's laptop Ollama's worker died in 5 of 91 loads (exit status
0xc0000409, 2026-12-11 to 12-23), and the next load worked. Each time the turn
that needed the model ended with that error after about 30 s, and the first
message after a pause is the one that loads it.
"""

from __future__ import annotations

import io
import json
import urllib.error
from collections.abc import Callable

import pytest

from aios.core import llm
from aios.core.llm import LLMError, LocalModelLoadCrashed, OllamaClient

#: Ollama's two wordings for it, from the operator's logs.
CRASHES = (
    "llama-server process has terminated: exit status 0xc0000409: The system "
    "detected an overrun of a stack-based buffer in this application. This overrun "
    "could potentially allow a malicious user to gain control of this application.",
    "llama-server process no longer running: exit status 0xc0000409: The system "
    "detected an overrun of a stack-based buffer in this application.",
)
ASK = [{"role": "user", "content": "hello"}]

#: Every request that can be the one that loads the model.
CALLS: dict[str, tuple[Callable[[OllamaClient], object], object]] = {
    "chat": (lambda client: client.chat(ASK)["content"], "hi there"),
    "complete": (lambda client: client.complete("hello"), "hi there"),
    "stream_chat": (lambda client: "".join(client.stream_chat(ASK)), "hi there"),
    "stream_complete": (
        lambda client: "".join(client.stream_complete("hello")),
        "hi there",
    ),
    "load_model": (lambda client: client.load_model(), None),
}


class Answer:
    """An Ollama reply that is right for every endpoint."""

    body = json.dumps(
        {"message": {"content": "hi there"}, "response": "hi there", "done": True}
    ).encode()

    def __enter__(self) -> Answer:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def __iter__(self):
        return iter([self.body])

    def read(self) -> bytes:
        return self.body


def _refused(request, words: str, status: int = 500) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        request.full_url,
        status,
        "Internal Server Error",
        None,
        io.BytesIO(json.dumps({"error": words}).encode()),
    )


@pytest.fixture()
def ollama(monkeypatch):
    """Ollama refusing with each of ``refusals`` in turn, and answering after."""

    class Server:
        def __init__(self) -> None:
            self.refusals: list[tuple[str, int]] = []
            self.asked: list[object] = []
            self.recorded: list[str] = []
            self.limits: list[float] = []
            self.clock = 0.0
            self.a_crash_takes = 0.0

    server = Server()

    def urlopen(request, timeout):
        server.asked.append(request)
        server.limits.append(timeout)
        if server.refusals:
            server.clock += server.a_crash_takes
            words, status = server.refusals.pop(0)
            raise _refused(request, words, status)
        return Answer()

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    monkeypatch.setattr(llm, "monotonic", lambda: server.clock)
    monkeypatch.setattr(
        llm.model_calls,
        "observe",
        lambda provider, model, method: server.recorded.append(method),
    )
    return server


@pytest.mark.parametrize("name", CALLS)
@pytest.mark.parametrize("words", CRASHES)
def test_the_second_load_answers(ollama, name, words) -> None:
    call, answer = CALLS[name]
    ollama.refusals = [(words, 500)]
    assert call(OllamaClient("qwen")) == answer
    first, second = ollama.asked
    assert (first.full_url, first.data) == (second.full_url, second.data)
    assert ollama.recorded == [name, name], "both requests are on record"


@pytest.mark.parametrize("name", CALLS)
def test_two_crashes_are_told_in_plain_words(ollama, name) -> None:
    ollama.refusals = [(CRASHES[0], 500)] * 3
    with pytest.raises(LocalModelLoadCrashed) as crash:
        CALLS[name][0](OllamaClient("qwen"))
    assert len(ollama.asked) == 2, "once more, not for ever"
    assert "'qwen'" in str(crash.value) and "0xc0000409" in str(crash.value)
    assert "malicious" not in str(crash.value)


@pytest.mark.parametrize("name", CALLS)
def test_both_tries_share_one_time_limit(ollama, name) -> None:
    client = OllamaClient("qwen", timeout_s=60)
    ollama.refusals, ollama.a_crash_takes = [(CRASHES[0], 500)], 25
    CALLS[name][0](client)
    assert ollama.limits == [60, 35]

    ollama.limits.clear()
    ollama.refusals, ollama.a_crash_takes = [(CRASHES[0], 500)], 59.5
    with pytest.raises(LocalModelLoadCrashed):
        CALLS[name][0](client)
    assert ollama.limits == [60], "no time is left for a second try"


@pytest.mark.parametrize("name", CALLS)
@pytest.mark.parametrize(
    ("words", "status"),
    [
        ("model requires more system memory (6.1 GiB) than is available", 500),
        ("model 'qwen' not found", 404),
        ("llama-server process has terminated: exit status 1", 503),
    ],
)
def test_any_other_refusal_is_final(ollama, name, words, status) -> None:
    ollama.refusals = [(words, status)]
    with pytest.raises(LLMError) as refusal:
        CALLS[name][0](OllamaClient("qwen"))
    assert not isinstance(refusal.value, LocalModelLoadCrashed)
    assert words in str(refusal.value)
    assert len(ollama.asked) == 1


@pytest.mark.parametrize(("seconds_left", "asked"), [(4, 2), (1, 1)])
def test_local_only_work_keeps_its_checks_and_its_deadline(
    monkeypatch, seconds_left, asked
) -> None:
    """Between the two tries the model is looked up again: it must still be the
    installed local one. And the second try gets only the time that is left."""
    client = OllamaClient(
        "qwen", host="http://127.0.0.1:11434", timeout_s=9
    ).for_local_work()
    clock = 0.0
    sent: list[tuple[str, float]] = []

    def read(request, timeout, **_):
        nonlocal clock
        sent.append((request.get_method(), timeout))
        if request.get_method() == "GET":
            return b'{"models":[{"name":"qwen","digest":"local"}]}'
        if len([method for method, _ in sent if method == "POST"]) == 1:
            clock += 9 - seconds_left
            raise _refused(request, CRASHES[0])
        return Answer.body

    monkeypatch.setattr(llm, "monotonic", lambda: clock)
    monkeypatch.setattr(client, "_read_response", read)
    if asked == 2:
        assert client.chat(ASK)["content"] == "hi there"
        assert sent == [("GET", 4), ("POST", 9), ("GET", 4), ("POST", 4)]
    else:
        with pytest.raises(LocalModelLoadCrashed):
            client.chat(ASK)
        assert sent == [("GET", 4), ("POST", 9)]
