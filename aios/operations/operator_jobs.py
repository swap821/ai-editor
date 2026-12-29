"""The operator's jobs for GAGOS itself: from their words to a pull request, at once
(plan step 18, 2026-12-27).

Until then "Make it a job" worked in a copy of GAGOS from October, so what it changed led
nowhere. Now the scout (:mod:`aios.operations.job_scout`) finds what they mean and which
files it takes, :func:`put` writes it into the daily ledger as a goal of theirs, and
GAGOS's hour, started straight away, takes it alone through council, writer, sandbox,
review and pull request (``tools/gagos_daily_parts/job.py``). :func:`jobs` says at any
moment how far each one is. The merge stays theirs.
"""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from aios import config
from aios.core.model_availability import is_usage_limit_error, needs_sign_in
from aios.maintenance import goal_intake
from aios.maintenance.frontend_static import (
    StaticCheckUnavailable,
    editable_frontend_files,
)
from aios.maintenance.python_static import (
    editable_python_files,
    main_line,
)
from aios.operations.council_origination import WARNED_STATE, mission_kind

#: Who a job of theirs is from, in the ledger's ``said_by``.
JOB_BY = "the operator (Make it a job)"
#: GAGOS's hour in the Windows Task Scheduler, the lock it holds while it works, and
#: after how long a lock is a dead run's.
HOUR, _LOCK, _LOCK_S = r"\GAGOS\daily", "job.lock", 3 * 3600

#: The ledger's word for a job the hour has taken up and its council has not answered.
STARTED = "started"
WAITING, COUNCIL, WRITER, TESTS = "waiting", "council", "writer", "tests"
REVIEW, DELIVERY, READY = "review", "delivery", "ready"
MERGED, FAILED, WITHDRAWN = "merged", "failed", "withdrawn"
#: What GAGOS says at each station.
_SAYS = {
    WAITING: "It waits for its turn.",
    COUNCIL: "My council weighs it.",
    WRITER: "A writer changes the code.",
    TESTS: "The tests run on the change.",
    REVIEW: "The change is being reviewed.",
    DELIVERY: "The change is accepted. I put it on GitHub.",
    MERGED: "It is part of me now.",
    WITHDRAWN: "You withdrew it.",
}
_SOON = (
    "I do it in one of my next working hours, and you see it before it becomes part "
    "of me."
)
#: How a goal's reason begins while its writer is asked once more.
AGAIN = "written once more"
_REPAIRS = "The first try did not hold. A writer repairs it."
_OVER = frozenset({READY, MERGED, FAILED, WITHDRAWN})
#: The mission states in which nothing more happens to a job by itself.
_ENDED = frozenset({"blocked", "failed", "run_failed", "run_refused"})
#: How a run says where it was lost, and the same in plain words.
_IN_PLAIN_WORDS = (
    ("the writer: the writer made no edit:", "the writer changed nothing:"),
    ("the writer:", "the writer's change could not be used:"),
    ("the sandbox: broke:", "tests fail with the change:"),
    ("the reviewer rejects:", "the reviewer said no:"),
    ("SwarmLegTimedOut:", "the writer took too long:"),
)
_PR_NUMBER = re.compile(r"/pull/(\d+)$")
_MERGE = re.compile(r"Merge pull request #(\d+) ")


@dataclass(frozen=True)
class Found:
    """What the scout understood of the operator's words."""

    job: str
    files: tuple[str, ...]
    #: How one sees that it is done.
    done_when: str = ""


@dataclass(frozen=True)
class Stand:
    """How far a job is, and what GAGOS says about it."""

    station: str
    text: str
    pr_url: str | None = None

    @property
    def over(self) -> bool:
        return self.station in _OVER


def put(ledger: Any, found: Found, *, project_root: Path) -> str:
    """Write the job into the *ledger*, briefed by the scout, for the council alone. Its
    id. The clerk is not asked: the scout read the operator's own words already."""
    task_id = ledger.add_task(
        found.files[0], found.job, said_by=JOB_BY, also=found.files[1:], council=True
    )
    briefing = {"goal": found.job, "constraints": [], "done_when": found.done_when}
    ledger.record_intake(
        task_id,
        {
            "state": goal_intake.BRIEFED,
            "clerk": {"by": "the scout", "briefing": briefing},
            "reason": "",
            "mission_request": goal_intake.mission_request(
                ledger.task(task_id), briefing, str(project_root)
            ),
        },
    )
    return task_id


