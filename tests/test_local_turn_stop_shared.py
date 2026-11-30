"""Verify Stop acceptance and readback across independent API processes."""

import asyncio
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from threading import Event

from aios.agents import tool_handlers
from aios.application.turns import local_turn_stop as stop_module
from tests.test_approval_resume_sse_safety import (
    ScriptedLocalOllama,
    _ALPHA_CONTENT,
    _extract_approval_token,
    client as approval_client,
)
from tests.test_local_turn_stop_prototype import (
    PATH,
    configure,
    observed_frames,
    payload,
    stream,
)


client = approval_client


WORKER_REQUEST = """
import json
import sys
from fastapi.testclient import TestClient
from aios.api.main import app

request = json.load(sys.stdin)
with TestClient(app, client=("127.0.0.1", 12345)) as client:
    result = client.request(request["method"], request["path"], headers=request["headers"])
    print("stop_result=" + json.dumps([result.status_code, result.json()]))
"""


def request_via_other_process(client, method, endpoint):
    prepared = client.build_request(method, endpoint)
    # Session proof travels over stdin and is never printed or written to disk.
    headers = {name: prepared.headers[name] for name in ("cookie", "origin", "host")}
    worker = subprocess.run(
        [sys.executable, "-B", "-c", WORKER_REQUEST],
        input=json.dumps({"method": method, "path": endpoint, "headers": headers}),
        text=True,
        capture_output=True,
        timeout=35,
        check=False,
    )
    assert worker.returncode == 0, worker.stderr[-4000:]
    line = next(
        row for row in worker.stdout.splitlines() if row.startswith("stop_result=")
    )
    return json.loads(line.removeprefix("stop_result="))


def test_second_process_requests_stop_and_reads_the_owner_receipt(client, monkeypatch):
    entered, release = Event(), Event()
    calls = []

    class BlockingOllama(ScriptedLocalOllama):
        def chat(self, messages, **kwargs):
            calls.append(True)
            entered.set()
            assert release.wait(70), "probe never released the in-flight model"
            return {"role": "assistant", "content": "LOCAL"}

    configure(monkeypatch, BlockingOllama)

    async def observe():
        received = []
        live = asyncio.create_task(stream(client, received))
        try:
            assert await asyncio.to_thread(entered.wait, 12)
            started = next(
                data
                for event, data in observed_frames(received)
                if event == "turn.started"
            )
            assert started.get("stopSupported") is True
            turn_id = started["turn_id"]
            endpoint = f"{PATH}/{turn_id}/stop"
            code, body = await asyncio.to_thread(
                request_via_other_process, client, "POST", endpoint
            )
            assert (code, body) == (202, {"turn_id": turn_id, "status": "stopping"})
            assert not any(
                event == "turn.stopped" for event, _ in observed_frames(received)
            )
        finally:
            release.set()
            await asyncio.wait_for(live, 20)
        frames = observed_frames(received)
        assert frames[-1] == ("turn.stopped", {"turn_id": turn_id, "status": "stopped"})
        assert len(calls) == 1
        code, body = await asyncio.to_thread(
            request_via_other_process, client, "GET", endpoint
        )
        assert (code, body) == (200, frames[-1][1])

    asyncio.run(observe())


def test_an_admitted_turn_losing_its_record_stays_unconfirmed(monkeypatch, tmp_path):
    path = tmp_path / "lost.sqlite3"
    store = stop_module.LocalTurnStops(path)
    monkeypatch.setattr(stop_module, "local_turn_stops", store)
    opened = store.open("fixture-session", "fixture-turn")
    assert opened is not None
    advanced = []

    def source():
        yield "event: turn.started\n"
        advanced.append(True)
        yield "event: done\n"

    controlled = stop_module.stop_aware_stream(source(), opened, lambda name, _: name)
    assert next(controlled) == "event: turn.started\n"
    assert store.request("fixture-session", "fixture-turn") == "stopping"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM local_turn_stop")
    assert list(controlled) == []
    assert not advanced
    assert store.read("fixture-session", "fixture-turn") is None


def test_second_api_process_reads_the_committed_write_after_stop(client, monkeypatch):
    published, resume = Event(), Event()
    configure(monkeypatch, ScriptedLocalOllama)
    request = payload("create test_alpha.py")
    proposal = client.post(PATH, json=request)
    assert proposal.status_code == 200
    replay = {**request, "approvalTokens": [_extract_approval_token(proposal.text)]}
    publish = tool_handlers._atomic_write_text

    def hold_after_publication(*args, **kwargs):
        publish(*args, **kwargs)
        published.set()
        assert resume.wait(40), "probe never released the published write"

    monkeypatch.setattr(tool_handlers, "_atomic_write_text", hold_after_publication)

    async def observe():
        messages = []
        live = asyncio.create_task(stream(client, messages, replay))
        target = client._sandbox / "test_alpha.py"
        try:
            assert await asyncio.to_thread(published.wait, 15), observed_frames(
                messages
            )
            assert target.read_text(encoding="utf-8") == _ALPHA_CONTENT
            started = next(
                data
                for event, data in observed_frames(messages)
                if event == "turn.started"
            )
            assert started["stopSupported"] is True
            turn_id = started["turn_id"]
            endpoint = f"{PATH}/{turn_id}/stop"
            accepted = await asyncio.to_thread(client.post, endpoint)
            assert accepted.status_code == 202
            assert accepted.json() == {"turn_id": turn_id, "status": "stopping"}
        finally:
            resume.set()
            await asyncio.wait_for(live, 20)
        expected = {
            "turn_id": turn_id,
            "status": "stopped",
            "approved_file_writes": [
                {"filepath": "training_ground/test_alpha.py", "action": "create"}
            ],
        }
        assert observed_frames(messages)[-1] == ("turn.stopped", expected)
        assert not any(
            event in {"done", "error"} for event, _ in observed_frames(messages)
        )
        code, body = await asyncio.to_thread(
            request_via_other_process, client, "GET", endpoint
        )
        assert (code, body) == (200, expected)
        repeated = await asyncio.to_thread(client.post, endpoint)
        assert (repeated.status_code, repeated.json()) == (200, expected)

    asyncio.run(observe())
