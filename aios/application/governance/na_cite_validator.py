"""Validate N/A-BY-DESIGN code cites in the organ ledger.

Phase 3 absolute: every ``N/A-BY-DESIGN`` claim must carry a resolvable
``path::symbol`` cite.  This module is the mechanical gate that prevents
silent regression to hand-wavy claims or broken symbol paths.

Claims are read from both ``known_blockers`` and ``condition_verdicts`` -- see
:func:`na_cite_sources` for why reading only the former was a hole in one
direction and a self-starving guard in the other.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from aios.application.governance.organ_ledger import _default_ledger_path, load_ledger
from aios.domain.governance.contracts import OrganRecord

_PY_CITE_RE = re.compile(r"((?:[a-zA-Z]:)?[\w./\\-]+\.py)::(\w+(?:\.[\w*]+)?)")
_FE_CITE_RE = re.compile(
    r"((?:[a-zA-Z]:)?(?:[\w./\\-]*[/\\])?frontend[/\\][\w./\\-]+\.(?:tsx?|jsx?))"
    r"::(\w+(?:\.\w+)?)"
)
_TS_CLASS_RE = re.compile(r"\b(?:export\s+)?class\s+(\w+)\b")
_TS_FN_RE = re.compile(r"\b(?:export\s+)?(?:async\s+)?function\s+(\w+)\b")
_TS_METHOD_RE = re.compile(
    r"(?:^|(?<=[\n;{}]))[ \t]*"
    r"(?:(?:public|protected|private|static|async|override|readonly|get|set)\s+)*"
    r"(\w+)\s*\([^)]*\)\s*(?::\s*[\w.$<>\[\]| &]+)?\s*$"
)
_TS_NONCODE_RE = re.compile(
    r"""//[^\n]*|/\*.*?\*/|(["'\x60])(?:\\.|(?!\1)[^\\])*\1""", re.S
)


def _extract_cites_from_blocker(text: str) -> list[tuple[str, str]]:
    """Return (rel_path, symbol) pairs from one blocker string."""
    cites: list[tuple[str, str]] = []
    for match in _PY_CITE_RE.finditer(text):
        cites.append((match.group(1).replace("\\", "/"), match.group(2)))
    for match in _FE_CITE_RE.finditer(text):
        cites.append((match.group(1).replace("\\", "/"), match.group(2)))
    return cites


def _python_class_names(tree: ast.Module) -> set[str]:
    return {node.name for node in tree.body if isinstance(node, ast.ClassDef)}


def _python_module_functions(tree: ast.Module) -> set[str]:
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _python_class_methods(tree: ast.Module, class_name: str) -> set[str]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {
                child.name
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
    return set()


def _resolve_python_symbol(file_path: Path, symbol: str) -> str | None:
    """Return a violation message, or None when the symbol resolves."""
    try:
        source = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        return f"cannot read {file_path}: {exc}"

    try:
        tree = ast.parse(source, filename=str(file_path))
    except SyntaxError as exc:
        return f"cannot parse {file_path}: {exc}"

    if not isinstance(tree, ast.Module):
        return f"unexpected AST root in {file_path}"

    if symbol.endswith(".*"):
        class_name = symbol[:-2]
        if class_name in _python_class_names(tree):
            return None
        return f"class {class_name!r} not found in {file_path}"

    if "." in symbol:
        class_name, method_name = symbol.rsplit(".", 1)
        if class_name not in _python_class_names(tree):
            return f"class {class_name!r} not found in {file_path}"
        methods = _python_class_methods(tree, class_name)
        if method_name.endswith("*"):
            prefix = method_name[:-1]
            if not any(method.startswith(prefix) for method in methods):
                return (
                    f"no method matching {symbol!r} in {file_path} "
                    f"(expected prefix {prefix!r})"
                )
            return None
        if method_name not in methods:
            return f"method {symbol!r} not found in {file_path}"
        return None

    if symbol in _python_class_names(tree):
        return None
    if symbol in _python_module_functions(tree):
        return None
    return f"symbol {symbol!r} not found in {file_path}"


def _resolve_frontend_symbol(file_path: Path, symbol: str) -> str | None:
    """Return a violation message, or None when the symbol resolves."""
    try:
        source = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        return f"cannot read {file_path}: {exc}"

    source = _TS_NONCODE_RE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), source)
    classes = set(_TS_CLASS_RE.findall(source))
    functions = set(_TS_FN_RE.findall(source))

    if "." in symbol:
        class_name, method_name = symbol.rsplit(".", 1)
        declaration = re.search(
            rf"\bclass\s+{re.escape(class_name)}\b[^{{;]*{{", source
        )
        if declaration is None:
            return f"class {class_name!r} not found in {file_path}"
        depth = 1
        member_start = declaration.end()
        for brace in re.finditer(r"[{}]", source[member_start:]):
            position = declaration.end() + brace.start()
            if brace[0] == "{":
                if depth == 1 and method_name in _TS_METHOD_RE.findall(
                    source[member_start:position]
                ):
                    return None
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    break
                if depth == 1:
                    member_start = position + 1
        return f"method {symbol!r} not found in {file_path}"

    if symbol in classes or symbol in functions:
        return None
    return f"symbol {symbol!r} not found in {file_path}"


