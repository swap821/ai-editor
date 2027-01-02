"""GAGOS's answers to its face, played by a few megabytes instead of a second GAGOS.

An answer belongs to a request and to whether somebody is signed in. ``answers.json``
holds what a real GAGOS with nothing in it says, and ``tests/test_face_look.py`` holds
it against the backend, so it cannot grow old unseen. A question nobody recorded gets
a 404 and is remembered in ``Player.missing``.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

#: The one page that may ask, and what it may ask: the lists of GAGOS itself
#: (``aios/api/http_middleware.py``), so that a look meets the same refusals.
FACE_PORT = 5174
FACE = f"http://127.0.0.1:{FACE_PORT}"
MAY_SEND = (
    "Authorization, Content-Type, X-AIOS-Capability, X-Correlation-ID, X-Request-ID"
)
MAY_DO = "GET, POST, OPTIONS, DELETE"
RECORDED = Path(__file__).with_name("answers.json")
LOGIN, SESSION = "/api/v1/auth/login", "/api/v1/auth/session"
STOP, STREAM = "/api/v1/governance/emergency-stop", "/api/v1/mirror/stream"

#: What the backend says to every question behind the sign-in.
SIGNED_OUT = {
    "status": 401,
    "code": "operator_session_required",
    "json": {
        "detail": "this route requires a bonded operator session; loopback alone is"
        " a network path, not an identity"
    },
}
#: An answer long enough to scroll beside the being.
LONG = (
    "Your day has three appointments. The first is at nine with the dentist, then a"
    " call at noon, and in the evening you wanted to go for a run. "
) * 4
#: One job as GAGOS tells it (aios.operations.operator_jobs.jobs).
A_JOB = {
    "id": "j1",
    "job": "Add a dark mode to the settings page",
    "files": ["frontend/src/workbench/SettingsPanel.jsx"],
    "asked": "you",
    "over": False,
    "station": "council",
    "text": "My council weighs it.",
    "pr_url": None,
}
#: Something of every kind: a question, a job at work, one that is done, and a goal the
#: operator allowed that begins later.
ALL_KINDS = {
    "questions": [
        {
            "kind": "goal",
            "id": "gt-1",
            "text": "May I work on document_reader.py? Read PDFs longer than 40 pages.",
            "detail": "Read PDFs longer than 40 pages. Yesterday I stopped at page 40 of"
            " a contract that has 62.\nThen say in the answer how many pages I read.",
        }
    ],
    "jobs": [
        A_JOB
        | {"id": "j2", "station": "tests", "text": "The tests run on the change."},
        A_JOB
        | {
            "id": "j3",
            "job": "Say in plain words why a job didn't work",
            "files": ["aios/a.py", "aios/b.py", "tests/test_a.py"],
            "over": True,
            "station": "ready",
            "text": "Done: pull request #7. GitHub tests it, then it waits for your"
            " merge.",
            "pr_url": "https://github.com/owner/repo/pull/7",
        },
        A_JOB
        | {
            "id": "gt-2",
            "job": "Ring once when something breaks. Not five times in an hour.",
            "files": ["tools/health_watch.py"],
            "asked": "me",
            "station": "waiting",
            "text": "I begin on 8 January: until then my own work rests.",
        },
    ],
}

Book = dict[str, dict[str, Any]]


def learned(things: int = 90) -> list[dict[str, Any]]:
    """What a GAGOS has learned that has worked for months: long faded, half of it with a
    failure. An empty one showed a face nobody has: until 3 January 2027 a line or a red
    cube hung around the head for each of them, and none of our pictures had them."""
    return [
        {
            "skill_id": n,
            "id": n,
            "goal_pattern": f"a job of the test, number {n}",
            "steps": ["read_file", "edit_file"],
            "status": "candidate" if n % 5 else "verified",
            "quarantined": False,
            "review_ready": False,
            "success_count": 2 - n % 2,
            "failure_count": n % 2,
            "success_rate": 1.0 - n % 2 / 2,
            "confidence": 0.5,
            "reuse_success_count": 0,
            "reuse_failure_count": 0,
            "freshness": 0.004,
            "reuse_factor": 1.0,
            "strength": 0.004,
            "updated_at": "2026-09-27T10:00:00+00:00",
            "last_reused_at": None,
            "institutional": {
                "skill_id": f"arc-{n}",
                "version": 1,
                "state": "candidate" if n % 5 else "active",
            },
            "principal": "operator:of-the-test",
        }
        for n in range(1, things + 1)
    ]


def _stop(engaged: bool) -> dict[str, Any]:
    done = (
        "revoke_capabilities",
        "cancel_queued_missions",
        "kill_active_workers",
        "disable_autonomy",
        "preserve_evidence",
    )
    return {
        "status": 200,
        "json": {
            "engaged": engaged,
            "generation": 3,
            "reason": "I asked GAGOS to stop" if engaged else None,
            "operatorId": "operator:of-the-test",
            "authenticationEventId": "event:of-the-test",
            "failure": None,
            "engagedAt": "2026-12-28T05:00:00Z" if engaged else None,
            "clearedAt": None,
            "actions": dict.fromkeys(done, "completed") if engaged else {},
        },
    }


def book(name: str = "plain") -> Book:
    """The answers of one situation: ``plain``, ``stopped``, ``jobs`` or ``asks``."""
    told: Book = json.loads(RECORDED.read_text(encoding="utf-8"))
    told[f"in GET {STOP}"] = _stop(name == "stopped")
    told["in POST /api/v1/chat"] = {"status": 200, "said": LONG}
    past = told["in GET /api/v1/development/trails"]["json"]
    past["trails"] = learned()
    for status in ("verified", "candidate"):
        past["summary"][status] = sum(t["status"] == status for t in past["trails"])
    if name == "jobs":
        alone = {"jobs": [A_JOB], "questions": []}
        told["in GET /api/gagos/jobs"] = {"status": 200, "json": alone}
    if name == "asks":
        told["in GET /api/gagos/jobs"] = {"status": 200, "json": ALL_KINDS}
    return told


class Player(ThreadingHTTPServer):
    """A GAGOS that only answers. It listens as soon as it is made."""

    daemon_threads = True

    def __init__(
        self, port: int, name: str = "plain", *, signed_in: bool = False
    ) -> None:
        super().__init__(("127.0.0.1", port), _Answer)
        self.book = book(name)
        self.signed_in = signed_in
        self.missing: set[str] = set()
        self.gone = threading.Event()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def told(self, method: str, path: str) -> dict[str, Any]:
        bare = f"{method} {path.partition('?')[0]}"
        who = "in" if self.signed_in else "out"
        answer = next(
            (
                self.book[key]
                for key in (f"{who} {method} {path}", f"{who} {bare}", f"any {bare}")
                if key in self.book
            ),
            None,
        )
        if answer is None and not self.signed_in and path.startswith("/api/"):
            return SIGNED_OUT
        if answer is None:
            self.missing.add(f"{who} {method} {path}")
            return {"status": 404, "json": {"detail": "never recorded"}}
        if bare == f"POST {LOGIN}" and answer["status"] == 200:
            self.signed_in = True
        if bare == f"DELETE {SESSION}":
            self.signed_in = False
        return answer

    def leave(self) -> None:
        """Gone, as a stopped GAGOS is: open connections end and nobody listens."""
        self.gone.set()
        self.shutdown()
        self.server_close()


class _Answer(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: Player

    def log_message(self, *args: object) -> None:
        pass

    def _begin(self, status: int, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Access-Control-Allow-Origin", FACE)
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Headers", MAY_SEND)
        self.send_header("Access-Control-Allow-Methods", MAY_DO)
        self.send_header("Access-Control-Expose-Headers", "X-AIOS-Rejection-Code")

    def _give(self, answer: dict[str, Any]) -> None:
        if "said" in answer:
            words = json.dumps({"text": answer["said"]})
            text = f"event: text_chunk\ndata: {words}\n\nevent: done\ndata: {{}}\n\n"
            body, kind = text.encode(), "text/event-stream"
        else:
            body, kind = json.dumps(answer["json"]).encode(), "application/json"
        self._begin(answer["status"], kind)
        if "code" in answer:
            self.send_header("X-AIOS-Rejection-Code", answer["code"])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _live(self) -> None:
        """The mirror's stream: its picture is complete, then only a sign of life."""
        self._begin(200, "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        self.wfile.write(b'event: sync_complete\ndata: {"cursor": 0}\n\n')
        while not self.server.gone.wait(10):
            self.wfile.write(b": still here\n\n")

    def _any(self) -> None:
        if self.server.gone.is_set():  # asked over a connection that was kept open
            self.close_connection = True
            return
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            if self.command == "OPTIONS":
                self._give({"status": 200, "json": {}})
            elif self.path.startswith(STREAM) and self.server.signed_in:
                self._live()
            else:
                self._give(self.server.told(self.command, self.path))
        except ConnectionError:
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _any
