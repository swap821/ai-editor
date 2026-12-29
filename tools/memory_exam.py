"""Does the chat know its operator? Asks the local chat model questions whose answers
follow from the sentences the operator approved, with the beginning of a real chat
(2026-12-29, their word: more sentences, then a test with 20 questions).

    python tools/memory_exam.py questions.json --db data/aios_memory.db

The questions stay outside the repository, because they say what the operator approved.
Each is ``{"name", "ask", "right": pattern, "wrong": pattern or null}``. A pattern only
sorts: every answer is printed, to be read. The store is opened read-only, the questions
are asked one by one without the ones before, and nothing is remembered.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aios.application.intelligence.authenticated_chat import begins_with  # noqa: E402
from aios.application.memory.about_operator import about_operator  # noqa: E402

#: What the chat adds for every message that has no project and no preference.
CONTEXT = {
    "communication_mode": "direct",
    "delegated_authority_summary": (
        "Authenticated conversation reply only; no tool, file, or execution authority."
    ),
    "desired_outcome": (
        "Provide a safe, conversational response to the authenticated operator."
    ),
    "explicit_constraints": [
        "Conversation only; do not claim tool or execution authority."
    ],
}
#: The longest answer that is waited for, in tokens.
ANSWER = 220


class Kept:
    """The approved sentences of a store, as :func:`about_operator` asks for them."""

    def __init__(self, db: Path) -> None:
        self.db = db

    def facts_for(self, subject: str, *, principal: str) -> list[sqlite3.Row]:
        uri = f"file:{self.db.as_posix()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            return db.execute(
                "SELECT predicate, object FROM semantic_facts "
                "WHERE status = 'active' AND subject = ?",
                (subject,),
            ).fetchall()


def is_right(question: dict[str, Any], answer: str) -> bool:
    """Whether *answer* says what a right one says, and nothing a wrong one says."""
    if not re.search(question["right"], answer, re.I):
        return False
    wrong = question.get("wrong")
    return not (wrong and re.search(wrong, answer, re.I))


def exam(
    questions: list[dict[str, Any]], *, known: tuple[str, ...], client: Any, system: str
) -> list[dict[str, Any]]:
    """Each question with its answer, whether it is right, and how long it took."""
    from aios.api.routes.chat import CHAT_SYSTEM_PROMPT

    beginning = begins_with(
        chat_system_prompt=system or CHAT_SYSTEM_PROMPT,
        known=known,
        model=client.model,
        target="local",
    ) + json.dumps(CONTEXT, sort_keys=True)
    results = []
    for question in questions:
        began = time.monotonic()
        said = client.chat(
            [
                {"role": "system", "content": beginning},
                {"role": "user", "content": question["ask"]},
            ],
            max_tokens=ANSWER,
        )
        answer = " ".join(str(said.get("content") or "").split())
        took = round(time.monotonic() - began, 1)
        right = is_right(question, answer)
        results.append({**question, "answer": answer, "ok": right, "took": took})
        print(f"{'right' if right else 'WRONG'} {question['name']} ({took} s)")
        print(f"      {question['ask']}\n      {answer}", flush=True)
    return results


def main(argv: list[str] | None = None) -> int:
    from aios.core.llm import OllamaClient

    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("questions", type=Path)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--only", default="", help="names, with commas between them")
    parser.add_argument("--enough", type=int, default=18)
    args = parser.parse_args(argv)
    only = set(filter(None, args.only.split(",")))
    questions = [
        question
        for question in json.loads(args.questions.read_text(encoding="utf-8"))
        if not only or question["name"] in only
    ]
    client = OllamaClient()
    known = about_operator(Kept(args.db), "exam", chat_client=client, provider="ollama")
    print(f"{len(known)} sentences, {len(questions)} questions, {client.model}")
    results = exam(questions, known=known, client=client, system="")
    right = sum(result["ok"] for result in results)
    words = sum(len(result["answer"].split()) for result in results)
    print(
        f"{right} of {len(results)} right by the patterns; "
        f"{words / max(len(results), 1):.0f} words an answer"
    )
    return 0 if only or right >= args.enough else 1


if __name__ == "__main__":
    raise SystemExit(main())
