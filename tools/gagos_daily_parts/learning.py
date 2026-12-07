"""What a mission leaves behind: skills, memory, trajectories, trails, self-goals."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Sequence
from aios import config
from aios.maintenance.daily_work import MISSING_TEST, TaskRefused, DailyLedger, digest
from aios.maintenance.sandbox_tests import PASSED, SandboxVerdict
from tools import gagos_daily as _g


def skill_outcome(work, *, completed: bool, record=None) -> None:
    """Each mission skill whose procedure guided the mission's writers
    (2026-11-15) learns how the mission went, through organ 43's lifecycle: a
    completed mission raises its confidence, a written change the sandbox, the
    reviewer or the council refused lowers it. A mission that ended before its
    writers wrote tells the skill nothing."""
    if not work.guided or not work.proposal_ids:
        return
    try:
        updated = (record or _g._record_skill_outcome)(work.guided, success=completed)
    except Exception as exc:  # said; the mission stands as it is
        print(
            f"    skills: the outcome was not recorded -- {type(exc).__name__}: {exc}"[
                :400
            ]
        )
        return
    for skill in updated:
        print(
            f"    skills: {skill.skill_id}@{skill.version} "
            f"{'helped' if completed else 'did not help'} "
            f"(confidence {skill.confidence:.2f}, {skill.state})"
        )


def _record_skill_outcome(*args, **kwargs):
    from aios.operations.mission_learning import record_skill_outcome

    return record_skill_outcome(*args, **kwargs)


def mission_skill(
    work, origination: dict, trajectory, head: str, *, draft=None
) -> None:
    """A captured trajectory becomes a candidate skill (step 14 of the README's
    flow, 2026-11-15; :func:`aios.operations.mission_learning
    .draft_mission_skill`): the mission's own writer drafts the kind of goal
    and how to do it, from the change as its reviewer saw it. A candidate
    only: activating it is the operator's act. A refusal is said and changes
    nothing."""
    if trajectory is None:
        return
    if getattr(work, "guided", None):
        # Its kind already has a skill, which this mission's outcome credited.
        names = ", ".join(f"{g['skill_id']}@{g['version']}" for g in work.guided)
        print(f"    learning: no new skill -- the mission was guided by {names}")
        return
    mission = SimpleNamespace(mission_id=origination["mission_id"])
    try:
        record = (draft or _g._draft_mission_skill)(
            trajectory.trajectory_id,
            runtime_root=config.COUNCIL_RUNTIME_DIR,
            draft=lambda prompt, system: work._ask(
                mission, prompt, system, "the skill's drafter"
            )[0],
            evidence=work.accepted_change(),
            drafted_by=work.model,
            validated_version=head,
        )
    except Exception as exc:  # said, never hidden; the mission stands as it is
        print(f"    learning: no candidate skill -- {type(exc).__name__}: {exc}"[:400])
        return
    print(
        f"    learning: candidate skill {record.skill_id}@{record.version} drafted "
        f"({record.provenance.get('kind', '')[:120]}); the operator's to activate: "
        f"tools/activate_skills.py --activate {record.skill_id}@{record.version}"
    )


def _draft_mission_skill(*args, **kwargs):
    from aios.operations.mission_learning import draft_mission_skill

    return draft_mission_skill(*args, **kwargs)


def mission_memory(origination: dict, *, remember=None) -> None:
    """A mission the council completed is remembered through the Memory
    Authority (organ 18, 2026-11-14;
    :func:`aios.operations.mission_learning.remember_mission`), so the
    council recalls it when a later goal touches the same files. A refusal is
    said and changes nothing: the memory is the mission's afterlife."""
    try:
        record = (remember or _g._remember_mission)(
            origination["mission_id"], runtime_root=config.COUNCIL_RUNTIME_DIR
        )
    except Exception as exc:  # said, never hidden; the mission stands as it is
        print(f"    memory: not remembered -- {type(exc).__name__}: {exc}"[:400])
        return
    print(f"    memory: mission remembered ({record.record_id})")


def _remember_mission(*args, **kwargs):
    from aios.operations.mission_learning import remember_mission

    return remember_mission(*args, **kwargs)