def na_cite_sources(record: OrganRecord) -> list[tuple[str, str]]:
    """Every N/A-BY-DESIGN-bearing string on one organ, tagged with its origin.

    Cites used to be read out of ``known_blockers`` alone, which was wrong in
    two directions at once.

    It left the N/A-BY-DESIGN verdicts written into ``condition_verdicts``
    entirely unvalidated -- 15 of them carrying 17 cites, none ever resolved,
    so a green organ could assert "C4 does not apply, see this symbol" against
    a symbol that no longer existed.

    And because C9 forbids a green organ from keeping any ``known_blockers``,
    the only validated population was one that shrinks every time an organ is
    correctly promoted. The count sat at exactly the floor of 10, so the next
    promotion would have tripped a canary whose stated job is to prove the gate
    is "exercising real cites" -- doing the right thing starved the guard.

    A permanent by-design N/A is a *verdict*, not a blocker: C4 is defined as
    "Tamper-evidence / integrity chain (or N/A-BY-DESIGN with cite)". So it
    belongs in condition_verdicts, where it survives promotion, and both places
    are read here.
    """
    sources: list[tuple[str, str]] = []
    for blocker in record.known_blockers:
        if "N/A-BY-DESIGN" in blocker:
            sources.append(("known_blockers", blocker))
    verdicts = record.condition_verdicts or {}
    for key in sorted(verdicts):
        text = str(verdicts[key])
        if "N/A-BY-DESIGN" in text:
            sources.append((f"condition_verdicts[{key}]", text))
    return sources


def validate_na_cites(
    records: tuple[OrganRecord, ...] | list[OrganRecord],
    *,
    repo_root: str | Path,
) -> tuple[str, ...]:
    """Return violation strings for unresolvable N/A-BY-DESIGN cites."""
    root = Path(repo_root).resolve()
    violations: list[str] = []

    for record in records:
        for origin, text in na_cite_sources(record):
            for rel_path, symbol in _extract_cites_from_blocker(text):
                file_path = (root / rel_path).resolve()
                if not file_path.is_relative_to(root):
                    issue = "path is outside the repository"
                elif not file_path.exists():
                    issue = "file does not exist"
                elif rel_path.endswith(".py"):
                    issue = _resolve_python_symbol(file_path, symbol)
                else:
                    issue = _resolve_frontend_symbol(file_path, symbol)
                if issue is not None:
                    violations.append(
                        f"organ_id {record.organ_id} ({record.name}) {origin} "
                        f"N/A-BY-DESIGN cite {rel_path}::{symbol} — {issue}"
                    )

    return tuple(violations)


def validate_shipped_na_cites(repo_root: str | Path | None = None) -> tuple[str, ...]:
    """Validate N/A-BY-DESIGN cites in the shipped ledger."""
    root = Path(repo_root or Path(__file__).resolve().parents[3]).resolve()
    records = load_ledger(_default_ledger_path(root))
    return validate_na_cites(records, repo_root=root)


__all__ = [
    "na_cite_sources",
    "validate_na_cites",
    "validate_shipped_na_cites",
    "_extract_cites_from_blocker",
]
