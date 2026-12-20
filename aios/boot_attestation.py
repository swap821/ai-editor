"""Boot attestation module for GAGOS AI-OS.

Computes a SHA-256 Merkle hash of the frozen security spine files and records
it at boot time to detect tampering.  This module READS files in aios/security/
but lives outside that directory — the security spine is FOUNDATION_LOCK frozen.

A tamper is sticky (the operator's decision, 2026-12-19). Each entry records
the *baseline*: the spine hash the operator trusts, set by the first boot or by
his re-baseline (``scripts/rebaseline_boot.py``). A boot whose spine differs
from the baseline is TAMPERED, and so is every boot after it, even one whose
files were put back, until he re-baselines. Before this, a changed spine only
became the next boot's "previous hash", so one TAMPERED line was followed by
"valid" ones and the tampered spine was trusted from the second boot on.

Residuals, by design of a local, unsigned log: anything that can write the log
can deceive it -- deleting it, or emptying it to blank lines, starts again at
"first_boot", and a forged or truncated last entry carries whatever baseline
it names. Two boots at the same
instant both read the same last entry before either appends. Only a signature
anchored outside this machine would close these.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from aios.logging_config import get_logger

logger = get_logger(__name__)

REBASELINE_COMMAND = "python scripts/rebaseline_boot.py"


def compute_spine_hash(spine_dir: Path) -> str:
    """Compute a SHA-256 Merkle tree hash over all .py files in *spine_dir*.

    Files are sorted by name for determinism.  The Merkle tree is built by
    hashing each file's content individually, then hashing the concatenation
    of all individual file hashes (hex-encoded, in sorted filename order).

    Returns the hex-encoded root hash.
    """
    py_files = sorted(spine_dir.glob("*.py"), key=lambda p: p.name)

    file_hashes: list[str] = []
    for fp in py_files:
        content = fp.read_bytes()
        file_hashes.append(hashlib.sha256(content).hexdigest())

    # Root hash: SHA-256 of the concatenation of all leaf hashes
    combined = "".join(file_hashes).encode("utf-8")
    return hashlib.sha256(combined).hexdigest()


def verify_spine_integrity(spine_dir: Path, expected_hash: str) -> bool:
    """Compare the current Merkle hash of *spine_dir* to *expected_hash*."""
    current_hash = compute_spine_hash(spine_dir)
    return current_hash == expected_hash


def _paths(project_root: Path) -> tuple[Path, Path, Path]:
    spine_dir = project_root / "aios" / "security"
    audit_dir = project_root / ".aios" / "audit"
    return spine_dir, audit_dir, audit_dir / "boot-attestation.jsonl"


def _last_line(log_path: Path) -> Optional[str]:
    """The log's last non-empty line, read from the end of the file.

    The log only grows (the live one passed 300,000 lines), so reading it
    whole at every boot costs more each time; the last line is all a boot
    needs."""
    if not log_path.exists():
        return None
    with log_path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        buf = b""
        while pos > 0:
            step = min(4096, pos)
            pos -= step
            fh.seek(pos)
            buf = fh.read(step) + buf
            stripped = buf.rstrip()
            if b"\n" in stripped:
                return stripped.rsplit(b"\n", 1)[1].decode("utf-8", "replace")
        stripped = buf.rstrip()
        return stripped.decode("utf-8", "replace") if stripped else None


def _read_last(log_path: Path) -> tuple[Optional[str], Optional[dict]]:
    """(the last line, its entry); the entry is None when the line is not a
    JSON object."""
    line = _last_line(log_path)
    if line is None:
        return None, None
    try:
        parsed = json.loads(line)
    except (ValueError, RecursionError):
        # RecursionError: a forged line of deeply nested brackets. Unreadable
        # is TAMPERED, never a crash that skips the boot's own entry.
        return line, None
    return line, parsed if isinstance(parsed, dict) else None


def _baseline(last: dict) -> tuple[Optional[str], bool]:
    """(baseline hash, still tampered) carried by the log's last entry.

    An entry written before 2026-12-19 has no ``baseline_hash``. For it the
    last boot's own outcome is the starting point: a TAMPERED one keeps the
    hash it was compared against, anything else trusts its own hash. Earlier
    history is not re-judged."""
    tampered = last.get("integrity") == "TAMPERED"
    if "baseline_hash" in last:
        return last.get("baseline_hash"), tampered
    if tampered:
        return last.get("previous_hash"), True
    return last.get("spine_hash"), False


def _append(audit_dir: Path, log_path: Path, entry: dict) -> None:
    """Append *entry* as its own line. A last line without its newline (a
    torn write, a hand edit) is ended first, or the entry would be glued onto
    it and read as unreadable -- a re-baseline would then not take."""
    audit_dir.mkdir(parents=True, exist_ok=True)
    lead = ""
    if log_path.exists() and log_path.stat().st_size:
        with log_path.open("rb") as fh:
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                lead = "\n"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(lead + json.dumps(entry) + "\n")


def attest_boot(project_root: Path) -> dict:
    """Run the boot attestation flow.

    1. Compute the current spine hash.
    2. Read the last entry of the JSONL audit log, and from it the baseline.
    3. Determine integrity status.
    4. Append a new attestation entry to the log.
    5. Return a summary dict.

    An unreadable last entry is TAMPERED with no baseline: what the spine
    should be is unknown, so nothing is trusted until the operator
    re-baselines.

    Returns
    -------
    dict with keys:
        hash          — current spine Merkle hash (hex)
        previous_hash — last recorded hash (hex) or None on first boot
        baseline_hash — the trusted hash this boot was compared against (its
                        own hash on first_boot; None when the last entry was
                        unreadable)
        integrity     — "valid" | "first_boot" | "TAMPERED"
    """
    spine_dir, audit_dir, log_path = _paths(project_root)

    current_hash = compute_spine_hash(spine_dir)
    line, last = _read_last(log_path)

    previous_hash: Optional[str] = last.get("spine_hash") if last else None
    if line is None:
        integrity, baseline_hash = "first_boot", current_hash
    elif last is None:
        integrity, baseline_hash = "TAMPERED", None
    else:
        baseline_hash, still_tampered = _baseline(last)
        if still_tampered or baseline_hash is None or current_hash != baseline_hash:
            integrity = "TAMPERED"
        else:
            integrity = "valid"

    # Count files hashed
    py_files = sorted(spine_dir.glob("*.py"), key=lambda p: p.name)
    files_hashed = len(py_files)

    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "spine_hash": current_hash,
        "previous_hash": previous_hash,
        "baseline_hash": baseline_hash,
        "integrity": integrity,
        "files_hashed": files_hashed,
    }
    _append(audit_dir, log_path, entry)
    if integrity == "TAMPERED":
        logger.warning(
            "boot_attestation_tampered",
            spine_hash=current_hash[:16],
            baseline_hash=str(baseline_hash or "none")[:16],
            remedy=f"check aios/security/, then run {REBASELINE_COMMAND} in a terminal",
        )

    return {
        "hash": current_hash,
        "previous_hash": previous_hash,
        "baseline_hash": baseline_hash,
        "integrity": integrity,
    }


def attestation_state(project_root: Path) -> dict:
    """What a re-baseline would change, read without writing anything."""
    spine_dir, _audit_dir, log_path = _paths(project_root)
    line, last = _read_last(log_path)
    if line is None:
        last_integrity, baseline_hash, tampered = None, None, False
    elif last is None:
        last_integrity, baseline_hash, tampered = "unreadable", None, True
    else:
        last_integrity = last.get("integrity")
        baseline_hash, tampered = _baseline(last)
    return {
        "current_hash": compute_spine_hash(spine_dir),
        "files": sorted(p.name for p in spine_dir.glob("*.py")),
        "last_integrity": last_integrity,
        "last_ts": last.get("ts") if last else None,
        "last_spine_hash": last.get("spine_hash") if last else None,
        "baseline_hash": baseline_hash,
        "tampered": tampered,
    }


def _lines_backward(log_path: Path, limit_bytes: int):
    """The log's non-empty lines, last first; yields None once *limit_bytes*
    have been read without reaching the start."""
    with log_path.open("rb") as fh:
        pos = fh.seek(0, os.SEEK_END)
        tail = b""
        read = 0
        while pos > 0:
            if read >= limit_bytes:
                yield None
                return
            step = min(65536, pos, limit_bytes - read)
            pos -= step
            read += step
            fh.seek(pos)
            parts = (fh.read(step) + tail).split(b"\n")
            tail = parts[0]
            for line in reversed(parts[1:]):
                if line.strip():
                    yield line.rstrip(b"\r")
        if tail.strip():
            yield tail.rstrip(b"\r")


def baseline_began(project_root: Path, *, limit_bytes: int = 2 << 20) -> Optional[str]:
    """How the log's last baseline came to be: "rebaselined" when the
    unbroken run of entries at the log's end that share its baseline holds
    the operator's re-baseline, otherwise the integrity of that run's first
    entry ("first_boot" when the log started again). None when the log is
    missing, a line in the run cannot be read, or the run reaches back
    further than *limit_bytes*: an origin that cannot be shown is not one.

    The health watch asks this when the log trusts a different baseline from
    the one it saw before (2026-12-20 review: a deleted log and two boots
    between two of its runs left a first_boot it never saw, and the new
    baseline was adopted in silence). A forged log can still deceive it."""
    _spine_dir, _audit_dir, log_path = _paths(project_root)
    if not log_path.exists():
        return None
    baseline: Optional[str] = None
    began: Optional[str] = None
    at_end = True
    for raw in _lines_backward(log_path, limit_bytes):
        if raw is None:
            return None
        try:
            entry = json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, RecursionError):
            return None
        if not isinstance(entry, dict):
            return None
        hash_, _tampered = _baseline(entry)
        if at_end:
            baseline, at_end = hash_, False
        elif hash_ != baseline:
            break
        began = str(entry.get("integrity"))
        if began == "rebaselined":
            return began
    return began


def rebaseline(project_root: Path, *, by: str, expected_hash: str) -> dict:
    """The operator's act: trust the spine as it is now.

    Appends a ``rebaselined`` entry whose baseline is the current hash, so the
    next boot reads "valid" if nothing changes again. *expected_hash* is the
    hash he was shown and approved; if the spine hashes to anything else now,
    nothing is written. Only ``scripts/rebaseline_boot.py`` calls this, after he
    has typed approve at a terminal -- though, like the log itself, it guards
    nothing against code that can already write files here."""
    if not by.strip():
        raise ValueError("a re-baseline names who made it")
    _spine_dir, audit_dir, log_path = _paths(project_root)
    state = attestation_state(project_root)
    if state["current_hash"] != expected_hash:
        raise ValueError(
            "the spine changed after it was shown: approved "
            f"{expected_hash[:16]}, now {state['current_hash'][:16]}; nothing written"
        )
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "spine_hash": state["current_hash"],
        "previous_hash": state["last_spine_hash"],
        "baseline_hash": state["current_hash"],
        "previous_baseline": state["baseline_hash"],
        "integrity": "rebaselined",
        "files_hashed": len(state["files"]),
        "by": by,
    }
    _append(audit_dir, log_path, entry)
    _line, written = _read_last(log_path)
    if (
        not written
        or written.get("integrity") != "rebaselined"
        or (written.get("baseline_hash") != expected_hash)
    ):
        raise RuntimeError("the re-baseline entry is not the log's last entry")
    return entry
