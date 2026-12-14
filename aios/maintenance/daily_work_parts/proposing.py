"""Proposing: the writers' systems, masking, GAGOS's direction."""

from __future__ import annotations

from typing import TYPE_CHECKING
import difflib
import json
import re
from collections.abc import Callable, Collection, Mapping, Sequence
import dataclasses
from dataclasses import dataclass
from pathlib import Path
from aios.maintenance import daily_work as _dw

if TYPE_CHECKING:
    from aios.maintenance.daily_work import Finding


# --------------------------------------------------------------------- proposing

#: Said to every writer (2026-11-13): the gateway's secret scanner (frozen
#: core) scrubs ``token = <12+ characters>`` and its kin from a model's answer
#: on its way back, code or not. A correct PERF-04 test by GPT-6.1 Terra
#: (gd-dded5807ee) came back with ``const <REDACTED:ASSIGNED_SECRET:...>`` and
#: was refused as unparseable. The names are said in words, never assigned
#: here, so this sentence itself passes the scanners.
SCANNER_NAMES_NOTE = (
    "GAGOS's secret scanner scrubs any line where the word password, passwd, "
    "secret, token, apikey or api_key is given a value of 12 or more "
    "characters, even in code, and the scrubbed answer is refused. So never "
    "give a variable or a property exactly one of those names; use a longer "
    "one, such as retractionToken."
)

PROPOSER_SYSTEM = (
    "You are GAGOS's frontend maintainer. You fix exactly the ESLint warnings "
    "you are given in one file of a React + TypeScript codebase, and nothing "
    "else. Your change must not alter behaviour, rendering, exports, public "
    "names or tests. Never add eslint-disable, @ts-ignore, @ts-nocheck or "
    "@ts-expect-error. Do not reformat, reorder or rename anything you were not "
    "asked to fix. For a react-hooks/set-state-in-effect warning, trace the "
    "synchronous calls from the flagged effect to the state setter, even "
    "through wrappers such as Reflect.apply, and change the state update "
    "itself while preserving the component's behaviour. "
    "Reply with the complete corrected file in ONE fenced code "
    "block and nothing else. " + SCANNER_NAMES_NOTE
)

PYTHON_PROPOSER_SYSTEM = (
    "You are GAGOS's backend maintainer. You fix exactly the ruff warnings you "
    "are given in one Python file of GAGOS's own code, and nothing else. Your "
    "change must not alter behaviour, return values, exceptions raised, public "
    "names or anything other modules import from this file. When you remove an "
    "unused variable, keep any call on its right-hand side whose effect "
    "matters. Never add noqa, type: ignore, nosec or pragma comments. Do not "
    "reformat, reorder or rename anything you were not asked to fix. Reply "
    "with the complete corrected file in ONE fenced code block and nothing else. "
    + SCANNER_NAMES_NOTE
)


def proposer_system(rel: str) -> str:
    return PYTHON_PROPOSER_SYSTEM if _dw.is_python(rel) else PROPOSER_SYSTEM


#: The shape of a placeholder for a span that may not leave the machine (see
#: :func:`mask_lines`): a prefix chosen per file so it never occurs in that file
#: (Codex's review of #566: a fixed ``GAGOSMASK0000`` already in a source file
#: was restored as the private span), then a number. The prefix is the first of
#: ``GAGOSMASKQ_``, ``GAGOSMASKQQ_``, ... the file does not contain: never a
#: random one. A random hex part made a placeholder look like a secret to the
#: secret scanner's entropy test, by chance, and the file could not be sent
#: (2026-11-02: gd-a9f57600cf refused 53 times in 60 maskings).
MASK_TOKEN = re.compile(r"GAGOSMASKQ+_\d{4}")


class MaskingFailed(ValueError):
    """The text could not be masked so that it restores exactly."""


def _middle(line: str, redacted: str) -> tuple[int, int]:
    """The span of *line* between its longest common prefix and suffix with
    *redacted*: everything the redaction touched, in one piece."""
    start = 0
    while start < min(len(line), len(redacted)) and line[start] == redacted[start]:
        start += 1
    end = 0
    while (
        end < min(len(line), len(redacted)) - start
        and line[len(line) - 1 - end] == redacted[len(redacted) - 1 - end]
    ):
        end += 1
    return start, len(line) - end


#: Unchanged text between two redacted spans of one line stays visible when it
#: holds at least this many characters that are not a letter, digit or
#: underscore: `', 'src` between two paths, `, ` between two arguments. Less
#: may be chance: one letter or one space of a private span lined up with one
#: in the scrubbers' marker. No line marker (`[PATH REDACTED]`,
#: `[CREDENTIAL REDACTED]`, `<REDACTED:NAME:hash>`) holds two such characters
#: in a row, so a chance match cannot reach this.
KEEP_NONWORD_MIN = 2
_NONWORD = re.compile(r"\W")


