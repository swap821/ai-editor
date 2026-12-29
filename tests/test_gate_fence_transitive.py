"""The fence, followed through every import (2026-12-13).

The fence of 2026-12-07 named the files that enforce GAGOS's gates. It did not
follow what those files import, nor the names they read through the two
switchboards (``tools/gagos_daily.py``, ``aios/maintenance/daily_work.py``).
Measured on 2026-12-13, the 17 gate files reached 390 modules, 265 of them
files GAGOS's writers could change. Among them were the code that applied the
reviewers' rule, the unattended checks of a task's change, the envelope
authority every mission is admitted by, and the operator's egress law and
runtime profile. Each is now fenced
(:data:`aios.domain.capabilities.envelope.GATE_FILES`, ``GATE_SUPPORT``,
``AUTHORITY_PREFIXES``).

Pinned here, so that a new import cannot reopen it quietly:

* every module a fenced file imports is fenced too, or named below with the
  reason it decides no gate;
* every name a fenced file takes from another module, directly or through a
  switchboard, is defined behind the fence, or named below with its reason;
* every package above a fenced file is fenced, since Python runs it first;
* delivery refuses a change to a fenced file, whatever route let it through.

What this cannot pin: code GAGOS may change still runs in the same process as
the gates, and Python lets it rebind anything at run time. The fence keeps
GAGOS from changing what judges it; such a change elsewhere is a change the
reviewers and the operator see in full.
"""

from __future__ import annotations

import ast
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

from aios.domain.capabilities.envelope import (
    AUTHORITY_PREFIXES,
    FENCED_PACKAGE_INITS,
    GATE_FILES,
    GATE_SUPPORT,
    forbidden,
)
from aios.maintenance.python_static import editable_python_files
from tools import gagos_daily as tool

ROOT = Path(__file__).resolve().parents[1]

PROVED = (
    "exercised by a fenced proof, which says whether it still holds; it "
    "decides no gate itself"
)
ADVICE = (
    "advice or context a mission or goal is given; what it may change and "
    "whether it passes stay with the envelope, the sandbox and both reviewers"
)
SHAPE = "a data shape, an interface or a package's names: it decides nothing"
PLUMBING = "plumbing (events, storage, logging, scheduling): it decides no gate"
LEARNING = (
    "what GAGOS learns and remembers; a skill becomes active only by the "
    "operator's signed act"
)
OPEN_PART = (
    "a part of GAGOS's own pipeline it may improve: its prompts, its day, its "
    "learning and its report"
)

