"""Small faults of the audit of December 2026, each kept from coming back."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from scripts import generate_sbom

ROOT = Path(__file__).resolve().parents[1]


def test_a_scoped_package_keeps_its_scope(tmp_path) -> None:
    """F1339: about 125 packages stood in the list under a wrong name."""
    lock = tmp_path / "package-lock.json"
    paths = (
        "node_modules/react",
        "node_modules/@types/react",
        "node_modules/a/node_modules/b",
        "node_modules/a/node_modules/@scope/c",
    )
    packages = {"": {}, **{path: {"version": "1.0.0"} for path in paths}}
    lock.write_text(json.dumps({"packages": packages}), encoding="utf-8")
    names = {c["name"] for c in generate_sbom._npm_components(lock)}
    assert names == {"react", "@types/react", "b", "@scope/c"}


def test_a_control_that_let_something_through_is_never_evidence() -> None:
    """F1364: a probe raised its own alarm inside the try that took any refusal for
    success, so it would have passed without the control."""
    source = (ROOT / "scripts/phase4_live_evidence.py").read_text(encoding="utf-8")
    swallowed = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Try):
            continue
        takes_all = any(
            h.type is None or getattr(h.type, "id", "") in {"Exception", "RuntimeError"}
            for h in node.handlers
        )
        if takes_all:
            swallowed += [
                f"line {n.lineno}"
                for part in node.body
                for n in ast.walk(part)
                if isinstance(n, ast.Raise)
                and getattr(getattr(n.exc, "func", None), "id", "") == "RuntimeError"
            ]
    assert swallowed == []
