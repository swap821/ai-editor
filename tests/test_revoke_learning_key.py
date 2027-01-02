"""Revoking signs with the operator's key, and only the operator can reach for it."""

from __future__ import annotations

import pytest

from tools import revoke_learning as tool

_SEED = "22" * 32


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """A keystore with the live key; it counts how often it was opened."""
    opened = {"times": 0}

    def open_it() -> dict[str, str]:
        opened["times"] += 1
        return {"AIOS_LEARNING_KEY_LIVE": _SEED}

    monkeypatch.delenv("AIOS_LEARNING_KEY_LIVE", raising=False)
    monkeypatch.setattr(tool.keystore, "default_keystore", open_it)
    monkeypatch.setattr(tool.operator_recover, "_interactive", lambda: True)
    return opened


def test_the_key_comes_from_the_keystore_after_the_word(store: dict[str, int]) -> None:
    assert "live" in tool._signer(lambda _: "revoke").kinds
    assert store["times"] == 1


def test_without_the_word_the_keystore_stays_closed(store: dict[str, int]) -> None:
    assert "live" not in tool._signer(lambda _: "yes").kinds
    assert store["times"] == 0


def test_no_program_can_reach_for_it(
    store: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool.operator_recover, "_interactive", lambda: False)
    assert "live" not in tool._signer(lambda _: "revoke").kinds
    assert store["times"] == 0


def test_a_key_in_the_terminal_is_used_without_a_question(
    store: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIOS_LEARNING_KEY_LIVE", _SEED)

    def never(_: str) -> str:
        raise AssertionError("asked")

    assert "live" in tool._signer(never).kinds
    assert store["times"] == 0