def _hidden_spans(
    body: str, redacted: str, protect: Sequence[tuple[int, int]] = ()
) -> list[tuple[int, int]]:
    """The spans of *body* to hide, given the scrubbers' *redacted* line: one
    span per redacted stretch, with the text the scrubbers left unchanged
    between two stretches kept visible (see :data:`KEEP_NONWORD_MIN`).

    2026-12-06: one placeholder from the first redacted character to the last
    showed the reviewer ``['src/a.css', 'src/b.css']`` as ``['srcGAGOSMASKQ_0000']``,
    a one-item list, and it rejected a correct test twice for "only one path".
    The scrubbers themselves let ``', 'src`` out between the two paths.

    Falls back to the whole changed span (as before) when a span would hide
    nothing the scrubbers changed (their redaction only inserted text there)
    or when a boundary would cut through a placeholder in *protect*."""
    start, stop = _middle(body, redacted)
    if start == stop:  # pure insertion: hide the whole line
        return [(0, len(body))]
    whole = [(start, stop)]
    mid = body[start:stop]
    other = redacted[start : len(redacted) - (len(body) - stop)]
    blocks = difflib.SequenceMatcher(
        None, mid, other, autojunk=False
    ).get_matching_blocks()
    unchanged = [False] * len(mid)
    for a, _b, size in blocks:
        for k in range(a, a + size):
            unchanged[k] = True
    kept = [
        (a, a + size)
        for a, _b, size in blocks
        if len(_NONWORD.findall(mid[a : a + size])) >= KEEP_NONWORD_MIN
    ]
    if not kept:
        return whole
    spans, at = [], 0
    for a, b in kept:
        spans.append((at, a))
        at = b
    spans.append((at, len(mid)))
    for s, e in spans:
        if s >= e or all(unchanged[s:e]):
            return whole
    spans = [(start + s, start + e) for s, e in spans]
    for s, e in spans:
        for p, q in protect:
            if p < s < q or p < e < q:
                return whole
    return spans


def mask_lines(
    text: str, redact: Callable[[str], str], *, rounds: int = 4, min_width: int = 1
) -> tuple[str, dict[str, str]]:
    """Hide what GAGOS's egress scrubbers would redact behind placeholders the
    model must keep: ``(masked text, {placeholder: original})``.

    *redact* is the scrubbers themselves (the oracle), never a copy of their
    patterns. The whole text is redacted (so every exemption sees its real
    context) and compared line by line; on each line that changed, each
    stretch the scrubbers redacted becomes one placeholder, and the text they
    left unchanged between two stretches stays visible (:func:`_hidden_spans`),
    so the model still sees the code around and between them. Repeated until
    the scrubbers change nothing, at most *rounds* times; a later placeholder
    may wrap an earlier one, and :func:`unmask` restores them in reverse.
    Line count never changes, so warning line numbers hold. The caller
    re-checks the whole prompt before sending anything.

    *min_width* starts the placeholder prefix at that many ``Q``s: a task over
    several files masks each file under a prefix of its own, so a placeholder
    moved from one file into another is never restored as the wrong span.
    """
    width = max(1, min_width)
    while f"GAGOSMASK{'Q' * width}_" in text:
        width += 1
    prefix = f"GAGOSMASK{'Q' * width}_"
    mapping: dict[str, str] = {}
    current = text
    for _ in range(rounds):
        redacted = redact(current)
        if redacted == current:
            break
        lines = current.splitlines(keepends=True)
        redacted_lines = redacted.splitlines(keepends=True)
        out = []
        for i, line in enumerate(lines):
            body = line.rstrip("\r\n")
            ending = line[len(body) :]
            if len(redacted_lines) == len(lines):
                other = redacted_lines[i].rstrip("\r\n")
            else:  # a redaction joined lines: judge this line alone
                other = redact(body)
            if other == body:
                out.append(line)
                continue
            # An earlier round's placeholders: no span may cut through one.
            placed = [m.span() for m in re.finditer(re.escape(prefix) + r"\d{4}", body)]
            pieces, at = [], 0
            for start, stop in _hidden_spans(body, other, placed):
                token = f"{prefix}{len(mapping):04d}"
                mapping[token] = body[start:stop]
                pieces.append(body[at:start] + token)
                at = stop
            out.append("".join(pieces) + body[at:] + ending)
        current = "".join(out)
    if mapping and unmask(current, mapping, masked=current) != text:
        raise MaskingFailed("masking does not restore the file exactly")
    return current, mapping


def unmask(
    text: str, mapping: Mapping[str, str], *, masked: str, repeat: bool = False
) -> str:
    """Restore the placeholders in the model's answer. The answer may drop a
    placeholder (its line was removed) but never invent or duplicate one.
    Only this mask's placeholders count: text that merely looks like one, in
    the file itself, is left alone.

    With *repeat*, a known placeholder may appear more often than in *masked*:
    a module's first test, or an operator's task (2026-11-14), reuses its
    values, each already in the repository, and shown to the reviewers under
    the same mask again. Nothing more leaves the machine: the placeholder is
    what is sent, and it is restored here. Invented ones are refused all the
    same."""
    if not mapping:
        return text
    prefix = next(iter(mapping))[:-4]
    for token in set(re.findall(re.escape(prefix) + r"\d{4}", text)):
        if token not in mapping:
            raise _dw.ProposalRefused(f"the answer invents the placeholder {token}")
        if not repeat and text.count(token) > masked.count(token):
            raise _dw.ProposalRefused(f"the answer duplicates the placeholder {token}")
    for token in reversed(list(mapping)):  # later ones may wrap earlier ones
        text = text.replace(token, mapping[token])
    return text


