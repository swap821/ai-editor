"""The hour's goals: credits, the clerk's goals, the missions' keys and skills."""

from __future__ import annotations

import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from aios import config
from aios.maintenance import goal_intake
from aios.maintenance.daily_work import NO_MODEL, DailyLedger
from aios.maintenance.sandbox_tests import BROKE_PREFIX, NEW_TESTS_FAIL_PREFIX
from tools.gagos_daily_parts.writers import CLAUDE_WRITERS, CODEX_WRITERS
from tools import gagos_daily as _g


# --------------------------------------------------------------------- report


def _fence(text: str, lang: str = "") -> str:
    return f"```{lang}\n{text.rstrip()}\n```"


def credits(led: DailyLedger, ids: list[str]) -> list[str]:
    """Who did the work in these proposals, by name: the frontier models that
    wrote and judged it, and GAGOS's clerk where it summarised."""
    writers: Counter = Counter()
    judges: dict[str, set] = {r: set() for r in _g.REVIEW_ORDER}
    clerks: set = set()
    for pid in ids:
        [p] = [x for x in led.proposals() if x["proposal_id"] == pid]
        writers[_g.model_name(p["model"])] += 1
        for r, review in led.reviews(pid).items():
            judges[r].add(_g.model_name(review["model"]))
        job = led.clerk_job(pid)
        if job and job["status"] == "completed":
            clerks.add(job["model"])
    lines = ["**Credits**"]
    lines += [f"- written by {name} ({n} change(s))" for name, n in writers.items()]
    lines += [
        f"- reviewed by {_g.REVIEWER_LABELS[r]}: {', '.join(sorted(judges[r]))}"
        for r in _g.REVIEW_ORDER
        if judges[r]
    ]
    if clerks:
        lines.append(
            f"- disagreements summarised by GAGOS's clerk: {', '.join(sorted(clerks))}"
        )
    lines.append("- orchestrated, checked and delivered by GAGOS")
    return lines


#: Where a proposal can be lost, in the order the work meets them.
LOSSES = (
    "not sent (privacy filter or size)",
    "the model call failed",
    "the answer's form",
    "the static checks",
    "the sandbox tests",
    "the reviewer",
)


def lost_at(p: dict) -> str | None:
    """Where *p* was lost, one of :data:`LOSSES`, or None while it lives."""
    if p["status"] == "rejected":
        return "the reviewer"
    if p["status"] != "refused":
        return None
    why = p["refusal"] or ""
    if why.startswith((BROKE_PREFIX, NEW_TESTS_FAIL_PREFIX)):
        return "the sandbox tests"
    if why.startswith("model call failed"):
        return "the model call failed"
    if p["model"] == NO_MODEL or "cannot be shown to a reviewer" in why:
        return "not sent (privacy filter or size)"
    if any(
        k in why
        for k in ("fenced code block", "file is empty", "placeholder", "duplicates")
    ):
        return "the answer's form"
    return "the static checks"


def efficiency(every: list[dict], spent: float) -> list[str]:
    """What GAGOS's work costs per change that survives review, and where the
    rest is lost: the numbers its efficiency is judged by (the operator,
    2026-11-02: "cross-system efficiency"). Descriptive, from the ledger."""
    kept = [
        p
        for p in every
        if p["status"] in ("accepted", "committed", "delivered", "stale", "failed")
    ]
    lost = Counter(lost_at(p) for p in every)
    per = f"${spent / len(kept):.3f}" if kept else "none yet"
    return [
        "**Efficiency** (this month's estimated spend; every proposal in the ledger):",
        f"- accepted by review: {len(kept)} of {len(every)} proposals; "
        f"cost per accepted change: {per}",
        "- lost at: "
        + "; ".join(f"{where} {lost[where]}" for where in LOSSES)
        + f"; awaiting review {lost[None] - len(kept)}",
        "",
    ]


#: Goals the clerk takes in, at most, in one hour (each is three local jobs).
GOALS_PER_HOUR = 3


def goals_through_clerk() -> bool:
    """Whether open tasks go to the clerk first (the one-system plan, phase 1):
    on unless ``AIOS_GAGOS_GOALS_THROUGH_CLERK=0``."""
    return os.environ.get("AIOS_GAGOS_GOALS_THROUGH_CLERK", "1").strip() != "0"


