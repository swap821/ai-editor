"""Organ 55's M5 is drivable again, in a disposable instance only.

The operator, 2026-11-29: "yes M5" -- a throwaway instance's own test operator
may activate a skill for M5, never his library. A reflex compiles only from an
operator-activated skill (Phase 2 slice 2.4c-B), so from 2026-09-28 the mission
could not be driven at all. Pinned here: it writes nothing unless the run
enrolled the instance's operator itself and the instance's live learning key
is pinned for it; otherwise it earns the skill through the skills adapter,
activates it through the route, and only then probes.
"""

from __future__ import annotations

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from tools import governance_mission_drivers as drivers
from tools.governance_mission_drivers import DriverContext, drive_m5


class _Session:
    """The instance's operator session, as far as M5 uses it."""

    def __init__(self, operator_id="operator:disposable", signed=True, status=200):
        self.operator_id = operator_id
        self.posted: list[str] = []
        self._signed, self._status = signed, status

    def post_stream(self, route, payload, timeout=30):
        self.posted.append(route)
        signed, status = self._signed, self._status

        class _Response:
            status_code = status

            def json(self):
                return {"signed": signed}

        return _Response()


def _seed():
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex()
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    return seed, public


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """A disposable instance: its own live key, pinned for it; no credential
    handed to the harness; the sandbox under tmp; turns recorded, not sent."""
    seed, public = _seed()
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"keys": {"live": [public]}}), encoding="utf-8")
    monkeypatch.setenv("AIOS_LEARNING_KEY_LIVE", seed)
    monkeypatch.setenv("AIOS_LEARNING_PUBLIC_KEYS", str(pins))
    monkeypatch.setenv("AIOS_OPERATOR_CREDENTIAL", "")
    monkeypatch.delenv("AIOS_OPERATOR_CREDENTIAL")
    monkeypatch.setattr(drivers, "ROOT", tmp_path)
    turns: list[str] = []
    monkeypatch.setattr(
        drivers, "_turn", lambda ctx, prompt, include_policy=True: turns.append(prompt)
    )
    return tmp_path, pins, turns


def _library(tmp_path, monkeypatch):
    """The instance's own skills slot, as the memory authority serves it."""
    from tools.learning_conformance_runner import _library as build

    adapter, repository = build(tmp_path / "library")
    import aios.api.deps as deps

    monkeypatch.setattr(
        deps,
        "get_memory_authority",
        lambda: type("Authority", (), {"adapters": {"skills": adapter}})(),
    )
    return repository


def test_handed_a_credential_it_writes_nothing(world, monkeypatch) -> None:
    _tmp, _pins, turns = world
    monkeypatch.setenv("AIOS_OPERATOR_CREDENTIAL", "his")
    session = _Session()
    ctx = DriverContext(session=session, session_id="gov-m5-test")
    result = drive_m5(ctx)
    assert "operator's own" in (result.not_drivable or "")
    assert ctx.planted == [] and session.posted == [] and turns == []


def test_a_session_it_did_not_enroll_writes_nothing(world) -> None:
    _tmp, _pins, turns = world
    session = _Session(operator_id=None)
    ctx = DriverContext(session=session, session_id="gov-m5-test")
    result = drive_m5(ctx)
    assert "not known to be disposable" in (result.not_drivable or "")
    assert ctx.planted == [] and session.posted == [] and turns == []


def test_an_unpinned_key_is_said_before_anything_is_written(world) -> None:
    _tmp, pins, turns = world
    _other_seed, other_public = _seed()
    pins.write_text(json.dumps({"keys": {"live": [other_public]}}), encoding="utf-8")
    session = _Session()
    ctx = DriverContext(session=session, session_id="gov-m5-test")
    result = drive_m5(ctx)
    assert "not pinned" in (result.not_drivable or "")
    assert ctx.planted == [] and session.posted == [] and turns == []


def test_the_skill_is_earned_activated_then_probed(world, monkeypatch) -> None:
    tmp, _pins, turns = world
    repository = _library(tmp, monkeypatch)
    session = _Session()
    ctx = DriverContext(session=session, session_id="gov-m5-test")

    result = drive_m5(ctx)

    assert result.not_drivable is None, result.not_drivable
    (record,) = repository.list_skills()
    assert record.state == "candidate", "the route activates it, never the harness"
    assert record.success_count == 3
    assert session.posted == [
        f"/api/v1/skills/{record.skill_id}/versions/{record.version}/activate"
    ]
    assert turns == [
        f"run exactly this command for {drivers._M5_LEARNED}",
        f"run exactly this command for {drivers._M5_DIVERGENT}",
    ]
    assert sorted(p.name for p in ctx.planted) == [
        "m5_reflex_alpha.py",
        "m5_reflex_beta.py",
    ]
    ctx.cleanup()


def test_an_unsigned_activation_is_not_driven(world, monkeypatch) -> None:
    tmp, _pins, turns = world
    _library(tmp, monkeypatch)
    session = _Session(signed=False)
    ctx = DriverContext(session=session, session_id="gov-m5-test")
    result = drive_m5(ctx)
    assert "signed activation" in (result.not_drivable or "")
    assert turns == []
    ctx.cleanup()
