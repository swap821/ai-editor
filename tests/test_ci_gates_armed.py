"""The gates that exist, and whether they actually gate anything.

Three findings from the 2026-09-07 audit, each pinned so it cannot silently
come back:

* a reproducibility job that never ran,
* cloud sovereignty with no CI coverage at all,
* a spine hash that depended on how the repo was checked out.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def _ci() -> dict:
    with (REPO_ROOT / ".github" / "workflows" / "ci.yml").open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


#: The jobs master requires that stand for other jobs (branch protection:
#: backend, frontend, format-gate). ``format-gate`` does its own work.
STANDING_FOR = {"backend": "backend-tests", "frontend": "frontend-tests"}


@pytest.mark.parametrize("gate", STANDING_FOR)
def test_a_required_gate_runs_when_the_tests_failed(gate) -> None:
    """Without ``always()`` it is skipped then, and GitHub counts a skipped
    required check as passed: #941 was merged with its backend tests failing on
    all three systems (2026-12-20)."""
    job = _ci()["jobs"][gate]
    assert job["needs"] == STANDING_FOR[gate]
    assert job.get("if") == "always()"


@pytest.mark.skipif(os.name == "nt", reason="runs the gate's own bash script")
@pytest.mark.parametrize(
    ("linux", "windows", "passes"),
    [
        ("success", "success", True),
        ("failure", "success", False),
        ("success", "failure", False),
        ("success", "cancelled", False),
        ("skipped", "skipped", False),
        ("success", "", False),
    ],
)
def test_the_backend_gate_asks_linux_and_windows(
    tmp_path, linux, windows, passes
) -> None:
    """GitHub's answer is a stand-in; the script is the workflow's own."""
    for name, body in {
        "gh": f'case "$*" in *ubuntu*) echo "{linux}";; *windows*) echo "{windows}";;'
        " *) exit 9;; esac",
        "sleep": ":",
    }.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (tmp_path / name).chmod(0o755)
    (step,) = _ci()["jobs"]["backend"]["steps"]
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={**env, "JOBS": "jobs"},
        capture_output=True,
        text=True,
    )
    assert (done.returncode == 0) is passes, done.stdout + done.stderr


@pytest.mark.skipif(os.name == "nt", reason="runs the gate's own bash script")
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
def test_the_frontend_gate_repeats_the_result(result) -> None:
    (step,) = _ci()["jobs"]["frontend"]["steps"]
    assert step["env"] == {"RESULT": "${{ needs.frontend-tests.result }}"}
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]], env={**os.environ, "RESULT": result}
    )
    assert (done.returncode == 0) is (result == "success")


def test_the_reproducibility_gate_is_armed() -> None:
    """`golden-cohort-local` exists to fix "nobody else can re-run them".

    It was `workflow_dispatch` only, so it never ran on a PR or a push and
    fixed nothing. A reproducibility gate nobody triggers is a claim, not a
    gate.
    """
    job = _ci()["jobs"]["golden-cohort-local"]

    assert "if" not in job, (
        "golden-cohort-local is conditional again; if it only runs on demand it "
        "cannot answer the single-machine objection it was written for"
    )


def test_the_cloud_job_cannot_go_green_without_testing_anything() -> None:
    """A job that passes while exercising nothing is worse than no job.

    It looks like coverage. Every real step must be gated on credentials
    actually being present, so an unconfigured run reports its own absence
    rather than a tick.
    """
    steps = _ci()["jobs"]["cloud-contract"]["steps"]

    real = [s for s in steps if "pytest" in str(s.get("run", ""))]
    assert real, "the cloud job no longer runs anything even when configured"
    for step in real:
        assert "configured == 'true'" in str(step.get("if", "")), (
            f"step {step.get('name')!r} would run without credentials, so the "
            "job could go green having contacted no provider"
        )

    reporter = [s for s in steps if "SKIPPED" in str(s.get("run", ""))]
    assert reporter, "nothing announces the absence of cloud coverage"


def test_the_spine_is_pinned_to_lf() -> None:
    """Otherwise the spine hash describes a working tree, not the code."""
    attrs = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")

    assert "aios/security/*.py text eol=lf" in attrs


def test_the_spine_hash_is_the_same_from_any_checkout() -> None:
    """THE BAR. Same commit -> same hash, on every machine.

    Measured before the pin: this Windows tree gave 52e393d0..., a pure-CRLF
    checkout gave c5ff3913..., and the committed bytes gave c980c996... --
    three values for one commit, so the number could not be compared or
    published.

    Compares the WORKING TREE against the bytes git actually stores, which is
    what another machine would check out.
    """
    import hashlib

    from aios.boot_attestation import compute_spine_hash

    files = sorted(
        subprocess.run(
            ["git", "ls-files", "aios/security/*.py"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        ).stdout.split(),
        key=lambda p: p.split("/")[-1],
    )
    if not files:
        import pytest

        pytest.skip("not a git checkout")

    digests = [
        hashlib.sha256(
            subprocess.run(
                ["git", "show", f"HEAD:{f}"], cwd=REPO_ROOT, capture_output=True
            ).stdout
        ).hexdigest()
        for f in files
    ]
    committed = hashlib.sha256("".join(digests).encode("utf-8")).hexdigest()
    working = compute_spine_hash(REPO_ROOT / "aios" / "security")

    assert working == committed, (
        "the working tree hashes differently from the committed bytes, so the "
        "spine hash still depends on how the repo was checked out"
    )


def test_the_pin_changed_no_frozen_content() -> None:
    """Line endings only. `aios/security/*` is frozen core (SS VIII)."""
    diff = subprocess.run(
        ["git", "diff", "HEAD", "--stat", "--", "aios/security/"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()

    assert diff == "", f"the frozen spine has uncommitted changes:\n{diff}"


def test_the_built_face_is_checked_for_chunk_cycles() -> None:
    """2026-11-15: the build passed while two of its chunks imported each other,
    and the built face had no 3D body; nothing read what the build produced.
    CI must run the cycle check after the production build, in the same job."""
    steps = _ci()["jobs"]["frontend-tests"]["steps"]
    runs = [str(step.get("run", "")) for step in steps]
    build = next(i for i, run in enumerate(runs) if run.strip() == "npm run build")
    check = next(
        i for i, run in enumerate(runs) if "tools/check-chunk-cycles.mjs" in run
    )
    assert check > build


def test_the_lab_sync_tool_is_tested_in_ci() -> None:
    """2026-11-29: a port pushed a stale lab file over a change GAGOS had
    delivered to the product. The lab is gitignored, so CI cannot check it; the
    tool's own tests (temporary labs) pin that such a file is pulled instead."""
    steps = _ci()["jobs"]["frontend-tests"]["steps"]
    assert any(
        str(step.get("run", "")).strip() == "npm run test:port" for step in steps
    )


def test_the_palette_canon_is_checked_in_ci() -> None:
    """2026-11-29: the operator's palette is the one sacred canon of the face,
    and tools/check_css_canon.py ran only by hand. CI runs it."""
    steps = _ci()["jobs"]["frontend-tests"]["steps"]
    assert any("tools/check_css_canon.py" in str(step.get("run", "")) for step in steps)


def test_no_job_that_runs_a_pull_requests_code_may_change_the_checks() -> None:
    """``actions: write`` let the code of a pull request cancel other runs, and
    nothing in that job needed it (audit F0019)."""
    assert "write" not in str(_ci().get("permissions"))
    for name, job in _ci()["jobs"].items():
        assert (job.get("permissions") or {}).get("actions") != "write", name


def test_only_macos_may_fail_without_turning_the_run_red() -> None:
    """GAGOS runs on Windows and in a Linux sandbox, and nowhere on macOS."""
    tests = _ci()["jobs"]["backend-tests"]
    assert tests["continue-on-error"] == "${{ matrix.os == 'macos-latest' }}"