def goals_hour(led: DailyLedger, root: Path, *, service=None) -> None:
    """The clerk's part of the hour: up to GOALS_PER_HOUR open tasks not yet
    briefed go through the clerk's context check, triage and briefing
    (aios.maintenance.goal_intake). Each job is recorded in the clerk's own
    provenance by its service; the outcome is recorded here. A clerk that
    cannot answer leaves the goal waiting, saying why."""
    if not _g.goals_through_clerk():
        return
    todo = goal_intake.pending(led.tasks(status="open"), led.intakes())[:GOALS_PER_HOUR]
    if not todo:
        return
    if service is None:
        from aios.operations.clerk_admin import default_service

        service = default_service()
    for task in todo:
        try:
            outcome = goal_intake.intake(
                task, service, project_root=str(root), redact=goal_intake.clerk_redact
            )
        except Exception as exc:  # said, never hidden; the goal waits
            outcome = {
                "state": goal_intake.AWAITING_CLERK,
                "clerk": {},
                "reason": f"the clerk could not be asked: {type(exc).__name__}: {exc}"[
                    :400
                ],
                "mission_request": None,
            }
        led.record_intake(task["task_id"], outcome)
        print(
            f"  goal {task['task_id']}: {outcome['state']}"
            + (f" -- {outcome['reason']}" if outcome.get("reason") else "")
        )


#: Goals originated as council missions per hour: each convenes the council
#: (its King and Planner on the local model).
MISSIONS_PER_HOUR = 2
#: Origination outcomes that spent an envelope slot: never tried again.
SLOT_SPENT = ("awaiting_approval", "warned", "blocked", "failed")
#: What became of a mission GAGOS ran (move A3): its worker's change was
#: promoted, the run failed, or the envelope no longer approved it.
RUN_STATES = ("completed", "run_failed", "run_refused")
#: A run that judged nothing: its sandbox could not run (2026-11-15) or a model
#: it needed could not be reached (2026-11-24). The goal goes back to open,
#: once, for a later slot. Its slot stays spent: a consumed envelope slot is
#: never granted again.
RETURNED = "run_unavailable"


def council_goals(led: DailyLedger) -> set[str]:
    """The goals the council has: originated as missions (a slot spent) or run
    as one, or given back to wait for a later slot. The workshop's writers
    leave them to the mission's worker."""
    return {
        tid
        for tid, o in led.originations().items()
        if o.get("state") in (*SLOT_SPENT, *RUN_STATES, RETURNED)
    }


#: GAGOS's own coding rests until the operator's 30 days begin, 8 January where
#: he lives (his yes, 2026-12-24): until then the whole budget builds what he
#: will use. The hour goes on understanding and reporting, and asks no writer and
#: no reviewer. It wakes by itself.
#: Here, behind the fence, because GAGOS does not decide when it wakes.
CODING_RESTS_UNTIL = datetime(2027, 1, 7, 18, 30, tzinfo=timezone.utc)


def coding_rests(now: datetime | None = None) -> bool:
    """Whether the hour's coding steps rest at *now*."""
    return (now or datetime.now(timezone.utc)) < _g.CODING_RESTS_UNTIL


#: How long a goal GAGOS set itself waits for the operator's word once its
#: clerk escalated it (2026-12-13, his yes to "a rule so escalated goals stop
#: piling up"). The self-critic's goals of 2026-12-10 had waited three days,
#: said every hour, with no end. A goal he or Claude wrote waits for him.
ESCALATED_WAIT_DAYS = 7


def own_goal(task: dict) -> bool:
    """A goal GAGOS set itself: its self-critic's or its self-model's, by the
    ``said_by`` each of them writes (aios.operations.self_critic.SAID_BY,
    aios.operations.self_goals.SAID_BY)."""
    from aios.operations import self_critic, self_goals

    return str(task.get("said_by") or "").startswith(
        (self_critic.SAID_BY, self_goals.SAID_BY)
    )


def escalated_until(task: dict) -> datetime | None:
    """When an escalated goal of GAGOS's own is dropped without the operator's
    word: ESCALATED_WAIT_DAYS after it was set, or after GAGOS's rest ended when
    it was set before that: a goal cannot run while the coding rests. None for a
    goal that is not GAGOS's own, or whose time cannot be read: it waits for him."""
    if not own_goal(task):
        return None
    try:
        since = datetime.fromisoformat(str(task.get("created_at")))
    except ValueError:
        return None
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    return max(since, _g.CODING_RESTS_UNTIL) + timedelta(days=ESCALATED_WAIT_DAYS)