def changeable(root: Path) -> set[str]:
    """The files GAGOS may change by itself."""
    return {*editable_python_files(root), *editable_frontend_files(root)}


def may_not(files: Iterable[str], *, root: Path, envelope: Any) -> str | None:
    """Why GAGOS may not change *files* itself for a job, in plain words; None when it
    may."""
    files = list(files)
    allowed = changeable(root)
    shut = [rel.rpartition("/")[2] for rel in files if rel not in allowed]
    if shut:
        return (
            "For that a part of me has to change which I may not touch myself "
            f"({', '.join(shut)}). Claude Code can do it with you."
        )
    live = envelope.live()
    if live is None:
        return (
            "My mission permission does not hold: it has ended, or the emergency stop is "
            'on. When it holds again, press "Make it a job" once more.'
        )
    if live.terms.refusal(files, mission_kind(files)):
        named = ", ".join(rel.rpartition("/")[2] for rel in files)
        return f"My mission permission does not cover this ({named})."
    return None


def no_scout(why: Exception) -> str:
    """Why the operator's words could not be looked into, in plain words. The error
    itself is for the log, never for an answer."""
    if is_usage_limit_error(why):
        return "Your Claude plan has reached its limit. Try again when it lifts."
    if needs_sign_in(why):
        return "Your Claude plan is signed out. Sign in with /login in Claude Code."
    return "Claude did not answer. Try again in a few minutes."


def _its_folder(data_dir: Path | None = None) -> Path:
    return Path(data_dir or config.DATA_DIR) / "gagos_daily"


