"""First tests and the reviews of a change."""

from __future__ import annotations

from typing import TYPE_CHECKING
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from aios.domain.reviews import REVIEW_SCHEMA as _REVIEW_SCHEMA
from aios.domain.reviews import parse_review as _parse_review
from aios.maintenance.frontend_static import StaticResult
from aios.maintenance.daily_work_parts.proposing import SCANNER_NAMES_NOTE
from aios.maintenance.daily_work_parts.tasks import TEST_WRITING_NOTE
from aios.maintenance import daily_work as _dw

if TYPE_CHECKING:
    from aios.maintenance.daily_work import Finding, StaticVerdict


# --------------------------------------------------------------------- tests

#: GAGOS's second kind of work (2026-11-02): a first test for a module of its
#: frontend that has none. The finding's file is the new test; its subject is
#: the module beside it with the same name. Nothing in the module changes.
MISSING_TEST = "gagos/missing-test"
_TESTABLE = (".jsx", ".tsx", ".js", ".ts")
_IS_TEST = re.compile(r"\.(test|spec)\.[jt]sx?$")
#: An export with something to run: not ``export type``, ``export interface``
#: or ``export declare``, which TypeScript erases. A module exporting only
#: types has nothing a test can exercise: from 2026-11-11 to 2026-12-07 GAGOS
#: spent twelve proposals on two such modules (cognitiveMode.ts, gagosDial.ts),
#: each refused or rejected because "the type is erased at runtime".
_EXPORTS = re.compile(r"^\s*export\s+(?!(?:type|interface|declare)\b)", re.M)
#: A new test longer than this is not a first test; it is a project.
MAX_TEST_LINES = 200
#: What a test GAGOS writes may not reach. It runs only at delivery, after
#: review, but then it runs on the operator's machine.
_TEST_FORBIDDEN = re.compile(
    r"\brequire\s*\(|\bimport\s*\(|\bprocess\s*\.|\beval\s*\(|\bFunction\s*\("
    r"|\bfetch\s*\(|\bXMLHttpRequest\b|\bWebSocket\b|\bchild_process\b"
    r"|from\s+['\"](?:node:[^'\"]*|fs|fs/promises|net|http|https|os|vm|dgram"
    r"|tls|cluster|worker_threads|child_process)['\"]"
)
_SILENCER = re.compile(r"eslint-disable|@ts-ignore|@ts-nocheck|@ts-expect-error", re.I)

TESTER_SYSTEM = (
    "You are GAGOS's frontend test writer. You write ONE new Vitest test file "
    "for the module you are given, of a React + TypeScript codebase. Import the "
    "module from './<its name>' and test only what its exports do, with "
    "@testing-library/react for components. Assert real behaviour, never "
    "something that would pass whatever the module did. Mock anything the "
    "module would fetch or reach outside the test; never mock the module "
    "itself. No network, no filesystem, no process, no Node built-ins, no "
    "eval, no dynamic import, no real timers or randomness you do not control. "
    "Never add eslint-disable or ts-ignore comments. Every import and variable "
    "must be used. Keep it to a few focused tests, under "
    f"{MAX_TEST_LINES} lines. A placeholder (GAGOSMASK...) stands for a hidden "
    "span of the module: use it only where that span could appear, never as a "
    "name of your own. "
    + TEST_WRITING_NOTE
    + " Reply with the complete test file in ONE fenced code "
    "block and nothing else. " + SCANNER_NAMES_NOTE
)


def first_test_path(rel: str) -> str | None:
    """Where a first test for the module *rel* goes, or None when *rel* is not
    a module GAGOS writes tests for."""
    path = PurePosixPath(rel)
    if (
        path.suffix not in _TESTABLE
        or _IS_TEST.search(path.name)
        or path.name.endswith(".d.ts")
        or path.stem in ("index", "main", "setupTests")
        or ".stories" in path.name
    ):
        return None
    return str(path.with_name(f"{path.stem}.test{path.suffix}"))


def subject_of(test_rel: str) -> str:
    """The module a first test written by GAGOS is for."""
    path = PurePosixPath(test_rel)
    return str(path.with_name(path.name.replace(".test.", ".", 1)))


