"""GAGOS's Python work (2026-11-02): its backend and itself, not only its
frontend. The operator: the workshop must be "capable of improving its both
backend and frontend and itself". Pinned here, with the project's real ruff
and no model or network:

* GAGOS may change tracked Python under ``aios/`` and ``tools/``, never the
  frozen security core and never an organ's production entrypoint; without
  the organ ledger it changes no Python at all;
* ruff and the parser judge a text that is not on disk, with ``# noqa``
  honoured and ignored, so a proposal cannot hide a warning;
* removing an import another module takes from this one is refused;
* the writer and the reviewer are told it is Python, and delivery checks it
  with the tests that import it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from aios.maintenance import daily_work as dw
from aios.maintenance import python_static as ps
from aios.maintenance.frontend_static import StaticCheckUnavailable
from tests.test_gagos_daily import _deliver_args, _git, _repo
from tests.test_gagos_identity_and_day import _both
from tools import gagos_daily as tool

PY_REL = "tools/helper.py"
PY_BEFORE = "import os\nimport sys\n\n\ndef where():\n    return sys.platform\n"
PY_AFTER = "import sys\n\n\ndef where():\n    return sys.platform\n"


def _py_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    root = _repo(tmp_path / "project")
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(text.encode())
    if files:
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "python")
    return root


def test_gagos_may_change_its_backend_and_itself_never_the_frozen_core(
    tmp_path, monkeypatch
) -> None:
    root = _py_repo(
        tmp_path,
        {
            "aios/core/thing.py": "x = 1\n",
            "aios/security/scope_lock.py": "x = 1\n",
            "aios/organ.py": "x = 1\n",
            PY_REL: PY_BEFORE,
            "tools/notes.md": "not python\n",
            "tests/test_x.py": "x = 1\n",
        },
    )
    monkeypatch.setattr(ps, "organ_evidence", lambda r: frozenset({"aios/organ.py"}))
    # Its test modules too, since 2026-12-08 (tests/test_python_test_fence.py
    # holds the fence around the tests that judge it).
    assert ps.editable_python_files(root) == [
        "aios/core/thing.py",
        "tests/test_x.py",
        PY_REL,
    ]


def test_without_the_organ_ledger_no_python_is_changed(tmp_path) -> None:
    root = _py_repo(tmp_path, {PY_REL: PY_BEFORE})
    with pytest.raises(StaticCheckUnavailable, match="organ ledger"):
        ps.editable_python_files(root)


def test_ruff_and_the_parser_judge_a_text_not_on_disk(tmp_path) -> None:
    root = _py_repo(tmp_path, {})
    hidden = "import os  # noqa: F401\n"
    broken = "def f(:\n"
    results = ps.check_python_texts(
        root,
        {PY_REL: PY_BEFORE, "tools/h.py": hidden, "tools/b.py": broken},
        inline_off=True,
    )
    [unused] = results[PY_REL].warnings("F401")
    assert (unused.line, unused.rule) == (1, "F401") and "os" in unused.message
    assert results["tools/h.py"].warnings() == [], "noqa honoured"
    assert [m.rule for m in results["tools/h.py"].hidden()] == ["F401"], "and seen"
    assert [c.value for c in results["tools/h.py"].comments] == [" noqa: F401"]
    assert results["tools/b.py"].parse_errors and results["tools/b.py"].errors


def _finding(text, root, rule="F401"):
    [result] = ps.check_python_texts(root, {PY_REL: text}).values()
    [f] = dw.findings({PY_REL: result}, rules=[rule])
    return f


def _verdict(root, before, after):
    f = _finding(before, root)
    checked = ps.check_python_texts(root, {PY_REL: before}, inline_off=True)[PY_REL]
    then = ps.check_python_texts(root, {PY_REL: after}, inline_off=True)[PY_REL]
    return dw.static_verdict(f, before, after, checked, then)


def test_a_windows_checkout_is_judged_on_its_own_lines(tmp_path) -> None:
    """2026-11-03, the operator's laptop: a CRLF file went to ruff through a
    text-mode pipe, which doubles every line break on Windows. The warning on
    line 10 was recorded on line 19, and the reach check refused Claude
    Sonnet's correct fix as 9 lines away from it."""
    root = _py_repo(tmp_path, {})
    head = '"""Doc.\n\nMore.\n\nMore.\n\nMore.\n"""\n\n'
    body = "import sys\n\n\ndef where():\n    return sys.platform\n"
    before = (head + "import os\n" + body).replace("\n", "\r\n")
    after = (head + body).replace("\n", "\r\n")
    [unused] = ps.check_python_texts(root, {PY_REL: before})[PY_REL].warnings("F401")
    assert unused.line == 10
    verdict = _verdict(root, before, after)
    assert verdict.passed, verdict.reason


