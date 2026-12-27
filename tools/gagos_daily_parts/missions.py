"""GAGOS's missions: one goal through council, colony, sandbox and reviewer."""

from __future__ import annotations

import functools
import shutil
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from aios import config
from aios.application.observability.brief import LIMIT_FRESH
from aios.maintenance import goal_intake
from aios.maintenance.daily_work import (
    TASK_RULE,
    DailyLedger,
    Finding,
    MaskingFailed,
    is_python,
)
from aios.maintenance.sandbox_tests import PASSED, UNAVAILABLE, SandboxVerdict
from tools.gagos_daily_parts.goals import MISSION_WRITER
from tools import gagos_daily as _g


#: At most this many of the memory's lessons, each at most this long, go to a
#: mission's writers.
MAX_MEMORY_LESSONS = 3
MAX_LESSON_CHARS = 600


def memory_lessons(metadata) -> list[str]:
    """The lessons the council's Memory queen gave the worker: its advisory
    verdict's cautions, in the contract's ``council_verdicts``. A deferral or a
    denial gives none: such a mission never reaches a worker."""
    for verdict in (metadata or {}).get("council_verdicts") or []:
        if not isinstance(verdict, dict) or verdict.get("queen") != "memory":
            continue
        meta = verdict.get("metadata") or {}
        if verdict.get("verdict") != "allow_with_approval" or not meta.get("advisory"):
            return []
        return [
            str(c)[:MAX_LESSON_CHARS]
            for c in (meta.get("cautions") or [])[:MAX_MEMORY_LESSONS]
            if str(c).strip()
        ]
    return []


