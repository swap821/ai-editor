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

from aios.boot_attestation import attest_boot, attestation_state, rebaseline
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
    assert findings == [] and seen == {"rang": [], "trusted": GOOD}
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
    assert seen["rang"] == []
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
            open_pulls=lambda: [],
            brief=lambda: {},
            sandbox=lambda seen: ({}, [], seen),
            attestation=lambda seen: hw.check_attestation(
                seen, read=lambda: tampered, now=DAY
            ),
            now=DAY,
        )

    cycle()
    cycle()
    assert [t for t, _b in shown] == ["GAGOS: the security spine reads TAMPERED"]
    lines = (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    assert first["attestation"]["tampered"] is True
    assert first["attestation"]["spine_hash"] == BAD[:16]
    assert json.loads(lines[1])["findings"] == []


# --------------------------------------------------------------------------- #
# The 2026-12-20 review: ways the doorbell could stay silent
# --------------------------------------------------------------------------- #
NO_LOG = {"last_integrity": None, "last_ts": None, "baseline_hash": None}


def test_lost_log_rings_daily() -> None:
    gone = _state(**NO_LOG)
    findings = _check({"trusted": GOOD}, gone)[1]
    assert [f.title for f in findings] == ["GAGOS: the boot attestation log is gone"]
    _s, _f, seen = _check({"trusted": GOOD}, gone)
    assert _check(seen, gone)[1] == []
    assert len(_check(seen, gone, DAY + timedelta(days=1))[1]) == 1
    assert seen["trusted"] == GOOD  # kept while the log is gone


def test_restarted_log_rings_daily() -> None:
    restarted = _state(
        current_hash=BAD,
        last_integrity="first_boot",
        baseline_hash=BAD,
        baseline_began="first_boot",
    )
    _s, findings, seen = _check({"trusted": GOOD}, restarted)
    assert [f.title for f in findings] == ["GAGOS: the boot attestation started again"]
    assert seen["trusted"] == GOOD  # not adopted: only his re-baseline moves it
    assert _check(seen, restarted)[1] == []
    assert len(_check(seen, restarted, DAY + timedelta(days=1))[1]) == 1


def test_unseen_first_boot_still_rings() -> None:
    """Two boots between two runs: the log's last line already reads valid."""
    later = _state(current_hash=BAD, baseline_hash=BAD, baseline_began="first_boot")
    findings = _check({"trusted": GOOD}, later)[1]
    assert [f.title for f in findings] == ["GAGOS: the boot attestation started again"]


def test_unknown_origin_rings() -> None:
    odd = _state(current_hash=BAD, baseline_hash=BAD)  # baseline_began missing
    findings = _check({"trusted": GOOD}, odd)[1]
    assert [f.title for f in findings] == [
        "GAGOS: the boot attestation trusts a new baseline"
    ]


def test_rebaselined_is_adopted() -> None:
    his = _state(current_hash=BAD, baseline_hash=BAD, baseline_began="rebaselined")
    _s, findings, seen = _check({"trusted": GOOD}, his)
    assert findings == [] and seen["trusted"] == BAD


def test_restart_same_hash_quiet() -> None:
    same = _state(last_integrity="first_boot")
    assert _check({"trusted": GOOD}, same)[1] == []


def test_hash_back_and_forth_same_day() -> None:
    def tampered(h):
        return _state(current_hash=h, last_integrity="TAMPERED", tampered=True)

    _s, _f, seen = _check({}, tampered(BAD))
    _s, _f, seen = _check(seen, tampered("c" * 64))
    assert _check(seen, tampered(BAD))[1] == []


def test_real_deleted_log_rings(tmp_path: Path) -> None:
    root = _project(tmp_path)
    attest_boot(root)
    read = lambda: attestation_state(root)  # noqa: E731
    _s, _f, seen = hw.check_attestation({}, read=read, now=DAY)
    (root / "aios" / "security" / "gate.py").write_text("ALLOW = 1\n", encoding="utf-8")
    assert attest_boot(root)["integrity"] == "TAMPERED"
    (root / ".aios" / "audit" / "boot-attestation.jsonl").unlink()

    findings = hw.check_attestation(seen, read=read, now=DAY)[1]
    assert [f.title for f in findings] == ["GAGOS: the boot attestation log is gone"]


def test_production_reader_uses_project_root(tmp_path: Path, monkeypatch) -> None:
    from aios import config

    root = _project(tmp_path)
    attest_boot(root)
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    reading = hw.boot_attestation_state()
    assert reading == {**attestation_state(root), "baseline_began": "first_boot"}
    assert reading == hw.attestation_reading(root)


def test_real_two_boots_between_runs(tmp_path: Path) -> None:
    """A tamper, a deleted log and two boots before the next run: rung, not
    adopted; his re-baseline at that hash then quiets it."""
    root = _project(tmp_path)
    attest_boot(root)
    read = lambda: hw.attestation_reading(root)  # noqa: E731
    _s, _f, seen = hw.check_attestation({}, read=read, now=DAY)
    (root / "aios" / "security" / "gate.py").write_text("ALLOW = 2\n", encoding="utf-8")
    (root / ".aios" / "audit" / "boot-attestation.jsonl").unlink()
    assert attest_boot(root)["integrity"] == "first_boot"
    assert attest_boot(root)["integrity"] == "valid"

    _s, findings, seen = hw.check_attestation(seen, read=read, now=DAY)
    assert [f.title for f in findings] == ["GAGOS: the boot attestation started again"]

    rebaseline(
        root, by="operator", expected_hash=attestation_state(root)["current_hash"]
    )
    later = DAY + timedelta(days=1)
    _s, findings, seen = hw.check_attestation(seen, read=read, now=later)
    assert findings == []
    assert seen["trusted"] == attestation_state(root)["current_hash"]


TAMPERED = _state(current_hash=BAD, last_integrity="TAMPERED", tampered=True)


def _cycle(tmp_path: Path, notify, **over):
    kwargs = dict(
        data_dir=tmp_path,
        notify=notify,
        ollama_check=lambda: ({"available": True}, []),
        ci_runs=lambda: [],
        recent_runs=lambda: [],
        open_pulls=lambda: [],
        brief=lambda: {},
        sandbox=lambda seen: ({}, [], seen),
        attestation=lambda seen: hw.check_attestation(
            seen, read=lambda: TAMPERED, now=DAY
        ),
        now=DAY,
    )
    kwargs.update(over)
    return hw.run_once(**kwargs)


def _log(tmp_path: Path) -> list[dict]:
    text = (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_crashed_check_does_not_stop_others(tmp_path: Path) -> None:
    def broken():
        raise RuntimeError("boom")

    shown = []
    notify = lambda t, b: shown.append(t) or True  # noqa: E731
    _cycle(tmp_path, notify, ollama_check=broken)
    assert shown == [
        "GAGOS: the security spine reads TAMPERED",
        "GAGOS's health watch: its Ollama check failed",
    ]
    assert _log(tmp_path)[0]["crashed"] == {"Ollama": "RuntimeError: boom"}

    _cycle(tmp_path, notify, ollama_check=broken)  # same day: both quiet
    assert len(shown) == 2


def test_ci_listing_crash_still_rings(tmp_path: Path) -> None:
    no_id = [{"status": "completed", "conclusion": "failure", "name": "CI"}]
    shown = []
    _cycle(tmp_path, lambda t, b: shown.append(t) or True, ci_runs=lambda: no_id)
    assert "GAGOS: the security spine reads TAMPERED" in shown
    assert "CI" in _log(tmp_path)[0]["crashed"]


def test_undelivered_ring_rings_again(tmp_path: Path) -> None:
    shown = []
    _cycle(tmp_path, lambda t, b: shown.append(t) and False)
    _cycle(tmp_path, lambda t, b: shown.append(t) or True)
    _cycle(tmp_path, lambda t, b: shown.append(t) or True)
    assert shown == ["GAGOS: the security spine reads TAMPERED"] * 2
    assert [line["notified"] for line in _log(tmp_path)] == [[False], [True], []]


def test_notify_error_rings_again(tmp_path: Path) -> None:
    def fails(title, body):
        raise OSError("no desktop")

    _cycle(tmp_path, fails)
    shown = []
    _cycle(tmp_path, lambda t, b: shown.append(t) or True)
    assert shown == ["GAGOS: the security spine reads TAMPERED"]
    assert _log(tmp_path)[0]["notified"] == [False]


def test_main_runs_without_config(monkeypatch) -> None:
    def no_config():
        raise ImportError("aios.config")

    seen_dirs = []
    monkeypatch.setattr(hw, "_default_data_dir", no_config)
    monkeypatch.setattr(
        hw,
        "run_once",
        lambda *, data_dir, quiet, **daily_checks: (
            seen_dirs.append(data_dir) or hw.RunReport(ts="t")
        ),
    )
    assert hw.main(["--once", "--quiet"]) == 0
    assert seen_dirs == [hw.REPO_ROOT / "data" / "health_watch"]


# --------------------------------------------------------------------------- #
# The 2026-12-20 second review: state and log faults never end the run
# --------------------------------------------------------------------------- #
def test_corrupt_state_files_still_ring(tmp_path: Path) -> None:
    for name in ("attestation_seen.json", "crash_seen.json", "state.json"):
        (tmp_path / name).write_text("[" * 200_000, encoding="utf-8")
    shown = []
    _cycle(tmp_path, lambda t, b: shown.append(t) or True)
    assert shown == ["GAGOS: the security spine reads TAMPERED"]


def test_unwritable_state_still_rings(tmp_path: Path) -> None:
    blocked = tmp_path / "not-a-dir"
    blocked.write_text("a file where the state directory should be\n")
    shown = []
    report = _cycle(blocked, lambda t, b: shown.append(t) or True)
    assert shown == [
        "GAGOS: the security spine reads TAMPERED",
        "GAGOS's health watch could not save its state",
    ]
    assert "log" in report.crashed and "saving attestation" in report.crashed


def test_main_says_when_the_run_fails(monkeypatch) -> None:
    def broken(**_kwargs):
        raise RuntimeError("boom")

    toasts = []
    monkeypatch.setattr(hw, "_default_data_dir", lambda: Path("unused"))
    monkeypatch.setattr(hw, "run_once", broken)
    monkeypatch.setattr(hw, "windows_toast", lambda t, b: toasts.append(t) or True)
    assert hw.main(["--once"]) == 1
    assert toasts == ["GAGOS's health watch failed"]


def test_other_checks_keep_their_throttle(tmp_path: Path) -> None:
    """Only the spine's alarm waits for delivery; a standing sandbox finding
    rings once a day even when the notification does not show."""
    bell = hw.Finding("sandbox", "GAGOS's sandbox cannot run", "image missing")

    def sandbox(seen):
        return {}, ([] if seen.get("rang") else [bell]), {"rang": ["img@day"]}

    shown = []
    quiet_spine = lambda seen: hw.check_attestation(  # noqa: E731
        seen, read=lambda: _state(), now=DAY
    )
    for _ in range(2):
        _cycle(
            tmp_path,
            lambda t, b: shown.append(t) and False,
            sandbox=sandbox,
            attestation=quiet_spine,
        )
    assert shown == ["GAGOS's sandbox cannot run"]


def test_gone_log_says_if_files_changed() -> None:
    same = _check({"trusted": GOOD}, _state(**NO_LOG))[1][0].detail
    moved = _check({"trusted": GOOD}, _state(current_hash=BAD, **NO_LOG))[1][0].detail
    assert "still hashes to that trusted value" in same
    assert "NOT the trusted value" in moved


# --------------------------------------------------------------------------- #
# The 2026-12-20 third review
# --------------------------------------------------------------------------- #
def test_crash_rings_again_after_recovery(tmp_path: Path) -> None:
    calls = iter([RuntimeError("one"), None, RuntimeError("two")])

    def flaky(seen):
        error = next(calls)
        if error:
            raise error
        return {}, [], seen

    shown = []
    for _ in range(3):
        _cycle(tmp_path, lambda t, b: shown.append(t) or True, attestation=flaky)
    failed = "GAGOS's health watch: its attestation check failed"
    assert shown == [failed, failed]


def test_log_write_failure_rings_once_a_day(tmp_path: Path) -> None:
    (tmp_path / "health_watch.jsonl").mkdir()  # the log cannot be opened
    quiet = lambda seen: ({}, [], seen)  # noqa: E731
    shown = []
    for _ in range(2):
        report = _cycle(
            tmp_path, lambda t, b: shown.append(t) or True, attestation=quiet
        )
        assert "log" in report.crashed
    assert shown == ["GAGOS's health watch could not save its state"]
    later = DAY + timedelta(days=1)
    _cycle(tmp_path, lambda t, b: shown.append(t) or True, attestation=quiet, now=later)
    assert len(shown) == 2


def test_origin_read_failure_keeps_the_reading(tmp_path: Path, monkeypatch) -> None:
    """The fourth review: a failed origin read once discarded the whole
    reading, so a changed baseline rang only as "could not be checked"."""
    from aios import boot_attestation

    root = _project(tmp_path)
    attest_boot(root)

    def locked(_root):
        raise PermissionError("the log is locked")

    monkeypatch.setattr(boot_attestation, "baseline_began", locked)
    reading = hw.attestation_reading(root)
    assert reading["baseline_began"] == "unreadable: PermissionError"
    assert reading["current_hash"] == attestation_state(root)["current_hash"]
    findings = hw.check_attestation({"trusted": GOOD}, read=lambda: reading, now=DAY)[1]
    assert [f.title for f in findings] == [
        "GAGOS: the boot attestation trusts a new baseline"
    ]
