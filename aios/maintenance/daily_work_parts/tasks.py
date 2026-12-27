"""Tasks the operator writes, over one file or several."""

from __future__ import annotations

from typing import TYPE_CHECKING
import difflib
import re
from collections import Counter
from collections.abc import Collection, Sequence
from pathlib import Path
from aios.maintenance.frontend_static import StaticResult
from aios.maintenance.daily_work_parts.proposing import SCANNER_NAMES_NOTE
from aios.maintenance import daily_work as _dw

if TYPE_CHECKING:
    from aios.maintenance.daily_work import StaticVerdict


# --------------------------------------------------------------------- tasks

#: The writer's instruction for a task the operator wrote (2026-11-03): his
#: change in one file, and nothing around it. The answer has the proposer's
#: form, so :func:`parse_proposal` and :func:`unmask` read it unchanged.
#: How a task's writer answers (2026-11-11): exact edits, not whole files, so a
#: file of any size can be worked on and nothing the edits do not name can
#: change. :func:`parse_edits` applies them; an answer with no edit block is
#: still read as a whole file in one fenced block, as before. One line, like
#: every writer's instruction: on Windows ``claude`` is a .cmd launcher and
#: cmd.exe cuts its ``--system-prompt`` argument at the first line break.
EDIT_FORMAT = (
    "Reply with edits, not the whole file. Each edit is: a line <<<<<<< SEARCH, "
    "then lines copied EXACTLY from the file (enough to match ONE place), then a "
    "line =======, then the lines that replace them, then a line >>>>>>> REPLACE. "
    "Edits apply in order, each to the file as the ones before left it. Copy the "
    "SEARCH lines character for character, with their indentation; keep each "
    "edit small. Write nothing outside the edits."
)

#: What every writer is told of the tests it writes (2026-12-15): the rule its
#: reviewers hold each test to (:data:`TEST_INTENT`, :data:`TASK_TEST_INTENT`),
#: which no writer had been told. GAGOS's self-critic found new tests rejected
#: because their names left out what they asserted (its goal gt-b3f3b15623,
#: let run by the operator; the mission's writer rightly found it could not
#: reach these prompts from the file the goal named).
_TEST_WRITING = (
    "Any test you add or change says in its name what its assertions check: "
    "one behaviour per test, so split a test rather than let it assert "
    "something its name leaves out. Every test asserts something, and asserts "
    "nothing the code's own comments and documentation rule out"
)
#: For a first test: its reviewer reads :data:`TEST_INTENT`.
TEST_WRITING_NOTE = _TEST_WRITING + "."
#: For a task's writer: its reviewers read :data:`TASK_TEST_INTENT`, where the
#: operator's words may ask for the behaviour a test pins.
TASK_TEST_WRITING_NOTE = (
    _TEST_WRITING + ", unless the operator's task asks for exactly that behaviour."
)

TASK_SYSTEM = (
    "You are GAGOS's frontend maintainer. The operator has asked for one change "
    "to one file of a React + TypeScript codebase. Make exactly that change and "
    "nothing else: keep everything else in the file as it is, and do not "
    "reformat, reorder or rename anything the task does not need changed. Your "
    "change must add no ESLint warning or error. Never add eslint-disable, "
    "@ts-ignore, @ts-nocheck or @ts-expect-error. If the task cannot be done "
    "in this file alone, reply with no edit at all. "
    + TASK_TEST_WRITING_NOTE
    + " "
    + SCANNER_NAMES_NOTE
    + " "
    + EDIT_FORMAT
)

PYTHON_TASK_SYSTEM = (
    "You are GAGOS's backend maintainer. The operator has asked for one change "
    "to one Python file of GAGOS's own code. Make exactly that change and "
    "nothing else: keep everything else in the file as it is, and do not "
    "reformat, reorder or rename anything the task does not need changed. Keep "
    "every public name other modules import from this file. Your change must "
    "add no ruff warning or error. Never add noqa, type: ignore, nosec or "
    "pragma comments. If the task cannot be done in this file alone, reply "
    "with no edit at all. "
    + TASK_TEST_WRITING_NOTE
    + " "
    + SCANNER_NAMES_NOTE
    + " "
    + EDIT_FORMAT
)


