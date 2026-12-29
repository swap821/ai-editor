"""GAGOS's daily work on its own frontend: propose, check, review, deliver (D14).

docs/learning/PAYOFF_PREREGISTRATION.md D14 (2026-10-30). The operator decided
that usefulness is starved of real use, not of harnesses, and that he will not
approve every diff: a reviewer does, and he merges. Codex and Claude Code both
reviewed until 2026-11-02; since then Claude Code's acceptance is enough (the
operator: "forget codex now we both r available so that's enough"). This module is the part that needs no process or network of
its own:

* :func:`findings` -- the day's work: one file and one ESLint rule each, from
  the project's own lint, restricted to rules whose fix is behaviour-preserving
  by nature (:data:`FIRST_RULES`) and to files the lab-to-product port does not
  own;
* :func:`proposal_prompt` and :func:`parse_proposal` -- what the frontier model
  is asked, and the one shape of answer accepted (the whole file, once);
* :func:`static_verdict` -- the unattended checks, which execute nothing the
  model wrote: it parses; the rule's warnings in the file are gone; no other
  warning or error appears; no disable comment is added, and nothing a disable
  comment silences is touched or newly hidden; the change is bounded;
* the sandbox step (:mod:`aios.maintenance.sandbox_tests`) -- after those checks
  and before review, a Python proposal's tests run in the executor's sandbox and
  are judged against the base (the operator, 2026-11-03: "Yes honestly");
* :func:`review_prompt` -- what each reviewer reads: the rule, the warnings, the
  whole original file and the diff;
* :class:`DailyLedger` -- every proposal, refusal, review and delivery, durable,
  so the daily report and D14's numbers are read from records, not memory.

A model may propose here; nothing it proposes is applied until its reviewer
accepts it, CI passes and the operator merges. That amends the maintenance
principle "a repair never lets a model write code" for this path only, by the
operator's decision of 2026-10-30.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sqlite3
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
import dataclasses
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from aios import config
from aios.core.model_availability import is_usage_limit_error, needs_sign_in
from aios.domain.reviews import REVIEW_SCHEMA as _REVIEW_SCHEMA
from aios.domain.reviews import parse_review as _parse_review
from aios.maintenance.frontend_static import Comment, StaticResult

#: Rules whose fix does not change behaviour by nature: removing what is unused,
#: or naming a type. React-hooks rules change when effects run, and
#: only-export-components needs edits across files; both wait until the review
#: record shows the loop is trustworthy (D14).
FIRST_RULES: tuple[str, ...] = (
    "no-unused-vars",
    "@typescript-eslint/no-unused-vars",
    "@typescript-eslint/no-explicit-any",
)

#: Comments that silence a check instead of fixing it, read from the comments
#: ESLint's own parser found (a string that looks like one is not one), by how
#: much they cover: the comment and the line after it; the comment's own line;
#: a region up to the matching ``eslint-enable`` (or the end of the file); the
#: whole file. A start is read generously (anywhere in a comment), an end
#: strictly (a block comment that IS an ``eslint-enable``): reading wrong can
#: only widen what is protected, never narrow it.
_NEXT_LINE = re.compile(r"eslint-disable-next-line|@ts-ignore|@ts-expect-error", re.I)
_SAME_LINE = re.compile(r"eslint-disable-line", re.I)
_REGION_START = re.compile(r"eslint-disable(?!-)(?P<rules>.*)", re.I | re.S)
#: Case-sensitive, as ESLint's own directive parser is: /* ESLINT-ENABLE */ is
#: not an enable to ESLint, so it must not end protection here (Codex's
#: post-merge review of #574). Starts stay case-blind: generous is safe there.
_REGION_END = re.compile(r"\s*eslint-enable(?:\s(?P<rules>.*)|$)", re.S)
_WHOLE_FILE = re.compile(
    r"@ts-nocheck|^\s*(?:eslint(?:-env)?|globals?|exported)\s", re.I
)
_FENCE = re.compile(r"^```[^\n]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)

#: Bounds on one proposal's change, in changed (added + removed) lines.
#: GAGOS's Python work (2026-11-02): its backend and itself, by ruff's codes:
#: an unused import and an unused local. Each fix removes what the file does
#: not use; what other modules take from it is checked apart
#: (:func:`aios.maintenance.python_static.import_refusal`).
PYTHON_RULES: tuple[str, ...] = ("F401", "F841")


def is_python_rule(rule: str) -> bool:
    """Whether *rule* is ruff's (``F401``, ``E741``), not ESLint's.

    By the code's shape, so a ruff rule added to any list is Python work:
    until 2026-11-04 the batch scanned Python only when ``PYTHON_RULES``
    was asked for, and a day narrowed to E741 alone scanned none.
    """
    return re.fullmatch(r"[A-Z]+[0-9]+", rule) is not None


#: GAGOS's harder work on itself (2026-11-04, the operator: "I want GAGOS
#: HONESTLY 100% complete itself"): warnings whose fix can change behaviour.
#: Each fix must still remove its warnings and add none, and it reaches review
#: only when the sandbox ran tests that exercise its file and they passed
#: (frontend or Python, since D14). react-refresh/only-export-components stays
#: out: its fix moves exports into a new file, and a task changes files that exist.
BEHAVIOUR_RULES: tuple[str, ...] = (
    "react-hooks/set-state-in-effect",
    "react-hooks/exhaustive-deps",
    "F821",
    "E402",
    "E741",
)
#: How a refusal begins when such a fix had no test to run.
UNTESTED_BEHAVIOUR = (
    "a fix that can change behaviour needs tests that exercise its file"
)


def is_python(rel: str) -> bool:
    """A Python file is GAGOS's backend or GAGOS itself; anything else here is
    its frontend."""
    return rel.endswith(".py")


def linter_of(rel: str) -> str:
    return "ruff" if is_python(rel) else "ESLint"


MAX_CHANGED_LINES_BASE = 24
MAX_CHANGED_LINES_PER_WARNING = 8
#: How far, in lines of the original, a fix may reach from the nearest warning
#: it fixes. Measured on GAGOS's first day of hourly work (2026-11-02): every
#: change the reviewer accepted stayed on its warnings' lines; the two it
#: rejected for touching what they were not asked to reached 17 and 24 lines
#: away. Refused here, they cost no review and teach the writer why.
MAX_REACH = 3
#: The reach of a behaviour-changing fix: an effect's body or an import block
#: can sit a few lines from where the warning points. A rename (E741) reaches
#: every use in the file: no reach, only the bound on changed lines.
BEHAVIOUR_REACH: dict[str, int | None] = {"E741": None}
BEHAVIOUR_REACH_DEFAULT = 12


def reach_of(rule: str) -> int | None:
    """How many lines from its nearest warning a fix for *rule* may change."""
    if rule in BEHAVIOUR_RULES:
        return BEHAVIOUR_REACH.get(rule, BEHAVIOUR_REACH_DEFAULT)
    return MAX_REACH


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Finding:
    """One day's unit of work: one file, one rule, its warnings in that file."""

    rel: str
    rule: str
    warnings: tuple[tuple[int, int, str], ...]  # (line, column, message)