class MissionWork:
    """What GAGOS's writer does as a council mission's worker (move A3,
    2026-11-13): the workshop's own steps, recorded in the workshop's ledger
    as for any task, so its report and delivery see them.

    * :meth:`write` makes the goal ready (:func:`build_task_job`), asks the
      writer, and reads and records its answer (:func:`record_task_files` /
      :func:`record_one_file`); a change its static checks refuse is no change;
    * :meth:`verify` runs the change's tests in the sandbox against the base,
      recorded on the proposals (:func:`run_change_tests`);
    * :meth:`review` is the chief reviewer judging the change against the
      operator's words, the same evidence and the same runner as the hour's
      reviews (:func:`review_evidence`, :func:`run_claude`).

    The worker writes into its stage; delivery is the workshop's, once the
    council promoted the change and the reviewer accepted it.

    A goal over several files is worked by the ant colony (2026-11-14, the
    operator: "writers can be within colony as it was meant";
    :func:`aios.agents.swarm.run_writer_colony`): a verified split is reused or
    the decomposer splits the goal over its files, and one writer per part
    writes side by side, each leg admitted by the swarm's Foundry. Every part
    is recorded in the task's one group, so the sandbox, the reviewer and the
    delivery see one change; any part refused refuses all of it.

    A goal a mission skill guides is offered first to the operator's local
    writer (2026-11-15, the operator: "best of both"; :meth:`_local_first`):
    its change must pass the static checks and the sandbox, or the goal goes
    to the frontier writer with the skill's procedure as its guidance."""

    def __init__(
        self,
        led: DailyLedger,
        root: Path,
        head: str,
        task: dict,
        *,
        region: str,
        model: str = MISSION_WRITER,
        complete=None,
        reviewer=None,
        admit=None,
        patterns=None,
        local_complete=None,
        agent=None,
    ) -> None:
        self.led, self.root, self.head, self.task = led, root, head, task
        self.model, self.region = model, region
        self.complete = complete
        self.local_complete = local_complete
        #: How an agent worker is asked (:func:`agent_completer`'s shape):
        #: ``agent(model, workdir=, mcp_config=)`` -> ``complete``.
        self.agent = agent
        #: Which writer's change the mission carries: the local writer's, when
        #: its first attempt passed.
        self.wrote_with = model
        #: The last change the sandbox verified, and its verdict: the local
        #: attempt's, verified once, not twice.
        self._verified: tuple[dict, SandboxVerdict] | None = None
        #: Who reviews the mission's change: every required reviewer on its
        #: top model (2026-12-08); one given stands for each of them.
        self.reviewers = (
            {name: reviewer for name in _g.REQUIRED_REVIEWERS}
            if reviewer
            else {
                name: functools.partial(
                    _g.REVIEWER_RUNNERS[name],
                    model=_g.REVIEWER_MODELS[name],
                    timeout_s=_g.MISSION_REVIEW_TIMEOUT_S,
                )
                for name in _g.REQUIRED_REVIEWERS
            }
        )
        self.admit = admit
        self.patterns = patterns
        #: What the colony did, when the goal was worked by one.
        self.colony = None
        self.proposal_ids: list[str] = []
        #: The task's proposals from before this attempt: an earlier run of a
        #: goal given back, or a local attempt set aside (:meth:`_escalate`).
        #: Never this attempt's. 2026-12-06: every run of a goal shares the
        #: task's one group, and the second run of gt-49a17f859d (its sandbox
        #: built by then) failed on the first run's withdrawn parts, "the
        #: writer: the council's mission mission-162566209b7e: the sandbox:
        #: unavailable", its own three parts passed and never judged.
        self._earlier: set[str] = {
            r["proposal_id"] for r in led.group_members(task["task_id"])
        }
        #: The mission skills whose procedure the writers were given
        #: (2026-11-15): each learns how the mission went.
        self.guided: list[dict] = []

    def _rows(self) -> list[dict]:
        """Every proposal this attempt's writers recorded: each one's whole
        group, and an unreadable answer (recorded outside any group) too, so
        no part's refusal goes unseen. The group's proposals from before this
        attempt are not its own (:attr:`_earlier`)."""
        if not self.proposal_ids:
            return []
        by_id = {p["proposal_id"]: p for p in self.led.proposals()}
        rows: dict[str, dict] = {}
        for pid in list(self.proposal_ids):
            p = by_id[pid]
            gid = p.get("group_id")
            for r in self.led.group_members(gid) if gid else [p]:
                if r["proposal_id"] not in self._earlier:
                    rows.setdefault(r["proposal_id"], r)
        return list(rows.values())

    def _context(self, contract=None) -> dict:
        intakes = self.led.intakes() if _g.goals_through_clerk() else {}
        direction = _g.load_direction(_g._direction_path())
        notes = tuple(
            f"The operator's direction: {_g.egress_redact(note)}"
            for note in direction.notes
        )
        # The mission skills the clerk admitted for this goal when it was
        # originated (2026-11-15): their procedures, as the writers' guidance.
        metadata = getattr(contract, "metadata", None) or {}
        self.guided = [g for g in metadata.get("skill_guidance") or [] if g.get("line")]
        notes += tuple(_g.egress_redact(str(g["line"])) for g in self.guided)
        # The lessons the council's memory weighed against this goal's code
        # (2026-12-08, the operator: "three lessons to workers"): inside his
        # envelope they advise, so the writer is told them.
        notes += tuple(
            "A lesson from an earlier failure on this code, which the council's "
            f"memory holds; weigh it: {_g.egress_redact(lesson)}"
            for lesson in memory_lessons(metadata)
        )
        return dict(
            notes=notes, facts=_g.project_facts(self.root) + notes, intakes=intakes
        )

    def _job(self, task: dict, context: dict, *, grouped: bool = False):
        from aios.runtime.gagos_writer import WriterRefused

        # Shown as the writer's own route shows GAGOS's code: the operator's
        # plans see identifiers (his decision of 2026-11-11, #651).
        kind, job = _g.build_task_job(
            self.root,
            self.head,
            task,
            editable={},
            plan=self.model in _g.PLAN_WRITERS,
            grouped=grouped,
            **context,
        )
        if kind != "job":
            raise WriterRefused(job)
        return job

    def _ask(self, contract, prompt: str, system: str, who: str) -> tuple[str, float]:
        """One model call of the mission, as the batch's are held and settled;
        on the operator's plan a call costs nothing against the AWS ceiling."""
        from aios.runtime.gagos_writer import WriterRefused

        complete = self.complete or _g.governed_completer(self.model, self.region)
        on_aws = self.model not in _g.PLAN_WRITERS
        chars_in = len(prompt) + len(system)
        hold = self.led.reserve_spend(
            month=_g._month(),
            model=self.model,
            purpose=f"mission {contract.mission_id} for task {self.task['task_id']}"
            f" ({who})",
            usd=_g.worst_case_usd(chars_in) if on_aws else 0.0,
            ceiling=_g.MONTHLY_AWS_USD if on_aws else float("inf"),
        )
        if hold is None:
            raise WriterRefused(f"{who} would pass this month's AWS ceiling")
        started = time.monotonic()
        raw = ""
        try:
            raw = complete(prompt, system, f"gagos:{contract.mission_id}:spend-{hold}")
        finally:
            self.led.settle_spend(
                hold,
                usd=_g.estimate_usd(chars_in, len(raw)) if on_aws else 0.0,
                chars_in=chars_in,
                chars_out=len(raw),
            )
        return raw, started

    def _record(
        self, job, raw: str, started: float, lint: threading.Lock, *, model=None
    ) -> None:
        def took(pid: str) -> None:
            self.proposal_ids.append(pid)
            self.led.take_task(self.task["task_id"], pid)

        record = _g.record_task_files if job[8] else _g.record_one_file
        record(
            self.led,
            self.root,
            lint,
            job,
            model=model or self.model,
            raw=raw,
            took=took,
            started=started,
        )

    def _edits(self) -> dict[str, str]:
        from aios.runtime.gagos_writer import WriterRefused

        rows = self._rows()
        if not rows:
            raise WriterRefused("the writer's answer was not recorded")
        refused = [r for r in rows if r["status"] != "proposed"]
        if refused:
            raise WriterRefused(refused[0].get("refusal") or refused[0]["status"])
        return {r["rel"]: r["new_text"] for r in rows}

    def write(self, contract) -> dict[str, str]:
        context = self._context(contract)
        parked = _g.take_parked(self)
        if parked is not None:
            return parked
        local = self._local_first(contract, context)
        if local is not None:
            return local
        if _g.colony_on() and len(self.task["files"]) > 1:
            return self._colony_write(contract, context)
        seat = _g.agent_take_seat() if _g.agent_workers_on() else None
        if seat is not None:
            with _g.agent_in_seat(seat):
                self._agent_part(contract, context, self.task["files"])
            return self._edits()
        _g.ask_writer(self, contract, self._job(self.task, context))
        return self._edits()

    def _local_first(self, contract, context: dict) -> dict[str, str] | None:
        """The local writer's attempt at a goal a mission skill guides (step 16
        of the README's flow, the operator's "best of both"): the same job the
        frontier writer gets, with the skill's procedure in it, on his own
        machine. Its change is kept only if the static checks and the sandbox
        pass it; otherwise its proposals are refused, said, and None hands the
        goal to the frontier writer (step 17, escalation). Not tried without a
        skill, with local-first off, or on files too big for the laptop."""
        model = _g.local_writer()
        if not self.guided or not model:
            return None
        files = [str(f) for f in self.task["files"]]
        size = sum(
            (self.root / f).stat().st_size for f in files if (self.root / f).is_file()
        )
        if size > _g.LOCAL_FIRST_MAX_CHARS:
            print(
                f"    local first: not tried -- the goal's files hold {size} "
                f"characters, more than the {_g.LOCAL_FIRST_MAX_CHARS} a local writer "
                "rewrites"
            )
            return None
        try:
            job = self._job(self.task, context, grouped=len(files) > 1)
            complete = self.local_complete or _g.local_completer(model)
            started = time.monotonic()
            raw = complete(job[4], job[5], f"gagos:{contract.mission_id}:local")
            self._record(job, raw, started, threading.Lock(), model=model)
            edits = self._edits()
        except Exception as exc:  # the frontier writer takes the goal; said
            return self._escalate(model, f"was refused: {type(exc).__name__}: {exc}")
        verdict = self.verify(edits)
        if verdict.outcome != PASSED:
            return self._escalate(
                model, f"failed the sandbox: {verdict.refusal or verdict.outcome}"
            )
        self.wrote_with = model
        print(f"    local first: {model} wrote it, guided; the sandbox passes")
        return edits

    def _escalate(self, model: str, why: str) -> None:
        """The local attempt is set aside: each of its proposals is refused, its
        own refusal (the static checks', the sandbox's) kept and the escalation
        added, and the goal goes to the frontier."""
        reason = f"the local writer {model} {why}"[:600]
        for r in self._rows():
            self.led.refuse(
                r["proposal_id"],
                f"{r.get('refusal') or reason}; the goal escalated to {self.model}",
            )
            self._earlier.add(r["proposal_id"])
        self.proposal_ids.clear()
        self._verified = None
        print(f"    local first: {reason[:300]}; escalated to {self.model}")
        return None

    def _colony_write(self, contract, context: dict) -> dict[str, str]:
        from aios.agents.swarm import COLONY_DECOMPOSER_SYSTEM, run_writer_colony
        from aios.agents.swarm_patterns import SwarmPatternMemory

        whole = self._job(self.task, context, grouped=True)
        lint = threading.Lock()

        def decompose() -> str:
            # The goal and every file, masked as the writers see them.
            return self._ask(
                contract, whole[4], COLONY_DECOMPOSER_SYSTEM, "the colony's decomposer"
            )[0]

        def write_part(part) -> None:
            # The part's agent, in a seat the memory admits now (step 4, the
            # swarm's width): its files, and the decomposer's words for its
            # share of the goal (2026-11-15). A part with no seat goes to its
            # one-shot writer, as before.
            seat = _g.agent_take_seat() if _g.agent_workers_on() else None
            if seat is not None:
                one = list(part.files) == list(self.task["files"])
                with _g.agent_in_seat(seat):
                    self._agent_part(
                        contract, context, part.files, "" if one else part.work
                    )
                return
            if list(part.files) == list(self.task["files"]):
                task = self.task  # one part over every file: the goal as it is
            else:
                task = dict(
                    self.task,
                    rel=part.files[0],
                    also=list(part.files[1:]),
                    files=list(part.files),
                    text=f"{self.task['text']}\n\nYour part of this goal, the only "
                    "one you do; the colony's other writers do the rest, in their "
                    f"own files: {part.work}",
                )
            job = self._job(task, context, grouped=True)
            who = f"a colony writer on {', '.join(part.files)}"
            _g.ask_writer(self, contract, job, who, lint)

        self.patterns = self.patterns or SwarmPatternMemory()
        self.colony = run_writer_colony(
            str(self.task["text"]),
            list(self.task["files"]),
            decompose=decompose,
            write_part=write_part,
            admit=self.admit or _g._colony_admission(contract.mission_id),
            pattern_memory=self.patterns,
            concurrency=_g.writers_at_once(),
        )
        return self._edits()

    def _agent_refusal(self, files: Sequence[str]) -> str | None:
        """Why an agent may not change *files*, or None: each must be a file
        GAGOS may edit, or one a task may create (:func:`creatable`). An agent
        edits in place, so the one-shot writers' size bounds do not apply."""
        allowed: dict[bool, set[str]] = {}
        for rel in files:
            python = is_python(rel)
            if python not in allowed:
                allowed[python] = set(
                    _g.editable_python_files(self.root)
                    if python
                    else _g.editable_frontend_files(self.root)
                )
            if rel not in allowed[python] and not _g.creatable(
                self.root, rel, allowed[python]
            ):
                return (
                    f"{rel} is not a file GAGOS may edit: it is frozen core or an "
                    "organ's entrypoint, or it does not exist here and its folder "
                    "holds no file of its kind GAGOS may edit"
                )
        return None

    def _agent_part(
        self, contract, context: dict, files: Sequence[str], part: str = ""
    ) -> None:
        """One agent worker over *files*: the whole goal, or a colony's *part*
        (2026-11-15, #624's crew through the mission path). It works in a masked
        copy of the base with file tools and GAGOS's ``run_tests``, its session
        one governed call through the gateway; what it changed is read back,
        restored, held to *files* (no deletion, no stray file) and recorded
        through the same static checks as any task's change. The sandbox, the
        review and the council's promotion then judge it as they judge any
        writer's."""
        from aios.runtime.gagos_writer import WriterRefused
        from tools.gagos_crew_mcp import save_state

        files = [str(f) for f in files]
        why = self._agent_refusal(files)
        if why:
            raise WriterRefused(why)
        tid = self.task["task_id"]
        # An agent runs on its writer's side: a Claude Code writer's mission
        # runs that model as an agent, a Codex writer's runs Codex's agent model
        # (2026-12-08), any other GAGOS's agent model. Its work is named apart
        # (+agent), measured apart from the one-shot writers'.
        if self.model in _g.CLAUDE_WRITERS:
            runs = self.model
        elif self.model in _g.CODEX_WRITERS:
            runs = _g.CODEX_AGENT_MODEL
        else:
            runs = _g.AGENT_MODEL
        named = runs + _g.AGENT_SUFFIX
        holder = Path(tempfile.mkdtemp(prefix="gagos-agent-"))
        try:
            ws = _g.agent_copy(
                self.root, self.head, _g.agent_scopes(files), holder / "c"
            )
            unshown = [rel for rel in files if rel in ws.left_out]
            if unshown:
                raise WriterRefused(
                    f"the agent's copy cannot hold {unshown[0]}: "
                    f"{ws.left_out[unshown[0]]}"
                )
            # The egress law redacts a path of two or more slashes: each file
            # by a name it leaves as it is (2026-12-07, the first live agent).
            names = _g.agent_file_names([*ws.shown, *ws.left_out], files)
            if names is None:
                raise WriterRefused(
                    "the agent cannot be told its files: another file shares "
                    "a name with one of them"
                )
            state = holder / "state.json"
            save_state(ws, state)
            config = _g.agent_mcp_config(self.root, state, holder / "mcp.json")
            complete = (self.agent or _g.agent_completer)(
                runs, workdir=ws.root, mcp_config=config
            )
            prompt = _g.agent_prompt(
                _g.egress_redact(self.task["text"]),
                [names[rel] for rel in files],
                part=_g.egress_redact(part) if part else "",
                briefing=_g.egress_redact(
                    goal_intake.writer_briefing(context["intakes"].get(tid))
                ),
                facts=context["facts"],
            )
            started = time.monotonic()
            said = _g.agent_session(
                complete,
                prompt,
                _g.AGENT_RULES,
                _g.agent_request_id(contract.mission_id, files[0]),
            )
            changed, problem = _g.agent_changes(ws, self.root, files)
        finally:
            shutil.rmtree(holder, ignore_errors=True)
        took = time.monotonic() - started
        if problem is not None:
            first = self.root / files[0]
            pid = self.led.record_proposal(
                Finding(files[0], TASK_RULE, ()),
                base_text=first.read_bytes().decode("utf-8") if first.is_file() else "",
                base_commit=self.head,
                model=named,
                new_text=None,
                verdict=None,
                refusal=problem,
                group_id=tid,
            )
            self.proposal_ids.append(pid)
            self.led.take_task(tid, pid)
            print(f"    {pid} agent {runs} on {files[0]}: refused: {problem}")
            return
        ids = _g.record_agent_change(
            self.led, self.root, self.head, tid, changed, model=named
        )
        self.proposal_ids.extend(ids)
        self.led.take_task(tid, ids[0])
        print(
            f"    {ids[0]} agent {runs} on {', '.join(files)}: "
            f"{len(changed)} file(s) in {took:.0f}s; it said: "
            f"{_g.egress_redact(str(said)).strip()[:200]}"
        )

    def verify(self, edits) -> SandboxVerdict:
        # The same change the sandbox already verified (the local attempt's)
        # keeps its verdict: the council asks once more, and gets it again.
        if self._verified is not None and self._verified[0] == dict(edits):
            return self._verified[1]
        with _g.BaseTrees(self.root) as trees:
            verdict = _g.run_change_tests(
                trees, base_commit=self.head, changes=dict(edits)
            )
        for r in self._rows():
            self.led.record_sandbox(
                r["proposal_id"], verdict.to_json(), refusal=verdict.refusal
            )
        self._verified = (dict(edits), verdict)
        return verdict

    def sandbox_could_not_run(self) -> bool:
        """The last change the sandbox was asked to verify was never judged:
        its tests could not run (2026-11-15: the frontend sandbox's /tmp
        filled). Not the writers' failure, the split's or a skill's."""
        return self._verified is not None and self._verified[1].outcome == UNAVAILABLE

    def review(self, edits, verdict) -> tuple[bool, str]:
        rows = self._rows()
        p = rows[0]
        finding = Finding(rel=p["rel"], rule=p["rule"], warnings=())
        try:
            prompt = _g.review_evidence(p, finding)
        except MaskingFailed as exc:
            return False, str(exc)
        # Each reviewer reads it, and each verdict is recorded; it is accepted
        # only when every one accepts.
        said: list[tuple[str, str]] = []
        for name, review in self.reviewers.items():
            try:
                word, reason, used = review(prompt)
            except _g.ReviewUnavailable as exc:
                _g.park_verified(self, f"{name}: {exc}")
                raise
            for r in rows:
                self.led.record_review(
                    r["proposal_id"], name, model=used, verdict=word, reason=reason
                )
            said.append((word, f"{name}: {reason}"))
        refused = [reason for word, reason in said if word != "accept"]
        return not refused, "; ".join(refused or [reason for _w, reason in said])

    def accepted_change(self) -> str:
        """The mission's change as its reviewer was shown it, masked the same
        way: what the skill's drafter reads (2026-11-15)."""
        p = self._rows()[0]
        return _g.review_evidence(p, Finding(rel=p["rel"], rule=p["rule"], warnings=()))

    def withdraw(self, reason: str) -> None:
        """The council did not promote the change: none of it is delivered."""
        for r in self._rows():
            if r["status"] in ("proposed", "accepted", "rejected"):
                self.led.refuse(r["proposal_id"], reason)


