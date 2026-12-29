#!/usr/bin/env python3
"""Health watch: notice what breaks while nobody is looking, fix what is safe, tell the operator.

Personal-dependability items 2 and 3 (operator, 2026-10-12): Ollama went down
mid-session and nobody knew; nightly CI failures went unseen for five days.
`doctor` reports both when asked, and nothing asks.

One run (``--once``; a scheduled task runs it every 30 minutes):

* **Ollama.** The same check `doctor` makes (``OllamaClient().list_models()``
  against ``config.OLLAMA_HOST``). If it is down, start it -- the same
  ``ollama app.exe`` the operator's Startup shortcut launches, or ``ollama
  serve`` when only the CLI is installed -- wait, check again, and report the
  outcome either way. A restart that did not bring it back is an alert, not a
  silence.
* **CI on master.** ``gh run list`` for master. A workflow whose LATEST completed
  run FAILED (failure, timed out, startup failure) -- master is red right now --
  is reported ONCE per failed run;
  the reported run ids persist in a state file, so a red nightly is one alert,
  not one every half hour.
* **CI that is stuck, on any branch** (2026-12-13). A run that is not failing
  can still hold a PR for hours: on 2026-12-12 a Windows job crawled through
  Hugging Face rate-limit retries for 2 h 47 min, and after a burst of merges
  master's CI sat queued for an hour behind runs of branches already merged.
  Both times this watch said "0 failed". A run still queued after 30 minutes,
  or running past twice its workflow's usual time (the median of its recent
  successful runs), rings once, with every stuck run named in one line.
* **The open pull requests** (2026-12-22). ``gh pr list``: which are ready
  for his merge, behind master, still running, failing or from outside. It
  leaves the reading in ``pulls.json`` for GAGOS's brief, whose "ready for your
  merge" is then a new wait, and rings once.
* **GAGOS's brief** (2026-11-24, the operator: GAGOS should behave like
  Jarvis; his choice of what rings). The same brief the face opens with, read
  from GAGOS's stores by the face's own providers. The doorbell rings once for
  each thing that BROKE and once when something NEW starts waiting on him; a
  wait that stands never rings twice, and one that ends and comes back rings
  again.
* **GAGOS's sandbox** (2026-12-06). The images master's sandbox needs
  (``aios/maintenance/sandbox_tests.py``: the Python one from
  ``requirements.txt``, the frontend one from ``package-lock.json`` and its
  runner), named from master's files as this machine checks them out, and
  asked of Docker. From 2026-12-04 to 12-06 a lockfile fix left the frontend
  image unbuilt; GAGOS's first mission through its path ran, its writers'
  change was never judged, and only the hour's log said so. A missing image
  rings once a day while it lasts, with the command that builds it; Docker
  not answering rings the same way.
* **The security spine's boot attestation** (2026-12-19, the operator: "make
  health watch alert me on TAMPERED"). The backend hashes ``aios/security/``
  at every start and logs the verdict (``aios/boot_attestation.py``); a
  TAMPERED verdict stays until he re-baselines with
  ``scripts/rebaseline_boot.py``. It rings when the last boot read TAMPERED,
  and sooner, when the spine no longer hashes to its trusted baseline, so the
  next start will: on first sight, once a day while it lasts, and again when
  the spine changes again. It only reads the attestation log, and remembers
  the baseline it last saw, so a log that vanishes, or starts again at
  first_boot trusting another hash, rings too.
* **GAGOS's face** (2026-12-27). For 19 days the operator's GAGOS showed a black
  screen while the server answered and every test was green. With its first run of a
  day it opens the face in a headless browser and rings when the being is not drawn
  (``tools/face_check.py``).
* **GAGOS's signed record** (2026-12-27). Once a day, from the line the operator
  drew: does every entry stand as it was written (``aios/operations/audit_seal.py``)?
* **The disk** (2026-12-27). Under 10 GB free it rings, once a day while it lasts. On
  12-01 the disk was full and GAGOS's hour failed; on 12-27 it was at 2 GB, unsaid.
* **The morning** (2026-12-27). Once a day, between 6 and 12 by his clock: yesterday
  in three sentences, what broke, what GAGOS did and what it did with him, counted
  from its records (``aios/application/observability/yesterday.py``).
* **Notify.** A Windows notification for anything that needs him, and one
  JSON line per run in the log either way -- the log is the record, the
  notification is only the doorbell. Each check runs on its own, and one
  that crashes is rung once a day without stopping the others; the spine's
  alarm counts as rung only once its notification was delivered, so one
  that failed to show rings again; and if a whole run still fails, a last
  notification says the watch itself is down (2026-12-20).

Nothing here changes the repository, a ledger, a model, or a key. The only
side effect besides the log and state file is starting Ollama, which the
operator already runs at every login.

    python tools/health_watch.py --once            # check, fix what is safe, notify
    python tools/health_watch.py --once --quiet    # same, no notification (log only)
    python tools/health_watch.py --print-task      # the scheduled-task command, for the operator to run
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

#: Workflows that inform and break nothing. macOS runs apart (macos.yml), GAGOS
#: does not run there, and GitHub often has no machine for it: no bell for that.
INFORMS_ONLY = frozenset({"macOS"})
#: GitHub conclusions that mean "this broke", as opposed to cancelled/skipped.
FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
#: A pull request's check that failed.
FAILED_CHECKS = frozenset(
    {"FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED", "STALE"}
)
#: One that gave no result. GitHub cancels a job it has no machine for (10 of 36
#: macOS jobs, 12-20 to 12-22); then the merge state says whether it mattered.
LOST_CHECKS = frozenset({"CANCELLED"})
PASSED_CHECKS = frozenset({"SUCCESS", "NEUTRAL", "SKIPPED"})
#: GitHub works out whether a pull request can merge only when asked, each time
#: master moves: it is asked again this often, this many seconds apart.
MERGE_STATE_TRIES = 3
MERGE_STATE_WAIT_S = 5.0
#: Reported run ids kept in the state file; older ones age out.
STATE_KEEP = 500
#: On the first run, failures older than this are recorded as seen, not alerted.
FIRST_RUN_LOOKBACK_H = 24.0
#: How long a started Ollama gets to answer before the restart counts as failed.
OLLAMA_START_WAIT_S = 45.0
#: Run statuses that mean "no runner has it yet". A healthy run reports
#: in_progress; GitHub keeps a run "queued" while any of its jobs waits.
QUEUED_STATUSES = frozenset({"queued", "pending", "requested"})
#: A run still queued after this long is stuck, whatever its workflow.
STUCK_QUEUED_MIN = 30.0
#: A run is stuck once it has taken this many times its workflow's usual time.
STUCK_FACTOR = 2.0
#: Successful recent runs needed before a workflow's usual time is trusted.
STUCK_MIN_SAMPLES = 3
#: The bound for a workflow whose usual time is not known.
STUCK_UNKNOWN_MIN = 240.0


def _default_data_dir() -> Path:
    from aios import config

    return Path(config.DATA_DIR) / "health_watch"


@dataclass
class Finding:
    """One thing the operator should know about."""

    kind: (
        # "ollama" | "ci" | "stuck" | "brief" | "sandbox" | "attestation" | "face"
        # | "disk" | "morning" | "watch"
        str
    )
    title: str
    detail: str


@dataclass
class RunReport:
    ts: str
    ollama: dict = field(default_factory=dict)
    ci: dict = field(default_factory=dict)
    stuck: dict = field(default_factory=dict)
    pulls: dict = field(default_factory=dict)
    brief: dict = field(default_factory=dict)
    sandbox: dict = field(default_factory=dict)
    attestation: dict = field(default_factory=dict)
    face: dict = field(default_factory=dict)
    morning: dict = field(default_factory=dict)
    record: dict = field(default_factory=dict)
    disk: dict = field(default_factory=dict)
    crashed: dict = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Ollama
# --------------------------------------------------------------------------- #
def ollama_available() -> tuple[bool, int]:
    """(reachable, installed model count) -- doctor's own check."""
    from aios.core.llm import OllamaClient

    listing = OllamaClient().list_models()
    return bool(listing.get("available")), len(listing.get("models") or ())