#: The advice under a code frame's caret: ``  |     ^^^^ Avoid calling ...``.
_CARET_NOTE = re.compile(r"^\s*\|\s*\^+\s*(\S.*)$")


def warning_text(message: str) -> str:
    """What a writer and its reviewers are told of one lint message.

    ESLint's messages are one line, kept as they are. The React Compiler's
    (``react-hooks/set-state-in-effect`` and its kin) are a page: a summary,
    a general explanation with a react.dev link, the file's absolute local
    path with line and column, and a code frame whose caret carries the
    specific advice. The privacy filter redacts the path and the link, so
    every such finding was refused unsent, "the privacy filter would redact
    this file", whatever its file (2026-12-07: voiceSpeak.ts, CouncilDashboard
    .jsx, SovereigntyPanel.tsx and MaterializedTab.tsx, 11 times in 7 days).
    The summary and the caret's advice stay; the line and column are the
    warning's own, and the code is in the file the writer is shown."""
    lines = message.strip().splitlines()
    if len(lines) <= 1:
        return message
    notes = [m.group(1).strip() for m in map(_CARET_NOTE.match, lines[1:]) if m]
    return "; ".join([lines[0].strip(), *notes])


def findings(
    results: Mapping[str, StaticResult], *, rules: Sequence[str] = FIRST_RULES
) -> list[Finding]:
    """Every (file, rule) pair with warnings, for the allowed rules, in a
    stable order: the rule's place in *rules*, then the path."""
    out = []
    for rel, result in results.items():
        for rule in rules:
            hits = result.warnings(rule)
            if hits:
                out.append(
                    Finding(
                        rel=rel,
                        rule=rule,
                        warnings=tuple(
                            (m.line, m.column, warning_text(m.message)) for m in hits
                        ),
                    )
                )
    order = {rule: i for i, rule in enumerate(rules)}
    return sorted(out, key=lambda f: (order[f.rule], f.rel))