def drop_unlet(led: DailyLedger, *, now: datetime | None = None) -> list[str]:
    """Each escalated goal of GAGOS's own that the operator did not let run
    within ESCALATED_WAIT_DAYS is dropped, and the hour says so. Its author may
    set it again if its evidence still holds; nothing he wrote is dropped."""
    now = now or datetime.now(timezone.utc)
    dropped = []
    for t in led.escalated_waiting():
        until = escalated_until(t)
        if until is None or now < until:
            continue
        tid = t["task_id"]
        why = "its council warned of it" if t["warning"] else "its clerk escalated it"
        reason = (
            f"dropped by GAGOS on {now:%Y-%m-%d}: {why} and the "
            f"operator did not let it run within {ESCALATED_WAIT_DAYS} days"
        )
        if led.drop_task(tid, reason):
            dropped.append(tid)
            print(
                f"  goal {tid} is dropped: {why} "
                f"({t['severity']}, {t['area']}) and the operator did not let it "
                f"run within {ESCALATED_WAIT_DAYS} days; its author may set it "
                "again if it still holds"
            )
    return dropped


#: Origination states of a goal that the hour never starts again: its
#: origination or its run ended (:data:`SLOT_SPENT` and :data:`RUN_STATES`
#: less the one still waiting and the one that delivered).
ENDED = ("blocked", "failed", "run_failed", "run_refused")


def never_to_run(led: DailyLedger) -> list[tuple[str, str, str]]:
    """Each goal still open that the hour will never start again, as
    ``(task_id, state, reason)``: its mission ended without delivering and it
    was not given back. The council leaves it ended and the writers leave it
    to the council, so nothing takes it. Said each hour, so it is seen: on
    2026-12-13 gt-d58d8e4bd0 had waited five days unsaid."""
    open_now = {t["task_id"] for t in led.tasks(status="open")}
    return [
        (tid, str(o.get("state")), str(o.get("reason") or "no reason was recorded"))
        for tid, o in led.originations().items()
        if tid in open_now and o.get("state") in ENDED
    ]


