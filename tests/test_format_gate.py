"""The repo-wide formatting gate, and the two things it is allowed to skip.

The gate this replaced was a hand-maintained list of ~22 paths in ci.yml, and
that is precisely how release-authority went red: six files drifted out of
compliance and only one of them was on the list. Coverage depended on whoever
added a file remembering to add it twice.

A repo-wide check has no list to fall behind. But it needs exclusions, and an
exclusion list is the same hazard in a smaller box -- so these tests assert that
the exclusions are exactly the two deliberately-frozen sets and nothing else.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The only paths the formatter may skip, and why each is frozen or excluded.
#:
#: aios/security/*.py     boot_attestation.compute_spine_hash hashes these
#:                        bytes; reformatting one breaks
#:                        verify_spine_integrity (and AGENTS.md SS VIII).
#: tests/golden/fixture   SelfAnalysisAgent flags long functions by LINE COUNT,
#:                        so reformatting moved the fixture across the
#:                        threshold and changed the analyzer's diagnosis.
#: training_ground, lab   The RUNTIME SANDBOX scope roots (config.SCOPE_ROOTS).
#:                        The agent writes files here while it works, so gating
#:                        CI on their formatting would fail the build on what a
#:                        curriculum run happened to produce.
_ALLOWED_FORMAT_EXCLUSIONS = {
    "aios/security/*.py",
    "tests/golden/fixture/**/*.py",
    "training_ground/**/*.py",
    "lab/**/*.py",
}


def _ruff_version_matches_pin() -> tuple[bool, str, str]:
    """(matches, local, pinned) for the ruff this process would actually run.

    A formatter's verdict is only about this repository when it is the SAME
    formatter the gate pins. Ruff's formatting output legitimately changes
    between releases, so a different version disagreeing is a fact about the
    version, not about the code.

    Measured 2026-09-21: the repository `.venv` carried ruff 0.9.10 while CI
    pins 0.15.22, and 0.9.10 reported `tests/test_conversation_pipeline.py`
    would be reformatted on a file 0.15.22 calls clean. A second agent lost an
    investigation to that before the cause was found, and the failure said
    nothing about versions.
    """
    pinned_match = re.search(r'^  RUFF_VERSION: "([^"]+)"$', _ci_text(), re.M)
    pinned = pinned_match.group(1) if pinned_match else ""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "--version"], capture_output=True, text=True
    )
    local = (result.stdout or "").split()[-1] if result.stdout.strip() else ""
    return (bool(pinned) and local == pinned), local, pinned


def _ruff_available() -> bool:
    """Is ruff importable in THIS environment?

    It is a dev tool, not a runtime dependency, so `backend-tests` installs
    `requirements.txt` and does not get it. Adding it there to satisfy a test
    would put a linter in every production install, which is the wrong trade.

    Skipping costs nothing: the `format-gate` job runs
    `ruff format --check .` against the whole repo for real, and that job is
    the gate. These tests exist so a developer WITH ruff finds a problem before
    pushing, not to be the authoritative check.
    """
    return importlib.util.find_spec("ruff") is not None


requires_ruff = pytest.mark.skipif(
    not _ruff_available(), reason="ruff is a dev tool and is absent from backend-tests"
)


def _format_exclusions() -> set[str]:
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        config = tomllib.load(fh)
    return set(config["tool"]["ruff"]["format"]["exclude"])


def test_the_formatter_skips_exactly_the_two_frozen_sets() -> None:
    """An exclusion list is a place to hide a regression. Pin it.

    Adding a third entry is the cheap way to make a formatting failure go away,
    and it would look like configuration rather than like the suppression it is.
    """
    assert _format_exclusions() == _ALLOWED_FORMAT_EXCLUSIONS


def test_the_exclusions_are_format_only_not_lint_wide() -> None:
    """`formatter.exclude` is not `linter.exclude`, and that is load-bearing.

    Moving these patterns to a top-level `exclude` would stop ruff linting the
    most security-critical code in the repo, and every check would still pass --
    silently, because there would be nothing left to report.

    Pure config, so this runs even where ruff itself is absent.
    """
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        ruff = tomllib.load(fh)["tool"]["ruff"]

    assert "exclude" not in ruff, (
        "a top-level ruff `exclude` would drop LINT coverage, not just formatting"
    )
    assert "extend-exclude" not in ruff
    assert set(ruff["format"]["exclude"]) == _ALLOWED_FORMAT_EXCLUSIONS


@requires_ruff
def test_the_spine_is_still_linted() -> None:
    """The claim above, checked against ruff rather than inferred from config."""
    listed = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "aios/security/", "--show-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    ).stdout
    checked = {Path(line).name for line in listed.splitlines() if line.strip()}

    for spine in (
        "gateway.py",
        "scope_lock.py",
        "audit_logger.py",
        "secret_scanner.py",
    ):
        assert spine in checked, f"ruff check no longer lints {spine}"


@requires_ruff
def test_the_repo_is_format_clean() -> None:
    """What the gate asserts, asserted locally so it fails before CI does.

    Any file the working tree flags is re-checked against its COMMITTED bytes.
    On Windows `core.autocrlf` rewrites line endings on checkout, and a file
    can end up `w/mixed` while the index is clean `lf` -- measured on
    tests/test_local_workforce_service_provenance.py, which ruff reported
    locally and passed in CI. That is a false failure about a file the
    developer never touched, and it is exactly the kind of confusing gate
    result that teaches people to ignore gates.

    CI checks out the committed bytes, so this asks the same question. The
    re-check only runs on failures, so the ordinary path costs nothing.
    """
    matches, local, pinned = _ruff_version_matches_pin()
    if not matches:
        # Same policy the sibling version test already states: a contributor on
        # another ruff is not a broken repo, and a format verdict from a
        # different formatter does not predict the gate's. Skipping SAYS that;
        # failing would blame the repository for the toolchain.
        pytest.skip(
            f"local ruff {local or 'unknown'} != gate pin {pinned or 'unknown'}; "
            "a format verdict from a different formatter version is not a "
            "verdict on this repo. Align with `pip install ruff=="
            + (pinned or "")
            + "`"
        )

    result = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", "."],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return

    flagged = [
        line.split(": ", 1)[1].strip().replace("\\", "/")
        for line in result.stdout.splitlines()
        if line.startswith("Would reformat: ")
    ]
    assert flagged, result.stdout

    genuinely_dirty = []
    for rel in flagged:
        blob = subprocess.run(
            ["git", "show", f"HEAD:{rel}"], cwd=REPO_ROOT, capture_output=True
        )
        if blob.returncode != 0:
            genuinely_dirty.append(f"{rel} (untracked)")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / Path(rel).name
            probe.write_bytes(blob.stdout)
            committed = subprocess.run(
                [sys.executable, "-m", "ruff", "format", "--check", str(probe)],
                capture_output=True,
                text=True,
            )
        if committed.returncode != 0:
            genuinely_dirty.append(rel)

    assert not genuinely_dirty, (
        "these files are unformatted in the repository, not just locally: "
        f"{genuinely_dirty}"
    )


@requires_ruff
def test_the_gate_actually_fails_on_a_misformatted_file(tmp_path) -> None:
    """A gate that has never failed is indistinguishable from one that cannot.

    Run against a throwaway file rather than dirtying the repo -- the point is
    to prove the checker reports, not to prove ruff works.
    """
    bad = tmp_path / "bad.py"
    bad.write_text("def f( a,b ):\n  return   a+b\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", str(bad)],
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0, "the format check passed a misformatted file"


# --------------------------------------------------------------------------- #
# The pin
# --------------------------------------------------------------------------- #


def test_the_python_sandbox_has_ruff_at_cis_pin() -> None:
    """GAGOS judges its own Python with ruff, and so do the tests a change to
    its pipeline runs in the sandbox. Without ruff in the image (until
    2026-12-08) 32 of them failed there with or without the change, so no
    mission on GAGOS's own Python could be verified STRONG."""
    recipe = (REPO_ROOT / "Dockerfile.verify").read_text(encoding="utf-8")
    pinned = re.search(r'^  RUFF_VERSION: "([^"]+)"$', _ci_text(), re.M)
    assert pinned
    assert f"ARG RUFF_VERSION={pinned.group(1)}\n" in recipe.replace("\r\n", "\n")
    assert 'pip install --no-cache-dir "ruff==${RUFF_VERSION}"' in recipe


