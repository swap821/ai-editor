"""A marker is longer or shorter than the secret it hides. What comes after it must
still be hidden, or left alone, at its right place."""

from __future__ import annotations

import random
import re

import pytest

from aios.security.secret_scanner import scan_and_redact

_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
#: Far enough that no word of one part lends its meaning to the other.
_BETWEEN = "the quiet river runs past nine old houses and a mill " * 4


def _random(seed: int, size: int) -> str:
    return "".join(random.Random(seed).choices(_LETTERS, k=size))


def _first(seed: int, size: int) -> str:
    """A named secret in a text whose length keeps the scan's steps in line."""
    text = f"ghp_{_random(seed, 36)} " + "x9 " * size + _BETWEEN
    return text + " " * (-len(text) % 5)


def _broken(seed: int) -> str:
    """A secret broken into lines too short for the second pass."""
    lines = [_random(seed * 100 + n, 18) for n in range(3)]
    return "the private key is\n" + "\n".join(lines) + "\nand this ends the note"


@pytest.mark.parametrize("seed", range(12))
def test_a_secret_after_a_marker_is_hidden_at_its_own_place(seed: int) -> None:
    before, after = _first(seed, seed), _broken(seed)
    alone, whole = scan_and_redact(after), scan_and_redact(before + after)
    assert "HIGH_ENTROPY" in alone.findings, "the example must need the third pass"
    assert whole.scrubbed == scan_and_redact(before).scrubbed + alone.scrubbed
    assert whole.scrubbed.endswith("and this ends the note")


def test_several_markers_before_it_do_not_move_it() -> None:
    before = "".join(_first(seed, 0) for seed in range(40, 45))
    after = _broken(7)
    whole = scan_and_redact(before + after).scrubbed
    assert whole == scan_and_redact(before).scrubbed + scan_and_redact(after).scrubbed
    assert len(re.findall("<REDACTED:", whole)) >= 6


def test_the_words_around_a_long_value_are_read_at_its_own_place() -> None:
    value = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    after = f"amazon region: {value} "
    assert "AWS_SECRET_KEY" in scan_and_redact(after).findings
    before = "".join(_first(seed, 0) for seed in range(50, 56))
    assert "AWS_SECRET_KEY" in scan_and_redact(before + after).findings


def test_text_without_a_secret_is_the_same_object() -> None:
    assert scan_and_redact(_BETWEEN).scrubbed is _BETWEEN


def test_nothing_the_scan_marks_stays_readable() -> None:
    """Also when a part of it is hidden already: a visible tail is half a secret."""
    import random
    import string

    from aios.security import secret_scanner

    signs = string.ascii_letters + string.digits + "+/"
    marked = 0
    for seed in range(60):
        rng = random.Random(seed)
        value = "".join(rng.choices(signs, k=63))
        key = "".join(rng.choices(signs, k=40))
        payload = f'aws region {key}\npassword = "{value}"'
        scrubbed = secret_scanner.scan_and_redact(payload).scrubbed
        for begins, ends, _ in secret_scanner._sliding_window_entropy_scan(payload):
            marked += 1
            part = payload[begins:ends]
            pieces = {part[i : i + 8] for i in range(len(part) - 7)}
            assert not [piece for piece in pieces if piece in scrubbed], seed
    assert marked > 20
