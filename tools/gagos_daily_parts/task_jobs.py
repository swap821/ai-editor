"""GAGOS's tasks as jobs for its writers, and the checks on what they return."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from aios import config
from aios.maintenance import goal_intake
from aios.maintenance.daily_work import (
    MISSING_TEST,
    OP_CREATE,
    OP_DELETE,
    MASK_TOKEN,
    TASK_RULE,
    DailyLedger,
    Finding,
    MaskingFailed,
    missed_search,
    nearest_lines,
    StaticVerdict,
    ProposalRefused,
    first_test_verdict,
    is_python,
    is_edit_answer,
    mask_aligned,
    parse_edits,
    parse_proposal,
    parse_task_edits,
    parse_task_files,
    static_verdict,
    task_files_prompt,
    task_files_system,
    task_prompt,
    task_system,
    task_verdict,
    unified_diff,
    unmask,
    where_search_stops,
)
from aios.maintenance.frontend_static import StaticCheckUnavailable
from aios.maintenance.sandbox_tests import BROKE, PASSED
from aios.maintenance.python_static import (
    FROZEN,
    TESTS,
    check_python_texts,
    fence_refusal,
    format_python_text,
    import_refusal,
    is_python_test,
)
from aios.application.workers.workshop_foundry import WorkshopFoundry
from tools import gagos_daily as _g


# --------------------------------------------------------------------- propose


def task_jobs(
    led: DailyLedger,
    root: Path,
    head: str,
    busy: set[str],
    notes: tuple[str, ...],
    facts: tuple[str, ...],
    budget: int,
) -> list[tuple]:
    """The operator's open tasks made ready, oldest first, as the same jobs the
    batch makes of lint findings (elements 8 and 9 are the task's id and, for a
    task over several files, every file's ``(rel, text, masked, mapping,
    facts)``; None for a task over one; the tenth is the job as the full
    filter shows it, see :func:`job_for`). What GAGOS cannot do is refused
    here with a reason, and no model is asked. A task one of whose files
    another unmerged GAGOS change or an earlier task of this batch holds waits,
    open, for a later hour. Every file of a task must be one GAGOS may edit,
    readable, within the bound, maskable; the files together within
    ``MAX_TASK_TOTAL_CHARS``: the writer returns every changed file whole in one
    answer (:func:`build_task_job`).

    A goal the council has (move A3, 2026-11-13: originated as a mission, or
    run as one) is withheld: its mission's worker is the writer, never a
    second one beside it. So is a goal queued for the council alone, while it
    waits for a slot of the operator's envelope."""
    jobs: list[tuple] = []
    editable: dict[bool, set[str] | Exception] = {}
    held: set[str] = set()
    # Goals through the clerk (2026-11-11): the writer reads the clerk's
    # briefing beside the operator's words. The clerk is advisory: a goal it
    # has not briefed (no model qualified yet) is worked on as before.
    intakes = led.intakes() if _g.goals_through_clerk() else {}
    with_council = _g.council_goals(led) | led.held_for_council()
    for task in led.tasks(status="open"):
        if len(jobs) >= budget:
            break
        tid = task["task_id"]
        if tid in with_council:
            continue
        made = {
            plan: _g.build_task_job(
                root,
                head,
                task,
                notes=notes,
                facts=facts,
                intakes=intakes,
                editable=editable,
                busy=busy | held,
                plan=plan,
            )
            for plan in (True, False)
        }
        kind, value = both_routes(made[True], made[False])
        if kind == "refuse":
            led.refuse_task(tid, value)
            print(f"  task {tid} refused: {value}")
        elif kind == "wait":
            print(f"  task {tid} waits: {value}")
        else:
            held.update(task["files"])
            jobs.append(value)
    return jobs


def both_routes(plan: tuple[str, Any], full: tuple[str, Any]) -> tuple[str, Any]:
    """One job of a task built for both routes (:func:`build_task_job`):
    ``("job", job)`` with the plans' build first and the full one as its tenth
    element (:func:`job_for`), the full build for every writer when only it
    could be made, or the full build's refusal or wait."""
    if full[0] == "wait":
        return full
    if plan[0] == "job":
        return "job", (*plan[1], full[1])
    if full[0] == "job":
        return "job", (*full[1], None)
    return full


