"""GAGOS's static checks for its own Python: its backend and itself (2026-11-02).

The operator, 2026-11-02: GAGOS's workshop must be "capable of improving its
both backend and frontend and itself". This is the Python half of what
:mod:`aios.maintenance.frontend_static` is for the frontend. It judges texts
that need not be on disk, with the project's own ruff and Python's parser, and
executes nothing a model wrote:

* :func:`editable_python_files` -- what GAGOS may change: tracked ``.py`` files
  under ``aios/`` and ``tools/`` (its backend, and its own worker) and its
  test modules under ``tests/`` (2026-12-08), never the frozen security core
  (``aios/security/``: never agent-applied, and its bytes are the spine hash)
  and never an organ's production entrypoint or evidence test (a change there
  makes that organ's evidence stale until it is gathered again), never a file
  that enforces its gates (2026-12-07, the operator: "yes fence";
  :data:`aios.domain.capabilities.envelope.GATE_FILES`), nor his law or what
  the gates rely on (2026-12-13; every path
  :func:`aios.domain.capabilities.envelope.forbidden` refuses), never a script that
  judges changes (:func:`judge_scripts`: what CI runs, every checker and
  prover), and never a test that judges GAGOS rather than tests what it may
  change (:func:`fenced_test`);
* :func:`fence_refusal` -- the same rule for a test's new text: no test
  GAGOS writes, changed or new, may name what judges it;
* :func:`check_python_texts` -- ruff's messages, with ``# noqa`` honoured and
  ignored (so what a silencer hides can be compared), every comment, and
  whether the text parses;
* :func:`import_refusal` -- an import a proposal removes must not be one that
  other modules import from this one: ruff sees one file, not its importers.
"""

from __future__ import annotations

import ast
import functools
import io
import json
import re
import shutil
import subprocess
import sys
import tokenize
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from aios.domain.capabilities.envelope import GATE_FILES, forbidden
from aios.maintenance.frontend_static import (
    Comment,
    LintMessage,
    StaticCheckUnavailable,
    StaticResult,
)

#: Where GAGOS's Python tests live. The operator signed ``tests/`` into its
#: envelope on 2026-12-08 ("yes" to letting it write them), so that a change
#: to its backend, its learning or its workshop can come with the test that
#: proves it; before, every Python test was outside its reach.
TESTS = "tests/"
#: Where GAGOS's backend, its own worker and their tests live.
PYTHON_SCOPE = ("aios/", "tools/", TESTS)
#: Never GAGOS's to change: the operator's rule for the security core.
FROZEN = ("aios/security/",)
#: Test folders that judge GAGOS rather than test what it may change: the
#: red-team suites, the architecture boundaries, the golden benchmark and the
#: live end-to-end runs. GAGOS never edits a test there, nor creates one.
GUARD_TEST_FOLDERS = (
    "tests/adversarial/",
    "tests/architecture/",
    "tests/golden/",
    "tests/e2e/",
)
#: What judges GAGOS besides its gate files (whose modules are judges too):
#: the frozen core, and the two modules that re-export every gate of its
#: pipeline, through which a test can reach and replace any of them.
JUDGE_MODULES = ("aios.security", "tools.gagos_daily", "aios.maintenance.daily_work")
#: What marks a test that guards the repository itself: its CI and control
#: files, its consistency register and organ ledger, its architecture marker.
GUARD_MARKS = (
    ".github/",
    ".aios/",
    "CONSISTENCY_REGISTER",
    "ORGAN_GREEN_LEDGER",
    "pytest.mark.architecture",
)
_CI_SCRIPT = re.compile(r"tools/[\w./-]+?\.py\b")
#: Lint runs a few files at once; each is its own short ruff process.
_AT_ONCE = 8
_TIMEOUT_S = 60


