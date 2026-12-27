"""One sign-in lasts 12 hours and carries chat and work (operator, 2026-12-23).

It lasted 60 minutes, even in use. Work wanted the key a second time, and 15
minutes later the operator was signed out of everything. He had last signed in
nine days before. His decision: on his own laptop one sign-in lasts 12 hours and
is enough for chat and work requests, which still ask before they change a file;
the powerful acts still want his key from the last 15 minutes.
"""

from __future__ import annotations

import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from aios import config
from aios.api import deps
from aios.api.main import app
from aios.api.turn_http import _generate_capability_binding
from aios.application.capabilities.authority import CapabilityError
from aios.application.governance import EmergencyStopController, EmergencyStopHooks
from aios.application.identity import service as identity_module
from aios.application.identity.service import IdentityService
from aios.core import session_manager
from aios.infrastructure.identity import sqlite_store
from aios.policy.kernel import _METHOD_ROUTE_AUTHORITY, _ROUTE_AUTHORITY
from tests import conftest

HOUR = 3600.0
STOP = "/api/v1/governance/emergency-stop"


@pytest.fixture()
def clock(monkeypatch):
    class Clock:
        ahead = 0.0

        def time(self) -> float:
            return time.time() + self.ahead

    moved = Clock()
    for module in (identity_module, session_manager, sqlite_store):
        monkeypatch.setattr(module, "time", moved)
    return moved


@pytest.fixture()
def operator(tmp_path, clock):
    service = IdentityService(
        identity_db_path=tmp_path / "identity.db",
        session_db_path=tmp_path / "sessions.db",
    )
    service.key = service.enroll_operator(display_name="Kumar").enrollment_credential
    return service


def _level(service: IdentityService, cookie: str) -> str | None:
    principal = service.get_authenticated_principal(cookie)
    return principal.authentication_level if principal else None


@pytest.mark.parametrize("every", [0.25, 11.9], ids=["in use", "left alone"])
def test_a_sign_in_lasts_twelve_hours(operator, clock, every) -> None:
    cookie = operator.authenticate_credential(operator.key).session_cookie
    hours = 0.0
    while hours < 11.9:
        hours = min(hours + every, 11.9)
        clock.ahead = hours * HOUR
        assert _level(operator, cookie) == "operator", f"signed out after {hours} h"
    clock.ahead = 12 * HOUR + 1
    assert _level(operator, cookie) is None


def test_the_fresh_key_ends_after_15_minutes_and_the_sign_in_does_not(
    operator, clock
) -> None:
    first = operator.authenticate_credential(operator.key).session_cookie
    clock.ahead = 2 * HOUR
    signed_in = operator.reauthenticate(first, operator.key)
    cookie = signed_in.session_cookie
    assert _level(operator, cookie) == "privileged"
    clock.ahead = 2 * HOUR + 14 * 60
    fresh = operator.get_authenticated_principal(cookie)
    clock.ahead = 2 * HOUR + 16 * 60
    later = operator.get_authenticated_principal(cookie)
    assert (fresh.authentication_level, later.authentication_level) == (
        "privileged",
        "operator",
    )
    # An approval asked for a minute earlier is tied to these; it stays valid.
    assert later.session_id == fresh.session_id
    assert later.authentication_event_id == fresh.authentication_event_id
    # Giving the key is signing in: the 12 hours run from then.
    clock.ahead = 13.9 * HOUR
    assert _level(operator, cookie) == "operator"
    clock.ahead = 14 * HOUR + 1
    assert _level(operator, cookie) is None


def test_a_session_from_before_this_rule_keeps_its_old_end(operator, clock) -> None:
    cookie = operator.authenticate_credential(operator.key).session_cookie
    cookie = operator.reauthenticate(cookie, operator.key).session_cookie
    session = operator.sessions.validate_session(cookie)
    del session.data["signed_in_until"]
    operator.sessions.persist_session(session)
    clock.ahead = 16 * 60
    assert _level(operator, cookie) is None


@pytest.fixture()
def nobody():
    """A browser on his laptop that is not signed in."""
    with TestClient(app, client=("127.0.0.1", 43123)) as client:
        client.cookies.clear()
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def face(nobody):
    """The face, signed in once with the key and nothing more."""
    answer = nobody.post(
        "/api/v1/auth/login",
        json={"credential": conftest._TEST_OPERATOR_CREDENTIAL},
    )
    assert answer.status_code == 200
    return nobody, answer


def test_the_browser_keeps_the_sign_in_as_long(face) -> None:
    _, answer = face
    cookies = answer.headers.get_list("set-cookie")
    assert len(cookies) == 2
    assert all("Max-Age=43200" in cookie for cookie in cookies), cookies


WORK = {"messages": [{"role": "user", "content": [{"text": "write a poem"}]}]}


@pytest.mark.parametrize("route", ["/api/generate", "/api/generate/local"])
def test_a_plain_sign_in_is_enough_for_work(face, monkeypatch, route) -> None:
    client, _ = face
    reached = []

    def reach(session_id: str) -> None:
        reached.append(session_id)
        raise HTTPException(status_code=418, detail="the work request was let in")

    from aios.api.routes import generate

    monkeypatch.setattr(generate, "_enforce_conversation_rate_limit", reach)
    answer = client.post(route, json=WORK)
    assert (answer.status_code, len(reached)) == (418, 1), answer.text


def test_nobody_works_without_a_sign_in(nobody) -> None:
    for route in ("/api/generate", "/api/generate/local"):
        answer = nobody.post(route, json=WORK)
        assert answer.status_code in (401, 403), answer.text