def creatable(root: Path, rel: str, allowed: set[str]) -> bool:
    """Whether a task may create *rel* (2026-11-15, the operator: "624 utilize
    also as per GAGOS"): it does not exist at the base, and its folder already
    holds a file GAGOS may edit with the same suffix. A new file only ever joins
    an editable neighbour of its kind: never in the frozen core, never in a
    folder GAGOS has no file in. Under ``tests/``, only a test module
    (2026-12-08): never a ``conftest.py``, a package file or a helper, which
    run under or beside every test. Never a path behind the fence
    (2026-12-13): a new ``.env`` file, or one where a fenced file belongs."""
    from aios.domain.capabilities.envelope import forbidden

    if (root / rel).exists() or rel.startswith(FROZEN) or forbidden(rel):
        return False
    if rel.startswith(TESTS) and not is_python_test(rel):
        return False
    folder, suffix = Path(rel).parent.as_posix(), Path(rel).suffix
    return bool(suffix) and any(
        Path(other).parent.as_posix() == folder and Path(other).suffix == suffix
        for other in allowed
    )


def build_task_job(
    root: Path,
    head: str,
    task: dict,
    *,
    notes: tuple[str, ...],
    facts: tuple[str, ...],
    intakes: dict,
    editable: dict[bool, set[str] | Exception],
    busy: set[str] = frozenset(),
    plan: bool = False,
    grouped: bool = False,
) -> tuple[str, Any]:
    """One of the operator's tasks made ready as a writer's job: ``("job",
    job)``, or ``("refuse", reason)`` for what GAGOS cannot do, or ``("wait",
    reason)`` while another unmerged GAGOS change holds one of its files.
    *editable* caches which files GAGOS may edit, by kind, across calls. No
    model is asked here. *plan*: masked as the operator's plans' route filters
    GAGOS's code (identifiers shown); else under the full filter. The operator's
    own words are scrubbed with the full filter on either route. *grouped*: a
    job over one file is asked and recorded as one over several, under the
    task's id, as a colony's part is (:meth:`MissionWork.write`)."""
    tid = task["task_id"]
    files = task["files"]
    parts: list[tuple[str, str, str, dict, tuple[str, ...]]] = []
    # The files the task creates (:func:`creatable`): shown to the writer as
    # new, the job always one over several files, so record_task_files records
    # each as a creation.
    new_files: list[str] = []
    waits: str | None = None
    # Each file under a prefix of its own: a placeholder moved between
    # files is never restored as the wrong span.
    floor = 1
    for rel in files:
        python = is_python(rel)
        if python not in editable:
            # The same files its lint work may change: never the frozen core
            # nor an organ's entrypoint.
            try:
                editable[python] = set(
                    _g.editable_python_files(root)
                    if python
                    else _g.editable_frontend_files(root)
                )
            except (StaticCheckUnavailable, subprocess.CalledProcessError) as exc:
                editable[python] = exc
        allowed = editable[python]
        if isinstance(allowed, Exception):
            return "wait", f"which files GAGOS may edit is unknown: {allowed}"
        new = rel not in allowed and creatable(root, rel, allowed)
        if rel not in allowed and not new:
            return "refuse", (
                f"{rel} is not a file GAGOS may edit: it is frozen core or an "
                "organ's entrypoint, or it does not exist here and its folder holds "
                "no file of its kind GAGOS may edit"
            )
        if rel in busy:
            waits = waits or f"another GAGOS change holds {rel}"
            continue
        if new:
            text = ""
            new_files.append(rel)
        else:
            try:
                text = (root / rel).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                return "refuse", f"{rel} cannot be read as text: {exc}"
        if len(text) > _g.MAX_TASK_FILE_CHARS:
            return "refuse", (
                f"{rel} is {len(text)} characters; the bound for a file a task "
                f"changes is {_g.MAX_TASK_FILE_CHARS}"
            )
        try:
            masked, mapping = _g.mask_lines(
                text, _g.plan_mask_redact if plan else _g.mask_redact, min_width=floor
            )
        except MaskingFailed as exc:
            return "refuse", str(exc)
        if mapping:
            floor = next(iter(mapping))[:-4].count("Q") + 1
        parts.append((rel, text, masked, mapping, notes if python else facts))
    if waits:
        return "wait", waits
    if len(files) > 1:
        # Measured as sent: a placeholder can be longer than what it hides,
        # so the masked texts are what must fit one answer (a reviewer of
        # D14, 2026-11-03).
        total = max(
            sum(len(part[1]) for part in parts),
            sum(len(part[2]) for part in parts),
        )
        if total > _g.MAX_TASK_TOTAL_CHARS:
            return "refuse", (
                f"the task's {len(files)} files are {total} characters together; "
                f"the bound for a task over several files is "
                f"{_g.MAX_TASK_TOTAL_CHARS} (what one writer's prompt may carry)"
            )
    rel, text, masked, mapping, known = parts[0]
    # His words are scrubbed like his direction notes before any model
    # reads them.
    said = _g.egress_redact(task["text"])
    briefing = _g.egress_redact(goal_intake.writer_briefing(intakes.get(tid)))
    grouped = grouped or bool(new_files)
    if len(files) == 1 and not grouped:
        prompt = task_prompt(
            rel, said, masked, masked=bool(mapping), facts=known, briefing=briefing
        )
        system = task_system(rel)
    else:
        prompt = task_files_prompt(
            said,
            [(p[0], p[2]) for p in parts],
            masked=any(p[3] for p in parts),
            # Facts that fit every file: a mix of kinds gets the frontend's,
            # which hold the operator's notes too.
            facts=notes if all(is_python(p[0]) for p in parts) else facts,
            briefing=briefing,
            new=new_files,
        )
        system = task_files_system(files)
    altered = (_g.plan_would_be_altered if plan else _g.would_be_altered)(
        prompt, system
    )
    if altered:
        return "refuse", altered
    common = dict(base_text=text, base_commit=head, facts=known)
    return "job", (
        Finding(rel, TASK_RULE, ()),
        text,
        masked,
        mapping,
        prompt,
        system,
        common,
        tid,
        parts if len(files) > 1 or grouped else None,
    )