from aios.maintenance.daily_work_parts.proposing import (  # noqa: E402
    Direction,
    KEEP_NONWORD_MIN,
    MASK_TOKEN,
    MaskingFailed,
    PROPOSER_SYSTEM,
    PYTHON_PROPOSER_SYSTEM,
    SCANNER_NAMES_NOTE,
    _NONWORD,
    _hidden_spans,
    _middle,
    load_direction,
    mask_aligned,
    mask_like,
    mask_lines,
    project_facts,
    proposer_system,
    set_direction,
    unmask,
)
from aios.maintenance.daily_work_parts.checking import (  # noqa: E402
    ProposalRefused,
    SCRUB_CONTEXT,
    SCRUB_PLACES,
    SLOTS_USED,
    StaticVerdict,
    _PY_FILE_SILENCER,
    _PY_SILENCER,
    _SCRUBBED_BACK,
    _SCRUB_MARK,
    _UNSENT_PRIVACY,
    _UNUSED_DIRECTIVE,
    _WITHHOLDINGS,
    _around,
    _changed_lines,
    _directive_rules,
    _python_silenced_regions,
    _silenced_regions,
    _unsent_for_a_page,
    beyond_reach,
    parse_proposal,
    proposal_prompt,
    refuse_scrubbed,
    silencing_refusal,
    static_verdict,
    unified_diff,
    withholding_kind,
)
from aios.maintenance.daily_work_parts.tasks import (  # noqa: E402
    EDIT_FORMAT,
    MAX_TASK_FILE_CHARS,
    MAX_TASK_TOTAL_CHARS,
    PYTHON_TASK_SYSTEM,
    TASK_SYSTEM,
    TASK_TEST_INTENT,
    TASK_TEST_WRITING_NOTE,
    TEST_INTENT,
    TEST_WRITING_NOTE,
    _EDIT,
    _EDIT_MARK,
    _FILE_LABEL,
    _PLACEHOLDER,
    _TEST_WRITING,
    _edits,
    apply_edits,
    file_label,
    is_edit_answer,
    parse_edits,
    parse_task_edits,
    parse_task_files,
    task_files_prompt,
    task_files_review_prompt,
    STYLE_RULE,
    task_files_system,
    task_prompt,
    task_review_prompt,
    task_system,
    task_verdict,
    where_search_stops,
    missed_search,
    nearest_lines,
)
from aios.maintenance.daily_work_parts.reviewing import (  # noqa: E402
    MAX_TEST_LINES,
    MISSING_TEST,
    REVIEW_SCHEMA,
    TESTER_SYSTEM,
    _EXPORTS,
    _IS_TEST,
    _SILENCER,
    _TESTABLE,
    _TEST_FORBIDDEN,
    first_test_path,
    first_test_prompt,
    first_test_review_prompt,
    first_test_verdict,
    missing_tests,
    parse_review,
    review_prompt,
    subject_of,
)
from aios.maintenance.daily_work_parts.ledger import (  # noqa: E402
    ARM_OFF,
    ARM_ON,
    CLAIM_TTL_S,
    LEDGER_BUSY_TIMEOUT_S,
    MAX_ATTEMPTS,
    MAX_TASK_CHARS,
    MAX_TASK_FILES,
    NO_MODEL,
    OP_CREATE,
    OP_DELETE,
    PLAYBOOK_ADDS_PER_REFLECTION,
    PLAYBOOK_ENTRY_CHARS,
    PLAYBOOK_KINDS,
    PLAYBOOK_MAX_ACTIVE,
    REFLECTIONS_PER_BATCH,
    REFLECTOR_SYSTEM,
    REFLECT_PER_SIDE,
    REQUIRED_REVIEWERS,
    RETIRE_HARMFUL_AT,
    RETRY_AFTER_HOURS,
    REVIEWERS,
    ReflectionRefused,
    STATUSES,
    TASK_RULE,
    TASK_STATUSES,
    TaskRefused,
    UNSHOWABLE,
    _ENTRY_ID,
    _PAIR,
    _PATHLIKE,
    _RETIRE_LIST,
    _SCHEMA,
    _WORD,
    _now,
    _task_dict,
    _words,
    d15_arm,
    entry_refusal,
    ledger_path,
    outcome_of,
    parse_reflection,
    playbook_lines,
    reflection_prompt,
    repeats,
    task_path,
)
from aios.maintenance.daily_work_parts.ledger_writes import (  # noqa: E402
    _LedgerWrites,
)
from aios.maintenance.daily_work_parts.ledger_reads import (  # noqa: E402
    _LedgerReads,
)
from aios.maintenance.daily_work_parts.ledger_tasks import (  # noqa: E402
    WARNED,
    _LedgerTasks,
)
from aios.maintenance.daily_work_parts.ledger_playbook import (  # noqa: E402
    _LedgerPlaybook,
)


