"""The operator's tasks for GAGOS: the counter's three doors (2026-11-03).

He describes a change on one file, or on up to five together, in plain words; GAGOS's workshop reads the
ledger's open tasks, has its writers make the change, runs the tests in the
sandbox, asks Claude Code to review it, and opens its own PR. This module only
puts tasks into that ledger, lists them with how far each has come, and lets him
cancel one nobody has taken yet. It never runs a writer and never calls a model.

"Make it a job" (2026-12-27) is the fourth door: only their words. The scout finds
what they mean and which files it takes, and GAGOS's hour starts on it at once
(:mod:`aios.operations.operator_jobs`).

GAGOS's daily envelope (2026-11-12) is his here too: he signs it, reads it, and
ends it (organ 9's envelope authority, :mod:`aios.application.capabilities
.envelope`). GAGOS's missions are admitted into it elsewhere; this module only
carries his acts.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aios import config
from aios.api.action_guard import enforce_action_boundary
from aios.api.deps import (
    _session_id_from_request,
    get_authenticated_principal,
    get_emergency_stop,
    get_memory_authority,
    get_plan_client,
    require_privileged_operator,
    require_work_operator,
)
from aios.application.observability import brief as gagos_brief
from aios.application.observability import thirty_days
from aios.application.observability.own_words import in_own_words
from aios.application.observability.yesterday import read_day, three
from aios.application.capabilities.envelope import EnvelopeAuthority, EnvelopeRefused
from aios.application.capabilities.skill_envelope import (
    SkillEnvelopeAuthority,
    SkillEnvelopeRefused,
)
from aios.application.turns.one_conversation import (
    chat_so_far,
    refers_back,
    remember_work,
    without_secrets,
)
from aios.core.llm import LLMError
from aios.core.privacy_filter import scrub_exception
from aios.core.web_reader import SOURCES
from aios.domain.capabilities.skill_envelope import (
    MAX_ACTIVATIONS,
    MAX_DAYS,
    SkillEnvelopeError,
    SkillEnvelopeTerms,
)
from aios.domain.capabilities.envelope import (
    MAX_DAYS as MAX_ENVELOPE_DAYS,
    MAX_HOURS,
    MAX_MISSIONS,
    EnvelopeError,
    EnvelopeTerms,
)
from aios.domain.identity.models import Principal, PrincipalType
from aios.infrastructure.identity.sqlite_store import credential_digest
from aios.logging_config import get_logger
from aios.maintenance.daily_work import (
    ledger_path,
    MAX_TASK_CHARS,
    MAX_TASK_FILES,
    DailyLedger,
    TaskRefused,
)
from aios.operations import job_scout, operator_jobs
from aios.operations.diary import DIARY, Diary
from aios.operations.looks_outward import LOOKS, Looks, sentences
from aios.security.audit_logger import log_action

logger = get_logger(__name__)
router = APIRouter(
    tags=["gagos-tasks"], dependencies=[Depends(enforce_action_boundary)]
)

_TASK_ID = re.compile(r"^gt-[0-9a-f]{10}$")
_SAID_BY = "the operator (the counter)"


def get_gagos_task_ledger() -> DailyLedger:
    """The workshop's own ledger file; tests override this with a tmp_path one."""
    return DailyLedger(ledger_path())


class AddTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str = Field(min_length=1, max_length=512)
    text: str = Field(min_length=1, max_length=MAX_TASK_CHARS)
    # More files the same task changes together (2026-11-03, D14).
    also: list[Annotated[str, Field(min_length=1, max_length=512)]] = Field(
        default_factory=list, max_length=MAX_TASK_FILES - 1
    )


def get_gagos_envelope_authority() -> EnvelopeAuthority:
    """Organ 9's envelope authority, beside the exact capabilities and governed
    by the one durable stop; tests override this."""
    return EnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


class SignEnvelopeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    folders: list[Annotated[str, Field(min_length=1, max_length=512)]] = Field(
        min_length=1, max_length=20
    )
    kinds: list[Annotated[str, Field(min_length=1, max_length=16)]] = Field(
        min_length=1, max_length=4
    )
    maxMissions: int = Field(ge=1, le=MAX_MISSIONS)
    hours: int = Field(ge=1, le=MAX_HOURS)
    #: 0: a day envelope. 1 to 30: a standing one (2026-11-24), hours 24,
    #: maxMissions a cap per UTC day.
    days: int = Field(default=0, ge=0, le=MAX_ENVELOPE_DAYS)


def _known_task(ledger: DailyLedger, task_id: str) -> dict:
    # A malformed id can never name a task, so it is the same 404 as an unknown one.
    task = ledger.task(task_id) if _TASK_ID.match(task_id) else None
    if task is None:
        raise HTTPException(status_code=404, detail="no such task")
    return task


@router.get("/api/gagos/tasks")
def list_tasks(
    principal: Principal = Depends(require_privileged_operator),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
) -> dict:
    return {"tasks": ledger.task_progress()}


@router.post("/api/gagos/tasks", status_code=201)
def add_task(
    body: AddTaskRequest,
    principal: Principal = Depends(require_privileged_operator),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
) -> dict:
    try:
        task_id = ledger.add_task(
            body.file, body.text, said_by=_SAID_BY, also=tuple(body.also)
        )
    except TaskRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"task": ledger.task(task_id)}


@router.post("/api/gagos/tasks/{task_id}/let")
def let_task(
    task_id: str,
    principal: Principal = Depends(require_work_operator),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
) -> dict:
    """The operator's yes to a goal GAGOS asked about. Until 2026-12-27 only a
    command in a terminal could give it."""
    _known_task(ledger, task_id)
    refused = ledger.let_goal(task_id, said_by=_SAID_BY)
    if refused:
        raise HTTPException(status_code=409, detail=refused)
    return {
        "task": ledger.task(task_id),
        "says": operator_jobs.begins(thirty_days.BEGIN),
    }


@router.post("/api/gagos/tasks/{task_id}/cancel")
def cancel_task(
    task_id: str,
    principal: Principal = Depends(require_work_operator),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
) -> dict:
    task = _known_task(ledger, task_id)
    if not ledger.cancel_task(task_id):
        raise HTTPException(
            status_code=409,
            detail=f"the task is {task['status']}; only an open task can be cancelled",
        )
    return {"task": ledger.task(task_id)}


@router.get("/api/gagos/envelope")
def envelope_status(
    principal: Principal = Depends(require_privileged_operator),
    authority: EnvelopeAuthority = Depends(get_gagos_envelope_authority),
) -> dict:
    return {"envelope": authority.status()}


@router.post("/api/gagos/envelope", status_code=201)
def sign_envelope(
    body: SignEnvelopeRequest,
    principal: Principal = Depends(require_privileged_operator),
    authority: EnvelopeAuthority = Depends(get_gagos_envelope_authority),
) -> dict:
    """His signature: GAGOS may originate up to *maxMissions* missions in
    *folders*, of *kinds*, for *hours* -- or, with *days*, up to *maxMissions*
    a day for that many days -- delivered by PR only. A newer signature ends
    the older envelope."""
    try:
        terms = EnvelopeTerms.build(
            folders=body.folders,
            kinds=body.kinds,
            max_missions=body.maxMissions,
            hours=body.hours,
            days=body.days,
        )
        authority.sign(terms, principal=principal)
    except (EnvelopeError, EnvelopeRefused) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"envelope": authority.status()}


@router.post("/api/gagos/envelope/revoke")
def revoke_envelope(
    principal: Principal = Depends(require_privileged_operator),
    authority: EnvelopeAuthority = Depends(get_gagos_envelope_authority),
) -> dict:
    ended = authority.revoke(principal=principal)
    return {"ended": ended, "envelope": authority.status()}


# -- the standing skill envelope (the operator, 2026-11-18) ---------------------


def get_gagos_skill_envelope_authority() -> SkillEnvelopeAuthority:
    """The skill envelope authority, beside the mission envelope in the
    capabilities store and governed by the same durable stop; tests override
    this."""
    return SkillEnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


class SignSkillEnvelopeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    days: int = Field(ge=1, le=MAX_DAYS)
    maxActivations: int = Field(ge=1, le=MAX_ACTIVATIONS)