def reusable_masks(parts: list) -> dict[str, str]:
    """The placeholders a file the task creates may use besides its own (it has
    none): each of the task's other files' placeholders, by what it finally
    hides, save one hiding a secret (2026-12-14, the operator's yes).

    gt-0e4f06ef1c moved a function out of a component into a new file beside
    it, and the new file had to import what the component imports. The module
    path was behind the component's placeholder, which belongs to that file
    alone, so the writer could write no import and made no edit. Restored here,
    on the laptop, nothing more leaves it: the writer was shown the same
    placeholder in the component. A secret is never copied into a new file: its
    placeholder stays and the answer is refused (record_task_files). In a
    colony, a part's writer has only its part's files: the files the
    decomposer put beside the new one."""
    from aios.runtime.secret_policy import SecretPolicy

    policy = SecretPolicy()
    shared: dict[str, str] = {}
    for part in parts:
        mapping = part[3]
        for token in mapping:
            hidden = unmask(token, mapping, masked=token)
            if not policy.inspect_text(hidden).detected:
                shared[token] = hidden
    return shared


def reuse_masks(text: str, shared: dict[str, str]) -> str:
    """*text* with each placeholder in *shared* restored; any other left as is."""
    return MASK_TOKEN.sub(lambda m: shared.get(m.group(0), m.group(0)), text)


