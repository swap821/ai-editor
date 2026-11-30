"""The API's middleware stack is security behaviour, so its order is pinned.

Starlette runs the LAST registered middleware first. Moving the middleware out
of aios/api/main.py (2026-10-12) had to reproduce this exact stack; a later
edit that reorders it -- e.g. letting the rate limit run inside the token
check -- must fail here, not in production.

2026-11-30, one deliberate change: CORS moved from innermost to outermost, so
the edge's own refusals carry CORS headers for the allowed origins and the face
can read "sign in" instead of seeing a failed fetch. The security checks keep
their order among themselves; the tests below pin both what changed and what
did not.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aios.api import http_middleware
from aios.api.main import app

#: Outermost first, as Starlette holds them in ``app.user_middleware``.
EXPECTED = [
    "CORSMiddleware:",
    "BaseHTTPMiddleware:endpoint_rate_limit",
    "BaseHTTPMiddleware:require_browser_or_token_for_mutations",
    "BaseHTTPMiddleware:require_api_token",
    "BaseHTTPMiddleware:bind_request_context",
    "MetricsMiddleware:",
]

FACE = "http://localhost:5173"
FOREIGN = "http://evil.example"
PRIVILEGED = "/api/v1/governance/emergency-stop"


@pytest.fixture
def client():
    with TestClient(
        app, base_url="http://localhost:8000", client=("127.0.0.1", 12345)
    ) as c:
        yield c


@pytest.fixture
def unbonded():
    """A caller the edge itself refuses (``require_api_token``: no token, not
    loopback), so the refusal comes from a middleware, not a route."""
    with TestClient(
        app, base_url="http://localhost:8000", client=("10.0.0.5", 12345)
    ) as c:
        yield c


def test_an_edge_refusal_is_readable_by_the_face(unbonded) -> None:
    """2026-11-30: the face could not tell an expired session from an
    unreachable backend; the edge's refusal carried no CORS header."""
    r = unbonded.get(PRIVILEGED, headers={"Origin": FACE})
    assert r.status_code == 403
    assert r.headers.get("access-control-allow-origin") == FACE


def test_a_foreign_origin_still_cannot_read_it(unbonded) -> None:
    r = unbonded.get(PRIVILEGED, headers={"Origin": FOREIGN})
    assert r.status_code == 403
    assert "access-control-allow-origin" not in r.headers


def test_a_foreign_origins_write_is_still_refused(client) -> None:
    r = client.post(PRIVILEGED, json={}, headers={"Origin": FOREIGN})
    assert r.status_code == 403
    assert "access-control-allow-origin" not in r.headers


def test_the_faces_preflight_still_answers(client) -> None:
    r = client.options(
        PRIVILEGED, headers={"Origin": FACE, "Access-Control-Request-Method": "GET"}
    )
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == FACE


def _stack() -> list[str]:
    out = []
    for m in app.user_middleware:
        options = getattr(m, "kwargs", None) or getattr(m, "options", None) or {}
        dispatch = options.get("dispatch")
        out.append(f"{m.cls.__name__}:{getattr(dispatch, '__name__', '')}")
    return out


def test_the_middleware_stack_is_exactly_the_original_order() -> None:
    assert _stack() == EXPECTED


def test_main_still_exports_what_tests_and_callers_import() -> None:
    from aios.api import main

    for name in (
        "_validate_cors_origins",
        "bind_request_context",
        "_is_private_ip",
        "_real_client_ip",
        "_RATE_LIMIT_ENDPOINTS",
        "_ROUTE_AUTHORITY",
        "_check_endpoint_rate_limit",
    ):
        assert getattr(main, name) is getattr(http_middleware, name), name