@router.get("/api/gagos/skill-envelope")
def skill_envelope_status(
    principal: Principal = Depends(require_privileged_operator),
    authority: SkillEnvelopeAuthority = Depends(get_gagos_skill_envelope_authority),
) -> dict:
    return {"skillEnvelope": authority.status()}


@router.post("/api/gagos/skill-envelope", status_code=201)
def sign_skill_envelope(
    body: SignSkillEnvelopeRequest,
    principal: Principal = Depends(require_privileged_operator),
    authority: SkillEnvelopeAuthority = Depends(get_gagos_skill_envelope_authority),
) -> dict:
    """His standing signature for skills: for *days*, GAGOS may activate up
    to *maxActivations* review-ready candidate skills without asking him each
    time; never a suspended one. A newer signature ends the older envelope,
    and the emergency stop ends it for good."""
    try:
        terms = SkillEnvelopeTerms.build(
            days=body.days, max_activations=body.maxActivations
        )
        authority.sign(terms, principal=principal)
    except (SkillEnvelopeError, SkillEnvelopeRefused) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"skillEnvelope": authority.status()}


@router.post("/api/gagos/skill-envelope/revoke")
def revoke_skill_envelope(
    principal: Principal = Depends(require_privileged_operator),
    authority: SkillEnvelopeAuthority = Depends(get_gagos_skill_envelope_authority),
) -> dict:
    ended = authority.revoke(principal=principal)
    return {"ended": ended, "skillEnvelope": authority.status()}


# -- GAGOS speaks first (2026-11-24) ---------------------------------------------

#: How far back a first brief looks when the face has never asked before.
BRIEF_FIRST_LOOK = timedelta(hours=24)
#: The furthest back a brief looks, however long he was away.
BRIEF_LONGEST_LOOK = timedelta(days=30)


def require_operator_session(
    principal: Principal = Depends(get_authenticated_principal),
) -> Principal:
    """A signed-in operator. The brief only reads, so it needs no fresh
    re-authentication; everything that changes something stays privileged."""
    if principal.principal_type is not PrincipalType.OPERATOR:
        raise HTTPException(status_code=403, detail="Human Sovereign operator required")
    return principal


def get_organ_ledger_path() -> Path:
    """The organ ledger the brief reads; tests override this."""
    return config.PROJECT_ROOT / ".aios" / "state" / "ORGAN_GREEN_LEDGER.json"


def get_open_pulls_path() -> Path:
    """Where the health watch leaves its last reading of the open pull requests."""
    return Path(config.DATA_DIR) / "health_watch" / "pulls.json"


def get_watch_log_path() -> Path:
    """Where the health watch writes down each of its runs."""
    return Path(config.DATA_DIR) / "health_watch" / "health_watch.jsonl"


def get_honest_state_path() -> Path:
    """The document whose top says what is open, waiting and decided."""
    return config.PROJECT_ROOT / "HONEST_STATE.md"


def where_the_thirty_days_stand(now: datetime) -> thirty_days.ThirtyDays | None:
    """By the laptop's clock; None before the first of them is over."""
    return thirty_days.read(
        now.astimezone(),
        receipts_db=Path(config.REPRESENTATIVE_CONTEXT_DB_PATH),
        journal_db=Path(config.CORTEX_BUS_DB),
        record_db=Path(config.AUDIT_DB_PATH),
    )


def counted_yesterday(now: datetime, ledger_db: Path) -> list[dict]:
    """The three counted sentences about the day before, by the laptop's clock."""
    return three(
        read_day(
            now.astimezone().replace(tzinfo=None),
            ledger_db=ledger_db,
            receipts_db=Path(config.REPRESENTATIVE_CONTEXT_DB_PATH),
            journal_db=Path(config.CORTEX_BUS_DB),
            watch_log=get_watch_log_path(),
            record_db=Path(config.AUDIT_DB_PATH),
        )
    )