def model_unreachable(outcome: Mapping[str, Any]) -> bool:
    """The run failed because a model it needed could not be reached at all
    (an ``LLMError``): nothing was judged. 2026-11-24: the operator's Claude
    plan ran out of sessions mid-hour and both of the day's missions failed
    at the council's dissent call, before any writer wrote; the goals stayed
    with the council for good, never to be worked.

    A reviewer that gave no verdict (a ``ReviewUnavailable``: its plan at a
    usage limit, signed out, timed out) judged nothing either. Since
    2026-12-08 a mission needs every required reviewer, and Codex, asked
    second, met its plan's limit three times on 2026-12-09: a change the
    sandbox passed would have been failed for good, its goal never run
    again."""
    from aios.core.llm import LLMError
    from tools.gagos_daily_parts.review import ReviewUnavailable

    reason = str(outcome.get("reason") or "")
    return any(
        f"{error.__name__}:" in reason for error in (LLMError, ReviewUnavailable)
    )


def usage_limited(outcome: Mapping[str, Any]) -> bool:
    """The run's model could not be reached because a plan was at its usage
    limit, which lifts by itself (``is_usage_limit_error``). Such a goal is
    given back every time, not once: its run judged nothing, and nothing about
    the goal made it fail. 2026-12-08 and 12-09: gt-d58d8e4bd0, GAGOS's own
    lint goal, met Claude's weekly limit twice, was given back the first time,
    and then stayed open with the council, never run again and never said.
    Missions wait while a required reviewer is at its limit (2026-12-13,
    ``reviewers_resting``), so a goal given back this way waits too, rather
    than spending slot after slot on the same limit."""
    from aios.core.model_availability import is_usage_limit_error

    return model_unreachable(outcome) and is_usage_limit_error(
        str(outcome.get("reason") or "")
    )


