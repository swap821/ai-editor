"""What a proposal is checked against: its prompt, refusals, the static verdict."""

from __future__ import annotations

from typing import TYPE_CHECKING
import difflib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from aios.maintenance.frontend_static import Comment, StaticResult
from aios.maintenance.daily_work import MAX_REACH
from aios.maintenance import daily_work as _dw

if TYPE_CHECKING:
    from aios.maintenance.daily_work import Finding


def proposal_prompt(
    finding: Finding,
    text: str,
    *,
    prior_refusals: Sequence[str] = (),
    masked: bool = False,
    facts: Sequence[str] = (),
    playbook: Sequence[Mapping[str, str]] = (),
) -> str:
    """The proposer's prompt. It names the file, never its path: paths do not
    leave the machine. *playbook*: D15's entries for the rule, for a finding in
    its ON arm."""
    lines = [
        f"File: {Path(finding.rel).name}",
        f"Rule: {finding.rule}",
        "Warnings to fix (line:column message):",
        *(f"  {line}:{col} {msg}" for line, col, msg in finding.warnings),
    ]
    if finding.rule in _dw.BEHAVIOUR_RULES:
        lines += [
            "",
            "This rule's fix can change what the code does. Keep its behaviour "
            "for its users exactly as it is; the tests that exercise this file "
            "run before any reviewer reads your change, and it is refused if "
            "one of them breaks.",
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
            "Some spans are replaced by placeholders (GAGOSMASK followed by letters, digits and an underscore): they "
            "hide paths or values that may not leave this machine. Keep every "
            "placeholder you keep exactly as written; never invent one.",
        ]
    if prior_refusals:
        lines += [
            "",
            "Earlier proposals for this rule were refused for these reasons. "
            "Do not repeat them:",
            *(f"  - {reason}" for reason in prior_refusals),
        ]
    lines += _dw.playbook_lines(playbook)
    lines += ["", "The file:", "```", text, "```"]
    return "\n".join(lines)


class ProposalRefused(ValueError):
    """The model's answer is not a usable proposal."""


#: What an egress scrubber leaves in place of what it hid: the gateway's
#: secret policy (``<REDACTED:KIND:hash>``) and the privacy filter
#: (``[SENSITIVE: hash]``, ``[CREDENTIAL REDACTED]``, ``[PATH REDACTED]``).
_SCRUB_MARK = re.compile(
    r"<REDACTED:([A-Z_]+):[0-9a-f]+>|\[SENSITIVE: [0-9a-f]+\]"
    r"|\[CREDENTIAL REDACTED\]|\[PATH REDACTED\]"
)


def refuse_scrubbed(new_text: str, shown: str) -> None:
    """Refuse a change that holds a scrubber's mark the file it was made from
    did not: the answer was altered on its way back from the writer, and is not
    what the writer wrote (2026-11-13: ``const token = ...`` came back as
    ``const <REDACTED:ASSIGNED_SECRET:...>``, refused as unparseable, and the
    report blamed the writer)."""
    known = {m.group(0) for m in _SCRUB_MARK.finditer(shown or "")}
    new = [m for m in _SCRUB_MARK.finditer(new_text or "") if m.group(0) not in known]
    if new:
        kinds = sorted({m.group(1) or m.group(0).strip("[]<>") for m in new})
        raise ProposalRefused(
            "the answer was scrubbed on its way back from the writer "
            f"({', '.join(kinds)}): a scanner took part of the code for a secret, "
            "so it is not what the writer wrote; where: "
            + "; ".join(_around(new_text, m) for m in new[:SCRUB_PLACES])
        )


#: How many scrubbed places a refusal quotes, and how much of each side.
SCRUB_PLACES, SCRUB_CONTEXT = 2, 60


def _around(text: str, mark: re.Match[str]) -> str:
    """The answer around a scrubber's mark, the hidden part still hidden: what
    the scanner took for a secret, said where it sits (2026-11-29: the spoken
    brief was refused as scrubbed six times, and no record said what a writer
    had written there, so nothing could be changed in its goal)."""
    start = max(0, mark.start() - SCRUB_CONTEXT)
    end = min(len(text), mark.end() + SCRUB_CONTEXT)
    return "`" + " / ".join(text[start:end].split("\n")).strip() + "`"


