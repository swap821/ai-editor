"""Quorum bound on the policy enact route."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aios import config
from aios.api.action_guard import enforce_action_boundary
from aios.api.deps import require_privileged_operator
from aios.api.routes.sovereignty import PolicyEnactRequest, router
from aios.policy.engine import PolicyEngine


def _operator() -> SimpleNamespace:
    return SimpleNamespace(principal_id="op")


def _no_guard() -> None:
    return None


@pytest.fixture
def setup(monkeypatch, tmp_path):
    db = str(tmp_path / "p.db")
    monkeypatch.setattr(config, "POLICY_ENGINE", True)
    monkeypatch.setattr(config, "POLICY_DB", db)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_privileged_operator] = _operator
    app.dependency_overrides[enforce_action_boundary] = _no_guard
    engine = PolicyEngine(db_path=db)
    pid = engine.propose("agents must always verify output", proposed_by="op")
    assert pid
    assert _status(engine, pid) == "proposed"
    return TestClient(app), engine, pid


def _status(engine, pid):
    found = [p for p in engine.policy_chain() if p.policy_id == pid]
    assert found
    return found[-1].status.value


def _enact(client, pid, count):
    route = next(r for r in router.routes if r.endpoint.__name__ == "policy_enact")
    body = PolicyEnactRequest.model_construct(required_approvals=count).model_dump(
        by_alias=True
    )
    path = route.path.replace("{policy_id}", pid)
    return client.post(path, params={"policy_id": pid}, json=body)


def test_zero_is_422(setup):
    client, _engine, pid = setup
    assert _enact(client, pid, 0).status_code == 422


def test_negative_is_422(setup):
    client, _engine, pid = setup
    assert _enact(client, pid, -1).status_code == 422


def test_zero_stays_proposed(setup):
    client, engine, pid = setup
    _enact(client, pid, 0)
    assert _status(engine, pid) == "proposed"


def test_negative_stays_proposed(setup):
    client, engine, pid = setup
    _enact(client, pid, -1)
    assert _status(engine, pid) == "proposed"


def test_one_vote_enacts(setup):
    client, engine, pid = setup
    engine.vote(pid, queen="q1", approve=True, reason="ok")
    resp = _enact(client, pid, 1)
    assert resp.status_code == 200
    assert resp.json()["enacted"] is True