def test_the_unattended_checks_on_a_python_fix(tmp_path) -> None:
    root = _py_repo(tmp_path, {})
    assert _verdict(root, PY_BEFORE, PY_AFTER).passed
    silenced = PY_BEFORE.replace("import os\n", "import os  # noqa\n")
    refused = _verdict(root, PY_BEFORE, silenced)
    assert not refused.passed and "disable comment" in refused.reason
    broken = _verdict(root, PY_BEFORE, PY_AFTER + "def (:\n")
    assert not broken.passed and "does not parse" in broken.reason
    worse = _verdict(root, PY_BEFORE, PY_AFTER + "print(undefined_name)\n")
    assert not worse.passed and "adds warnings: F821" in worse.reason


_BODY = "import sys\n\n\ndef where():\n    return sys.platform\n"


@pytest.mark.parametrize(
    ("unused", "hidden"),
    [
        # gpt-6.1-terra's answers, 2026-12-09 to 12-12 (gd-340b819750,
        # gd-dbdb837072): each passed these checks, and both reviewers rejected it.
        ("import pytest\n", "import pytest as pytest\n"),
        ("from pathlib import Path\n", "from pathlib import Path as Path\n"),
    ],
)
def test_an_alias_that_renames_nothing_hides_the_warning_and_is_refused(
    tmp_path, unused, hidden
) -> None:
    root = _py_repo(tmp_path, {})
    before, after = unused + _BODY, hidden + _BODY
    [warning] = ps.check_python_texts(root, {PY_REL: after})[PY_REL].warnings()
    assert warning.rule == "PLC0414"
    refused = _verdict(root, before, after)
    assert not refused.passed
    assert "adds warnings: PLC0414 +1" in refused.reason
    fixed = _verdict(root, before, _BODY)
    assert fixed.passed, fixed.reason


def test_a_packages_own_reexport_is_not_called_an_alias(tmp_path) -> None:
    root = _py_repo(tmp_path, {})
    text = "from pathlib import Path as Path\n"
    [result] = ps.check_python_texts(root, {"tools/pkg/__init__.py": text}).values()
    assert not result.warnings()


def test_an_import_another_module_takes_from_here_stays(tmp_path) -> None:
    lib = "aios/lib.py"
    before = "import os\nfrom json import dumps\n"
    root = _py_repo(
        tmp_path,
        {lib: before, "aios/user.py": "from aios.lib import (\n    dumps,\n)\n"},
    )
    refusal = ps.import_refusal(root, lib, before, "import os\n")
    assert refusal and "dumps" in refusal and "user.py" in refusal
    assert ps.import_refusal(root, lib, before, "from json import dumps\n") is None
    assert ps.module_of("aios/pkg/__init__.py") == "aios.pkg"


def test_the_writer_and_the_reviewer_are_told_it_is_python(tmp_path) -> None:
    root = _py_repo(tmp_path, {})
    f = _finding(PY_BEFORE, root)
    assert dw.proposer_system(PY_REL) == dw.PYTHON_PROPOSER_SYSTEM
    assert "ruff" in dw.PYTHON_PROPOSER_SYSTEM and "noqa" in dw.PYTHON_PROPOSER_SYSTEM
    prompt = dw.review_prompt(f, PY_BEFORE, "diff")
    assert "backend (Python" in prompt and "ruff warnings" in prompt
    assert "ESLint" not in prompt and "tools/" not in prompt


