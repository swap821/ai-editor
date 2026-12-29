"""Count Claude Code's steps from its local record."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

from aios.policy.credential_paths import is_credential_path

_TOKENS = re.compile(
    rb'\s*("(?:[^"\\\x00-\x1f]++|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*+"'
    rb"|[{}\[\]:,]|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null)"
)
_STAMP = re.compile(rb'"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z)"')
_COMMANDS = {"Bash", "PowerShell"}
_WRITES = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def _timestamp(line: bytes) -> datetime | None:
    line = line.strip()
    if not line.startswith(b"{") or not line.endswith(b"}"):
        return None
    # A broken row must not decide where to seek or stop.
    closing = []
    want = "value"
    position = 0
    timestamp_key = False
    stamp = None
    for match in _TOKENS.finditer(line):
        if match.start() != position:
            return None
        position = match.end()
        token = match[1]
        if (
            closing
            and token == closing[-1]
            and want in {"next", "first key", "first value"}
        ):
            closing.pop()
            want = "next"
        elif want in {"first key", "key"} and token.startswith(b'"'):
            timestamp_key = len(closing) == 1 and token == b'"timestamp"'
            want = "colon"
        elif want == "colon" and token == b":":
            want = "value"
        elif want in {"first value", "value"} and token not in {b"}", b"]", b":", b","}:
            if timestamp_key:
                stamp = _STAMP.fullmatch(token)
                timestamp_key = False
            if token == b"{":
                closing.append(b"}")
                want = "first key"
            elif token == b"[":
                closing.append(b"]")
                want = "first value"
            else:
                want = "next"
        elif closing and want == "next" and token == b",":
            want = "key" if closing[-1] == b"}" else "value"
        else:
            return None
    if stamp is not None and not closing and position == len(line):
        try:
            return datetime.fromisoformat(stamp[1].decode("ascii"))
        except ValueError:
            pass
    return None


def _seek_day(log: BinaryIO, start: datetime, size: int) -> None:
    # Keep the last known start of a line below the search window.
    low, high = 0, size
    while high - low > 8192:
        mid = (low + high) // 2
        log.seek(mid - 1)
        while log.tell() < high:
            tail = log.readline(min(65536, high - log.tell()))
            if not tail or tail.endswith(b"\n"):
                break
        at = None
        while log.tell() < high and at is None:
            line = log.readline()
            if not line:
                break
            at = _timestamp(line)
        if at is not None and at < start:
            low = log.tell()
        else:
            high = mid
    log.seek(low)


def _steps(path: Path, start: datetime, end: datetime):
    stat = path.stat()
    if stat.st_mtime <= start.timestamp():
        return
    with path.open("rb") as log:
        _seek_day(log, start, stat.st_size)
        for line in log:
            at = _timestamp(line)
            if at is None or at < start:
                continue
            if at >= end:
                break
            if b'"tool_use"' not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(row, dict) or row.get("type") != "assistant":
                continue
            message = row.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, list):
                continue
            cwd = row.get("cwd")
            folder = (
                Path(os.path.normpath(cwd)) if isinstance(cwd, str) and cwd else None
            )
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool_use":
                    continue
                name, args = part.get("name"), part.get("input")
                if not isinstance(name, str):
                    continue
                field = "notebook_path" if name == "NotebookEdit" else "file_path"
                value = args.get(field) if isinstance(args, dict) else None
                file = None
                if (
                    (name == "Read" or name in _WRITES)
                    and isinstance(value, str)
                    and value
                ):
                    file = Path(os.path.normpath((folder or Path()) / value))
                yield at, name, folder, file


def observed(start: datetime, end: datetime) -> dict[str, Any] | None:
    """What Claude Code did in the laptop's day, with just counts and local proof."""
    if os.environ.get("AIOS_GAGOS_WATCHES_CLAUDE_CODE", "1").strip() == "0":
        return None
    home = os.environ.get("CLAUDE_CONFIG_DIR")
    projects = (Path(home) if home else Path.home() / ".claude") / "projects"
    zone = start.tzinfo
    start, end = start.astimezone(), end.astimezone()
    times: set[datetime] = set()
    folders: Counter[str] = Counter()
    commands = 0
    read: set[Path] = set()
    written: set[Path] = set()
    keys: dict[Path, str] = {}
    for directory, _, names in os.walk(projects):
        if Path(directory) == projects:
            continue
        for filename in names:
            if not filename.endswith(".jsonl"):
                continue
            try:
                steps = list(_steps(Path(directory) / filename, start, end))
            except OSError:
                continue
            for at, name, folder, file in steps:
                times.add(at)
                if folder and folder.name:
                    folders[" ".join(folder.name.split())] += 1
                commands += name in _COMMANDS
                if file is None or not file.name:
                    continue
                (read if name == "Read" else written).add(file)
                relative = (
                    file.relative_to(folder)
                    if folder and file.is_relative_to(folder)
                    else file.name
                )
                if is_credential_path(relative):
                    keys[file] = " ".join(file.name.split())
    if not times:
        return None

    moments = sorted(times)
    gaps = ((b - a).total_seconds() for a, b in zip(moments, moments[1:]))
    worked = sum(gap for gap in gaps if gap < 900)
    if worked < 3600:
        amount, unit = (worked + 30) // 60, "minute"
    else:
        amount, unit = ((worked + 900) // 1800) / 2, "hour"
    duration = f"{amount:g} {unit}{'' if amount == 1 else 's'}"
    counts = [
        f"{n:,} {one if n == 1 else many}"
        for n, one, many in (
            (commands, "command", "commands"),
            (len(read), "file read", "files read"),
            (len(written), "file written", "files written"),
        )
        if n
    ]
    text = f"Claude Code worked here for about {duration}"
    text += f": {', '.join(counts)}." if counts else "."
    proof = [
        f"From {moments[0].astimezone(zone):%H:%M} "
        f"to {moments[-1].astimezone(zone):%H:%M} by the laptop's clock."
    ]
    proof.extend(f"{name}: {n:,} steps" for name, n in folders.most_common(4))
    if keys:
        files = "file that looks" if len(keys) == 1 else "files that look"
        text += f" It touched {len(keys):,} {files} like a key."
        proof.extend(sorted(set(keys.values())))
    proof.append("I only read the record Claude Code keeps itself; I do not stop it.")
    return {"text": text, "proof": proof}
