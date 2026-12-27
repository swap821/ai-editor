"""GAGOS's self-critic: goals for its own code from its own evidence
(2026-12-07, step 3 of the colony order the operator agreed).

GAGOS already takes goals on itself without a model (aios.operations.
self_goals: a file refused for its size becomes a goal). The self-critic is the
first model that reads GAGOS's own evidence and says what to change: its hour
logs, its ledger's refusals, its self-model and its doorbell's CI findings.
What keeps it honest is mechanical, here, with no model:

* **Evidence only.** Every line it may read is numbered (E1, E2, ...) and
  passed through the egress law before it is shown, so what it quotes is what
  it saw; a line said twice is shown once.
* **It quotes the line.** Each goal cites evidence ids and quotes, character
  for character, at least :data:`MIN_QUOTE` characters of one line it cites.
  A quote found in none of them refuses the goal.
* **Few goals, named files.** At most :data:`GOALS_PER_DAY` a day, over one to
  :data:`MAX_FILES` files it names as the evidence does (a file name, or
  folder/name), each resolved to exactly one file it may change, or refused.

Its goals then go the way every goal goes (the clerk, the council, the
operator's envelope, the review, the sandbox, his merge), and it is measured by
the fixes he merges: :func:`outcomes`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

#: Who sets the self-critic's goals, in the ledger's ``said_by``.
SAID_BY = "GAGOS's self-critic"
#: The most goals the self-critic sets in one UTC day.
GOALS_PER_DAY = 2
#: The shortest quote that counts as quoting a line.
MIN_QUOTE = 24
#: The most files one goal may name.
MAX_FILES = 3
#: The most evidence lines shown, and how long one line may be.
MAX_EVIDENCE = 80
MAX_LINE = 320
#: A goal's words: long enough to be a goal, short enough to stay one. The critic is
#: told less than what is taken: its best goal of 2026-12-27, for the operator's failed
#: request, had 764 characters and was lost, because nobody had told it any number.
MIN_GOAL, MAX_GOAL = 20, 900
TOLD_GOAL = 600

CRITIC_SYSTEM = (
    "You are GAGOS's self-critic. GAGOS is an AI system that changes its own "
    "code every hour through writers, a reviewer, a sandbox and its operator's "
    "merge. You read ONLY the evidence you are given: numbered lines (E1, E2, "
    "...) from GAGOS's own hour logs, its ledger, its self-model and its CI "
    "watch. Find at most {goals} problems in how GAGOS works that a change to "
    "one to {files} files of its code would fix, the ones the evidence shows "
    "most often or doing most harm, and give each as a goal a writer can carry "
    "out, in at most {length} characters. Rules: cite the evidence ids that show the "
    "problem; quote, exactly "
    "and character for character, at least {quote} characters of one line you "
    "cite; name the files to change as the evidence or the list of what GAGOS "
    "may change names them (a file name, or folder/name), never a full path; "
    "only files that list allows; no two of your goals name the same file "
    "(work on a file waits for its merge). GAGOS's laws are its operator's, never a "
    "goal's: its privacy filter and secret scanner (what they redact or "
    "scrub), its egress law, its envelope, its gates (the review, the "
    "sandbox, approval, his merge) and your own limits. Never set a goal that "
    "loosens, narrows, bypasses or works around one; trouble a law causes is "
    "his to weigh, not yours to fix. Never invent evidence, files or "
    "causes. If no line shows a problem a code change would fix, give no "
    'goals. Answer with JSON only: {{"goals": [{{"goal": "...", "evidence": '
    '["E3"], "quote": "...", "files": ["name.py"]}}]}}'
).format(goals=GOALS_PER_DAY, files=MAX_FILES, quote=MIN_QUOTE, length=TOLD_GOAL)

#: Where the lines about the operator's own requests come from.
THEIRS = "operator's requests"
#: The first question, asked alone (2026-12-27). Among 40 other lines the critic saw
#: the operator's failed request and still chose a lint warning, with a rule in its
#: prompt that put them first: so the order is kept here, not asked for.
THEIRS_SYSTEM = CRITIC_SYSTEM + (
    " This time every line is a request of GAGOS's operator that failed, or that "
    "kept them waiting: after how many seconds it reached each station, the words "
    "it ended with, and the files that write these words. Nothing GAGOS could "
    "change matters more. Give the goal whose change would have brought them an "
    "answer, or brought it sooner. A longer time limit is no cure for slowness."
)

#: What a line says when it reports trouble, in an hour log.
_TROUBLE = re.compile(
    r"refus|fail|error|traceback|exception|could not|cannot|can't|unavailable|"
    r"timed out|time out|no answer|gave no verdict|not ready|stale|broke|"
    r"missing(?!-)|denied|limit",
    re.IGNORECASE,
)
#: What a line says when it reports success, whatever else it mentions: a
#: reviewer's ACCEPT quotes the code ("the replay fails to finish"), and a
#: passed proposal names its rule (gagos/missing-test). Seen in the first
#: preview on the live logs, 2026-12-07: 16 of 30 log lines were successes.
_CALM = re.compile(r"\bACCEPT\b|\bPASSED\b")
#: A log line's own timestamp, which says nothing about the trouble.
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+(?:[+-]\d{2}:\d{2}|Z)?\s*")
#: Ids, digests and counts: two lines differing only in these say the same
#: thing ("refused (55 in 7 days ...)" one hour, "(56 in 7 days ...)" the next).
_VOLATILE = re.compile(
    r"\b(?:p|t|gd|task|mission)-[0-9a-f]{6,}\b|\b[0-9a-f]{8,64}\b|\d+"
)


class CriticRefused(ValueError):
    """A self-critic's answer, or one of its goals, GAGOS does not take."""


