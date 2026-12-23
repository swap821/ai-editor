from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from aios.api.main import app, get_council_runtime_root
from aios.runtime.contracts import (
    KingReport,
    MissionContract,
    QueenVerdict,
    RunLedger,
    WorkerResult,
)
from aios.runtime.king_report import KingReportStore, build_king_report
from aios.runtime.run_ledger import RunLedgerStore, build_run_ledger


def _seed_mission(runtime_root: Path, mission_id: str = "mission-api-1") -> None:
    contract = MissionContract(
        mission_id=mission_id,
        goal="Improve the login page without backend changes.",
        worker_type="hybrid_plan_worker",
        created_by="planner_queen",
        workspace_root=str(runtime_root / "workspace"),
        allowed_files=["frontend/src/pages/Login.jsx"],
        forbidden_files=["backend/", ".env", "aios/security/"],
        allowed_tools=["read_file", "write_file", "run_command"],
        verification_commands=["python -m pytest tests -q"],
    )
    verdict = QueenVerdict(
        queen="security",
        verdict="allow_with_approval",
        risk="YELLOW",
        reason="MissionContract passed deterministic security review.",
    )
    ledger = RunLedger(
        mission_id=mission_id,
        mission=contract.goal,
        risk_before="YELLOW",
        risk_after="YELLOW",
        contract=contract,
        workers_created=["worker-api"],
        files_allowed=list(contract.allowed_files),
        files_touched=["frontend/src/pages/Login.jsx"],
        blocked_attempts=[{"tool": "read_file", "reason": "path forbidden"}],
        verification={
            "commands": [{"command": ["python", "-m", "pytest"], "returncode": 0}]
        },
        council_verdicts=[verdict],
        status="completed",
        created_at="2026-06-27T00:00:00+00:00",
        completed_at="2026-06-27T00:00:01+00:00",
        evidence={"council": [verdict.model_dump()]},
    )
    report = KingReport(
        mission_id=mission_id,
        mission=contract.goal,
        status="completed",
        council_summary={
            "workers_created": ["worker-api"],
            "blocked_attempts": 1,
            "council_verdicts": [verdict.model_dump()],
            "model_routing": {
                "provider": "ollama",
                "model": "llama3.1:8b",
                "used_cloud": False,
                "fallback_used": False,
            },
        },
        recommendation="approve",
        risk="YELLOW",
        files=["frontend/src/pages/Login.jsx"],
        verification_result=dict(ledger.verification),
        approval_needed=True,
        rollback_available=False,
        evidence=dict(ledger.evidence),
        human_summary="Worker completed the mission under its MissionContract.",
    )
    RunLedgerStore(runtime_root).write(ledger)
    KingReportStore(runtime_root).write(report)


def _seed_weak_mission(runtime_root: Path, mission_id: str = "mission-weak-1") -> None:
    """A real WEAK-verified mission (echo, exit 0, no test runner) through the full
    A1 chain, so the payload exercises strength derivation end to end."""
    contract = MissionContract(
        mission_id=mission_id,
        goal="touch the login copy",
        worker_type="deterministic_worker",
        created_by="planner_queen",
        workspace_root=str(runtime_root / "workspace"),
        allowed_files=["frontend/src/pages/Login.jsx"],
        verification_commands=["echo done"],
        requires_approval=True,
    )
    result = WorkerResult(
        mission_id=mission_id,
        worker_id="worker-weak",
        status="completed",
        risk_after="YELLOW",
        started_at="2026-06-28T00:00:00+00:00",
        ended_at="2026-06-28T00:00:01+00:00",
        files_touched=["frontend/src/pages/Login.jsx"],
        evidence={
            "verification": [
                {
                    "command": ["echo", "done"],
                    "returncode": 0,
                    "stdout": "done",
                    "stderr": "",
                }
            ]
        },
    )
    ledger = build_run_ledger(
        contract=contract,
        handle=SimpleNamespace(worker_id="worker-weak"),
        result=result,
        created_at="2026-06-28T00:00:00+00:00",
    )
    report = build_king_report(ledger=ledger, result=result)
    RunLedgerStore(runtime_root).write(ledger)
    KingReportStore(runtime_root).write(report)