def record_task_files(
    led: DailyLedger,
    root: Path,
    lint: threading.Lock,
    job: tuple,
    *,
    model: str,
    raw: str,
    took,
    started: float,
) -> None:
    """A writer's answer to a task over several files, read, checked and
    recorded: one proposal per CHANGED file, each grouped under the task's id,
    and the task taken by the first. All or nothing: when any file's change is
    refused, every file of the group is, saying which and why. An answer that
    cannot be read, or changes nothing, is one refused proposal on the task's
    first file, as for a task over one."""
    f, _text, _masked, _mapping, _prompt, _system, common, task_id, parts = job
    head = common["base_commit"]
    whole = dict(common, model=model)

    def refused(why: str) -> None:
        pid = led.record_proposal(f, **whole, new_text=None, verdict=None, refusal=why)
        took(pid)
        print(f"  {pid} {f.rel} ({model}): refused: {why}")

    try:
        why = _g.no_edit_refusal(raw)
        if why:
            raise ProposalRefused(why)
        answered = (
            parse_task_edits(raw, [p[2] for p in parts])
            if is_edit_answer(raw)
            # A file the task creates ends with a newline, as a first test does.
            else parse_task_files(raw, [p[1] or "\n" for p in parts])
        )
        changed: dict[int, str] = {}
        shared = reusable_masks(parts)
        for i, new in sorted(answered.items()):
            rel, text, masked, mapping, _facts = parts[i]
            # Each file's own placeholders may repeat, as in a task over one
            # file (record_one_file); another file's are refused just below.
            new_text = unmask(new, mapping, masked=masked, repeat=True)
            if not text and not (root / rel).exists():
                # A file the task creates may also use its other files'
                # placeholders (reusable_masks); a secret's stays, refused below.
                new_text = reuse_masks(new_text, shared)
            # A placeholder of another file's mask stays in the text, unrestored:
            # the writer moved it, and it would be written into the file.
            strange = set(MASK_TOKEN.findall(new_text)) - set(MASK_TOKEN.findall(text))
            if strange:
                raise ProposalRefused(
                    f"the answer puts a placeholder of another file into {rel}: "
                    f"{sorted(strange)[0]}"
                )
            if new_text != text:
                changed[i] = new_text
    except ProposalRefused as exc:
        refused(str(exc))
        return
    if not changed:
        refused(
            "the writer returned every file unchanged: the task may need more than "
            "these files"
        )
        return
    # Each changed file once more through the static checks, both texts, each
    # also with inline configuration off (see task_verdict).
    verdicts: dict[int, StaticVerdict | None] = {}
    why: dict[int, str] = {}
    for i, new_text in changed.items():
        rel, text, _masked, _mapping, _facts = parts[i]
        try:
            if is_python(rel):
                # The layout the required format gate accepts (2026-11-04).
                new_text = changed[i] = format_python_text(root, rel, new_text)
            check = check_python_texts if is_python(rel) else _g.check_texts
            with lint:
                before = check(root, {rel: text}, inline_off=True)[rel]
                after = check(root, {rel: new_text}, inline_off=True)[rel]
        except StaticCheckUnavailable as exc:
            verdicts[i], why[i] = None, f"static checks unavailable: {exc}"
            continue
        verdict = task_verdict(rel, text, new_text, before, after)
        if verdict.passed and is_python(rel):
            # Ruff sees one file; what other modules take from it is checked
            # here; and a test's new text may not name what judges GAGOS.
            taken = import_refusal(root, rel, text, new_text) or fence_refusal(
                root, rel, new_text
            )
            if taken:
                verdict = StaticVerdict(False, taken, verdict.changed_lines)
        verdicts[i] = verdict
        if not verdict.passed:
            why[i] = verdict.reason
    first = min(why) if why else None
    ids = []
    for i, new_text in changed.items():
        rel, text, _masked, _mapping, known = parts[i]
        own = dict(
            base_text=text,
            base_commit=head,
            model=model,
            facts=known,
            group_id=task_id,
        )
        refusal = None
        if first is not None and i != first:
            refusal = (
                f"{parts[first][0]} was refused ({why[first]}); a task over several "
                "files is all or nothing"
            )
        elif first == i and verdicts[i] is None:
            refusal = why[i]
        ids.append(
            led.record_proposal(
                Finding(rel, TASK_RULE, ()),
                **own,
                new_text=new_text,
                verdict=verdicts[i],
                refusal=refusal,
                # A file the task creates (build_task_job's new files).
                op=OP_CREATE if not text and not (root / rel).exists() else None,
            )
        )
    took(ids[0])
    state = (
        "PASSED static checks"
        if first is None
        else f"REFUSED: {parts[first][0]}: {why[first]}"
    )
    lines = sum((v.changed_lines if v else 0) for v in verdicts.values())
    print(
        f"  {ids[0]} {TASK_RULE} in {len(changed)} file(s) from {f.rel} ({model}): "
        f"{state} ({lines} lines, {time.monotonic() - started:.0f}s)"
    )


