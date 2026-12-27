"""The scout (plan step 18, 2026-12-27): from the operator's words to the files that must
change. The models are stand-ins here; on real wishes it named the right file for 15 of
15 it had not seen before."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from aios.core.llm import LLMError
from aios.core.plan_cli import PlanCliClient
from aios.operations import job_scout as js
from aios.operations.operator_jobs import Found

FILES = {
    "aios/bell.py": '"""Rings the doorbell. More about it."""\nLINES_SHOWN = 3\n\n\n'
    "def ring(lines):\n    return lines[:LINES_SHOWN]\n",
    "aios/__init__.py": '"""The package."""\n',
    "aios/core/broken.py": "def (:\n",
    "aios/core/clock.py": "HOUR = 6\nlogger = None\n",
    "frontend/src/Panel.jsx": "// Shows what the bell said.\n// Twice.\n"
    "const SAID = 'Good morning';\nexport default function Panel() {}\n",
    "frontend/src/Panel.test.jsx": "it('says Good morning', () => {});\n",
    "frontend/src/panel.css": "/** How the panel looks. */\n.panel { color: red; }\n",
    "tests/test_bell.py": "from aios.bell import LINES_SHOWN\n",
    "tests/test_doorbell.py": "from aios import (\n    bell,\n    core,\n)\nLINES_SHOWN = 3\n",
    "tests/test_clock.py": "import aios.core.clock as c  # HOUR\n",
    "tests/test_far.py": "LINES_SHOWN = 3\n",
    "tools/notes.md": "LINES_SHOWN\n",
}
#: By their numbers in the list.
BELL, BROKEN, CLOCK, PANEL, CSS = 1, 2, 3, 4, 5


@pytest.fixture()
def code(tmp_path, monkeypatch) -> js.Code:
    for rel, text in FILES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True)
    monkeypatch.setattr(js, "changeable", lambda root: set(FILES))
    return js.Code(tmp_path)


def _read(**said):
    return {
        "about": "gagos",
        "job": "Show five lines.",
        "maybe": [],
        "words": [],
        "question": "",
        **said,
    }


def _chosen(**said):
    return {
        "files": [],
        "done_when": "Five lines are shown.",
        "sure": False,
        "read": [],
        "words": [],
        "question": "",
        **said,
    }


class Model:
    """Answers in turn, and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, model, rules, prompt, form):
        self.asked.append((model, prompt))
        return self.answers.pop(0)


def test_the_list_says_what_each_file_is_and_names_no_path(code) -> None:
    assert code.list() == (
        "# aios\n"
        "1 bell.py: Rings the doorbell. [LINES_SHOWN, ring]\n"
        "\n# aios > core\n"
        "2 broken.py\n"
        "3 clock.py [HOUR]\n"
        "\n# frontend > src\n"
        "4 Panel.jsx: Shows what the bell said. [SAID, Panel]\n"
        "5 panel.css: How the panel looks. [panel]"
    ), "no test, no package file, nothing that is not code"


def test_it_reads_the_list_searches_here_and_chooses(code) -> None:
    model = Model(
        _read(maybe=[CLOCK, 99], words=["LINES_SHOWN", "ab"]),
        _chosen(files=[BELL], sure=True),
    )
    found = js.find(
        "5 lines plz", code, model, chooses="another", before="You: the bell shows 3"
    )
    tests = ("tests/test_bell.py", "tests/test_doorbell.py")
    assert found == Found(
        "Show five lines.", ("aios/bell.py", *tests), "Five lines are shown."
    ), "with the tests that hold the number, named after the file or not"
    (reads, first), (chooses, second) = model.asked
    assert (reads, chooses) == (js.READS, "another")
    assert "5 lines plz" in first and "You: the bell shows 3" in first
    assert "1 bell.py: Rings the doorbell." in first and "return lines" not in first
    assert "3 clock.py" in second, "what it named first is shown, found or not"
    assert "    2: LINES_SHOWN = 3" in second and "    6: return lines[" in second
    assert "Panel" not in second and "last look" not in second


def test_a_word_is_searched_as_written_and_then_in_any_case(code) -> None:
    model = Model(
        _read(words=["good MORNING", "HOUR"]), _chosen(files=[PANEL], sure=True)
    )
    js.find("x", code, model)
    assert "    3: const SAID = 'Good morning';" in model.asked[1][1]
    assert "    1: HOUR = 6" in model.asked[1][1]


def test_it_looks_for_their_own_words_before_it_asks(code) -> None:
    """A whole job tried on 2026-12-27 ended at once: the first model did not know what
    the doorbell is, and nobody had looked."""
    model = Model(
        _read(question="What is the doorbell?"), _chosen(files=[BELL], sure=True)
    )
    found = js.find("doorbell with 5 lines", code, model)
    assert (
        "Rings the doorbell." in model.asked[1][1] and found.files[0] == "aios/bell.py"
    )
    # Neither the model nor the code knows the words: then it asks, after one question.
    unknown = Model(_read(question="What is a zork?"))
    assert js.find("zork 5", js.Code(code.root), unknown) == js.Asks("What is a zork?")