#: Modules GAGOS may change that a fenced file imports, each with the reason
#: it decides no gate. A new entry is a decision, made in review.
NOT_GATES: dict[str, str] = {
    "aios/agents/swarm.py": ADVICE,
    "aios/agents/swarm_patterns.py": ADVICE,
    "aios/api/http_refusals.py": "the shape of a refusal's response, not whether to refuse",
    "aios/application/evidence/verifier_registry.py": PROVED,
    "aios/application/observability/aliveness.py": "readings shown in a pull request's body",
    "aios/application/observability/brief.py": ADVICE,
    "aios/application/turns/turn_context.py": PROVED,
    "aios/application/workers/scheduler.py": PLUMBING,
    "aios/application/workers/strategies/legacy.py": PLUMBING,
    "aios/domain/evidence/contracts.py": SHAPE,
    "aios/domain/executor/protocol.py": SHAPE,
    "aios/domain/memory/contracts.py": SHAPE,
    "aios/domain/workspaces/contracts.py": SHAPE,
    "aios/infrastructure/memory/authority_store.py": LEARNING,
    "aios/core/benchmark_rates.py": (
        "how the router ranks models it may already use; the policy the egress "
        "law gives the (fenced) router bounds which"
    ),
    "aios/core/events.py": PLUMBING,
    "aios/core/model_selector.py": (
        "which local model suits a task; local models never leave the machine"
    ),
    "aios/council/council_memory.py": ADVICE,
    "aios/council/ganglia.py": ADVICE,
    "aios/council/participation.py": ADVICE,
    "aios/council/queens/project_understanding.py": ADVICE,
    "aios/council/queens/reflection.py": ADVICE,
    "aios/council/queens/routing.py": ADVICE,
    "aios/council/queens/testing.py": ADVICE,
    "aios/council/reasoning.py": ADVICE,
    "aios/domain/evidence/__init__.py": SHAPE,
    "aios/domain/executor/__init__.py": PROVED,
    "aios/domain/intelligence/contracts.py": SHAPE,
    "aios/domain/intelligence/repository.py": SHAPE,
    "aios/domain/learning/applicability.py": PROVED,
    "aios/domain/learning/contracts.py": PROVED,
    "aios/domain/learning/reuse_orchestrator.py": PROVED,
    "aios/domain/learning/trajectory_gate.py": PROVED,
    "aios/domain/local_workforce/goal_jobs.py": (
        "the clerk's questions and the shape of its brief; the brief is checked "
        "again where a goal becomes a mission, and is advice"
    ),
    "aios/domain/local_workforce/runtime.py": PROVED,
    "aios/domain/local_workforce/skill_selection.py": PROVED,
    "aios/domain/maintenance/contracts.py": PROVED,
    "aios/domain/maintenance/lifecycle.py": PROVED,
    "aios/domain/maintenance/mission_bridge.py": PROVED,
    "aios/domain/maintenance/repository.py": PROVED,
    "aios/domain/maintenance/scan_contracts.py": PROVED,
    "aios/domain/maintenance/service.py": PROVED,
    "aios/domain/memory/__init__.py": PROVED,
    "aios/domain/missions/mission_repository.py": SHAPE,
    "aios/domain/workers/worker_contract.py": SHAPE,
    "aios/domain/workspaces/__init__.py": SHAPE,
    "aios/infrastructure/memory/__init__.py": PROVED,
    "aios/infrastructure/storage/migrations/__init__.py": PLUMBING,
    "aios/logging_config.py": PLUMBING,
    "aios/maintenance/daily_work_parts/proposing.py": (
        "the writers' prompts, the operator's direction, and the masking of a "
        "prompt; masking fails closed: the whole prompt is checked by the "
        "(fenced) privacy filter and secret policy before it is sent"
    ),
    "aios/maintenance/dead_imports.py": (
        "which imports are dead; a removal still passes the smoke check, the "
        "sandbox and both reviewers"
    ),
    "aios/maintenance/ecosystem_scanner.py": ADVICE,
    "aios/maintenance/frontend_imports.py": (
        "which frontend files exist and import what; the editable list's "
        "rules are in the fenced frontend_static"
    ),
    "aios/maintenance/vulture_sanitation.py": ADVICE,
    "aios/memory/db.py": PLUMBING,
    "aios/operations/mission_learning.py": LEARNING,
    "aios/operations/self_goals.py": (
        "which gaps become GAGOS's own goals; each goal is still admitted by the "
        "(fenced) envelope authority before it runs"
    ),
    "aios/operations/self_model.py": ADVICE,
    "aios/operations/self_understanding.py": ADVICE,
    "aios/runtime/castes.py": SHAPE,
    "aios/runtime/concurrency.py": PLUMBING,
    "aios/runtime/king_report.py": "a mission's report, not its verdict",
    "aios/runtime/resource_ecology.py": PLUMBING,
    "tools/gagos_daily_parts/day.py": OPEN_PART,
    "tools/gagos_daily_parts/diary.py": "keeps the morning diary; it decides no gate",
    "tools/health_watch.py": "rings the operator's bell when a job of theirs is over",
    "tools/gagos_daily_parts/learning.py": OPEN_PART,
    "tools/gagos_daily_parts/propose.py": OPEN_PART,
    "tools/gagos_daily_parts/report.py": OPEN_PART,
}