def missing_tests(
    texts: Mapping[str, str], exists: Callable[[str], bool]
) -> list[Finding]:
    """A finding for every module with a runtime export (:data:`_EXPORTS`) and
    no test file of its name beside it (``X.test.*`` or ``X.spec.*``, in any
    of the four extensions)."""
    out = []
    for rel in sorted(texts):
        test = first_test_path(rel)
        if test is None or not _EXPORTS.search(texts[rel]):
            continue
        path = PurePosixPath(rel)
        siblings = [
            str(path.with_name(f"{path.stem}.{kind}{ext}"))
            for kind in ("test", "spec")
            for ext in _TESTABLE
        ]
        if any(s in texts or exists(s) for s in siblings):
            continue
        out.append(_dw.Finding(rel=test, rule=MISSING_TEST, warnings=()))
    return out


def first_test_prompt(
    finding: Finding,
    subject: str,
    *,
    example: str | None = None,
    prior_refusals: Sequence[str] = (),
    masked: bool = False,
    facts: Sequence[str] = (),
    playbook: Sequence[Mapping[str, str]] = (),
) -> str:
    """The test writer's prompt: the module, its test's name and, when one is
    near, another test of this codebase for its conventions. Names, never
    paths."""
    module = PurePosixPath(subject_of(finding.rel)).name
    lines = [
        f"Module: {module}",
        f"Write its first test file: {PurePosixPath(finding.rel).name}",
    ]
    if facts:
        lines += [
            "",
            "Facts about this project, and the operator's direction:",
            *(f"  - {fact}" for fact in facts),
        ]
    if masked:
        lines += [
            "",
            "Some spans are replaced by placeholders (GAGOSMASK followed by "
            "letters, digits and an underscore): they hide paths or values that "
            "may not leave this machine. Never invent one.",
        ]
    if prior_refusals:
        lines += [
            "",
            "Earlier tests were refused for these reasons. Do not repeat them:",
            *(f"  - {reason}" for reason in prior_refusals),
        ]
    lines += _dw.playbook_lines(playbook)
    if example:
        lines += [
            "",
            "Another test in this codebase, for its conventions:",
            "```",
            example,
            "```",
        ]
    lines += ["", f"The module {module}:", "```", subject, "```"]
    return "\n".join(lines)


def first_test_verdict(
    finding: Finding, new_text: str, after: StaticResult
) -> StaticVerdict:
    """The unattended checks on a new test. Nothing the model wrote is
    executed here: before review it runs only in the sandbox
    (:mod:`aios.maintenance.sandbox_tests`), and again at delivery."""
    lines = len(new_text.splitlines())
    if not new_text.strip():
        return _dw.StaticVerdict(False, "the test is empty", 0)
    if after.parse_errors:
        return _dw.StaticVerdict(
            False, f"the test does not parse: {after.parse_errors[0]}", lines
        )
    if after.errors:
        first = after.errors[0]
        return _dw.StaticVerdict(
            False, f"the test has an ESLint error: {first.rule}: {first.message}", lines
        )
    if after.warnings():
        first = after.warnings()[0]
        return _dw.StaticVerdict(
            False,
            f"a new test must have no ESLint warning: {first.rule}: {first.message}",
            lines,
        )
    if _SILENCER.search(new_text):
        return _dw.StaticVerdict(False, "the test silences a check", lines)
    reach = _TEST_FORBIDDEN.search(new_text)
    if reach:
        return _dw.StaticVerdict(
            False, f"the test reaches outside itself: {reach.group(0)!r}", lines
        )
    stem = re.escape(PurePosixPath(subject_of(finding.rel)).stem)
    if not re.search(rf"""from\s+['"]\./{stem}(?:\.[jt]sx?)?['"]""", new_text):
        return _dw.StaticVerdict(False, "the test does not import its module", lines)
    if not (re.search(r"\b(?:it|test)\s*\(", new_text) and "expect(" in new_text):
        return _dw.StaticVerdict(
            False, "the test has no test with an expectation", lines
        )
    if lines > MAX_TEST_LINES:
        return _dw.StaticVerdict(
            False, f"the test is {lines} lines; the bound is {MAX_TEST_LINES}", lines
        )
    return _dw.StaticVerdict(
        True, "parses; no ESLint message; imports its module; reaches nothing", lines
    )


# --------------------------------------------------------------------- reviewing

#: The schema a reviewer answers in: one for the workshop and the council
#: (aios/domain/reviews.py, 2026-11-10).
REVIEW_SCHEMA = _REVIEW_SCHEMA