def test_the_tests_that_would_notice_come_along(code, monkeypatch) -> None:
    panel = ["frontend/src/Panel.jsx"]
    assert code.tests_of(panel, ["Good morning"]) == []
    (code.root / "frontend/src/Panel.test.jsx").write_text(
        "import Panel from './Panel';\nit('says Good morning', () => {});\n"
    )
    assert code.tests_of(panel, ["Good morning"]) == ["frontend/src/Panel.test.jsx"]
    # One GAGOS may not change is never named: the whole job would be refused.
    monkeypatch.setattr(js, "changeable", lambda root: {"aios/bell.py"})
    assert code.tests_of(["aios/bell.py"], ["LINES_SHOWN"]) == []


def test_a_word_that_stands_everywhere_says_nothing(code, monkeypatch) -> None:
    monkeypatch.setattr(js, "_EVERYWHERE", 1)
    model = Model(_read(maybe=[CSS], words=["ell"]), _chosen(files=[CSS], sure=True))
    js.find("x", code, model)
    shown = model.asked[1][1].partition("The files:\n")[2]
    assert shown.startswith("5 panel.css") and "\n" not in shown


def test_it_looks_again_at_most_three_times(code) -> None:
    unsure = _chosen(files=[CLOCK], read=[BELL], words=["Good morning"])
    model = Model(_read(maybe=[CLOCK]), unsure, unsure, unsure)
    assert js.find("x", code, model).files == (
        "aios/core/clock.py",
        "tests/test_clock.py",
    ), "no word helped: the test called after the file"
    looks = [prompt for _, prompt in model.asked[1:]]
    assert len(looks) == 3
    assert ["choose now" in look for look in looks] == [False, False, True]
    assert "bell.py" not in looks[0]
    assert "    5: def ring(lines):" in looks[1], "a file it opened shows its outline"
    assert "Good morning" in looks[1]


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ([_read(about="outside")], None),
        ([_read(question="What should be better?")], js.Asks("What should be better?")),
        (
            [
                _read(maybe=[BELL], question="?"),
                _chosen(question="The bell or the list?"),
            ],
            js.Asks("The bell or the list?"),
        ),
        (
            [_read(), _chosen(files=[0, 42], sure=True)],
            js.Asks("What should be different when it is done?"),
        ),
    ],
    ids=["not about GAGOS", "nothing to go by", "two meanings", "no file there"],
)
def test_it_asks_instead_of_guessing(code, answers, expected) -> None:
    assert js.find("make it better", code, Model(*answers)) == expected


def test_every_question_goes_through_the_gateway(monkeypatch) -> None:
    """Its own number each, so that each is recorded, and the emergency stop first."""
    from aios.application.intelligence import gateway
    from tests.test_gagos_daily import _Stop

    kept = []
    monkeypatch.setattr(
        gateway, "_record_context", lambda context, store: kept.append(context)
    )
    plan = SimpleNamespace(
        in_form=lambda rules, prompt, form, *, model: {
            "said": f"{model}: {rules} {prompt} {form}"
        }
    )
    stop = _Stop()
    ask = js.through_the_gateway(
        plan,
        request_id="job:1",
        operator_identity_digest="a" * 64,
        constitution_digest="c" * 64,
        emergency_stop=stop,
    )
    assert ask("m", "rules", "one", {"f": 1}) == {"said": "m: rules one {'f': 1}"}
    key = "sk-ant-api03-" + "x9Kq" * 20
    assert key not in ask("m", "rules", f"two {key}", {})["said"]
    assert len({context.request_id for context in kept}) == 2
    stop.error = LLMError("the emergency stop is engaged")
    with pytest.raises(LLMError, match="stop is engaged"):
        ask("m", "rules", "three", {})


def test_a_form_is_filled_in_on_the_plan_without_any_tool(monkeypatch) -> None:
    ran = []

    def run(argv, **how):
        ran.append((argv, how))
        answer = {"structured_output": {"about": "gagos"}}
        return SimpleNamespace(returncode=0, stdout=json.dumps(answer), stderr="")

    client = PlanCliClient(
        claude_models=(js.READS,), run=run, claude="claude", codex=""
    )
    monkeypatch.setattr("aios.core.model_calls.observe", lambda *a: None)
    asked = "password=Tr0ub4dor&3xyz, and has_blocking_verdict in C:\\Users\\me\\x.py"
    filled = client.in_form("rules", asked, {"f": 1}, model=js.READS)
    assert filled == {"about": "gagos"}
    ((argv, how),) = ran
    assert argv[argv.index("--json-schema") + 1] == '{"f": 1}'
    assert "Tr0ub4dor" not in str(how) and "Users" not in str(how["input"])
    assert "has_blocking_verdict" in how["input"], "the names in its own code are shown"

    for named in ("", "claude-opus-5-5"):
        monkeypatch.setattr("aios.config.PLAN_JOB_MODEL", named)
        if named:
            assert client.in_form("rules", "x", {"f": 1}, model="claude-opus-5-5")
            continue
        with pytest.raises(LLMError, match="'claude-opus-5-5' is not offered here"):
            client.in_form("rules", "x", {"f": 1}, model="claude-opus-5-5")
    assert len(ran) == 2, "a model the operator left out is not asked"

    def says_nothing(argv, **how):
        return SimpleNamespace(returncode=0, stdout='{"result": "no"}', stderr="")

    client = PlanCliClient(
        claude_models=(js.READS,), run=says_nothing, claude="claude", codex=""
    )
    with pytest.raises(LLMError, match="did not fill in the form"):
        client.in_form("rules", "x", {}, model=js.READS)
