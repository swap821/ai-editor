"""propose: lint the frontend and Python, and ask GAGOS's writers for fixes."""

from __future__ import annotations

import argparse
import functools
import os
import subprocess
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any
from aios.core import cloud_spend
from aios.maintenance.daily_work import (
    ARM_ON,
    MISSING_TEST,
    NO_MODEL,
    is_python_rule,
    TESTER_SYSTEM,
    Finding,
    MaskingFailed,
    digest,
    findings,
    first_test_prompt,
    is_python,
    missing_tests,
    proposal_prompt,
    proposer_system,
    subject_of,
)
from aios.maintenance.frontend_static import StaticCheckUnavailable
from aios.maintenance.python_static import PYTHON_SCOPE, check_python_texts
from aios.application.governance.emergency_stop import EmergencyStopError
from aios.application.workers.workshop_foundry import WriterLeg
from tools import gagos_daily as _g


def cmd_propose(args: argparse.Namespace) -> int:
    root = Path(args.project).resolve()
    led = _g.ledger()
    head = _g._git(root, "rev-parse", "HEAD")
    direction = _g.load_direction(_g._direction_path())
    # The operator's taste reaches the proposer and both reviewers, scrubbed
    # like everything else that leaves the machine.
    notes = tuple(
        f"The operator's direction: {_g.egress_redact(note)}"
        for note in direction.notes
    )
    facts = _g.project_facts(root) + notes
    if _g._git(root, "status", "--porcelain", "--", "frontend/src", *PYTHON_SCOPE):
        print(f"refused: GAGOS's files have uncommitted changes in {root}")
        return 2
    rules = tuple(args.rules or direction.rules or _g.WORK_RULES)
    texts = {
        rel: (root / rel).read_bytes().decode("utf-8")
        for rel in _g.editable_frontend_files(root)
    }
    try:
        results = _g.check_texts(root, texts)
    except StaticCheckUnavailable as exc:
        print(f"refused: {exc}")
        return 2
    python_checked = False
    if any(is_python_rule(r) for r in rules):
        # Its backend and itself; unavailable, the frontend's work goes on.
        try:
            py_texts = {
                rel: (root / rel).read_bytes().decode("utf-8")
                for rel in _g.editable_python_files(root)
            }
            results.update(check_python_texts(root, py_texts))
            texts.update(py_texts)
            python_checked = True
        except (StaticCheckUnavailable, subprocess.CalledProcessError) as exc:
            print(f"Python work skipped this batch: {exc}")
    every = Counter(m.rule for r in results.values() for m in r.warnings())
    busy = set(getattr(args, "skip", None) or ())

    def base_of(f: Finding) -> str:
        # A first test's base is its module: a changed module is new work.
        return texts[subject_of(f.rel)] if f.rule == MISSING_TEST else texts[f.rel]

    candidates = findings(results, rules=[r for r in rules if r != MISSING_TEST])
    if MISSING_TEST in rules:
        candidates += missing_tests(texts, lambda rel: (root / rel).exists())
    work = direction.steer(
        [
            f
            for f in candidates
            if f.rel not in busy
            and led.may_attempt(f.rel, f.rule, digest(base_of(f)))
            # D16: an attempt is not spent before its rule's playbook exists
            # (while D15's playbook is on; it ended 2026-12-01).
            and not (_g.D15_PLAYBOOK_ON and led.awaits_first_reflection(f.rule))
        ]
    )
    if busy:
        print(f"left alone, GAGOS's unmerged work touches them: {len(busy)} file(s)")
    print(
        f"{root} @ {head[:12]}: {len(texts)} editable files, "
        f"{sum(every.values())} warnings; {len(work)} findings not yet attempted "
        f"for {', '.join(rules)}"
    )
    waiting = {rule: n for rule, n in every.items() if rule not in rules}
    if waiting:
        print(
            "not attempted (their fix can change behaviour or spans files): "
            + ", ".join(f"{rule} {n}" for rule, n in sorted(waiting.items(), key=str))
        )
    if args.dry_run:
        theirs = _g.council_goals(led) | led.held_for_council()
        open_tasks = [t for t in led.tasks(status="open") if t["task_id"] not in theirs]
        for t in open_tasks[: args.budget]:
            print(f"  would take task {t['task_id']} in {t['rel']}")
        for f in work[: args.budget]:
            print(f"  would propose: {f.rule} in {f.rel} ({len(f.warnings)})")
        return 0
    # Measured here, on master and before any model: whether the cloud may be
    # asked this hour or not, the scoreboard has its hour.
    led.record_measures(
        _g._slot(),
        head,
        _g.completion_measures(
            root, texts, every, rules, python_checked=python_checked
        ),
    )
    allowed, why = _g.cloud_coding_allowed()
    if not allowed:
        print(
            f"refused by GAGOS's egress law: the '{_g.TASK}' task may not go to the "
            f"cloud ({why}). Run with AIOS_ROUTER_CLOUD_TASKS including {_g.TASK}."
        )
        return 2
    # Each finding is made ready here, one at a time and without a model:
    # what cannot be sent is recorded and costs nothing of the batch. The
    # operator's tasks come first (2026-11-03), oldest first.
    jobs = _g.task_jobs(led, root, head, busy, notes, facts, args.budget)
    # A file a task takes this batch is the task's: a lint fix on it would be a
    # second proposal on the same base, and one of the two would go stale
    # (both reviewers of the tasks build, 2026-11-03).
    tasked = {
        rel
        for job in jobs
        for rel in ([part[0] for part in job[8]] if job[8] else [job[0].rel])
    }
    # Step 2 of the colony order (2026-12-07): a few first tests go to agents,
    # which run the tests and the type check before they answer, those the
    # one-shot writers could not write first; the rest go to the one-shot
    # writers, as before.
    if not args.model:
        by_agents = _g.agent_first_tests(
            led,
            root,
            head,
            [f for f in candidates if f.rel not in busy | tasked],
            base_of,
        )
        work = [f for f in work if f.rel not in by_agents]
    for f in work:
        if len(jobs) >= args.budget:
            break
        if f.rel in tasked:
            continue
        text = base_of(f)
        known = notes if is_python(f.rel) else facts
        common = dict(base_text=text, base_commit=head, facts=known)
        # D15: the finding's arm is fixed by its path, rule and base; the ON
        # arm's writer is shown the rule's playbook, the OFF arm's is not.
        # Off since D15 ended (D15_PLAYBOOK_ON): no arm, nothing shown.
        arm = _g.d15_arm(f.rel, f.rule, digest(text)) if _g.D15_PLAYBOOK_ON else None
        active = led.playbook(f.rule)
        shown = active if arm == ARM_ON else []
        if len(text) > _g.MAX_FILE_CHARS:
            led.record_proposal(
                f,
                **common,
                model=NO_MODEL,
                new_text=None,
                verdict=None,
                refusal=f"file is {len(text)} characters; the bound for a "
                f"whole-file proposal is {_g.MAX_FILE_CHARS}",
            )
            continue
        # What the scrubbers would redact stays here, behind placeholders: for
        # the operator's plans as his plans' route filters GAGOS's code
        # (identifiers shown), and for every other writer under the full
        # filter (job_for picks).
        refusals = [_g.egress_redact(r) for r in led.refusal_reasons(f.rule)]

        def built(plan: bool) -> tuple[str, Any]:
            try:
                masked, mapping = _g.mask_lines(
                    text, _g.plan_mask_redact if plan else _g.mask_redact
                )
            except MaskingFailed as exc:
                return "masking", str(exc)
            if f.rule == MISSING_TEST:
                system = TESTER_SYSTEM
                prompt = first_test_prompt(
                    f,
                    masked,
                    example=_example_test(texts, f.rel),
                    prior_refusals=refusals,
                    masked=bool(mapping),
                    facts=known,
                    playbook=shown,
                )
            else:
                system = proposer_system(f.rel)
                prompt = proposal_prompt(
                    f,
                    masked,
                    prior_refusals=refusals,
                    masked=bool(mapping),
                    facts=known,
                    playbook=shown,
                )
            altered = (_g.plan_would_be_altered if plan else _g.would_be_altered)(
                prompt, system
            )
            if altered:
                return "altered", altered
            return "job", (masked, mapping, prompt, system)

        for_plan, full = built(True), built(False)
        if for_plan[0] != "job" and full[0] != "job":
            if full[0] == "altered":
                common.update(
                    arm=arm,
                    playbook_seen=[e["entry_id"] for e in shown],
                    playbook_active=len(active),
                )
            led.record_proposal(
                f,
                **common,
                model=NO_MODEL,
                new_text=None,
                verdict=None,
                refusal=full[1],
            )
            print(f"  skipped {f.rel}: {full[1]}")
            continue
        common.update(
            arm=arm,
            playbook_seen=[e["entry_id"] for e in shown],
            playbook_active=len(active),
        )
        first, second = (for_plan, full) if for_plan[0] == "job" else (full, None)
        other = None
        if second is not None:
            other = (
                (f, text, *second[1], common, None, None)
                if second[0] == "job"
                else second[1]
            )
        jobs.append((f, text, *first[1], common, None, None, other))
    if args.model:
        roster, probe = (args.model,), None
    else:
        workforce = (*_g.WORKFORCE, *_g.bedrock_writers())
        if any(m in _g.BEDROCK_WRITERS for m in workforce):
            from aios.core.bedrock import credentials_available

            # With no key, the Bedrock writers cannot be asked; the others can.
            if not credentials_available(args.region):
                print("  the Bedrock writers wait: no Bedrock key")
                workforce = tuple(m for m in workforce if m not in _g.BEDROCK_WRITERS)
        # A writer whose last call its provider refused (AWS refused the
        # account on 2026-11-02; the operator's plan has usage limits) is given
        # one finding a batch, the longest refused first, until it answers: the
        # rest of the work goes to writers that answer.
        refused = led.refused_writers(workforce)
        # A writer at its plan's usage limit is not refused: each such writer
        # is tried on one finding a batch, so it rejoins when the limit lifts.
        resting = led.resting_writers(workforce)
        roster = tuple(m for m in workforce if m not in refused and m not in resting)
        probe = refused[0] if refused else None
        if refused:
            print(
                f"  their last call was refused: {', '.join(refused)}; "
                f"{probe} is tried on one finding"
            )
        if resting:
            print(
                f"  at a usage limit: {', '.join(resting)}; each is tried on one finding"
            )
    # Writers are compared within one rule, never across rules of different
    # difficulty (Codex's review of #580).
    by_rule: dict[str, list[int]] = {}
    for i, job in enumerate(jobs):
        by_rule.setdefault(job[0].rule, []).append(i)
    writers = [""] * len(jobs)
    for rule, idx in by_rule.items():
        for i, m in zip(
            idx, _g.allocate(len(idx), led.model_outcomes(rule=rule), roster)
        ):
            writers[i] = m
    if not args.model:
        tried = [probe] if probe else []
        tried += resting
        # A writer that may not answer never takes the last finding a writer
        # that answers could: found 2026-11-09, when one finding was left and
        # went to a refused Bedrock writer for seven runs in a row while the
        # plans' writers stood idle.
        spare = len(jobs) - 1 if roster else len(jobs)
        for k, writer in enumerate(tried[: max(0, spare)]):
            writers[len(jobs) - 1 - k] = writer
    elif probe and jobs:
        writers[-1] = probe
    # Not proposals: the findings no writer takes stay unattempted for a later
    # hour.
    capped = []
    for name, plan, cap in _g.plan_shares():
        over = [i for i, m in enumerate(writers) if m in plan][cap:]
        for i in over:
            writers[i] = ""
        if over:
            print(
                f"  {len(over)} finding(s) wait for a later hour: the operator's "
                f"{name} plan takes {cap} a batch"
            )
        capped += over
    idle = writers.count("") - len(capped)
    if idle:
        print(f"  {idle} finding(s) wait for a later hour: no writer answers")
    jobs, writers = (
        [j for j, m in zip(jobs, writers) if m],
        [m for m in writers if m],
    )
    month, slot, lint = _g._month(), _g._slot(), threading.Lock()
    # Each job's files are claimed before any writer is asked, all of a job's
    # or none, durably and across processes: two batches running at once (an
    # hourly one and one started by hand) never write the same file
    # (Codex's design conditions, 2026-11-02; built 2026-11-10).
    holder = f"batch:{slot}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    claimed = [
        (job, model)
        for job, model in zip(jobs, writers)
        if led.claim_files(_g.job_files(job), holder)
    ]
    if len(claimed) < len(jobs):
        print(
            f"  {len(jobs) - len(claimed)} finding(s) left alone: another batch "
            "has claimed their files"
        )
    jobs, writers = [j for j, _ in claimed], [m for _, m in claimed]
    completers = {
        m: _g.governed_completer(m, args.region) for m in dict.fromkeys(writers)
    }

    def attempt(n: int, job: tuple, model: str) -> None:
        picked = _g.job_for(job, model)
        if isinstance(picked, str):
            # Masked for the operator's plans only: what the full filter
            # would hide cannot be shown to this writer.
            led.record_proposal(
                job[0],
                **dict(job[6], model=model),
                new_text=None,
                verdict=None,
                refusal=picked,
            )
            print(f"  {job[0].rel} ({model}): refused: {picked}")
            return
        job = picked
        f, text, masked, mapping, prompt, system, common, task_id, parts = job
        common = dict(common, model=model)

        def took(pid: str) -> None:
            # A proposal with a model's answer takes the operator's task, passed
            # or refused by the checks; one for a failed call does not, so the
            # task is tried again next hour.
            if task_id:
                led.take_task(task_id, pid)

        chars_in = len(prompt) + len(system)
        # A call on the operator's plan costs nothing against the AWS ceiling;
        # it is still held and settled, so its request id is its own.
        on_aws = model not in _g.PLAN_WRITERS
        hold = led.reserve_spend(
            month=month,
            model=model,
            purpose=f"propose {f.rule} in {f.rel}"
            + (f" and {len(parts) - 1} more" if parts else ""),
            usd=_g.worst_case_usd(chars_in) if on_aws else 0.0,
            ceiling=_g.MONTHLY_AWS_USD if on_aws else float("inf"),
        )
        if hold is None:
            # Not a proposal: the finding stays unattempted for a later month.
            print(
                f"  not asked: {f.rel} would pass this month's AWS ceiling "
                f"(${_g.MONTHLY_AWS_USD:.0f}, the operator's)"
            )
            return
        started = time.monotonic()
        cloud_spend.forget_last_usage()
        try:
            raw = completers[model](prompt, system, f"gagos:{slot}:spend-{hold}")
        except (
            Exception
        ) as exc:  # the model or the gateway refused; recorded, never hidden
            led.settle_spend(
                hold,
                usd=_g.estimate_usd(chars_in, 0) if on_aws else 0.0,
                chars_in=chars_in,
                chars_out=0,
            )
            pid = led.record_proposal(
                f,
                **common,
                new_text=None,
                verdict=None,
                refusal=f"model call failed: {type(exc).__name__}: {exc}"[:600],
            )
            print(f"  {pid} {f.rel} ({model}): model call failed: {exc}")
            return
        # What the provider reported the call used, where it reported it
        # (2026-11-10); the character estimate only where it did not.
        used = cloud_spend.last_usage()
        reported = used is not None and used.get("model") == model
        led.settle_spend(
            hold,
            usd=(
                (
                    float(used["usd"])
                    if reported
                    else _g.estimate_usd(chars_in, len(raw))
                )
                if on_aws
                else 0.0
            ),
            chars_in=chars_in,
            chars_out=len(raw),
        )
        (_g.record_task_files if parts else _g.record_one_file)(
            led, root, lint, job, model=model, raw=raw, took=took, started=started
        )

    if jobs:
        print(
            f"  {len(jobs)} finding(s) to {len(set(writers))} writer(s): "
            + ", ".join(f"{m} {writers.count(m)}" for m in dict.fromkeys(writers))
        )
    # Each writer is a worker the Worker Foundry admits (the consistency plan's
    # "one engine for work", 2026-11-10): the operator's emergency stop at
    # admission, WRITERS_AT_ONCE at a time, its lifecycle on the cortex bus.
    try:
        outcomes = _g.writers_foundry().run_batch(
            f"gagos-{slot}",
            [
                WriterLeg(
                    model,
                    tuple(_g.job_files(job)),
                    functools.partial(attempt, n, job, model),
                )
                for n, (job, model) in enumerate(zip(jobs, writers), 1)
            ],
        )
    finally:
        led.release_claims(holder)
    stopped = [o for o in outcomes if isinstance(o, EmergencyStopError)]
    if stopped:
        print(
            f"  {len(stopped)} writer(s) not admitted: {stopped[0]}; their findings "
            "stay for a later hour"
        )
    failed = [o for o in outcomes if o is not None and o not in stopped]
    if failed:
        raise failed[0]
    return 0


def _example_test(texts: dict[str, str], test_rel: str) -> str | None:
    """The shortest existing test beside *test_rel*, for the writer to follow
    this codebase's conventions; only one with nothing to mask, so no other
    file's placeholders reach the answer."""
    folder = str(Path(test_rel).parent.as_posix())
    near = sorted(
        (len(text), rel)
        for rel, text in texts.items()
        if Path(rel).parent.as_posix() == folder
        and (".test." in Path(rel).name or ".spec." in Path(rel).name)
        and len(text) <= _g.MAX_EXAMPLE_CHARS
    )
    for _size, rel in near:
        try:
            masked, mapping = _g.mask_lines(texts[rel], _g.mask_redact)
        except MaskingFailed:
            continue
        if not mapping:
            return masked
    return None