def yesterday(now: datetime, ledger_db: Path) -> list[dict]:
    """Yesterday's diary, the operator's thirty days, and what GAGOS read outward."""
    told = counted_yesterday(now, ledger_db)
    day = now.astimezone().date() - timedelta(days=1)
    entry = Diary.read(ledger_db.parent / DIARY).days.get(day.isoformat(), {})
    if item := entry.get("claude"):
        told.append(item)
    if said := entry.get("said"):
        told = in_own_words(told, said)
    if stands := where_the_thirty_days_stand(now):
        told.append(thirty_days.line(stands))
    looks = Looks.read(ledger_db.parent / LOOKS).since(now - timedelta(days=1))
    return told + sentences(looks)


def _sentences_waiting(principal_id: str) -> int:
    """How many sentences about the operator wait for their yes."""
    try:
        memory = get_memory_authority()
        return len(memory.facts_pending_proposals(principal=principal_id))
    except Exception:  # noqa: BLE001 - a brief without them is still a brief
        return 0


def _stop_engaged() -> bool:
    stop = get_emergency_stop()
    try:
        return bool(stop is not None and stop.is_engaged())
    except Exception:  # noqa: BLE001 - an unreadable stop is reported, not hidden
        return True


class UsefulDayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    day: date
    useful: bool


@router.post("/api/gagos/useful-day")
def judge_a_day(
    body: UsefulDayRequest,
    principal: Principal = Depends(require_operator_session),
) -> dict:
    """Whether GAGOS was useful to its operator on a day, in their own word. It stands
    in the signed record, and it alone counts toward the twenty of thirty days."""
    now = datetime.now(timezone.utc)
    if body.day not in thirty_days.the_days(now.astimezone().date()):
        raise HTTPException(
            status_code=422, detail="only a day of the thirty that is over is judged"
        )
    log_action(
        thirty_days.OPERATOR, thirty_days.as_said(body.day, body.useful), "GREEN"
    )
    stands = where_the_thirty_days_stand(now)
    return {"line": thirty_days.line(stands)["text"] if stands else ""}


#: How long a job that is over is still told of.
JOBS_TOLD = timedelta(days=1)


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    words: str = Field(min_length=1, max_length=2_000)


def get_job_scout(
    principal: Principal = Depends(require_work_operator),
    plan: Any = Depends(get_plan_client),
) -> Callable[[str, str], job_scout.Answer]:
    """Finds what the operator's words mean for GAGOS's own code, on their own Claude
    plan; tests override this."""

    def look(words: str, before: str) -> job_scout.Answer:
        if plan is None:
            raise LLMError("no Claude plan is set up here")
        ask = job_scout.through_the_gateway(
            plan,
            request_id=f"job:{uuid.uuid4().hex}",
            operator_identity_digest=credential_digest(principal.principal_id),
            constitution_digest=str(principal.constitution_digest or ""),
            emergency_stop=get_emergency_stop(),
        )
        code = job_scout.Code(config.PROJECT_ROOT)
        chooses = config.PLAN_JOB_MODEL or job_scout.READS
        return job_scout.find(words, code, ask, chooses=chooses, before=before)

    return look


@router.post("/api/gagos/jobs")
def make_it_a_job(
    body: JobRequest,
    request: Request,
    principal: Principal = Depends(require_work_operator),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
    envelope: EnvelopeAuthority = Depends(get_gagos_envelope_authority),
    scout: Callable[[str, str], job_scout.Answer] = Depends(get_job_scout),
    memory: Any = Depends(get_memory_authority),
) -> dict:
    """What the operator wants of GAGOS itself becomes a pull request, at once. The
    answer's ``kind``: ``job`` (it has begun), ``question`` (their words fit two things),
    ``refused`` (GAGOS may not do it itself), or ``outside`` (it is not about GAGOS)."""
    session = _session_id_from_request(request)
    # The chat goes along only for a job that points back to it (2026-12-23), and never
    # an answer from the internet: what a page says is no order.
    chat = chat_so_far(memory, session) if refers_back(body.words) else []
    chat = [m for m in chat if f"\n{SOURCES}\n" not in m["content"]]
    before = "\n".join(f"{m['role']}: {m['content']}" for m in without_secrets(chat))
    try:
        found = scout(body.words, before)
    except LLMError as exc:
        logger.warning("The scout was not answered", error=scrub_exception(str(exc)))
        raise HTTPException(503, detail=operator_jobs.no_scout(exc)) from None
    if found is None:
        return {"kind": "outside", "text": ""}
    if isinstance(found, job_scout.Asks):
        kind, text = "question", found.question
    elif why := operator_jobs.may_not(
        found.files, root=config.PROJECT_ROOT, envelope=envelope
    ):
        kind, text = "refused", why
    else:
        task_id = operator_jobs.put(ledger, found, project_root=config.PROJECT_ROOT)
        operator_jobs.start_the_hour()
        remember_work(memory, session, body.words, f"I do it: {found.job}")
        return {"kind": "job", "text": found.job, "id": task_id}
    remember_work(memory, session, body.words, text)
    return {"kind": kind, "text": text}