#: Origination states of a goal that the hour never starts again: its
#: origination or its run ended (``goals.SLOT_SPENT`` and ``goals.RUN_STATES``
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


def _when(stamp: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(stamp))
    except ValueError:
        return None


def reviewers_resting(led: DailyLedger, *, now: datetime | None = None) -> list[str]:
    """Why a mission's change could not be reviewed now: each required
    reviewer whose plan the ledger last heard at a usage limit, or failing to
    sign in, within the window the brief trusts (``LIMIT_FRESH``). An answer
    clears either record, and the hour's other calls ask each plan every
    hour, so this says what is true now; past the window, a mission's own
    review asks again.

    2026-12-09 to 12-12: Claude was at its weekly limit, and every mission
    started then spent its writer, its sandbox and its slot on a change no
    reviewer could judge, then failed at the review."""
    moment = now or datetime.now(timezone.utc)
    limits, sign_in = led.plan_limit(), led.plan_sign_in()
    resting = []
    for name in _g.REQUIRED_REVIEWERS:
        limit = limits.get(name) or {}
        last = _when(limit.get("last_limited_at"))
        if last is not None and moment - last <= LIMIT_FRESH:
            resting.append(
                f"{name} has been at its plan's usage limit since "
                f"{str(limit.get('limited_since'))[:16]} UTC"
            )
            continue
        signing = sign_in.get(name) or {}
        failed = _when(signing.get("last_failed_at"))
        if (
            signing.get("failing_since")
            and failed is not None
            and moment - failed <= LIMIT_FRESH
        ):
            resting.append(
                f"{name} cannot sign in since "
                f"{str(signing.get('failing_since'))[:16]} UTC"
            )
    return resting