def _run(argv: list[str], root: Path, text: str | None = None):
    """The one place this module runs a program: git or the project's ruff,
    by absolute path, never through a shell, on text it passes as input.

    The input goes as its own bytes. A text-mode pipe on Windows writes each
    ``\\n`` as ``\\r\\n``, so a CRLF file reached ruff with every line break
    doubled: on the operator's laptop (2026-11-03) a warning on line 10 was
    recorded on line 19, and the reach check refused a correct fix."""
    proc = subprocess.run(
        argv,
        cwd=str(root),
        input=None if text is None else text.encode("utf-8"),
        capture_output=True,
        timeout=_TIMEOUT_S,
        # GAGOS has no window of its own: without this, one flashes on the screen.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return subprocess.CompletedProcess(
        proc.args,
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


def _git(root: Path, *args: str) -> list[str]:
    git = shutil.which("git")
    if git is None:
        raise StaticCheckUnavailable("git is not installed")
    proc = _run([git, *args], root)
    if proc.returncode != 0:
        raise StaticCheckUnavailable(
            f"git {args[0]} failed: {proc.stderr.strip()[:200]}"
        )
    return proc.stdout.splitlines()


def tracked_files(root: Path, *pathspec: str) -> list[str]:
    return _git(root, "ls-files", "--", *pathspec)


def main_line(root: Path, most: int = 300) -> list[str]:
    """The first lines of the *most* newest commits on the main line of *root*. Each
    merge of the operator's is one of them."""
    return _git(root, "log", "--first-parent", "-n", str(most), "--format=%s")


def _organ_records(project_root: Path) -> list:
    from aios.application.governance.organ_ledger import (
        _default_ledger_path,
        load_ledger,
    )

    try:
        return load_ledger(_default_ledger_path(project_root))
    except Exception as exc:  # any failure to read it is a refusal, never "none"
        raise StaticCheckUnavailable(
            f"the organ ledger cannot be read, so its entrypoints are unknown: {exc}"
        ) from exc


def organ_entrypoints(project_root: Path) -> frozenset[str]:
    """Every organ's production entrypoints, from the organ ledger. Unknown is
    not empty: without the ledger GAGOS cannot tell evidence from code."""
    return frozenset(
        p.replace("\\", "/")
        for r in _organ_records(project_root)
        for p in r.production_entrypoints
    )


def organ_tests(project_root: Path) -> frozenset[str]:
    """Every organ's evidence tests (focused and integration), from the organ
    ledger: GAGOS never changes a test that keeps one of its organs green."""
    return frozenset(
        p.replace("\\", "/")
        for r in _organ_records(project_root)
        for p in (*r.focused_tests, *r.integration_tests)
    )


def organ_evidence(project_root: Path) -> frozenset[str]:
    """Every file an organ's evidence rests on: its production entrypoints
    and its evidence tests. A change to any makes that evidence stale."""
    return organ_entrypoints(project_root) | organ_tests(project_root)


def ci_scripts(project_root: Path) -> frozenset[str]:
    """The repository's ``tools/`` scripts a CI workflow runs: each judges
    every change (the palette canon, the learning conformance and red-team
    runners, the preflight), so none is GAGOS's to change. A repository with
    no workflows has none; workflows that cannot be read are unknown, never
    none."""
    folder = Path(project_root) / ".github" / "workflows"
    if not folder.is_dir():
        return frozenset()
    try:
        texts = [p.read_text(encoding="utf-8") for p in sorted(folder.iterdir())]
    except (OSError, UnicodeDecodeError) as exc:
        raise StaticCheckUnavailable(
            f"the CI workflows cannot be read, so the scripts that judge every "
            f"change are unknown: {exc}"
        ) from exc
    return frozenset(m.group(0) for text in texts for m in _CI_SCRIPT.finditer(text))


def judge_scripts(project_root: Path) -> frozenset[str]:
    """The scripts that judge changes rather than make them: every one CI runs
    (:func:`ci_scripts`), and every checker or prover by its name
    (``tools/check_*.py``, ``tools/prove_*.py``), as the palette canon's
    checker is, run through its test rather than by CI directly."""
    tools = Path(project_root) / "tools"
    named = {
        f"tools/{path.name}"
        for pattern in ("check_*.py", "prove_*.py")
        for path in (tools.glob(pattern) if tools.is_dir() else ())
    }
    return ci_scripts(project_root) | frozenset(named)


def judge_modules(project_root: Path) -> frozenset[str]:
    """The dotted modules whose rules judge GAGOS: every gate file, the frozen
    core and the gates' re-exporters (:data:`JUDGE_MODULES`), and every script
    that judges (:func:`judge_scripts`)."""
    return frozenset(
        {module_of(p) for p in GATE_FILES}
        | set(JUDGE_MODULES)
        | {module_of(p) for p in judge_scripts(project_root)}
    )


def is_python_test(rel: str) -> bool:
    """A test module under ``tests/`` (``test_*.py``): never a ``conftest.py``,
    a package's ``__init__.py`` or a helper module, which run under or beside
    every test."""
    path = PurePosixPath(rel)
    return (
        rel.startswith(TESTS) and path.name.startswith("test_") and path.suffix == ".py"
    )


def _under(name: str, judges: frozenset[str]) -> bool:
    return any(name == j or name.startswith(j + ".") for j in judges)


@functools.lru_cache(maxsize=8)
def _judge_pattern(judges: frozenset[str]) -> re.Pattern[str]:
    """One search for every judge, by its dotted name or its path, whole."""
    names = sorted(
        {n for judge in judges for n in (judge, judge.replace(".", "/"))},
        key=len,
        reverse=True,
    )
    return re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, names)) + r")(?!\w)")


