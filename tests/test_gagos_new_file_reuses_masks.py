"""A file a task creates may use its other files' placeholders (2026-12-14, the
operator's yes). gt-0e4f06ef1c moved a function out of a component into a new
file beside it; the new file had to import what the component imports, the
module path was behind the component's placeholder, and a placeholder belonged
to its own file alone, so the writer could write no import. Pinned here,
without a model:

* the writer is told a new file may use the other files' placeholders;
* such a placeholder is restored into the new file, on the laptop;
* one hiding a secret never is: the answer is refused, the secret copied nowhere;
* an existing file still may not take another file's placeholder
  (``test_a_placeholder_moved_into_another_file_is_refused``);
* the reviewer sees the new file under its neighbour's placeholder.
"""

from __future__ import annotations

import re
from pathlib import Path

from aios.maintenance.daily_work import MASK_TOKEN
from tests.test_gagos_daily import BEFORE, REL, _git
from tests.test_gagos_tasks_many import DOCS_EXAMPLE_ID, _answer, _file_text, _many
from tools import gagos_daily as tool

NEW = "frontend/src/workbench/Fresh.jsx"
IMPORT = "import { trail } from '@/lib/aiosAdapter';"
USE = "export const again = trail;\n"


def _with_an_import_and_a_key(args) -> None:
    root = Path(args.project)
    (root / REL).write_text(
        f'{IMPORT}\n{BEFORE}const key = "{DOCS_EXAMPLE_ID}";\n',
        encoding="utf-8",
        newline="\n",
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "an import and a key")


def _line(text: str, start: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(start))


def _new_file_from(line_of):
    """A writer that changes the component and writes the new file with the
    component's masked line *line_of* picks."""

    def answer(prompt):
        first = _file_text(prompt, 1)
        return _answer(
            (1, "Panel.jsx", first + "\n// moved\n"),
            (2, "Fresh.jsx", line_of(first) + "\n" + USE),
        )

    return answer


def test_a_new_file_imports_through_its_neighbours_placeholder(
    tmp_path, monkeypatch
) -> None:
    prompts: list = []
    led, _asked, args, tid = _many(
        tmp_path,
        monkeypatch,
        _new_file_from(lambda first: _line(first, "import { trail }")),
        also=(NEW,),
        prompts=prompts,
    )
    _with_an_import_and_a_key(args)
    assert tool.cmd_propose(args) == 0
    ((prompt, _system),) = prompts
    masked_import = _line(_file_text(prompt, 1), "import { trail }")
    assert MASK_TOKEN.search(masked_import), "the module path is masked"
    assert "/lib/aiosAdapter" not in prompt
    assert "may also use a placeholder of the other files" in prompt
    members = led.group_members(tid)
    assert [(p["rel"], p["op"], p["status"]) for p in members] == [
        (REL, None, "proposed"),
        (NEW, "create", "proposed"),
    ]
    assert members[1]["new_text"] == IMPORT + "\n" + USE, "restored on the laptop"
    # The reviewer sees the new file import from the component's placeholder.
    evidence, _hidden, _added = tool._group_evidence(members[1], [])
    assert "/lib/aiosAdapter" not in evidence
    token = MASK_TOKEN.search(_line(evidence.split("Fresh.jsx", 1)[0], IMPORT[:22]))
    assert token, "the component's import is masked for the reviewer"
    created = evidence.split("This change creates the file.", 1)[1]
    assert f"+{IMPORT[:22]}" in created
    assert token.group(0) in _line(created, f"+{IMPORT[:22]}")


def test_a_secrets_placeholder_is_never_copied_into_a_new_file(
    tmp_path, monkeypatch
) -> None:
    led, _asked, args, tid = _many(
        tmp_path,
        monkeypatch,
        _new_file_from(lambda first: _line(first, "const key")),
        also=(NEW,),
    )
    _with_an_import_and_a_key(args)
    assert tool.cmd_propose(args) == 0
    (p,) = led.proposals()
    assert p["status"] == "refused" and "placeholder of another file" in p["refusal"]
    assert re.search(r"into frontend/src/workbench/Fresh\.jsx", p["refusal"])
    assert all(DOCS_EXAMPLE_ID not in (q["new_text"] or "") for q in led.proposals())
    assert led.task(tid)["status"] == "taken"


def test_reusable_masks_keep_back_a_secret() -> None:
    parts = [
        (
            "a.jsx",
            "",
            "",
            {
                "GAGOSMASKQ_0000": "/lib/aiosAdapter",
                "GAGOSMASKQ_0001": DOCS_EXAMPLE_ID,
                "GAGOSMASKQ_0002": "x GAGOSMASKQ_0000 y",
            },
            (),
        ),
        ("b.jsx", "", "", {"GAGOSMASKQQ_0000": "/b/path"}, ()),
    ]
    shared = tool.reusable_masks(parts)
    assert shared == {
        "GAGOSMASKQ_0000": "/lib/aiosAdapter",
        "GAGOSMASKQ_0002": "x /lib/aiosAdapter y",
        "GAGOSMASKQQ_0000": "/b/path",
    }
    assert (
        tool.reuse_masks("GAGOSMASKQ_0002 GAGOSMASKQ_0001 GAGOSMASKQQ_0000", shared)
        == "x /lib/aiosAdapter y GAGOSMASKQ_0001 /b/path"
    )


def test_no_new_file_no_word_of_it(tmp_path, monkeypatch) -> None:
    prompts: list = []
    _led, _asked, args, _tid = _many(tmp_path, monkeypatch, prompts=prompts)
    _with_an_import_and_a_key(args)
    assert tool.cmd_propose(args) == 0
    ((prompt, _system),) = prompts
    assert "may also use a placeholder" not in prompt
