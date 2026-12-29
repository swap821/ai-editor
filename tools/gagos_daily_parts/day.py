"""The clerk, the day, and the operator's tasks."""

from __future__ import annotations

import argparse
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from aios import config
from aios.maintenance.daily_work import REQUIRED_REVIEWERS, TaskRefused, DailyLedger
from tools import gagos_daily as _g


# --------------------------------------------------------------------- the clerk

#: What the clerk returns for a disagreement, in the form the local workforce
#: service reads: field name -> type. The service takes this mapping's keys as
#: the exact set of fields, so a JSON-Schema object here ("type", "properties",
#: "required") made it reject the right answer as extra fields. That was
#: GAGOS's first day, 2026-11-02: "Extra fields rejected: ['crux', 'summary']".
CLERK_SCHEMA = {"summary": "str", "crux": "str"}


def clerk_summarise(p: dict, reviews: dict, *, service=None) -> dict:
    """GAGOS's clerk -- a local model, nothing leaves the machine -- summarises
    for the operator why the two reviewers disagreed. Advisory only: it decides
    nothing (a disagreement never ships). With no model the operator admitted,
    the clerk's service refuses, and that refusal is recorded as honestly."""
    from datetime import timedelta

    from aios.domain.local_workforce.contracts import LocalJobProfile, LocalJobRequest

    if service is None:
        from aios.operations.clerk_admin import default_service

        service = default_service()
    payload = "\n".join(
        [
            f"A proposed change to {p['rel']} (ESLint rule {p['rule']}).",
            "Two independent reviewers disagreed about it:",
            *(
                f"- {_g.REVIEWER_LABELS[r]}: {reviews[r]['verdict']}: {reviews[r]['reason']}"
                for r in _g.REVIEW_ORDER
            ),
            "",
            "The change:",
            p["diff"] or "",
            "",
            "In two sentences, summarise the disagreement for the operator, and "
            "name its crux: the one fact that would settle it.",
        ]
    )
    request = LocalJobRequest(
        job_id=f"gagos-daily-{p['proposal_id']}",
        job_profile=LocalJobProfile.SUMMARISE_DISAGREEMENT,
        input_schema_version="1.0",
        evidence_references=frozenset({p["proposal_id"]}),
        redacted_payload=payload,
        token_budget=400,
        deadline=datetime.now(timezone.utc) + timedelta(seconds=180),
        required_output_schema=CLERK_SCHEMA,
    )
    result = service.run_advisory_job(request)
    output = dict(result.structured_output or {})
    return {
        "status": result.status,
        "model": result.model_id,
        "summary": output.get("summary"),
        "crux": output.get("crux"),
        "reason": result.failure_reason,
    }


def cmd_clerk(args: argparse.Namespace) -> int:
    led = _g.ledger()
    for p in led.disagreements_without_clerk():
        try:
            job = clerk_summarise(p, led.reviews(p["proposal_id"]))
        except Exception as exc:  # recorded, never hidden
            job = {
                "status": "failed",
                "model": None,
                "reason": f"{type(exc).__name__}: {exc}"[:300],
            }
        led.record_clerk(
            p["proposal_id"],
            model=job.get("model"),
            status=job["status"],
            summary=job.get("summary"),
            crux=job.get("crux"),
            reason=job.get("reason"),
        )
        print(
            f"  {p['proposal_id']}: clerk {job['status']}"
            + (f" ({job.get('reason')})" if job["status"] != "completed" else "")
        )
    return 0


# --------------------------------------------------------------------- the day

#: At most this many proposals in one hour's batch, rejections included. A
#: ceiling, not a delivery target (Codex, 2026-10-30). Until 2026-11-02 GAGOS
#: ran one batch of 2 a day: the hourly interval Codex and Claude Code agreed
#: was meant for their own review loop, not for GAGOS's work. The operator
#: corrected it: "GAGOS will work 24/7 continously". It now runs a batch every
#: hour; one review pass covers a batch. 10 until 2026-11-11, raised with the
#: Claude writers' share at the operator's word.
BATCH_PROPOSALS = 20

