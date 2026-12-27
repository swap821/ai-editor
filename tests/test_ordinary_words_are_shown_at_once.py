"""A reply is shown word by word, and never a piece of a secret (2026-12-27).

The stream held 64 characters back, always, in case a secret begins in them. The
operator's local model writes about five words in three seconds, so each answer began
three seconds after its first word was there. An ordinary word is shown now as soon as
nothing that can still come makes the check hide it. The check itself is unchanged, and
what comes out is the same text as before, character for character.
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


def test_a_word_is_shown_when_no_window_can_reach_it_any_more() -> None:
    """The scanner's widest window, 80 characters, forgives four that are not base64."""
    window = gateway._StructuredTextRedactor(POLICY)
    text, page, first = "Hello there, how are you today? I hope you are well.", "", {}
    for n, c in enumerate(text, 1):
        page += "".join(window.feed(c))
        if page:
            first.setdefault(page.split()[-1], text[:n])
    assert first["Hello"] == "Hello there, how are "
    assert first["there,"] == "Hello there, how are you today?"
    assert page + "".join(window.flush()) == text


def test_the_scanners_window_is_the_one_the_words_wait_for() -> None:
    assert secret_scanner._SLIDE_WINDOW_MIN == 20
    assert secret_scanner._SLIDE_WINDOW_MAX == 80
    assert secret_scanner._SLIDE_BASE64_RATIO == 0.95


@pytest.mark.parametrize("size", [1, 5, 500])
@pytest.mark.parametrize(
    "text",
    [
        "The value Incomprehensible 1234 Telecommunications is the key.",
        "Okorcptixrudwsz 1261 Rgearvtddcukdvsruln is the password",
        "Hgfdsalkjhgtre MIIEvQIBADAN bearer: x",
        "My notes say that wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY is the one.",
        "Qxjzkvbwpomryt\nsaid\r\nwJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY\n\nand",
    ],
)
def test_a_split_secret_that_is_announced_afterwards(text: str, size: int) -> None:
    """Found by a review before this was merged: words were shown that the check hid
    once "key" or "password" came behind them."""
    pieces = [text[i : i + size] for i in range(0, len(text), size)]
    assert "".join(_shown(pieces)) == "".join(_as_before(pieces))


def test_nothing_is_said_twice_when_a_shown_word_is_hidden_after_all() -> None:
    """It cannot happen with the scanner; if it did, the secret still stays hidden."""

    class Strict:
        def redact_text(self, text: str) -> str:
            return text.replace("friend, and the code is x9#tango", "<HIDDEN>")

    window = gateway._StructuredTextRedactor(Strict())
    text = "How are you today, my friend, and the code is x9#tango here, so that is it."
    page = "".join("".join(window.feed(c)) for c in text) + "".join(window.flush())
    assert "tango" not in page and page.count("my friend") == 1
    assert page.endswith("<HIDDEN> here, so that is it.")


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
    text = "Now my password is sunshine and that is it, and I am so glad. "
    page = "".join("".join(window.feed(c)) for c in text)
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
        "that 7 of 20 steps are done. key monkey capital Author 2026 #999 qwen3.5:9b "
        "Incomprehensible Telecommunications 1234 Okorcptixrudwsz Hgfdsalkjhgtre 987"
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
        assert "".join(_shown(pieces)) == "".join(_as_before(pieces)), text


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
