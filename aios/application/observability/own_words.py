"""Keep a diary rewrite only when it stays close to its counted text."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

_NUMBERS = re.compile(
    r"#?[-+]?\d+(?:,\d{3}(?!\d))*(?:[.:]\d+)*(?:[ \t]?[ap]\.?m\b\.?)?", re.I
)
_WORDS = re.compile(r"(?:[\w#./\\-]|(?<=\d),(?=\d{3}(?!\d)))+")
_NUMBER_WORDS = {
    word: str(n)
    for n, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(),
        1,
    )
} | {"once": "1", "twice": "2", "dozen": "12", "hundred": "100", "half": "0.5"}
_SPELLED_NUMBERS = re.compile(r"\b(?:" + "|".join(_NUMBER_WORDS) + r")\b")
_PRESENCE = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        r"\b(?:you|your)\b",
        r"\b(?:i|me|my)\b",
        r"\bClaude\s+Code\b",
        r"\b(?:no|not|none|nothing|never|without)\b|n['’]t\b",
    )
)
_BAD_NEWS = tuple(
    re.compile(rf"\b(?:{stem})\b", re.I)
    for stem in (
        "fail(?:s|ed|ing|ures?)?",
        "broke[n]?|break(?:s|ing)?",
        "rang|rung|ring(?:s|ing)?",
        "refus(?:e[ds]?|ing|als?)",
        "reject(?:s|ed|ing|ions?)?",
        "troubl(?:e[ds]?|ing)",
        "keys?",
        "slept|sleep(?:s|ing)?",
    )
)

#: Who does it: whoever is named first. "You asked me" must not become "I asked you".
_WHO = re.compile(r"\b(?:(you|your)|i|me|my)\b", re.I)

#: What a number counts: "24 times" must not become "24 hours".
_COUNTED = re.compile(
    r"(\d[\d,.:]*)[\s-]+(?:more[\s-]+)?(second|minute|hour|day|week|time)s?\b"
)


def _counted(text: str) -> set[tuple[str, str]]:
    digits = _SPELLED_NUMBERS.sub(lambda m: _NUMBER_WORDS[m[0]], text.lower())
    return {(n.replace(",", ""), what) for n, what in _COUNTED.findall(digits)}


def _numbers(text: str) -> set[str]:
    return {m.replace(",", "").rstrip(".").lower() for m in _NUMBERS.findall(text)}


def keeps_to(fact: str, said: str) -> bool:
    if said.splitlines() != [said] or len(said.strip()) < 8 or len(said) > 220:
        return False
    body = said.strip().rstrip("\"'”’)]")
    if body.endswith((".", "!", "?")):
        body = body[:-1]
    if not any(c.isalpha() for c in body) or re.search(
        r"[!?]|\.(?=[\s\"'”’)]|$)", body
    ):
        return False
    numbers = _numbers(fact)
    if _numbers(said) - numbers:
        return False
    spelled = set(_SPELLED_NUMBERS.findall(fact.lower()))
    if any(
        word not in spelled and _NUMBER_WORDS[word] not in numbers
        for word in _SPELLED_NUMBERS.findall(said.lower())
    ):
        return False
    known = {word.rstrip(".").replace(",", "") for word in _WORDS.findall(fact)}
    for i, raw in enumerate(_WORDS.findall(said)):
        word = raw.rstrip(".").replace(",", "")
        marked = any(c.isupper() for c in (word if i else word[1:])) or any(
            c.isdigit() or c in "_./\\#" for c in word
        )
        if marked and word not in {"I", "GAGOS"} and word not in known:
            return False
    if any(bool(test.search(fact)) != bool(test.search(said)) for test in _PRESENCE):
        return False
    if _counted(said) - _counted(fact):
        return False
    first, now_first = _WHO.search(fact), _WHO.search(said)
    if first and now_first and bool(first[1]) != bool(now_first[1]):
        return False
    bad = [test for test in _BAD_NEWS if test.search(fact)]
    return not bad or any(test.search(said) for test in bad)


def accepted(told: Sequence[Mapping[str, Any]], answer: str) -> dict[str, str]:
    """Pair each numbered answer with the counted text it rewrites."""
    parts = re.split(r"(?m)^[ \t]*([1-9]\d*)[.)][ \t]+", answer.strip())
    if len(parts) == 1 or parts[0].strip():
        raise ValueError("expected numbered sentences")
    by_number: dict[str, str] = {}
    for number, line in zip(parts[1::2], parts[2::2]):
        by_number[number] = "" if number in by_number else line.strip()
    return {
        item["text"]: line
        for i, item in enumerate(told, 1)
        if (line := by_number.get(str(i))) and keeps_to(item["text"], line)
    }


def in_own_words(
    told: Sequence[dict[str, Any]], said: Mapping[str, str]
) -> list[dict[str, Any]]:
    words = []
    for item in told:
        fact = item["text"]
        line = said.get(fact)
        if isinstance(line, str) and keeps_to(fact, line):
            item = {**item, "text": line, "proof": [fact, *item["proof"]]}
        words.append(item)
    return words