def test_council_missions_surfaces_weak_verification_strength(tmp_path: Path) -> None:
    runtime_root = tmp_path / "runtime"
    _seed_weak_mission(runtime_root)
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            response = client.get("/api/v1/council/missions")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    mission = response.json()["missions"][0]
    assert mission["recommendation"] == "approve"
    assert mission["verificationStrength"] == "WEAK"
    assert mission["verificationMeetsFloor"] is False
    assert mission["verificationBelowFloorWarning"]  # a caution is surfaced


def test_council_missions_lists_stored_reports(tmp_path: Path) -> None:
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root)
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            response = client.get("/api/v1/council/missions")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    mission = body["missions"][0]
    assert mission["missionId"] == "mission-api-1"
    assert mission["status"] == "completed"
    assert mission["recommendation"] == "approve"
    assert mission["blockedAttempts"] == 1
    assert mission["verificationPassed"] is True
    assert mission["modelRouting"]["provider"] == "ollama"


def test_council_missions_skips_corrupt_artifacts(tmp_path: Path) -> None:
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root, mission_id="mission-api-valid")
    corrupt_dir = runtime_root / "missions" / "mission-api-corrupt"
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "king_report.json").write_text("{not valid json", encoding="utf-8")
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            response = client.get("/api/v1/council/missions")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert [mission["missionId"] for mission in body["missions"]] == [
        "mission-api-valid"
    ]


def test_council_detail_and_report_return_422_on_corrupt_artifact(
    tmp_path: Path,
) -> None:
    """A corrupt single-mission artifact is a clean 422, not an unhandled 500
    (the list route already skips corrupt artifacts; these routes did not)."""
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root)
    KingReportStore(runtime_root).path_for("mission-api-1").write_text(
        "{not valid json", encoding="utf-8"
    )
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            detail = client.get("/api/v1/council/missions/mission-api-1")
            report = client.get("/api/v1/council/reports/mission-api-1")
    finally:
        app.dependency_overrides.clear()

    assert detail.status_code == 422
    assert report.status_code == 422


def test_council_mission_detail_and_report_reject_path_escape(
    tmp_path: Path,
) -> None:
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root)
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            detail = client.get("/api/v1/council/missions/mission-api-1")
            report = client.get("/api/v1/council/reports/mission-api-1")
            escaped = client.get("/api/v1/council/reports/..%2Fsecret")
    finally:
        app.dependency_overrides.clear()

    assert detail.status_code == 200
    assert detail.json()["ledger"]["blocked_attempts"][0]["reason"] == "path forbidden"
    assert report.status_code == 200
    assert report.json()["report"]["human_summary"].startswith("Worker completed")
    assert escaped.status_code in {404, 422}


def test_council_routes_reject_dotdot_traversal(tmp_path: Path) -> None:
    """A mission_id of '..' must not escape the missions/ tree on read or write.

    Uses %2e%2e (which survives client-side URL normalization) for GET, and the
    POST body for the write path, mirroring the two real escapes the review
    reproduced.
    """
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root)
    # A sibling artifact a single-level '..' escape would have reached/clobbered.
    (runtime_root / "king_report.json").write_text("{}", encoding="utf-8")
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            report_escape = client.get("/api/v1/council/reports/%2e%2e")
            detail_escape = client.get("/api/v1/council/missions/%2e%2e")
            write_escape = client.post(
                "/api/v1/council/approve",
                json={"missionId": "..", "reason": "traversal attempt"},
            )
    finally:
        app.dependency_overrides.clear()

    assert report_escape.status_code == 422
    assert detail_escape.status_code == 422
    assert write_escape.status_code == 422
    # The write must never have landed a decision outside missions/.
    assert not (runtime_root / "king_decision.json").exists()


def test_council_approve_records_king_report_decision(tmp_path: Path) -> None:
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root)
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            approved = client.post(
                "/api/v1/council/approve",
                json={"missionId": "mission-api-1", "reason": "verified by operator"},
            )
            detail = client.get("/api/v1/council/missions/mission-api-1")
    finally:
        app.dependency_overrides.clear()

    assert approved.status_code == 200
    assert approved.json()["decision"]["decision"] == "approve"
    assert approved.json()["approvalResponseWritten"] is False
    assert detail.json()["kingDecision"]["approved"] is True
    assert detail.json()["summary"]["kingDecision"]["reason"] == "verified by operator"


