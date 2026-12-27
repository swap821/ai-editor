"""The scout: from the operator's words to the files that must change (plan step 18,
2026-12-27).

They say "the doorbell should show 5 lines, not 3" and never which file that is. The scout
finds it the way a programmer does. It reads the list of GAGOS's files, each with what it
says about itself and the names in it, and says which words it expects to stand in the
code. GAGOS searches for them here, on the laptop. From the lines found the scout chooses,
or looks again, at most three times. When the words fit two different things it asks which
one is meant instead of guessing.

To the operator's own Claude plan go, through its filters, what they wrote, the list and
the lines found, which are GAGOS's public code. The list numbers the files, because the
filter takes a path for something private.

The tests that would notice the change are named by GAGOS itself (:meth:`Code.tests_of`):
almost every text and number here is held by a test, and a writer who is not given it can
only fail. Of GAGOS's own missions until 2026-12-22, 19 of 38 with a test among their files
were completed, and 3 of 13 without one.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import count, groupby
from pathlib import Path
from typing import Any

from aios.application.intelligence.gateway import GovernedAdvisoryCompletionClient
from aios.core.web_reader import LIST, WORDS, form
from aios.domain.capabilities.envelope import is_test_file
from aios.maintenance.python_static import tracked_files
from aios.operations.operator_jobs import Found, changeable

#: Who reads the long list, and who chooses unless ``config.PLAN_JOB_MODEL`` names
#: another. Measured on 27 December on wishes it had not seen: choosing itself it named the
#: right file for 13 of 18, with Opus choosing for 15 of 15.
READS = "claude-sonnet-5-5"
#: ``(model, rules, prompt, form)`` to the filled-in form.
Ask = Callable[[str, str, str, dict[str, Any]], dict[str, Any]]

_FOLDERS = ("aios", "tools", "frontend/src")
_CODE = (".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".css")
_LOOKS = 3
#: Of a file in the list: its first sentence, and the names it defines.
_SENTENCE_CHARS, _NAMES_CHARS = 140, 320
_OWN_WORD = re.compile(r"[A-Za-z][\w-]{3,}")
_WHAT = "What should be different when it is done?"
#: A word that stands in more files than this says nothing about where to look.
_EVERYWHERE = 40
_SHOWN_FILES, _SHOWN_LINES, _LINE_CHARS, _SHOWN_CHARS = 14, 60, 150, 60_000

_WHO = (
    "GAGOS is a personal assistant on its owner's Windows laptop: a Python backend (aios, "
    "tools) and a React face (frontend > src). "
)
_READ_RULES = (
    "You find which files of GAGOS must change for a job. "
    + _WHO
    + "You get the owner's "
    "words and the list of its files, each with the first sentence it says about itself; "
    "it does not say everything.\n"
    "job: what the owner wants, as one short instruction for a programmer, in plain "
    "English: what is different afterwards, not how to do it. It is published, so nothing "
    "private is in it.\n"
    "maybe: up to eight files that may have to change, by their numbers.\n"
    "words: up to eight short strings you expect to stand in the code that must change: a "
    "text shown on the screen, a name in the code, a constant. They are searched for in "
    "every file.\n"
    "If the words are not about GAGOS itself (a script, a text, a question about the "
    'world), about is "outside" and the lists are empty. If they are about GAGOS but you '
    "cannot tell what should change, question is what you need to know, in one short "
    "sentence."
)
_NUMBERS = {"type": "array", "items": {"type": "integer"}}
_READ_FORM = form(
    about={"type": "string", "enum": ["gagos", "outside"]},
    job=WORDS,
    maybe={**_NUMBERS, "maxItems": 8},
    words={**LIST, "maxItems": 8},
    question=WORDS,
)
_CHOOSE_RULES = (
    "You choose which files of GAGOS must change for a job. "
    + _WHO
    + "You get the job "
    "and lines of its code in which words of the job were found, with their line numbers.\n"
    "files: the one to three files that must change, by their numbers, the most important "
    "first: where the thing is decided or drawn, not where it is only passed on or used. "
    "Name as few as do the job. Never a test.\n"
    "done_when: how one sees that it is done, in one sentence.\n"
    "sure: whether these lines show that it is there.\n"
    "When you are not sure, say what to look at next: read, up to three files by their "
    "numbers, to see their constants and functions; words, up to six more strings to "
    "search for in every file.\n"
    "question: only when the owner's words fit two different things in the code: ask which "
    "one they mean, in one short plain sentence without file names or code. Else empty."
)
_CHOOSE_FORM = form(
    files={**_NUMBERS, "maxItems": 3},
    done_when=WORDS,
    sure={"type": "boolean"},
    read={**_NUMBERS, "maxItems": 3},
    words={**LIST, "maxItems": 6},
    question=WORDS,
)

_JS_NAME = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function|class|const|let|interface|type)\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_CSS_NAME = re.compile(r"^\.([\w-]+)", re.MULTILINE)
#: A line that says what a file holds: a constant, a function, a class, a component.
_OUTLINE = re.compile(
    r"(?:export )?(?:default )?(?:async )?(?:def |class |function |const [A-Z_]{3,}\b"
    r"|[A-Z][A-Z0-9_]{3,}\b.*=|const \w+ = (?:\(|async|use|\{))"
)


@dataclass(frozen=True)
class Asks:
    """The words fit two things, or none: what the scout needs to know."""

    question: str


#: What the scout answers. None: the words are not about GAGOS itself.
Answer = Found | Asks | None


def _python(text: str) -> tuple[str, list[str]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return "", []
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names += [t.id for t in targets if isinstance(t, ast.Name)]
    return ast.get_docstring(tree) or "", names


def _script(text: str) -> tuple[str, list[str]]:
    block = re.search(r"/\*\*?(.*?)\*/", text[:6000], re.DOTALL)
    lines = re.match(r"(?:\s*//[^\n]*\n)+", text)
    said = block[1] if block else lines[0] if lines else ""
    return re.sub(r"^\s*(?://|\*)\s?", "", said, flags=re.MULTILINE), []


def _in_short(rel: str, text: str) -> str:
    """What a file says about itself, and the names it defines, the settings first."""
    said, names = _python(text) if rel.endswith(".py") else _script(text)
    if not rel.endswith(".py"):
        names = (_CSS_NAME if rel.endswith(".css") else _JS_NAME).findall(text)
    first = re.split(r"(?<=[.!?])\s", " ".join(said.split()), maxsplit=1)[0]
    names = [
        n for n in dict.fromkeys(names) if n not in ("logger", "router", "__all__")
    ]
    names.sort(key=lambda name: not name.strip("_").isupper())
    held = ", ".join(names)
    if len(held) > _NAMES_CHARS:
        held = held[:_NAMES_CHARS].rpartition(",")[0]
    sentence = f": {first[:_SENTENCE_CHARS]}" if first else ""
    return f"{rel.rpartition('/')[2]}{sentence}" + (f" [{held}]" if held else "")


def _search(texts: Iterable[list[str]], word: str) -> dict[int, list[int]]:
    """The files that hold *word*, by number, each with its lines: as it is written, and
    where nothing holds it so, in any case."""
    for fold in (False, True):
        want = word.lower() if fold else word
        hits = {}
        for number, lines in enumerate(texts, 1):
            found = [
                i
                for i, line in enumerate(lines)
                if want in (line.lower() if fold else line)
            ]
            if found:
                hits[number] = found
        if hits:
            return hits
    return {}


def _holds_code(rel: str) -> bool:
    if "/tests/" in rel or is_test_file(rel) or rel.endswith("__init__.py"):
        return False
    return rel.endswith(_CODE)


def _folder_first(rel: str) -> tuple[str, str]:
    folder, _, name = rel.rpartition("/")
    return folder, name


def _stem(rel: str) -> str:
    """A file's name without its kind: ``statusQuestion.test.js`` and
    ``test_statusquestion.py`` have the same."""
    name = re.sub(r"(?:\.test)?\.[cm]?[jt]sx?$|\.py$", "", rel.rpartition("/")[2])
    return name.removeprefix("test_").lower()


def _naming(rel: str) -> str:
    """How another file names *rel*, as a pattern."""
    if rel.endswith(".py"):
        package, _, name = rel[:-3].replace("/", ".").rpartition(".")
        package = re.escape(package)
        return (
            rf"\b{package}\.{name}\b"
            rf"|from {package} import (?:\([^)]*|[^\n]*)\b{name}\b"
        )
    name = re.sub(r"\.[cm]?[jt]sx?$", "", rel.rpartition("/")[2])
    return rf"/{re.escape(name)}(?:\.[cm]?[jt]sx?)?['\"]"


class Code:
    """GAGOS's own files, as the scout sees them: a numbered list, and what was found."""

    def __init__(self, root: Path) -> None:
        listed = tracked_files(root, *_FOLDERS)
        self.root = root
        self.names = sorted(filter(_holds_code, listed), key=_folder_first)
        whole = [
            (root / rel).read_text(encoding="utf-8", errors="replace")
            for rel in self.names
        ]
        self.texts = [text.splitlines() for text in whole]
        self.said = [_in_short(rel, text) for rel, text in zip(self.names, whole)]
        self._score: dict[int, float] = {}
        self._lines: dict[int, set[int]] = {}

    def list(self) -> str:
        """Every file by its number, under its folder."""
        out = []
        numbered = enumerate(zip(self.names, self.said), 1)
        for folder, files in groupby(numbered, key=lambda f: _folder_first(f[1][0])[0]):
            out.append(f"\n# {folder.replace('/', ' > ')}")
            out += [f"{number} {said}" for number, (_rel, said) in files]
        return "\n".join(out).strip()

    def look_for(self, words: Iterable[str]) -> bool:
        """Search *words* in every file. Whether anything found so far tells where."""
        for word in dict.fromkeys(w.strip() for w in words):
            hits = _search(self.texts, word) if len(word) >= 3 else {}
            if len(hits) > _EVERYWHERE:
                continue
            for number, lines in hits.items():
                self._score[number] = self._score.get(number, 0) + 1 / len(hits)
                self._lines.setdefault(number, set()).update(lines[:4])
        return bool(self._score)

    def open(self, numbers: Iterable[int]) -> None:
        for number in self.known(numbers):
            self._score[number] = self._score.get(number, 0) + 1
            outline = [
                i
                for i, line in enumerate(self.texts[number - 1])
                if _OUTLINE.match(line)
            ]
            self._lines.setdefault(number, set()).update(outline[:_SHOWN_LINES])

    def known(self, numbers: Iterable[int]) -> list[int]:
        return [n for n in dict.fromkeys(numbers) if 0 < n <= len(self.names)]

    def tests_of(self, files: list[str], words: Iterable[str]) -> list[str]:
        """The tests that would notice a change of *files*, at most two, of those GAGOS
        may change: they name one of the files and hold the most of the *words* that stand
        in it. Where none holds any, the test called after the file."""
        lines = [self.texts[self.names.index(rel)] for rel in files]
        held = "\n".join("\n".join(text) for text in lines)
        words = {w for w in words if len(w) >= 3 and w in held}
        naming = re.compile("|".join(map(_naming, files)))
        theirs = {_stem(rel) for rel in files}
        found = []
        for rel in changeable(self.root):
            if not is_test_file(rel):
                continue
            text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            holds, called = sum(w in text for w in words), _stem(rel) in theirs
            if naming.search(text) and (holds or called):
                found.append((-holds, not called, rel))
        found.sort()
        most = found[0][0] if found else 0
        return [rel for holds, _, rel in found if holds or not most][:2]

    def shown(self, maybe: Iterable[int]) -> str:
        """The files worth a look, *maybe* first, with the lines found in them."""
        best = sorted(self._score, key=lambda n: -self._score[n])[:_SHOWN_FILES]
        out = []
        for number in dict.fromkeys([*self.known(maybe), *best]):
            folder = self.names[number - 1].rpartition("/")[0].replace("/", " > ")
            out.append(f"{number} {self.said[number - 1]} (in {folder})")
            for i in sorted(self._lines.get(number, ()))[:_SHOWN_LINES]:
                line = self.texts[number - 1][i].strip()[:_LINE_CHARS]
                out.append(f"    {i + 1}: {line}")
        return "\n".join(out)[:_SHOWN_CHARS]


