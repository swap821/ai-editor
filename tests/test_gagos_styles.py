"""GAGOS may change how it looks (2026-12-27): "make the buttons bigger" is a style file, and
none was among the files it may touch. The operator's palette stays theirs."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from aios.application.promotion import smoke
from aios.maintenance import daily_work as dw
from aios.maintenance import frontend_static as fs

ROOT = Path(__file__).resolve().parents[1]
BUTTONS = "frontend/src/workbench/GagosQuestions.css"


def test_style_files_are_among_those_it_may_change_and_the_palette_is_not() -> None:
    files = fs.editable_frontend_files(ROOT)
    assert BUTTONS in files and "frontend/src/workbench/GagosQuestions.jsx" in files
    assert len(files) == len(set(files))
    for rel in fs.PALETTE:
        assert (ROOT / rel).is_file() and rel not in files


@pytest.mark.skipif(
    shutil.which("node") is None
    or not (ROOT / "frontend/node_modules/eslint").is_dir(),
    reason="no node or no frontend toolchain here",
)
def test_a_style_file_is_read_with_the_grammar_of_its_own() -> None:
    texts = {
        BUTTONS: ".a { color: var(--text-1); }\n",
        "frontend/src/b.css": ".a { color",
    }
    said = fs.check_texts(ROOT, texts, inline_off=True)
    fine, broken = said[BUTTONS], said["frontend/src/b.css"]
    assert (fine.messages, fine.parse_errors, fine.hidden()) == ((), (), [])
    assert broken.parse_errors
    verdict = dw.task_verdict(BUTTONS, ".a { }\n", texts[BUTTONS], fine, fine)
    assert verdict.passed, verdict.reason


@pytest.fixture()
def project(tmp_path):
    """A project whose tools are there by name only: what is run is kept. Its folder is
    called as on GitHub, where this test first failed: the name holds "-e"."""
    tmp_path = tmp_path / "ai-editor"
    for rel in (
        "typescript/package.json",
        "eslint/bin/eslint.js",
        "vitest/vitest.mjs",
    ):
        path = tmp_path / "frontend/node_modules" / rel
        path.parent.mkdir(parents=True)
        path.write_text("{}")
    return tmp_path


def _smoke(project, monkeypatch, *names, palette=0):
    ran = []

    def run(argv, **how):
        ran.append(argv)
        code = palette if "check_css_canon" in str(argv[1]) else 0
        return SimpleNamespace(returncode=code, stdout="[]", stderr="")

    monkeypatch.setattr(smoke.shutil, "which", lambda name: "node")
    why = smoke.frontend_smoke(
        project,
        [project / "frontend/src" / name for name in names],
        deadline=time.monotonic() + 60,
        run=run,
        steps=[],
    )
    # The program of each step: a script's name, or "-e" for one given in words.
    return why, [Path(argv[1]).stem for argv in ran]


def test_before_delivery_a_style_file_is_held_against_the_palette(
    project, monkeypatch
) -> None:
    assert _smoke(project, monkeypatch, "a.css") == (
        None,
        ["check_css_canon", "vitest"],
    )
    assert _smoke(project, monkeypatch, "a.css", "b.jsx") == (
        None,
        ["check_css_canon", "-e", "eslint", "vitest"],
    ), "no linter for scripts is asked about a style"
    assert _smoke(project, monkeypatch, "b.jsx")[1] == ["-e", "eslint", "vitest"]
    assert _smoke(project, monkeypatch, "a.css", palette=1) == (
        "a style file leaves the operator's palette",
        ["check_css_canon"],
    )


def test_the_palette_is_whole_now() -> None:
    """The check a style file must pass is one that passes today."""
    done = subprocess.run([sys.executable, str(ROOT / "tools/check_css_canon.py")])
    assert done.returncode == 0


def test_the_writer_is_told_of_the_palette() -> None:
    assert dw.STYLE_RULE in dw.task_system("a.css")
    assert dw.STYLE_RULE not in dw.task_system("a.jsx")
    together = dw.task_files_system(["a.jsx", "b.css"])
    assert "keeps the operator's palette" in together
    assert "keeps the operator's palette" not in dw.task_files_system(["a.jsx", "b.py"])
