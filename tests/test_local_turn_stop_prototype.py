"""Prototype checks using the actual authenticated GAGOS ASGI routes."""

import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from threading import Event, Thread
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aios import config
from aios.agents.tool_agent import ToolAgent
from aios.api import deps
from aios.api.main import app
from aios.core.llm import OllamaClient
from tests.test_approval_resume_sse_safety import ScriptedLocalOllama
from tests.test_approval_resume_sse_safety import client as approval_client


PATH = "/api/generate/local"
PROMPT = "In one word, answer LOCAL. No tool is needed."
client = approval_client


def payload(prompt=PROMPT):
    return {"messages": [{"role": "user", "content": [{"text": prompt}]}]}


def sse_frames(body):
    for frame in body.split("\n\n"):
        lines = frame.splitlines()
        if (
            len(lines) >= 2
            and lines[0].startswith("event: ")
            and lines[1].startswith("data: ")
        ):
            yield lines[0][7:], json.loads(lines[1][6:])


async def stream(client, messages, request_payload=None):
    request = client.build_request(
        "POST", PATH, json=payload() if request_payload is None else request_payload
    )
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": request.content, "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "scheme": "http",
        "method": "POST",
        "path": PATH,
        "raw_path": PATH.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(key.lower(), value) for key, value in request.headers.raw],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    await app(scope, receive, send)


def observed_frames(messages):
    return list(sse_frames(b"".join(m.get("body", b"") for m in messages).decode()))


def configure(monkeypatch, ollama):
    monkeypatch.setattr(config, "LLM_MODEL", ScriptedLocalOllama.model)
    monkeypatch.setitem(app.dependency_overrides, deps.get_ollama_client, ollama)
    for provider in (
        deps.get_bedrock_client,
        deps.get_gemini_client,
        deps.get_openai_client,
        deps.get_anthropic_client,
        deps.get_vertex_maas_client,
    ):
        monkeypatch.setitem(app.dependency_overrides, provider, lambda: None)


@pytest.mark.parametrize("blocking_step", ["model", "tool"])
def test_stop_waits_for_running_step_then_prevents_the_next_one(
    client, monkeypatch, blocking_step
):
    entered, release, returned = Event(), Event(), Event()
    dispatches = []
    model_calls = []

    def hold():
        entered.set()
        assert release.wait(12), "test never released the running step"
        returned.set()

    class BlockingOllama(ScriptedLocalOllama):
        def chat(self, messages, **kwargs):
            model_calls.append(True)
            if blocking_step == "model":
                hold()
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "function": {
                            "name": "read_file",
                            "arguments": {"filepath": "fixture.txt"},
                        },
                    }
                ],
            }

    def observe_dispatch(self, name, args):
        dispatches.append(name)
        if blocking_step == "tool":
            hold()
        return "fixture", "ok", False

    configure(monkeypatch, BlockingOllama)
    monkeypatch.setattr(ToolAgent, "_dispatch", observe_dispatch)

    async def observe():
        messages = []
        live = asyncio.create_task(stream(client, messages))
        try:
            assert await asyncio.to_thread(entered.wait, 8), observed_frames(messages)
            start = next(
                data
                for event, data in observed_frames(messages)
                if event == "turn.started"
            )
            assert start.get("stopSupported") is True
            assert start["localOnly"] is True
            turn_id = start["turn_id"]
            endpoint = f"{PATH}/{turn_id}/stop"
            running = await asyncio.to_thread(client.get, endpoint)
            assert running.status_code == 200 and running.json() == {
                "turn_id": turn_id,
                "status": "running",
            }
            assert running.headers["cache-control"] == "no-store"
            cross_origin = await asyncio.to_thread(
                client.post,
                endpoint,
                headers={"Origin": "http://unapproved.invalid"},
            )
            assert cross_origin.status_code == 403
            response = await asyncio.to_thread(client.post, endpoint)
            assert response.status_code == 202 and response.json() == {
                "turn_id": turn_id,
                "status": "stopping",
            }
            repeated = await asyncio.to_thread(client.post, endpoint)
            assert repeated.status_code == 202 and repeated.json() == response.json()
            assert not returned.is_set()
            assert not any(
                event == "turn.stopped" for event, _ in observed_frames(messages)
            )
        finally:
            release.set()
            await asyncio.wait_for(live, 12)
        assert returned.is_set()
        assert dispatches == ([] if blocking_step == "model" else ["read_file"])
        assert len(model_calls) == 1
        events = observed_frames(messages)
        assert events[-1] == ("turn.stopped", {"turn_id": turn_id, "status": "stopped"})
        assert not any(event == "done" for event, _ in events)
        settled = await asyncio.to_thread(client.get, endpoint)
        assert settled.status_code == 200 and settled.json() == events[-1][1]
        # Signing in a second privileged test session rotates the first one.
        # It must still receive the same response for this turn and an unknown ID.
        foreign = TestClient(app, client=("127.0.0.1", 12345))
        try:
            denied = await asyncio.to_thread(foreign.get, endpoint)
            unknown = await asyncio.to_thread(foreign.get, f"{PATH}/{uuid4()}/stop")
            assert denied.status_code == unknown.status_code == 404
            assert denied.json() == unknown.json()
            denied_stop = await asyncio.to_thread(foreign.post, endpoint)
            assert (
                denied_stop.status_code == 404 and denied_stop.json() == unknown.json()
            )
        finally:
            foreign.close()

    asyncio.run(observe())


