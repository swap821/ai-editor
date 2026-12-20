"""Tests for the boot attestation module."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from aios.boot_attestation import (
    attest_boot,
    baseline_began,
    compute_spine_hash,
    rebaseline,
    verify_spine_integrity,
)


class TestComputeSpineHash:
    """Tests for compute_spine_hash."""

    def test_consistent_hash_for_same_content(self, tmp_path: Path) -> None:
        """Same file content produces the same hash on repeated calls."""
        (tmp_path / "a.py").write_text("print('hello')", encoding="utf-8")
        (tmp_path / "b.py").write_text("x = 1", encoding="utf-8")

        h1 = compute_spine_hash(tmp_path)
        h2 = compute_spine_hash(tmp_path)
        assert h1 == h2

    def test_hash_changes_when_file_changes(self, tmp_path: Path) -> None:
        """Modifying a file produces a different hash."""
        (tmp_path / "a.py").write_text("print('hello')", encoding="utf-8")
        (tmp_path / "b.py").write_text("x = 1", encoding="utf-8")

        h1 = compute_spine_hash(tmp_path)

        (tmp_path / "b.py").write_text("x = 2", encoding="utf-8")

        h2 = compute_spine_hash(tmp_path)
        assert h1 != h2

    def test_empty_directory_produces_deterministic_hash(self, tmp_path: Path) -> None:
        """An empty directory (no .py files) still returns a deterministic hash."""
        h1 = compute_spine_hash(tmp_path)
        h2 = compute_spine_hash(tmp_path)
        assert h1 == h2
        # Hash of empty string concatenation
        assert len(h1) == 64  # SHA-256 hex length


class TestVerifySpineIntegrity:
    """Tests for verify_spine_integrity."""

    def test_verify_returns_true_when_matching(self, tmp_path: Path) -> None:
        (tmp_path / "mod.py").write_text("pass", encoding="utf-8")
        expected = compute_spine_hash(tmp_path)
        assert verify_spine_integrity(tmp_path, expected) is True

    def test_verify_returns_false_when_tampered(self, tmp_path: Path) -> None:
        (tmp_path / "mod.py").write_text("pass", encoding="utf-8")
        assert verify_spine_integrity(tmp_path, "badhash") is False


class TestAttestBoot:
    """Tests for attest_boot."""

    def _setup_project(self, tmp_path: Path) -> Path:
        """Create a minimal project structure for testing."""
        project_root = tmp_path / "project"
        project_root.mkdir()
        spine_dir = project_root / "aios" / "security"
        spine_dir.mkdir(parents=True)
        (spine_dir / "gateway.py").write_text("# gateway", encoding="utf-8")
        (spine_dir / "scope_lock.py").write_text("# scope_lock", encoding="utf-8")
        return project_root

    def test_first_boot_records_first_boot(self, tmp_path: Path) -> None:
        """First attestation with no prior log records 'first_boot'."""
        project_root = self._setup_project(tmp_path)

        result = attest_boot(project_root)

        assert result["integrity"] == "first_boot"
        assert result["previous_hash"] is None
        assert len(result["hash"]) == 64

        # Verify the JSONL file was created
        log_path = project_root / ".aios" / "audit" / "boot-attestation.jsonl"
        assert log_path.exists()
        entry = json.loads(log_path.read_text(encoding="utf-8").strip())
        assert entry["integrity"] == "first_boot"
        assert entry["files_hashed"] == 2

    def test_subsequent_boot_valid(self, tmp_path: Path) -> None:
        """Second attestation with unchanged files records 'valid'."""
        project_root = self._setup_project(tmp_path)

        # First boot
        attest_boot(project_root)

        # Second boot
        result = attest_boot(project_root)

        assert result["integrity"] == "valid"
        assert result["previous_hash"] is not None
        assert result["hash"] == result["previous_hash"]

    def test_detects_tampering(self, tmp_path: Path) -> None:
        """Attestation detects when a spine file has been modified."""
        project_root = self._setup_project(tmp_path)

        # First boot records the hash
        first_result = attest_boot(project_root)

        # Simulate tampering
        spine_dir = project_root / "aios" / "security"
        (spine_dir / "gateway.py").write_text("# TAMPERED", encoding="utf-8")

        # Second boot should detect tampering
        result = attest_boot(project_root)

        assert result["integrity"] == "TAMPERED"
        assert result["previous_hash"] == first_result["hash"]
        assert result["hash"] != result["previous_hash"]

    def test_log_accumulates_entries(self, tmp_path: Path) -> None:
        """Each attestation appends a new line to the JSONL log."""
        project_root = self._setup_project(tmp_path)

        attest_boot(project_root)
        attest_boot(project_root)
        attest_boot(project_root)

        log_path = project_root / ".aios" / "audit" / "boot-attestation.jsonl"
        lines = log_path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 3


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    spine = root / "aios" / "security"
    spine.mkdir(parents=True)
    (spine / "gateway.py").write_text("# gateway", encoding="utf-8")
    (spine / "scope_lock.py").write_text("# scope_lock", encoding="utf-8")
    return root


def _log(root: Path) -> Path:
    return root / ".aios" / "audit" / "boot-attestation.jsonl"


def _now(root: Path) -> str:
    return compute_spine_hash(root / "aios" / "security")


class TestStickyTamper:
    """The operator's decision of 2026-12-19: a tamper stays TAMPERED until he
    re-baselines. Before it, the second boot after a change read valid."""

    def test_tamper_stays_on_later_boots(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        trusted = attest_boot(root)["hash"]
        (root / "aios" / "security" / "gateway.py").write_text("# x", encoding="utf-8")

        assert attest_boot(root)["integrity"] == "TAMPERED"
        later = attest_boot(root)
        assert later["integrity"] == "TAMPERED"
        assert later["baseline_hash"] == trusted

    def test_putting_files_back_does_not_clear(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        gateway = root / "aios" / "security" / "gateway.py"
        gateway.write_text("# x", encoding="utf-8")
        attest_boot(root)
        gateway.write_text("# gateway", encoding="utf-8")

        assert attest_boot(root)["integrity"] == "TAMPERED"

    def test_rebaseline_clears_it(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        (root / "aios" / "security" / "gateway.py").write_text("# x", encoding="utf-8")
        attest_boot(root)

        entry = rebaseline(root, by="the operator (test)", expected_hash=_now(root))
        after = attest_boot(root)

        assert entry["integrity"] == "rebaselined"
        assert after["integrity"] == "valid"
        assert after["baseline_hash"] == entry["baseline_hash"] == after["hash"]

    def test_rebaseline_names_who(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        with pytest.raises(ValueError):
            rebaseline(root, by=" ", expected_hash=_now(root))

    def test_rebaseline_only_shown_hash(self, tmp_path: Path) -> None:
        """He approves the hash he was shown; a spine changed since is refused."""
        root = _project(tmp_path)
        attest_boot(root)
        shown = _now(root)
        (root / "aios" / "security" / "gateway.py").write_text("# x", encoding="utf-8")
        before = _log(root).read_text(encoding="utf-8")

        with pytest.raises(ValueError, match="changed after it was shown"):
            rebaseline(root, by="the operator (test)", expected_hash=shown)
        assert _log(root).read_text(encoding="utf-8") == before

    def test_rebaseline_after_torn_line(self, tmp_path: Path) -> None:
        """A torn last line must not swallow the re-baseline (review of #929)."""
        root = _project(tmp_path)
        attest_boot(root)
        with _log(root).open("ab") as fh:
            fh.write(b'{"ts": "2026')

        rebaseline(root, by="the operator (test)", expected_hash=_now(root))

        assert attest_boot(root)["integrity"] == "valid"

    def test_no_newline_not_glued(self, tmp_path: Path) -> None:
        """An honest log missing its last newline stays honest (review of #929)."""
        root = _project(tmp_path)
        attest_boot(root)
        text = _log(root).read_bytes().rstrip(b"\r\n")
        _log(root).write_bytes(text)

        assert attest_boot(root)["integrity"] == "valid"
        assert attest_boot(root)["integrity"] == "valid"

    def test_deep_nesting_is_tampered(self, tmp_path: Path) -> None:
        """A forged line of nested brackets fails closed (review of #929)."""
        root = _project(tmp_path)
        attest_boot(root)
        with _log(root).open("a", encoding="utf-8") as fh:
            fh.write("[" * 100_000 + "\n")

        assert attest_boot(root)["integrity"] == "TAMPERED"

    def test_blank_last_line_ignored(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        with _log(root).open("a", encoding="utf-8") as fh:
            fh.write("   \t\n")

        assert attest_boot(root)["integrity"] == "valid"

    def test_old_log_valid_start(self, tmp_path: Path) -> None:
        """A log written before the change: its last valid entry is trusted."""
        root = _project(tmp_path)
        now = compute_spine_hash(root / "aios" / "security")
        old = {"spine_hash": now, "previous_hash": now, "integrity": "valid"}
        _log(root).parent.mkdir(parents=True)
        _log(root).write_text(json.dumps(old) + "\n", encoding="utf-8")

        assert attest_boot(root)["integrity"] == "valid"

    def test_old_log_tamper_stays(self, tmp_path: Path) -> None:
        """A log whose last old entry is TAMPERED keeps the hash before it."""
        root = _project(tmp_path)
        now = compute_spine_hash(root / "aios" / "security")
        old = {"spine_hash": now, "previous_hash": "a" * 64, "integrity": "TAMPERED"}
        _log(root).parent.mkdir(parents=True)
        _log(root).write_text(json.dumps(old) + "\n", encoding="utf-8")

        result = attest_boot(root)
        assert result["integrity"] == "TAMPERED"
        assert result["baseline_hash"] == "a" * 64

    def test_unreadable_last_line(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        with _log(root).open("a", encoding="utf-8") as fh:
            fh.write("{not json\n")

        result = attest_boot(root)
        assert result["integrity"] == "TAMPERED"
        assert result["baseline_hash"] is None
        assert attest_boot(root)["integrity"] == "TAMPERED"

    def test_reads_last_of_long_log(self, tmp_path: Path) -> None:
        """Only the last line decides, however long the log is."""
        root = _project(tmp_path)
        first = attest_boot(root)
        filler = json.dumps({"spine_hash": "b" * 64, "integrity": "TAMPERED"})
        with _log(root).open("a", encoding="utf-8") as fh:
            fh.write((filler + "\n") * 2000)
            fh.write(json.dumps({**first, "spine_hash": first["hash"]}) + "\n")
            fh.write("\n")

        assert attest_boot(root)["integrity"] == "valid"


class TestRebaselineScript:
    """``scripts/rebaseline_boot.py``: his act at a terminal, never captured."""

    def _main(self):
        spec = importlib.util.spec_from_file_location(
            "rebaseline_boot",
            Path(__file__).resolve().parents[1] / "scripts" / "rebaseline_boot.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.main

    def _tampered(self, tmp_path: Path) -> Path:
        root = _project(tmp_path)
        attest_boot(root)
        (root / "aios" / "security" / "gateway.py").write_text("# x", encoding="utf-8")
        attest_boot(root)
        return root

    def test_refuses_captured_output(self, tmp_path) -> None:
        """Under pytest neither stdin nor stdout is a terminal: refused."""
        root = self._tampered(tmp_path)
        before = _log(root).read_text(encoding="utf-8")

        assert self._main()(root, ask=lambda _p: "approve") == 2
        assert _log(root).read_text(encoding="utf-8") == before

    def test_refuses_fed_input(self, tmp_path, monkeypatch) -> None:
        """A console stdout with a redirected stdin is refused (review of #929:
        Start-Process with a redirected stdin kept stdout a console)."""
        root = self._tampered(tmp_path)
        monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
        monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
        before = _log(root).read_text(encoding="utf-8")

        assert self._main()(root, ask=lambda _p: "approve") == 2
        assert _log(root).read_text(encoding="utf-8") == before

    def test_no_env_switch(self, tmp_path, monkeypatch) -> None:
        """The old test-only variable opens nothing."""
        root = self._tampered(tmp_path)
        monkeypatch.setenv("AIOS_REBASELINE_ALLOW_NONTTY", "1")

        assert self._main()(root, ask=lambda _p: "approve") == 2

    def test_abort_writes_nothing(self, tmp_path) -> None:
        root = self._tampered(tmp_path)
        before = _log(root).read_text(encoding="utf-8")

        assert self._main()(root, at_terminal=lambda: True, ask=lambda _p: "no") == 1
        assert _log(root).read_text(encoding="utf-8") == before

    def test_approve_rebaselines(self, tmp_path) -> None:
        root = self._tampered(tmp_path)

        main = self._main()
        assert main(root, at_terminal=lambda: True, ask=lambda _p: "approve") == 0
        assert attest_boot(root)["integrity"] == "valid"
        entry = json.loads(_log(root).read_text(encoding="utf-8").splitlines()[-2])
        assert entry["integrity"] == "rebaselined"
        assert entry["by"].startswith("the operator at a terminal (user ")

    def test_spine_changed_at_prompt(self, tmp_path) -> None:
        """What he approves is the hash shown, not what it became meanwhile."""
        root = self._tampered(tmp_path)
        gateway = root / "aios" / "security" / "gateway.py"

        def ask(_prompt: str) -> str:
            gateway.write_text("# changed while he read", encoding="utf-8")
            return "approve"

        assert self._main()(root, at_terminal=lambda: True, ask=ask) == 1
        assert attest_boot(root)["integrity"] == "TAMPERED"


class TestBaselineBegan:
    """How the log's last baseline came to be (2026-12-20 review): the health
    watch adopts a new baseline only when the operator's re-baseline set it."""

    def test_no_log(self, tmp_path: Path) -> None:
        assert baseline_began(_project(tmp_path)) is None

    def test_first_boot_run(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        attest_boot(root)
        assert baseline_began(root) == "first_boot"

    def test_rebaseline_set_it(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        (root / "aios" / "security" / "gateway.py").write_text("# x", encoding="utf-8")
        attest_boot(root)
        rebaseline(root, by="operator", expected_hash=_now(root))
        attest_boot(root)
        assert baseline_began(root) == "rebaselined"

    def test_rebaseline_same_hash_after_restart(self, tmp_path: Path) -> None:
        """A first_boot then his re-baseline at that same hash: his act wins."""
        root = _project(tmp_path)
        attest_boot(root)
        rebaseline(root, by="operator", expected_hash=_now(root))
        assert baseline_began(root) == "rebaselined"

    def test_deleted_log_starts_again(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        rebaseline(root, by="operator", expected_hash=_now(root))
        _log(root).unlink()
        attest_boot(root)
        attest_boot(root)
        assert baseline_began(root) == "first_boot"

    def test_torn_line_in_run(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        attest_boot(root)
        with _log(root).open("a", encoding="utf-8") as fh:
            fh.write("{torn\n")
        attest_boot(root)
        assert baseline_began(root) is None

    def test_run_too_long_to_show(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        for _ in range(40):
            attest_boot(root)
        assert baseline_began(root) == "first_boot"
        assert baseline_began(root, limit_bytes=1) is None
