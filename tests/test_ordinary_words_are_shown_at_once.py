"""A reply is shown word by word, and never a piece of a secret (2026-12-27).

The stream held 64 characters back, always, in case a secret begins in them. The
operator's local model writes about five words in three seconds, so each answer began
three seconds after its first word was there. Ordinary words are shown at once now; the
check that held them back still judges the whole text, unchanged.
"""

from __future__ import annotations

import hashlib
import random
import re

import pytest

from aios.application.intelligence import gateway
from aios.runtime.secret_policy import SecretPolicy
from aios.security import secret_scanner

POLICY = SecretPolicy()

#: Made up, in the shapes the scanner knows; put together here, so that no whole one
#: stands in this file.
SECRETS = {
    "openai": "sk-" + "Ab3dE6gH1jK4mN7pQ0sT3vW6yZ9bC2eF5hJ8",
    "anthropic": "sk-ant-api03-" + "Ab3dE6gH1jK4mN7pQ0sT3vW6yZ9bC2eF5hJ8",
    "github": "ghp_" + "Ab3dE6gH1jK4mN7pQ0sT3vW6yZ9bC2eF5hJ8",
    "aws id": "AKIA" + "Q3EGR7T2K9LMZ4XB",
    "aws key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    "slack": "xoxb-" + "123456789012-abcdefGHIJKL",
    "google": "AIza" + "SyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvW",
    "jwt": "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0In0." + "dozjgNryP4J3jVmNHl0w5N",
    "stripe": "sk_live_" + "Ab3dE6gH1jK4mN7pQ0sT3vW6",
    "database": "postgres://gagos:" + "sunshine@db.local/main",
    "weak password": "password: " + "sunshineandrain",
    "spaced password": "secret =   " + "Sommerurlaub",
    "short hex": "api key: ".replace(" ", "_", 1) + "a1b2c3d4",
    "bearer": "Bearer " + "abcdefghijklmnopqrstuvwx",
    "pem": "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADAN\nBgkqhkiG9w0B\n-----END PRIVATE KEY-----",
}
BEFORE = "Of course, here it is for you, as you asked me this morning at 9: "
AFTER = " and that is all I know about it, so please tell me what you need next."


@pytest.fixture(autouse=True)
def quick_fingerprints(monkeypatch) -> None:
    """The real one takes 5 ms for each secret, and these tests hide thousands."""
    monkeypatch.setattr(
        secret_scanner,
        "_fingerprint",
        lambda value: hashlib.sha256(value.encode()).hexdigest()[:8],
    )


def _shown(pieces: list[str]) -> list[str]:
    return list(gateway._redact_stream(iter(pieces), POLICY))


def test_a_word_is_shown_as_soon_as_the_next_one_begins() -> None:
    window = gateway._StructuredTextRedactor(POLICY)
    shown = [(c, "".join(window.feed(c))) for c in "Hello there, how are you today?"]
    assert [text for _, text in shown if text] == [
        "Hello ",
        "there, ",
        "how ",
        "are ",
        "you ",
    ]
    assert window.flush() == ["today?"]


@pytest.mark.parametrize("size", [1, 3, 7, 500])
@pytest.mark.parametrize("name", SECRETS)
def test_a_secret_is_hidden_as_before(name: str, size: int) -> None:
    text = BEFORE + SECRETS[name] + AFTER
    pieces = [text[i : i + size] for i in range(0, len(text), size)]
    shown = "".join(_shown(pieces))
    assert "REDACTED" in shown
    if name == "pem":
        # Until 2026-12-27 its lines passed in small pieces: its end was not there yet.
        assert shown == POLICY.redact_text(text) and "MII" not in shown
    else:
        assert shown == "".join(_as_before(pieces))


@pytest.mark.parametrize("name", SECRETS)
def test_no_piece_of_a_secret_is_shown_early(name: str) -> None:
    """Also when the stream breaks off in the middle of it."""
    whole = BEFORE + SECRETS[name]
    for end in range(len(BEFORE), len(whole) + 1):
        window = gateway._StructuredTextRedactor(POLICY)
        page = "".join("".join(window.feed(c)) for c in whole[:end])
        assert BEFORE.startswith(page) or "<REDACTED:" in page, (end, page)


def test_words_that_announce_a_secret_wait() -> None:
    window = gateway._StructuredTextRedactor(POLICY)
    page = "".join("".join(window.feed(c)) for c in "Now my password is sunshine and ")
    assert page == "Now my "


def test_every_word_the_scanner_listens_for_makes_the_stream_wait() -> None:
    """A word added to the scanner must be added here too."""
    listens = set(secret_scanner._CONTEXT_SECRET_KEYWORDS)
    for name, pattern in secret_scanner._NAMED_PATTERNS:
        if name in ("ASSIGNED_SECRET", "SHORT_SECRET"):
            listens |= set(re.findall(r"[a-z]{4,}", pattern.pattern.split(")")[0]))
    assert {"password", "passwd", "token", "key"} <= listens
    for word in listens:
        assert gateway._ANNOUNCES_A_SECRET.search(f"my {word.capitalize()} is"), word


def test_random_talk_hides_its_secrets_as_before() -> None:
    rng = random.Random(20261227)
    words = (
        "I you we the being said today, maybe not; Good morning! it's well-known "
        "that 7 of 20 steps are done. key monkey capital Author 2026 #999 qwen3.5:9b"
    ).split(" ")
    for _ in range(150):
        parts = [rng.choice(words) for _ in range(rng.randint(3, 40))]
        for secret in rng.sample(sorted(set(SECRETS) - {"pem"}), rng.randint(0, 2)):
            parts.insert(rng.randint(0, len(parts)), SECRETS[secret])
        text = rng.choice([" ", " ", "\n"]).join(parts)
        pieces, at = [], 0
        while at < len(text):
            step = rng.choice([1, 2, 4, 9])
            pieces.append(text[at : at + step])
            at += step
        now, before = "".join(_shown(pieces)), "".join(_as_before(pieces))
        assert now.count("<REDACTED:") == before.count("<REDACTED:"), text
        for secret in SECRETS.values():
            assert _longest_piece(secret, now) <= _longest_piece(secret, before), text
        # A redaction can take the ordinary words beside a secret along. Shown at once,
        # they stay; nothing else differs.
        assert all(_ORDINARY.fullmatch(w) for w in _only_in(now, before)), text


_ORDINARY = re.compile(r"[A-Za-z][a-z'-]*[,;!.]?|[0-9]{1,4}")


def _only_in(now: str, before: str) -> list[str]:
    left = re.sub(r"<REDACTED:\w+:\w+>", " ", before).split()
    more = []
    for word in re.sub(r"<REDACTED:\w+:\w+>", " ", now).split():
        if word in left:
            left.remove(word)
        else:
            more.append(word)
    return more


def _longest_piece(secret: str, page: str) -> int:
    """How many characters of *secret* stand on the page in one piece."""
    best = 0
    for i in range(len(secret)):
        while i + best < len(secret) and secret[i : i + best + 1] in page:
            best += 1
    return best


def _as_before(chunks: list[str]) -> list[str]:
    """The stream until 2026-12-27: 64 characters behind, always."""
    out, carry = [], ""
    for text in chunks:
        carry += text
        if len(carry) <= 64:
            continue
        head, tail = carry[:-64], carry[-64:]
        joint = POLICY.redact_text(carry)
        if joint == POLICY.redact_text(head) + POLICY.redact_text(tail):
            out.append(POLICY.redact_text(head))
            carry = tail
    return [*out, POLICY.redact_text(carry)]