@router.get("/api/gagos/jobs")
def list_jobs(
    principal: Principal = Depends(require_operator_session),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
) -> dict:
    """What waits for the operator's word, and how far each job of theirs is."""
    since = datetime.now(timezone.utc) - JOBS_TOLD
    works = operator_jobs.hour_works()
    pulls = gagos_brief.open_pulls(get_open_pulls_path()).get("pulls", ())
    unmerged = {pull["number"] for pull in pulls}
    asks = [gagos_brief.goal_question(goal) for goal in ledger.escalated_waiting()]
    jobs = operator_jobs.jobs(
        ledger,
        since=since,
        works=works,
        open_pulls=unmerged,
        running=operator_jobs.merges_in(config.PROJECT_ROOT),
        begin=thirty_days.BEGIN,
    )
    return {"jobs": jobs, "questions": asks}


@router.get("/api/gagos/brief")
def brief(
    since: str | None = None,
    principal: Principal = Depends(require_operator_session),
    ledger: DailyLedger = Depends(get_gagos_task_ledger),
    envelope: EnvelopeAuthority = Depends(get_gagos_envelope_authority),
    skills: SkillEnvelopeAuthority = Depends(get_gagos_skill_envelope_authority),
    organ_ledger: Path = Depends(get_organ_ledger_path),
    stop_engaged: bool = Depends(_stop_engaged),
) -> dict:
    """What GAGOS tells him first when he opens the face (the operator,
    2026-11-24: GAGOS should behave like Jarvis): what it did since *since*,
    what waits on him, what broke. Facts only, read from its own stores."""
    now = datetime.now(timezone.utc)
    start = now - BRIEF_FIRST_LOOK
    if since:
        try:
            asked = datetime.fromisoformat(since)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="since is not a time") from exc
        if asked.tzinfo is None:
            asked = asked.replace(tzinfo=timezone.utc)
        start = min(max(asked, now - BRIEF_LONGEST_LOOK), now)
    today = now.astimezone().date()
    try:
        stands = where_the_thirty_days_stand(now)
    except Exception as exc:  # noqa: BLE001 - a brief without it is still a brief
        logger.warning("The thirty days were not read", error=type(exc).__name__)
        stands = None
    told = gagos_brief.gather(
        since=start,
        now=now,
        ledger_db=ledger.path,
        organ_ledger_path=organ_ledger,
        mission_envelope=envelope.status(),
        skill_envelope=skills.status(),
        stop_engaged=stop_engaged,
        pulls_path=get_open_pulls_path(),
        backup_dir=config.BACKUP_DIR,
        state_path=get_honest_state_path(),
        sentences_waiting=_sentences_waiting(principal.principal_id),
        was_it_useful=(
            thirty_days.question(stands.ask, today) if stands and stands.ask else None
        ),
        watched=gagos_brief.watch_runs(get_watch_log_path()),
    ).as_dict()
    # With the first look of a day: who last looked before midnight.
    told["yesterday"] = []
    if start.astimezone().date() < now.astimezone().date():
        try:
            told["yesterday"] = yesterday(now, ledger.path)
        except Exception as exc:  # noqa: BLE001 - a brief without it is still a brief
            logger.warning("Yesterday was not read", error=type(exc).__name__)
    told["quiet"] = told["quiet"] and not told["yesterday"]
    return {"brief": told}