def mask_like(
    text: str, mapping: Mapping[str, str], *, prefer: Collection[str] = ()
) -> str:
    """*text* with every span *mapping* hides replaced by its placeholder: how
    a reviewer is shown a new file under the same mask as its module. Where two
    placeholders hide the same text, one in *prefer* is used."""
    # A later placeholder may wrap earlier ones: match what each finally stands for.
    full = {token: unmask(token, mapping, masked=token) for token in mapping}
    order = sorted(full.items(), key=lambda kv: (-len(kv[1]), kv[0] not in prefer))
    for token, original in order:
        if original:
            text = text.replace(original, token)
    return text


def mask_aligned(
    text: str, base: str, masked_base: str, mapping: Mapping[str, str]
) -> str:
    """*text*, a proposal for *base*, under *base*'s mask line by line: a line
    the proposal keeps is shown exactly as in the masked original, and a
    changed line takes the placeholders of the line it replaces first.

    Masking the proposal by value alone gave a value the original holds twice
    one placeholder where the original had two, so the reviewer saw changes
    that were never made. On 2026-11-02 a correct two-line fix
    (gd-a9f57600cf) was rejected for class names it never touched."""
    old = base.splitlines(keepends=True)
    new = text.splitlines(keepends=True)
    shown = masked_base.splitlines(keepends=True)
    if not mapping or len(shown) != len(old):
        return mask_like(text, mapping)
    prefix = re.escape(next(iter(mapping))[:-4]) + r"\d{4}"
    out: list[str] = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out.extend(shown[i1:i2])
        elif tag == "replace" and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                near = set(re.findall(prefix, shown[i1 + k]))
                out.append(mask_like(new[j1 + k], mapping, prefer=near))
        else:
            near = set(re.findall(prefix, "".join(shown[i1:i2])))
            out.append(mask_like("".join(new[j1:j2]), mapping, prefer=near))
    return "".join(out)


def project_facts(project_root: Path) -> tuple[str, ...]:
    """True facts about the project that a change's correctness depends on,
    read from its own configuration. Both the proposer and the reviewers see
    them: on 2026-10-30 Codex rightly refused to accept removing `React` from a
    test because nothing it was shown established the JSX runtime."""
    facts = []
    try:
        raw = (Path(project_root) / "frontend" / "tsconfig.json").read_text(
            encoding="utf-8"
        )
        jsx = re.search(r'"jsx"\s*:\s*"([^"]+)"', raw)
    except OSError:
        jsx = None
    if jsx and jsx.group(1) in ("react-jsx", "react-jsxdev"):
        facts.append(
            "JSX uses the automatic runtime (frontend/tsconfig.json compilerOptions.jsx "
            f'= "{jsx.group(1)}"): JSX does not need React in scope.'
        )
    return tuple(facts)


@dataclass(frozen=True)
class Direction:
    """The operator's taste and priorities for GAGOS's work, relayed daily by
    his chief architect (operator, 2026-10-30: "about taste and direction I
    will communicate that with u everyday and u communicate with GAGOS").

    * ``notes`` reach the proposer and both reviewers, as his direction;
    * ``rules``, when given, replace the default rules;
    * ``focus`` path prefixes are worked first; ``avoid`` prefixes never.
    """

    notes: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    focus: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    updated: str | None = None

    def steer(self, work: Sequence[Finding]) -> list[Finding]:
        kept = [f for f in work if not any(f.rel.startswith(a) for a in self.avoid)]
        return sorted(
            kept, key=lambda f: 0 if any(f.rel.startswith(p) for p in self.focus) else 1
        )

    def as_dict(self) -> dict:
        return {
            "notes": list(self.notes),
            "rules": list(self.rules),
            "focus": list(self.focus),
            "avoid": list(self.avoid),
            "updated": self.updated,
        }


def load_direction(path: Path) -> Direction:
    """The direction in force; none on file is no direction, never a guess."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Direction()
    return Direction(
        notes=tuple(str(n) for n in raw.get("notes") or ()),
        rules=tuple(str(r) for r in raw.get("rules") or ()),
        focus=tuple(str(p) for p in raw.get("focus") or ()),
        avoid=tuple(str(p) for p in raw.get("avoid") or ()),
        updated=raw.get("updated"),
    )


def set_direction(path: Path, direction: Direction, *, said: str) -> Direction:
    """Write the direction and append the change to its history, so every
    day's work can be traced to the direction it was given."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamped = dataclasses.replace(direction, updated=_dw._now())
    path.write_text(json.dumps(stamped.as_dict(), indent=2) + "\n", encoding="utf-8")
    with open(path.with_name("direction_history.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({**stamped.as_dict(), "said": said}) + "\n")
    return stamped