def start_the_hour(
    run: Callable[..., Any] = subprocess.run, data_dir: Path | None = None
) -> bool:
    """Ask Windows to start GAGOS's hour now. One that works already takes the job
    before it ends; where Windows does not start it, the next hour takes it. A copy of
    GAGOS with data of its own, where no hour ever wrote a log, starts none."""
    if not (_its_folder(data_dir) / "logs").is_dir():
        return False
    try:
        done = run(  # noqa: S603, S607 - fixed argv, no shell
            ["schtasks", "/Run", "/TN", HOUR],
            capture_output=True,
            timeout=20,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def hour_works(data_dir: Path | None = None) -> bool:
    """Whether GAGOS's hour works at this moment."""
    lock = _its_folder(data_dir) / _LOCK
    try:
        return time.time() - lock.stat().st_mtime < _LOCK_S
    except OSError:
        return False


@lru_cache(maxsize=1)
def merges_in(root: Path) -> frozenset[int]:
    """The pull requests that are in the code of *root*, by its own history. GAGOS starts
    anew with each merge of its operator's, so one look for each start is enough."""
    try:
        lines = main_line(root)
    except (OSError, subprocess.SubprocessError, StaticCheckUnavailable):
        return frozenset()  # the ledger hears of the merges in GAGOS's next hour
    return frozenset(int(found[1]) for found in map(_MERGE.match, lines) if found)


def ended(mission: Mapping[str, Any]) -> bool:
    """Whether a job's mission is over without a change. One a plan's limit stopped is
    not: the limit lifts by itself, and the job goes on."""
    limited = is_usage_limit_error(str(mission.get("reason") or ""))
    return mission.get("state") in _ENDED and not limited


def _said(why: Any, most: int) -> str:
    return " ".join(str(why or "").split())[:most].rstrip(" .")


def _failed(why: Any) -> Stand:
    said = _said(why, 400) or "nobody said why"
    for prefix, plain in _IN_PLAIN_WORDS:
        if said.startswith(prefix):
            said = plain + said[len(prefix) :]
            break
    return Stand(FAILED, f"It did not work: {said}.")


def _waits(why: Any) -> Stand:
    said = _said(why, 300)
    if is_usage_limit_error(said):
        said = "my plan has reached its limit. I go on when it lifts"
    return Stand(WAITING, f"It waits: {said}." if said else _SAYS[WAITING])


def _of_its_change(change: Mapping[str, Any]) -> Stand:
    """Where the job is once a writer has answered."""
    url, status = change.get("pr_url"), change.get("status")
    if url:
        number = _PR_NUMBER.search(url)
        named = f"pull request #{number[1]}" if number else url
        text = f"Done: {named}. GitHub tests it, then it waits for your merge."
        return Stand(READY, text, url)
    if status in ("accepted", "committed"):
        return Stand(DELIVERY, _SAYS[DELIVERY])
    if status == "proposed":
        station = TESTS if change.get("sandbox") is None else REVIEW
        return Stand(station, _SAYS[station])
    if status == "stale":
        return _failed("the file changed in the meantime. Press the button once more")
    if status == "failed":
        return _failed("its last tests failed on the newest version of me")
    noes = [
        review.get("reason")
        for review in (change.get("reviews") or {}).values()
        if review.get("verdict") != "accept"
    ]
    return _failed(change.get("refusal") or next(filter(None, noes), None))


def _stand(
    task: Mapping[str, Any],
    mission: Mapping[str, Any],
    works: bool,
    repaired: Callable[[], bool],
) -> Stand:
    state, why = mission.get("state"), mission.get("reason")
    if state == WARNED_STATE:
        # Told here only once the operator said yes to it: the warning is answered.
        state, why = "awaiting_approval", None
    if task["status"] == "cancelled":
        return Stand(WITHDRAWN, _SAYS[WITHDRAWN])
    if ended(mission):
        return _failed(f"my council said no: {why}" if state == "blocked" else why)
    runs = state == "awaiting_approval" and works
    if task["proposal"] and task["status"] == "taken":
        stand = _of_its_change(task["proposal"])
        # While its mission runs, a change that did not hold is written once more, and
        # only once: what does not hold after that has failed.
        once_more = runs and stand.station == FAILED and not repaired()
        return Stand(WRITER, _REPAIRS) if once_more else stand
    if task["status"] == "refused":
        return _failed(task.get("reason"))
    if why or not works:
        return _waits(why)
    if runs and str(task.get("reason") or "").startswith(AGAIN):
        return Stand(WRITER, _REPAIRS)
    station = {STARTED: COUNCIL, "awaiting_approval": WRITER}.get(state, WAITING)
    return Stand(station, _SAYS[station])


def begins(begin: date, today: date | None = None) -> str:
    """When GAGOS begins on a goal it asked about, now that the operator said yes: until
    *begin* it does only what they ask for themselves (``CODING_RESTS_UNTIL`` in
    ``tools/gagos_daily_parts/goals.py``). Until 2026-12-28 it always promised one of its
    next working hours, also while it rested."""
    if (today or date.today()) < begin:
        return f"I begin on {begin.day} {begin:%B}: until then my own work rests."
    return _SOON


def jobs(
    ledger: Any,
    *,
    since: datetime,
    works: bool,
    open_pulls: Collection[int] = (),
    running: Collection[int] = (),
    begin: date | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """What GAGOS does on the operator's word, the newest first: their own jobs, and the
    goals it asked them about once they said yes (``asked``: "you" or "me"). Every one
    that is not over, every change that still waits for their merge (*open_pulls*: the
    numbers of the open pull requests; *running*: of those in the code that runs), and
    what began since *since*. *works*: whether GAGOS's hour works at this moment;
    *begin*: the day its own work begins again."""
    missions, lets, merged = (
        ledger.originations(),
        ledger.operator_lets(),
        ledger.merged_prs(),
    )
    now = today or date.today()
    resting = begins(begin, now) if begin and now < begin else ""
    told = []
    for task in ledger.task_progress():
        tid = task["task_id"]
        let = lets.get(tid)
        if task["said_by"] != JOB_BY and not let:
            continue
        mission = missions.get(tid) or {}
        stand = _stand(task, mission, works, lambda: bool(ledger.set_aside_for(tid)))
        if let and resting and stand.station == WAITING:
            stand = Stand(WAITING, resting)
        found = _PR_NUMBER.search(stand.pr_url or "")
        number = int(found[1]) if found else 0
        if stand.station == READY and (stand.pr_url in merged or number in running):
            stand = Stand(MERGED, _SAYS[MERGED], stand.pr_url)
        unmerged = stand.station == READY and number in open_pulls
        began = datetime.fromisoformat(let["said_at"] if let else task["created_at"])
        if stand.over and not unmerged and began < since:
            continue
        said = {"id": tid, "job": task["text"], "files": task["files"]}
        said["asked"] = "me" if let else "you"
        told.append({**said, "over": stand.over, **asdict(stand)})
    return told[::-1]
