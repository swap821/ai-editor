"""Asked about itself, GAGOS says what is true (2026-12-23, the 30 days).

It had told its operator that what he types is "deleted, no log", while every
turn is saved on his laptop.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from aios import config
from aios.api import main as api_main
from aios.application.intelligence.about_gagos import (
    LOOK_IT_UP,
    MAKE_IT_A_JOB,
    about_gagos,
)
from aios.core.plan_cli import WEB, PlanCliClient
from aios.core.web_reader import SOURCES

ROOT = Path(__file__).resolve().parents[1]


def test_the_button_it_names_stands_in_the_face_twice() -> None:
    """Beside the message he types, and under an answer."""
    source = (ROOT / "frontend/src/workbench/GagosConversation.jsx").read_text(
        encoding="utf-8"
    )
    said = about_gagos(model="m", target="local")
    for button in (MAKE_IT_A_JOB, LOOK_IT_UP):
        assert source.count(f">{button}</button>") == 2 and button in said


def test_the_reader_the_face_asks_for_is_one_the_plan_serves() -> None:
    helpers = (ROOT / "frontend/src/workbench/gagosChromeHelpers.jsx").read_text(
        encoding="utf-8"
    )
    claude = re.search(r"ASK_CLAUDE = 'plan\.([^']+)'", helpers)[1]
    assert f"LOOK_IT_UP = `${{ASK_CLAUDE}}{WEB}`" in helpers
    assert PlanCliClient(claude_models=(claude,), claude="here").serves(claude + WEB)
    text = (ROOT / "frontend/src/workbench/webAnswer.js").read_text(encoding="utf-8")
    assert f"\\n\\n{SOURCES}\\n" in text, "both sides split at the same line"


def test_it_names_the_model_and_whether_anything_leaves_the_laptop() -> None:
    local = about_gagos(model="qwen3.5:9b", target="local")
    assert "qwen3.5:9b" in local and "The chat stays on the laptop" in local
    # His yes of 2026-12-23, and nothing beyond it.
    assert "takes the last two exchanges along when Claude does the work" in local
    # A chain that may fall over to a cloud model: which one serves is not known.
    cloud = about_gagos(model="qwen3.5:9b", target="cloud")
    assert "may be written by a cloud model" in cloud and "qwen3.5:9b" not in cloud
    assert "leaves the laptop" not in cloud, "it does then"
    for facts in (local, cloud):
        assert "is saved on the laptop" in facts and "never invent" in facts


def test_what_it_says_follows_the_settings(monkeypatch) -> None:
    """It said chats are never deleted; a clean-up removes old ones."""

    def said() -> str:
        return about_gagos(model="m", target="local")

    monkeypatch.setattr(config, "MEMORY_COMPACT_EPISODIC_DAYS", 30.0)
    monkeypatch.setattr(config, "REPLAY_APPROVED_WRITES_ENABLED", False)
    assert "removes chats older than 30 days" in said()
    assert "ask for approval before you change a file." in said()
    monkeypatch.setattr(config, "MEMORY_COMPACT_EPISODIC_DAYS", 0.0)
    monkeypatch.setattr(config, "REPLAY_APPROVED_WRITES_ENABLED", True)
    assert "older than" not in said()
    assert "unless it repeats exactly one the operator approved before" in said()


class Model:
    def __init__(self, host: str) -> None:
        self.host = host
        self.sent: list[list[dict[str, Any]]] = []

    def stream_chat(self, messages, *, tools=None, model=None) -> Iterator[str]:
        self.sent.append(messages)
        yield "ok"


@pytest.fixture()
def ask():
    """Asks the real chat route, signed in; gives back what the model was sent."""
    app = api_main.app
    for other in (
        api_main.get_bedrock_client,
        api_main.get_gemini_client,
        api_main.get_openai_client,
        api_main.get_anthropic_client,
        api_main.get_semantic_indexer,
    ):
        app.dependency_overrides[other] = lambda: None

    def _ask(host: str, *texts: str) -> list[list[dict[str, Any]]]:
        model = Model(host)
        app.dependency_overrides[api_main.get_ollama_client] = lambda: model
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            for text in texts:
                done = client.post("/api/v1/chat", json={"transcript": text})
                assert "event: done" in done.text, done.text
        return model.sent

    try:
        yield _ask
    finally:
        app.dependency_overrides.clear()


def test_the_model_reads_the_facts_of_this_very_turn(ask) -> None:
    ((system, _),) = ask("http://127.0.0.1:11434", "hello")
    assert "The chat stays on the laptop, with one exception" in system["content"]
    ((system, _),) = ask("https://ollama.example.com", "hello")
    assert "Nothing in this conversation leaves" not in system["content"]


def test_the_conversation_really_is_saved(ask) -> None:
    """It says so, so it must be so: on disk, not only in memory."""
    ask("http://127.0.0.1:11434", "remember the blue bicycle")
    with sqlite3.connect(config.MEMORY_DB_PATH) as db:
        saved = db.execute(
            "SELECT role FROM episodic_memory WHERE content = ?",
            ("remember the blue bicycle",),
        ).fetchall()
    assert saved == [("user",)]


def test_what_comes_first_does_not_change_between_turns(ask) -> None:
    """The model server keeps what it has read only while the start of the
    prompt is the same; a digest in it made every turn start over."""
    first, second = ask(
        "http://127.0.0.1:11434", "How does a binary search work?", "Give an example"
    )
    assert first[0] == second[0]


def test_it_says_who_writes_code_and_which_queen_may_stop_a_job(ask) -> None:
    """Asked on 2026-12-29 it said that the local model writes the code of a job, that
    the memory queen may stop one, and that it had "paused all background work"."""
    ((system, _),) = ask("http://127.0.0.1:11434", "hello")
    facts = system["content"]
    assert "written by Claude on the operator's own plan" in facts
    assert "only the security queen stops a job" in facts
    assert "marked red is refused, and there is no way around it" in facts
    assert "You never merge, not even when they ask you to." in facts
    assert "Acting on the internet, such as filling in a form, needs" in facts
    assert "start, pause or stop nothing. Never say that you did." in facts