#: The envelope's words when every mission slot is used
#: (aios/application/capabilities/envelope.py).
SLOTS_USED = "missions are used"
#: A prompt the privacy filter would change is not sent
#: (tools/gagos_daily.py, ``_altered``); its refusal starts with these words.
_UNSENT_PRIVACY = "the privacy filter would redact this file"


def _unsent_for_a_page(row: Mapping[str, Any]) -> bool:
    """A proposal refused unsent by the privacy filter while its warnings
    still carried a React Compiler page (stored with a line break; since
    2026-12-07 :func:`warning_text` keeps one line): the page's local path
    and link were refused, not the file, so it asked nothing of a model."""
    return (
        row.get("status") == "refused"
        and (row.get("refusal") or "").startswith(_UNSENT_PRIVACY)
        and "\\n" in (row.get("warnings") or "")
    )


#: The refusals that say a file could not reach a writer, or an answer come
#: back, as written; each with the kind the operator reads.
_WITHHOLDINGS = (
    ("the secret policy would scrub this file", "withheld: the secret policy"),
    (_UNSENT_PRIVACY, "withheld: the privacy filter"),
)
_SCRUBBED_BACK = re.compile(
    r"the answer was scrubbed on its way back from the writer \(([^)]*)\)"
)


def withholding_kind(refusal: str | None) -> str | None:
    """What kept a file from a writer, or a writer's answer from coming back,
    in a refusal's own words; None for any other refusal."""
    text = refusal or ""
    for words, kind in _WITHHOLDINGS:
        if words in text:
            return kind
    scrubbed = _SCRUBBED_BACK.search(text)
    if scrubbed:
        return f"answer scrubbed: {scrubbed.group(1)}"
    return None


def parse_proposal(raw: str, *, original: str) -> str:
    """The whole corrected file from the model's answer, in the original's
    line endings and final-newline convention."""
    blocks = _dw._FENCE.findall(raw or "")
    if len(blocks) != 1:
        raise ProposalRefused(
            f"expected exactly one fenced code block, got {len(blocks)}"
        )
    body = blocks[0].replace("\r\n", "\n")
    newline = "\r\n" if "\r\n" in original else "\n"
    body = body.rstrip("\n")
    if original.endswith(("\n", "\r\n")):
        body += "\n"
    if not body.strip():
        raise ProposalRefused("the proposed file is empty")
    refuse_scrubbed(body, original)
    return body.replace("\n", newline)


def unified_diff(rel: str, before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.replace("\r\n", "\n").splitlines(keepends=True),
            after.replace("\r\n", "\n").splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
    )


def _changed_lines(diff: str) -> int:
    return sum(
        1
        for line in diff.splitlines()
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    )


@dataclass(frozen=True)
class StaticVerdict:
    passed: bool
    reason: str
    changed_lines: int = 0


def _directive_rules(tail: str) -> frozenset[str]:
    """The rules a directive names (none: all), before any ``--`` reason."""
    tail = tail.split("--")[0]
    return frozenset(r.strip() for r in tail.split(",") if r.strip())


def _silenced_regions(lines: int, comments: Sequence[Comment]) -> list[tuple[int, int]]:
    """Every line range a silencing comment covers, first line to last
    (0-based, inclusive), in order, for a text of *lines* lines."""
    last = lines - 1
    ordered = sorted(comments, key=lambda c: (c.start, c.end))
    out = []
    for k, c in enumerate(ordered):
        start, end = c.start - 1, c.end - 1
        if _dw._WHOLE_FILE.search(c.value):
            out.append((0, last))
        elif _dw._NEXT_LINE.search(c.value):
            out.append((start, min(end + 1, last)))
        elif _dw._SAME_LINE.search(c.value):
            out.append((start, end))
        elif found := _dw._REGION_START.search(c.value):
            rules = _directive_rules(found.group("rules"))
            close = last
            for later in ordered[k + 1 :]:
                ends = (
                    _dw._REGION_END.match(later.value)
                    if later.kind == "Block"
                    else None
                )
                if ends:
                    named = _directive_rules(ends.group("rules") or "")
                    if not named or (rules and rules <= named):
                        close = later.end - 1
                        break
            out.append((start, close))
    return sorted(out)


