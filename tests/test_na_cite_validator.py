"""Mechanical gate: every N/A-BY-DESIGN cite must resolve, wherever it lives."""

from __future__ import annotations

from pathlib import Path

import pytest

from aios.application.governance.na_cite_validator import (
    _extract_cites_from_blocker,
    na_cite_sources,
    validate_na_cites,
    validate_shipped_na_cites,
)
from aios.application.governance.organ_ledger import load_ledger
from aios.domain.governance.contracts import OrganRecord

REPO_ROOT = Path(__file__).resolve().parents[1]
LEDGER_PATH = REPO_ROOT / ".aios" / "state" / "ORGAN_GREEN_LEDGER.json"


def test_extract_cites_finds_python_and_frontend_paths() -> None:
    text = (
        "C4: N/A-BY-DESIGN — aios/security/gateway.py::RateLimiter and "
        "frontend/src/workbench/SovereignStatePanel.jsx::TruthfulMirrorAuthority"
    )
    cites = _extract_cites_from_blocker(text)
    assert ("aios/security/gateway.py", "RateLimiter") in cites
    assert (
        "frontend/src/workbench/SovereignStatePanel.jsx",
        "TruthfulMirrorAuthority",
    ) in cites


def test_validate_na_cites_rejects_missing_file(tmp_path: Path) -> None:
    record = OrganRecord(
        organ_id=1,
        name="Test",
        status="yellow",
        authority_owner="NobodyAuthority",
        known_blockers=("C4: N/A-BY-DESIGN — aios/missing/module.py::MissingClass",),
    )
    violations = validate_na_cites([record], repo_root=tmp_path)
    assert any("file does not exist" in v for v in violations)


def test_validate_na_cites_rejects_unresolvable_symbol(tmp_path: Path) -> None:
    module = tmp_path / "aios" / "probe.py"
    module.parent.mkdir(parents=True)
    module.write_text("class RealClass:\n    pass\n", encoding="utf-8")
    record = OrganRecord(
        organ_id=1,
        name="Test",
        status="yellow",
        authority_owner="NobodyAuthority",
        known_blockers=("C4: N/A-BY-DESIGN — aios/probe.py::GhostClass",),
    )
    violations = validate_na_cites([record], repo_root=tmp_path)
    assert any("GhostClass" in v for v in violations)


def test_validate_na_cites_accepts_class_method_and_wildcard(tmp_path: Path) -> None:
    module = tmp_path / "aios" / "edge.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        "class EdgeTrustAuthority:\n"
        "    def check_api_token_or_loopback(self):\n"
        "        pass\n"
        "    def check_mutation_origin_or_token(self):\n"
        "        pass\n",
        encoding="utf-8",
    )
    record = OrganRecord(
        organ_id=6,
        name="Edge",
        status="yellow",
        authority_owner="EdgeTrustAuthority",
        known_blockers=(
            "C4: N/A-BY-DESIGN — aios/edge.py::EdgeTrustAuthority.check_*",
        ),
    )
    assert validate_na_cites([record], repo_root=tmp_path) == ()


def test_validate_na_cites_ignores_blockers_without_na_by_design(
    tmp_path: Path,
) -> None:
    record = OrganRecord(
        organ_id=1,
        name="Test",
        status="yellow",
        authority_owner="NobodyAuthority",
        known_blockers=("C3: PASS — aios/missing.py::Ghost",),
    )
    assert validate_na_cites([record], repo_root=tmp_path) == ()


def test_shipped_ledger_na_cites_have_zero_violations() -> None:
    violations = validate_shipped_na_cites(REPO_ROOT)
    assert violations == (), violations