#: GAGOS's own pipeline, where a gate file and a file GAGOS improves sit side
#: by side: there each NAME a gate takes from an open file is named, since that
#: is where the envelope authority was found in an open file (2026-12-13).
PIPELINE = ("tools/gagos_daily_parts/", "aios/maintenance/daily_work_parts/")
#: The two switchboards re-export every name of the pipeline by design; what
#: counts is which names the gates read through them.
SWITCHBOARDS = ("tools/gagos_daily.py", "aios/maintenance/daily_work.py")
MASKING = (
    "masking a prompt; it fails closed: the whole prompt is checked by the "
    "(fenced) privacy filter and secret policy before it is sent"
)
#: ``(file, name)``: a name a gate takes from an open pipeline file, and why.
NOT_GATE_NAMES: dict[tuple[str, str], str] = {
    **{
        ("aios/maintenance/daily_work_parts/proposing.py", name): MASKING
        for name in (
            "MASK_TOKEN",
            "MaskingFailed",
            "mask_aligned",
            "mask_like",
            "mask_lines",
            "unmask",
        )
    },
    ("aios/maintenance/daily_work_parts/proposing.py", "SCANNER_NAMES_NOTE"): (
        "a sentence every writer is told about the secret scanner"
    ),
    **{
        ("aios/maintenance/daily_work_parts/proposing.py", name): (
            "the operator's taste and focus, kept in his direction file under "
            "data/: it steers what is worked on first, never what may pass"
        )
        for name in ("Direction", "load_direction", "set_direction")
    },
    ("aios/maintenance/daily_work_parts/proposing.py", "project_facts"): (
        "true facts about the project's configuration, shown to the writer and "
        "the reviewers alike"
    ),
    ("tools/gagos_daily_parts/day.py", "_slot"): "the clock: this batch's UTC hour",
    ("tools/gagos_daily_parts/day.py", "unsettled_prs"): (
        "which pull requests of GAGOS's wait for a merge; for a job of the operator's it "
        "decides only whether the job waits for one"
    ),
    ("tools/gagos_daily_parts/report.py", "report"): (
        "the text of a pull request's body; the operator merges the diff"
    ),
    **{
        ("tools/gagos_daily_parts/learning.py", name): LEARNING
        for name in (
            "colony_trail",
            "mission_memory",
            "mission_skill",
            "mission_trajectory",
            "skill_outcome",
        )
    },
    ("tools/gagos_daily_parts/learning.py", "self_model_now"): (
        "the gaps the self-critic is shown; each goal it sets is still admitted "
        "by the (fenced) envelope authority"
    ),
}


@lru_cache(maxsize=1)
def _editable() -> frozenset[str]:
    return frozenset(editable_python_files(ROOT))


@lru_cache(maxsize=1)
def _fenced() -> tuple[str, ...]:
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "aios", "tools"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return tuple(
        rel
        for rel in tracked
        if rel.endswith(".py") and forbidden(rel) and (ROOT / rel).is_file()
    )


def _file_of(module: str) -> str | None:
    base = module.replace(".", "/")
    for cand in (f"{base}.py", f"{base}/__init__.py"):
        if (ROOT / cand).is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def _tree(rel: str) -> ast.Module:
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _package(rel: str) -> str:
    dotted = rel[:-3].replace("/", ".")
    if dotted.endswith(".__init__"):
        return dotted[: -len(".__init__")]
    return dotted.rsplit(".", 1)[0]


