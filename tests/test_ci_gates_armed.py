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
STANDING_FOR = {
    "backend": {
        "BACKEND_TESTS": "backend-tests",
        "BACKEND_COVERAGE": "backend-coverage",
    },
    "frontend": {"RESULT": "frontend-tests"},
}


@pytest.mark.parametrize("gate", STANDING_FOR)
def test_a_required_gate_runs_when_the_tests_failed(gate) -> None:
    """Without ``always()`` it is skipped then, and GitHub counts a skipped
    required check as passed: #941 was merged with its backend tests failing on
    all three systems (2026-12-20)."""
    job = _ci()["jobs"][gate]
    needs = job["needs"] if isinstance(job["needs"], list) else [job["needs"]]
    assert needs == list(STANDING_FOR[gate].values())
    assert job.get("if") == "always()"


@pytest.mark.skipif(os.name == "nt", reason="runs the gate's own bash script")
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
@pytest.mark.parametrize(
    ("gate", "asked"),
    [(gate, name) for gate in STANDING_FOR for name in STANDING_FOR[gate]],
)
def test_a_required_gate_repeats_every_result(gate, asked, result) -> None:
    """A matrix has one result: "success" only when each of its jobs passed."""
    (step,) = _ci()["jobs"][gate]["steps"]
    assert step["env"] == {
        name: "${{ needs.%s.result }}" % job for name, job in STANDING_FOR[gate].items()
    }
    told = {**dict.fromkeys(STANDING_FOR[gate], "success"), asked: result}
    done = subprocess.run(["bash", "-e", "-c", step["run"]], env={**os.environ, **told})
    assert (done.returncode == 0) is (result == "success")


def test_the_parts_of_the_suite_are_all_of_it_once() -> None:
    """A file in no part would be a test nobody runs any more, and nothing would say so."""
    from scripts.suite_part import files_of

    tests = _ci()["jobs"]["backend-tests"]
    parts = tests["strategy"]["matrix"]["part"]
    ran = [f for part in parts for f in files_of(part, len(parts))]
    here = {
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "tests").rglob("*.py")
        if path.name.startswith("test_") or path.name.endswith("_test.py")
    }
    assert len(ran) == len(set(ran)) and set(ran) == here
    (run,) = [s["run"] for s in tests["steps"] if "suite_part.py" in str(s.get("run"))]
    assert f"suite_part.py ${{{{ matrix.part }}}}/{len(parts)} " in run
    with pytest.raises(ValueError, match="no part 5 of 4"):
        files_of(5, 4)


def test_the_floor_of_coverage_holds_for_the_parts_together() -> None:
    job = _ci()["jobs"]["backend-coverage"]
    tests = _ci()["jobs"]["backend-tests"]["strategy"]["matrix"]
    assert job["needs"] == "backend-tests" and "if" not in job
    assert job["strategy"]["matrix"]["os"] == tests["os"]
    (run,) = [s["run"] for s in job["steps"] if "coverage combine" in str(s.get("run"))]
    assert "coverage report -i " in run and "--fail-under=85" in run
    assert f'wc -l)" = {len(tests["part"])}' in run, (
        "a part that is missing is not enough"
    )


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
            check=True,
        ).stdout.split(),
        key=lambda p: p.split("/")[-1],
    )
    assert files, "no tracked spine files found"

    digests = [
        hashlib.sha256(
            subprocess.run(
                ["git", "show", f"HEAD:{f}"],
                cwd=REPO_ROOT,
                capture_output=True,
                check=True,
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
    subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", "aios/security/"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    )
    diff = subprocess.run(
        ["git", "diff", "HEAD", "--stat", "--", "aios/security/"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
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


def test_macos_runs_apart_and_nothing_waits_for_it() -> None:
    """GAGOS runs on Windows and in a Linux sandbox, and nowhere on macOS. In the
    matrix a Mac that GitHub did not have turned the run red and skipped
    release-authority, continue-on-error or not (2026-12-23)."""
    tests = _ci()["jobs"]["backend-tests"]
    assert tests["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest"]
    assert "continue-on-error" not in tests
    assert "macos-latest" not in str(_ci()["jobs"])

    path = REPO_ROOT / ".github" / "workflows" / "macos.yml"
    macos = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML reads the key `on` as True.
    assert set(macos[True]) == {"workflow_dispatch", "schedule"}, "no push, no PR"
    (job,) = macos["jobs"].values()
    assert job["runs-on"] == "macos-latest"


@pytest.mark.parametrize("git_command", ["diff", "ls-files", "show"])
def test_spine_checks_reject_failed_git(monkeypatch, git_command) -> None:
    def run(args, *, check=False, **kwargs):
        code = 128 if args[1] == git_command else 0
        output = (
            "aios/security/gateway.py" if args[1] == "ls-files" and not code else ""
        )
        result = subprocess.CompletedProcess(
            args, code, output if kwargs.get("text") else output.encode(), "git failed"
        )
        if check:
            result.check_returncode()
        return result

    monkeypatch.setattr(subprocess, "run", run)
    check_spine = (
        test_the_pin_changed_no_frozen_content
        if git_command == "diff"
        else test_the_spine_hash_is_the_same_from_any_checkout
    )
    with pytest.raises(subprocess.CalledProcessError, match="128"):
        check_spine()


def test_spine_hash_check_rejects_an_untracked_spine(monkeypatch) -> None:
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, "", "")
    )
    with pytest.raises(AssertionError, match="tracked"):
        test_the_spine_hash_is_the_same_from_any_checkout()


def test_pin_check_rejects_an_untracked_spine(monkeypatch) -> None:
    def run(args, *, check=False, **kwargs):
        code = 1 if args[1] == "ls-files" else 0
        result = subprocess.CompletedProcess(args, code, "", "pathspec did not match")
        if check:
            result.check_returncode()
        return result

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError, match="1"):
        test_the_pin_changed_no_frozen_content()
