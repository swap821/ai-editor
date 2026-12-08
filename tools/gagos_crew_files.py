"""File tools for an agent whose command line has none of its own that holds
GAGOS's crew posture: Codex (2026-12-08, the operator: "work on codex models
as agent just like claude code").

A Claude Code agent reads and edits its masked copy with Claude Code's own
file tools, which stay inside its directory. Codex's own file tool,
``apply_patch``, does not: before refusing a write outside its workspace it
checks the patch against the outside file, and its answer tells the model
whether that file exists and holds a guessed line (``tools/codex_agent_probe``,
2026-12-07). GAGOS therefore takes ``apply_patch`` away from Codex (see
:func:`aios.core.plan_cli.codex_agent_catalog`) and gives it these instead,
served by GAGOS's own MCP server (``tools/gagos_crew_mcp.py --files``):

* ``read_file``, ``list_files`` and ``search`` read only the agent's copy,
  which is already masked (what the copy hid, it never had);
* ``write_file`` and ``edit_file`` write only inside it.

Every path is resolved first (a link or junction is followed) and refused
unless it lands inside the copy. A refusal says why in GAGOS's own words, never
with a path of the operator's machine. Deleting is not offered, as Claude
Code's agents are not offered it.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from pathlib import Path

#: The most a read gives at once: lines, and characters of one line.
READ_LINES = 2000
LINE_CHARS = 2000
#: The most ``list_files`` names and ``search`` matches it gives.
LIST_MAX = 500
SEARCH_MAX = 200
#: A file larger than this is never read or searched whole.
FILE_MAX_BYTES = 2_000_000
#: Folders no tool walks into.
SKIPPED_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "dist"})


class ToolRefused(Exception):
    """A refusal whose message is GAGOS's own words, safe to tell the agent."""


def inside(root: Path, path: str) -> Path:
    """*path* (relative to *root*, or absolute inside it), resolved; refused
    unless it lands inside *root*."""
    if not isinstance(path, str) or not path.strip():
        raise ToolRefused("name a file of your workspace")
    base = Path(root).resolve()
    given = Path(path.strip())
    target = (given if given.is_absolute() else base / given).resolve()
    if target != base and base not in target.parents:
        raise ToolRefused("that path is outside your workspace")
    return target


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(Path(root).resolve()).as_posix()


def _walk(root: Path, start: Path):
    base = Path(root).resolve()
    for path in sorted(start.rglob("*")):
        if any(part in SKIPPED_DIRS for part in path.relative_to(base).parts):
            continue
        if path.is_file():
            # rglob does not follow a link out, but a file may itself be one.
            resolved = path.resolve()
            if resolved == base or base in resolved.parents:
                yield path


def _text(path: Path) -> str:
    if not path.is_file():
        raise ToolRefused("no such file in your workspace")
    if path.stat().st_size > FILE_MAX_BYTES:
        raise ToolRefused("that file is too large to read whole")
    return path.read_bytes().decode("utf-8", errors="replace")


def read_file(root: Path, args: dict) -> str:
    """The file's lines, numbered from *offset* (1-based), at most *limit*."""
    path = inside(root, args.get("path"))
    lines = _text(path).splitlines()
    offset = max(1, int(args.get("offset") or 1))
    limit = max(1, min(READ_LINES, int(args.get("limit") or READ_LINES)))
    shown = lines[offset - 1 : offset - 1 + limit]
    if not shown:
        return f"(the file has {len(lines)} lines)"
    body = "\n".join(
        f"{n:>6}\t{line[:LINE_CHARS]}" for n, line in enumerate(shown, offset)
    )
    rest = len(lines) - (offset - 1 + len(shown))
    return body + (f"\n({rest} more lines: read on with offset)" if rest > 0 else "")


def list_files(root: Path, args: dict) -> str:
    """The workspace's files under *path*, matching the glob *pattern*."""
    start = inside(root, args.get("path") or ".")
    if not start.is_dir():
        raise ToolRefused("no such folder in your workspace")
    pattern = str(args.get("pattern") or "*")
    names = [
        _rel(root, p)
        for p in _walk(root, start)
        if fnmatch.fnmatch(p.name, pattern) or fnmatch.fnmatch(_rel(root, p), pattern)
    ]
    more = len(names) - LIST_MAX
    return "\n".join(names[:LIST_MAX]) + (f"\n({more} more)" if more > 0 else "") or (
        "(no files match)"
    )


