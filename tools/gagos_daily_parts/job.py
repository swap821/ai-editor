"""The operator's jobs in GAGOS's hour (plan step 18, 2026-12-27): each goes through every
station alone, before anything of GAGOS's own, and straight away: the hour is started for
it. GAGOS's own coding may rest until 8 January; a job of the operator's does not."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from aios import config
from aios.maintenance.daily_work import DailyLedger
from aios.maintenance.sandbox_tests import SandboxVerdict
from aios.operations.operator_jobs import FAILED, JOB_BY, READY, STARTED, ended, jobs
from aios.runtime.king_report import both_sides
from aios.runtime.run_ledger import RunLedgerStore
from tools import gagos_daily as _g


def job_of(led: DailyLedger, proposal_id: str) -> str | None:
    """The job of the operator's that this change is for, if it is for one."""
    task = led.task_of_proposal(proposal_id) or {}
    return task["task_id"] if task.get("said_by") == JOB_BY else None


def job_pulls(led: DailyLedger) -> set[str]:
    """The pull requests of the operator's jobs."""
    changes = (t["proposal"] for t in led.task_progress() if t["said_by"] == JOB_BY)
    return {change["pr_url"] for change in changes if change and change["pr_url"]}


def warned_of(led: DailyLedger, tid: str) -> str:
    """What the council warned of before it worked on the job, and which queens had
    nothing against it. The operator asked for the job, so it went on: they read both
    sides where they decide, in its pull request (2026-12-29)."""
    mission = (led.originations().get(tid) or {}).get("mission_id")
    if not mission:
        return ""
    try:
        weighed = RunLedgerStore(config.COUNCIL_RUNTIME_DIR).read(mission)
    except (OSError, ValueError):
        return "I cannot read any more what my council said before the work."
    return both_sides(weighed.council_verdicts)


def job_pull(
    led: DailyLedger, tid: str, ids: list[str], footer: str
) -> tuple[str, str]:
    """The title and the text of a job's pull request: what the operator asked for, what
    changed and who checked it. Scrubbed, as everything that leaves for GitHub."""
    task = led.task(tid) or {}
    wanted = " ".join(_g.egress_redact(task["text"]).split()).rstrip(".")
    title = wanted if len(wanted) <= 100 else wanted[:97].rstrip() + "..."
    briefing = (led.intakes()[tid].get("clerk") or {}).get("briefing") or {}
    out = [f"**What you asked for:** {wanted}.", ""]
    if briefing.get("done_when"):
        out += [f"**Done when:** {_g.egress_redact(briefing['done_when'])}", ""]
    if noes := led.set_aside_for(tid):
        why = _g.egress_redact(noes[0])
        out += [f"**This is the second try.** The first did not hold: {why}", ""]
    if warning := warned_of(led, tid):
        out += [f"**Before the work:** {_g.egress_redact(warning)}", ""]
    changes = [p for p in led.proposals() if p["proposal_id"] in ids]
    out += ["**What changed**", *(f"- `{p['rel']}`" for p in changes), ""]
    out.append("**Who checked it**")
    said = []
    for p in changes:
        if p.get("sandbox"):
            tests = SandboxVerdict.from_json(p["sandbox"])
            said.append(f"- its tests in the sandbox: {tests.outcome}: {tests.summary}")
        for name, review in led.reviews(p["proposal_id"]).items():
            who = f"{_g.REVIEWER_LABELS[name]} ({_g.model_name(review['model'])})"
            said.append(f"- {who}: {review['verdict']}: {review['reason']}")
    out += [_g.egress_redact(line) for line in dict.fromkeys(said)]
    return title, "\n".join([*out, "", *_g.credits(led, ids), "", footer])


def job_waits(led: DailyLedger, tid: str | None, why: str) -> None:
    """Why the job *tid* cannot go on now, kept for the face to say. A mission its
    council has passed already is kept with it."""
    if tid is None or led.task(tid)["status"] != "open":
        return
    mission = led.originations().get(tid) or {}
    if mission.get("state") != "awaiting_approval":
        mission = {"state": "refused"}
    led.record_origination(tid, {**mission, "reason": why})


def unfinished(led: DailyLedger) -> list[dict]:
    """The operator's jobs with a station still to come, the oldest first."""
    missions = led.originations()

    def goes_on(task: dict) -> bool:
        if task["status"] == "open":
            return not ended(missions.get(task["task_id"]) or {})
        return (task["proposal"] or {}).get("status") == "accepted"

    return [t for t in led.task_progress() if t["said_by"] == JOB_BY and goes_on(t)]


def in_the_way(led: DailyLedger, task: dict) -> str | None:
    """A pull request of GAGOS's that changes one of the files and is not merged yet."""
    for url in _g.unsettled_prs(led):
        if led.rels_in_prs([url]) & set(task["files"]):
            return f"{url} changes the same file and waits for your merge"
    return None


def run_job(led: DailyLedger, root: Path, task: dict, *, region: str) -> None:
    """One job from the council to its pull request, nothing beside it."""
    tid = task["task_id"]
    print(f"  job {tid}: {task['text'][:160]}")
    if task["status"] == "open":
        if why := in_the_way(led, task):
            print(f"    it waits: {why}")
            return job_waits(led, tid, why)
        # Worked on from now on: what it waited for is over. A mission its council has
        # passed already is not weighed again.
        mission = led.originations().get(tid) or {}
        if mission.get("state") != "awaiting_approval":
            mission = {"state": STARTED}
        led.record_origination(tid, {**mission, "reason": None})
    _g._git(root, "fetch", "-q", "origin", "master")
    _g._git(root, "checkout", "-q", "--detach", "origin/master")
    _g.missions_hour(led, root, only=tid)
    _g.runs_hour(led, root, region=region, only=tid)
    _g.cmd_deliver(
        argparse.Namespace(
            worktree=str(root),
            branch=f"gagos/job-{tid}",
            check_timeout=600,
            open_pr=True,
            pr_footer="",
            only=tid,
        )
    )
    _g._git(root, "checkout", "-q", "--detach", "origin/master")


def ring(text: str) -> None:
    """The doorbell: the operator may be somewhere else when a job is over."""
    from tools.health_watch import windows_toast

    windows_toast("GAGOS", text)


def jobs_hour(led: DailyLedger, root: Path, *, region: str) -> None:
    """Every job of the operator's that waits, one after the other, each tried once here.
    One that cannot go on is said, and the next one is taken."""
    tried: list[str] = []
    while todo := [t for t in unfinished(led) if t["task_id"] not in tried]:
        task, tid = todo[0], todo[0]["task_id"]
        tried.append(tid)
        if _g._git(root, "status", "--porcelain"):
            print(f"  jobs wait: {root} has uncommitted changes")
            return
        try:
            run_job(led, root, task, region=region)
        except Exception as exc:  # said, never hidden; the hour's own work goes on
            why = f"{type(exc).__name__}: {exc}"[:300]
            print(f"  job {tid}: {why}")
            job_waits(led, tid, why)
        put_at = datetime.fromisoformat(task["created_at"])
        for job in jobs(led, since=put_at, works=True):
            if job["id"] == tid and job["station"] in (READY, FAILED):
                _g.ring(f"{job['text']} ({job['job'][:120]})")