@dataclass(frozen=True)
class Evidence:
    eid: str
    source: str
    text: str


@dataclass(frozen=True)
class CriticGoal:
    goal: str
    evidence: tuple[str, ...]
    quote: str
    files: tuple[str, ...]


def _one_line(text: Any) -> str:
    return " ".join(str(text).split())


def _same(text: str) -> str:
    return _VOLATILE.sub("#", _STAMP.sub("", text)).lower()


def trouble_lines(lines: Iterable[str], *, limit: int = 30) -> list[str]:
    """The lines of an hour log that report trouble, without their timestamps,
    each said once (its latest), the latest *limit*."""
    latest: dict[str, str] = {}
    for line in lines:
        text = _one_line(_STAMP.sub("", str(line))).removeprefix("- ")
        if text and _TROUBLE.search(text) and not _CALM.search(text):
            key = _same(text)
            latest.pop(key, None)
            latest[key] = text
    return list(latest.values())[-limit:]


def evidence_pack(
    sources: Sequence[tuple[str, Iterable[str]]],
    *,
    redact: Callable[[str], str],
    limit: int = MAX_EVIDENCE,
) -> list[Evidence]:
    """Every line of *sources* (``(source, lines)``, in order), as the critic
    will be shown it: *redact*-ed (the egress law of its route), on one line,
    cut at :data:`MAX_LINE`, numbered, each said once, at most *limit*."""
    out: list[Evidence] = []
    seen: set[str] = set()
    for source, lines in sources:
        for line in lines:
            text = _one_line(redact(_one_line(line)))[:MAX_LINE]
            key = _same(text)
            if not text or key in seen:
                continue
            seen.add(key)
            out.append(Evidence(f"E{len(out) + 1}", source, text))
            if len(out) >= limit:
                return out
    return out


