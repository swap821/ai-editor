"""Three faults of the audit of 2026-12-15 that could reach the operator.

- Pressing "refresh" while Ollama was unreachable suspended every approved local
  model, and he had to qualify and approve each one again.
- A mission whose worker, or whose check, raised stayed RUNNING for ever.
- A mission that a Queen had stopped was FAILED, while its ledger and the King's
  report said "completed".
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from aios.core.autonomy import UNGOVERNED_FIXTURE
from aios.core.llm import OllamaClient
from aios.council import CouncilOrchestrator
from aios.domain.local_workforce.registry import LocalWorkforceRegistry
from aios.domain.missions.mission_state import MissionState
from aios.memory.db import get_connection, init_memory_db
from aios.runtime.contracts import QueenVerdict
from tests.test_council_orchestrator import _request, _workspace


@pytest.fixture()
def approved_model():
    init_memory_db()
    ollama = MagicMock(spec=OllamaClient)
    ollama.list_detailed_models.return_value = [{"name": "clerk:3b", "details": {}}]
    registry = LocalWorkforceRegistry(ollama)
    with get_connection() as conn:
        conn.execute("DELETE FROM local_worker_models")
        conn.commit()
    registry.reconcile()
    with get_connection() as conn:
        conn.execute("UPDATE local_worker_models SET admission_status = 'approved'")
        conn.commit()
    return registry, ollama


@pytest.mark.parametrize(
    ("reachable", "status", "installed"),
    [(False, "approved", True), (True, "suspended", False)],
    ids=["Ollama does not answer", "the model was really removed"],
)
def test_only_a_removed_model_loses_its_approval(
    approved_model, reachable, status, installed
) -> None:
    registry, ollama = approved_model
    # An unreachable Ollama and an empty one both give an empty list here.
    ollama.list_detailed_models.return_value = []
    ollama.list_models.return_value = {"available": reachable, "models": []}
    registry.reconcile()
    model = registry.get_model("clerk:3b")
    assert (model.admission_status, model.installed) == (status, installed)


@pytest.fixture()
def approved_mission(tmp_path: Path, monkeypatch):
    # The worker's tests run in a subprocess here; CI has no Docker for them.
    monkeypatch.setenv("AIOS_APPROVED_EXECUTION_BACKEND", "host")
    council = CouncilOrchestrator(
        runtime_root=tmp_path / "runtime", emergency_stop=UNGOVERNED_FIXTURE
    )
    planned = council.deliberate(_request(_workspace(tmp_path)))
    mission_id = planned.contract.mission_id
    council.mission_service.approve(
        mission_id,
        operator_id="human-sovereign-test",
        capability_digest="sha256:test",
        contract_digest=council.mission_service.repository.get(
            mission_id
        ).contract_digest,
        authentication_event_id="auth-test",
        session_id="session-test",
    )

    def run():
        return asyncio.run(council.execute(planned.contract, planned.verdicts))

    return council, run, lambda: council.mission_service.repository.get(mission_id)


@pytest.mark.parametrize("part", ["worker", "check"])
def test_a_mission_that_crashes_is_failed_not_running(
    approved_mission, monkeypatch, part
) -> None:
    council, run, record = approved_mission
    journal: list[str] = []
    monkeypatch.setattr(
        council, "_journal_append", lambda _, step: journal.append(step)
    )

    def crash(*_args, **_kwargs):
        raise RuntimeError("disk full")

    if part == "worker":
        monkeypatch.setattr(council.foundry, "run", crash)
    else:
        monkeypatch.setattr(council.testing, "verify", crash)
    with pytest.raises(RuntimeError, match="disk full"):
        run()
    assert record().state is MissionState.FAILED
    assert journal[-1] == "FAILED"


def test_a_crash_after_the_emergency_stop_leaves_the_stop_on_record(
    approved_mission, monkeypatch
) -> None:
    """The stop has ended the mission already; the crash it causes is no second end."""
    council, run, record = approved_mission

    def stopped(contract, **_kwargs):
        council.mission_service.repository.apply_transition(
            contract.mission_id,
            MissionState.KILLED,
            actor="emergency-stop",
            reason="stopped by the operator",
        )
        raise RuntimeError("worker is gone")

    monkeypatch.setattr(council.foundry, "run", stopped)
    with pytest.raises(RuntimeError, match="worker is gone"):
        run()
    assert record().state is MissionState.KILLED


def test_the_ledger_of_a_blocked_mission_says_failed(approved_mission) -> None:
    council, run, record = approved_mission

    class Refusing:
        def verify(self, *, contract, ledger):
            return QueenVerdict(
                queen="testing",
                verdict="deny",
                risk="RED",
                reason="the change breaks the login",
                confidence=0.9,
            )

    council.testing = Refusing()
    done = run()
    assert done.worker_run.ledger.status == "completed", "the worker did its part"
    assert record().state is MissionState.FAILED
    assert (done.ledger.status, done.report.status) == ("failed", "failed")


def test_the_ledger_of_a_finished_mission_still_says_completed(
    approved_mission,
) -> None:
    _, run, record = approved_mission
    done = run()
    assert record().state is MissionState.COMPLETED
    assert (done.ledger.status, done.report.status) == ("completed", "completed")