_PY_FILE_SILENCER = re.compile(r"^\s*(ruff|flake8)\s*:\s*noqa", re.I)
_PY_SILENCER = re.compile(
    r"noqa|type:\s*ignore|nosec|pragma\b|fmt:\s*(off|skip)|pylint:\s*disable"
    r"|pyright:\s*ignore",
    re.I,
)


def _python_silenced_regions(
    lines: int, comments: Sequence[Comment]
) -> list[tuple[int, int]]:
    """What Python's silencers cover: a ``# ruff: noqa`` the whole file, any
    other its own line (0-based, inclusive), in order."""
    out = set()
    for c in comments:
        if _PY_FILE_SILENCER.match(c.value):
            out.add((0, max(lines - 1, 0)))
        elif _PY_SILENCER.search(c.value):
            out.add((c.start - 1, c.end - 1))
    return sorted(out)


#: How ESLint reports a disable directive that silenced nothing.
_UNUSED_DIRECTIVE = "Unused eslint-disable directive"


def silencing_refusal(
    before_text: str,
    after_text: str,
    before: StaticResult,
    after: StaticResult,
    *,
    python: bool = False,
) -> str | None:
    """Why a proposal may not pass for what disable comments silence, or None.

    The lines of the original and the proposal are aligned (difflib). Every
    silenced region must survive whole: the same lines, unchanged, paired
    line for line through unchanged text with the region in the same place
    in the order. So nothing can be edited, added, removed or moved into or
    out of anything silenced; a silencer cannot be retargeted, widened or
    narrowed; and anything the alignment cannot pair this way is refused.
    Then, from ESLint run again with inline configuration off: everything the
    proposal's comments hide must already have been hidden, with the same rule
    and message, on the aligned original line. Counting could not do this,
    nor matching by rule and message alone (Codex's reviews of #567).

    One region may go: one whose directive ESLint reported, on the original,
    as an unused eslint-disable directive, when the directive's own line is
    gone from the proposal. It silenced nothing, so taking it out hides
    nothing (2026-11-14: a council goal to remove the four stale directives
    GAGOS's lint reports was refused, every part of it)."""
    old, new = before_text.splitlines(), after_text.splitlines()
    to_old: dict[int, int] = {}
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            to_old.update({j1 + k: i1 + k for k in range(i2 - i1)})
    linter, regions = (
        ("ruff", _python_silenced_regions) if python else ("ESLint", _silenced_regions)
    )
    if before.comments is None or after.comments is None:
        return (
            f"what the disable comments silence is unknown: {linter} did not run "
            "with inline configuration off"
        )
    was = regions(len(old), before.comments)
    now = regions(len(new), after.comments)
    if not python:
        unused = {
            m.line - 1
            for m in before.messages
            if m.rule is None and m.message.startswith(_UNUSED_DIRECTIVE)
        }
        kept = set(to_old.values())
        was = [r for r in was if not (r[0] in unused and r[0] not in kept)]
    if len(was) != len(now):
        return "the proposal adds or removes a disable comment, or changes what one silences"
    for (s0, e0), (s1, e1) in zip(was, now):
        if old[s0 : e0 + 1] != new[s1 : e1 + 1] or any(
            to_old.get(s1 + k) != s0 + k for k in range(e1 - s1 + 1)
        ):
            return (
                "the proposal changes code a disable comment silences, or what "
                f"one silences (line {s1 + 1})"
            )
    hidden_before, hidden_after = before.hidden(), after.hidden()
    if hidden_before is None or hidden_after is None:
        return (
            f"what the disable comments hide is unknown: {linter} did not run "
            "with inline configuration off"
        )
    already = Counter((m.rule, m.message, m.line) for m in hidden_before)
    for m in hidden_after:
        line = to_old.get(m.line - 1)
        key = (m.rule, m.message, None if line is None else line + 1)
        if line is None or already[key] <= 0:
            return (
                f"the proposal hides a {m.rule or 'parse'} message under a "
                f"disable comment (line {m.line}: {m.message})"
            )
        already[key] -= 1
    return None