def mission_trajectory(work, origination: dict, head: str, *, capture=None):
    """A mission the council completed becomes the learning service's
    trajectory (2026-11-14; :mod:`aios.operations.mission_learning`): its
    writing, its sandbox and its review as the observations, its evidence
    from the organs' durable stores. A refusal is said and changes nothing:
    the learning is the mission's afterlife, never its outcome. Returns the
    trajectory's record, or None."""
    from aios.domain.learning.contracts import ToolObservation

    def digest(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    rows = work._rows()
    observations = [
        ToolObservation(
            observation_id=f"{r['proposal_id']}:written",
            tool="writer",
            result_digest=digest(r.get("new_text") or ""),
            status="completed" if r.get("new_text") else "failed",
        )
        for r in rows
    ]
    colony = getattr(work, "colony", None)
    if colony is not None and colony.scout != "single":
        observations.append(
            ToolObservation(
                observation_id=f"{origination['mission_id']}:split",
                tool="colony",
                result_digest=digest(json.dumps([p.subtask() for p in colony.parts])),
                status="completed",
            )
        )
    if rows and rows[0].get("sandbox"):
        observations.append(
            ToolObservation(
                observation_id=f"{rows[0]['proposal_id']}:sandbox",
                tool="sandbox",
                result_digest=digest(rows[0]["sandbox"]),
                status="completed"
                if SandboxVerdict.from_json(rows[0]["sandbox"]).outcome == PASSED
                else "failed",
            )
        )
    edits = {r["rel"]: r.get("new_text") or "" for r in rows}
    envelope = origination.get("envelope_id")
    # The writer whose change the mission carries: the local writer's, when
    # its first attempt passed (2026-11-15).
    wrote = getattr(work, "wrote_with", None) or work.model
    provider = (
        "plan"
        if wrote in _g.PLAN_WRITERS
        else "ollama"
        if wrote != work.model
        else "bedrock"
    )
    try:
        record = (capture or _capture_trajectory)(
            origination["mission_id"],
            runtime_root=config.COUNCIL_RUNTIME_DIR,
            observations=observations,
            expert_provider=provider,
            expert_model=wrote,
            project_digest=head,
            context_digest=digest(
                json.dumps([str(work.task["text"]), list(work.task["files"])])
            ),
            proposal_digest=digest(json.dumps(edits, sort_keys=True)),
            human_intervention_ids=(f"envelope:{envelope}",) if envelope else (),
        )
    except Exception as exc:  # said, never hidden; the mission stands as it is
        print(f"    learning: no trajectory -- {type(exc).__name__}: {exc}"[:400])
        return None
    print(f"    learning: trajectory {record.trajectory_id} captured")
    return record


def _capture_trajectory(*args, **kwargs):
    from aios.operations.mission_learning import capture_mission_trajectory

    return capture_mission_trajectory(*args, **kwargs)


def colony_trail(
    led: DailyLedger,
    task_id: str,
    mission_id: str,
    work,
    *,
    completed: bool,
    judged: bool = True,
) -> None:
    """After the council decided a mission the colony worked: the run is
    recorded, and a split it found or reused lays its trail in the swarm's
    pattern memory, a success only when the change was verified in the sandbox,
    accepted by the reviewer and promoted (strong evidence), a failure
    otherwise. A goal worked as one part lays no trail: nothing was split. Nor
    does a run whose sandbox could not run (2026-11-15): it judged nothing, so
    it is recorded ``unjudged``."""
    colony = getattr(work, "colony", None)
    if colony is None:
        return
    led.record_colony(
        task_id,
        mission_id,
        scout=colony.scout,
        parts=[part.files for part in colony.parts],
        pattern_id=colony.pattern_id,
        outcome="completed" if completed else "failed" if judged else "unjudged",
    )
    print(
        f"    the colony for {task_id}: {len(colony.parts)} part(s), "
        + {"reused": "a verified split reused", "fresh": "split by the decomposer"}.get(
            colony.scout, "worked as one part"
        )
    )
    if colony.scout == "single" or work.patterns is None or not judged:
        return
    from aios.core.verification_strength import VerificationStrength

    try:
        work.patterns.record_attempt(
            str(work.task["text"]),
            [part.subtask() for part in colony.parts],
            success=completed,
            strength=VerificationStrength.STRONG,
        )
    except Exception as exc:  # the trail is memory, not the mission: said
        print(f"    the colony's trail was not laid: {type(exc).__name__}: {exc}"[:300])


def _envelope_authority():
    """Organ 9's envelope authority over the capabilities store, under the
    operator's emergency stop."""
    from aios.api.deps import get_emergency_stop
    from aios.application.capabilities.envelope import EnvelopeAuthority

    return EnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


def understanding_hour(root: Path, *, understand=None) -> Any:
    """GAGOS's understanding of itself through organ 28 (2026-11-15, the
    operator: "honestly understand itself first"): its own code, as this hour's
    checkout of master has it, scanned into its passport once per commit and
    read by the council when it plans a mission
    (aios.operations.self_understanding). Nothing leaves the laptop."""
    from aios.operations import self_understanding

    head = _g._git(root, "rev-parse", "HEAD")
    passport, scanned = (understand or self_understanding.understand_self)(root, head)
    stack = passport.architecture_summary.split(";")[0] if passport else "nothing"
    print(
        f"  understanding: GAGOS's own passport at {head[:12]}, "
        f"{'scanned' if scanned else 'as it was'}: {stack}"
    )
    return passport


def knowledge_hour(root: Path, *, ingestor=None) -> dict:
    """GAGOS's own documents kept in its knowledge base (move C, the operator's
    word of 2026-11-13: "GAGOS's own docs"): the README, AGENTS.md,
    HONEST_STATE.md and the architecture docs, as this hour's checkout of master
    has them, where the counter's corrective retrieval reads
    (aios.memory.self_knowledge). Unchanged documents cost a hash; the
    operator's own uploads are never touched; nothing leaves the laptop."""
    from aios.memory import self_knowledge

    if ingestor is None:
        from aios.memory.doc_ingest import DocumentIngestor

        ingestor = DocumentIngestor()
    out = self_knowledge.refresh(root, ingestor=ingestor)
    print(
        f"  knowledge: {len(out['kept']) + len(out['changed'])} of GAGOS's documents "
        f"in its knowledge base ({len(out['changed'])} changed, "
        f"{len(out['removed'])} removed)"
        + (f"; not read: {'; '.join(out['failed'])}" if out["failed"] else "")
    )
    return out


#: How far back GAGOS's self-model reads its own refusals.
SELF_MODEL_DAYS = 7
#: At most this many goals GAGOS takes on itself in one hour (step 2 starts small).
SELF_GOALS_PER_HOUR = 1


def self_goals_hour(
    led: DailyLedger,
    root: Path,
    *,
    envelope=None,
    busy: Sequence[str] | set[str] = (),
) -> list[str]:
    """The goals GAGOS takes on itself from its own gaps (2026-11-24, the
    operator's step 2): findings refused because their file is over the
    whole-file bound, still true on this hour's checkout, inside his live
    mission envelope's folders and kinds -- set as goals, which are applied as
    edits (aios.operations.self_goals). Without a live envelope it takes none
    and says so."""
    from aios.domain.capabilities.envelope import EnvelopeTerms, is_test_file
    from aios.operations import self_goals

    envelope = envelope or _envelope_authority()
    status = envelope.status()
    if not status.get("live"):
        print(
            "  self-goals: none -- no live mission envelope "
            f"({status.get('reason')}), so I take no goals on myself"
        )
        return []

    def digest_now(rel: str) -> str | None:
        try:
            return digest((root / rel).read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            return None

    found = self_goals.candidates(
        led.proposals(status="refused"),
        digest_now=digest_now,
        rules=[r for r in _g.WORK_RULES if r != MISSING_TEST],
    )
    tasks = led.tasks()
    taken: list[str] = []
    skipped: list[str] = []
    for candidate in found:
        if len(taken) >= SELF_GOALS_PER_HOUR:
            break
        name = Path(candidate.rel).name
        if candidate.rel in set(busy):
            skipped.append(f"{name} (my unmerged work touches it)")
            continue
        if not self_goals.within(
            status,
            candidate.rel,
            terms_from=EnvelopeTerms.from_payload,
            is_test=is_test_file,
        ):
            skipped.append(f"{name} (outside the envelope)")
            continue
        if not self_goals.unclaimed(candidate, tasks):
            continue
        size = len((root / candidate.rel).read_bytes().decode("utf-8"))
        text = self_goals.goal_text(candidate, size=size, bound=_g.MAX_FILE_CHARS)
        # The same oracle the goal's text passes on its way to every writer
        # (egress_redact, as the batch sends task["text"]): a narrower check
        # could pass a goal its writer then sees altered.
        if _g.egress_redact(text) != text:
            skipped.append(f"{name} (its words would not reach a writer)")
            continue
        try:
            task_id = led.add_task(
                candidate.rel, text, said_by=f"{self_goals.SAID_BY}, {candidate.marker}"
            )
        except TaskRefused as exc:
            skipped.append(f"{name} ({exc})")
            continue
        taken.append(task_id)
        print(
            f"  self-goals: {task_id} on {name}: {len(candidate.findings)} finding(s) "
            "refused for size, taken on as a goal"
        )
    if not taken:
        print(
            f"  self-goals: none this hour ({len(found)} still-true size refusal(s)"
            + (f"; skipped: {'; '.join(skipped)}" if skipped else "")
            + ")"
        )
    return taken


def consistency_summary(root: Path) -> dict[str, Any] | None:
    """GAGOS's consistency audit of *root*, as ``scripts/consistency_audit.py``
    measures it -- the same module the operator runs by hand, loaded from the
    tree, never a second derivation -- or None when it cannot be run."""
    import importlib.util

    path = root / "scripts" / "consistency_audit.py"
    try:
        spec = importlib.util.spec_from_file_location("gagos_consistency_audit", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        # Its dataclasses resolve their module by name while the class is built.
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
            result = module.audit(module.load(), root)
        finally:
            sys.modules.pop(spec.name, None)
    except Exception:  # noqa: BLE001 - an audit that cannot run is a gap, said
        return None
    return {
        "rows": len(result.rows),
        "covered": len(result.covered),
        "open": [row.id for row in result.open],
        "errors": list(result.errors),
    }


def self_model_hour(
    led: DailyLedger,
    root: Path,
    *,
    now: datetime | None = None,
    readings=None,
    envelope=None,
    consistency: dict[str, Any] | None | bool = True,
) -> Any:
    """GAGOS's own honest list of what it is missing, and whose it is to fix
    (2026-11-24, the operator: "my jarvis which is GAGOS should understand
    itself honestly and then complete itself first"): read from its refusals,
    the files its writers never see, its hour's measures, the aliveness pulse
    and the organ ledger -- no new measurement (aios.operations.self_model)."""
    from aios.operations import self_model

    model = _g.self_model_now(
        led,
        root,
        now=now,
        readings=readings,
        envelope=envelope,
        consistency=consistency,
    )
    for line in self_model.report_lines(model):
        print(f"  {line}")
    return model


def self_model_now(
    led: DailyLedger,
    root: Path,
    *,
    now: datetime | None = None,
    readings=None,
    envelope=None,
    consistency: dict[str, Any] | None | bool = True,
) -> Any:
    """GAGOS's self-model as :func:`self_model_hour` reads it, unprinted: its
    self-critic reads the same gaps (2026-12-07)."""
    from aios.application.observability import aliveness
    from aios.operations import self_model

    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=SELF_MODEL_DAYS)).isoformat()
    if readings is None:
        readings = aliveness.pulse(Path(config.DATA_DIR), now=now)
    envelope = envelope or _envelope_authority()
    if consistency is True:
        consistency = consistency_summary(root)
    model = self_model.compose(
        self_model.friction_gaps(led.friction(since), days=SELF_MODEL_DAYS),
        self_model.withheld_gaps(led.writer_withholdings(since), days=SELF_MODEL_DAYS),
        self_model.measure_gaps(self_model.latest_measures(led)),
        self_model.dormant_gaps(
            readings,
            turn_events=aliveness.TURN,
            mission=aliveness.MISSION,
            mission_envelope_live=bool(envelope.status().get("live")),
        ),
        self_model.organ_gaps(
            self_model.organ_ledger(
                root / ".aios" / "state" / "ORGAN_GREEN_LEDGER.json"
            )
        ),
        self_model.consistency_gaps(consistency or None),
    )
    return model


def governance_hour(
    led: DailyLedger, *, now: datetime | None = None, store=None
) -> list:
    """The friction GAGOS keeps meeting, proposed to organ 46 as governance
    lessons (the operator's word of 2026-11-15, "yes on organ46";
    :mod:`aios.operations.governance_lessons`): from the ledger's own refusals,
    with no model, each recurring friction once. A lesson is a proposal only:
    drafting an amendment from it, and ratifying one, are the operator's."""
    from aios.operations import governance_lessons as gl

    now = now or datetime.now(timezone.utc)
    rows = led.friction(since=(now - timedelta(days=gl.WINDOW_DAYS)).isoformat())
    outcomes = gl.propose_lessons(rows, now=now, store=store)
    if not outcomes:
        print("  governance: no friction recurred enough to propose a lesson")
    for found, outcome in outcomes:
        lesson = found.friction.lesson_id
        line = (
            f"lesson {lesson} proposed to organ 46"
            if outcome == "proposed"
            else f"{lesson}: {outcome}"
        )
        print(
            f"  governance: {line} ({found.friction.problem_class}, "
            f"{found.count} in {gl.WINDOW_DAYS} days)"
        )
    return outcomes