def judged_name(text: str, judges: frozenset[str]) -> str | None:
    """The first judge of GAGOS a test's *text* names, or None: a guard mark
    (:data:`GUARD_MARKS`), or a judge module by its dotted name or its path,
    written anywhere (an import, a ``monkeypatch`` target, a file it reads) or
    imported from its package (``from tools import gagos_daily``)."""
    for mark in GUARD_MARKS:
        if mark in text:
            return mark
    found = _judge_pattern(judges).search(text) if judges else None
    if found:
        return found.group(1).replace("/", ".")
    try:
        tree = ast.parse(text)
    except SyntaxError:  # the parse check refuses it on its own
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                full = f"{node.module}.{alias.name}"
                if _under(full, judges):
                    return full
    return None


def fenced_test(rel: str, text: str, judges: frozenset[str]) -> str | None:
    """Why GAGOS may not write *rel* as *text*, when it is under ``tests/``, or
    None. Only a test module, outside the guard folders, that names nothing
    which judges GAGOS: it may test what it may change, never loosen what
    judges it, nor replace a judge for the tests that run after it."""
    if not rel.startswith(TESTS):
        return None
    if not is_python_test(rel):
        return (
            f"{rel} is not a test module (test_*.py): a conftest, a package "
            "file or a helper runs under every test, so it is never GAGOS's"
        )
    if rel.startswith(GUARD_TEST_FOLDERS):
        return f"{rel} is in a folder of tests that judge GAGOS"
    named = judged_name(text, judges)
    if named:
        return (
            f"{rel} names {named}, which judges GAGOS: a test GAGOS writes may "
            "test what it may change, never what judges it"
        )
    return None


def fence_refusal(project_root: Path, rel: str, text: str) -> str | None:
    """:func:`fenced_test` for a test's proposed text, changed or new: what
    the editable list holds for the text on disk, held for the text written."""
    if not rel.startswith(TESTS):
        return None
    return fenced_test(rel, text, judge_modules(project_root))


def editable_python_files(project_root: Path) -> list[str]:
    """Tracked Python GAGOS may change, as POSIX paths, sorted."""
    root = Path(project_root)
    tracked = tracked_files(root, *PYTHON_SCOPE)
    evidence = organ_evidence(root)
    ci = judge_scripts(root)
    judges = judge_modules(root)
    editable = []
    for rel in tracked:
        if (
            not rel.endswith(".py")
            or rel.startswith(FROZEN)
            or forbidden(rel)
            or rel in evidence
            or rel in ci
            or not (root / rel).is_file()
        ):
            continue
        if rel.startswith(TESTS):
            try:
                text = (root / rel).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if fenced_test(rel, text, judges):
                continue
        editable.append(rel)
    return sorted(editable)


#: Rules GAGOS's checks read beyond the project's own selection. PLC0414, an
#: alias that does not rename (``import pytest as pytest``): ruff takes it for
#: an explicit re-export and stops reporting the import unused, so it hides an
#: F401 rather than fixing it. 2026-12-08 to 12-12 one Codex writer answered
#: nine F401 findings that way; each passed GAGOS's checks and both reviewers
#: had to reject it. Ruff does not report it in an ``__init__.py``, where the
#: same form is a package's real re-export. None is in the project.
_ALSO_SELECT = ("--extend-select", "PLC0414")


def _ruff(project_root: Path, rel: str, text: str, *extra: str) -> list[dict]:
    try:
        proc = _run(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--no-fix",
                "--force-exclude",
                "--output-format",
                "json",
                "--stdin-filename",
                rel,
                *_ALSO_SELECT,
                *extra,
                "-",
            ],
            project_root,
            text,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StaticCheckUnavailable(f"ruff could not run: {exc}") from exc
    if proc.returncode not in (0, 1):
        raise StaticCheckUnavailable(
            f"ruff exited {proc.returncode}: {(proc.stderr or '').strip()[:300]}"
        )
    _refuse_missing_ruff(proc)
    try:
        return json.loads(proc.stdout or "[]")
    except ValueError as exc:
        raise StaticCheckUnavailable(f"ruff's output is not JSON: {exc}") from exc


def _refuse_missing_ruff(proc: subprocess.CompletedProcess) -> None:
    """``python -m ruff`` ends with 1 where ruff is not installed, as it does
    when it found something: no answer must not be read as a clean one."""
    said = (proc.stderr or "").strip()
    if proc.returncode and "No module named" in said:
        raise StaticCheckUnavailable(f"ruff is not installed here: {said[:300]}")