def test_council_reject_writes_pending_approval_response_once(tmp_path: Path) -> None:
    runtime_root = tmp_path / "runtime"
    _seed_mission(runtime_root)
    approvals_dir = runtime_root / "missions" / "mission-api-1" / "approvals"
    approvals_dir.mkdir(parents=True)
    request_id = "approval-api-1"
    (approvals_dir / f"{request_id}.request.json").write_text(
        json.dumps(
            {
                "request_id": request_id,
                "mission_id": "mission-api-1",
                "worker_id": "worker-api",
                "action": "write_file",
                "reason": "YELLOW write needs King decision",
                "created_at": "2026-06-27T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    app.dependency_overrides[get_council_runtime_root] = lambda: runtime_root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            before = client.get("/api/v1/council/missions/mission-api-1")
            rejected = client.post(
                "/api/v1/council/reject",
                json={
                    "missionId": "mission-api-1",
                    "requestId": request_id,
                    "reason": "scope too broad",
                },
            )
            repeated = client.post(
                "/api/v1/council/reject",
                json={"missionId": "mission-api-1", "requestId": request_id},
            )
    finally:
        app.dependency_overrides.clear()

    assert before.json()["pendingApprovals"][0]["requestId"] == request_id
    assert rejected.status_code == 200
    assert rejected.json()["approvalResponseWritten"] is True
    response = json.loads(
        (approvals_dir / f"{request_id}.response.json").read_text(encoding="utf-8")
    )
    assert response["approved"] is False
    assert response["reason"] == "scope too broad"
    assert repeated.status_code == 409


def test_a_decision_on_one_request_is_not_the_missions_decision(
    tmp_path: Path,
) -> None:
    """He approved the mission and later refused one request of its worker. The
    panel then showed the whole mission as refused (audit F0143)."""
    root = tmp_path / "runtime"
    _seed_mission(root)
    approvals = root / "missions" / "mission-api-1" / "approvals"
    approvals.mkdir(parents=True)
    (approvals / "r1.request.json").write_text(
        json.dumps({"request_id": "r1", "mission_id": "mission-api-1"}),
        encoding="utf-8",
    )
    stored = root / "missions" / "mission-api-1" / "king_decision.json"
    stored.write_text(json.dumps({"approved": True}), encoding="utf-8")
    app.dependency_overrides[get_council_runtime_root] = lambda: root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            refused = client.post(
                "/api/v1/council/reject",
                json={"missionId": "mission-api-1", "requestId": "r1"},
            )
    finally:
        app.dependency_overrides.clear()
    assert refused.status_code == 200, refused.text
    assert refused.json()["decision"]["approved"] is False
    assert json.loads(stored.read_text(encoding="utf-8")) == {"approved": True}


def test_only_the_missions_shown_are_read(tmp_path: Path, monkeypatch) -> None:
    """Every report GAGOS ever wrote was read for each look at the list (F0145)."""
    root = tmp_path / "runtime"
    for number in range(4):
        _seed_mission(root, f"mission-{number}")
        report = root / "missions" / f"mission-{number}" / "king_report.json"
        assert report.exists()
        os.utime(report, (1_000_000 + number, 1_000_000 + number))
    # The newest cannot be read: the next one takes its place in the list.
    broken = root / "missions" / "mission-3" / "king_report.json"
    broken.write_text("{not valid json", encoding="utf-8")
    os.utime(broken, (1_000_003, 1_000_003))
    read: list[str] = []
    real = KingReportStore.read
    monkeypatch.setattr(
        KingReportStore, "read", lambda s, m: (read.append(m), real(s, m))[1]
    )
    app.dependency_overrides[get_council_runtime_root] = lambda: root
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            body = client.get("/api/v1/council/missions?limit=2").json()
    finally:
        app.dependency_overrides.clear()
    assert read == ["mission-3", "mission-2", "mission-1"]
    assert [m["missionId"] for m in body["missions"]] == ["mission-2", "mission-1"]
    assert body["count"] == 3