#: At most this many proposals each reviewer reviews in one run.
REVIEW_LIMIT = 20


def _slot() -> str:
    """This batch's slot: the UTC hour. One batch per slot."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")


def in_flight(led: DailyLedger, open_prs: list[str]) -> set[str]:
    """Files GAGOS's unmerged work touches: under review, accepted, committed
    but unpublished, or in a PR not yet merged or closed. A new proposal on
    one would go stale against GAGOS's own change, so a batch leaves them
    alone until that work merges or is turned down. Files another batch has
    claimed and not yet released are left alone too."""
    busy = {
        p["rel"]
        for p in led.proposals()
        if p["status"] in ("proposed", "accepted", "committed")
    }
    return busy | led.rels_in_prs(open_prs) | led.claimed_files()


def unsettled_prs(led, state=None) -> list[str]:
    """GAGOS's PRs not known to be merged or closed, whose files stay its own
    and whose being open holds delivery. A PR GitHub once called MERGED is
    remembered and never asked about again: merged is final, and asking about
    every PR ever opened, each hour, let one failed lookup (UNKNOWN, which
    fails closed) hold delivery for an hour on a PR merged long before
    (2026-11-18 #635, 2026-11-21 #675). CLOSED is asked each time, since a
    closed PR can be reopened; UNKNOWN still holds."""
    state = state or _g._pr_state
    merged = led.merged_prs()
    unsettled = []
    for url in led.pr_urls():
        if url in merged:
            continue
        answer = state(url)
        if answer == "MERGED":
            led.record_merged(url)
        elif answer != "CLOSED":
            unsettled.append(url)
    return unsettled


def _pr_state(url: str) -> str:
    """OPEN, MERGED or CLOSED; UNKNOWN when GitHub cannot be asked (which
    blocks the day: fail closed)."""
    try:
        return (
            subprocess.run(
                ["gh", "pr", "view", url, "--json", "state", "-q", ".state"],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            ).stdout.strip()
            or "UNKNOWN"
        )
    except Exception:
        return "UNKNOWN"


def _goals_and_missions(args, led: DailyLedger, root: Path, open_prs) -> None:
    """The hour's way from a goal to a mission that ran."""
    # The goals GAGOS takes on itself from its own gaps (step 2), before the
    # clerk briefs this hour's goals, so they are briefed with the rest.
    try:
        _g.self_goals_hour(led, root, busy=in_flight(led, open_prs))
    except Exception as exc:  # the hour's other work goes on; said
        print(f"  self-goals: none this hour: {type(exc).__name__}: {exc}"[:400])
    # GAGOS's self-critic (step 3 of the colony order, 2026-12-07): once a
    # day its own evidence, read by a model that is neither a writer nor
    # the reviewer, at most two goals, set before the clerk briefs the
    # hour's goals so they go the way every goal goes.
    try:
        _g.critic_hour(led, root, busy=in_flight(led, open_prs))
    except Exception as exc:  # the hour's other work goes on; said
        print(f"  self-critic: none this hour: {type(exc).__name__}: {exc}"[:400])
    # Goals first through the clerk (the one-system plan, phase 1).
    try:
        _g.goals_hour(led, root)
    except Exception as exc:  # the hour's other work goes on; said
        print(f"  goals: the clerk's intake failed: {type(exc).__name__}: {exc}"[:400])
    # Then briefed goals to the council, inside his envelope (move A2b).
    try:
        _g.missions_hour(led, root)
    except Exception as exc:  # the hour's other work goes on; said
        print(f"  missions: origination failed: {type(exc).__name__}: {exc}"[:400])
    # Then the missions the council deliberated run, inside his envelope
    # (move A3), before the batch: their goals are withheld from it.
    try:
        _g.runs_hour(led, root, region=args.region)
    except Exception as exc:  # the hour's other work goes on; said
        print(f"  missions: the runs failed: {type(exc).__name__}: {exc}"[:400])


def _judge_and_deliver(args, led: DailyLedger, root: Path, held: str | None) -> None:
    """The hour's way from a proposal to a pull request."""
    # Before any reviewer reads a proposal, its tests run in the sandbox.
    _g.cmd_test(argparse.Namespace(project=str(root), again=None))
    # Finishing earlier reviews is not a new batch.
    for reviewer in REQUIRED_REVIEWERS:
        _g.cmd_review(
            argparse.Namespace(
                reviewer=reviewer,
                limit=REVIEW_LIMIT,
                model=_g.REVIEWER_MODELS[reviewer],
                timeout=900,
            )
        )
    for pid in led.resettle():
        print(f"  {pid}: decided by the reviews already recorded")
    # D15: credit the decided proposals, then reflect on rules with new verdicts.
    _g.cmd_reflect(argparse.Namespace(region=args.region, limit=None))
    _g.cmd_clerk(argparse.Namespace())
    if not held:
        _g.cmd_deliver(
            argparse.Namespace(
                worktree=str(root),
                branch=None,
                check_timeout=600,
                open_pr=True,
                pr_footer="",
            )
        )


def cmd_daily(args: argparse.Namespace) -> int:
    """GAGOS's hour, run by its own scheduler around the clock, needing no one
    to start it: one batch, then the reviews, then delivery. An open GAGOS PR
    holds back only delivery; proposing and reviewing go on, on files no
    unmerged GAGOS work touches (the operator, 2026-11-02)."""
    root = Path(args.project).resolve()
    led = _g.ledger()
    today = _g._today()
    slot = _g._slot()
    if _g.withhold_bedrock_key():
        print(
            "  Bedrock is out of this hour: the key in GAGOS's keystore is not used "
            "(AIOS_GAGOS_BEDROCK_WRITERS=1 brings it back)"
        )
    _g.offer_plan_to_council()
    # The operator's own jobs before everything else (2026-12-27): the hour was
    # started for them.
    _g.jobs_hour(led, root, region=args.region)
    # Work an earlier hour committed but could not publish comes first: it is
    # published (or its PR found) before anything new is delivered.
    held = _g.publish_pending(led, root)
    # Asked whether publishing failed or not: the files of every PR not known
    # to be merged or closed stay GAGOS's, whatever else went wrong (Codex's
    # review of #580: a failed publication left an open PR's files unguarded).
    open_prs = unsettled_prs(led)
    # A job of the operator's went alone and holds nothing back; its files stay its own.
    own = [url for url in open_prs if url not in _g.job_pulls(led)]
    if held is None and own:
        held = f"GAGOS's previous PR is not merged or closed: {', '.join(own)}"
    if held:
        print(f"{slot}: delivery waits -- {held}")
    rests = _g.coding_rests()
    if rests:
        until = _g.CODING_RESTS_UNTIL
        print(f"  its own coding rests until {until:%Y-%m-%d %H:%M} UTC, by his word")
    if not led.reserve_day(slot):
        # The hour is claimed atomically before any proposal: two overlapping
        # runs can never both propose (Codex's review of #566).
        print(f"{slot}: this hour's batch already ran or is running")
    else:
        if _g._git(root, "status", "--porcelain"):
            led.record_day(slot, "blocked", f"{root} has uncommitted changes")
            print(f"refused: {root} has uncommitted changes")
            return 2
        _g._git(root, "fetch", "-q", "origin", "master")
        _g._git(root, "checkout", "-q", "--detach", "origin/master")
        # GAGOS's understanding of itself first (organ 28): the council reads
        # it when it plans this hour's missions.
        try:
            _g.understanding_hour(root)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  understanding: no passport this hour: {type(exc).__name__}: {exc}"[
                    :400
                ]
            )
        if not rests:
            _goals_and_missions(args, led, root, open_prs)
        # Its review-ready skills, activated inside his standing skill envelope
        # (2026-11-18), never without one.
        try:
            _g.skills_hour()
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  skills: none activated: {type(exc).__name__}: {exc}"[:400])
        # GAGOS's own documents, kept current in its knowledge base (move C).
        try:
            _g.knowledge_hour(root)
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  knowledge: the refresh failed: {type(exc).__name__}: {exc}"[:400])
        # The friction it keeps meeting, proposed to organ 46 as lessons.
        try:
            _g.governance_hour(led)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  governance: no lessons this hour: {type(exc).__name__}: {exc}"[:400]
            )
        # What it is missing, in its own words, and whose it is to fix.
        picture = None
        try:
            picture = _g.self_model_hour(led, root)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  self-model: not read this hour: {type(exc).__name__}: {exc}"[:400]
            )
        # Once a day: how others dealt with one of these weaknesses (2026-12-27).
        try:
            if picture is not None:
                _g.outward_hour(picture)
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  outward: not looked: {type(exc).__name__}: {exc}"[:400])
        try:
            _g.diary_hour()
        except Exception as exc:
            print(f"  diary: not kept this hour ({type(exc).__name__})")
        rc = 0
        if not rests:
            rc = _g.cmd_propose(
                argparse.Namespace(
                    project=str(root),
                    budget=BATCH_PROPOSALS,
                    model=args.model,
                    region=args.region,
                    rules=None,
                    dry_run=False,
                    skip=in_flight(led, open_prs),
                )
            )
        # The claim stands whatever propose did: a failed batch is not a
        # reason to run a second one this hour.
        led.record_day(slot, "ran", None if rc == 0 else f"propose exited {rc}")
    if not rests:
        _judge_and_deliver(args, led, root, held)
    # And those that came while it worked.
    _g.jobs_hour(led, root, region=args.region)
    # What it did since its last line, signed: nobody rewrites it unseen.
    try:
        _g.record_hour(led.path, _g._git(root, "rev-parse", "HEAD"))
    except Exception as exc:  # the next hour's line reaches back to the last one
        print(f"  record: not signed: {type(exc).__name__}: {exc}"[:400])
    reports = config.DATA_DIR / "gagos_daily" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / f"{today}.md").write_text(_g.report(led, day=today), encoding="utf-8")
    return 0