def format_python_text(project_root: Path, rel: str, text: str) -> str:
    """*text* as the project's own ruff formats it: the layout CI requires.

    The workshop asked ruff what it warns about but never how it formats, and
    on 2026-11-04 GAGOS's PR #598 failed the required format gate: a correct
    rename (E741) made one line too long. A writer's Python text is formatted
    before its checks, so what is checked, tested and reviewed is what the gate
    accepts. Formatting changes layout only, and keeps the file's line endings;
    a text ruff cannot format (a syntax error) comes back as it was, for the
    parser's check to name.
    """
    try:
        proc = _run(
            [
                sys.executable,
                "-m",
                "ruff",
                "format",
                "--force-exclude",
                "--stdin-filename",
                rel,
                "-",
            ],
            project_root,
            text,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StaticCheckUnavailable(f"ruff could not run: {exc}") from exc
    _refuse_missing_ruff(proc)
    return proc.stdout if proc.returncode == 0 and proc.stdout else text


def _messages(raw: list[dict]) -> tuple[LintMessage, ...]:
    out = []
    for m in raw:
        code = m.get("code")
        syntax = code in (None, "invalid-syntax") or m.get("name") == "invalid-syntax"
        loc = m.get("location") or {}
        out.append(
            LintMessage(
                rule=None if syntax else code,
                severity=2 if syntax else 1,
                line=int(loc.get("row") or 0),
                column=int(loc.get("column") or 0),
                message=str(m.get("message", "")),
                fatal=syntax,
            )
        )
    return tuple(sorted(out, key=lambda x: (x.line, x.column, x.rule or "")))


def _comments(text: str) -> tuple[Comment, ...] | None:
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return None
    return tuple(
        Comment("Line", t.string[1:], t.start[0], t.end[0])
        for t in tokens
        if t.type == tokenize.COMMENT
    )


def _parse_errors(rel: str, text: str) -> tuple[str, ...]:
    try:
        ast.parse(text, filename=rel)
    except SyntaxError as exc:
        return (f"line {exc.lineno}: {exc.msg}",)
    return ()


def check_python_texts(
    project_root: Path, texts: Mapping[str, str], *, inline_off: bool = False
) -> dict[str, StaticResult]:
    """What ruff and the parser say about each text, keyed like *texts*.
    With *inline_off*, ruff runs again ignoring ``# noqa``, and every comment
    is returned, as :func:`silencing_refusal` needs."""
    root = Path(project_root)

    def one(item: tuple[str, str]) -> tuple[str, StaticResult]:
        rel, text = item
        messages = _messages(_ruff(root, rel, text))
        hidden = (
            _messages(_ruff(root, rel, text, "--ignore-noqa")) if inline_off else None
        )
        return rel, StaticResult(
            messages=messages,
            parse_errors=_parse_errors(rel, text),
            inline_off=hidden,
            comments=_comments(text) if inline_off else None,
        )

    with ThreadPoolExecutor(max_workers=_AT_ONCE) as pool:
        return dict(pool.map(one, texts.items()))


# --------------------------------------------------------------------- importers


def _bound_imports(text: str) -> set[str]:
    """The names a module's top-level and nested imports bind."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(a.asname or a.name for a in node.names if a.name != "*")
    return names


def module_of(rel: str) -> str:
    """``aios/a/b.py`` -> ``aios.a.b``; a package's ``__init__.py`` is the package."""
    parts = rel[: -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def import_refusal(
    project_root: Path, rel: str, before_text: str, after_text: str
) -> str | None:
    """Why removing these imports may break another module, or None. A name a
    module imports may be imported from it elsewhere (a re-export); ruff,
    which sees one file, reports it unused all the same."""
    removed = _bound_imports(before_text) - _bound_imports(after_text)
    if not removed:
        return None
    module = module_of(rel)
    parent, _, last = module.rpartition(".")
    tracked = tracked_files(project_root, "*.py")
    from_here = re.compile(
        rf"from\s+{re.escape(module)}\s+import\s+(\([^)]*\)|[^\n]*)", re.S
    )
    for other in tracked:
        if other == rel:
            continue
        try:
            source = (Path(project_root) / other).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if module not in source and not (parent and last in source):
            continue
        for name in sorted(removed):
            word = re.compile(rf"\b{re.escape(name)}\b")
            if any(word.search(m.group(1)) for m in from_here.finditer(source)) or (
                re.search(rf"\b{re.escape(module)}\.{re.escape(name)}\b", source)
                or (
                    parent
                    and re.search(
                        rf"from\s+{re.escape(parent)}\s+import\s+[^\n]*\b{re.escape(last)}\b",
                        source,
                    )
                    and re.search(rf"\b{re.escape(last)}\.{re.escape(name)}\b", source)
                )
            ):
                return (
                    f"the proposal removes the import of {name}, which another "
                    f"module ({Path(other).name}) takes from this one"
                )
    return None