def test_completed_turn_wins_late_stop_and_auto_does_not_advertise_it(
    client, monkeypatch
):
    configure(monkeypatch, ScriptedLocalOllama)
    result = client.post(PATH, json=payload())
    assert result.status_code == 200
    events = list(sse_frames(result.text))
    start = next(data for event, data in events if event == "turn.started")
    assert start.get("stopSupported") is True
    assert any(event == "done" for event, _ in events)
    late = client.post(f"{PATH}/{start['turn_id']}/stop")
    assert late.status_code == 200
    assert late.json() == {"turn_id": start["turn_id"], "status": "finished"}

    auto = client.post("/api/generate", json=payload())
    assert auto.status_code == 200
    auto_start = next(
        data for event, data in sse_frames(auto.text) if event == "turn.started"
    )
    assert "stopSupported" not in auto_start


@pytest.mark.parametrize("wait_at", ["headers", "body"])
@pytest.mark.parametrize(
    ("expected_path", "prompt"),
    [
        ("/api/chat", "Reply with exactly the word LOCAL. Do not use tools."),
        ("/api/generate", "Create a Python file at training_ground/fixture.py."),
    ],
)
def test_stop_closes_a_silent_ollama_connection_before_it_replies(
    client,
    monkeypatch,
    wait_at,
    expected_path,
    prompt,
):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    entered, release, disconnected = Event(), Event(), Event()
    inference_paths = []
    model = ScriptedLocalOllama.model
    answer = b'{"message":{"role":"assistant","content":"LOCAL"},"done":true}'

    class SilentOllama(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _begin(self, content):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.flush()

        def do_GET(self):
            catalog = json.dumps(
                {"models": [{"name": model, "digest": "fixture-installed"}]}
            ).encode()
            self._begin(catalog)
            self.wfile.write(catalog)

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            inference_paths.append(self.path)
            if wait_at == "body":
                self._begin(answer)
            entered.set()
            self.connection.settimeout(0.1)
            while not release.is_set():
                try:
                    if self.connection.recv(1) == b"":
                        disconnected.set()
                        self.close_connection = True
                        return
                except TimeoutError:
                    continue
            if wait_at == "headers":
                self._begin(answer)
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    async def observe():
        messages = []
        live = asyncio.create_task(stream(client, messages, payload(prompt)))
        try:
            assert await asyncio.to_thread(entered.wait, 10), observed_frames(messages)
            start = next(
                data
                for name, data in observed_frames(messages)
                if name == "turn.started"
            )
            assert start["stopSupported"]
            endpoint = f"{PATH}/{start['turn_id']}/stop"
            accepted = await asyncio.to_thread(client.post, endpoint)
            assert accepted.status_code == 202
            assert await asyncio.to_thread(disconnected.wait, 3), (
                "Ollama connection still open after Stop"
            )
            await asyncio.wait_for(asyncio.shield(live), 3)
            expected = {"turn_id": start["turn_id"], "status": "stopped"}
            frames = observed_frames(messages)
            assert frames[-1] == ("turn.stopped", expected)
            assert not any(
                name in {"error", "done", "human_required"} for name, _ in frames
            )
            assert (await asyncio.to_thread(client.get, endpoint)).json() == expected
            assert inference_paths == [expected_path]
        finally:
            release.set()
            await asyncio.wait_for(asyncio.shield(live), 12)

    with ThreadingHTTPServer(("127.0.0.1", 0), SilentOllama) as server:
        host = f"http://127.0.0.1:{server.server_port}"
        configure(monkeypatch, lambda: OllamaClient(model, host=host, timeout_s=12))
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        try:
            asyncio.run(observe())
        finally:
            server.shutdown()
            serving.join(timeout=2)


def test_status_does_not_confirm_after_the_store_loses_its_receipts(
    client, monkeypatch, tmp_path
):
    configure(monkeypatch, ScriptedLocalOllama)
    response = client.post(PATH, json=payload())
    start = next(
        data for event, data in sse_frames(response.text) if event == "turn.started"
    )
    endpoint = f"{PATH}/{start['turn_id']}/stop"
    assert client.get(endpoint).json()["status"] == "finished"
    generate_routes = import_module("aios.api.routes.generate")
    empty_store = type(generate_routes.local_turn_stops)(
        tmp_path / "empty-receipts.sqlite3"
    )
    monkeypatch.setattr(generate_routes, "local_turn_stops", empty_store)
    lost = client.get(endpoint)
    assert lost.status_code == 404
    assert lost.headers["cache-control"] == "no-store"
    assert lost.json() == {"detail": "Local Work turn unavailable"}
