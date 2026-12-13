"""The fence around GAGOS's gates (2026-12-07, the operator: "yes fence").

His standing envelope reaches GAGOS's own pipeline so that it can improve
itself. The files that enforce its gates stay out of every route by which
GAGOS changes code: a mission's slot, a self-goal, the self-critic's goals,
an agent's or a task's files, and its lint work. Pinned:

* every fenced file exists, so a rename cannot unfence it silently;
* an envelope over the pipeline's folders refuses each, and keeps the rest;
* the writers' editable list leaves each out;
* the code that holds the gates stays in a fenced file.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from aios.domain.capabilities.envelope import (
    GATE_FILES,
    EnvelopeError,
    EnvelopeTerms,
    forbidden,
    is_test_file,
)
from aios.maintenance.python_static import editable_python_files
from aios.operations import self_goals

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ["tools/gagos_daily_parts/", "aios/maintenance/daily_work_parts/"]
#: Files of the pipeline GAGOS may still improve: its prompts, its day.
OPEN = [
    "aios/maintenance/daily_work_parts/proposing.py",
    "tools/gagos_daily_parts/day.py",
    "tools/gagos_daily_parts/propose.py",
]


def _tracked() -> set[str]:
    return set(
        subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    )


def _status(folders) -> dict:
    terms = EnvelopeTerms.build(
        folders=folders, kinds=["code", "tests"], max_missions=2, hours=8
    )
    return {"live": True, "terms": terms.as_payload()}


def test_every_fenced_file_is_a_tracked_file() -> None:
    assert sorted(GATE_FILES - _tracked()) == []


@pytest.mark.parametrize("rel", sorted(GATE_FILES))
def test_a_gate_is_never_inside_an_envelope(rel) -> None:
    assert forbidden(rel) and forbidden(rel.upper())
    folder = rel.rsplit("/", 1)[0] + "/"
    if forbidden(folder):
        # 2026-12-13: a folder of the operator's law is never signed at all;
        # the file is still refused inside the top folder that holds it.
        with pytest.raises(EnvelopeError):
            EnvelopeTerms.build(
                folders=[folder], kinds=["code"], max_missions=2, hours=8
            )
        folder = rel.split("/", 1)[0] + "/"
    terms = EnvelopeTerms.build(
        folders=[*PIPELINE, folder], kinds=["code"], max_missions=2, hours=8
    )
    assert terms.refusal([rel], "code") == f"never inside an envelope: {rel}"
    status = _status([*PIPELINE, folder])
    assert not self_goals.within(
        status, rel, terms_from=EnvelopeTerms.from_payload, is_test=is_test_file
    )


def test_the_rest_of_the_pipeline_stays_open() -> None:
    terms = EnvelopeTerms.build(
        folders=PIPELINE, kinds=["code"], max_missions=2, hours=8
    )
    for rel in OPEN:
        assert terms.refusal([rel], "code") is None, rel
    # A folder that holds a gate can still be signed: the fence is per file.
    assert not forbidden("tools/gagos_daily_parts/")


def test_no_writer_may_change_a_gate() -> None:
    editable = set(editable_python_files(ROOT))
    assert editable.isdisjoint(GATE_FILES)
    assert set(OPEN) <= editable


@pytest.mark.parametrize(
    ("rel", "holds"),
    [
        # An agent's files must be editable: the fence for agents.
        ("tools/gagos_daily_parts/missions.py", "def _agent_refusal("),
        # A task's new file only joins an editable neighbour.
        ("tools/gagos_daily_parts/task_jobs.py", "def creatable("),
        ("tools/gagos_daily_parts/agents.py", "def agent_admitted("),
        ("aios/core/plan_cli.py", "CLAUDE_AGENT: tuple[str, ...] = ("),
        ("aios/operations/self_critic.py", "def aims_at_law("),
        ("aios/maintenance/sandbox_tests.py", "def run_change_tests("),
        ("aios/maintenance/python_static.py", "def editable_python_files("),
        # A goal the clerk escalated becomes a mission only on the operator's
        # word (2026-12-08): the one check, the hour that reads it, his record.
        ("aios/operations/council_origination.py", "def admitted("),
        ("tools/gagos_daily_parts/goals.py", "council_origination.admitted("),
        ("aios/maintenance/daily_work_parts/ledger.py", "operator_lets ("),
    ],
)
def test_the_code_that_holds_a_gate_stays_behind_the_fence(rel, holds) -> None:
    assert rel in GATE_FILES
    assert holds in (ROOT / rel).read_text(encoding="utf-8")