def record_one_file(
    led: DailyLedger,
    root: Path,
    lint: threading.Lock,
    job: tuple,
    *,
    model: str,
    raw: str,
    took,
    started: float,
) -> None:
    """A writer's answer to a job over one file (a lint finding, a first test,
    or a task over one file), read, checked and recorded as one proposal: the
    proposal is *took* when the model answered, passed or refused. The batch
    and a council mission's writer (move A3) record answers the same way."""
    f, text, masked, mapping, _prompt, _system, common, task_id, _parts = job
    common = dict(common, model=model)
    try:
        # A new test takes its module's line endings, and ends with one.
        shape = text if f.rule != MISSING_TEST else ("\r\n" if "\r\n" in text else "\n")
        why = _g.no_edit_refusal(raw) if f.rule == TASK_RULE else None
        if why:
            raise ProposalRefused(why)
        answer = (
            parse_edits(raw, original=masked)
            if f.rule == TASK_RULE and is_edit_answer(raw)
            else parse_proposal(raw, original=shape)
        )
        # A first test and a task may repeat a placeholder the file holds: a
        # test calls the module's functions again, and a hidden name is hidden
        # at every call (2026-11-14: the council's goal gt-15f3457c24 asked for
        # five more calls of a name the secret scanner hides, and every
        # correct answer was refused). A lint fix still may not.
        new_text = unmask(
            answer, mapping, masked=masked, repeat=f.rule in (MISSING_TEST, TASK_RULE)
        )
    except ProposalRefused as exc:
        pid = led.record_proposal(
            f, **common, new_text=None, verdict=None, refusal=str(exc)
        )
        took(pid)
        print(f"  {pid} {f.rel} ({model}): refused: {exc}")
        return
    try:
        if is_python(f.rel):
            # The layout the required format gate accepts (2026-11-04).
            new_text = format_python_text(root, f.rel, new_text)
        # Both texts once more, each also with inline configuration off,
        # so what disable comments hide can be compared (static_verdict).
        check = check_python_texts if is_python(f.rel) else _g.check_texts
        with lint:
            if f.rule == MISSING_TEST:
                before = None
            else:
                before = check(root, {f.rel: text}, inline_off=True)[f.rel]
            after = check(root, {f.rel: new_text}, inline_off=True)[f.rel]
    except StaticCheckUnavailable as exc:
        pid = led.record_proposal(
            f,
            **common,
            new_text=new_text,
            verdict=None,
            refusal=f"static checks unavailable: {exc}",
        )
        took(pid)
        print(f"  {pid} {f.rel} ({model}): {exc}")
        return
    if task_id:
        verdict = task_verdict(f.rel, text, new_text, before, after)
    elif before is None:
        verdict = first_test_verdict(f, new_text, after)
    else:
        verdict = static_verdict(f, text, new_text, before, after)
    if verdict.passed and is_python(f.rel):
        # Ruff sees one file; what other modules take from it is checked
        # here; and a test's new text may not name what judges GAGOS.
        taken = import_refusal(root, f.rel, text, new_text) or fence_refusal(
            root, f.rel, new_text
        )
        if taken:
            verdict = StaticVerdict(False, taken, verdict.changed_lines)
    pid = led.record_proposal(f, **common, new_text=new_text, verdict=verdict)
    took(pid)
    state = "PASSED static checks" if verdict.passed else f"REFUSED: {verdict.reason}"
    print(
        f"  {pid} {f.rule} in {f.rel} ({model}): {state} "
        f"({verdict.changed_lines} lines, {time.monotonic() - started:.0f}s)"
    )


def job_for(job: tuple, model: str) -> tuple | str:
    """The job as *model*'s route may be shown it. A job is built for the
    operator's plans (identifiers shown) and for every other route (the full
    filter); its tenth element is the other build: the full one, a refusal
    when the full filter could not show it, or None when both are the same.
    Returns the nine-element job, or why this writer may not take it."""
    primary, other = tuple(job[:9]), job[9] if len(job) > 9 else None
    if model in _g.PLAN_WRITERS or other is None:
        return primary
    return other


