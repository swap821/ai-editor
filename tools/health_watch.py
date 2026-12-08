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
* **Notify.** A Windows notification for anything that needs him, and one
  JSON line per run in the log either way -- the log is the record, the
  notification is only the doorbell.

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
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

#: GitHub conclusions that mean "this broke", as opposed to cancelled/skipped.
FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
#: Reported run ids kept in the state file; older ones age out.
STATE_KEEP = 500
#: On the first run, failures older than this are recorded as seen, not alerted.
FIRST_RUN_LOOKBACK_H = 24.0
#: How long a started Ollama gets to answer before the restart counts as failed.
OLLAMA_START_WAIT_S = 45.0


def _default_data_dir() -> Path:
    from aios import config

    return Path(config.DATA_DIR) / "health_watch"


@dataclass
class Finding:
    """One thing the operator should know about."""

    kind: str  # "ollama" | "ci" | "brief" | "sandbox"
    title: str
    detail: str


@dataclass
class RunReport:
    ts: str
    ollama: dict = field(default_factory=dict)
    ci: dict = field(default_factory=dict)
    brief: dict = field(default_factory=dict)
    sandbox: dict = field(default_factory=dict)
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
        listing = runs()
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
            "new": len(new),
            "baselined": len(baseline),
        },
        findings,
        updated,
    )


# --------------------------------------------------------------------------- #
# Notify + state
# --------------------------------------------------------------------------- #
def windows_toast(title: str, body: str) -> bool:
    """Show a Windows notification. False when it could not be shown."""
    if os.name != "nt":
        return False
    xml = (
        '<toast><visual><binding template="ToastGeneric">'
        f"<text>{escape(title)}</text><text>{escape(body)}</text>"
        "</binding></visual></toast>"
    ).replace("'", "''")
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
#: The one brief line that carries a running count ("silent for N hours"): the
#: same silence must not ring again each hour it lasts.
_RUNNING_COUNT = re.compile(r"silent for \d+ hours")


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
    )
    return told.as_dict()


def steady(line: str) -> str:
    """A brief line as the doorbell remembers it: its running count dropped,
    every other word (a PR number, an organ, an hour) kept."""
    return _RUNNING_COUNT.sub("silent for some hours", line)


def _shown(lines: list[str]) -> str:
    more = len(lines) - BRIEF_LINES_SHOWN
    body = "\n".join(lines[:BRIEF_LINES_SHOWN])
    return body + (f"\n(and {more} more)" if more > 0 else "")


def check_brief(
    seen: dict, *, read: Callable[[], dict] = gagos_brief
) -> tuple[dict, list[Finding], dict]:
    """(state, findings, seen now). Rings for what broke or newly waits since
    the last cycle; *seen* is what the last cycle saw, as steady lines."""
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
    new_broke = [x for x in broke if steady(x) not in was_broke]
    new_waiting = [x for x in waiting if steady(x) not in was_waiting]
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
        "waiting": [steady(x) for x in waiting],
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


def load_seen(path: Path) -> dict:
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
        return seen if isinstance(seen, dict) else {}
    except (OSError, ValueError):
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
    except (OSError, ValueError, KeyError, TypeError):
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
    brief: Callable[[], dict] = gagos_brief,
    sandbox: Callable[[dict], tuple[dict, list[Finding], dict]] = check_sandbox,
) -> RunReport:
    """One watch cycle. Returns what it saw; writes the log and state."""
    state_path = data_dir / "state.json"
    report = RunReport(ts=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    report.ollama, ollama_findings = ollama_check()
    first_run = not state_path.exists()
    reported = load_reported(state_path)
    report.ci, ci_findings, reported = check_ci(
        reported, runs=ci_runs, first_run=first_run
    )
    brief_path = data_dir / "brief_seen.json"
    report.brief, brief_findings, brief_seen = check_brief(
        load_seen(brief_path), read=brief
    )
    sandbox_path = data_dir / "sandbox_seen.json"
    report.sandbox, sandbox_findings, sandbox_seen = sandbox(load_seen(sandbox_path))
    report.findings = ollama_findings + ci_findings + brief_findings + sandbox_findings

    notified = []
    if not quiet:
        for finding in report.findings:
            notified.append(notify(finding.title, finding.detail))
    # The state is saved AFTER notifying: a run that died mid-way re-reports
    # rather than silently swallowing a failure it never showed anyone.
    save_reported(state_path, reported)
    save_seen(brief_path, brief_seen)
    save_seen(sandbox_path, sandbox_seen)

    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "health_watch.jsonl").open("a", encoding="utf-8") as log:
        log.write(
            json.dumps(
                {
                    "ts": report.ts,
                    "ollama": report.ollama,
                    "ci": report.ci,
                    "brief": report.brief,
                    "sandbox": report.sandbox,
                    "findings": [f.__dict__ for f in report.findings],
                    "notified": notified,
                }
            )
            + "\n"
        )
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
    return (
        "Register-ScheduledTask -TaskName 'GAGOS health watch' "
        f"-Action ({action}) -Trigger ({trigger}) -Force"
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
    report = run_once(data_dir=_default_data_dir(), quiet=args.quiet)
    print(
        json.dumps(
            {
                "ollama": report.ollama,
                "ci": report.ci,
                "brief": report.brief,
                "sandbox": report.sandbox,
                "findings": [f.title for f in report.findings],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
