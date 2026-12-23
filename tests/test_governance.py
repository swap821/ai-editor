"""Slice 24 emergency-control and autonomy-gate tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from aios.application.autonomy import GovernedAutonomy
from aios.application.governance import (
    EmergencyStopController,
    EmergencyStopError,
    EmergencyStopHooks,
)
from aios.domain.autonomy import ActionClassKey
from aios.domain.governance import EmergencyStopRequest


def _request() -> EmergencyStopRequest:
    return EmergencyStopRequest(
        operator_id="operator-1",
        authentication_event_id="auth-event-1",
        reason="operator requested an immediate halt",
    )


def _controller(tmp_path: Path, calls: list[str]) -> EmergencyStopController:
    return EmergencyStopController(
        tmp_path / "emergency.db",
        hooks=EmergencyStopHooks(
            revoke_capabilities=lambda: calls.append("revoke"),
            cancel_queued_missions=lambda: calls.append("cancel"),
            kill_active_workers=lambda: calls.append("kill"),
            disable_autonomy=lambda: calls.append("disable"),
            preserve_evidence=lambda reason: calls.append(f"evidence:{reason}"),
        ),
    )


def test_emergency_stop_persists_before_running_all_hooks(tmp_path: Path) -> None:
    calls: list[str] = []
    controller = _controller(tmp_path, calls)
    state = controller.engage(_request())
    assert state.engaged is True
    assert state.generation == 1
    assert set(calls[:4]) == {"revoke", "cancel", "kill", "disable"}
    assert calls[4].startswith("evidence:")
    assert all(value == "completed" for value in state.actions.values())
    assert EmergencyStopController(
        tmp_path / "emergency.db", hooks=controller.hooks
    ).is_engaged()
    with controller._connect() as conn:
        migration = conn.execute(
            "SELECT version, name FROM schema_migrations WHERE version = 3"
        ).fetchone()
    assert tuple(migration) == (3, "emergency_stop_v1")


def test_a_second_press_tries_again_what_failed(tmp_path: Path) -> None:
    """It answered "engaged" and tried nothing (audit F0288, 2026-12-23)."""
    calls: list[str] = []
    controller = _controller(tmp_path, calls)
    alive = [True]

    def kill() -> None:
        calls.append("kill")
        if alive[0]:
            raise RuntimeError("a worker does not end")

    controller.hooks = replace(controller.hooks, kill_active_workers=kill)
    press = _request()
    with pytest.raises(EmergencyStopError, match="kill_active_workers"):
        controller.engage(press)

    calls.clear()
    with pytest.raises(EmergencyStopError, match="kill_active_workers"):
        controller.engage(press)
    assert calls == ["kill"], "only what failed is tried again"

    alive[0] = False
    state = controller.engage(press)
    assert state.engaged and state.failure is None
    assert set(state.actions) == set(controller._HOOK_NAMES), "the rest is kept"

    calls.clear()
    assert controller.engage(press).engaged and calls == []


def test_a_late_try_does_not_write_into_a_later_stop(tmp_path: Path) -> None:
    """Its result would hide a part that failed in the later stop."""
    controller = _controller(tmp_path, [])

    def fails() -> None:
        raise RuntimeError("no")

    controller.hooks = replace(controller.hooks, kill_active_workers=fails)
    with pytest.raises(EmergencyStopError):
        controller.engage(_request())

    def cleared_and_stopped_anew() -> None:
        # While the second press's hook runs: the operator clears the stop, a new
        # one is engaged, and there another part fails.
        with controller._connect() as conn:
            conn.execute(
                "UPDATE emergency_stop_state SET generation = generation + 1, "
                "failure = 'revoke_capabilities'"
            )

    controller.hooks = replace(
        controller.hooks, kill_active_workers=cleared_and_stopped_anew
    )
    state = controller.engage(_request())
    assert state.engaged and state.failure == "revoke_capabilities"


def test_emergency_stop_is_idempotent_and_clear_requires_authentication(
    tmp_path: Path,
) -> None:
    calls: list[str] = []
    controller = _controller(tmp_path, calls)
    controller.engage(_request())
    call_count = len(calls)
    assert controller.engage(_request()).generation == 1
    assert len(calls) == call_count
    with pytest.raises(EmergencyStopError):
        controller.clear(
            operator_id="",
            authentication_event_id="",
            session_id="",
            clear_capability="",
        )
    clear_capability = controller.issue_clear_capability(
        operator_id="operator-1",
        authentication_event_id="auth-event-2",
        session_id="session-2",
    )
    cleared = controller.clear(
        operator_id="operator-1",
        authentication_event_id="auth-event-2",
        session_id="session-2",
        clear_capability=clear_capability,
    )
    assert cleared.engaged is False
    controller.assert_operational()


def test_emergency_clear_capability_is_bound_single_use_and_restart_durable(
    tmp_path: Path,
) -> None:
    controller = _controller(tmp_path, [])
    controller.engage(_request())
    clear_capability = controller.issue_clear_capability(
        operator_id="operator-1",
        authentication_event_id="auth-event-2",
        session_id="session-2",
    )

    with pytest.raises(EmergencyStopError, match="exact emergency-clear capability"):
        controller.clear(
            operator_id="operator-1",
            authentication_event_id="auth-event-2",
            session_id="session-other",
            clear_capability=clear_capability,
        )

    reopened = EmergencyStopController(
        tmp_path / "emergency.db", hooks=controller.hooks
    )
    cleared = reopened.clear(
        operator_id="operator-1",
        authentication_event_id="auth-event-2",
        session_id="session-2",
        clear_capability=clear_capability,
    )
    assert cleared.engaged is False
    reopened.engage(
        EmergencyStopRequest(
            operator_id="operator-1",
            authentication_event_id="auth-event-3",
            reason="verify old clear capability cannot cross generations",
        )
    )
    with pytest.raises(EmergencyStopError, match="exact emergency-clear capability"):
        reopened.clear(
            operator_id="operator-1",
            authentication_event_id="auth-event-2",
            session_id="session-2",
            clear_capability=clear_capability,
        )


def test_failed_stop_hook_keeps_latch_engaged_and_reports_failure(
    tmp_path: Path,
) -> None:
    controller = EmergencyStopController(
        tmp_path / "emergency.db",
        hooks=EmergencyStopHooks(
            revoke_capabilities=lambda: True,
            cancel_queued_missions=lambda: (_ for _ in ()).throw(
                RuntimeError("no scheduler")
            ),
            kill_active_workers=lambda: True,
            disable_autonomy=lambda: True,
            preserve_evidence=lambda reason: True,
        ),
    )
    with pytest.raises(EmergencyStopError, match="cancel_queued_missions"):
        controller.engage(_request())
    state = controller.state()
    assert state.engaged is True
    assert state.actions["cancel_queued_missions"].startswith("failed:")
    with pytest.raises(EmergencyStopError, match="side effects are disabled"):
        controller.assert_operational()


def test_governed_autonomy_denies_when_emergency_latch_is_engaged() -> None:
    class Stopped:
        def assert_operational(self) -> None:
            raise EmergencyStopError("emergency stop is engaged")

    class Ledger:
        pass

    key = ActionClassKey(
        project_id="project-1",
        action_type="file_edit",
        tool="editor",
        target="src/app.py",
        path_class="workspace",
        verification_plan_digest="plan-1",
        policy_version="policy-1",
        model_id="local-model",
        data_classification="PROJECT_INTERNAL",
    )
    autonomy = GovernedAutonomy(
        ledger=Ledger(),
        enabled=True,
        profile_name="development",
        production_gate_open=True,
        emergency_stop=Stopped(),
    )
    decision = autonomy.evaluate(key)
    assert decision.status.value == "deny"
    assert decision.reason_codes == ("EMERGENCY_STOP_ENGAGED",)