def job_files(job: tuple) -> list[str]:
    """The files one batch job writes: a task's several, or its finding's one."""
    parts = job[8]
    return [part[0] for part in parts] if parts else [job[0].rel]


def cortex_bus():
    """The cortex bus's outbox the backend reads, or None when the bus is off:
    where the hour's writers and the council's missions it runs post their
    events, so the face's portrait sees GAGOS's work (2026-11-13: the missions
    ran with no bus, and the portrait could not count one)."""
    from aios.runtime.cortex_bus import CortexBus

    return CortexBus() if config.CORTEX_BUS else None


def writers_foundry() -> WorkshopFoundry:
    """The Worker Foundry the batch's writers are admitted by: under the
    operator's durable emergency stop (the one the gateway already obeys) and on
    the cortex bus's outbox, which the backend reads."""
    from aios.api.deps import get_emergency_stop

    return WorkshopFoundry(
        emergency_stop=get_emergency_stop(),
        bus=_g.cortex_bus(),
        writers_at_once=writers_at_once(),
    )


def writers_at_once(free_mb: float | None = None) -> int:
    """How many writers run at once now: :data:`WRITERS_AT_ONCE`, fewer when
    the laptop has less free memory than they and :data:`SPARE_MB` need, and
    never fewer than one (2026-11-11)."""
    if free_mb is None:
        try:
            import psutil

            free_mb = psutil.virtual_memory().available / 2**20
        except Exception:  # unknown: the configured bound stands
            return _g.WRITERS_AT_ONCE
    room = int((free_mb - _g.SPARE_MB) // _g.WRITER_MB)
    return max(1, min(_g.WRITERS_AT_ONCE, room))


# --------------------------------------------------------------------- parking


def park_verified(work: Any, why: str) -> bool:
    """A mission's change the sandbox passed, kept when a reviewer could not
    answer (2026-12-13, 5b of the plan). Its goal comes back (the hour gives
    back a goal no verdict judged), and :func:`take_parked` gives its next run
    this change instead of a new writer's. Kept only when the change under
    review is the one the sandbox passed; True when kept."""
    from aios.maintenance.sandbox_tests import PASSED

    verified = getattr(work, "_verified", None)
    rows = work._rows()
    if not rows or verified is None or verified[1].outcome != PASSED:
        return False
    if dict(verified[0]) != {r["rel"]: r["new_text"] for r in rows}:
        return False
    task_id = work.task["task_id"]
    # A goal is given back once, or each time a usage limit failed it (a limit
    # lifts by itself): one that will not run again keeps nothing.
    from aios.core.model_availability import is_usage_limit_error

    if task_id in work.led.returned_goals() and not is_usage_limit_error(why):
        return False
    work.led.park_change(
        task_id,
        [r["proposal_id"] for r in rows],
        base_commit=work.head,
        reason=str(why)[:400],
    )
    print(
        f"    {task_id}: its change passed the sandbox and is kept for the goal's "
        f"next run, since a reviewer could not answer ({str(why)[:160]})"
    )
    return True


def _still_fresh(root: Path, p: dict) -> bool:
    """Whether a parked proposal still applies on *root* as it stands: a new
    file still absent, an edited or deleted file the same text the change was
    written against (read as the writer read it). Only a task's proposal is
    parked; anything else is written anew."""
    from aios.maintenance.daily_work import digest

    if p["rule"] != TASK_RULE:
        return False
    path = root / p["rel"]
    if p.get("op") == OP_CREATE:
        return not path.exists()
    try:
        return digest(path.read_bytes().decode("utf-8")) == p["base_digest"]
    except (OSError, UnicodeDecodeError):
        return False


def _checked_again(work: Any, rows: list[dict]) -> str | None:
    """Why a parked change fails, on this run's tree, the checks a writer's
    text meets when it is written; None when it passes them. Its files are as
    it found them (:func:`_still_fresh`), but the rules may have moved while it
    waited: which files GAGOS may change, what judges it, what other modules
    take from a file, the linters' settings (2026-12-13, the chief architect's
    review)."""
    why = work._agent_refusal([r["rel"] for r in rows])
    if why:
        return why
    root = work.root
    for r in rows:
        if r.get("op") == OP_DELETE:
            continue
        rel, text, new_text = r["rel"], r["base_text"] or "", r["new_text"] or ""
        check = check_python_texts if is_python(rel) else _g.check_texts
        try:
            before = check(root, {rel: text}, inline_off=True)[rel]
            after = check(root, {rel: new_text}, inline_off=True)[rel]
        except StaticCheckUnavailable as exc:
            return f"static checks unavailable: {exc}"
        verdict = task_verdict(rel, text, new_text, before, after)
        if verdict.passed and is_python(rel):
            verdict_why = (
                import_refusal(root, rel, text, new_text)
                if (root / rel).is_file()
                else None
            ) or fence_refusal(root, rel, new_text)
            if verdict_why:
                return f"{rel}: {verdict_why}"
        if not verdict.passed:
            return f"{rel}: {verdict.reason}"
    return None


def take_parked(work: Any) -> dict[str, str] | None:
    """The goal's parked change for this run (:func:`park_verified`), proposed
    again on this run's base, or None: nothing parked, or its files changed
    since, or it fails the checks a writer's text meets
    (:func:`_checked_again`), when a writer writes anew. Taken once: parked
    again only if a reviewer cannot answer again. Its parking ends in the
    transaction that proposes it again, so a run stopped between the two
    leaves it parked."""
    task_id = work.task["task_id"]
    parked = work.led.parked_change(task_id)
    if parked is None:
        return None
    by_id = {p["proposal_id"]: p for p in work.led.proposals()}
    rows = [by_id[pid] for pid in parked["proposal_ids"] if pid in by_id]
    if len(rows) != len(parked["proposal_ids"]) or not all(
        _still_fresh(work.root, r) for r in rows
    ):
        work.led.unpark(task_id)
        print(f"    {task_id}: its parked change is set aside, its files changed since")
        return None
    try:
        why = _g._checked_again(work, rows)
    except Exception as exc:  # noqa: BLE001 -- a change that cannot be checked is not taken
        why = f"its checks could not run: {type(exc).__name__}: {exc}"
    if why:
        work.led.unpark(task_id)
        print(
            f"    {task_id}: its parked change is set aside; the checks a writer's "
            f"text meets refuse it now: {why[:200]}"
        )
        return None
    try:
        new_ids = work.led.repropose(
            parked["proposal_ids"], base_commit=work.head, unpark=task_id
        )
    except Exception:
        # Not a stopped run: an error. Taken once, so it never comes back.
        work.led.unpark(task_id)
        raise
    for pid in new_ids:
        work.proposal_ids.append(pid)
        work.led.take_task(task_id, pid)
    work.wrote_with = rows[0]["model"]
    print(
        f"    {task_id}: the change the sandbox passed on {parked['parked_at'][:16]} "
        "is judged again, unchanged; no writer is asked"
    )
    return work._edits()


#: How many more times a mission's writer is asked when its answer's edit
#: quotes text its file does not have (2026-12-14, the operator's yes).
SEARCH_RETRIES = 1


def search_miss(text: str, search: str) -> str:
    """Why an edit whose SEARCH is not in *text* does not apply, in the words
    :func:`apply_edits` refuses it with."""
    first = search.strip().splitlines()[0][:80] if search.strip() else ""
    return (
        "an edit's SEARCH is not in the file"
        + (f" (it begins {first!r})" if first else "")
        + where_search_stops(text, search)
    )


def search_retry_note(text: str, search: str) -> str:
    """What the writer is told when it is asked again: why its answer would
    not apply, and the lines of the file (as it was shown them, masked)
    nearest the text it quoted."""
    near = nearest_lines(text, search)
    return (
        f"\n\nYour last answer could not be applied: {search_miss(text, search)}. "
        "A SEARCH must copy lines of the file exactly as they are shown above, "
        "indentation and placeholders included."
        + (
            f" The file's lines nearest what you quoted are:\n\n{near}\n\n"
            if near
            else " "
        )
        + "Answer again, whole, in the same form."
    )


def ask_writer(
    work: Any, contract, job: tuple, who: str = "the writer", lint=None
) -> None:
    """A mission's writer asked for *job*, and its answer recorded. When an
    edit of the answer quotes text its file does not have, the writer is
    asked once more (:data:`SEARCH_RETRIES`), told why and shown the file's
    nearest lines, and only that answer is recorded (2026-12-14, the
    operator's yes: four missions failed on a first answer so, three on
    12-13, and gt-e7d37492c9's colony part again that day). Checked before
    recording, so a colony's parts, recorded side by side in one group, are
    each asked again on their own. The check itself stays exact: the answer
    recorded is read as any is."""
    raw, started = work._ask(contract, job[4], job[5], who)
    originals = [p[2] for p in job[8]] if job[8] else [job[2]]
    for _ in range(SEARCH_RETRIES):
        missed = (
            missed_search(raw, originals, labelled=bool(job[8]))
            if is_edit_answer(raw)
            else None
        )
        if missed is None:
            break
        print(f"    {who}: {search_miss(*missed)[:200]}; asked again")
        raw, started = work._ask(
            contract, job[4] + search_retry_note(*missed), job[5], f"{who}, again"
        )
    work._record(job, raw, started, lint or threading.Lock())


def second_note(work: Any, job: tuple, why: str) -> str:
    """What a mission's writer is told when its goal is written once more: the change
    that did not hold, under the masks *job* shows its files in, *why* it did not, and
    what the tests it broke say."""
    wrote = {r["rel"]: r["new_text"] for r in work._rows()}
    parts = job[8] or [(job[0].rel, *job[1:4])]
    change = "\n".join(
        unified_diff(
            Path(rel).name, masked, mask_aligned(wrote[rel], text, masked, mapping)
        )
        for rel, text, masked, mapping, *_ in parts
        if wrote.get(rel) is not None
    )
    plan = work.model in _g.PLAN_WRITERS
    altered = _g.plan_would_be_altered if plan else _g.would_be_altered
    if change and altered(change, ""):
        change = "(it holds something that may not be shown here)\n"
    # A test's name and words are GAGOS's own code: shown as its files are.
    shown = _g.plan_egress_redact if plan else _g.egress_redact
    said = shown(work._verified[1].said) if work._verified else ""
    return (
        "\n\nThis goal was tried once already"
        + (f", with this change:\n\n{change}\n" if change else ". ")
        + f"It did not hold: {shown(why)}\n\n"
        + (f"What the failing tests say:\n\n{said}\n\n" if said else "")
        + "Answer the whole goal again, in the same form, against the files as they "
        "are shown above, not against that change. Keep what was right in it and "
        "repair what was wrong."
    )


def second_try(work: Any, contract, why: str) -> dict[str, str] | None:
    """A mission's goal written once more after a change that did not hold: its tests
    fail, a reviewer says no, or a check refuses the answer. One writer is asked for
    all of it, shown the change and *why*; the first change is set aside. None when
    asking again would not help: nothing was written, its writer said why it made no
    edit, or its tests could not run.

    2026-12-27: 8 of December's 34 missions and 15 small goals ended at a failing
    test or a reviewer's no. On 12 of those 15 files a later goal succeeded, written
    by Claude after it had read why the first failed. A job of the operator's waits
    for nobody to do that."""
    from aios.runtime.gagos_writer import WriterRefused

    if work._verified is not None:
        repairable = all(v.outcome in (BROKE, PASSED) for v in work._verified[1].each)
    else:
        noes = [r["refusal"] for r in work._rows() if r["status"] == "refused"]
        repairable = bool(noes) and not noes[0].startswith(_g.NO_EDIT)
    if not repairable:
        return None
    try:
        several = len(work.task["files"]) > 1
        job = work._job(work.task, work._context(contract), grouped=several)
    except WriterRefused:
        return None  # one writer cannot be shown all of it: the first reason stands
    note = second_note(work, job, why)
    print(f"    once more, told why: {why[:200]}")
    # The split did not hold: its trail says so, and the one writer's change is not its.
    _g.colony_trail(
        work.led, work.task["task_id"], contract.mission_id, work, completed=False
    )
    work.colony = None
    work.set_aside(why)
    work.wrote_with = work.model
    ask_writer(
        work, contract, (*job[:4], job[4] + note, *job[5:]), "the writer, told why"
    )
    return work._edits()