class DailyLedger(_LedgerWrites, _LedgerReads, _LedgerTasks, _LedgerPlaybook):
    """Every proposal and what happened to it. SQLite, one file."""

    # Its methods are in four parts, each under GAGOS's own file bound
    # (2026-12-07): aios/maintenance/daily_work_parts/ledger_*.py.


__all__ = [
    "DailyLedger",
    "FIRST_RULES",
    "Direction",
    "Finding",
    "MASK_TOKEN",
    "MAX_REACH",
    "MAX_TASK_FILE_CHARS",
    "EDIT_FORMAT",
    "MAX_TASK_TOTAL_CHARS",
    "MAX_TEST_LINES",
    "MISSING_TEST",
    "NO_MODEL",
    "OP_CREATE",
    "OP_DELETE",
    "UNSHOWABLE",
    "MaskingFailed",
    "PROPOSER_SYSTEM",
    "PYTHON_PROPOSER_SYSTEM",
    "PYTHON_RULES",
    "is_python_rule",
    "ProposalRefused",
    "REQUIRED_REVIEWERS",
    "REVIEWERS",
    "REVIEW_SCHEMA",
    "StaticVerdict",
    "TASK_SYSTEM",
    "TESTER_SYSTEM",
    "digest",
    "beyond_reach",
    "findings",
    "is_python",
    "linter_of",
    "load_direction",
    "mask_aligned",
    "mask_like",
    "mask_lines",
    "missing_tests",
    "apply_edits",
    "is_edit_answer",
    "parse_edits",
    "parse_proposal",
    "parse_review",
    "parse_task_edits",
    "parse_task_files",
    "file_label",
    "project_facts",
    "proposal_prompt",
    "proposer_system",
    "review_prompt",
    "set_direction",
    "static_verdict",
    "subject_of",
    "task_files_prompt",
    "task_files_review_prompt",
    "STYLE_RULE",
    "task_files_system",
    "task_prompt",
    "task_review_prompt",
    "task_system",
    "task_verdict",
    "first_test_path",
    "first_test_prompt",
    "first_test_review_prompt",
    "first_test_verdict",
    "unified_diff",
    "unmask",
    "warning_text",
    "WARNED",
]