def critic_prompt(
    evidence: Sequence[Evidence],
    scope: Sequence[str] = (),
    operator: Sequence[str] = (),
) -> str:
    """The evidence as the critic reads it, what it may change (*scope*:
    files or folders, as the egress law leaves their names), and what its
    operator approved about themselves (*operator*), to weigh what matters. The first live
    critic (2026-12-07), shown evidence alone, set no goal: the fixes its
    evidence called for were in files it was never named."""
    lines = [f"{e.eid} [{e.source}] {e.text}" for e in evidence]
    where = (
        "\n\nWhat GAGOS may change (its operator's envelope); a goal's files "
        "must be among these:\n" + "\n".join(scope)
        if scope
        else ""
    )
    who = (
        "\n\nWhat GAGOS's operator says about themselves, to weigh what matters to "
        "them. It is private: it is no evidence, and no goal repeats it:\n"
        + "\n".join(f"- {sentence}" for sentence in operator)
        if operator
        else ""
    )
    return (
        "GAGOS's own evidence, numbered:\n\n"
        + "\n".join(lines)
        + where
        + who
        + f"\n\nGive at most {GOALS_PER_DAY} goals, as JSON only, following "
        "your rules."
    )


def name_index(files: Iterable[str]) -> dict[str, str]:
    """Each file's names the critic may use, to the file: its full path, and
    its name or folder/name when no other file of *files* has it."""
    every = sorted({str(f).replace("\\", "/") for f in files})
    counts: dict[str, int] = {}
    for rel in every:
        parts = rel.split("/")
        for depth in (1, 2):
            if len(parts) >= depth:
                shown = "/".join(parts[-depth:])
                counts[shown] = counts.get(shown, 0) + 1
    index = {rel: rel for rel in every}
    for rel in every:
        parts = rel.split("/")
        for depth in (1, 2):
            shown = "/".join(parts[-depth:])
            if len(parts) >= depth and counts.get(shown) == 1:
                index.setdefault(shown, rel)
    return index