def test_a_batch_proposes_a_python_fix(tmp_path, monkeypatch) -> None:
    root = _py_repo(tmp_path, {PY_REL: PY_BEFORE})
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    monkeypatch.setattr(tool, "check_texts", lambda r, texts, **kw: {})
    monkeypatch.setattr(ps, "organ_evidence", lambda r: frozenset())
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, ""))
    systems: list = []

    def completer(model, region):
        def complete(prompt, system, request_id):
            systems.append(system)
            assert "helper.py" in prompt and "tools/" not in prompt
            return f"```python\n{PY_AFTER}```"

        return complete

    monkeypatch.setattr(tool, "governed_completer", completer)
    args = SimpleNamespace(
        project=str(root),
        budget=5,
        model="m",
        region="r",
        rules=["F401"],
        dry_run=False,
    )
    assert tool.cmd_propose(args) == 0
    [p] = led.proposals()
    assert (p["rel"], p["rule"], p["status"]) == (PY_REL, "F401", "proposed")
    assert systems == [dw.PYTHON_PROPOSER_SYSTEM]


@pytest.fixture()
def py_origin_and_worktree(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "-q", "--bare", "-b", "master", str(origin)], check=True
    )
    seed = _py_repo(tmp_path, {PY_REL: PY_BEFORE})
    _git(seed, "remote", "add", "origin", str(origin))
    _git(seed, "push", "-q", "origin", "master")
    work = tmp_path / "work"
    subprocess.run(
        ["git", "clone", "-q", "-c", "core.autocrlf=false", str(origin), str(work)],
        check=True,
    )
    _git(work, "config", "user.email", "t@example.com")
    _git(work, "config", "user.name", "t")
    return work


def test_delivery_checks_python_with_the_tests_that_import_it(
    tmp_path, monkeypatch, py_origin_and_worktree
) -> None:
    work = py_origin_and_worktree
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    # This repository has no organ ledger: what GAGOS may change is given.
    monkeypatch.setattr(tool, "editable_python_files", lambda root: [PY_REL])
    from aios.application.promotion import smoke

    checked: list = []

    def python_smoke(root, targets, **kw):
        checked.append(list(targets))
        return smoke.SmokeReport(True, "ok", list(targets), [])

    monkeypatch.setattr(smoke, "python_smoke", python_smoke)
    monkeypatch.setattr(
        smoke, "frontend_smoke", lambda *a, **kw: pytest.fail("not the frontend's")
    )
    root = Path(work)
    [result] = ps.check_python_texts(root, {PY_REL: PY_BEFORE}).values()
    [f] = dw.findings({PY_REL: result}, rules=["F401"])
    pid = led.record_proposal(
        f,
        base_text=PY_BEFORE,
        base_commit="c" * 40,
        model="m",
        new_text=PY_AFTER,
        verdict=dw.StaticVerdict(True, "ok", 1),
    )
    _both(led, pid)
    assert tool.cmd_deliver(_deliver_args(work)) == 0
    assert checked == [[PY_REL]]
    assert (work / PY_REL).read_text(encoding="utf-8") == PY_AFTER
    message = _git(work, "log", "-1", "--format=%B")
    assert message.startswith(f"GAGOS: fix F401 in {PY_REL}")
    assert "it compiles, and the tests that import it pass" in message


def test_delivery_that_cannot_read_the_fence_delivers_nothing_and_loses_nothing(
    tmp_path, monkeypatch, py_origin_and_worktree, capsys
) -> None:
    """2026-12-13: delivery checks each change against what GAGOS may change.
    Unread (here: no organ ledger), nothing is delivered and what reviewers
    accepted stays accepted for the next hour."""
    work = py_origin_and_worktree
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    root = Path(work)
    [result] = ps.check_python_texts(root, {PY_REL: PY_BEFORE}).values()
    [f] = dw.findings({PY_REL: result}, rules=["F401"])
    pid = led.record_proposal(
        f,
        base_text=PY_BEFORE,
        base_commit="c" * 40,
        model="m",
        new_text=PY_AFTER,
        verdict=dw.StaticVerdict(True, "ok", 1),
    )
    _both(led, pid)
    assert tool.cmd_deliver(_deliver_args(work)) == 1
    assert "not delivered, still accepted" in capsys.readouterr().out
    assert [p["status"] for p in led.proposals()] == ["accepted"]
    assert (work / PY_REL).read_text(encoding="utf-8") == PY_BEFORE


