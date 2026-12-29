"""tools/memory_exam.py: questions to the local chat model about its operator."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aios.application.memory.about_operator import about_operator
from aios.core.llm import OllamaClient
from tools.memory_exam import Kept, exam, is_right


class _Model:
    """A local model that answers by heart and keeps what it was sent."""

    model = "a-local-model"

    def __init__(self, answer: str) -> None:
        self.answer, self.sent = answer, []

    def chat(self, messages, *, max_tokens):
        self.sent.append(messages)
        return {"content": self.answer}


def _store(path: Path) -> Path:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE semantic_facts (subject, predicate, object, status)")
        db.executemany(
            "INSERT INTO semantic_facts VALUES (?, ?, ?, ?)",
            [
                ("operator", "02-tea", "Tea at four.", "active"),
                ("operator-private", "01-name", "Call them Sam.", "active"),
                ("operator", "03-old", "Coffee at nine.", "superseded"),
                ("project", "04-other", "Not about them.", "active"),
            ],
        )
    db.close()
    return path


@pytest.mark.parametrize(
    ("answer", "right"),
    [
        ("No, she only warns.", True),
        ("She only warns, but she has a veto.", False),
        ("I do not know.", False),
    ],
)
def test_a_right_answer_says_the_one_and_never_the_other(answer, right) -> None:
    question = {"right": "warns", "wrong": "veto"}
    assert is_right(question, answer) is right


def test_the_model_reads_the_approved_sentences_as_the_chat_hands_them_over(
    tmp_path: Path,
) -> None:
    db = _store(tmp_path / "memory.db")
    before = db.read_bytes()
    here = OllamaClient(model="a-local-model", host="http://127.0.0.1:11434")
    known = about_operator(Kept(db), "exam", chat_client=here, provider="ollama")
    assert known == ("Call them Sam.", "Tea at four.")

    model = _Model("At four.")
    question = {"name": "tea", "ask": "when is tea?", "right": "four"}
    (result,) = exam([question], known=known, client=model, system="")

    system, asked = model.sent[0]
    assert "- Tea at four." in system["content"]
    assert "Coffee" not in system["content"] and "Not about" not in system["content"]
    assert asked == {"role": "user", "content": "when is tea?"}
    assert result["ok"] and result["answer"] == "At four."
    assert db.read_bytes() == before


def test_a_store_that_is_not_there_is_not_made(tmp_path: Path) -> None:
    with pytest.raises(sqlite3.OperationalError):
        Kept(tmp_path / "none.db").facts_for("operator", principal="exam")
    assert not (tmp_path / "none.db").exists()