def review_prompt(
    finding: Finding, before_text: str, diff: str, *, facts: Sequence[str] = ()
) -> str:
    """What each reviewer reads. The same text for both, so they judge the
    same evidence independently."""
    warnings = "\n".join(f"  {line}:{col} {msg}" for line, col, msg in finding.warnings)
    known = (
        [
            "",
            "Facts about this project (from its configuration) and the operator's direction:",
        ]
        + [f"  - {fact}" for fact in facts]
        if facts
        else []
    )
    if _dw.is_python(finding.rel):
        part, linter = "backend (Python; GAGOS's own code)", "ruff"
        holds = [
            "- behaviour, return values, exceptions raised, public names and "
            "tests are unchanged;",
            "- nothing is silenced (no noqa, type: ignore, nosec or pragma comments);",
            "- removed code was truly unused, and nothing it did is lost (e.g. "
            "an import's side effect, a call on the right of a removed "
            "assignment, a name other code reads through this module).",
        ]
        checked = (
            "Automated checks already passed: it parses, the listed warnings are "
            "gone, no other ruff warning or error was added, and no other "
            "tracked module imports a removed name from this one."
        )
    else:
        part, linter = "frontend", "ESLint"
        holds = [
            "- behaviour, rendering, exports, public names and tests are unchanged;",
            "- nothing is silenced (no disable or ts-ignore comments) and no "
            "type is weakened to hide a problem;",
            "- removed code was truly unused, and nothing it did is lost "
            "(e.g. a side effect, a hook call, an argument position).",
        ]
        checked = (
            "Automated checks already passed: it parses, the listed warnings "
            "are gone, and no other ESLint warning or error was added."
        )
    return "\n".join(
        [
            "You are reviewing a change GAGOS (an AI system) proposed to its own "
            f"{part}. You are its reviewer: if you accept, it goes to the "
            "operator to merge; if you reject, it does not ship. Be strict and "
            "honest.",
            "",
            "ACCEPT only if ALL hold:",
            f"- it fixes the listed {linter} warnings and nothing else;",
            *holds,
            "Otherwise REJECT, and say exactly why in one or two sentences.",
            checked,
            "",
            f"File: {Path(finding.rel).name}",
            f"Rule: {finding.rule}",
            "Warnings it should fix (line:column message):",
            warnings,
            *known,
            "",
            "The whole original file:",
            "```",
            before_text,
            "```",
            "",
            "The proposed change:",
            "```diff",
            diff,
            "```",
        ]
    )


def first_test_review_prompt(
    finding: Finding, subject: str, test: str, *, facts: Sequence[str] = ()
) -> str:
    """What each reviewer reads for a new test: the module and the test, the
    same text for both."""
    known = (
        [
            "",
            "Facts about this project (from its configuration) and the operator's direction:",
        ]
        + [f"  - {fact}" for fact in facts]
        if facts
        else []
    )
    module = PurePosixPath(subject_of(finding.rel)).name
    return "\n".join(
        [
            "You are reviewing a NEW test file GAGOS (an AI system) wrote for a "
            "module of its own frontend that had no test. You are its reviewer: "
            "if you accept, it goes to the operator to merge; if you reject, it "
            "does not ship. Be strict and honest.",
            "",
            "ACCEPT only if ALL hold:",
            "- it imports the module below and tests what its exports do; every "
            "assertion checks real behaviour, and none would pass whatever the "
            "module did;",
            "- judged assertion by assertion against the module exactly as shown, "
            "it would pass;",
            _dw.TEST_INTENT,
            "- it is deterministic: no real timers, randomness, dates or ordering "
            "it does not control;",
            "- it reaches no network, filesystem, process or global state it does "
            "not set up and restore; whatever the module would fetch is mocked, "
            "and the module itself is not mocked;",
            "- it adds a test and changes nothing else.",
            "Otherwise REJECT, and say exactly why in one or two sentences.",
            "Automated checks already passed: it parses, has no ESLint error or "
            "warning, imports its module, has an expectation, uses no Node "
            "built-in, network, eval, dynamic import or process, and silences "
            "nothing. It has NOT been run: it runs only after you accept, and "
            "must pass then.",
            *known,
            "",
            f"The module {module}:",
            "```",
            subject,
            "```",
            "",
            f"The new test {PurePosixPath(finding.rel).name}:",
            "```",
            test,
            "```",
        ]
    )


#: A reviewer's structured output, read the one way (aios/domain/reviews.py).
parse_review = _parse_review