def search(root: Path, args: dict) -> str:
    """Lines matching the regular expression *pattern*, as ``file:line: text``,
    in files under *path* whose name matches the glob *glob*."""
    try:
        regex = re.compile(str(args.get("pattern") or ""))
    except re.error as exc:
        raise ToolRefused(f"not a regular expression: {exc.msg}") from None
    start = inside(root, args.get("path") or ".")
    files = [start] if start.is_file() else list(_walk(root, start))
    glob = str(args.get("glob") or "*")
    hits: list[str] = []
    for path in files:
        if not fnmatch.fnmatch(path.name, glob) or path.stat().st_size > FILE_MAX_BYTES:
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        for n, line in enumerate(text.splitlines(), 1):
            if regex.search(line):
                hits.append(f"{_rel(root, path)}:{n}: {line.strip()[:LINE_CHARS]}")
                if len(hits) >= SEARCH_MAX:
                    return "\n".join(hits) + f"\n(stopped at {SEARCH_MAX} matches)"
    return "\n".join(hits) or "(no matches)"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def write_file(root: Path, args: dict) -> str:
    """The whole file, written (created if absent)."""
    path = inside(root, args.get("path"))
    if path.is_dir():
        raise ToolRefused("that is a folder")
    content = args.get("content")
    if not isinstance(content, str):
        raise ToolRefused("give the file's whole content as text")
    _write(path, content)
    return f"wrote {_rel(root, path)}"


def edit_file(root: Path, args: dict) -> str:
    """*old_string* replaced by *new_string*, which must occur exactly once
    (or everywhere, with *replace_all*). A file with Windows line endings
    keeps them."""
    path = inside(root, args.get("path"))
    old, new = args.get("old_string"), args.get("new_string")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        raise ToolRefused("give old_string (not empty) and new_string")
    raw = _text(path)
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    count = text.count(old)
    if count == 0:
        raise ToolRefused("old_string is not in the file")
    if count > 1 and not args.get("replace_all"):
        raise ToolRefused(
            f"old_string occurs {count} times: give more of the text around it"
        )
    text = text.replace(old, new)
    _write(path, text.replace("\n", "\r\n") if crlf else text)
    return f"edited {_rel(root, path)} ({count} place{'s' if count > 1 else ''})"


_PATH = {"type": "string", "description": "A path inside your workspace."}

SPECS: dict[str, dict] = {
    "read_file": {
        "description": "Read a file of your workspace: its lines, numbered.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "offset": {"type": "integer", "description": "First line (1-based)."},
                "limit": {"type": "integer", "description": "How many lines."},
            },
            "required": ["path"],
        },
    },
    "list_files": {
        "description": "List the files of your workspace under a folder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {**_PATH, "description": "A folder (default: all)."},
                "pattern": {"type": "string", "description": "A glob, e.g. *.py."},
            },
        },
    },
    "search": {
        "description": "Search your workspace's files for a regular expression.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {**_PATH, "description": "A folder or file (default: all)."},
                "glob": {"type": "string", "description": "Only file names matching."},
            },
            "required": ["pattern"],
        },
    },
    "write_file": {
        "description": "Write a whole file in your workspace (created if absent).",
        "inputSchema": {
            "type": "object",
            "properties": {"path": _PATH, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    "edit_file": {
        "description": (
            "Replace old_string by new_string in a file of your workspace; "
            "old_string must occur once unless replace_all is true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": _PATH,
                "old_string": {"type": "string"},
                "new_string": {"type": "string"},
                "replace_all": {"type": "boolean"},
            },
            "required": ["path", "old_string", "new_string"],
        },
    },
}

_TOOLS: dict[str, Callable[[Path, dict], str]] = {
    "read_file": read_file,
    "list_files": list_files,
    "search": search,
    "write_file": write_file,
    "edit_file": edit_file,
}


def file_tools(root: Path) -> dict[str, Callable[[dict], str]]:
    """The five tools, bound to the copy at *root*."""
    return {name: (lambda args, f=f: f(root, args)) for name, f in _TOOLS.items()}