#: #598 (2026-11-04) failed the required format gate on exactly this: a correct
#: rename (E741) made an indented line too long.
E741_REL = "tools/surgery.py"
E741_BEFORE = (
    "def _normalize_line(text):\n"
    "    return text.strip()\n\n\n"
    "def norm(chunk):\n"
    "    for _ in range(1):\n"
    '        norm_chunk = " ".join(_normalize_line(l) for l in chunk if _normalize_line(l))\n'
    "    return norm_chunk\n"
)
E741_AFTER = E741_BEFORE.replace("(l)", "(line)").replace("for l in", "for line in")


def test_a_python_text_is_given_the_layout_the_format_gate_accepts(tmp_path) -> None:
    root = _py_repo(tmp_path, {E741_REL: E741_BEFORE})
    assert ps.format_python_text(root, E741_REL, E741_BEFORE) == E741_BEFORE
    formatted = ps.format_python_text(root, E741_REL, E741_AFTER)
    assert max(map(len, E741_AFTER.splitlines())) > 88
    assert max(map(len, formatted.splitlines())) <= 88
    crlf = E741_AFTER.replace("\n", "\r\n")
    expected = formatted.replace("\n", "\r\n")
    assert ps.format_python_text(root, E741_REL, crlf) == expected
    broken = "def where(:\n"
    assert ps.format_python_text(root, E741_REL, broken) == broken, (
        "the parser names it"
    )


def test_a_batch_records_a_python_fix_as_the_format_gate_wants_it(
    tmp_path, monkeypatch
) -> None:
    root = _py_repo(tmp_path, {E741_REL: E741_BEFORE})
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setattr(tool, "ledger", lambda: led)
    monkeypatch.setattr(tool, "check_texts", lambda r, texts, **kw: {})
    monkeypatch.setattr(ps, "organ_evidence", lambda r: frozenset())
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, ""))
    monkeypatch.setattr(
        tool,
        "governed_completer",
        lambda model, region: (
            lambda prompt, system, request_id: f"```python\n{E741_AFTER}```"
        ),
    )
    args = SimpleNamespace(
        project=str(root),
        budget=5,
        model="m",
        region="r",
        rules=["E741"],
        dry_run=False,
    )
    assert tool.cmd_propose(args) == 0
    [p] = led.proposals()
    assert p["status"] == "proposed", p.get("refusal")
    assert p["new_text"] == ps.format_python_text(root, E741_REL, E741_AFTER)
    assert p["new_text"] != E741_AFTER, "the writer's long line was not delivered as is"


def test_every_ruff_rule_the_workshop_takes_is_python_work() -> None:
    """A day narrowed to E741 alone scanned no Python until 2026-11-04: the
    batch knew Python only by PYTHON_RULES, and the behaviour tier's ruff
    rules were not among them."""
    for rule in tool.WORK_RULES:
        expected = rule in dw.PYTHON_RULES or rule in ("E402", "E741", "F821")
        assert dw.is_python_rule(rule) is expected, rule


def test_a_missing_ruff_is_not_a_clean_answer(monkeypatch, tmp_path) -> None:
    """``python -m ruff`` without ruff also ends with 1, and "nothing was said"
    was read as "nothing was found": every proposal passed (audit F0931)."""
    monkeypatch.setattr(
        ps,
        "_run",
        lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "No module named ruff"),
    )
    with pytest.raises(StaticCheckUnavailable, match="No module named ruff"):
        ps.check_python_texts(tmp_path, {"aios/x.py": "x = 1\n"})
    with pytest.raises(StaticCheckUnavailable, match="No module named ruff"):
        ps.format_python_text(tmp_path, "aios/x.py", "x = 1\n")


def test_no_window_flashes_while_it_asks_git(monkeypatch) -> None:
    """GAGOS runs without a console: Windows would open one for each program it asks."""
    how: dict[str, object] = {}

    def run(argv, **more):
        how.update(more)
        return subprocess.CompletedProcess(argv, 0, b"Merge pull request #7 x\n", b"")

    monkeypatch.setattr(ps.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(ps.subprocess, "run", run)
    assert ps.main_line(Path(".")) == ["Merge pull request #7 x"]
    assert how["creationflags"] == 0x08000000