def give_back_stranded(led: DailyLedger) -> list[str]:
    """Each goal still open whose last run failed because a model it needed
    could not be reached, and never given back, is given back now, once
    (2026-11-29). A run's give-back is decided when the run ends, and the rule
    for an unreachable model came in on the afternoon of 2026-11-24. A run
    that ended that morning, when the operator's plan ran out of sessions,
    kept its goal with the council for good: gt-8639d9d8ce, GAGOS's own,
    briefed, open and never run again. A goal a writer took is left as it is:
    its work was refused, or a newer goal replaced it.

    A run a usage limit failed is given back even when the goal was given back
    before (2026-12-13, :func:`usage_limited`)."""
    open_now = {t["task_id"] for t in led.tasks(status="open")}
    returned = led.returned_goals()
    stranded = [
        (tid, o)
        for tid, o in led.originations().items()
        if o.get("state") == "run_failed"
        and tid in open_now
        and model_unreachable(o)
        and (tid not in returned or usage_limited(o))
    ]
    for tid, o in stranded:
        led.record_origination(
            tid,
            {
                "state": _g.RETURNED,
                "reason": o.get("reason"),
                "mission_id": o.get("mission_id"),
                "envelope_id": o.get("envelope_id"),
                "slot": o.get("slot"),
            },
        )
        print(
            f"  {tid} is open again for a later slot of the envelope: its mission "
            f"{o.get('mission_id')} failed when a model it needed could not be "
            "reached, and it was not given back for it ("
            + (
                "a usage limit lifts by itself, so such a goal is given back every time"
                if usage_limited(o)
                else "a goal is given back once"
            )
            + "; the slot stays spent)"
        )
    return [tid for tid, _ in stranded]


