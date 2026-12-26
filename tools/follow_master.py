"""GAGOS's first reflex: after the operator's merge it updates itself.

"merged" is what they wrote most: 209 of 1,094 messages since July (counted
2026-12-23). Each time a person then fetched master, stopped the backend and
started it again; a quarter of the merges waited more than two hours for it. The
watchdog that runs ``daily_backend.py up`` every 15 minutes now does it.

Only the operator merges, so nothing runs here that they did not accept. The
reflex waits for the next quarter-hour while GitHub has not passed the required
checks, while GAGOS works its hour, and while somebody uses GAGOS or a permission
is open. It leaves the step to a person when files were changed here by hand, or
when something must be installed or built first, and says so once.
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from aios import config

#: The checks master's branch protection requires.
REQUIRED = ("backend", "frontend", "format-gate")
#: A change here needs ``pip install``, ``npm ci`` or a new sandbox image first.
BY_HAND = re.compile(r"(^|/)(requirements[^/]*\.txt|package-lock\.json|Dockerfile\S*)$")
#: Reasons that do not pass by themselves: the operator is told.
CHANGED_HERE = "files were changed here by hand"
NOT_CONTINUED = "master does not continue what runs here"
INSTALL_FIRST = "something must be installed first"
FOR_A_PERSON = (CHANGED_HERE, NOT_CONTINUED, INSTALL_FIRST)
#: Used this recently, a restart would cut somebody off.
IN_USE_S = 10 * 60
#: GAGOS's hourly job starts at this minute. An update takes a few minutes, twelve
#: at the most: none begins just before.
HOUR_STARTS_AT, AN_UPDATE_MIN = 50, 12


@dataclass(frozen=True)
class Step:
    """From what runs here to the operator's newest merge."""

    before: str
    after: str
    titles: tuple[str, ...]


def _out(command: list[str], cwd: Path, limit_s: float = 60) -> Optional[str]:
    """What *command* prints, or None when it failed."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=limit_s,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def check_runs(repo: Path, sha: str) -> Optional[list[dict[str, Any]]]:
    """GitHub's checks of one commit; None when it did not answer."""
    said = _out(
        [
            "gh",
            "api",
            f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs?per_page=100",
            "--jq",
            "[.check_runs[] | {name, status, conclusion}]",
        ],
        repo,
        limit_s=30,
    )
    return None if said is None else json.loads(said)


def _why_untested(
    repo: Path, sha: str, checks: Callable[[Path, str], Optional[list[dict[str, Any]]]]
) -> str:
    """Why these exact files do not count as tested; "" when they do."""
    commits = [sha]
    # A merge holds the files of the pull request it merged, tested before it.
    merged = _out(["git", "rev-parse", "--verify", "--quiet", f"{sha}^2"], repo)
    if merged and _out(["git", "diff", "--quiet", merged, sha], repo) is not None:
        commits.append(merged)
    why = "GitHub did not answer"
    for commit in commits:
        runs = checks(repo, commit)
        if runs is None:
            continue
        said = {
            name: {r.get("conclusion") for r in runs if r.get("name") == name}
            for name in REQUIRED
        }
        if all(found == {"success"} for found in said.values()):
            return ""
        failed = [n for n, found in said.items() if found - {"success", None}]
        why = (
            f"GitHub's checks failed: {', '.join(failed)}"
            if failed
            else "GitHub has not finished testing it"
        )
    return why


def _newest(db: Path, sql: str) -> float:
    """The newest moment *sql* finds in *db*, in seconds; 0 when there is none."""
    if not db.is_file():
        return 0.0
    with closing(sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)) as conn:
        value = conn.execute(sql).fetchone()[0]
    if value is None or isinstance(value, (int, float)):
        return float(value or 0)
    when = datetime.fromisoformat(str(value))
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


def _why_in_use(now: float) -> str:
    """Why a restart would disturb somebody now; "" when it would not."""
    try:
        used = max(
            _newest(
                config.REPRESENTATIVE_CONTEXT_DB_PATH,
                "SELECT MAX(recorded_at) FROM representative_context_receipts",
            ),
            _newest(
                config.CORTEX_BUS_DB,
                "SELECT MAX(created_at) FROM cortex_events WHERE event_type LIKE 'turn.%'",
            ),
        )
        asked = _newest(
            config.APPROVAL_DB_PATH, "SELECT MAX(expires_at) FROM approval_pending"
        )
    except (sqlite3.Error, ValueError) as exc:
        return f"it cannot be told whether GAGOS is in use ({type(exc).__name__})"
    if asked > now:
        return "a permission is open"
    return "GAGOS was used just now" if now - used < IN_USE_S else ""


def runs_here(repo: Path, step: Step) -> bool:
    """Whether this checkout already holds *step*."""
    return _out(["git", "rev-parse", "HEAD"], repo) == step.after


def why_not_now(now: float) -> str:
    """Why nothing may be stopped at this moment; "" when it may."""
    if (config.DATA_DIR / "gagos_daily" / "job.lock").exists():
        return "GAGOS works its hour"
    if 0 < HOUR_STARTS_AT - time.gmtime(now).tm_min <= AN_UPDATE_MIN:
        return "GAGOS's hour starts soon"
    return _why_in_use(now)


def next_step(
    repo: Path,
    *,
    refused: Optional[str] = None,
    checks: Callable[[Path, str], Optional[list[dict[str, Any]]]] = check_runs,
    now: Callable[[], float] = time.time,
) -> tuple[Optional[Step], str]:
    """The step to master, or None and the reason. Changes nothing but the fetch."""

    def git(*args: str) -> Optional[str]:
        return _out(["git", *args], repo)

    if git("fetch", "-q", "origin", "master") is None:
        return None, "GitHub did not answer"
    before, after = git("rev-parse", "HEAD"), git("rev-parse", "origin/master")
    if not before or not after or before == after:
        return None, "up to date"
    if after == refused:
        return None, f"{after[:8]} did not start here; that is for a person"
    if git("branch", "--show-current") != "master" or git(
        "status", "--porcelain", "--untracked-files=no"
    ):
        return None, CHANGED_HERE
    if git("merge-base", "--is-ancestor", before, after) is None:
        return None, NOT_CONTINUED
    changed = (git("diff", "--name-only", before, after) or "").splitlines()
    by_hand = [name for name in changed if BY_HAND.search(name)]
    if by_hand:
        return None, f"{INSTALL_FIRST}: {', '.join(by_hand)}"
    why = why_not_now(now()) or _why_untested(repo, after, checks)
    if why:
        return None, why
    log = git("log", "--first-parent", "--format=%s%x1f%b%x1e", f"{before}..{after}")
    titles = []
    for entry in (log or "").split("\x1e"):
        subject, _, body = entry.strip().partition("\x1f")
        # GitHub writes the pull request's own title below "Merge pull request #7".
        titled = subject.startswith("Merge pull request") and body.strip()
        if subject:
            titles.append(body.strip().splitlines()[0] if titled else subject)
    return Step(before, after, tuple(titles)), ""


def take(repo: Path, step: Step) -> bool:
    """Bring this checkout to the operator's merge."""
    return _out(["git", "merge", "-q", "--ff-only", step.after], repo) is not None


def back(repo: Path, step: Step) -> bool:
    """Return to what ran before. ``--keep`` refuses rather than lose a change."""
    return _out(["git", "reset", "-q", "--keep", step.before], repo) is not None