def test_shipped_ledger_na_cite_count_is_nonzero() -> None:
    """Sanity: the gate is exercising real cites, not an empty ledger.

    This used to count ``known_blockers`` only, which quietly made the canary
    self-defeating. C9 forbids a green organ from keeping any known_blockers,
    so every correct promotion deleted cites from the only population being
    counted. The count sat at exactly the floor of 10, meaning the next
    promotion would have tripped the guard for doing the right thing -- and the
    obvious "fix" of lowering the floor would have quietly retired a real gate.

    Counting both populations measures what the docstring always claimed, and
    it no longer shrinks under success: a by-design N/A lives in
    condition_verdicts, which survives promotion.
    """
    records = load_ledger(LEDGER_PATH)
    cite_count = sum(
        len(_extract_cites_from_blocker(text))
        for record in records
        for _origin, text in na_cite_sources(record)
    )
    assert cite_count >= 10, cite_count


def test_condition_verdict_cites_are_validated_not_just_blockers() -> None:
    """A by-design N/A in condition_verdicts must resolve like any other cite.

    These were invisible to the gate entirely, which is how organ 33 carried a
    truncated ``audit_logger.py::AuditLoggerAuthor`` for as long as it did. A
    green organ keeps its C4 N/A-BY-DESIGN verdict forever, so this is the
    population that matters most.
    """
    record = OrganRecord(
        organ_id=1,
        name="Test",
        status="green",
        authority_owner="NobodyAuthority",
        known_blockers=(),
        condition_verdicts={"C4": "N/A-BY-DESIGN — aios/ghost.py::NotAThing"},
    )

    violations = validate_na_cites([record], repo_root=REPO_ROOT)

    assert len(violations) == 1, violations
    assert "condition_verdicts[C4]" in violations[0]
    assert "aios/ghost.py::NotAThing" in violations[0]


@pytest.mark.parametrize("symbol", ["Owner.if", "Owner.ghost", "Owner.outside"])
def test_frontend_cite_requires_a_method_in_the_named_class(tmp_path, symbol):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "owner.ts").write_text(
        "class Owner {\n"
        "  present(x: boolean): void {\n"
        "    if (x) { ghost(); }\n"
        "    ghost()\n"
        "    { }\n"
        "  }\n"
        "}\n"
        "class Other {\n  outside() {}\n}\n",
        encoding="utf-8",
    )
    record = OrganRecord(
        organ_id=1,
        name="Test",
        status="yellow",
        authority_owner="Owner",
        known_blockers=(
            f"C4: N/A-BY-DESIGN frontend/owner.ts::{symbol}",
            "C4: N/A-BY-DESIGN frontend/owner.ts::Owner.present",
        ),
    )

    violations = validate_na_cites([record], repo_root=tmp_path)
    assert len(violations) == 1, violations
    assert f"method {symbol!r} not found" in violations[0]


@pytest.mark.parametrize("relative_path", ["x.py", "frontend/x.ts"])
def test_cites_cannot_escape_the_repository(tmp_path, relative_path):
    outside = tmp_path / relative_path
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_text(
        "def f(): pass\n" if relative_path.endswith(".py") else "function f() {}\n",
        encoding="utf-8",
    )
    root = tmp_path / "checkout" / "nested"
    root.mkdir(parents=True)
    record = OrganRecord(
        organ_id=1,
        name="Test",
        status="yellow",
        authority_owner="NobodyAuthority",
        known_blockers=(f"C4: N/A-BY-DESIGN ../../{relative_path}::f",),
    )

    violations = validate_na_cites([record], repo_root=root)
    assert len(violations) == 1
    assert "outside the repository" in violations[0]


def test_a_text_full_of_escapes_is_read_in_a_moment() -> None:
    from time import perf_counter

    from aios.application.governance.na_cite_validator import _TS_NONCODE_RE

    # Two ways to read one escape doubled the time with every further one.
    unclosed = '"' + r"\a" * 26
    started = perf_counter()
    assert _TS_NONCODE_RE.sub("", unclosed) == unclosed
    assert perf_counter() - started < 1
    assert _TS_NONCODE_RE.sub("", r"""x("a\"b")""") == "x()"