def test_the_emergency_stop_needs_no_fresh_key_but_its_release_does(
    face, tmp_path
) -> None:
    """Whoever has to look for a key cannot stop anything in time."""
    client, _ = face
    nothing = dict.fromkeys(
        (
            "revoke_capabilities",
            "cancel_queued_missions",
            "kill_active_workers",
            "disable_autonomy",
        ),
        lambda: None,
    )
    stop = EmergencyStopController(
        tmp_path / "stop.db",
        hooks=EmergencyStopHooks(**nothing, preserve_evidence=lambda reason: None),
    )
    app.dependency_overrides[deps.get_emergency_stop] = lambda: stop
    stopped = client.post(f"{STOP}/engage", json={"reason": "stop now"})
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["engaged"] is True
    release = client.post(f"{STOP}/clear", json={})
    assert release.status_code == 403
    assert release.headers["x-aios-rejection-code"] == "reauthentication_required"
    assert stop.state().engaged is True


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_running_work_request_can_be_stopped_without_the_key(
    face, monkeypatch, method
) -> None:
    """Also where others can reach the API: 404 is "no such turn", not a refusal."""
    client, _ = face
    monkeypatch.setattr(config, "API_ON_THIS_MACHINE", False)
    turn = "00000000-0000-4000-8000-000000000000"
    answer = client.request(method, f"/api/generate/local/{turn}/stop")
    assert answer.status_code == 404, answer.text


def test_a_command_that_fetches_foreign_code_still_wants_the_key(face) -> None:
    """Inside a work request too, and only a key given after the request counts."""
    client, _ = face
    identity = deps.get_identity_service()
    capabilities = deps.get_capability_authority()
    cookie = client.cookies.get("session_id")
    fetch, harmless = {"command": "pip install x"}, {"command": "mkdir build"}

    def bound(cookie: str, command: dict[str, str]):
        principal = identity.get_authenticated_principal(cookie)
        return _generate_capability_binding(principal, "command", command)

    asked = {
        command["command"]: capabilities.issue(
            bound(cookie, command), action_payload=command
        )
        for command in (fetch, harmless)
    }
    capabilities.validate_redemption(asked["mkdir build"], bound(cookie, harmless))
    with pytest.raises(CapabilityError, match="authenticat"):
        capabilities.validate_redemption(asked["pip install x"], bound(cookie, fetch))
    key = conftest._TEST_OPERATOR_CREDENTIAL
    fresh = identity.reauthenticate(cookie, key).session_cookie
    capabilities.validate_redemption(asked["pip install x"], bound(fresh, fetch))


POWERFUL = [
    ("/api/gagos/envelope", {}),
    ("/api/gagos/tasks", {"file": "a.py", "text": "change it"}),
    ("/api/v1/security/tokens/rotate", {"confirm": True}),
    ("/api/v1/council/approve", {"missionId": "m"}),
    ("/api/terminal", {"command": "ls"}),
    ("/api/v1/rollback", {}),
]


@pytest.mark.parametrize(("route", "body"), POWERFUL, ids=[r for r, _ in POWERFUL])
def test_the_powerful_acts_still_want_the_key(face, route, body) -> None:
    client, _ = face
    answer = client.post(route, json=body)
    assert answer.status_code == 403, answer.text
    assert answer.headers["x-aios-rejection-code"] == "reauthentication_required"


def test_what_the_policy_exempts_from_the_key() -> None:
    """The stop, a job in the operator's own words, and the answers to GAGOS's questions
    (2026-12-27): to a goal of its own and to a sentence about the operator. Their routes
    ask for the key themselves where others can reach the API."""
    routes = {**_ROUTE_AUTHORITY, **_METHOD_ROUTE_AUTHORITY}
    exempt = [
        route
        for route, authority in routes.items()
        if authority.authority_class != "GREEN" and not authority.needs_fresh_key
    ]
    assert exempt == [
        f"{STOP}/engage",
        "/api/gagos/jobs",
        "/api/gagos/tasks/{task_id}/cancel",
        "/api/gagos/tasks/{task_id}/let",
        "/api/v1/memory/facts/pending/{proposal_id}/approve",
        "/api/v1/memory/facts/pending/{proposal_id}/reject",
    ]


@pytest.mark.parametrize("answer", ["approve", "reject"])
def test_a_yes_to_a_sentence_counts_right_after_the_sign_in(
    face, monkeypatch, answer
) -> None:
    """Rehearsed on 2026-12-27 through the face: the operator had just given the key
    to sign in, and each of the 12 answers was refused with "this needs your key"."""
    client, _ = face
    route = f"/api/v1/memory/facts/pending/999999/{answer}"
    said = client.post(route, json={"resolvedBy": "operator"})
    assert said.status_code == 404, said.text  # let in: there is no such sentence
    monkeypatch.setattr(config, "API_ON_THIS_MACHINE", False)
    refused = client.post(route, json={"resolvedBy": "operator"})
    assert refused.status_code == 403
    assert refused.headers["x-aios-rejection-code"] == "reauthentication_required"


def test_a_reachable_gagos_keeps_the_strict_rule(face, monkeypatch) -> None:
    """Where others can reach the API, work wants the fresh key as before."""
    client, _ = face
    monkeypatch.setattr(config, "API_ON_THIS_MACHINE", False)
    answer = client.post("/api/generate", json=WORK)
    assert answer.status_code == 403
    assert answer.headers["x-aios-rejection-code"] == "reauthentication_required"