def cmd_lessons(args: argparse.Namespace) -> int:
    """The governance lessons GAGOS proposed to organ 46, for the operator to
    read: each friction's lesson as organ 46's store holds it, or that none
    was proposed. Read only; what to do with a lesson is his."""
    from aios.operations import governance_lessons as gl

    store = gl.lesson_store()
    for friction in gl.FRICTIONS:
        lesson = store.get_current_lesson(friction.lesson_id)
        if lesson is None:
            print(f"{friction.key}: not proposed")
            continue
        print(f"{lesson.lesson_id} ({lesson.status}, {lesson.problem_class})")
        print(f"  seen:     {lesson.observed_harm}")
        print(f"  rule now: {lesson.current_rule}")
        print(f"  proposed: {lesson.proposed_improvement}")
        print(
            f"  evidence: {len(lesson.evidence_refs)} ledger row(s), "
            f"confidence {lesson.confidence}"
        )
        if lesson.status == "proposed":
            print(
                "  yours:    draft an amendment from it (POST /api/v1/governance/"
                f"lessons/{lesson.lesson_id}/draft-amendment), or leave it"
            )
    return 0


def file_reach(text: str, *, redact=None, mask=None) -> str:
    """How a file reaches GAGOS's writers today, on the operator's plans'
    route the writers use: as it is, with placeholders where the scrubbers
    would hide a span (masked as delivery masks, by the alignment-aware
    oracle), or withheld when no masking can make it pass. Counts only; never
    what was matched. *redact* and *mask* stand in for the route in tests."""
    redact = redact or _g.plan_egress_redact
    if redact(text) == text:
        return "sent as it is"
    try:
        masked, mapping = (
            mask(text) if mask else _g.mask_lines(text, _g.plan_mask_redact)
        )
    except Exception:  # noqa: BLE001 - any failure to mask withholds the file
        return "withheld: it cannot be masked"
    if redact(masked) != masked:
        return "withheld: still altered after masking"
    return f"sent with {len(mapping)} placeholder(s)"