def static_verdict(
    finding: Finding,
    before_text: str,
    after_text: str,
    before: StaticResult,
    after: StaticResult,
) -> StaticVerdict:
    """The unattended checks. Nothing the model wrote is executed."""
    if after_text == before_text:
        return StaticVerdict(False, "the proposal changes nothing")
    diff = unified_diff(finding.rel, before_text, after_text)
    changed = _changed_lines(diff)
    if after.parse_errors:
        return StaticVerdict(
            False, f"the proposal does not parse: {after.parse_errors[0]}", changed
        )
    if after.errors:
        first = after.errors[0]
        return StaticVerdict(
            False,
            f"the proposal has an {_dw.linter_of(finding.rel)} error: "
            f"{first.rule}: {first.message}",
            changed,
        )
    left = after.warnings(finding.rule)
    if left:
        return StaticVerdict(
            False,
            f"{len(left)} of the {finding.rule} warnings remain "
            f"(line {left[0].line}: {left[0].message})",
            changed,
        )
    was = Counter(m.rule for m in before.warnings() if m.rule != finding.rule)
    now = Counter(m.rule for m in after.warnings())
    new = {rule: now[rule] - was[rule] for rule in now if now[rule] > was[rule]}
    if new:
        return StaticVerdict(
            False,
            "the proposal adds warnings: "
            + ", ".join(f"{rule} +{n}" for rule, n in sorted(new.items(), key=str)),
            changed,
        )
    # Nothing silenced may change, and nothing may be newly hidden: counting
    # silencers let a changed one through (Codex's post-merge review of #566);
    # an unchanged one could be retargeted, and a bounded region could take
    # in a warning moved into it (Codex's reviews of #567).
    refusal = silencing_refusal(
        before_text, after_text, before, after, python=_dw.is_python(finding.rel)
    )
    if refusal:
        return StaticVerdict(False, refusal, changed)
    limit = _dw.MAX_CHANGED_LINES_BASE + _dw.MAX_CHANGED_LINES_PER_WARNING * len(
        finding.warnings
    )
    if changed > limit:
        return StaticVerdict(
            False,
            f"the proposal changes {changed} lines; the bound for "
            f"{len(finding.warnings)} warning(s) is {limit}",
            changed,
        )
    reach = _dw.reach_of(finding.rule)
    far = (
        beyond_reach(diff, [line for line, _col, _msg in finding.warnings], reach)
        if reach is not None
        else []
    )
    if far:
        line, distance = far[0]
        return StaticVerdict(
            False,
            f"the proposal changes line {line}, {distance} lines from the nearest "
            f"warning; a fix stays within {reach} lines of what it fixes",
            changed,
        )
    return StaticVerdict(True, "parses; the warnings are gone; nothing new", changed)


def beyond_reach(
    diff: str, warning_lines: Sequence[int], reach: int = MAX_REACH
) -> list[tuple[int, int]]:
    """Every line of the original a unified *diff* removes, or inserts at,
    that is more than *reach* lines from the nearest warning line, with its
    distance, once each, in order. Lines inserted in place of removed ones
    are placed at the first line they replace."""
    if not warning_lines:
        return []
    out: dict[int, int] = {}
    old = None
    replaced = None
    for row in diff.splitlines():
        hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+\d+", row)
        if hunk:
            old, replaced = int(hunk.group(1)), None
            continue
        if old is None or row.startswith(("---", "+++")):
            continue
        if row.startswith("-"):
            replaced = old if replaced is None else replaced
            at, old = old, old + 1
        elif row.startswith("+"):
            at = old if replaced is None else replaced
        else:
            old, replaced = old + 1, None
            continue
        distance = min(abs(at - w) for w in warning_lines)
        if distance > reach:
            out.setdefault(at, distance)
    return sorted(out.items())