def ollama_launch_command() -> Optional[list[str]]:
    """How to start Ollama here, or None when it is not installed."""
    install = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"
    tray = install / "ollama app.exe"
    if tray.is_file():
        return [str(tray)]
    cli = shutil.which("ollama") or (
        str(install / "ollama.exe") if (install / "ollama.exe").is_file() else None
    )
    return [cli, "serve"] if cli else None


def start_ollama(command: list[str]) -> None:
    """Start Ollama detached, so it outlives this check."""
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603 - a fixed, installed binary; no shell, no input
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )


def check_ollama(
    *,
    probe: Callable[[], tuple[bool, int]] = ollama_available,
    launch_command: Callable[[], Optional[list[str]]] = ollama_launch_command,
    start: Callable[[list[str]], None] = start_ollama,
    sleep: Callable[[float], None] = time.sleep,
    wait_s: float = OLLAMA_START_WAIT_S,
) -> tuple[dict, list[Finding]]:
    """Check Ollama; if it is down, start it once and check again."""
    try:
        up, models = probe()
    except Exception as exc:  # noqa: BLE001 - unreachable is a result, not a crash
        up, models = False, 0
        first_error = str(exc)
    else:
        first_error = ""
    if up:
        return {"up": True, "models": models, "action": "none"}, []

    command = launch_command()
    if command is None:
        return (
            {"up": False, "action": "not_installed", "error": first_error},
            [
                Finding(
                    "ollama",
                    "Ollama is down and not installed",
                    "No Ollama install was found, so it could not be restarted.",
                )
            ],
        )
    try:
        start(command)
    except OSError as exc:
        return (
            {"up": False, "action": "start_failed", "error": str(exc)},
            [Finding("ollama", "Ollama is down; restart failed", str(exc))],
        )

    waited = 0.0
    while waited < wait_s:
        sleep(3.0)
        waited += 3.0
        try:
            up, models = probe()
        except Exception:  # noqa: BLE001
            up = False
        if up:
            return (
                {
                    "up": True,
                    "models": models,
                    "action": "restarted",
                    "waited_s": waited,
                },
                [
                    Finding(
                        "ollama",
                        "Ollama was down -- restarted",
                        f"It answered again after {waited:.0f}s with {models} model(s).",
                    )
                ],
            )
    return (
        {"up": False, "action": "restart_did_not_answer", "waited_s": waited},
        [
            Finding(
                "ollama",
                "Ollama is down; restart did not bring it back",
                f"Started {Path(command[0]).name}; no answer after {waited:.0f}s.",
            )
        ],
    )


