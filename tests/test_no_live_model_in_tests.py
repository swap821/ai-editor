"""No test reaches the laptop's own local model (2026-12-13).

``tests/conftest.py``'s ``_no_live_local_model`` closes the Ollama port to
every test unless the run opts in to a live local model, as the full suite's
CI job has no Ollama at all. Pinned here: the port refuses, by either way of
connecting, and saying why; only the two opt-ins open it; every other port is
untouched.
"""

from __future__ import annotations

import socket

import pytest

from tests.conftest import NO_LIVE_MODEL, live_model_allowed


def test_the_ollama_port_is_closed_to_a_test():
    with pytest.raises(ConnectionRefusedError) as refused:
        socket.create_connection(("127.0.0.1", 11434), timeout=1)
    assert NO_LIVE_MODEL in str(refused.value)


def test_a_probe_of_the_ollama_port_finds_it_closed():
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        assert probe.connect_ex(("127.0.0.1", 11434)) != 0
    finally:
        probe.close()


class _Node:
    def __init__(self, *marks: str) -> None:
        self.marks = marks

    def get_closest_marker(self, name: str):
        return object() if name in self.marks else None


@pytest.mark.parametrize(
    "env, marks, allowed",
    [
        ({}, (), False),
        # CI's local-clerk-live job: organs 35 and 37's integration proof.
        ({"AIOS_OLLAMA_INTEGRATION": "1"}, (), True),
        ({"AIOS_E2E_LIVE": "1"}, ("e2e_live",), True),
        # Each half of the end-to-end opt-in alone opens nothing.
        ({"AIOS_E2E_LIVE": "1"}, (), False),
        ({}, ("e2e_live",), False),
        ({"AIOS_OLLAMA_INTEGRATION": "0"}, (), False),
    ],
)
def test_only_a_run_that_opts_in_reaches_a_live_model(monkeypatch, env, marks, allowed):
    for name in ("AIOS_OLLAMA_INTEGRATION", "AIOS_E2E_LIVE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert live_model_allowed(_Node(*marks)) is allowed


def test_every_other_port_is_untouched():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        client = socket.create_connection(server.getsockname(), timeout=2)
        client.close()
    finally:
        server.close()