def cmd_withheld(args: argparse.Namespace) -> int:
    """The files GAGOS's writers could not work on as written (organ 46's
    lesson "privacy-withheld-file", the operator's yes of 2026-11-16): each
    file a refusal withheld from a writer, or whose answer came back scrubbed,
    with what did it, how often and when last, and how it reaches the writers
    today. What was matched is never printed: he decides file by file whether
    it holds a real secret to move out of the code or a false match."""
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).isoformat()
    rows = _g.ledger().writer_withholdings(since)
    if not rows:
        print(
            f"in the last {args.days} days no file was withheld from a writer, "
            "and no answer came back scrubbed"
        )
        return 0
    root = Path(args.project) if args.project else _g.REPO
    print(f"in the last {args.days} days, {len(rows)} file(s) by what withheld them:")
    for row in rows:
        path = root / row["rel"]
        try:
            today = _g.file_reach(path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            today = "not readable here"
        print(
            f"- {row['rel']}: {row['kind']}, {row['times']} time(s), "
            f"last {row['last_at'][:16]}; today: {today}"
        )
    return 0


# --------------------------------------------------------------------- tasks


def cmd_task(args: argparse.Namespace) -> int:
    """The operator's tasks (2026-11-03): add one, list them, cancel an open one,
    or let a council goal the clerk escalated run as a mission (2026-12-08)."""
    led = _g.ledger()
    if args.task_command == "add":
        try:
            tid = led.add_task(
                args.file,
                args.text,
                said_by="the operator (command line)",
                also=getattr(args, "also", None) or (),
                council=bool(getattr(args, "council", False)),
            )
        except TaskRefused as exc:
            print(f"refused: {exc}")
            return 2
        print(tid)
        return 0
    if args.task_command == "cancel":
        if led.cancel_task(args.task_id):
            print(f"{args.task_id}: cancelled")
            return 0
        task = led.task(args.task_id)
        print(
            f"{args.task_id}: not cancelled, "
            + (f"it is {task['status']}, not open" if task else "no such task")
        )
        return 2
    if args.task_command == "let":
        why = led.let_goal(args.task_id, said_by="the operator (command line)")
        if why:
            print(f"{args.task_id}: not let run, {why}")
            return 2
        print(
            f"{args.task_id}: let run; a mission takes it in an hour with a free "
            "slot of your envelope"
        )
        return 0
    waiting = {t["task_id"]: t["warning"] for t in led.escalated_waiting()}
    for t in led.task_progress():
        p = t["proposal"]
        state = t["status"]
        if t["task_id"] in waiting:
            why = (
                "its council warns"
                if waiting[t["task_id"]]
                else "escalated by the clerk"
            )
            state += f" ({why}: waits for your word, `task let`)"
        if p and len(t["proposals"]) > 1:
            state += " -> proposals " + ", ".join(
                f"{m['proposal_id']} {m['status']}" for m in t["proposals"]
            )
            if p["pr_url"]:
                state += f" {p['pr_url']}"
        elif p:
            state += f" -> proposal {p['proposal_id']} {p['status']}"
            if p["pr_url"]:
                state += f" {p['pr_url']}"
        elif t["status"] == "refused" and t["reason"]:
            state += f" ({t['reason']})"
        first = (t["text"].splitlines() or [""])[0]
        print(f"{t['task_id']} {state} {','.join(t['files'])}: {first}")
    return 0