# --------------------------------------------------------------------------- #
# CI
# --------------------------------------------------------------------------- #
def gh_master_runs(limit: int = 30) -> list[dict]:
    """Recent workflow runs on master, from the GitHub CLI."""
    out = subprocess.run(  # noqa: S603, S607 - fixed argv, no shell
        [
            "gh",
            "run",
            "list",
            "--branch",
            "master",
            "--limit",
            str(limit),
            "--json",
            "databaseId,workflowName,conclusion,status,createdAt,url,headSha",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(out.stdout or "[]")


def _age_hours(created_at: str, now: datetime) -> float:
    try:
        created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return 0.0  # unparseable: treat as recent, so it is reported, not hidden
    return (now - created).total_seconds() / 3600.0


def check_ci(
    reported: set[int],
    *,
    runs: Callable[[], list[dict]] = gh_master_runs,
    first_run: bool = False,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], set[int]]:
    """New failed runs on master, each reported once.

    On the FIRST run (no state yet) only failures from the last
    ``FIRST_RUN_LOOKBACK_H`` hours are reported; older ones are recorded as seen
    without a notification, so installing the watch does not replay weeks of
    history as a burst of alerts.
    """
    try:
        listing = [r for r in runs() if r.get("workflowName") not in INFORMS_ONLY]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        # Not being able to look is itself worth one line in the log, but not a
        # notification every half hour: gh may simply be logged out.
        return {"checked": False, "error": str(exc)[:300]}, [], reported
    # Only a workflow's LATEST completed run says whether master is red NOW. A
    # failure a later green run already superseded is history, not an alert
    # (first live run, 2026-10-19: it reported #504's squash failure, which #506
    # had fixed the same day). `gh run list` returns newest first.
    latest: dict[str, dict] = {}
    for r in listing:
        if r.get("status") == "completed":
            latest.setdefault(str(r.get("workflowName", "?")), r)
    failed = [r for r in latest.values() if r.get("conclusion") in FAILED_CONCLUSIONS]
    newest: dict[str, dict] = {}
    for r in listing:
        newest.setdefault(str(r.get("workflowName", "?")), r)
    running = sum(r.get("status") != "completed" for r in newest.values())
    new = [r for r in failed if int(r["databaseId"]) not in reported]
    baseline: list[dict] = []
    if first_run:
        moment = now or datetime.now(timezone.utc)
        baseline = [
            r
            for r in new
            if _age_hours(r.get("createdAt", ""), moment) > FIRST_RUN_LOOKBACK_H
        ]
        new = [r for r in new if r not in baseline]
    findings = [
        Finding(
            "ci",
            f"CI failed on master: {r.get('workflowName', '?')}",
            f"{r.get('conclusion')} at {str(r.get('headSha', ''))[:8]} "
            f"({str(r.get('createdAt', ''))[:16]}Z) {r.get('url', '')}",
        )
        for r in new
    ]
    updated = reported | {int(r["databaseId"]) for r in new + baseline}
    return (
        {
            "checked": True,
            "runs": len(listing),
            "failed": len(failed),
            "running": running,
            "new": len(new),
            "baselined": len(baseline),
        },
        findings,
        updated,
    )


def gh_open_pulls(limit: int = 30) -> list[dict]:
    """The open pull requests with their checks, from the GitHub CLI."""
    out = subprocess.run(  # noqa: S603, S607 - fixed argv, no shell
        [
            "gh",
            "pr",
            "list",
            "--state",
            "open",
            "--limit",
            str(limit),
            "--json",
            "number,title,isDraft,isCrossRepository,mergeStateStatus,statusCheckRollup",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    return json.loads(out.stdout or "[]")


def _verdict(check: dict) -> str:
    """A check's verdict: a check run's conclusion, or an old-style status."""
    return str(check.get("conclusion") or check.get("state") or "").upper()


def pull_state(pull: dict) -> tuple[str, list[str]]:
    """What one open pull request adds up to, and the names of its checks that
    failed or were lost: outside, draft, conflict, failing, running, behind,
    ready, blocked, or unknown while GitHub works out whether it can merge."""
    if pull.get("isCrossRepository"):
        return "outside", []  # a stranger's fork: the repository is public
    if pull.get("isDraft"):
        return "draft", []
    merge = str(pull.get("mergeStateStatus") or "UNKNOWN").upper()
    if merge == "DIRTY":
        return "conflict", []
    # A re-run is listed beside the run it replaces: only the newest counts, and
    # one not finished is newer than any finished one, though it has no start yet.
    latest: dict[tuple[str, str], tuple[tuple[bool, str], dict]] = {}
    for check in pull.get("statusCheckRollup") or []:
        key = (
            str(check.get("workflowName") or ""),
            str(check.get("name") or check.get("context") or "?"),
        )
        done = _verdict(check) in FAILED_CHECKS | LOST_CHECKS | PASSED_CHECKS
        age = (not done, str(check.get("startedAt") or ""))
        if key not in latest or age >= latest[key][0]:
            latest[key] = (age, check)
    failing: list[str] = []
    lost: list[str] = []
    running = not latest  # no check has reported yet
    for (_workflow, name), (_age, check) in latest.items():
        verdict = _verdict(check)
        if verdict in FAILED_CHECKS:
            failing.append(name)
        elif verdict in LOST_CHECKS:
            lost.append(name)
        elif verdict not in PASSED_CHECKS:
            running = True
    # UNSTABLE: every check master requires has passed, another one has not.
    if failing or (lost and not running and merge != "UNSTABLE"):
        return "failing", sorted(failing + lost)
    if running:
        return "running", []
    if lost:
        return "ready", sorted(lost)
    return {
        "BEHIND": "behind",
        "BLOCKED": "blocked",
        "UNKNOWN": "unknown",
    }.get(merge, "ready"), []


def check_pulls(
    *,
    master: dict,
    read: Callable[[], list[dict]] = gh_open_pulls,
    sleep: Callable[[float], None] = time.sleep,
    now: Optional[datetime] = None,
) -> tuple[dict, Optional[dict]]:
    """(state, the reading to leave for the brief). *master* is what
    :func:`check_ci` saw. A reading that fails is ``None``: the last one stays,
    and its time says how old it is."""
    try:
        listing = read()
        for _ in range(MERGE_STATE_TRIES - 1):
            if all(pull_state(pull)[0] != "unknown" for pull in listing):
                break
            sleep(MERGE_STATE_WAIT_S)
            listing = read()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"checked": False, "error": str(exc)[:300]}, None
    pulls = []
    for pull in listing:
        state, failing = pull_state(pull)
        pulls.append(
            {
                "number": int(pull["number"]),
                "title": str(pull.get("title") or ""),
                "state": state,
                "failing": failing,
            }
        )
    moment = now or datetime.now(timezone.utc)
    return (
        {
            "checked": True,
            "open": len(pulls),
            "ready": sum(p["state"] == "ready" for p in pulls),
            "unknown": [p["number"] for p in pulls if p["state"] == "unknown"],
        },
        {
            "read_at": moment.isoformat(timespec="seconds"),
            "pulls": pulls,
            "master_failed": (
                bool(master.get("failed")) if master.get("checked") else None
            ),
            "master_running": bool(master.get("running")),
        },
    )


def gh_recent_runs(limit: int = 60) -> list[dict]:
    """Recent workflow runs on every branch, from the GitHub CLI."""
    out = subprocess.run(  # noqa: S603, S607 - fixed argv, no shell
        [
            "gh",
            "run",
            "list",
            "--limit",
            str(limit),
            "--json",
            "databaseId,workflowName,status,conclusion,createdAt,startedAt,"
            "updatedAt,headBranch,url",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(out.stdout or "[]")


def _when(stamp: object) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def usual_minutes(listing: list[dict]) -> dict[str, float]:
    """Each workflow's usual minutes from start to finish: the median over its
    successful runs in *listing*, for workflows with enough of them."""
    spans: dict[str, list[float]] = {}
    for run in listing:
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            continue
        start, end = _when(run.get("startedAt")), _when(run.get("updatedAt"))
        if start is None or end is None or end < start:
            continue
        name = str(run.get("workflowName", "?"))
        spans.setdefault(name, []).append((end - start).total_seconds() / 60.0)
    return {
        name: statistics.median(minutes)
        for name, minutes in spans.items()
        if len(minutes) >= STUCK_MIN_SAMPLES
    }


def check_stuck_ci(
    seen: dict,
    *,
    runs: Callable[[], list[dict]] = gh_recent_runs,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """Runs on any branch still queued after ``STUCK_QUEUED_MIN`` minutes, or
    running past ``STUCK_FACTOR`` times their workflow's usual time.

    One finding names every stuck run, and it rings only when a run is stuck
    that was not stuck before: a jam that lasts all evening is one doorbell,
    and *seen* keeps only runs that are still stuck."""
    try:
        listing = [r for r in runs() if r.get("workflowName") not in INFORMS_ONLY]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"checked": False, "error": str(exc)[:300]}, [], seen
    moment = now or datetime.now(timezone.utc)
    usual = usual_minutes(listing)
    stuck: list[tuple[dict, str]] = []
    for run in listing:
        status = run.get("status")
        created = _when(run.get("createdAt"))
        if status == "completed" or created is None:
            continue
        age = (moment - created).total_seconds() / 60.0
        normal = usual.get(str(run.get("workflowName", "?")))
        if status in QUEUED_STATUSES and age > STUCK_QUEUED_MIN:
            why = f"queued {age:.0f} min"
        elif normal is not None and age > STUCK_FACTOR * normal:
            why = f"{age:.0f} min, usually {normal:.0f}"
        elif normal is None and age > STUCK_UNKNOWN_MIN:
            why = f"{age:.0f} min, its usual time unknown"
        else:
            continue
        stuck.append((run, why))
    ids = [str(run.get("databaseId")) for run, _ in stuck]
    new = [i for i in ids if i not in seen]
    findings = []
    if new:
        findings.append(
            Finding(
                "stuck",
                f"CI is stuck: {len(stuck)} run(s) far past their usual time",
                "; ".join(
                    f"{run.get('workflowName', '?')} on "
                    f"{run.get('headBranch', '?')}: {why} {run.get('url', '')}"
                    for run, why in stuck
                ),
            )
        )
    stamp = moment.isoformat(timespec="seconds")
    return (
        {"checked": True, "runs": len(listing), "stuck": len(stuck), "new": len(new)},
        findings,
        {i: seen.get(i, stamp) for i in ids},
    )


# --------------------------------------------------------------------------- #
# Notify + state
# --------------------------------------------------------------------------- #
# PowerShell reads curly single quotes as quotes; XML references survive LoadXml.
_SMART_QUOTES = {
    0x2018: "&#8216;",
    0x2019: "&#8217;",
    0x201A: "&#8218;",
    0x201B: "&#8219;",
}


def windows_toast(title: str, body: str) -> bool:
    """Show a Windows notification. False when it could not be shown."""
    if os.name != "nt":
        return False
    xml = (
        (
            '<toast><visual><binding template="ToastGeneric">'
            f"<text>{escape(title)}</text><text>{escape(body)}</text>"
            "</binding></visual></toast>"
        )
        .translate(_SMART_QUOTES)
        .replace("'", "''")
    )
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
        " ContentType = WindowsRuntime] > $null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument,"
        " ContentType = WindowsRuntime] > $null;"
        "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
        f"$x.LoadXml('{xml}');"
        "$t = [Windows.UI.Notifications.ToastNotification]::new($x);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        r"'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'"
        ").Show($t)"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(  # noqa: S603, S607 - fixed argv, no shell
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


# --------------------------------------------------------------------------- #
# GAGOS's brief: the doorbell
# --------------------------------------------------------------------------- #
#: At most this many lines in one notification; the rest are counted.
BRIEF_LINES_SHOWN = 3
#: The brief lines that carry a running count: the same silence must not ring again
#: each hour it lasts, nor the waiting sentences with each one that is answered.
_RUNNING_COUNT = re.compile(
    r"(?<=silent for )\d+(?= hours)|\d+ sentences? waits?(?= for your yes)"
)


def _sentences_waiting(memory_db: Path, identity_db: Path) -> int:
    """How many sentences about the enrolled operator wait for their yes. Reads
    only: the watch builds no memory of its own."""
    from aios.application.memory.about_operator import enrolled_operator

    who = enrolled_operator(identity_db)
    if who is None:
        return 0
    try:
        with closing(
            sqlite3.connect(f"file:{memory_db.as_posix()}?mode=ro", uri=True)
        ) as db:
            return db.execute(
                "SELECT COUNT(*) FROM fact_proposals "
                "WHERE status = 'pending' AND principal_id = ?",
                (who,),
            ).fetchone()[0]
    except sqlite3.Error:  # a store that is not there yet asks nothing
        return 0


def gagos_brief() -> dict:
    """GAGOS's brief now, as the face's brief route reads it: the same
    providers (its ledger, its two envelopes, the organ ledger, the stop),
    looking back as far as a first brief does."""
    from aios.api.routes import gagos_tasks as route
    from aios.application.observability import brief

    now = datetime.now(timezone.utc)
    told = brief.gather(
        since=now - route.BRIEF_FIRST_LOOK,
        now=now,
        ledger_db=route.get_gagos_task_ledger().path,
        organ_ledger_path=route.get_organ_ledger_path(),
        mission_envelope=route.get_gagos_envelope_authority().status(),
        skill_envelope=route.get_gagos_skill_envelope_authority().status(),
        stop_engaged=route._stop_engaged(),
        pulls_path=route.get_open_pulls_path(),
        backup_dir=route.config.BACKUP_DIR,
        sentences_waiting=_sentences_waiting(
            route.config.MEMORY_DB_PATH, route.config.IDENTITY_DB_PATH
        ),
        # This run is not in the log yet, and it proves that the laptop is awake.
        watched=(*(brief.watch_runs(route.get_watch_log_path()) or ()), now),
    )
    return told.as_dict(whole=True)


def steady(line: str) -> str:
    """A brief line as the doorbell remembers it: its running count dropped,
    every other word (a PR number, an organ, an hour) kept."""
    return _RUNNING_COUNT.sub("some", line)


def _shown(lines: list[str]) -> str:
    more = len(lines) - BRIEF_LINES_SHOWN
    body = "\n".join(lines[:BRIEF_LINES_SHOWN])
    return body + (f"\n(and {more} more)" if more > 0 else "")


def check_brief(
    seen: dict,
    *,
    read: Callable[[], dict] = gagos_brief,
    pulls: Optional[dict] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Rings for what broke or newly waits since
    the last cycle; *seen* is what the last cycle saw, as steady lines. A red
    master rings from :func:`check_ci`, once per run, not again from here.

    *pulls* is what :func:`check_pulls` saw. What GitHub did not answer this
    cycle (nothing at all, or whether one pull request can merge) is no news,
    and what was said of it before is kept: a laptop that slept is not rung
    twice for the same one."""
    from aios.application.observability.brief import MASTER_FAILED, PULL_REQUEST

    def unanswered(line: str) -> bool:
        if pulls is None or not line.startswith(PULL_REQUEST):
            return False
        number = re.match(r"\d+", line[len(PULL_REQUEST) :])
        return not pulls.get("checked") or (
            number is not None and int(number[0]) in (pulls.get("unknown") or ())
        )

    try:
        told = read()
    except Exception as exc:  # noqa: BLE001 - an unreadable brief is said, not hidden
        error = f"{type(exc).__name__}: {exc}"[:300]
        findings = []
        if seen.get("error") != error:
            findings.append(Finding("brief", "GAGOS's brief could not be read", error))
        return {"read": False, "error": error}, findings, {**seen, "error": error}
    broke = [str(x) for x in told.get("broke") or []]
    waiting = [str(x) for x in told.get("waiting") or []]
    was_broke, was_waiting = (
        set(seen.get("broke") or ()),
        set(seen.get("waiting") or ()),
    )
    new_broke = [
        x
        for x in broke
        if steady(x) not in was_broke and not x.startswith(MASTER_FAILED)
    ]
    new_waiting = [
        x for x in waiting if steady(x) not in was_waiting and not unanswered(x)
    ]
    findings = []
    if new_broke:
        findings.append(Finding("brief", "GAGOS: something broke", _shown(new_broke)))
    if new_waiting:
        findings.append(Finding("brief", "GAGOS: waiting on you", _shown(new_waiting)))
    state = {
        "read": True,
        "broke": len(broke),
        "waiting": len(waiting),
        "new": len(new_broke) + len(new_waiting),
    }
    now_seen = {
        "broke": [steady(x) for x in broke],
        "waiting": [steady(x) for x in waiting if not unanswered(x)]
        + sorted(x for x in was_waiting if unanswered(x)),
    }
    return state, findings, now_seen


# --------------------------------------------------------------------------- #
# GAGOS's sandbox images
# --------------------------------------------------------------------------- #
def _master_file(rel: str) -> bytes:
    """*rel* on origin/master (the tip GAGOS's hour last fetched: its checkout
    shares this repository), with this checkout's filters: line endings change
    the images' names, so they are named from the bytes a checkout here has."""
    return subprocess.run(  # noqa: S603, S607 - fixed argv, no shell
        ["git", "-C", str(REPO_ROOT), "cat-file", "--filters", f"origin/master:{rel}"],
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout


def master_sandbox_images(
    read: Callable[[str], bytes] = _master_file,
) -> list[tuple[str, str, str]]:
    """(which, image, the command that builds it) for each image master's
    sandbox needs, by the sandbox's own formula."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from aios.maintenance import sandbox_tests as sb

    requirements = read("requirements.txt")
    recipe = read(sb.VERIFY_DOCKERFILE)
    lock = read("frontend/package-lock.json")
    runner = read("tools/verify_web_run.sh")
    return [
        (
            "Python",
            sb.verify_image(requirements, recipe),
            sb.build_hint(requirements, recipe),
        ),
        ("frontend", sb.web_image(lock, runner), sb.web_build_hint(lock, runner)),
    ]


def docker_image_present(image: str) -> Optional[bool]:
    """Whether Docker has *image*; None when Docker cannot be asked."""
    try:
        result = subprocess.run(  # noqa: S603, S607 - fixed argv, no shell
            ["docker", "image", "inspect", image],
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode == 0:
        return True
    said = (result.stderr or b"").decode("utf-8", "replace").lower()
    return False if "no such image" in said else None


def check_sandbox(
    seen: dict,
    *,
    images: Callable[[], list[tuple[str, str, str]]] = master_sandbox_images,
    present: Callable[[str], Optional[bool]] = docker_image_present,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Rings for each image master's sandbox needs
    and Docker lacks, and for Docker not answering: once a day while it lasts,
    again when it comes back after being fixed. Master's files that cannot be
    read are logged, not rung (as CI that cannot be looked at)."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    try:
        wanted = images()
    except Exception as exc:  # noqa: BLE001 - logged, never hidden
        return {"read": False, "error": f"{type(exc).__name__}: {exc}"[:300]}, [], seen
    rang = set(seen.get("rang") or ())
    state: dict = {"read": True, "images": {}}
    lines: list[tuple[str, str]] = []  # (what it is, the line)
    for which, image, hint in wanted:
        got = present(image)
        if got is None:
            state["docker"] = False
            lines = [
                (
                    "docker",
                    "Docker is not answering, so GAGOS's sandbox cannot run: its "
                    "missions and the tests its changes need are not judged "
                    "until Docker is started.",
                )
            ]
            break
        state["images"][image] = got
        if not got:
            lines.append(
                (
                    image,
                    f"The {which} sandbox image {image} that master needs is not "
                    "built, so GAGOS's missions and the tests its changes need are "
                    f"not judged. Build it: {hint}",
                )
            )
    now_rang = [f"{what}@{day}" for what, _line in lines]
    new = [line for (what, line) in lines if f"{what}@{day}" not in rang]
    findings = (
        [Finding("sandbox", "GAGOS's sandbox cannot run", "\n".join(new))]
        if new
        else []
    )
    return state, findings, {"rang": now_rang}


# --------------------------------------------------------------------------- #
# GAGOS's face
# --------------------------------------------------------------------------- #
def check_face(
    seen: dict,
    *,
    look: Optional[Callable[[], str]] = None,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Looks once a day; a look that could not be made
    raises, is rung as the watch's own failure, and is made again next time."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    if seen.get("day") == day:
        return {"looked": False, "wrong": seen.get("wrong")}, [], seen
    if look is None:
        from tools.face_check import look
    wrong = look()
    findings = (
        [
            Finding(
                "face",
                "Something is wrong with GAGOS's face",
                f"When you open GAGOS, {wrong}.",
            )
        ]
        if wrong
        else []
    )
    return {"looked": True, "wrong": wrong}, findings, {"day": day, "wrong": wrong}


# --------------------------------------------------------------------------- #
# GAGOS's signed record
# --------------------------------------------------------------------------- #
def record_standing() -> tuple[str, str]:
    """(state, what is wrong) of the signed record, asked with the operator's key."""
    from aios.operations import audit_seal

    audit_seal.have_key()
    now = audit_seal.standing()
    return now.state, now.wrong


def check_record(
    seen: dict,
    *,
    read: Callable[[], tuple[str, str]] = record_standing,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Asked once a day. Before the operator drew the
    line there is nothing to say; after it, a record that does not hold rings once a
    day while it lasts, also when the line itself is gone."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    if seen.get("day") == day:
        return {"read": False, "state": seen.get("state")}, [], seen
    state, wrong = read()
    drawn = bool(seen.get("drawn")) or state != "open"
    findings = []
    if drawn and state != "whole":
        said = wrong if state == "changed" else "the line you drew is gone"
        findings.append(
            Finding(
                "record",
                "GAGOS's signed record does not hold",
                f"{said[:1].upper()}{said[1:]}. Claude Code can look; until then nothing "
                "new is signed.",
            )
        )
    return (
        {"read": True, "state": state},
        findings,
        {"day": day, "state": state, "drawn": drawn},
    )


# --------------------------------------------------------------------------- #
# The disk
# --------------------------------------------------------------------------- #
#: Under this many GB it rings: days before a database cannot be written, or Windows
#: cannot make its paging file larger and programs run out of memory.
DISK_LOW_GB = 10


def _disk_free() -> int:
    return shutil.disk_usage(REPO_ROOT).free


def check_disk(
    seen: dict,
    *,
    free: Callable[[], int] = _disk_free,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). A nearly full disk rings once a day while it lasts."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    free_gb = free() / 1024**3
    state = {"free_gb": round(free_gb, 1), "low": free_gb < DISK_LOW_GB}
    if not state["low"] or seen.get("rang") == day:
        return state, [], seen
    finding = Finding(
        "disk",
        "Your laptop's disk is nearly full",
        f"{state['free_gb']} GB are free. When it is full, GAGOS can lose work. Restart "
        "the laptop first: that often frees several GB. Claude Code can look for the rest.",
    )
    return state, [finding], {"rang": day}


# --------------------------------------------------------------------------- #
# The morning
# --------------------------------------------------------------------------- #
#: When the morning is told, by the operator's clock. Later it would be old news; the
#: face still opens with it.
MORNING = range(6, 12)


def gagos_yesterday(now: datetime) -> list[dict]:
    """Yesterday in three sentences, as the face's brief tells it."""
    from aios.api.routes import gagos_tasks as route

    return route.yesterday(now, route.get_gagos_task_ledger().path)


def check_morning(
    seen: dict,
    *,
    read: Callable[[datetime], list[dict]] = gagos_yesterday,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Rings once a day."""
    at = now or datetime.now().astimezone()
    day = at.date().isoformat()
    if seen.get("day") == day or at.hour not in MORNING:
        return {"told": False}, [], seen
    lines = (told.get("short", told["text"]) for told in read(at))
    said = "\n".join(dict.fromkeys(filter(None, lines)))
    return {"told": True}, [Finding("morning", "Good morning", said)], {"day": day}


# --------------------------------------------------------------------------- #
# The security spine's boot attestation
# --------------------------------------------------------------------------- #
def attestation_reading(root: Path) -> dict:
    """*root*'s boot attestation read without writing, with how its last
    baseline came to be (``baseline_began``). That is read every run but
    consulted only when the log's baseline differs from the trusted one; its
    backward read stops at 2 MiB (about 0.2 s on the live 79 MB log, 12-20).
    If it fails, the reading still stands and the origin counts as
    unexplained, so a changed baseline rings with its own alarm."""
    from aios import boot_attestation

    state = boot_attestation.attestation_state(root)
    try:
        began = boot_attestation.baseline_began(root)
    except Exception as exc:  # noqa: BLE001 - unexplained, and so rung
        began = f"unreadable: {type(exc).__name__}"
    return {**state, "baseline_began": began}


def boot_attestation_state() -> dict:
    """The backend's boot attestation as of now: the same root and log its
    startup attests (``config.PROJECT_ROOT``)."""
    from aios import config

    return attestation_reading(Path(config.PROJECT_ROOT))


def _rebaseline_hint() -> str:
    from aios.boot_attestation import REBASELINE_COMMAND

    return (
        "Check what changed: git log -p -- aios/security. If every change is "
        f"one you trust, run {REBASELINE_COMMAND} in a terminal of your own at "
        "the repository root."
    )


def check_attestation(
    seen: dict,
    *,
    read: Callable[[], dict] = boot_attestation_state,
    now: Optional[datetime] = None,
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Rings when the last boot read TAMPERED (it
    stays so until the operator re-baselines), and when the spine no longer
    hashes to its trusted baseline (the next boot will read TAMPERED): on
    first sight, once a day while it lasts, and again whenever the spine's
    hash changes. A check that fails rings once a day: a security check that
    cannot look must not read as one that looked and saw nothing.

    The watch remembers the baseline it last saw (``trusted`` in its own
    state, outside the attestation log). No log on a checkout that never
    booted is quiet, but a log that vanishes after the watch has seen one
    rings once a day while it is gone, and a log that trusts a different
    baseline that no re-baseline set (``baseline_began``) rings once a day
    until he re-baselines, the old one still trusted (2026-12-20 reviews:
    deleting the log silenced the doorbell for good, the files still
    tampered; and a first_boot between two runs was adopted unseen). A
    forged log can still deceive it."""
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    today = {
        k
        for k in (seen.get("rang") or ())
        if isinstance(k, str) and k.endswith(f"@{day}")
    }
    trusted = seen.get("trusted")
    trusted = trusted if isinstance(trusted, str) and trusted else None

    def ring(rings: list[tuple[str, str, str]], keep: Optional[str]):
        keys = [f"{base}@{day}" for base, _t, _d in rings]
        findings = [
            Finding("attestation", title, detail)
            for (base, title, detail) in rings
            if f"{base}@{day}" not in today
        ]
        # Same-day keys are kept, so a hash that changes back and forth
        # within a day does not ring twice; a clean read forgets them, so a
        # condition that ends and comes back rings again.
        rang = sorted(today | set(keys)) if rings else []
        return findings, {"rang": rang, "trusted": keep}

    try:
        st = read()
    except Exception as exc:  # noqa: BLE001 - rung, never hidden
        error = f"{type(exc).__name__}: {exc}"[:300]
        findings, now_seen = ring(
            [
                (
                    "error",
                    "GAGOS: the security spine could not be checked",
                    f"The boot attestation could not be read: {error}",
                )
            ],
            trusted,
        )
        return {"read": False, "error": error}, findings, now_seen
    current = str(st.get("current_hash") or "")
    baseline = st.get("baseline_hash")
    baseline = baseline if isinstance(baseline, str) and baseline else None
    baseline_short = baseline[:16] if baseline else None
    last = st.get("last_integrity")
    state = {
        "read": True,
        "last_integrity": last,
        "tampered": bool(st.get("tampered")),
        "spine_hash": current[:16],
        "baseline_hash": baseline_short,
    }
    rings: list[tuple[str, str, str]] = []
    if last is None:
        if trusted:
            if current == trusted:
                spine_now = "aios/security/ still hashes to that trusted value, so "
            else:
                spine_now = (
                    f"aios/security/ now hashes to {current[:16]}, NOT the trusted "
                    "value, and "
                )
            rings.append(
                (
                    "gone",
                    "GAGOS: the boot attestation log is gone",
                    f"The log that trusted {trusted[:16]} is missing. {spine_now}"
                    "the backend's next start begins again at first_boot and "
                    "trusts whatever the spine holds then. If you did not remove "
                    "it, check aios/security/ (git log -p -- aios/security; git "
                    "status) before restarting the backend.",
                )
            )
        return (state, *ring(rings, trusted))
    # The log trusts a different baseline from the one seen before: only his
    # re-baseline may move it. Anything else keeps the old one trusted and
    # rings once a day until he re-baselines -- also when the first_boot that
    # began it happened between two runs and the watch never saw it.
    unexplained = False
    if trusted and baseline and baseline != trusted:
        began = st.get("baseline_began")
        state["baseline_began"] = began
        if began != "rebaselined":
            unexplained = True
            if began == "first_boot":
                title = "GAGOS: the boot attestation started again"
                how = (
                    "it began again at first_boot, trusting whatever the spine "
                    "held then"
                )
            else:
                title = "GAGOS: the boot attestation trusts a new baseline"
                how = f"how it began cannot be shown ({began or 'unknown'})"
            rings.append(
                (
                    f"restarted:{baseline_short}",
                    title,
                    f"The log now trusts {baseline_short}, not the {trusted[:16]} "
                    f"it trusted before, and no re-baseline of yours set it: {how}. "
                    "If you did not reset it, check aios/security/ (git log -p "
                    "-- aios/security; git status). This rings once a day until "
                    "you re-baseline. " + _rebaseline_hint(),
                )
            )
    if state["tampered"]:
        title = "GAGOS: the security spine reads TAMPERED"
        if last == "unreadable":
            seen_as = "The last line of the boot attestation log cannot be read"
        else:
            when = st.get("last_ts") or "an unknown time"
            seen_as = f"The backend's boot at {when} read {last}"
        if baseline and current == baseline:
            now_is = "aios/security/ matches the baseline again, but a tamper"
        else:
            now_is = (
                f"aios/security/ hashes to {current[:16]}, the trusted baseline "
                f"is {baseline_short or 'unknown'}; a tamper"
            )
        detail = (
            f"{seen_as}. {now_is} stays TAMPERED until you re-baseline. "
            + _rebaseline_hint()
        )
        rings.append((f"tampered:{current[:16]}", title, detail))
    elif baseline and current != baseline:
        rings.append(
            (
                f"changed:{current[:16]}",
                "GAGOS: the security spine changed",
                f"aios/security/ hashes to {current[:16]}, not the trusted "
                f"baseline {baseline_short}: the backend's next start will read "
                "TAMPERED and stay so until you re-baseline. " + _rebaseline_hint(),
            )
        )
    # An unreadable entry names no baseline: the one seen before stays.
    return (state, *ring(rings, trusted if unexplained else baseline or trusted))


def load_seen(path: Path) -> dict:
    """A check's saved state; anything unreadable is a fresh start, which can
    only ring MORE. Never raises: a corrupt file (RecursionError on deeply
    nested JSON, MemoryError on a huge one) once ended the whole run before
    anything rang (2026-12-20 review)."""
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
        return seen if isinstance(seen, dict) else {}
    except Exception:  # noqa: BLE001 - see the docstring
        return {}


def save_seen(path: Path, seen: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(seen) + "\n", encoding="utf-8")


def load_reported(state_path: Path) -> set[int]:
    try:
        return {
            int(x)
            for x in json.loads(state_path.read_text(encoding="utf-8"))["reported_ci"]
        }
    except Exception:  # noqa: BLE001 - as load_seen: never ends the run
        return set()


def save_reported(state_path: Path, reported: set[int]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    keep = sorted(reported)[-STATE_KEEP:]
    state_path.write_text(json.dumps({"reported_ci": keep}) + "\n", encoding="utf-8")


def run_once(
    *,
    data_dir: Path,
    notify: Callable[[str, str], bool] = windows_toast,
    quiet: bool = False,
    ollama_check: Callable[[], tuple[dict, list[Finding]]] = check_ollama,
    ci_runs: Callable[[], list[dict]] = gh_master_runs,
    recent_runs: Callable[[], list[dict]] = gh_recent_runs,
    open_pulls: Callable[[], list[dict]] = gh_open_pulls,
    brief: Callable[[], dict] = gagos_brief,
    sandbox: Callable[[dict], tuple[dict, list[Finding], dict]] = check_sandbox,
    attestation: Callable[[dict], tuple[dict, list[Finding], dict]] = check_attestation,
    face: Optional[Callable[[dict], tuple[dict, list[Finding], dict]]] = None,
    morning: Optional[Callable[[dict], tuple[dict, list[Finding], dict]]] = None,
    record: Optional[Callable[[dict], tuple[dict, list[Finding], dict]]] = None,
    disk: Optional[Callable[[dict], tuple[dict, list[Finding], dict]]] = None,
    now: Optional[datetime] = None,
) -> RunReport:
    """One watch cycle. Returns what it saw; writes the log and state.

    Each check runs on its own: one that raises is logged and rung, once a
    day, and never stops the checks after it (2026-12-20 review: a KeyError
    in the CI listing ended the run before the TAMPERED check could ring). The
    spine's alarm and the watch's own crash reports are saved only when they
    were delivered -- notify returned True; a quiet run is the operator's own
    log-only run and counts as delivered -- so one that failed to show rings
    again next cycle instead of staying silent for the day. Reading or saving
    state, and writing the log, never end the run; a write that fails rings
    once a day while it lasts, and a crash that ends rings again if it comes
    back."""
    when = now or datetime.now(timezone.utc)
    day = when.date().isoformat()
    crashed: dict[str, str] = {}

    def guard(name: str, call: Callable[[], tuple], fallback: tuple) -> tuple:
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 - logged and rung below
            crashed[name] = f"{type(exc).__name__}: {exc}"[:300]
            return fallback

    state_path = data_dir / "state.json"
    report = RunReport(ts=when.isoformat(timespec="seconds"))
    report.ollama, ollama_findings = guard(
        "Ollama", ollama_check, ({"crashed": True}, [])
    )
    first_run = not state_path.exists()
    reported = load_reported(state_path)
    report.ci, ci_findings, new_reported = guard(
        "CI",
        lambda: check_ci(reported, runs=ci_runs, first_run=first_run, now=when),
        ({"crashed": True}, [], reported),
    )
    stuck_path = data_dir / "stuck_seen.json"
    stuck_was = load_seen(stuck_path)
    report.stuck, stuck_findings, stuck_seen = guard(
        "stuck CI",
        lambda: check_stuck_ci(stuck_was, runs=recent_runs),
        ({"crashed": True}, [], stuck_was),
    )
    # Saved before the brief is read, which says what this reading found.
    unsaved: dict[str, str] = {}
    report.pulls, reading = guard(
        "pull requests",
        lambda: check_pulls(master=report.ci, read=open_pulls, now=now),
        ({"crashed": True}, None),
    )
    if reading is not None:
        try:
            save_seen(data_dir / "pulls.json", reading)
        except Exception as exc:  # noqa: BLE001 - rung with the other unsaved state
            unsaved["saving pull requests"] = f"{type(exc).__name__}: {exc}"[:300]
    brief_path = data_dir / "brief_seen.json"
    brief_was = load_seen(brief_path)
    report.brief, brief_findings, brief_seen = guard(
        "brief",
        lambda: check_brief(
            brief_was,
            read=brief,
            pulls={} if unsaved else report.pulls,
        ),
        ({"crashed": True}, [], brief_was),
    )
    sandbox_path = data_dir / "sandbox_seen.json"
    sandbox_was = load_seen(sandbox_path)
    report.sandbox, sandbox_findings, sandbox_seen = guard(
        "sandbox", lambda: sandbox(sandbox_was), ({"crashed": True}, [], sandbox_was)
    )
    attestation_path = data_dir / "attestation_seen.json"
    attestation_was = load_seen(attestation_path)
    report.attestation, attestation_findings, attestation_seen = guard(
        "attestation",
        lambda: attestation(attestation_was),
        ({"crashed": True}, [], attestation_was),
    )
    face_path = data_dir / "face_seen.json"
    face_was = load_seen(face_path)
    # It opens a browser, so only the operator's own run asks for it.
    report.face, face_findings, face_seen = guard(
        "face",
        lambda: ({"looked": False}, [], face_was) if face is None else face(face_was),
        ({"crashed": True}, [], face_was),
    )
    record_path = data_dir / "record_seen.json"
    record_was = load_seen(record_path)
    report.record, record_findings, record_seen = guard(
        "signed record",
        lambda: (
            ({"read": False}, [], record_was) if record is None else record(record_was)
        ),
        ({"crashed": True}, [], record_was),
    )
    disk_path = data_dir / "disk_seen.json"
    disk_was = load_seen(disk_path)
    report.disk, disk_findings, disk_seen = guard(
        "disk",
        lambda: ({"read": False}, [], disk_was) if disk is None else disk(disk_was),
        ({"crashed": True}, [], disk_was),
    )
    morning_path = data_dir / "morning_seen.json"
    morning_was = load_seen(morning_path)
    report.morning, morning_findings, morning_seen = guard(
        "morning",
        lambda: (
            ({"told": False}, [], morning_was)
            if morning is None
            else morning(morning_was)
        ),
        ({"crashed": True}, [], morning_was),
    )
    report.crashed = crashed
    crash_path = data_dir / "crash_seen.json"
    crash_today = {
        k
        for k in (load_seen(crash_path).get("rang") or ())
        if isinstance(k, str) and k.endswith(f"@{day}")
    }
    crash_findings = [
        Finding(
            "watch",
            f"GAGOS's health watch: its {name} check failed",
            f"{error}. The other checks still ran; this one is skipped until it "
            "is fixed (tools/health_watch.py).",
        )
        for name, error in crashed.items()
        if f"{name}@{day}" not in crash_today
    ]
    # Only a check still crashing keeps its key: one that ran cleanly this
    # time forgets it, so a later crash the same day rings again (2026-12-20
    # review: a second, different attestation failure went unreported).
    crash_seen = {
        "rang": sorted(
            {k for k in crash_today if k.rsplit("@", 1)[0] in crashed}
            | {f"{n}@{day}" for n in crashed}
        )
    }
    crashed.update(unsaved)
    report.findings = (
        ollama_findings
        + ci_findings
        + stuck_findings
        + brief_findings
        + sandbox_findings
        + attestation_findings
        + face_findings
        + record_findings
        + disk_findings
        + morning_findings
        + crash_findings
    )

    notified = []
    if not quiet:
        for finding in report.findings:
            try:
                delivered = notify(finding.title, finding.detail) is True
            except Exception:  # noqa: BLE001 - undelivered: it rings again
                delivered = False
            notified.append(delivered)
    shown_ids = {id(f) for f, ok in zip(report.findings, notified) if ok}

    def shown(findings: list[Finding]) -> bool:
        return quiet or all(id(f) in shown_ids for f in findings)

    def persist(name: str, save: Callable[[], None]) -> None:
        # A save that fails (a full disk, a locked file) is logged; the run
        # goes on, and the unsaved check simply rings again next cycle.
        try:
            save()
        except Exception as exc:  # noqa: BLE001 - logged below
            crashed[f"saving {name}"] = f"{type(exc).__name__}: {exc}"[:300]

    # The state is saved AFTER notifying: a run that died mid-way re-reports
    # rather than silently swallowing a failure it never showed anyone. The
    # spine's alarm and the watch's own crashes are saved only once they
    # reached him, so one whose notification did not show rings again next
    # cycle. The other checks keep their own once-a-day and once-per-event
    # throttles, saved either way as before (2026-12-20 review: applying the
    # rule to them re-rang a standing finding every half hour).
    persist("CI", lambda: save_reported(state_path, new_reported))
    persist("stuck CI", lambda: save_seen(stuck_path, stuck_seen))
    persist("brief", lambda: save_seen(brief_path, brief_seen))
    persist("sandbox", lambda: save_seen(sandbox_path, sandbox_seen))
    if shown(attestation_findings):
        persist("attestation", lambda: save_seen(attestation_path, attestation_seen))
    if face is not None and shown(face_findings):
        persist("face", lambda: save_seen(face_path, face_seen))
    if record is not None and shown(record_findings):
        persist("signed record", lambda: save_seen(record_path, record_seen))
    if disk is not None and shown(disk_findings):
        persist("disk", lambda: save_seen(disk_path, disk_seen))
    if morning is not None and shown(morning_findings):
        persist("morning", lambda: save_seen(morning_path, morning_seen))
    if shown(crash_findings):
        persist("crashes", lambda: save_seen(crash_path, crash_seen))

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with (data_dir / "health_watch.jsonl").open("a", encoding="utf-8") as log:
            log.write(
                json.dumps(
                    {
                        "ts": report.ts,
                        "ollama": report.ollama,
                        "ci": report.ci,
                        "stuck": report.stuck,
                        "pulls": report.pulls,
                        "brief": report.brief,
                        "sandbox": report.sandbox,
                        "attestation": report.attestation,
                        "face": report.face,
                        "record": report.record,
                        "disk": report.disk,
                        "morning": report.morning,
                        "crashed": report.crashed,
                        "findings": [f.__dict__ for f in report.findings],
                        "notified": notified,
                    }
                )
                + "\n"
            )
    except Exception as exc:  # noqa: BLE001 - the doorbell already rang
        crashed["log"] = f"{type(exc).__name__}: {exc}"[:300]

    # A save or the log that could not be written rings too, once a day while
    # it lasts: a watch that cannot keep its state may re-ring, or miss, what
    # it saw (2026-12-20 review: these were in the report only).
    failed = {k: v for k, v in crashed.items() if k.startswith("saving ") or k == "log"}
    if failed:
        key = f"writing@{day}"
        on_disk = crash_seen["rang"] if shown(crash_findings) else sorted(crash_today)
        if key not in crash_today:
            finding = Finding(
                "watch",
                "GAGOS's health watch could not save its state",
                "; ".join(f"{k}: {v}" for k, v in failed.items())
                + f". The checks ran and rang; check the disk and {data_dir}.",
            )
            report.findings.append(finding)
            delivered = quiet
            if not quiet:
                try:
                    delivered = notify(finding.title, finding.detail) is True
                except Exception:  # noqa: BLE001 - undelivered: it rings again
                    delivered = False
            if not delivered:
                return report
        try:
            save_seen(crash_path, {"rang": sorted({*on_disk, key})})
        except Exception as exc:  # noqa: BLE001 - it rings again next run
            crashed["saving writing"] = f"{type(exc).__name__}: {exc}"[:300]
    return report


def _ps(text: object) -> str:
    """*text* as a PowerShell single-quoted string."""
    return "'" + str(text).replace("'", "''") + "'"


def task_command() -> str:
    """The command that registers this every 30 minutes as the operator, for
    PowerShell, his shell.

    2026-11-28: the schtasks form printed here before quoted its paths with
    backslash-quotes that PowerShell reads itself; the doorbell he "installed"
    never existed. PowerShell's own task cmdlets take the program and its
    arguments as separate values, so nothing is re-quoted. The repository's
    pythonw.exe runs it with no console window flashing up every half hour."""
    python = REPO_ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if not python.is_file():
        python = Path(sys.executable).resolve().with_name("pythonw.exe")
    if not python.is_file():
        python = Path(sys.executable).resolve()
    script = Path(__file__).resolve()
    argument = '"' + str(script) + '" --once'
    action = (
        f"New-ScheduledTaskAction -Execute {_ps(python)} "
        f"-Argument {_ps(argument)} -WorkingDirectory {_ps(REPO_ROOT)}"
    )
    trigger = (
        "New-ScheduledTaskTrigger -Once -At (Get-Date) "
        "-RepetitionInterval (New-TimeSpan -Minutes 30)"
    )
    # Without these Windows never starts it on battery, stops it when the plug is
    # pulled, and forgets a turn the laptop slept through (audit F1807).
    settings = (
        "New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -StartWhenAvailable"
    )
    return (
        "Register-ScheduledTask -TaskName 'GAGOS health watch' "
        f"-Action ({action}) -Trigger ({trigger}) -Settings ({settings}) -Force"
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="run one watch cycle")
    parser.add_argument(
        "--quiet", action="store_true", help="log only, no notification"
    )
    parser.add_argument(
        "--print-task",
        action="store_true",
        help="print the scheduled-task command for PowerShell (creating it is the operator's act)",
    )
    args = parser.parse_args(argv)
    if args.print_task:
        print(task_command())
        return 0
    if not args.once:
        parser.print_help()
        return 2
    try:
        data_dir = _default_data_dir()
    except Exception:  # noqa: BLE001 - the checks must still run and ring
        # aios.config could not be imported: the checks that need it ring
        # their own failure; the state goes where config would have put it.
        data_dir = REPO_ROOT / "data" / "health_watch"
    try:
        report = run_once(
            data_dir=data_dir,
            quiet=args.quiet,
            face=check_face,
            morning=check_morning,
            record=check_record,
            disk=check_disk,
        )
    except Exception as exc:  # noqa: BLE001 - last resort: say the watch is down
        # Under the scheduled task (pythonw.exe, no console) a crash here is
        # otherwise invisible, every half hour, for as long as it lasts.
        error = f"{type(exc).__name__}: {exc}"[:300]
        if not args.quiet:
            try:
                windows_toast(
                    "GAGOS's health watch failed",
                    f"{error}. Nothing was checked this run; run "
                    "python tools/health_watch.py --once in a terminal to see why.",
                )
            except Exception as toast_exc:  # noqa: BLE001 - stderr is all that is left
                error += f" (the notification failed too: {type(toast_exc).__name__})"
        print(error, file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "ollama": report.ollama,
                "ci": report.ci,
                "stuck": report.stuck,
                "brief": report.brief,
                "sandbox": report.sandbox,
                "attestation": report.attestation,
                "face": report.face,
                "crashed": report.crashed,
                "findings": [f.title for f in report.findings],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