def _ci_text() -> str:
    return (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def test_ruff_is_pinned_once_for_the_whole_workflow() -> None:
    """Two pins disagreed, and the disagreement was invisible until now.

    release-authority pinned 0.9.10 while the repo was swept with 0.15.22. The
    two format a long lambda parameter list differently and each undoes the
    other, so NO single byte-state satisfies both. That stayed hidden while the
    gate checked only ~22 files; widening it repo-wide surfaced it immediately
    (tests/test_conversation_pipeline.py).

    One pin, referenced everywhere, is the only arrangement where "the repo is
    formatted correctly" is a well-defined claim.
    """
    text = _ci_text()

    literal_pins = re.findall(r"ruff==(?!\$\{\{)[0-9]", text)
    assert not literal_pins, (
        "a literal ruff== pin reappeared; use ${{ env.RUFF_VERSION }} so the "
        "workflow cannot disagree with itself"
    )
    assert re.search(r'^  RUFF_VERSION: "[0-9]+\.[0-9]+\.[0-9]+"$', text, re.M)


@requires_ruff
def test_the_pinned_version_is_the_one_running_here() -> None:
    """Local ruff and the gate's ruff must agree, or 'clean' means two things.

    Skipped rather than failed when they differ: a contributor on another ruff
    is not a broken repo, but they cannot trust a local pass either, and this
    says so out loud instead of letting them find out in CI.
    """
    pinned = re.search(r'^  RUFF_VERSION: "([^"]+)"$', _ci_text(), re.M).group(1)
    local = subprocess.run(
        [sys.executable, "-m", "ruff", "--version"], capture_output=True, text=True
    ).stdout.split()[-1]

    if local != pinned:
        pytest.skip(
            f"local ruff {local} != gate pin {pinned}; a local format pass does "
            "not predict the gate's verdict"
        )
    assert local == pinned