def runs_hour(
    led: DailyLedger,
    root: Path,
    *,
    region: str,
    envelope=None,
    run=None,
    only: str | None = None,
) -> None:
    """The missions' part of the hour (move A3, 2026-11-13): up to
    MISSIONS_PER_HOUR goals the council deliberated and GAGOS originated are
    run, each approved by the slot it holds in the operator's envelope and
    executed by the council with GAGOS's writer as the worker
    (aios.operations.council_origination.run_gagos_mission). A change the
    council promoted and the reviewer accepted is delivered with the hour's
    work; anything else is withdrawn, and the hour says why. With *only*, that
    one goal's mission and nothing else."""
    if not _g.goals_through_clerk():
        return
    # A goal he cancelled, or GAGOS dropped, keeps its mission's row. It is not
    # run, and takes no other goal's place this hour (audit F1759, 2026-12-23).
    open_now = {t["task_id"] for t in led.tasks(status="open")}
    if only is not None:
        open_now &= {only}
    waiting = [
        (tid, o)
        for tid, o in led.originations().items()
        if tid in open_now
        and o.get("state") == "awaiting_approval"
        and o.get("mission_id")
    ][: _g.MISSIONS_PER_HOUR]
    if not waiting:
        return
    allowed, why = _g.cloud_coding_allowed()
    if not allowed:
        print(f"  missions wait: the '{_g.TASK}' task may not go to the cloud ({why})")
        _g.job_waits(led, only, f"my work may not go to the cloud now ({why})")
        return
    # A mission's change needs every required reviewer (2026-12-08). One that
    # cannot answer now would leave the writer's work, the sandbox's run and
    # the mission unjudged; the goal waits with its slot held instead.
    # Only Claude out: the Codex writer writes and the change waits parked
    # for Claude's review (_g.mission_writer, 2026-12-14).
    resting = reviewers_resting(led)
    model = _g.mission_writer(resting)
    if model is None:
        print(
            "  missions wait: a mission's change needs every required reviewer, "
            f"and {'; '.join(resting)}. None starts until it answers again; each "
            "goal keeps its slot and is not given back"
        )
        _g.job_waits(led, only, "; ".join(resting))
        return
    if resting:
        print(
            f"  missions run with {model}: {'; '.join(resting)}; a change the "
            "sandbox passes is kept for that review"
        )
    head = _g._git(root, "rev-parse", "HEAD")
    if run is None:
        missing = _g.mission_keys_missing()
        if missing:
            print(
                "  missions wait: a run signs its evidence and promotion with keys "
                f"not in the operator's keystore: {', '.join(missing)}"
            )
            _g.job_waits(led, only, "the keys I sign my work with are missing")
            return
        from aios.operations import council_origination

        if envelope is None:
            envelope = _g._envelope_authority()

        def run(task, mission_id, work):
            return council_origination.run_gagos_mission(
                mission_id,
                envelope=envelope,
                runtime_root=config.COUNCIL_RUNTIME_DIR,
                repo_root=root,
                base_commit=head,
                write=work.write,
                verify=work.verify,
                review=work.review,
                bus=_g.cortex_bus(),
            )

    states = {
        "completed": "completed",
        "failed": "run_failed",
        "refused": "run_refused",
    }
    for tid, o in waiting:
        task = led.task(tid)
        work = _g.MissionWork(led, root, head, task, region=region, model=model)
        try:
            outcome = run(task, o["mission_id"], work)
        except Exception as exc:  # said, never hidden; the goal stays with the council
            outcome = {
                "state": "failed",
                "reason": f"the run failed: {type(exc).__name__}: {exc}"[:400],
            }
        state = states.get(outcome.get("state"), "run_failed")
        # A run whose sandbox could not run judged nothing (2026-11-15: its
        # /tmp filled). The goal goes back to open for a later slot, once, and
        # neither the colony's trail nor a skill learns from it.
        # So does a run whose model could not be reached (2026-11-24).
        sandbox_down = work.sandbox_could_not_run()
        unjudged = state == "run_failed" and (
            sandbox_down or model_unreachable(outcome)
        )
        # Once, except for a usage limit, which lifts by itself (2026-12-13).
        limited = unjudged and not sandbox_down and usage_limited(outcome)
        give_back = unjudged and (limited or tid not in led.returned_goals())
        if give_back:
            state = _g.RETURNED
        if state != "completed":
            work.withdraw(
                f"the council's mission {o['mission_id']}: {outcome.get('reason')}"
            )
        _g.colony_trail(
            led,
            tid,
            o["mission_id"],
            work,
            completed=state == "completed",
            judged=not unjudged,
        )
        led.record_origination(
            tid,
            {
                "state": state,
                "reason": outcome.get("reason") or None,
                "mission_id": o["mission_id"],
                "envelope_id": o.get("envelope_id"),
                "slot": o.get("slot"),
            },
        )
        print(
            f"  mission {o['mission_id']} for {tid}: {state}"
            + (f" -- {outcome['reason']}" if outcome.get("reason") else "")
        )
        why = (
            "its sandbox could not run"
            if sandbox_down
            else "a model it needed could not be reached"
        )
        # A goal no writer took (the run failed before any wrote) is open
        # already; it is given back all the same, for the council's next slot.
        if give_back and (
            led.return_task(tid, f"given back: mission {o['mission_id']}: {why}")
            or led.task(tid)["status"] == "open"
        ):
            print(
                f"    {tid} is open again for a later slot of the envelope: {why}, "
                "so the change was never judged ("
                + (
                    "a usage limit lifts by itself, so such a goal is given back "
                    "every time"
                    if limited
                    else "a goal is given back once"
                )
                + "; the slot stays spent)"
            )
        elif unjudged and not give_back:
            print(f"    {tid} is not given back again: it was given back once already")
        # A skill that guided the writers learns how it went, when they wrote
        # and the sandbox judged it.
        if not unjudged:
            _g.skill_outcome(work, completed=state == "completed")
        if state == "completed":
            trajectory = _g.mission_trajectory(work, o, head)
            _g.mission_memory(o)
            _g.mission_skill(work, o, trajectory, head)