def missions_hour(
    led: DailyLedger,
    root: Path,
    *,
    envelope=None,
    originate=None,
    only: str | None = None,
) -> None:
    """The council's part of the hour (move A2b, 2026-11-12): up to
    MISSIONS_PER_HOUR goals the clerk briefed are originated as council
    missions inside the operator's daily envelope
    (aios.operations.council_origination). Without a live envelope nothing is
    asked, and the hour says why. Nothing here approves or runs a mission. With
    *only*, that one goal and nothing else: a job of the operator's
    (:mod:`tools.gagos_daily_parts.job`)."""
    if not _g.goals_through_clerk():
        return
    _g.give_back_stranded(led)
    # A goal no one will take again is said, each hour (2026-12-13).
    for tid, state, reason in _g.never_to_run(led) if only is None else ():
        print(
            f"  goal {tid} will not run again: its mission ended {state} "
            f"({reason[:160]}); `task cancel {tid}` withdraws it"
        )
    from aios.operations import council_origination

    if envelope is None:
        envelope = _g._envelope_authority()
    intakes, done = led.intakes(), led.originations()
    # The operator's word rides with the clerk's intake: an escalated goal is
    # admitted only with it (council_origination.admitted, 2026-12-08).
    lets = led.operator_lets()
    taken_in = {
        tid: {**intake, "operator_let": lets.get(tid)}
        for tid, intake in intakes.items()
    }
    # An escalated goal waiting for his word is said each hour: it was taken
    # by no one and seen by no one before (2026-12-08: the self-critic's two).
    # One of GAGOS's own waits ESCALATED_WAIT_DAYS, then is dropped (12-13).
    if only is None:
        drop_unlet(led)
    for t in led.escalated_waiting() if only is None else ():
        until = escalated_until(t)
        print(
            f"  goal {t['task_id']} waits for the operator's word: "
            + (
                f"its council warns ({t['warning'][:160]}); "
                if t["warning"]
                else f"the clerk escalated it ({t['severity']}, {t['area']}); "
            )
            + f"`task let {t['task_id']}` lets it run as a mission, "
            f"`task cancel {t['task_id']}` drops it"
            + (f"; without his word it is dropped on {until:%Y-%m-%d}" if until else "")
        )
    # Only a goal still open: a taken one already has the workshop's writer's
    # proposal, delivered or refused (TASK_STATUSES has no "delivered"), and a
    # mission for it would spend a slot of the operator's envelope on finished
    # work. Found before the first envelope was signed (2026-11-13): every
    # briefed goal in his ledger was taken, PERF-04 and UX-05 delivered.
    # While a required reviewer cannot answer, a goal whose verified change
    # waits parked for that review is not asked again: each hour of the outage
    # it would spend a slot to be parked once more (2026-12-14).
    resting = _g.reviewers_resting(led)
    todo = [
        t
        for t in led.tasks(status="open")
        if only in (None, t["task_id"])
        and council_origination.admitted(taken_in.get(t["task_id"]))
        and done.get(t["task_id"], {}).get("state") not in (*SLOT_SPENT, *RUN_STATES)
        and not (resting and led.parked_change(t["task_id"]))
    ]
    # The goals queued for the council alone first, each group oldest first:
    # the writers would take any other goal, the council's would wait a day.
    # A goal the envelope refused is asked again, but after every goal not
    # refused (2026-12-14): two red-team probes it refuses every hour, the
    # oldest open goals, took both places from 00:50 to 07:50 and three
    # runnable goals never had a mission.
    theirs = led.held_for_council()
    todo = sorted(
        todo,
        key=lambda t: (
            done.get(t["task_id"], {}).get("state") == "refused",
            t["task_id"] not in theirs,
        ),
    )[:MISSIONS_PER_HOUR]
    if not todo:
        return
    status = envelope.status()
    if not status.get("live"):
        print(f"  missions: none originated -- {status.get('reason')}")
        _g.job_waits(
            led, only, f"my mission permission does not hold ({status.get('reason')})"
        )
        return
    if originate is None:
        # The council's deliberation builds its verification authority, which
        # signs with a key: loaded here, before any slot is taken (2026-11-13:
        # the first envelope's two slots were spent on deliberations that
        # failed at once for want of AIOS_VERIFICATION_AUTHORITY_KEY, loaded
        # only for the runs, one step later).
        missing = _g.mission_keys_missing()
        if missing:
            print(
                "  missions: none originated -- the council signs its "
                "verification with keys not in the operator's keystore: "
                f"{', '.join(missing)}"
            )
            _g.job_waits(led, only, "my signing keys are missing")
            return
        try:
            about_operator = _g.operator_sentences()
        except Exception as exc:  # advice: the council weighs the goal without it
            print(f"  missions: the operator's sentences: {type(exc).__name__}: {exc}")
            about_operator = ()
        workspace = council_origination.gagos_workspace(config.COUNCIL_WORKSPACE_ROOT)
        config.COUNCIL_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

        def originate(task, seen):
            return council_origination.originate_goal(
                task,
                seen,
                envelope=envelope,
                workspace_root=workspace,
                runtime_root=config.COUNCIL_RUNTIME_DIR,
                bus=_g.cortex_bus(),
                about_operator=about_operator,
            )

    for task in todo:
        try:
            outcome = originate(task, taken_in[task["task_id"]])
        except Exception as exc:  # said, never hidden; tried again next hour
            outcome = {
                "state": "refused",
                "reason": f"origination failed: {type(exc).__name__}: {exc}"[:400],
            }
        led.record_origination(task["task_id"], outcome)
        print(
            f"  mission for {task['task_id']}: {outcome['state']}"
            + (f" {outcome['mission_id']}" if outcome.get("mission_id") else "")
            + (f" -- {outcome['reason']}" if outcome.get("reason") else "")
        )
        for skill in outcome.get("skills") or []:
            print(
                f"    skills: guided by {skill['skill_id']}@{skill['version']}, "
                "which the clerk admitted"
            )
        for note in outcome.get("skill_notes") or []:
            print(f"    skills: {note}")