def find(
    wish: str, code: Code, ask: Ask, *, chooses: str = READS, before: str = ""
) -> Answer:
    """What the operator's *wish* means for GAGOS's code. *chooses*: the model that
    chooses the files. *before*: what was said just before it, for a wish that points
    back ("make that shorter")."""
    words = f"The owner's words:\n{wish}"
    if before:
        words += f"\n\nWhat was said before, only to understand them:\n{before}"
    prompt = f"{words}\n\nGAGOS's files:\n{code.list()}"
    read = ask(READS, _READ_RULES, prompt, _READ_FORM)
    if read["about"] == "outside":
        return None
    # The operator's own words too: "doorbell" stands in the code and in no name of the
    # list, and asked from the list alone "what is the doorbell?" came back (2026-12-27).
    words = [*read["words"], *_OWN_WORD.findall(wish)]
    if not code.look_for(words) and not read["maybe"]:
        return Asks(read["question"] or _WHAT)
    chosen: dict[str, Any] = {}
    for look in range(1, _LOOKS + 1):
        last = "\n\nThis is the last look: choose now." if look == _LOOKS else ""
        prompt = f"The job:\n{read['job']}\n\nIn the owner's words: {wish}\n\n"
        prompt += f"The files:\n{code.shown(read['maybe'])}{last}"
        chosen = ask(chooses, _CHOOSE_RULES, prompt, _CHOOSE_FORM)
        words += chosen["words"]
        more = chosen["read"] or chosen["words"]
        if chosen["sure"] or chosen["question"] or not more:
            break
        code.look_for(chosen["words"])
        code.open(chosen["read"])
    files = [code.names[n - 1] for n in code.known(chosen["files"])]
    if chosen["question"] or not files:
        return Asks(chosen["question"] or read["question"] or _WHAT)
    files += code.tests_of(files, words)
    return Found(read["job"], tuple(files), chosen["done_when"])


def through_the_gateway(client: Any, *, request_id: str, **who: Any) -> Ask:
    """The questions of one search, each through the one gateway (organ 32), which asks
    the emergency stop first. *client*: the operator's plan; *who*: the gateway's
    ``operator_identity_digest``, ``constitution_digest`` and ``emergency_stop``."""
    asked = count(1)

    def ask(model: str, rules: str, prompt: str, wanted: dict[str, Any]) -> dict:
        class Filled:
            def complete(self, text: str, *, system: str | None = None) -> str:
                return json.dumps(client.in_form(system, text, wanted, model=model))

        governed = GovernedAdvisoryCompletionClient(
            Filled(),
            request_id=f"{request_id}:{next(asked)}",
            target="cloud",
            desired_outcome="which files a job of the operator's must change",
            **who,
        )
        return json.loads(governed.complete(prompt, system=rules))

    return ask