#: What a writer is told of a style file.
STYLE_RULE = (
    "A .css file keeps the operator's palette: take its colours from the var(--...) names "
    "in use, never write one out again, and never animate a painted property (box-shadow, "
    "border, background, top, left) on an element with backdrop-filter."
)


def task_system(rel: str) -> str:
    if rel.endswith(".css"):
        return f"{TASK_SYSTEM} {STYLE_RULE}"
    return PYTHON_TASK_SYSTEM if _dw.is_python(rel) else TASK_SYSTEM


def task_prompt(
    rel: str,
    task_text: str,
    text: str,
    *,
    masked: bool = False,
    facts: Sequence[str] = (),
    briefing: str = "",
) -> str:
    """The task writer's prompt. *task_text* must already be scrubbed; the file
    is named, never its path. *briefing*, already scrubbed, is the local
    clerk's (goal_intake.writer_briefing), when it has briefed the goal."""
    lines = [f"File: {Path(rel).name}", "The operator's task:", task_text]
    if briefing:
        lines += [
            "",
            "The local clerk's briefing (advisory; the operator's task above decides):",
            briefing,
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
    lines += ["", "The file:", "```", text, "```"]
    return "\n".join(lines)


def task_verdict(
    rel: str,
    before_text: str,
    after_text: str,
    before: StaticResult,
    after: StaticResult,
) -> StaticVerdict:
    """The unattended checks of a task's change. Whether it does what the
    operator asked is the reviewer's to say; these only keep the file sound:
    it parses, no rule's count of warnings and errors rises over the base, no
    disable comment is added or moved (and no change touches code one
    silences), and it changes something. No reach check and no bound on the
    lines: a task is not a lint fix. Nothing the model wrote is executed."""
    if after_text == before_text:
        # The writer is told to return the file unchanged when the task needs
        # more than this one file.
        return _dw.StaticVerdict(
            False,
            "the writer returned the file unchanged: the task may need more than "
            "this one file",
        )
    changed = _dw._changed_lines(_dw.unified_diff(rel, before_text, after_text))
    if after.parse_errors:
        return _dw.StaticVerdict(
            False, f"the proposal does not parse: {after.parse_errors[0]}", changed
        )
    was = Counter(m.rule for m in before.messages)
    now = Counter(m.rule for m in after.messages)
    new = {rule: now[rule] - was[rule] for rule in now if now[rule] > was[rule]}
    if new:
        return _dw.StaticVerdict(
            False,
            f"the proposal adds {_dw.linter_of(rel)} messages: "
            + ", ".join(f"{rule} +{n}" for rule, n in sorted(new.items(), key=str)),
            changed,
        )
    refusal = _dw.silencing_refusal(
        before_text, after_text, before, after, python=_dw.is_python(rel)
    )
    if refusal:
        return _dw.StaticVerdict(False, refusal, changed)
    return _dw.StaticVerdict(True, "parses; nothing new", changed)


#: What a reviewer asks of every test it reads (2026-11-13). A first test for
#: EventThrottler.ts (#665) was accepted because each assertion would pass;
#: one, under a name promising "fires the final call at the trailing edge",
#: asserted the burst's middle call instead -- what the module does, against
#: its own comment ("guarantees the final event in a burst is always
#: executed"). Passing is not enough: a test that pins behaviour its code's
#: documentation rules out makes the defect's fix look like a regression.
TEST_INTENT = (
    "- every test says in its name what its assertions check, and what it "
    "asserts agrees with what the code's own comments and documentation say "
    "it does. A test asserting behaviour the documentation rules out locks a "
    "defect in: if the code does not do what it says, REJECT and name the "
    "defect, so it is fixed and not tested as correct;"
)
#: The same, for a change the operator asked for: his words may ask for the
#: behaviour a test pins, and then they decide.
TASK_TEST_INTENT = (
    "- any test it adds or changes says in its name what its assertions "
    "check, and asserts nothing the code's own comments and documentation rule "
    "out, unless the operator's task asks for exactly that behaviour;"
)


def task_review_prompt(
    rel: str,
    task_text: str,
    before_text: str,
    diff: str,
    *,
    facts: Sequence[str] = (),
) -> str:
    """What each reviewer reads for a task: the operator's words (already
    scrubbed), the file and the change. The same verdict schema as a lint fix."""
    python = _dw.is_python(rel)
    part = "backend (Python; GAGOS's own code)" if python else "frontend"
    linter = "ruff" if python else "ESLint"
    known = (
        [
            "",
            "Facts about this project (from its configuration) and the operator's direction:",
        ]
        + [f"  - {fact}" for fact in facts]
        if facts
        else []
    )
    return "\n".join(
        [
            "You are reviewing a change GAGOS (an AI system) made to its own "
            f"{part} because its operator asked for it in plain words. You are "
            "its reviewer: if you accept, it goes to the operator to merge; if "
            "you reject, it does not ship. Be strict and honest.",
            "",
            "ACCEPT only if ALL hold:",
            "- the change does what the operator's task asks;",
            "- it does only that: nothing else in the file is changed, "
            "reformatted or removed;",
            "- it breaks nothing: behaviour and public names the task did not "
            "ask to change are as before, and nothing is silenced (no disable, "
            "ts-ignore, noqa or type: ignore comments);",
            TASK_TEST_INTENT,
            "- the code is correct and would pass review in this codebase.",
            "Otherwise REJECT, and say exactly why in one or two sentences.",
            f"Automated checks already passed: it parses and adds no {linter} message.",
            "",
            f"File: {Path(rel).name}",
            "The operator's task:",
            task_text,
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


# ------------------------------------------------------- a task over several files

#: The most characters of file text a task over several files may send: the
#: writer returns every file it changes whole, in ONE answer, and an answer holds
#: at most 12,000 tokens (about 36,000 characters at three a token). Thirty
#: thousand leaves room for the labels and for a change that grows the files; a
#: task over more is refused with the number, never cut short. Since 2026-11-11 a
#: task's writer answers with edits, so the bound is what one prompt may carry:
#: the files read, not the files written.
MAX_TASK_TOTAL_CHARS = 240_000
#: The longest file a task may change (2026-11-11): edits, not whole files,
#: come back, so a task reaches files over the whole-file bound.
MAX_TASK_FILE_CHARS = 160_000

#: How a writer labels each file it returns, and how it is told to: the file's
#: index in the task, and its name, never its path.
_FILE_LABEL = re.compile(r"^[ \t#*=_-]*File[ \t]+(\d+)\b[^\n]*$", re.MULTILINE)


def file_label(index: int, rel: str) -> str:
    """The label of file *index* (from 1) of a task: shown to the writer and the
    reviewer, never a path."""
    return f"File {index}: {Path(rel).name}"


def task_files_system(rels: Sequence[str]) -> str:
    """The writer's instruction for a task over several files."""
    kinds = {_dw.is_python(rel) for rel in rels}
    what = (
        "Python files of GAGOS's own code"
        if kinds == {True}
        else "files of a React + TypeScript codebase"
        if kinds == {False}
        else "files of GAGOS's own code, Python and React + TypeScript"
    )
    rules = []
    if False in kinds:
        rules.append(
            "a frontend file must add no ESLint warning or error and never gain "
            "eslint-disable, @ts-ignore, @ts-nocheck or @ts-expect-error"
        )
    if any(rel.endswith(".css") for rel in rels):
        rules.append(STYLE_RULE[0].lower() + STYLE_RULE[1:].rstrip("."))
    if True in kinds:
        rules.append(
            "a Python file must add no ruff warning or error, keep every public "
            "name other modules import from it, and never gain noqa, type: "
            "ignore, nosec or pragma comments"
        )
    return (
        f"You are GAGOS's maintainer. The operator has asked for one change that "
        f"spans several {what}. Make exactly that change and nothing else: keep "
        "everything else in every file as it is, and do not reformat, reorder or "
        "rename anything the task does not need changed. "
        + "; ".join(rules)[:1].upper()
        + "; ".join(rules)[1:]
        + ". For each file you change, write a line `File N: name` exactly as "
        "the file is labelled, then that file's edits. Leave out every file you "
        "do not change. If the task cannot be done in these files, reply with no "
        "edit at all. "
        + TASK_TEST_WRITING_NOTE
        + " "
        + _dw.SCANNER_NAMES_NOTE
        + " "
        + EDIT_FORMAT
    )


def task_files_prompt(
    task_text: str,
    files: Sequence[tuple[str, str]],
    *,
    masked: bool = False,
    facts: Sequence[str] = (),
    briefing: str = "",
    new: Collection[str] = (),
) -> str:
    """The writer's prompt for a task over several files: *task_text* already
    scrubbed, and *files* as ``(rel, text)`` (the text already masked), each
    under its :func:`file_label`; *briefing* as in :func:`task_prompt`. *new*:
    the files the task creates, each said to be new under its label
    (2026-11-15)."""
    lines = ["The operator's task:", task_text]
    if briefing:
        lines += [
            "",
            "The local clerk's briefing (advisory; the operator's task above decides):",
            briefing,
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
            "hide paths or values that may not leave this machine. Each file has "
            "placeholders of its own; keep every placeholder you keep exactly as "
            "written, in the file it is in; never invent one.",
        ]
        if new:
            # Restored on the laptop (task_jobs.reusable_masks, 2026-12-14).
            lines.append(
                "A file that does not exist yet may also use a placeholder of the "
                "other files, exactly as written, where it needs what that "
                "placeholder hides: an import from the same module, say."
            )
    for n, (rel, text) in enumerate(files, 1):
        lines += ["", f"{file_label(n, rel)}"]
        if rel in new:
            lines.append("This file does not exist yet: write the whole of it.")
        lines += ["```", text, "```"]
    return "\n".join(lines)


def parse_task_files(raw: str, originals: Sequence[str]) -> dict[int, str]:
    """The files a writer changed, from its answer to a task over several:
    ``{index from 0: whole file}``, each in its original's line endings and
    final-newline convention. A file left out is unchanged; an answer with no
    fenced block changes nothing. Refused: a block with no ``File N`` label
    before it, a label with no block after it, a label of a file the task does
    not have, a file given twice."""
    out: dict[int, str] = {}
    pending: int | None = None
    at = 0

    def labels(chunk: str) -> None:
        nonlocal pending
        for label in _FILE_LABEL.finditer(chunk):
            if pending is not None:
                raise _dw.ProposalRefused(
                    f"File {pending} is labelled but has no fenced code block"
                )
            pending = int(label.group(1))
            if not 1 <= pending <= len(originals):
                raise _dw.ProposalRefused(
                    f"the answer labels File {pending}; the task has "
                    f"{len(originals)} file(s)"
                )

    for block in _dw._FENCE.finditer(raw or ""):
        labels(raw[at : block.start()])
        if pending is None:
            raise _dw.ProposalRefused(
                "a fenced code block has no `File N` label before it"
            )
        index = pending - 1
        if index in out:
            raise _dw.ProposalRefused(f"File {pending} is given twice")
        out[index] = _dw.parse_proposal(
            f"```\n{block.group(1)}```", original=originals[index]
        )
        pending, at = None, block.end()
    labels((raw or "")[at:])
    if pending is not None:
        raise _dw.ProposalRefused(
            f"File {pending} is labelled but has no fenced code block"
        )
    return out


_EDIT = re.compile(
    r"^<<<<<<< SEARCH[ \t]*\n(.*?)^=======[ \t]*\n(.*?)^>>>>>>> REPLACE[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
_EDIT_MARK = re.compile(
    r"^(?:<<<<<<< SEARCH|=======|>>>>>>> REPLACE)[ \t]*$", re.MULTILINE
)


def is_edit_answer(raw: str) -> bool:
    """Whether a writer answered with edits (2026-11-11) rather than whole files."""
    return re.search(r"^<<<<<<< SEARCH[ \t]*$", raw or "", re.MULTILINE) is not None


def _edits(chunk: str) -> list[tuple[str, str]]:
    """The ``(search, replace)`` pairs of *chunk*, LF-normalised; refused when
    a marker stands outside a complete edit."""
    chunk = chunk.replace("\r\n", "\n")
    pairs, at = [], 0
    for m in _EDIT.finditer(chunk):
        if _EDIT_MARK.search(chunk, at, m.start()):
            raise _dw.ProposalRefused(
                "an edit is not complete: SEARCH, ======= and REPLACE"
            )
        pairs.append((m.group(1), m.group(2)))
        at = m.end()
    if _EDIT_MARK.search(chunk, at):
        raise _dw.ProposalRefused(
            "an edit is not complete: SEARCH, ======= and REPLACE"
        )
    return pairs


#: Said of a line where a writer's copy holds a placeholder for a span the
#: egress scrubbers hide (``GAGOSMASKQ_0003``): the masked text is what it saw.
_PLACEHOLDER = re.compile(r"GAGOSMASKQ+_\d{4}")


def where_search_stops(text: str, search: str) -> str:
    """Where a SEARCH that is not in *text* stops matching it (2026-12-13):
    its first line that is no line of *text* (each compared without trailing
    spaces), and whether that line holds a placeholder; or, when each line is
    there, that they are not there one after another. A writer's answer that
    did not apply was kept nowhere, so the cause of 11 such refusals in 7 days
    (three of them one goal's) could not be read; the refusal now says it."""
    file_lines = text.split("\n")
    lines = {line.rstrip() for line in file_lines}
    stripped = {line.strip() for line in file_lines if line.strip()}
    for k, line in enumerate(search.split("\n"), 1):
        if line.rstrip() in lines:
            continue
        near = line.strip() in stripped
        why = (
            "the file has it with other indentation"
            if near
            else (
                "it holds a placeholder"
                if _PLACEHOLDER.search(line)
                else "no line of the file is this"
            )
        )
        return (
            f"; its line {k} is not a line of the file ({why}): {line.strip()[:120]!r}"
        )
    return "; each of its lines is in the file, but not one after another"


def missed_search(
    raw: str, originals: Sequence[str], *, labelled: bool
) -> tuple[str, str] | None:
    """The first SEARCH of a writer's answer that is not in the text it
    applies to, and that text, as :func:`parse_edits` (one file) or
    :func:`parse_task_edits` (*labelled*, ``File N``) apply them; ``None``
    when every SEARCH is found, or the answer fails another way first
    (2026-12-14: what a mission's writer asked once more is shown)."""
    text = (raw or "").replace("\r\n", "\n")
    if labelled:
        labels = list(_FILE_LABEL.finditer(text))
        ends = [m.start() for m in labels[1:]] + [len(text)]
        chunks = [
            (int(m.group(1)) - 1, text[m.end() : end]) for m, end in zip(labels, ends)
        ]
    else:
        chunks = [(0, text)]
    for i, chunk in chunks:
        if not 0 <= i < len(originals):
            return None
        body = originals[i].replace("\r\n", "\n")
        try:
            pairs = _edits(chunk)
        except _dw.ProposalRefused:
            return None
        for search, replace in pairs:
            found = body.count(search) if search else 1
            if not found:
                return body, search
            if found > 1 or (not search and body):
                return None
            body = body.replace(search, replace, 1) if search else replace
    return None


def nearest_lines(text: str, search: str, *, around: int = 3) -> str:
    """The lines of *text* around the one most like a SEARCH not in it: like
    its first line that is no line of *text*, or its first line with text
    when each is one (2026-12-14). Unnumbered, so a writer shown them copies
    them as they are."""
    lines = text.split("\n")
    have = {line.rstrip() for line in lines}
    quoted = [line for line in search.split("\n") if line.strip()]
    if not quoted:
        return ""
    anchor = next((q for q in quoted if q.rstrip() not in have), quoted[0]).strip()
    best, at = -1.0, None
    for k, line in enumerate(lines):
        if line.strip():
            ratio = difflib.SequenceMatcher(None, anchor, line.strip()).ratio()
            if ratio > best:
                best, at = ratio, k
    if at is None:
        return ""
    return "\n".join(lines[max(0, at - around) : at + around + 1])


def apply_edits(original: str, pairs: Sequence[tuple[str, str]]) -> str:
    """*original* with each ``(search, replace)`` applied in order, each to the
    text the ones before left. A SEARCH must occur exactly once; an empty one
    only in an empty file (a new file's whole text). The original's line
    endings and final-newline convention are kept."""
    crlf = "\r\n" in original
    text = original.replace("\r\n", "\n")
    for n, (search, replace) in enumerate(pairs, 1):
        if not search:
            if text:
                raise _dw.ProposalRefused(
                    f"edit {n} has an empty SEARCH in a file that has text"
                )
            text = replace
            continue
        found = text.count(search)
        if found != 1:
            first = search.strip().splitlines()[0][:80] if search.strip() else ""
            raise _dw.ProposalRefused(
                f"edit {n}'s SEARCH "
                + ("is not in the file" if not found else f"matches {found} places")
                + (f" (it begins {first!r})" if first else "")
                + (where_search_stops(text, search) if not found else "")
            )
        text = text.replace(search, replace, 1)
    return text.replace("\n", "\r\n") if crlf else text


def parse_edits(raw: str, original: str) -> str:
    """A one-file task's answer given as edits: *original* (the text the
    writer saw) with them applied. Refused: no edit, or an edit that does not
    match exactly one place."""
    pairs = _edits(raw or "")
    if not pairs:
        raise _dw.ProposalRefused("the answer has no edit")
    new_text = apply_edits(original, pairs)
    _dw.refuse_scrubbed(new_text, original)
    return new_text


def parse_task_edits(raw: str, originals: Sequence[str]) -> dict[int, str]:
    """A task over several files answered with edits: ``{index from 0: new
    text}`` for each file labelled ``File N`` with edits after it, each applied
    to that file's text as shown. Refused: an edit before any label, a label
    with no edit, a label of a file the task does not have, a file twice."""
    text = (raw or "").replace("\r\n", "\n")
    labels = list(_FILE_LABEL.finditer(text))
    first_label = labels[0].start() if labels else len(text)
    if _edits(text[:first_label]):
        raise _dw.ProposalRefused("an edit has no `File N` label before it")
    out: dict[int, str] = {}
    for k, label in enumerate(labels):
        n = int(label.group(1))
        if not 1 <= n <= len(originals):
            raise _dw.ProposalRefused(
                f"the answer labels File {n}; the task has {len(originals)} file(s)"
            )
        if n - 1 in out:
            raise _dw.ProposalRefused(f"File {n} is given twice")
        end = labels[k + 1].start() if k + 1 < len(labels) else len(text)
        pairs = _edits(text[label.end() : end])
        if not pairs:
            raise _dw.ProposalRefused(f"File {n} is labelled but has no edit")
        out[n - 1] = apply_edits(originals[n - 1], pairs)
        _dw.refuse_scrubbed(out[n - 1], originals[n - 1])
    return out


def task_files_review_prompt(
    task_text: str,
    parts: Sequence[tuple[str, str, str]],
    *,
    facts: Sequence[str] = (),
) -> str:
    """What a reviewer reads for a task over several files: the operator's words
    (already scrubbed), then each changed file as ``(rel, masked original,
    diff)`` under its label. One verdict is asked for the whole change."""
    kinds = {_dw.is_python(rel) for rel, _base, _diff in parts}
    part = (
        "backend (Python; GAGOS's own code)"
        if kinds == {True}
        else "frontend"
        if kinds == {False}
        else "backend and frontend"
    )
    linters = " and ".join(
        name for name, on in (("ruff", True in kinds), ("ESLint", False in kinds)) if on
    )
    known = (
        [
            "",
            "Facts about this project (from its configuration) and the operator's direction:",
        ]
        + [f"  - {fact}" for fact in facts]
        if facts
        else []
    )
    lines = [
        "You are reviewing a change GAGOS (an AI system) made to its own "
        f"{part} because its operator asked for it in plain words. The change "
        f"spans {len(parts)} files and is accepted or rejected as a whole. You "
        "are its reviewer: if you accept, it goes to the operator to merge; if "
        "you reject, it does not ship. Be strict and honest.",
        "",
        "ACCEPT only if ALL hold:",
        "- the change, across the files together, does what the operator's task "
        "asks, and the files agree with one another;",
        "- it does only that: nothing else in any file is changed, reformatted "
        "or removed;",
        "- it breaks nothing: behaviour and public names the task did not ask "
        "to change are as before, and nothing is silenced (no disable, "
        "ts-ignore, noqa or type: ignore comments);",
        TASK_TEST_INTENT,
        "- the code is correct and would pass review in this codebase.",
        "Otherwise REJECT, and say exactly why in one or two sentences.",
        f"Automated checks already passed: every file parses and adds no {linters} message.",
        "",
        "The operator's task:",
        task_text,
        *known,
    ]
    for n, (rel, base, diff) in enumerate(parts, 1):
        lines += [
            "",
            file_label(n, rel),
            "The whole original file:",
            "```",
            base,
            "```",
            "",
            "The proposed change:",
            "```diff",
            diff,
            "```",
        ]
    return "\n".join(lines)
