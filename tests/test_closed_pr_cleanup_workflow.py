"""A closed PR's unfinished runs are cancelled, and nothing else is (2026-12-13).

After five merges in five minutes, master's CI and GAGOS's next PR sat queued
for an hour behind CI for branches already merged. The workflow that cancels
those runs holds a token that can cancel runs, so what it may touch is pinned
here: only the closed PR's own branch, never the default branch, never a
fork's, never its own run, and the branch name never pasted into the script.
"""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW = (
    Path(__file__).resolve().parents[1] / ".github/workflows/closed-pr-cleanup.yml"
)


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # YAML 1.1 reads a bare `on:` key as True.
    return workflow.get("on", workflow.get(True))


def test_it_runs_only_when_a_pr_closes() -> None:
    assert _triggers(_load()) == {"pull_request": {"types": ["closed"]}}


def test_its_token_can_cancel_runs_and_nothing_else() -> None:
    workflow = _load()
    assert workflow["permissions"] == {"actions": "write"}
    for job in workflow["jobs"].values():
        assert "permissions" not in job


def test_it_never_touches_the_default_branch_or_a_forks_branch() -> None:
    [job] = _load()["jobs"].values()
    guard = " ".join(job["if"].split())
    assert "github.event.pull_request.head.repo.full_name == github.repository" in guard
    assert (
        "github.event.pull_request.head.ref != github.event.repository.default_branch"
        in guard
    )
    assert " && " in guard and "||" not in guard


def test_the_branch_name_is_never_pasted_into_the_script() -> None:
    """A branch name is text someone chose; in `run:` it would be code."""
    [job] = _load()["jobs"].values()
    [step] = job["steps"]
    assert "${{" not in step["run"]
    assert step["env"]["BRANCH"] == "${{ github.event.pull_request.head.ref }}"
    assert '--branch "$BRANCH"' in step["run"]


def test_it_skips_its_own_run_and_is_bounded() -> None:
    [job] = _load()["jobs"].values()
    [step] = job["steps"]
    assert step["env"]["SELF"] == "${{ github.run_id }}"
    assert 'if [ "$id" = "$SELF" ]; then continue; fi' in step["run"]
    assert job["timeout-minutes"] <= 10


def test_it_cancels_every_unfinished_status() -> None:
    [job] = _load()["jobs"].values()
    [step] = job["steps"]
    for status in ("queued", "in_progress", "waiting", "pending", "requested"):
        assert status in step["run"]
    assert 'gh run cancel "$id"' in step["run"]
