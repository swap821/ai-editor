"""The doorbell rings when the security spine reads TAMPERED (2026-12-19).

The operator: "make health watch alert me on TAMPERED". Since #929 a TAMPERED
boot stays TAMPERED until he re-baselines with scripts/rebaseline_boot.py,
but the verdict was only a warning in the backend's startup log. The watch now
reads the same attestation log every half hour. It rings when the last boot
read TAMPERED, and sooner, when the spine no longer hashes to its trusted
baseline (the next start will read TAMPERED): on first sight, once a day while
it lasts, and again when the spine changes again.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aios.boot_attestation import attest_boot, attestation_state
from tests.test_health_watch import hw

DAY = datetime(2026, 12, 19, 18, 0, tzinfo=timezone.utc)
GOOD = "a" * 64
BAD = "b" * 64


def _state(**over) -> dict:
    base = {
        "current_hash": GOOD,
        "files": ["gate.py"],
        "last_integrity": "valid",
        "last_ts": "2026-12-19T17:00:00+00:00",
        "last_spine_hash": GOOD,
        "baseline_hash": GOOD,
        "tampered": False,
    }
    return {**base, **over}


def _check(seen, state, now=DAY):
    return hw.check_attestation(seen, read=lambda: state, now=now)


def test_clean_spine_is_quiet() -> None:
    state, findings, seen = _check({}, _state())
    assert findings == [] and seen == {"rang": []}
    assert state["read"] is True and state["tampered"] is False


def test_no_log_yet_is_quiet() -> None:
    blank = _state(last_integrity=None, last_ts=None, baseline_hash=None)
    assert _check({}, blank)[1] == []


def test_tampered_rings_once_a_day() -> None:
    tampered = _state(
        current_hash=BAD, last_integrity="TAMPERED", last_spine_hash=BAD, tampered=True
    )
    _state1, findings, seen = _check({}, tampered)
    assert len(findings) == 1
    assert findings[0].kind == "attestation"
    assert "TAMPERED" in findings[0].title
    assert "rebaseline_boot.py" in findings[0].detail
    assert BAD[:16] in findings[0].detail and GOOD[:16] in findings[0].detail

    assert _check(seen, tampered)[1] == []  # same day: no second ring
    assert len(_check(seen, tampered, DAY + timedelta(days=1))[1]) == 1


def test_files_put_back_still_ring() -> None:
    """The files match the baseline again; the verdict stays TAMPERED."""
    put_back = _state(last_integrity="TAMPERED", tampered=True)
    findings = _check({}, put_back)[1]
    assert len(findings) == 1 and "matches the baseline again" in findings[0].detail


def test_unreadable_log_rings() -> None:
    torn = _state(last_integrity="unreadable", baseline_hash=None, tampered=True)
    findings = _check({}, torn)[1]
    assert len(findings) == 1 and "cannot be read" in findings[0].detail


def test_changed_spine_rings_before_a_boot() -> None:
    changed = _state(current_hash=BAD)
    findings = _check({}, changed)[1]
    assert len(findings) == 1
    assert findings[0].title == "GAGOS: the security spine changed"
    assert "next start will read TAMPERED" in findings[0].detail


def test_another_change_rings_again_same_day() -> None:
    _s, _f, seen = _check({}, _state(current_hash=BAD))
    again = _check(seen, _state(current_hash="c" * 64))[1]
    assert len(again) == 1


def test_cleared_then_back_rings_again() -> None:
    changed = _state(current_hash=BAD)
    _s, _f, seen = _check({}, changed)
    _s, _f, seen = _check(seen, _state())  # re-baselined: quiet, forgets
    assert seen == {"rang": []}
    assert len(_check(seen, changed)[1]) == 1


def test_failed_check_rings_once_a_day() -> None:
    def broken():
        raise OSError("disk gone")

    state, findings, seen = hw.check_attestation({}, read=broken, now=DAY)
    assert state["read"] is False and "disk gone" in state["error"]
    assert len(findings) == 1 and "could not be checked" in findings[0].title
    assert hw.check_attestation(seen, read=broken, now=DAY)[1] == []


# --------------------------------------------------------------------------- #
# The real attestation log, end to end
# --------------------------------------------------------------------------- #
def _project(tmp_path: Path) -> Path:
    spine = tmp_path / "aios" / "security"
    spine.mkdir(parents=True)
    (spine / "gate.py").write_text("ALLOW = False\n", encoding="utf-8")
    return tmp_path


def test_real_tampered_boot_rings(tmp_path: Path) -> None:
    root = _project(tmp_path)
    attest_boot(root)
    read = lambda: attestation_state(root)  # noqa: E731
    assert hw.check_attestation({}, read=read, now=DAY)[1] == []

    (root / "aios" / "security" / "gate.py").write_text(
        "ALLOW = True\n", encoding="utf-8"
    )
    before_boot = hw.check_attestation({}, read=read, now=DAY)[1]
    assert [f.title for f in before_boot] == ["GAGOS: the security spine changed"]

    assert attest_boot(root)["integrity"] == "TAMPERED"
    after_boot = hw.check_attestation({}, read=read, now=DAY)[1]
    assert [f.title for f in after_boot] == ["GAGOS: the security spine reads TAMPERED"]


def test_cycle_rings_and_logs(tmp_path: Path) -> None:
    shown = []
    tampered = _state(current_hash=BAD, last_integrity="TAMPERED", tampered=True)

    def cycle():
        return hw.run_once(
            data_dir=tmp_path,
            notify=lambda t, b: shown.append((t, b)) or True,
            ollama_check=lambda: ({"available": True}, []),
            ci_runs=lambda: [],
            recent_runs=lambda: [],
            brief=lambda: {},
            sandbox=lambda seen: ({}, [], seen),
            attestation=lambda seen: hw.check_attestation(seen, read=lambda: tampered),
        )

    cycle()
    cycle()
    assert [t for t, _b in shown] == ["GAGOS: the security spine reads TAMPERED"]
    lines = (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    assert first["attestation"]["tampered"] is True
    assert first["attestation"]["spine_hash"] == BAD[:16]
    assert json.loads(lines[1])["findings"] == []
