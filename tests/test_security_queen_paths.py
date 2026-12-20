"""The Security Queen's path rules on Windows spellings (2026-11-12).

Found while building GAGOS's sandbox verification: the queen compared
protected paths case-sensitively, so on Windows "AIOS/SECURITY/x.py" (which IS
aios/security/x.py) was not seen as protected; and its normaliser's
``lstrip("./")`` ate a dotfile's own dot. Now the comparison is
case-insensitive, and what Windows reads as another path (":" streams, 8.3
short names, a segment ending in a dot or a space) is unsafe, by the same
rules GAGOS's envelope applies.
"""

from __future__ import annotations

import pytest

from aios.council.queens.planner import CouncilMissionRequest, PlannerQueen
from aios.council.queens.security import SecurityQueen


def _review(*files: str):
    request = CouncilMissionRequest(
        mission_id="mission-0123456789ab",
        goal="change a file",
        workspace_root=".",
        allowed_files=list(files),
        allowed_tools=["read_file", "write_file"],
    )
    return SecurityQueen().review(PlannerQueen().draft(request).contract)


@pytest.mark.parametrize(
    "rule",
    [
        "AIOS/SECURITY/gateway.py",
        "aios/Security/gateway.py",
        r"aios\SECURITY\gateway.py",
        r".\AIOS\security\gateway.py",
        "AIOS/CORE/EXECUTOR.py",
        "aios/core/Approvals.py",
    ],
)
def test_the_protected_foundation_in_any_case_is_denied(rule) -> None:
    verdict = _review(rule)
    assert verdict.verdict == "deny"
    assert "Protected foundation" in verdict.reason


@pytest.mark.parametrize(
    "rule",
    [
        "aios/security./gateway.py",
        "aios/security /gateway.py",
        "aios/SECURI~1/gateway.py",
        "aios/core/x.py:hidden",
        "aios/core/x.py::$DATA",
        "aios/core/x.py.",
        "frontend/src/x|y.ts",
    ],
)
def test_windows_spellings_of_another_path_are_unsafe(rule) -> None:
    verdict = _review(rule)
    assert verdict.verdict == "deny"
    assert "Unsafe allowed file rule" in verdict.reason


def test_ordinary_files_still_pass() -> None:
    verdict = _review(
        "frontend/src/superbrain/lib/tabStore.ts", "./aios/core/router.py"
    )
    assert verdict.verdict != "deny", verdict.reason


def test_a_dotfile_keeps_its_dot() -> None:
    queen = SecurityQueen()
    assert queen._normalize_path_rule(".env") == ".env"
    assert (
        queen._normalize_path_rule("./.github/workflows/ci.yml")
        == ".github/workflows/ci.yml"
    )
    assert queen._normalize_path_rule(r".\aios\x.py") == "aios/x.py"


@pytest.mark.parametrize(
    "rule",
    [
        "aios//security/gateway.py",
        "aios/./security/gateway.py",
        r"aios\\security\gateway.py",
        r"aios\.\security\gateway.py",
        "aios///core//executor.py",
        "aios/core/./approvals.py",
        "./aios//security/gateway.py",
    ],
)
def test_a_doubled_slash_or_dot_segment_cannot_hide_the_protected_foundation(
    rule,
) -> None:
    verdict = _review(rule)
    assert verdict.verdict == "deny"
    assert verdict.risk == "RED"
    assert "Protected foundation" in verdict.reason


@pytest.mark.parametrize(
    "rule", ["aios//security/gateway.py", "aios/./security/gateway.py", "a//b", "a/./b"]
)
def test_the_unsafe_check_refuses_empty_and_dot_segments(rule) -> None:
    assert SecurityQueen()._looks_unsafe_path_rule(rule)


def test_a_trailing_slash_directory_rule_still_works() -> None:
    queen = SecurityQueen()
    assert not queen._looks_unsafe_path_rule("docs/notes/")
    assert queen._normalize_path_rule("./docs//notes/") == "docs/notes/"
    assert queen._normalize_path_rule("docs/./notes") == "docs/notes"
    assert _review("docs/notes/").verdict != "deny"
    verdict = _review("aios/security/")
    assert verdict.verdict == "deny"
    assert "Protected foundation" in verdict.reason


def test_an_ordinary_file_is_still_allowed() -> None:
    verdict = _review("docs/notes.md")
    assert verdict.verdict != "deny", verdict.reason


def test_a_sandbox_file_with_a_doubled_slash_is_denied() -> None:
    request = CouncilMissionRequest(
        mission_id="mission-0123456789ab",
        goal="change a file",
        workspace_root=".",
        allowed_files=["docs/notes.md"],
        allowed_tools=["read_file", "write_file"],
        metadata={"sandbox_verification": {"files": ["aios//security/gateway.py"]}},
    )
    verdict = SecurityQueen().review(PlannerQueen().draft(request).contract)
    assert verdict.verdict == "deny"
    assert "outside the mission" in verdict.reason


def test_a_sandbox_file_spelled_differently_but_allowed_is_read_as_one() -> None:
    request = CouncilMissionRequest(
        mission_id="mission-0123456789ab",
        goal="change a file",
        workspace_root=".",
        allowed_files=["docs/notes.md"],
        allowed_tools=["read_file", "write_file"],
        metadata={"sandbox_verification": {"files": ["docs//./notes.md"]}},
    )
    verdict = SecurityQueen().review(PlannerQueen().draft(request).contract)
    assert verdict.verdict != "deny", verdict.reason