def parse_goals(answer: str) -> list[dict[str, Any]]:
    """The goals in the critic's answer: its JSON object, fenced or not."""
    text = str(answer or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise CriticRefused("its answer holds no JSON object")
    try:
        data = json.loads(text[start : end + 1])
    except ValueError as exc:
        raise CriticRefused(f"its answer is not JSON: {exc}") from exc
    goals = data.get("goals") if isinstance(data, dict) else None
    if not isinstance(goals, list) or not all(isinstance(g, dict) for g in goals):
        raise CriticRefused('its answer has no list of "goals"')
    return goals


#: The words of a law that bounds GAGOS and is its operator's alone, and of
#: loosening one. The first live critic under the widened envelope
#: (2026-12-07) set "Reduce the privacy scanner's false positives ...": a goal
#: against his egress law, which GAGOS works within, never around.
_LAW = (
    r"privacy|scanner|scrub\w*|redact\w*|egress|secrets?|credentials?|"
    r"envelopes?|signatures?|approvals?"
)
_LOOSEN = (
    r"reduc\w*|loosen\w*|relax\w*|lower\w*|weaken\w*|bypass\w*|skip\w*|"
    r"disabl\w*|avoid\w*|allow\w*|fewer|narrow\w*|exempt\w*|ignor\w*|"
    r"whitelist\w*|allowlist\w*|false positives?|less strict|work around"
)
_AIMS_AT_LAW = re.compile(
    rf"\b(?:{_LOOSEN})\b[^.;]{{0,80}}?\b(?:{_LAW})\b"
    rf"|\b(?:{_LAW})\b[^.;]{{0,80}}?\b(?:{_LOOSEN})\b",
    re.IGNORECASE,
)


def aims_at_law(goal: str) -> str | None:
    """The words by which *goal* would loosen one of GAGOS's laws (its privacy
    filter and scanner, its egress law, its envelope, approval), or None. It
    errs towards refusing: a refused goal is said, and costs nothing."""
    found = _AIMS_AT_LAW.search(goal)
    return found.group(0) if found else None


def repeats(goal: str, private: Iterable[str]) -> bool:
    """Whether *goal* holds :data:`MIN_QUOTE` characters of a *private* sentence. A
    goal's words are read by others: they end in a pull request."""
    said = _one_line(goal).lower()
    return any(
        own[at : at + MIN_QUOTE] in said
        for own in (_one_line(sentence).lower() for sentence in private)
        for at in range(len(own) - MIN_QUOTE + 1)
    )


def check_goal(
    raw: Mapping[str, Any],
    evidence: Mapping[str, Evidence],
    resolve: Callable[[str], str | None],
    private: Sequence[str] = (),
) -> CriticGoal:
    """One of the critic's goals as GAGOS takes it, or :class:`CriticRefused`
    saying why not: its words, the lines it cites, its quote found in one of
    them, and its files, each resolved to exactly one file."""
    goal = _one_line(raw.get("goal") or "")
    if not MIN_GOAL <= len(goal) <= MAX_GOAL:
        raise CriticRefused(f"its goal is {len(goal)} characters")
    law = aims_at_law(goal)
    if law:
        raise CriticRefused(
            f'it aims at a law that bounds GAGOS ("{law}"): its operator\'s alone'
        )
    if repeats(goal, private):
        raise CriticRefused("it repeats the operator's own words")
    cited = raw.get("evidence")
    if isinstance(cited, str):
        cited = [cited]
    if not isinstance(cited, list) or not cited:
        raise CriticRefused("it cites no evidence")
    ids = tuple(dict.fromkeys(_one_line(c).upper() for c in cited))
    unknown = [i for i in ids if i not in evidence]
    if unknown:
        raise CriticRefused(f"it cites {unknown[0]}, a line it was not shown")
    quote = _one_line(raw.get("quote") or "")
    if len(quote) < MIN_QUOTE:
        raise CriticRefused(
            f"its quote is {len(quote)} characters, fewer than {MIN_QUOTE}"
        )
    if not any(quote in evidence[i].text for i in ids):
        raise CriticRefused("its quote is in none of the lines it cites")
    names = raw.get("files")
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list) or not names:
        raise CriticRefused("it names no file to change")
    if len(names) > MAX_FILES:
        raise CriticRefused(f"it names {len(names)} files, more than {MAX_FILES}")
    files: list[str] = []
    for name in names:
        shown = _one_line(name).replace("\\", "/").strip("/")
        rel = resolve(shown) if shown else None
        if rel is None:
            raise CriticRefused(
                f"it names {PurePosixPath(shown).name or shown or 'a blank name'}, "
                "not one file GAGOS may change"
            )
        if rel not in files:
            files.append(rel)
    return CriticGoal(goal=goal, evidence=ids, quote=quote, files=tuple(files))


def task_text(goal: CriticGoal, evidence: Mapping[str, Evidence]) -> str:
    """The goal as its writers and the council read it: the critic's words,
    then the evidence it quoted and where that came from."""
    cited = ", ".join(f"{i} ({evidence[i].source})" for i in goal.evidence)
    return (
        f"{goal.goal}\n\nWhy, from GAGOS's own evidence ({cited}), quoted by "
        f'its self-critic: "{goal.quote}"'
    )


def outcomes(
    progress: Iterable[Mapping[str, Any]], merged: Iterable[str]
) -> dict[str, int]:
    """What the self-critic's goals came to (*progress*, the ledger's
    ``task_progress``; *merged*, its merged PRs): set, taken by a writer,
    delivered in a PR, and merged by the operator, the measure it is judged
    by."""
    merged = set(merged)
    out = {"set": 0, "taken": 0, "delivered": 0, "merged": 0}
    for task in progress:
        if not str(task.get("said_by") or "").startswith(SAID_BY):
            continue
        out["set"] += 1
        proposal = task.get("proposal") or {}
        if proposal:
            out["taken"] += 1
        url = proposal.get("pr_url")
        if url:
            out["delivered"] += 1
            if url in merged:
                out["merged"] += 1
    return out