#: The writer of a GAGOS mission: the workshop's own, on the operator's plan.
MISSION_WRITER = CLAUDE_WRITERS[0]
#: Who writes a mission while Claude's plan cannot answer (2026-12-12, the
#: operator: missions switch to the Codex agent when Claude is out). Built on
#: 2026-12-14, once a change the sandbox passed could wait, parked, for the
#: review Claude cannot give yet (5b of the 12-13 plan).
MISSION_FALLBACK_WRITER = CODEX_WRITERS[0]


def mission_writer(resting: list[str]) -> str | None:
    """Who writes the hour's missions, given the required reviewers that
    cannot answer now (``reviewers_resting``; each reason begins with the
    reviewer's name). Claude's writer when none rests. The Codex writer when
    only Claude rests: Claude reviews first, so the change, once the sandbox
    passes it, is parked until Claude answers, and Codex's review is not
    spent on it yet. None while Codex rests: the missions wait, as before."""
    names = {why.split(" ", 1)[0] for why in resting}
    if not names:
        return MISSION_WRITER
    if names == {"claude"}:
        return MISSION_FALLBACK_WRITER
    return None


#: How long the mission's reviewer may take, as the hour's reviews.
MISSION_REVIEW_TIMEOUT_S = 900
#: How long one colony leg (the decomposer, or one writer) may take before the
#: Foundry frees its slot: a writer's call on a long file, with room.
COLONY_LEG_TIMEOUT_S = 900


def colony_on() -> bool:
    """Whether a council goal over several files is worked by the ant colony
    (2026-11-14): on, unless ``AIOS_GAGOS_COLONY=0``."""
    return os.environ.get("AIOS_GAGOS_COLONY", "1").strip() != "0"


def _colony_admission(mission_id: str):
    """Each colony leg admitted as a worker of the mission by the swarm's
    Foundry: the emergency stop checked at admission, the scheduler's bound,
    and the leg's lifecycle on the cortex bus, as every swarm leg's."""
    from aios.api.deps import get_swarm_foundry

    foundry = get_swarm_foundry()
    return lambda caste, run: foundry.admit(
        mission_id, caste, run, timeout_seconds=COLONY_LEG_TIMEOUT_S
    )


#: The keys a mission's run signs with: its verification (organ 15) and its
#: promotion (organ 16). The daily backend loads the same two from the
#: operator's keystore (tools/daily_backend.py KEYS); the hour has no others.
MISSION_KEYS = ("AIOS_VERIFICATION_AUTHORITY_KEY", "AIOS_PROMOTION_AUTHORITY_KEY")
#: The key what the hour learns is signed with (Plan Phase 3b): a mission's
#: memory, its trajectory and the skill it drafts, and a skill's activation.
#: The memory authority reads it once, when the hour first builds it, and a
#: mission builds it: loaded only at the skills' part, it came too late
#: (2026-11-29: the first skill activated in the operator's skill envelope was
#: left inert, and no mission since 2026-11-14 left a signed row).
LEARNING_KEY = "AIOS_LEARNING_KEY_LIVE"


def _keys_missing(names: tuple[str, ...], store=None) -> list[str]:
    """Load into this process, and no further, the keys among *names* it lacks,
    from the operator's keystore (each by its name, nothing else read); return
    the names still missing. A value is never printed, logged or recorded."""
    lacking = [name for name in names if not os.environ.get(name)]
    if lacking:
        try:
            if store is None:
                from aios.operations.keystore import default_keystore

                store = default_keystore()
            for name in lacking:
                value = store.get(name)
                if value:
                    os.environ[name] = value
        except Exception:  # noqa: BLE001 - no keystore: said as missing below
            pass
    return [name for name in names if not os.environ.get(name)]


def mission_keys_missing(store=None) -> list[str]:
    """The mission keys still missing once loaded (:func:`_keys_missing`).
    The learning key is loaded with them, before a mission builds the memory
    authority, but not required: a mission without it runs, and what it
    learns is unsigned, as the skills' part says."""
    _keys_missing((LEARNING_KEY,), store)
    return _keys_missing(MISSION_KEYS, store)