def _absolute(rel: str, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    up = _package(rel).split(".")
    if node.level > 1:
        up = up[: len(up) - (node.level - 1)]
    return ".".join(up + ([node.module] if node.module else []))


def _imports(rel: str):
    """``(module file, name or None)`` for every import anywhere in *rel*."""
    for node in ast.walk(_tree(rel)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if f := _file_of(alias.name):
                    yield f, None
        elif isinstance(node, ast.ImportFrom):
            base = _absolute(rel, node)
            for alias in node.names:
                sub = _file_of(f"{base}.{alias.name}")
                if sub:
                    yield sub, None
                elif f := _file_of(base):
                    yield f, alias.name


@lru_cache(maxsize=None)
def _home(rel: str, name: str, depth: int = 0) -> str:
    """The file that defines *name* as module *rel* binds it, followed through
    every re-export."""
    if depth > 12:
        return rel
    for node in _tree(rel).body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    base = _absolute(rel, node)
                    sub = _file_of(f"{base}.{alias.name}")
                    if sub:
                        return sub
                    source = _file_of(base)
                    return _home(source, alias.name, depth + 1) if source else rel
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname == name and (f := _file_of(alias.name)):
                    return f
    return rel


def _switchboard_reads(rel: str):
    """Names *rel* reads through a switchboard it imports as ``_g`` or ``_dw``."""
    text = (ROOT / rel).read_text(encoding="utf-8")
    for alias, board in (
        ("_g", "tools/gagos_daily.py"),
        ("_dw", "aios/maintenance/daily_work.py"),
    ):
        for name in sorted(set(re.findall(rf"\b{alias}\.(\w+)", text))):
            yield board, name


def _open_imports() -> dict[str, set[str]]:
    editable = _editable()
    edges: dict[str, set[str]] = {}
    for rel in _fenced():
        for dep, _name in _imports(rel):
            if dep in editable:
                edges.setdefault(dep, set()).add(rel)
    return edges


@lru_cache(maxsize=1)
def _taken() -> dict[tuple[str, str], frozenset[str]]:
    """``(file, name)`` -> the fenced files that take *name*, defined in
    *file*, a file GAGOS may change: directly, through a re-export, or
    through a switchboard."""
    editable = _editable()
    found: dict[tuple[str, str], set[str]] = {}
    for rel in _fenced():
        taken = list(_switchboard_reads(rel))
        if rel not in SWITCHBOARDS:
            taken += [(f, n) for f, n in _imports(rel) if n]
        for source, name in taken:
            home = _home(source, name)
            if home in editable:
                found.setdefault((home, name), set()).add(rel)
    return {key: frozenset(by) for key, by in found.items()}


def _open_names() -> dict[tuple[str, str], frozenset[str]]:
    """What :func:`_taken` holds that no module-wide reason covers: from a
    file not named in :data:`NOT_GATES`, or, name by name, from the
    pipeline."""
    return {
        (home, name): by
        for (home, name), by in _taken().items()
        if home not in NOT_GATES or home.startswith(PIPELINE)
    }


def test_every_module_a_fenced_file_imports_is_fenced_or_named() -> None:
    unnamed = {
        dep: sorted(by) for dep, by in _open_imports().items() if dep not in NOT_GATES
    }
    assert unnamed == {}, (
        "a fenced file imports a module GAGOS may change: fence it "
        "(aios/domain/capabilities/envelope.py) or name it in NOT_GATES with "
        "the reason it decides no gate"
    )


def test_every_name_a_fenced_file_takes_is_defined_behind_the_fence() -> None:
    unnamed = {
        f"{name} from {home}, taken by {', '.join(sorted(by))}"
        for (home, name), by in _open_names().items()
        if (home, name) not in NOT_GATE_NAMES
    }
    assert sorted(unnamed) == [], (
        "a fenced file takes a name defined where GAGOS may change it: move "
        "the name behind the fence or name it in NOT_GATE_NAMES"
    )


def test_every_named_exception_is_still_open_and_still_imported() -> None:
    editable = _editable()
    reached = set(_open_imports()) | {home for home, _name in _taken()}
    stale = sorted(
        rel for rel in NOT_GATES if rel not in editable or rel not in reached
    )
    assert stale == [], "no longer imported by a fenced file, or fenced: drop it"
    names = _open_names()
    assert sorted(set(NOT_GATE_NAMES) - set(names)) == []


def test_every_fenced_entry_is_a_tracked_file_or_folder() -> None:
    tracked = set(
        subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    )
    assert sorted((GATE_FILES | GATE_SUPPORT) - tracked) == []
    for prefix in AUTHORITY_PREFIXES:
        assert any(rel.startswith(prefix) for rel in tracked), prefix
    assert sorted(GATE_FILES & GATE_SUPPORT) == []


def test_the_packages_above_a_fenced_file_are_fenced() -> None:
    for rel in _fenced():
        parts = rel.split("/")
        for depth in range(1, len(parts)):
            init = "/".join(parts[:depth]) + "/__init__.py"
            if (ROOT / init).is_file():
                assert forbidden(init), f"{init} runs before {rel}"
    assert "aios/__init__.py" in FENCED_PACKAGE_INITS


@pytest.mark.parametrize(
    "rel",
    [
        "aios/policy/egress.py",
        "aios/domain/capabilities/envelope.py",
        "aios/application/governance/organ_ledger.py",
        "aios/maintenance/daily_work_parts/ledger_writes.py",
        "aios/core/privacy_filter.py",
        "aios/runtime/profiles.py",
        "tools/gagos_daily.py",
    ],
)
def test_no_writer_may_change_the_law_or_what_the_gates_rely_on(rel) -> None:
    assert forbidden(rel)
    assert rel not in _editable()


def test_what_gagos_improves_stays_open() -> None:
    editable = _editable()
    for rel in (
        "aios/maintenance/daily_work_parts/proposing.py",
        "tools/gagos_daily_parts/day.py",
        "tools/gagos_daily_parts/propose.py",
        "tools/gagos_daily_parts/learning.py",
        "aios/operations/self_model.py",
        "aios/domain/local_workforce/goal_jobs.py",
    ):
        assert rel in editable, rel


def _unit(rel: str, *, op: str | None = None, text: str = "x = 1\n") -> list[dict]:
    return [{"proposal_id": "gd-1", "rel": rel, "op": op, "new_text": text}]


@pytest.fixture
def lists(monkeypatch):
    monkeypatch.setattr(
        tool,
        "editable_python_files",
        lambda root: ["aios/core/voice.py", "tests/test_voice.py"],
    )
    monkeypatch.setattr(
        tool, "editable_frontend_files", lambda root: ["frontend/src/a.ts"]
    )


def test_delivery_refuses_a_fenced_file_whatever_let_it_through(
    tmp_path, lists
) -> None:
    why = tool.outside_fence(
        tmp_path, _unit("aios/maintenance/daily_work_parts/ledger_writes.py")
    )
    assert why and "behind the fence" in why
    why = tool.outside_fence(tmp_path, _unit("aios/policy/egress.py"))
    assert why and "behind the fence" in why


def test_delivery_refuses_a_file_no_route_may_change(tmp_path, lists) -> None:
    (tmp_path / "aios" / "core").mkdir(parents=True)
    (tmp_path / "aios" / "core" / "other.py").write_text("y = 2\n", encoding="utf-8")
    why = tool.outside_fence(tmp_path, _unit("aios/core/other.py"))
    assert why and "not a file GAGOS may change" in why


def test_delivery_takes_an_editable_file_and_a_new_neighbour(tmp_path, lists) -> None:
    assert tool.outside_fence(tmp_path, _unit("aios/core/voice.py")) is None
    assert (
        tool.outside_fence(tmp_path, _unit("frontend/src/a.ts", text="export {}\n"))
        is None
    )
    assert (
        tool.outside_fence(tmp_path, _unit("aios/core/new_voice.py", op=tool.OP_CREATE))
        is None
    )


def test_delivery_refuses_a_new_file_behind_the_fence_or_a_deleted_one_it_may_not_change(
    tmp_path, lists
) -> None:
    assert tool.outside_fence(tmp_path, _unit("aios/core/.env.py", op=tool.OP_CREATE))
    assert tool.outside_fence(tmp_path, _unit("aios/core/other.py", op=tool.OP_DELETE))


def test_delivery_refuses_a_test_that_names_what_judges_gagos(tmp_path, lists) -> None:
    text = "from tools import gagos_daily\n\n\ndef test_x():\n    assert gagos_daily\n"
    assert tool.outside_fence(tmp_path, _unit("tests/test_voice.py", text=text))
    assert (
        tool.outside_fence(
            tmp_path, _unit("tests/test_voice.py", text="def test_x():\n    assert 1\n")
        )
        is None
    )