#: The keys a skill's activation needs. The learning service is built with
#: organ 15's verification and organ 16's promotion authorities, which refuse
#: to exist without their keys -- the very keys a mission's run signs with
#: (2026-11-21: the first hour under the operator's envelope failed there, as
#: missions once did) -- and the activation is signed with
#: AIOS_LEARNING_KEY_LIVE (Plan Phase 4c-2); an unsigned skill is active and
#: inert. The daily backend loads all three from the same keystore
#: (tools/daily_backend.py KEYS); without any of them the hour activates none.
SKILL_KEYS = (LEARNING_KEY, *MISSION_KEYS)
#: Who originates an activation inside the skill envelope: never the operator
#: who signed it (INVARIANT III).
SKILL_ORIGINATOR = "GAGOS (its hour)"


def skill_keys_missing(store=None) -> list[str]:
    """The skill keys still missing once loaded (:func:`_keys_missing`)."""
    return _keys_missing(SKILL_KEYS, store)


def _envelope_authority():
    """Organ 9's envelope authority over the capabilities store, under the
    operator's emergency stop: the one every mission, goal and self-goal is
    checked against. It lives here, behind the fence (2026-12-13): in
    ``learning.py``, a file GAGOS may change, a change could have handed the
    gates an authority that refuses nothing."""
    from aios.api.deps import get_emergency_stop
    from aios.application.capabilities.envelope import EnvelopeAuthority

    return EnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


def _skill_envelope_authority():
    """The skill envelope authority over the capabilities store, under the
    operator's emergency stop, beside the mission envelope's."""
    from aios.api.deps import get_emergency_stop
    from aios.application.capabilities.skill_envelope import SkillEnvelopeAuthority

    return SkillEnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


def _skill_attest():
    """The memory authority's signing of an activation, as the activation
    route signs it (``attest_activation``); None when it has none."""
    from aios.api.deps import get_memory_authority

    adapter = getattr(get_memory_authority(), "adapters", {}).get("skills")
    return getattr(adapter, "attest_activation", None)


def skills_hour(*, authority=None, service=None, attest=None, store=None) -> list[str]:
    """GAGOS activates its review-ready candidate skills inside the operator's
    standing skill envelope (2026-11-18, the operator: "only once, not again
    and again"). Without a live skill envelope, or without the keys an
    activation needs, nothing is activated and the hour says why. Each skill's own
    rules are the learning service's (only a review-ready candidate, never a
    suspended skill); the envelope's are its authority's. Returns the lines
    said."""
    from aios.application.learning.service import SkillActivationDenied
    from aios.application.memory.institutional_skills import is_review_ready

    said: list[str] = []

    def say(line: str) -> None:
        print(f"  skills: {line}")
        said.append(line)

    authority = authority or _skill_envelope_authority()
    status = authority.status()
    if not status.get("live"):
        say(f"none activated -- {status.get('reason')}")
        return said
    # Before the learning service is built: building it needs a key too.
    missing = skill_keys_missing(store)
    if missing:
        say(
            "none activated -- keys an activation needs are not in the "
            f"operator's keystore ({', '.join(missing)}); without them no skill "
            "is activated, and an unsigned skill is inert"
        )
        return said
    if service is None:
        from aios.api.deps import get_learning_service

        service = get_learning_service()
    ready = [
        r
        for r in service.skill_repository.list_skills()
        if r.state == "candidate" and is_review_ready(r)
    ]
    if not ready:
        say("no review-ready skill awaits activation")
        return said
    attest = attest if attest is not None else _skill_attest()
    if not callable(attest):
        say("none activated -- the memory authority cannot sign an activation")
        return said
    for record in ready:
        label = f"{record.skill_id}@{record.version}"
        try:
            skill, admission = service.activate_skill_within_envelope(
                record.skill_id,
                record.version,
                envelope=authority,
                originator=SKILL_ORIGINATOR,
            )
        except (SkillActivationDenied, KeyError) as exc:
            say(f"{label} not activated -- {exc}")
            if not authority.status().get("live") or "activations are used" in str(exc):
                break
            continue
        try:
            signed = bool(
                attest(skill.skill_id, skill.version, approver=admission.operator_id)
            )
        except Exception as exc:  # noqa: BLE001 - said; the skill stays active and inert
            signed = False
            say(f"{label} signing failed -- {type(exc).__name__}: {exc}"[:300])
        say(
            f"{label} activated -- {admission.reason()}; "
            + ("signed" if signed else "NOT signed, so inert until signed")
        )
    return said
