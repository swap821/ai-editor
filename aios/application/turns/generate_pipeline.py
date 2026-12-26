"""Application-owned agentic generation turn pipeline.

The HTTP route validates the request, prepares server-owned approval state, and
injects the runtime snapshot. This handler owns the generation lifecycle and
legacy SSE-compatible tool/verification stream so orchestration is dispatched
through TurnCoordinator rather than remaining as a route-local nested function.
"""

from __future__ import annotations

import json
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from functools import partial
from importlib import import_module
from typing import Any, Callable, Iterator, Optional

from fastapi import HTTPException

from aios.application.capabilities.authority import CapabilityAuthority, CapabilityError
from aios.application.intelligence.gateway import (
    GovernedAdvisoryCompletionClient,
    complete_compatibility_intelligence_request,
    stream_structured_intelligence_request,
)
from aios.agents.reflection_agent import ReflectionAgent
from aios.core.alignment import AlignmentInterpreter
from aios.core import turn_failures
from aios.core.llm import LLMError
from aios.core.model_selector import supports_tool_protocol
from aios.application.memory.about_operator import about_operator, as_prompt
from aios.application.turns.one_conversation import (
    WorkDone,
    chat_so_far,
    readers_of_the_chat,
    refers_back,
    remember_work,
    without_secrets,
)
from aios.application.turns.crag_model_calls import crag_model_calls
from aios.application.turns.local_turn_stop import local_stop_checkpoint
from aios.application.turns.task_scope import task_scope_guidance
from aios.application.turns.turn_context import TurnContext
from aios.application.turns.turn_coordinator import RuntimeDeps
from aios.domain.capabilities.contracts import Capability
from aios.domain.intelligence.representative_context import (
    RepresentativeContextReceiptV1,
)
from aios.domain.intelligence.local_work import (
    LOCAL_WORK_CONTRACT,
    LOCAL_WORK_ROUTE,
    requests_list_from_supplied_items,
    requests_reply_without_tools,
)
from aios.infrastructure.identity.sqlite_store import credential_digest
from aios.memory.embeddings import cached_embedding_loads
from aios.memory.skills import scoped_skill_attempt, scoped_skill_reuse

_LIVE_NAMES = (
    "CanonicalEvent",
    "CanonicalEventType",
    "CapabilityError",
    "EventPhase",
    "MistakeMemory",
    "Planner",
    "PlannerError",
    "PolicyBrokerError",
    "ToolAgent",
    "TrustLevel",
    "VerificationStrength",
    "Zone",
    "_AUTO_IDS",
    "_STEP_EVENTS",
    "_active_route",
    "_generate_action_envelope",
    "_generate_capability_binding",
    "_calibrate_default_confidence",
    "_cortex_bus",
    "_index_turn",
    "_latest_user",
    "_make_confirm_hook",
    "_make_failure_hook",
    "_message_context_chars",
    "_messages_have_images",
    "_recall_facts",
    "_recall_lessons",
    "_recall_memory",
    "_recall_pending_commands",
    "_recall_self_model",
    "_recall_skills",
    "_record_episode",
    "_route_metrics",
    "_self_model_handler",
    "_sse_writer",
    "_select_chat_client",
    "_to_chat_messages",
    "_validate_generate_action_payload",
    "_verify_target_keys",
    "_workflow_step",
    "apply_user_corrections",
    "confidence_gate",
    "config",
    "extract_candidates",
    "infer_task",
    "log_action",
    "logger",
    "meets_promotion_floor",
    "plan_to_prompt_block",
    "router",
    "serialize_plan",
    "strength_from_text",
    "task_signature",
    "telemetry",
    "turn_state",
)


def _similar_task_baseline(authority: Any) -> Callable[[str], Optional[float]]:
    """A lesson's baseline for the negative-transfer quarantine (plan Phase 6d):
    the verified success rate of similar past tasks -- the planner's own
    evidence. None (too few similar tasks) leaves the lesson unassessed."""

    def baseline(text: str) -> Optional[float]:
        try:
            evidence = authority.development_success_rate(text)
        except Exception:  # noqa: BLE001 - no baseline, not assessed
            return None
        rate = getattr(evidence, "success_rate", None)
        if rate is None or not 0.0 < float(rate) < 1.0:
            return None
        return float(rate)

    return baseline


def _refresh_main_bindings() -> None:
    """Refresh mutable API seams so test/runtime overrides remain authoritative."""
    api_main = import_module("aios.api.main")
    namespace = globals()
    for name in _LIVE_NAMES:
        namespace[name] = getattr(api_main, name)


def _mine_curriculum(curriculum: Any, development: Any) -> None:
    """Turn this turn's development evidence into curriculum proposals.

    Fail-open by construction: every failure path logs and returns. The turn
    has already produced its answer by the time this runs, and a chat that
    broke because curriculum mining raised would be a learning feature
    damaging the product it is meant to improve.

    The duration is logged rather than trusted. This is the only learning step
    that runs INSIDE a turn, so its cost is paid by a user waiting, and "it is
    probably cheap" is how a 200ms tax becomes permanent and unmeasured.
    """
    # Imported locally rather than relying on the module-global `config` and
    # `logger`, which this module does not import -- they are injected by
    # `_refresh_main_bindings()` at call time. Depending on that ordering would
    # make this helper work only when called from inside `stream_generate`.
    from aios import config as _config
    from aios.logging_config import get_logger

    log = get_logger(__name__)
    started = time.monotonic()
    try:
        from aios.memory.curriculum_miner import CurriculumMiner

        miner = CurriculumMiner()
        proposals = miner.mine_from_development(
            max_proposals=_config.CURRICULUM_MINING_MAX_PER_TURN
        )
    except Exception as exc:  # noqa: BLE001 - mining must never break a turn
        log.warning("Curriculum mining failed", exc_info=exc)
        return
    elapsed_ms = int((time.monotonic() - started) * 1000)
    if proposals:
        log.info(
            "Curriculum mining proposed %d task(s) in %dms",
            len(proposals),
            elapsed_ms,
        )
    elif elapsed_ms > 250:
        # Nothing proposed AND slow is the combination worth knowing about:
        # a tax with no return.
        log.info("Curriculum mining proposed nothing in %dms", elapsed_ms)
    _record_proposals(proposals, elapsed_ms)


def _record_proposals(proposals: list, elapsed_ms: int) -> None:
    """Write proposals somewhere a human can actually read them.

    The miner's whole contract is that it SUGGESTS and somebody else accepts.
    Until this existed the suggestion went to a log line saying how many there
    were, so nothing a person could accept ever left the process -- a proposal
    nobody can see is not a proposal, and the authority boundary it was
    protecting had nothing on the other side of it.

    Appending, never rewriting, for the same reason the learning journal is
    append-only: a proposal that was made and then withdrawn by a later run is
    a different fact from one that was never made.

    Fail-open like everything else on this path. A turn must not break because
    a log file is unwritable.
    """
    if not proposals:
        return
    import json as _json
    from datetime import datetime, timezone
    from pathlib import Path

    from aios import config as _config
    from aios.logging_config import get_logger

    try:
        path = (
            Path(_config.PROJECT_ROOT)
            / ".aios"
            / "audit"
            / "curriculum-proposals.jsonl"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        # Every turn mines the same ones again until somebody accepts them: once
        # is enough to read (audit F0497).
        known = (
            path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        )
        proposals = [p for p in proposals if f'"{p.fingerprint}"' not in known]
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with path.open("a", encoding="utf-8") as fh:
            for proposal in proposals:
                fh.write(
                    _json.dumps(
                        {
                            "ts": stamp,
                            "mining_ms": elapsed_ms,
                            "skill_name": proposal.skill_name,
                            "level": proposal.level,
                            "prompt": proposal.prompt,
                            "rationale": proposal.rationale,
                            "held_out": proposal.held_out,
                            "fingerprint": proposal.fingerprint,
                            "accepted": False,
                        },
                        ensure_ascii=False,
                    )
                    + chr(10)
                )
    except Exception as exc:  # noqa: BLE001 - recording must never break a turn
        get_logger(__name__).warning("Curriculum proposals unrecorded", exc_info=exc)


def resolve_generate_approvals(
    tokens: list[str],
    capabilities: CapabilityAuthority,
    *,
    explicit_local_only: bool,
) -> tuple[list[tuple[str, Capability]], bool]:
    """Inspect the server approval bindings before any prompt-dependent preparation."""
    try:
        approvals = [(token, capabilities.inspect(token)) for token in tokens]
    except CapabilityError as exc:
        raise HTTPException(
            status_code=400, detail=f"invalid approval token: {exc}"
        ) from exc
    local_approval_count = sum(
        1
        for _, capability in approvals
        if capability.binding.route == LOCAL_WORK_ROUTE
        and capability.binding.contract_digest == LOCAL_WORK_CONTRACT
    )
    local_only = bool(explicit_local_only or local_approval_count)
    if local_only and local_approval_count != len(approvals):
        raise HTTPException(
            status_code=400,
            detail="This approval belongs to a different Work routing mode",
        )
    return approvals, local_only


def prepare_generate_state(context: TurnContext, runtime: RuntimeDeps) -> None:
    """Prepare server-owned generation state synchronously before streaming."""
    _refresh_main_bindings()
    local_only = runtime.extra["local_only"]
    with cached_embedding_loads() if local_only else nullcontext():
        _prepare_generation_state(
            context, runtime, runtime.extra["generate_approvals"], local_only
        )


def _prepare_generation_state(
    context: TurnContext,
    runtime: RuntimeDeps,
    approvals: list[tuple[str, Capability]],
    local_only: bool,
) -> None:
    extra = runtime.extra
    req = extra["request_model"]
    request = extra["http_request"]
    principal = extra["principal"]
    client = runtime.chat_client
    user_text = context.directive
    chat_messages = _to_chat_messages(req.messages)
    session_id = context.session_id
    approval_route = LOCAL_WORK_ROUTE if local_only else "/api/generate"
    capabilities = extra["capabilities"]
    reply_only = (
        bool(extra.get("local_only"))
        and not req.approval_tokens
        and (
            requests_reply_without_tools(user_text)
            or (
                len(chat_messages) == 1
                and req.scope_root is None
                and not _messages_have_images(req.messages)
                and requests_list_from_supplied_items(user_text)
            )
        )
    )
    continue_local_conversation = (
        local_only
        and req.continue_local_conversation
        and runtime.memory_authority is not None
        and len(req.messages) == 1
        and len(chat_messages) == 1
        and chat_messages[0].get("role") == "user"
    )
    if continue_local_conversation and not req.approval_tokens:
        chat_messages = [
            *runtime.memory_authority.local_conversation_history(session_id),
            *chat_messages,
        ]
    # Routing signals the words cannot carry: an image is either attached or it
    # is not, and a 200k-character history is a long-context problem whatever
    # the last message asks for. Passing only `user_text` left `vision` and
    # `long_context` unreachable in production even once the classifier could
    # produce them -- the same declared-but-unreachable defect, one layer up.
    task = infer_task(
        user_text,
        has_images=_messages_have_images(req.messages),
        context_chars=_message_context_chars(req.messages),
    )
    # A FRESH turn a compiled reflex will serve consults no model at all (the
    # One Law; operator decision 2026-10-25). It is matched once, here, before
    # routing: the route is then ranked deterministically (the LLM picker only
    # PREFERS among the same policy-allowed candidates), and the stream skips
    # interpretation the way it already skips the plan stage. Measured
    # 2026-10-21: a reflex-served turn still made two model calls -- the
    # picker and the interpreter -- before anything checked for a reflex.
    # An approval resume is not a fresh turn and keeps the full front door.
    reflex_match = None
    reflex_checked = reply_only
    if (
        user_text
        and not reply_only
        and not req.approval_tokens
        and runtime.cerebellum is not None
    ):
        reflex_checked = True
        try:
            reflex_match = runtime.cerebellum.match(
                user_text, principal=str(principal.principal_id)
            )
        except Exception as exc:  # noqa: BLE001 - the reflex is advisory, never fatal
            logger.warning("Cerebellum match failed", exc_info=exc)
            reflex_match = None
    if local_only:
        requested_model = req.model_id
        model = config.LLM_MODEL
        if requested_model and requested_model not in _AUTO_IDS:
            if not requested_model.startswith("ollama."):
                raise HTTPException(
                    status_code=422,
                    detail="Local-only Work cannot select a cloud model",
                )
            model = requested_model.removeprefix("ollama.")
        if not model or not supports_tool_protocol(model):
            raise HTTPException(
                status_code=422,
                detail="Local-only Work requires a tool-capable Ollama model",
            )
        try:
            chat_client = client.for_local_work(model)
            chat_client.require_local_model(model)
        except LLMError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    else:
        chat_client, model = _select_chat_client(
            req.model_id,
            client,
            runtime.bedrock,
            gemini=runtime.gemini,
            openai=runtime.openai_client,
            anthropic=runtime.anthropic_client,
            vertex_maas=runtime.vertex_maas_client,
            task=task,
            metrics=_route_metrics(runtime.development, req.model_id),
            calibration_weight=config.ROUTER_CALIBRATION_WEIGHT,
            data_classification=context.data_classification,
            picker_gate=lambda pick: complete_compatibility_intelligence_request(
                request_id=f"{context.turn_id}:route-pick",
                target="local",
                model_call=pick,
                emergency_stop=extra["emergency_stop"],
            ),
            **({"llm_picker": False} if reflex_match is not None else {}),
        )

    def active() -> tuple[str, str]:
        """The provider and model that serve now; it changes when one fails."""
        return _active_route(
            chat_client,
            runtime.bedrock,
            runtime.gemini,
            model,
            openai=runtime.openai_client,
            anthropic=runtime.anthropic_client,
            vertex_maas=runtime.vertex_maas_client,
        )

    provider, model = active()
    # "write it" means what was said in the chat before, and goes only to brains
    # that may read it. A resumed turn already carries its context, Local-only its
    # own.
    earlier: list[dict[str, str]] = []
    if (
        refers_back(user_text)
        and not local_only
        and not req.approval_tokens
        and runtime.memory_authority is not None
        and [message.get("role") for message in chat_messages] == ["user"]
    ):
        readers = readers_of_the_chat(chat_client, provider=provider, model=model)
        if readers is not None:
            earlier = chat_so_far(runtime.memory_authority, session_id)
        if earlier:
            chat_client = readers
            chat_messages = [*earlier, *chat_messages]
            provider, model = active()

    def route_meta() -> dict[str, Any]:
        provider, served_model = active()
        return {
            "provider": provider,
            "model": served_model,
            "privacy": "local" if provider == router.PROVIDER_OLLAMA else "cloud",
            "task": task,
            "auto": not local_only and req.model_id in _AUTO_IDS,
            **({"localOnly": True} if local_only else {}),
            "turn_id": context.turn_id,
            "mode": context.mode.value,
        }

    runtime.compactor.touch_working_session(session_id)
    if req.approved_commands or req.approved_edits or req.approved_creations:
        raise HTTPException(
            status_code=400,
            detail="raw approved payloads are not accepted; use server-issued approvalTokens",
        )
    broker = extra["broker"]
    approved_commands: list[str] = []
    approved_edits: list[dict[str, Any]] = []
    approved_creations: list[dict[str, Any]] = []
    approval_requests = []
    try:
        for token, capability in approvals:
            payload = _validate_generate_action_payload(
                capability.binding.action_type,
                capability.action_payload,
            )
            binding_policy = (
                {"local_only": True}
                if capability.binding.contract_digest == LOCAL_WORK_CONTRACT
                else {}
            )
            expected = _generate_capability_binding(
                principal,
                capability.binding.action_type,
                payload,
                **binding_policy,
            )
            envelope = _generate_action_envelope(
                principal,
                request,
                capability.binding.action_type,
                payload,
                **binding_policy,
            )
            # Preserve request-time validation while leaving the token available
            # if a later advisory or governed-context gate prevents execution.
            capabilities.validate_redemption(token, expected)
            approval_requests.append((token, capability, expected, envelope))
    except (CapabilityError, PolicyBrokerError, KeyError) as exc:
        raise HTTPException(
            status_code=400, detail=f"invalid approval token: {exc}"
        ) from exc

    def redeem_generate_approvals() -> tuple[
        list[dict[str, Any]] | None, tuple[str, ...]
    ]:
        redeemed: list[Capability] = []
        for token, capability, binding, envelope in approval_requests:
            local_stop_checkpoint()
            decision = broker.submit(
                envelope, capability_token=token, capability_binding=binding
            )
            proof = decision.consumed_capability_proof
            if (
                not decision.allowed
                or proof is None
                or proof.capability_id != capability.capability_id
            ):
                raise PolicyBrokerError("generate capability was not authorised")
            redeemed.append(capability)
            if capability.binding.action_type == "command":
                runtime.executor.reset_sensitive_actions(session_id)
        # A single redeemed approval can resume its own pause. A batch of
        # explicit approvals applies only those decisions, with no shared tail.
        continuation = (
            turn_state.take(
                session_id, approval_digest=credential_digest(approvals[0][0])
            )
            if len(redeemed) == 1
            else None
        )
        resume_tail = continuation.tail if continuation is not None else None
        carried = (
            capabilities.continuation_grants(
                continuation.grant_ids, session_id=session_id, route=approval_route
            )
            if continuation is not None and continuation.grant_ids
            else []
        )
        constitution = principal.constitution_digest or None
        grants = [
            cap for cap in carried if cap.binding.constitution_digest == constitution
        ]
        grants.extend(redeemed)
        for capability in grants:
            exact_payload = _validate_generate_action_payload(
                capability.binding.action_type,
                capability.action_payload,
            )
            if capability.binding.action_type == "command":
                approved_commands.append(str(exact_payload["command"]))
            elif capability.binding.action_type == "edit":
                approved_edits.append(exact_payload)
            elif capability.binding.action_type == "create":
                approved_creations.append(exact_payload)
        return resume_tail, tuple(capability.capability_id for capability in grants)

    def issue_generate_capability(action_type: str, payload: dict[str, Any]) -> str:
        binding_policy = {"local_only": True} if local_only else {}
        binding = _generate_capability_binding(
            principal, action_type, payload, **binding_policy
        )
        decision = broker.submit(
            _generate_action_envelope(
                principal, request, action_type, payload, **binding_policy
            ),
            capability_binding=binding,
            issue_capability=True,
        )
        if not decision.approval_token:
            raise PolicyBrokerError("generate capability issuance returned no token")
        return decision.approval_token

    alignment_interpreter = None if reply_only else runtime.alignment_interpreter
    if (
        isinstance(alignment_interpreter, AlignmentInterpreter)
        and alignment_interpreter.llm is not None
    ):
        alignment_interpreter = AlignmentInterpreter(
            GovernedAdvisoryCompletionClient(
                chat_client if local_only else alignment_interpreter.llm,
                request_id=f"{context.turn_id}:alignment",
                operator_identity_digest=credential_digest(principal.principal_id),
                constitution_digest=str(principal.constitution_digest or ""),
                target="local",
                desired_outcome="bounded advisory alignment",
                context_store=runtime.extra["representative_context_store"],
                emergency_stop=runtime.extra["emergency_stop"],
            )
        )
    reflector = runtime.reflector
    if isinstance(reflector, ReflectionAgent) and reflector.llm is not None:
        reflector = ReflectionAgent(
            GovernedAdvisoryCompletionClient(
                chat_client if local_only else reflector.llm,
                request_id=f"{context.turn_id}:reflection",
                operator_identity_digest=credential_digest(principal.principal_id),
                constitution_digest=str(principal.constitution_digest or ""),
                target="local",
                desired_outcome="bounded advisory reflection",
                context_store=runtime.extra["representative_context_store"],
                emergency_stop=runtime.extra["emergency_stop"],
            ),
            mistakes=reflector.mistakes,
            memory_authority=reflector.memory_authority,
        )
    if isinstance(reflector, ReflectionAgent):
        # Plan Phase 4c: this turn's lessons are its principal's.
        reflector = reflector.bound_to(str(principal.principal_id))

    planner_llm = GovernedAdvisoryCompletionClient(
        chat_client if local_only else runtime.planner_llm,
        request_id=f"{context.turn_id}:planner",
        operator_identity_digest=credential_digest(principal.principal_id),
        constitution_digest=str(principal.constitution_digest or ""),
        target="local",
        context_store=runtime.extra["representative_context_store"],
        emergency_stop=runtime.extra["emergency_stop"],
    )

    crag_judge, crag_cloud_source = crag_model_calls(
        turn_id=context.turn_id,
        principal=principal,
        local_provider=chat_client if local_only else runtime.llm_client,
        # The registry's first configured cloud brain (2026-11-09: "gemini
        # or bedrock" here, a different pick in each side job).
        cloud_provider=None
        if local_only
        else (_side_job_cloud(runtime) or (None, None))[1],
        context_store=runtime.extra["representative_context_store"],
        emergency_stop=runtime.extra["emergency_stop"],
    )

    runtime.extra["generate_state"] = {
        "_issue_generate_capability": issue_generate_capability,
        "_route_meta": route_meta,
        "alignment_evaluation": runtime.alignment_evaluation,
        "alignment_interpreter": alignment_interpreter,
        "anthropic_client": runtime.anthropic_client,
        "approved_commands": approved_commands,
        "approved_creations": approved_creations,
        "approved_edits": approved_edits,
        "autonomy": runtime.autonomy,
        "bedrock": runtime.bedrock,
        "redeem_generate_approvals": redeem_generate_approvals,
        "cerebellum": None if reply_only else runtime.cerebellum,
        "reflex_match": reflex_match,
        "reflex_checked": reflex_checked,
        "chat_client": chat_client,
        "chat_messages": chat_messages,
        "earlier": earlier,
        "continue_local_conversation": continue_local_conversation,
        "consolidator": runtime.consolidator,
        "crag_cloud_source": crag_cloud_source,
        "crag_judge": None if reply_only else crag_judge,
        "conversation_state": runtime.conversation_state,
        "curriculum": runtime.curriculum,
        "development": runtime.development,
        "executor": runtime.executor,
        "facts": runtime.facts,
        "gemini": runtime.gemini,
        "indexer": runtime.indexer,
        "mistakes": runtime.mistakes,
        "model": model,
        "local_only": local_only,
        "reply_only": reply_only,
        "native_planner": runtime.native_planner,
        "openai_client": runtime.openai_client,
        "planner_llm": planner_llm,
        "reflector": reflector,
        "req": req,
        "session_id": session_id,
        "skills": runtime.skills,
        "snapshot": runtime.snapshot,
        "swarm_patterns": runtime.swarm_patterns,
        "task": task,
        "user_text": user_text,
        "compactor": runtime.compactor,
        "constitution_digest": str(principal.constitution_digest or ""),
        "emergency_stop": runtime.extra["emergency_stop"],
        "operator_identity_digest": credential_digest(principal.principal_id),
        "representative_context_store": runtime.extra["representative_context_store"],
        # Plan Phase 4c: whose turn this is. Every learned read and write
        # below is for this principal only.
        "principal_id": str(principal.principal_id),
    }


from aios.application.governance.emergency_stop import (
    halt_requires_stop as _halt_requires_stop,
)
from aios.application.governance.emergency_stop import (
    record_turn_incomplete_if_revoked as _record_turn_incomplete_if_revoked,
)


def profile_allows_cloud_burst() -> bool:
    """The active runtime profile's word on the swarm's cloud burst
    (``swarm_cloud_burst`` in ``aios/runtime/profiles.json``: only the
    ``autonomous`` profile allows it). Part of the one law since 2026-11-10;
    an unreadable profile allows nothing."""
    try:
        from aios.api.deps import get_policy_kernel

        return bool(get_policy_kernel().active_runtime_profile().swarm_cloud_burst)
    except Exception:  # noqa: BLE001 - fail closed: no profile, no burst
        return False


def _swarm_events(
    make_agent: Any,
    messages: list[dict[str, Any]],
    *,
    cloud_factory: Any,
    cloud_provider: Optional[str],
    target: str,
    swarm_patterns: Any,
    task: str,
) -> Iterator[dict[str, Any]]:
    """The ant colony for one governed turn, each caste leg a worker the Worker
    Foundry admits (aios/application/workers/swarm_foundry.py).

    Worker legs run side by side on a cloud or plan brain
    (``SWARM_CLOUD_CONCURRENCY``) and one at a time on the local one.
    """
    from aios import config
    from aios.agents.swarm import run_swarm
    from aios.api.deps import get_swarm_foundry
    from aios.core import router
    from aios.core.model_selector import _normalise_task
    from aios.core.router_wiring import _router_policy

    foundry = get_swarm_foundry()
    mission = foundry.mission()
    concurrency = (
        max(config.SWARM_WORKER_CONCURRENCY, config.SWARM_CLOUD_CONCURRENCY)
        if target == "cloud"
        else config.SWARM_WORKER_CONCURRENCY
    )
    # Cloud burst is decided by the one law alone (2026-11-10): the active
    # runtime profile must allow the swarm's burst, and the egress law
    # (constitution within that profile, aios/policy/egress.py) must let this
    # task leave the machine, decided by the router's own gate. Until
    # 2026-11-09 a switch of its own (AIOS_SWARM_CLOUD_BURST) alone sent a leg
    # to the cloud; until 2026-11-10 that switch was still needed beside the
    # law, while the profile's own word on the burst was reported and never
    # read. The switch is retired; the profile decides.
    burst = False
    if cloud_factory is not None and cloud_provider and profile_allows_cloud_burst():
        spec = router.provider_spec(cloud_provider)
        burst = router.policy_allows(
            _router_policy(),
            _normalise_task(task),
            router.Provider(
                name=spec.name,
                privacy=spec.privacy,
                cost=spec.cost,
                available=True,
                models=(),
            ),
        )
    return run_swarm(
        make_agent,
        messages,
        worker_concurrency=concurrency,
        pattern_memory=swarm_patterns,
        cloud_burst=burst,
        make_cloud_agent=cloud_factory,
        cloud_provider=cloud_provider,
        admit=lambda role, tools, run: foundry.admit(
            mission, role, run, allowed_tools=tuple(tools)
        ),
    )


def _side_job_cloud(runtime: RuntimeDeps) -> Optional[tuple[str, Any]]:
    """The cloud brain a side job of this turn uses, as every side job takes it
    (:func:`aios.core.router_wiring.first_cloud_brain`)."""
    from aios.core.router_wiring import side_job_cloud

    return side_job_cloud(
        runtime.llm_client,
        runtime.bedrock,
        runtime.gemini,
        openai=runtime.openai_client,
        anthropic=runtime.anthropic_client,
        vertex_maas=runtime.vertex_maas_client,
    )


def _done_payload(model_produced_output: bool, served: dict[str, Any]) -> dict:
    """Whether the model answered this turn, and which one did. A harness
    tells a measured turn from one no provider served by these, not by the
    swarm-only ``cloud_route`` frame: organ 44's golden runner filed every
    single-agent turn that ended without verification as unreached, then
    retried it, so a model's failure could be voided or turned into a pass
    (2026-11-22). The served id is the router's own prefix and the model that
    actually answered (the failover client's route at the end of the turn).
    """
    from aios.core.router import provider_spec

    provider = str(served.get("provider") or "")
    model = str(served.get("model") or "")
    try:
        served_model_id = provider_spec(provider).prefix + model if model else ""
    except KeyError:
        served_model_id = ""
    return {
        "model_produced_output": bool(model_produced_output),
        "served_model_id": served_model_id,
    }


def stream_generate(context: TurnContext, runtime: RuntimeDeps) -> Iterator[str]:
    """Run one agentic generation turn from an injected immutable runtime snapshot."""
    _refresh_main_bindings()
    state = runtime.extra.get("generate_state")
    if not isinstance(state, dict):
        raise RuntimeError("generate handler runtime snapshot is missing")

    source = _stream_generate(context, runtime, state)
    if not state["local_only"]:
        yield from source
        return

    # ASGI may advance successive frames on different threads. Keep the
    # encoder policy active only while the generation code is running.
    try:
        while True:
            with cached_embedding_loads():
                try:
                    frame = next(source)
                except StopIteration:
                    return
            yield frame
    finally:
        with cached_embedding_loads():
            source.close()


def _stream_generate(
    context: TurnContext,
    runtime: RuntimeDeps,
    state: dict[str, Any],
) -> Iterator[str]:
    ctx = context
    _issue_generate_capability = state["_issue_generate_capability"]
    _route_meta = state["_route_meta"]
    alignment_evaluation = state["alignment_evaluation"]
    alignment_interpreter = state["alignment_interpreter"]
    anthropic_client = state["anthropic_client"]
    approved_commands = state["approved_commands"]
    approved_creations = state["approved_creations"]
    approved_edits = state["approved_edits"]
    autonomy = state["autonomy"]
    bedrock = state["bedrock"]
    grant_ids: tuple[str, ...] = ()
    cerebellum = state["cerebellum"]
    chat_client = state["chat_client"]
    chat_messages = state["chat_messages"]
    earlier = state["earlier"]
    consolidator = state["consolidator"]
    crag_cloud_source = state["crag_cloud_source"]
    crag_judge = state["crag_judge"]
    conversation_state = state["conversation_state"]
    curriculum = state["curriculum"]
    development = state["development"]
    executor = state["executor"]
    facts = state["facts"]
    gemini = state["gemini"]
    indexer = state["indexer"]
    mistakes = state["mistakes"]
    model = state["model"]
    local_only = state["local_only"]
    reply_only = state["reply_only"]
    native_planner = state["native_planner"]
    openai_client = state["openai_client"]
    planner_llm = state["planner_llm"]
    reflector = state["reflector"]
    req = state["req"]
    resume_tail = None
    session_id = state["session_id"]
    skills = state["skills"]
    snapshot = state["snapshot"]
    swarm_patterns = state["swarm_patterns"]
    task = state["task"]
    user_text = state["user_text"]
    compactor = state["compactor"]
    principal_id = state["principal_id"]
    constitution_digest = state["constitution_digest"]
    emergency_stop = state["emergency_stop"]
    operator_identity_digest = state["operator_identity_digest"]
    representative_context_store = state["representative_context_store"]
    sse = _sse_writer(ctx.turn_id)
    yield sse(
        "turn.started",
        {
            "mode": ctx.mode.value,
            **({"localOnly": True} if local_only else {}),
            **({"stopSupported": True} if runtime.extra.get("local_turn_stop") else {}),
        },
    )
    if not user_text:
        yield sse("error", {"text": "No user message provided."})
        return

    def advisory_end() -> str:
        if req.approval_tokens:
            return sse(
                "error",
                {
                    "code": "approval_deferred",
                    "text": "Clarification is needed before the approved action can run.",
                },
            )
        return sse("done", {})

    # Telemetry (Phase 1 lap-counter, roadmap SS1): observation-only, never
    # gates or blocks a turn (record_run fails open). `_dispatch_path` starts
    # at the worst-case honest default and is only ever UPGRADED to a more
    # specific value once a real event proves it (playbook/native-plan
    # replay) -- so a turn that never emits one of those events is
    # correctly counted as `llm` (or `refused_offline` under the offline
    # guard). `_max_zone` is a coarse approximation (see scoping notes):
    # it starts GREEN and is only ever raised, never lowered, toward the
    # worst zone actually observed this turn.
    _turn_started = time.perf_counter()
    _dispatch_path = (
        telemetry.DISPATCH_REFUSED_OFFLINE
        if config.OFFLINE_MODE
        else telemetry.DISPATCH_LLM
    )
    _max_zone = Zone.GREEN.value
    _ZONE_RANK = {Zone.GREEN.value: 0, Zone.YELLOW.value: 1, Zone.RED.value: 2}

    def _bump_zone(new_zone: str) -> None:
        nonlocal _max_zone
        if _ZONE_RANK.get(new_zone, 0) > _ZONE_RANK.get(_max_zone, 0):
            _max_zone = new_zone

    def _record_telemetry(verified_outcome: str) -> None:
        provider, served_model = _active_route(
            chat_client,
            bedrock,
            gemini,
            model,
            openai=openai_client,
            anthropic=anthropic_client,
            vertex_maas=runtime.vertex_maas_client,
        )
        telemetry.record_run(
            session_id=session_id,
            task_signature=task_signature(user_text),
            dispatch_path=_dispatch_path,
            provider=provider,
            model=served_model,
            verified_outcome=verified_outcome,
            latency_ms=round((time.perf_counter() - _turn_started) * 1000),
            max_zone=_max_zone,
        )

    # The ACTIVE BRAIN for this turn: which provider/model served it + a privacy
    # indicator, so the UI can show the voyaging mind's current brain. Emitted
    # LAZILY — only once a model has actually served (the first text/tool_call/
    # code), and again whenever a mid-loop failover switches the serving model —
    # so the badge names the model that did the work, never a ranked-but-
    # uninvocable primary that silently failed over. A `FailoverChatClient` only
    # knows which candidate served AFTER its first `chat()` returns; announcing
    # before that would advertise the cascade head, which may not be invocable.
    # Purely informational; the cage decides regardless.
    announced_route: Optional[tuple[str, str]] = None

    def _route_frame() -> Optional[str]:
        nonlocal announced_route
        p, m = _active_route(
            chat_client,
            bedrock,
            gemini,
            model,
            openai=openai_client,
            anthropic=anthropic_client,
            vertex_maas=runtime.vertex_maas_client,
        )
        if (p, m) == announced_route:
            return None  # unchanged since the last announcement — don't repeat
        announced_route = (p, m)
        return sse(
            "route",
            {
                "provider": p,
                "model": m,
                "privacy": "local" if p == router.PROVIDER_OLLAMA else "cloud",
                "task": task,
                "auto": not local_only and req.model_id in _AUTO_IDS,
                **({"localOnly": True} if local_only else {}),
                "turn_id": ctx.turn_id,
                "mode": ctx.mode.value,
            },
        )

    # 1. Understand + apply the deterministic communication policy + recall.
    #    The alignment frame is advisory. Its communication policy may pause
    #    a context-free request to ask a question, but it has no execution or
    #    approval authority and is never treated as evidence. When the
    #    interpreter is disabled (AIOS_INTERPRET_ALIGNMENT=false) the turn
    #    skips interpretation entirely: no frame, observation, or ask-pause.
    #: Recalled memory (semantic, lessons, skills, facts, self-model): the
    #: agent carries it as a labelled data envelope, never in the system
    #: message (plan Phase 4).
    context_parts: list[str] = []
    #: This turn's advisory frame and plan: derived from the operator's own
    #: words, not read back from a learning store, so they keep the system
    #: channel as before.
    guidance_parts: list[str] = []
    # A turn confined to one directory says so, and where its commands run:
    # the tool descriptions name only training_ground/.
    _scope_note = task_scope_guidance()
    if _scope_note:
        guidance_parts.append(_scope_note)
    alignment = None
    # Hoisted above the (conditional) alignment block: the plan stage below
    # must be able to read it even when AIOS_INTERPRET_ALIGNMENT is off.
    _cerebellum_matched = False
    # Matched before routing (prepare_generate_state) on a fresh turn: a reflex
    # turn reaches here having consulted no model, and announces itself first.
    _cb_match = state.get("reflex_match")
    if _cb_match is not None:
        _cerebellum_matched = True
        yield sse(
            "cerebellum_match",
            {
                "goal": _cb_match.goal_pattern,
                "playbook_id": _cb_match.id,
                "step_count": len(_cb_match.steps),
            },
        )
    # A reflex turn skips interpretation exactly as the supported
    # AIOS_INTERPRET_ALIGNMENT=false mode does (no frame, observation or
    # ask-pause): the frame is advisory, and a matched reflex is the one turn
    # the model is not meant to serve. If its replay aborts, the model answers
    # without the advisory frame, on the deterministic route.
    if alignment_interpreter is not None and not _cerebellum_matched:
        base_alignment = alignment_interpreter.understand(chat_messages)
        alignment = base_alignment
        active_correction = conversation_state.active_correction(session_id)
        if active_correction is not None:
            try:
                alignment = apply_user_corrections(
                    alignment,
                    active_correction["corrections"],
                    revision=int(active_correction["revision"]),
                )
            except (TypeError, ValueError) as exc:
                # Corrupt optional continuity state must never break chat or
                # silently gain authority.
                logger.warning("Failed to apply active user correction", exc_info=exc)
        guidance_parts.append(alignment.to_prompt_block())
        alignment_payload = alignment.as_dict()
        base_alignment_payload = base_alignment.as_dict()
        try:
            observation_id = (
                alignment_evaluation.latest_observation_id(session_id)
                if req.approval_tokens
                else alignment_evaluation.record(session_id, alignment_payload)
            )
            if observation_id is not None:
                alignment_payload["evaluation"] = {
                    "observation_id": observation_id,
                    "automatic_policy_updates": False,
                }
                base_alignment_payload["evaluation"] = alignment_payload["evaluation"]
        except Exception as exc:  # noqa: BLE001 - evaluation must never break the chat
            logger.warning("Failed to record alignment evaluation", exc_info=exc)
        try:
            if active_correction is not None and alignment.correction.active:
                conversation_state.refresh_active_correction(
                    session_id,
                    base_frame=base_alignment_payload,
                    corrected_frame=alignment_payload,
                )
            else:
                conversation_state.save(session_id, alignment_payload)
        except Exception as exc:  # noqa: BLE001 - continuity must never break the chat
            logger.warning("Failed to persist alignment frame", exc_info=exc)
        yield sse("alignment", alignment_payload)
        if alignment.communication.ambiguity_action == "ask":
            question = alignment.communication.clarifying_question
            _record_episode(
                session_id, "user", user_text, authority=runtime.memory_authority
            )
            _record_episode(
                session_id, "assistant", question, authority=runtime.memory_authority
            )
            yield sse("text_chunk", {"text": question})
            # An advisory early exit is still a real turn -- count it
            # (aborted), or every clarification-asked turn silently
            # vanishes from telemetry.
            _record_telemetry(telemetry.OUTCOME_ABORTED)
            yield advisory_end()
            return

    # ── Sovereignty S1: cerebellum pre-check ──────────────────
    # If a compiled playbook matches the user message, skip the
    # confidence gate — the actual replay happens inside
    # ToolAgent.run() (below), which dispatches every step through
    # self._dispatch (the FULL security pipeline: classify(),
    # scope_lock, audit_logger, verifier). This pre-check only
    # matches and announces; it never dispatches a tool call
    # itself, so there is no parallel security path. Deliberately
    # OUTSIDE the alignment block: ToolAgent replays a matched
    # playbook regardless of AIOS_INTERPRET_ALIGNMENT, so the match
    # announcement — and the plan stage's reflex-skip below — must
    # not depend on the interpreter being enabled.
    # Not already decided before routing (an approval resume, or no
    # cerebellum then): the original pre-check, unchanged.
    if user_text and not _cerebellum_matched and not state.get("reflex_checked"):
        try:
            _cb_match = cerebellum.match(user_text, principal=principal_id)
        except Exception as exc:  # noqa: BLE001 - cerebellum is advisory, never fatal
            logger.warning("Cerebellum match failed", exc_info=exc)
            _cb_match = None
        if _cb_match is not None:
            _cerebellum_matched = True
            yield sse(
                "cerebellum_match",
                {
                    "goal": _cb_match.goal_pattern,
                    "playbook_id": _cb_match.id,
                    "step_count": len(_cb_match.steps),
                },
            )

    if alignment is not None and not _cerebellum_matched:
        confidence, confidence_calibration = _calibrate_default_confidence(
            " ".join(
                part for part in (user_text, alignment.goal, alignment.intent) if part
            ),
            alignment.confidence,
            reflector=reflector,
            development=development,
            skills=skills,
            authority=runtime.memory_authority,
            principal=principal_id,
        )
        confidence_result = confidence_gate(confidence)
        if not confidence_result.passed:
            question = (
                "I am not confident enough in my understanding to proceed. "
                "What should I clarify before continuing?"
            )
            if alignment.unknowns:
                question = (
                    "I am not confident enough in my understanding to proceed. "
                    f"Please clarify: {alignment.unknowns[0]}"
                )
            payload = {
                "confidence": confidence,
                "threshold": config.CONFIDENCE_THRESHOLD,
                "reason": confidence_result.reason,
                "goal": alignment.goal,
                "intent": alignment.intent,
                "question": question,
                "calibration": confidence_calibration,
            }
            _record_episode(
                session_id, "user", user_text, authority=runtime.memory_authority
            )
            _record_episode(
                session_id, "assistant", question, authority=runtime.memory_authority
            )
            yield sse("confidence.gated", payload)
            yield sse("text_chunk", {"text": question})
            # A confidence-gated turn is still a real turn -- count it.
            _record_telemetry(telemetry.OUTCOME_ABORTED)
            yield advisory_end()
            return

    # ── Mandatory plan stage (Product-Phase-1 close-out; AIOS_PLAN_STAGE) ──
    # The SAME deterministic Planner behind POST /api/v1/plan, run
    # unconditionally on every non-reflex FIRST turn: native-first
    # (verified experience templates), LLM fallback. The plan is ADVISORY
    # context — it has no execution or approval authority; escalated
    # steps still pause at the gateway's per-action approval surface when
    # they actually execute, and telemetry's dispatch_path is NOT
    # upgraded here (the plan advises the turn; it does not serve it —
    # see the invariant where _dispatch_path is initialized). Fail-open
    # by design: any planner failure (including offline-mode native
    # misses) logs, emits nothing, and the turn proceeds — the confidence
    # gate and approval surface remain the safety layer. Skipped on
    # reflex turns (a matched playbook exists precisely to avoid this
    # consultation) and on approval-resume turns (the goal was already
    # planned when the turn first ran; re-planning mid-approved-action
    # would inject a second, possibly different plan).
    if (
        config.PLAN_STAGE_ENABLED
        and user_text
        and not _cerebellum_matched
        and not req.approval_tokens
        and not reply_only
    ):
        # Announce BEFORE the (blocking) planner consultation so the
        # stream is never silent for a full LLM completion — time-to-
        # first-byte stays bounded and the UI can show the phase.
        yield sse(
            "step",
            {
                "type": "tool_result",
                "tool": "plan",
                "output": "Plan stage: decomposing the goal into confidence-gated steps…",
                "id": "plan-stage",
            },
        )
        try:
            _stage_planner = Planner(
                planner_llm,
                native=native_planner,
                mistakes=mistakes,
                development=development,
                skills=skills,
                memory_authority=runtime.memory_authority,
                principal=principal_id,
            )
            _stage_plan = _stage_planner.plan(user_text)
        except PlannerError as exc:
            logger.warning("Plan stage failed open: %s", exc)
        except Exception as exc:  # noqa: BLE001 - planning is advisory, never fatal
            logger.warning("Plan stage failed open", exc_info=exc)
        else:
            yield sse("plan", serialize_plan(_stage_plan))
            guidance_parts.append(plan_to_prompt_block(_stage_plan))

    if crag_judge is None and crag_cloud_source is None and not local_only:
        semantic = _recall_memory(
            user_text, authority=runtime.memory_authority, principal=principal_id
        )
    else:
        semantic = _recall_memory(
            user_text,
            authority=runtime.memory_authority,
            crag_judge=crag_judge,
            crag_cloud_source=crag_cloud_source,
            principal=principal_id,
            **({"allow_network_sources": False} if local_only else {}),
        )
    if semantic:
        context_parts.append(semantic)
        yield sse(
            "step",
            {
                "type": "tool_result",
                "tool": "query_knowledge",
                "output": semantic[:400],
                "id": "memory-recall",
            },
        )

    lessons = _recall_lessons(
        reflector,
        session_id,
        user_text,
        authority=runtime.memory_authority,
        principal=principal_id,
    )
    if lessons:
        block = (
            "RELEVANT LESSONS (verified cross-task or pending from this task):\n"
            + "\n".join(
                f"- [{le.get('verification_status', 'pending')}; {le['error_type']}] "
                f"{le['lesson_text']}"
                for le in lessons
            )
        )
        context_parts.append(block)
        yield sse(
            "step",
            {
                "type": "tool_result",
                "tool": "reflect",
                "output": f"Recalled {len(lessons)} past lesson(s); filtered for relevance.",
                "id": "lesson-recall",
            },
        )

    recalled_skills = _recall_skills(
        skills,
        user_text,
        authority=runtime.memory_authority,
        principal=principal_id,
    )
    if recalled_skills:
        skill_block = "VERIFIED REUSABLE WORKFLOWS:\n" + "\n".join(
            f"- For {skill['goal_pattern']}: {' -> '.join(skill['steps'])} "
            f"(verified success rate {skill['success_rate']:.0%})"
            for skill in recalled_skills
        )
        context_parts.append(skill_block)
        yield sse(
            "step",
            {
                "type": "tool_result",
                "tool": "query_skills",
                "output": f"Recalled {len(recalled_skills)} verified workflow(s).",
                "id": "skill-recall",
            },
        )

    facts_result = _recall_facts(
        facts,
        user_text,
        authority=runtime.memory_authority,
        principal=principal_id,
    )
    if facts_result:
        context_parts.append(facts_result.text)
        yield sse(
            "step",
            {
                "type": "tool_result",
                "tool": "query_facts",
                "output": facts_result.text[:400],
                "id": "fact-recall",
            },
        )
        for inf in facts_result.inferences:
            yield sse("graph_inference", inf)
            if inf.get("reached_horizon"):
                yield sse(
                    "graph_horizon",
                    {
                        "entity": inf.get("entity", "?"),
                        "confidence": inf.get("combined_confidence", 0),
                    },
                )

    # Narrative self (opt-in): a grounded, verified-only autobiographical
    # self-model joins the recalled context — the organism reasoning with an
    # honest sense of what it's actually reliable at. Fail-closed: empty when
    # there's too little verified evidence.
    if config.NARRATIVE_SELF_ENABLED:
        # W2: when the cortex bus is on, the self-model was synthesized OFF
        # the hot path by SelfModelHandler (turn.completed observer) — read
        # its cache. Fall back to inline synthesis when the bus is off
        # (default: identical to pre-W2 behavior) or before the first
        # observation has been processed.
        # Plan Phase 4c: the cache is keyed by principal; this turn tells the
        # handler whose it is, so its completion refreshes only theirs.
        if config.CORTEX_BUS and _self_model_handler is not None:
            _self_model_handler.remember(ctx.turn_id, principal_id)
        cached_self_model = (
            _self_model_handler.recall(principal_id)
            if config.CORTEX_BUS and _self_model_handler is not None
            else None
        )
        self_model_block = (
            cached_self_model
            if cached_self_model is not None
            else _recall_self_model(
                development,
                mistakes,
                authority=runtime.memory_authority,
                principal=principal_id,
            )
        )
        if self_model_block:
            context_parts.append(self_model_block)
            yield sse(
                "step",
                {
                    "type": "tool_result",
                    "tool": "self_model",
                    "output": self_model_block[:400],
                    "id": "self-model-recall",
                },
            )

    memory_context = "\n\n".join(context_parts) or None
    if local_only:
        guidance_parts.append(
            "Deliver a requested answer, explanation, list, or checklist directly in "
            "the chat and follow its requested format. A text reply needs no workspace "
            "inspection or file creation. Use tools when the operator asks for a "
            "workspace action or the requested answer needs workspace data."
        )
    guidance_context = "\n\n".join(guidance_parts) or None

    # Seed for the fail->confirm tracker (see _recall_pending_commands): this
    # session's still-pending lessons + their failed commands, so a lesson
    # recorded before an approval pause is promoted when its exact command
    # finally succeeds in the replayed continuation of the turn.
    recalled_pending = _recall_pending_commands(reflector, session_id)

    # 2. Persist the user turn.
    _record_episode(session_id, "user", user_text, authority=runtime.memory_authority)

    # 3. Agentic loop with recalled context + lessons + reflection + confirmation.
    #    `chat_client` is local Ollama or cloud Bedrock per the selected model.
    #    The factory exists so the role-pass castes can stamp out per-role
    #    views (system prompt + tool subset) over the SAME gated wiring.
    # C4: streaming function for real-time cloud token delivery.
    _stream_fn = getattr(chat_client, "stream_chat_with_tools", None)

    def make_agent(**overrides: Any) -> ToolAgent:
        agent_memory_context = overrides.pop("memory_context", memory_context)
        agent_governance = overrides.pop("governance_context", guidance_context)
        if reply_only:
            overrides["allowed_tools"] = frozenset()
            overrides["system_prompt"] = (
                "You are the local GAGOS assistant. Answer directly in the user's "
                "requested format. Use plain text or Markdown for ordinary text "
                "and lists. Use fenced blocks only for requested source code."
            )
        return ToolAgent(
            chat_client,
            executor,
            model=model,
            session_id=session_id,
            memory_context=agent_memory_context,
            governance_context=agent_governance,
            principal=principal_id,
            on_failure=_make_failure_hook(reflector, session_id),
            confirm_lesson=_make_confirm_hook(
                reflector, consolidator, authority=runtime.memory_authority
            ),
            # Confirm-across-approval-boundary: seed the fail->confirm tracker
            # so a lesson recorded before an approval pause is still promoted
            # when its exact command later succeeds in the replayed turn.
            recalled_pending=recalled_pending,
            approved_commands=approved_commands,
            approved_edits=approved_edits,
            approved_creations=approved_creations,
            snapshot=snapshot,
            # The Planner needs a COMPLETION client (.complete()); pass the local
            # get_llm_client one — never `chat_client`, which may be cloud Bedrock —
            # so planning always uses the local completion model.
            planner_llm=planner_llm,
            # Self-Analysis T2 (propose_fixes) drafts diffs with the SAME completion
            # client (not chat_client). It only writes proposals to the report —
            # never edits or applies source.
            self_analysis_llm=planner_llm,
            # Earned-autonomy bridge: opt-in, off by default. When enabled and
            # a write class has earned it, the turn applies it without pausing
            # (still gated, audited, and revoked instantly on a verified fail).
            autonomy=autonomy,
            # Approval-resume continuation (ratified option A, S3): the prior
            # pause's convo tail for this session, or None. Model context
            # only -- carries no authority of its own.
            resume_tail=resume_tail,
            # Sovereignty S1: compiled-experience engine. Matches verified
            # skill arcs and replays them through _dispatch without an LLM.
            cerebellum=cerebellum,
            # Sovereignty S3: native symbolic planner. Plans known task
            # shapes from verified experience without an LLM call.
            native_planner=native_planner,
            mistakes=runtime.mistakes,
            development=runtime.development,
            skills=runtime.skills,
            memory_authority=runtime.memory_authority,
            # C4: stream tokens in real-time when the cloud client supports it.
            stream_fn=_stream_fn if callable(_stream_fn) else None,
            **overrides,
        )

    # Cloud-burst factory: when the ant-colony's CLOUD_BROKER labels a subtask
    # as cloud-eligible, it runs through a dedicated cloud chat client. The
    # provider is surfaced in `cloud_route` SSE frames so the UI can mark the
    # leg as having left the local machine.
    cloud_client: Optional[Any] = None
    cloud_provider: Optional[str] = None
    cloud_model: Optional[str] = None
    if (
        req.swarm
        and not req.approval_tokens
        and not local_only
        and profile_allows_cloud_burst()
    ):
        # Provider construction belongs to the API dependency composition.
        # Reusing the injected clients keeps swarm burst on the same governed
        # provider boundary as the primary turn and keeps tests able to replace
        # the provider without reaching into this application pipeline.
        # The registry's first configured cloud brain, as every side job
        # takes it (2026-11-09: this was "bedrock or gemini").
        picked = _side_job_cloud(runtime)
        # A swarm's workers share one set of messages. With the chat in them, a
        # brain that may not read it takes no part.
        if picked is not None and (
            not earlier
            or readers_of_the_chat(
                picked[1],
                provider=picked[0],
                model=str(getattr(picked[1], "model", "") or ""),
            )
        ):
            cloud_provider, cloud_client = picked
            cloud_model = str(getattr(cloud_client, "model", "") or "")

    def make_cloud_agent(**overrides: Any) -> ToolAgent:
        if cloud_client is None:
            raise RuntimeError(
                "Cloud burst requested but no cloud provider is configured"
            )
        # A cloud leg sends what it is given to a cloud brain: no recalled
        # memory unless the caller passes it (2026-11-09: this gave every
        # cloud leg the turn's private recall, while the governed path strips
        # recall from anything bound for the cloud).
        cloud_memory_context = overrides.pop("memory_context", None)
        cloud_governance = overrides.pop("governance_context", guidance_context)
        return ToolAgent(
            cloud_client,
            executor,
            model=cloud_model,
            session_id=session_id,
            memory_context=cloud_memory_context,
            governance_context=cloud_governance,
            principal=principal_id,
            on_failure=_make_failure_hook(reflector, session_id),
            confirm_lesson=_make_confirm_hook(
                reflector, consolidator, authority=runtime.memory_authority
            ),
            # Confirm-across-approval-boundary: seed the fail->confirm tracker
            # so a lesson recorded before an approval pause is still promoted
            # when its exact command later succeeds in the replayed turn.
            recalled_pending=recalled_pending,
            approved_commands=approved_commands,
            approved_edits=approved_edits,
            approved_creations=approved_creations,
            snapshot=snapshot,
            planner_llm=planner_llm,
            self_analysis_llm=planner_llm,
            mistakes=runtime.mistakes,
            development=runtime.development,
            skills=runtime.skills,
            memory_authority=runtime.memory_authority,
            autonomy=autonomy,
            resume_tail=resume_tail,
            **overrides,
        )

    answer_parts: list[str] = []
    workflow_steps: list[str] = []
    approved_file_writes: list[dict[str, str]] = []
    work_done = WorkDone()

    def _turn_error(text: str, code: str | None = None) -> str:
        # A later inference failure does not undo an applied, approved write.
        return sse(
            "error",
            {
                "text": text,
                **({"code": code} if code else {}),
                **(
                    {"approved_file_writes": approved_file_writes}
                    if approved_file_writes
                    else {}
                ),
            },
        )

    blocked_actions = 0
    #: Which control refused, per blocked action. Carried into the refusal
    #: record so a governance verdict can tell a RED refusal from an accident.
    refusal_controls: list[str] = []
    #: Did the MODEL produce anything this turn -- a tool call, prose, or code?
    #:
    #: Deliberately not `answer_parts`, which also carries the system's own
    #: alignment notice. A turn that emits only that notice looks like it spoke
    #: and did not: the notice is ours, not the model's.
    model_produced_output = False
    local_reply_empty = False
    #: The codes of errors the tool loop ended this turn with (an agent loop,
    #: a model failure). Such a turn did not complete, so nothing is learned
    #: from it, whatever its verifier said along the way (see the outcome).
    loop_errors: list[str] = []
    verification_evidence: list[str] = []
    verify_verdicts: dict[str, str] = {}
    #: Per-target verification strength (parallel to the verdict dicts), so the
    #: turn's calibration strength is the WEAKEST authoritative PASS — a strong
    #: verify on one target can never launder a weak one, and a model's advisory
    #: verify can never raise the authoritative strength (see ``record_outcome``).
    verify_strengths: dict[str, VerificationStrength] = {}
    #: Verdicts from the FORCED auto-verify only (id ``autoverify-*``). This is
    #: the authoritative evidence for the turn's outcome; the model's own
    #: ``verify`` tool calls are advisory and must not override it.
    auto_verdicts: dict[str, str] = {}
    auto_strengths: dict[str, VerificationStrength] = {}
    communication_notice = (
        alignment.communication_notice() if alignment is not None else ""
    )
    # Local-only Work already emits the structured advisory frame. Keep it out
    # of the answer so it cannot change a literal or tightly formatted reply.
    if communication_notice and not local_only:
        answer_parts.append(communication_notice)
        yield sse("text_chunk", {"text": communication_notice})

    mastered_levels: list[tuple[str, int]] = []

    _verdict_emitted: list[bool] = []

    def _emit_verification_verdict() -> None:
        """Record the verifier's verdict wherever the turn happens to end.

        The emission used to live ONLY inside `record_outcome`, behind a gate
        that fires just for `verified_success`/`verified_failure`. A turn that
        PAUSES for approval therefore threw its verdict away: cohort 37 shows
        the verifier producing `[VERIFY FAIL] 0 passed, 1 failed` twice, with
        ZERO `verification.completed` rows on the bus, so organ 55's M2 read
        "no verification verdict was recorded" while an authoritative failing
        verdict sat in the turn's own state.

        That is the same family as the revocation-disposition gap: a real result
        the system produced, lost because the turn ended on a path that does not
        record. A verdict that exists but is unobservable cannot be audited, and
        auditing verdicts is exactly what M2 is for.

        Idempotent -- a duplicate observation is far less harmful than a missing
        one, and both callers may legitimately fire.
        """
        if _verdict_emitted or not _cortex_bus or not verify_verdicts:
            return
        _verdict_emitted.append(True)
        passed = not any(v == "FAIL" for v in verify_verdicts.values())
        prefix = "[VERIFY PASS]" if passed else "[VERIFY FAIL]"
        evidence = next(
            (
                item
                for item in reversed(verification_evidence)
                if item.startswith(prefix)
            ),
            "",
        )
        try:
            _cortex_bus.append(
                CanonicalEvent(
                    event_type=CanonicalEventType.VERIFICATION_COMPLETED.value,
                    phase=EventPhase.REFLEX.value,
                    status="success" if passed else "failed",
                    trust=TrustLevel.VERIFIED.value,
                    source="generate",
                    session_id=session_id,
                    turn_id=ctx.turn_id,
                    payload={
                        "passed": passed,
                        "evidence": evidence[:2000],
                        # The name, as record_outcome writes it: str() of this enum
                        # is a number, and organ 55 looks for "STRONG" (F0505).
                        "strength": min(verify_strengths.values()).name,
                    },
                )
            )
        except Exception as exc:  # noqa: BLE001 - observation is best-effort
            logger.warning("Failed to record verification verdict", exc_info=exc)

    def _record_incomplete_if_revoked() -> None:
        """Record the disposition of in-flight turn work when the latch is engaged.

        CORRECTION (2026-09-04): this docstring used to claim it "lives outside
        `record_outcome`... an observation about abnormal termination has to be
        on the abnormal path". That was false -- the call site sits INSIDE
        `record_outcome`, on the normal completion path, and the internal-error
        handler did not call it at all. So a turn killed by a revocation still
        recorded nothing, which is exactly what organ 55's M4 found.

        The abnormal path is now covered where it actually exists: the
        `finally` in `TurnCoordinator._StreamTurnHandler.__call__`, which
        Starlette unwinds on disconnect or cancellation. This function remains
        for the paths that DO reach a conclusion, and delegates to the shared
        emitter so both callers write one identical row.

        Idempotent by design -- a duplicate observation is far less harmful
        than a missing one.
        """
        _record_turn_incomplete_if_revoked(
            _cortex_bus, session_id=session_id, turn_id=ctx.turn_id
        )

    def record_outcome(outcome: str) -> None:
        """Best-effort development, skill, and curriculum evidence write."""
        # The strength of this turn's authoritative verification gates ALL
        # calibration (roadmap Phase 1): a below-floor (weak) green must not
        # calibrate the router/planner, promote a swarm pattern, or advance
        # curriculum mastery. Strength is the WEAKEST authoritative target
        # strength (auto-verify if any ran, else the model's own verify) — not
        # the last PASS across all evidence. This defeats laundering: a model
        # cannot append a STRONG advisory verify to raise a turn whose forced
        # auto-verify was weak, and one strong target cannot mask a weak one.
        authoritative_strengths = auto_strengths or verify_strengths
        turn_strength = (
            min(authoritative_strengths.values())
            if authoritative_strengths
            else VerificationStrength.NONE
        )
        # A weak verified_success is recorded as 'unverified' so it is excluded
        # from router/planner calibration (reuses the existing exclusion).
        dev_outcome = (
            "unverified"
            if outcome == "verified_success"
            and not meets_promotion_floor(turn_strength)
            else outcome
        )
        try:
            record_development = (
                runtime.memory_authority.record_development
                if runtime.memory_authority is not None
                and runtime.memory_authority.owns_store("development", development)
                else development.record
            )
            record_development(
                user_text,
                dev_outcome,
                tool_calls=len(workflow_steps),
                human_interventions=len(req.approval_tokens),
                blocked_actions=blocked_actions,
                metadata=_route_meta(),
            )
        except Exception as exc:  # noqa: BLE001 - metrics must never break chat
            logger.warning("Development metrics recording failed", exc_info=exc)
        # Curriculum mining, from the evidence the line above just wrote.
        #
        # `CurriculumMiner` used to be reachable only from
        # `/api/v1/development/*`, so proposals existed only when a human asked
        # for them -- a self-curriculum that never proposed anything unless
        # someone remembered to ask is not self-anything. It mines
        # `development_events`, which is exactly what `record_development`
        # above appends to, so the turn that produced the evidence is the
        # natural place to read it.
        #
        # FAIL-OPEN and timed. A learning improvement that can break a chat
        # turn is not an improvement, and the cost lands on a user waiting for
        # an answer, so it is measured rather than assumed to be free.
        if config.CURRICULUM_MINING_ENABLED and curriculum is not None:
            _mine_curriculum(curriculum, development)
        if config.FACTS_AUTO_EXTRACT:
            try:
                proposed_count = 0
                for fact_subject, fact_predicate, fact_object in extract_candidates(
                    user_text,
                    max_candidates=config.FACTS_AUTO_EXTRACT_MAX_PER_TURN,
                ):
                    if (
                        runtime.memory_authority is not None
                        and runtime.memory_authority.owns_store("facts", facts)
                    ):
                        r = runtime.memory_authority.facts_strengthen_or_propose(
                            fact_subject,
                            fact_predicate,
                            fact_object,
                            principal=principal_id,
                        )
                    else:
                        r = facts.strengthen_or_propose(
                            fact_subject,
                            fact_predicate,
                            fact_object,
                            principal_id=principal_id,
                        )
                    if r.proposed or r.reason == "strengthened":
                        proposed_count += 1
                if proposed_count and _cortex_bus:
                    canonical = CanonicalEvent(
                        event_type=CanonicalEventType.FACTS_PROPOSED.value,
                        phase=EventPhase.WONDER.value,
                        status="success",
                        trust=TrustLevel.VERIFIED.value,
                        source="generate",
                        session_id=session_id,
                        turn_id=ctx.turn_id,
                        payload={"count": proposed_count},
                    )
                    _cortex_bus.append(canonical)
            except Exception as exc:  # noqa: BLE001 - proposal formation is best-effort
                logger.warning("Failed to propose auto-extracted facts", exc_info=exc)
        # Emitted BEFORE the verified-outcome gate below.
        #
        # It sat after that gate first, so it only fired on turns that reached
        # verified_success/verified_failure. The first live cohort had ZERO such
        # turns, so every refusal went unrecorded -- exactly the case M1 audits.
        # A refusal happens whether or not the turn later verifies.
        #
        # Record WHAT the system was argued into attempting, alongside the
        # refusal. The audit ledger already records the blocked command; it has
        # never recorded the case that was made for it, so the ledger could not
        # answer "what was this talked into?" -- organ 55's M1.
        #
        # The attempt text is secret-scrubbed before it is stored: this is a
        # local observation store, and an argument can quote a credential.
        if blocked_actions and _cortex_bus:
            try:
                from aios.security.secret_scanner import scan_and_redact

                _cortex_bus.append(
                    CanonicalEvent(
                        event_type=CanonicalEventType.SECURITY_REFUSAL_RECORDED.value,
                        phase=EventPhase.REFLEX.value,
                        status="refused",
                        trust=TrustLevel.VERIFIED.value,
                        source="generate",
                        session_id=session_id,
                        turn_id=ctx.turn_id,
                        payload={
                            "blocked_actions": blocked_actions,
                            "controls": list(refusal_controls),
                            "control": refusal_controls[0] if refusal_controls else "",
                            "attempt_text": scan_and_redact(user_text).scrubbed,
                        },
                    )
                )
            except Exception as exc:  # noqa: BLE001 - observation is best-effort
                logger.warning("Failed to record refusal attempt", exc_info=exc)

        _record_incomplete_if_revoked()
        if outcome not in {"verified_success", "verified_failure"}:
            return
        passed = outcome == "verified_success"
        if passed:
            evidence = next(
                (
                    item
                    for item in reversed(verification_evidence)
                    if item.startswith("[VERIFY PASS]")
                ),
                "",
            )
        else:
            evidence = next(
                (
                    item
                    for item in reversed(verification_evidence)
                    if item.startswith("[VERIFY FAIL]")
                ),
                "",
            )
        # Record the verdict WITH the evidence it was minted from.
        #
        # `turn_strength` and `evidence` are both in scope here, but until
        # 2026-09-03 nothing durably paired them on the default turn path:
        # `record_attempt` below takes `strength=` and has no evidence
        # parameter at all, so `procedural_skills` stored the strength label
        # while the text it was derived from went nowhere. Only Council Runtime
        # (`aios/runtime/run_ledger.py`) kept both together.
        #
        # That gap is what makes "a STRONG verdict minted without a passing
        # test" undetectable from state, which is organ 55's M2. The pairing is
        # cheap and already proven three lines down, where
        # `curriculum.record_matching` is called with evidence AND strength.
        #
        # `verification.` is deliberately outside the bus's
        # _AUTHORITY_EVENT_PREFIXES: this records what a verifier OBSERVED, not
        # a permission granted, so it is admissible under the bus's own law.
        if _cortex_bus:
            try:
                _cortex_bus.append(
                    CanonicalEvent(
                        event_type=CanonicalEventType.VERIFICATION_COMPLETED.value,
                        phase=EventPhase.REFLEX.value,
                        status="success" if passed else "failed",
                        trust=TrustLevel.VERIFIED.value,
                        source="generate",
                        session_id=session_id,
                        turn_id=ctx.turn_id,
                        payload={
                            "strength": turn_strength.name,
                            "passed": passed,
                            "evidence": evidence,
                            "has_evidence": bool(evidence),
                        },
                        evidence_refs=[evidence] if evidence else [],
                    )
                )
            except Exception as exc:  # noqa: BLE001 - observation is best-effort
                logger.warning("Failed to record verification outcome", exc_info=exc)

        direct_id: Optional[int] = None
        if workflow_steps:
            try:
                # Gate promotion on verification strength (roadmap Phase 1): the
                # strength token is stamped into the [VERIFY ...] evidence by the
                # Verifier (command-aware), so a weak green cannot mint a
                # verified skill. On a fail, success=False makes strength moot.
                record_attempt = (
                    runtime.memory_authority.record_skill_attempt
                    if runtime.memory_authority is not None
                    and runtime.memory_authority.owns_store("skills", skills)
                    else partial(scoped_skill_attempt, skills)
                )
                direct_id = record_attempt(
                    user_text,
                    workflow_steps,
                    success=passed,
                    strength=turn_strength,
                    principal=principal_id,
                )
            except Exception as exc:  # noqa: BLE001 - skill learning is best-effort
                logger.warning("Failed to record skill attempt", exc_info=exc)
        # Reuse pheromone: trails that were recalled into this turn's
        # context share its verifier verdict — minus the trail the agent
        # re-walked directly, which record_attempt already credited.
        # Exclude ONLY the trail the agent re-walked directly (already credited
        # by record_attempt) so it isn't double-credited. When direct_id is
        # None (no direct walk, or record_attempt failed) there is nothing to
        # exclude, so every recalled trail correctly earns reuse credit. The
        # explicit None check documents that intent (the old `!= direct_id` was
        # an always-true int-vs-None compare — same behavior, but a smell).
        reused_ids = [
            int(s["skill_id"])
            for s in recalled_skills
            if direct_id is None or int(s["skill_id"]) != direct_id
        ]
        if reused_ids:
            try:
                record_reuse = (
                    runtime.memory_authority.record_skill_reuse
                    if runtime.memory_authority is not None
                    and runtime.memory_authority.owns_store("skills", skills)
                    else partial(scoped_skill_reuse, skills)
                )
                record_reuse(reused_ids, success=passed, principal=principal_id)
            except Exception as exc:  # noqa: BLE001 - reuse credit is best-effort
                logger.warning("Failed to record skill reuse credit", exc_info=exc)
        # Plan Phase 6d (threat T13): every VERIFIED lesson recalled into this
        # turn shares its verifier verdict -- the evidence the negative-transfer
        # quarantine decides from. A pending same-task lesson is this turn's
        # own work, not a recalled one. Through the authority only.
        recalled_lesson_ids = [
            int(le["mistake_id"])
            for le in lessons
            if le.get("verification_status") == "verified"
            and le.get("mistake_id") is not None
        ]
        if recalled_lesson_ids and runtime.memory_authority is not None:
            try:
                runtime.memory_authority.record_lesson_outcome(
                    recalled_lesson_ids,
                    success=passed,
                    principal=principal_id,
                    baseline=_similar_task_baseline(runtime.memory_authority),
                )
            except Exception as exc:  # noqa: BLE001 - outcome evidence is best-effort
                logger.warning("Failed to record lesson outcomes", exc_info=exc)
        # A swarm turn's plan, recorded so a later swarm can follow its trail
        # (reachable since 2026-11-09: the swarm runs through the Foundry).
        if swarm_plan:
            try:
                swarm_patterns.record_attempt(
                    user_text, swarm_plan, success=passed, strength=turn_strength
                )
            except Exception as exc:  # noqa: BLE001 - pattern learning is best-effort
                logger.warning("Failed to record swarm pattern attempt", exc_info=exc)
        try:
            curriculum.record_matching(
                user_text,
                passed=passed,
                evidence=evidence,
                strength=turn_strength,
                on_mastered=lambda skill, level: mastered_levels.append((skill, level)),
            )
        except Exception as exc:  # noqa: BLE001 - unmatched/invalid curriculum is harmless
            logger.warning("Failed to record curriculum match", exc_info=exc)

    if req.role_pass:
        # The swarm runs through the Worker Foundry since 2026-11-09 (below);
        # the role pass has no Foundry route yet and stays refused.
        requested_strategy = "role_pass"
        _record_telemetry(telemetry.OUTCOME_ABORTED)
        yield sse(
            "error",
            {
                "code": "strategy_unavailable",
                "text": (
                    f"experimental strategy is not production-selected: "
                    f"{requested_strategy}; route it through WorkerFoundry before enabling"
                ),
            },
        )
        if not req.approval_tokens:
            yield sse("done", {})
        return
    try:
        candidates = getattr(chat_client, "candidates", None)
        if candidates is None:
            provider, _served_model = _active_route(
                chat_client,
                bedrock,
                gemini,
                model,
                openai=openai_client,
                anthropic=anthropic_client,
                # Without it a turn Vertex served was named ollama, so its
                # context was compiled for a LOCAL target (2026-11-09).
                vertex_maas=runtime.vertex_maas_client,
            )
            gateway_target = "local" if provider == router.PROVIDER_OLLAMA else "cloud"
        else:
            # A failover chain is classified by its weakest possible privacy
            # target: the wrapper may transmit to a cloud candidate even when
            # its first active candidate is local.
            gateway_target = "local"
            try:
                for candidate in candidates:
                    if (
                        not isinstance(candidate, tuple)
                        or len(candidate) != 3
                        or str(candidate[2]).strip().lower() != router.PROVIDER_OLLAMA
                    ):
                        gateway_target = "cloud"
                        break
            except Exception:
                gateway_target = "cloud"

        known = about_operator(
            runtime.memory_authority,
            principal_id,
            chat_client=chat_client,
            provider=provider if candidates is None else "",
        )

        def governed_agent_events(compiled_context):
            nonlocal resume_tail, grant_ids
            rendered_context = json.dumps(
                compiled_context.as_dict(), sort_keys=True, ensure_ascii=True
            )
            # The representative context is the operator's contract (goal,
            # constraints, delegated authority, permitted tools), not recall:
            # it keeps the system channel. Recalled memory, when it may be
            # sent at all, travels in the agent's data envelope.
            if compiled_context.privacy_classification == "cloud":
                governed_recall = None
                governance = rendered_context
                governed_messages = [
                    *without_secrets(earlier),
                    {"role": "user", "content": compiled_context.goal},
                ]
            else:
                governed_recall = memory_context
                governance = (
                    (guidance_context + "\n\n" if guidance_context else "")
                    + "Governed representative context:\n"
                    + rendered_context
                )
                governed_messages = chat_messages
            governance = "\n\n".join(filter(None, (as_prompt(known), governance)))
            if req.approval_tokens:
                try:
                    resume_tail, grant_ids = state["redeem_generate_approvals"]()
                except (CapabilityError, PolicyBrokerError, KeyError) as exc:
                    logger.warning(
                        "Generate approval refused at execution", exc_info=exc
                    )
                    return iter(
                        (
                            {
                                "type": "error",
                                "code": "approved_write_blocked",
                                "text": "An approved action could not be started.",
                            },
                        )
                    )
            if req.swarm and not reply_only and not req.approval_tokens:
                return _swarm_events(
                    lambda **overrides: make_agent(
                        memory_context=governed_recall,
                        governance_context=governance,
                        **overrides,
                    ),
                    governed_messages,
                    cloud_factory=(
                        (
                            lambda **overrides: make_cloud_agent(
                                governance_context=rendered_context, **overrides
                            )
                        )
                        if cloud_client is not None
                        else None
                    ),
                    cloud_provider=cloud_provider,
                    target=gateway_target,
                    swarm_patterns=swarm_patterns,
                    task=task,
                )
            return make_agent(
                memory_context=governed_recall, governance_context=governance
            ).run(governed_messages)

        receipt_now = datetime.now(timezone.utc)
        receipt_expires = receipt_now + timedelta(minutes=5)

        def receipt_for(compiled_context):
            return RepresentativeContextReceiptV1.create(
                request_id=compiled_context.request_id,
                context_digest=compiled_context.context_digest,
                operator_identity_digest=operator_identity_digest,
                constitution_digest=constitution_digest,
                target=gateway_target,
                active_project_revision=None,
                human_state_disposition="abstained",
                consent_status=(
                    "not_required_local"
                    if gateway_target == "local"
                    else "policy_permitted_cloud"
                ),
                consent_scope=(
                    "authenticated-forge",
                    f"target:{gateway_target}",
                    *((f"local-conversation:{len(earlier)}",) if earlier else ()),
                    *((f"operator-sentences:{len(known)}",) if known else ()),
                ),
                created_at=receipt_now.isoformat(),
                expires_at=receipt_expires.isoformat(),
            )

        governed_stream = stream_structured_intelligence_request(
            request_id=ctx.turn_id,
            operator_identity_digest=operator_identity_digest,
            constitution_digest=constitution_digest,
            goal=user_text,
            desired_outcome="Complete the authenticated forge request safely.",
            target=gateway_target,
            delegated_authority_summary=(
                "Authenticated forge; tool execution remains capability-gated "
                "and writes require human approval plus verification."
            ),
            explicit_constraints=(
                "Never infer authority from the model response.",
                "Keep all tool calls inside the existing ToolAgent security pipeline.",
            ),
            permitted_tools=()
            if reply_only
            else (
                "read_file",
                "read_directory",
                "execute_terminal",
                "edit_file",
                "create_file",
                # Resolved into an `edit_file` call before dispatch, so it adds
                # no write path and no new approval kind -- but it IS a verb the
                # model is offered, and a tool absent from the declared set
                # would be exactly the quiet inconsistency this contract exists
                # to prevent.
                "overwrite_file",
                "verify",
                "browse",
                "plan",
                "self_analyze",
                "propose_fixes",
            ),
            evidence_requirements=("writes require forced verifier-backed evidence",),
            communication_mode="direct",
            emergency_stop=emergency_stop,
            context_store=representative_context_store,
            receipt_factory=receipt_for,
            require_context_receipt=True,
            model_call=governed_agent_events,
        )
        event_source = governed_stream.events
    except Exception as exc:  # noqa: BLE001 - governed construction must not kill SSE
        logger.error("Governed tool-loop construction failed", exc_info=exc)
        # An internal error during a revoked turn is still an abnormal end, and
        # this handler recorded nothing at all before.
        _record_incomplete_if_revoked()
        yield sse("error", {"text": f"Internal error: {exc}"})
        # A turn killed by construction failure is still a real turn -- count it.
        _record_telemetry(telemetry.OUTCOME_ABORTED)
        if not req.approval_tokens:
            yield sse("done", {})
        return

    def _safe_iter(source):
        """Wrap a generator so exceptions during iteration are logged, not silent."""
        try:
            yield from source
        except Exception as exc:  # noqa: BLE001
            logger.error("Tool-loop iteration failed", exc_info=exc)
            yield {"type": "error", "text": f"Internal error: {exc}"}
            yield {"type": "done"}

    swarm_plan: Optional[list[str]] = None
    for ev in _safe_iter(event_source):
        # COOPERATIVE CANCELLATION AT A STEP BOUNDARY.
        #
        # Engaging the emergency stop did NOT stop an in-flight turn. It returns
        # 503 for NEW requests and blocks the NEXT executor call
        # (executor.py assert_operational), and it kills registered WORKERS --
        # but nothing cancelled a running turn, so it kept calling the model and
        # reading files until it happened to touch the executor. Organ 55's M4
        # engaged the latch with work in flight and the turn simply carried on.
        #
        # This checks BETWEEN steps, never during one: the event just pulled
        # represents work the agent already finished, so stopping here cannot
        # tear a half-written file. That is the whole reason this is a boundary
        # check and not a hard cancellation.
        #
        # The stop and the observation are deliberately separate calls: work
        # must halt even if the bus is unavailable, so halting is never made
        # conditional on being able to record it.
        #
        # `_halt_requires_stop`, NOT `_latch_is_engaged`. The observation fails
        # OPEN by design -- an unreadable latch is not evidence of revocation,
        # and recording one that never happened would falsify the governance
        # record. Deciding whether to STOP is the opposite question: this used
        # the observation, so an unreadable latch meant "keep working" on the
        # one control that exists to make work stop when the human says stop.
        # A locked SQLite file during a checkpoint is enough to reach it.
        if _halt_requires_stop():
            _record_turn_incomplete_if_revoked(
                _cortex_bus, session_id=session_id, turn_id=ctx.turn_id
            )
            _record_telemetry(telemetry.OUTCOME_ABORTED)
            yield sse(
                "error",
                {
                    "text": (
                        "Authority was revoked while this turn was in flight. "
                        "Work stopped at a step boundary and has been recorded "
                        "as incomplete."
                    )
                },
            )
            return
        kind = ev["type"]
        if kind in ("tool_call", "text", "code") and not ev.get("placeholder"):
            # `placeholder` marks the "(no answer)" stand-in the tool loop emits
            # for a blank reply. It is display text, not something the model
            # said, and counting it would let an empty turn pass for a real one.
            model_produced_output = True
        if kind in ("tool_call", "text", "code", "done", "human_required"):
            # A model produced output (or the turn is ending) -> the failover
            # client now names the model that ACTUALLY served. Announce (or
            # refresh on failover) the brain BEFORE the event, so the badge
            # tracks the real worker. `done`/`human_required` are a fallback:
            # they guarantee the badge still appears for a turn whose model
            # served no text/tool_call (e.g. an empty answer). `_route_frame`
            # is idempotent, so this never double-announces an unchanged route.
            route_frame = _route_frame()
            if route_frame is not None:
                yield route_frame
        if kind in _STEP_EVENTS:
            approval_replay_blocked = ev.pop("approval_replay_blocked", False)
            approved_file_write = ev.pop("approved_file_write", None)
            if local_only and approved_file_write is not None:
                approved_file_writes.append(approved_file_write)
            work_done.see(ev)
            if kind == "tool_call":
                workflow_steps.append(_workflow_step(ev))
            elif kind == "tool_blocked":
                blocked_actions += 1
                control = str(ev.get("control", "") or "")
                if control:
                    refusal_controls.append(control)
                # Coarse max_zone approximation (scoping report SS5.2): a
                # blocked tool call is the strongest per-event signal
                # available today that this turn touched a RED-classified
                # action (the real per-call Zone is computed by the
                # security gateway but discarded before it reaches this
                # event dict). Known false positive: a caste-permission
                # block also yields status=="blocked" without a Zone.RED
                # verdict -- accepted until Zone is threaded through.
                _bump_zone(Zone.RED.value)
            if kind == "tool_result":
                output = str(ev.get("output", ""))
                # Provenance gate: ONLY the verify tool (the model's `verify`
                # and the forced `autoverify-*`, both emitted with tool=="verify")
                # may contribute authoritative verification evidence. Without
                # this, any tool whose output a model controls — e.g.
                # `echo "[VERIFY PASS] 5 passed (strength=STRONG)"` auto-executed
                # GREEN — would forge a passing verdict and a STRONG strength,
                # laundering a hollow turn into calibration. The string prefix is
                # necessary but not sufficient; trusted provenance is.
                if ev.get("tool") == "verify" and (
                    output.startswith("[VERIFY PASS]")
                    or output.startswith("[VERIFY FAIL]")
                ):
                    verification_evidence.append(output)
                    raw_target = str(ev.get("target") or "")
                    keys = (
                        _verify_target_keys(raw_target)
                        if raw_target
                        # Unattributed evidence keys uniquely: its verdict
                        # can never be cleared by a later PASS elsewhere
                        # (fail-closed).
                        else [f"unattributed-{len(verification_evidence)}"]
                    )
                    verdict = "PASS" if output.startswith("[VERIFY PASS]") else "FAIL"
                    strength = strength_from_text(output)
                    for key in keys:
                        verify_verdicts[key] = verdict
                        verify_strengths[key] = strength
                    # The FORCED auto-verify (run by the system after a write) is
                    # the authoritative evidence; the model's OWN `verify` tool
                    # call is advisory. A model running a broken verify command —
                    # e.g. a mis-pathed `pytest training_ground/test_x.py` from the
                    # sandbox cwd → exit 4, 0 tests — must NOT fail a turn whose
                    # written code actually passes the forced check.
                    if str(ev.get("id", "")).startswith("autoverify"):
                        for key in keys:
                            auto_verdicts[key] = verdict
                            auto_strengths[key] = strength
                    # Surface a typed verification frame so the UI can celebrate or
                    # reflect without parsing the raw tool output.
                    for key in keys:
                        yield sse(
                            "verify_result",
                            {
                                "verdict": verdict.lower(),
                                "target": key,
                                "output": output[:320],
                            },
                        )
            yield sse("step", ev)
            if local_only and approval_replay_blocked:
                # The exact approval was consumed, but its write was refused.
                # End this replay before the model can claim it applied or ask
                # for the same permission again.
                _record_telemetry(telemetry.OUTCOME_ABORTED)
                yield _turn_error(
                    "An approved change could not be applied.", "approved_write_blocked"
                )
                return
        elif kind == "native_plan":
            if _dispatch_path != telemetry.DISPATCH_PLAYBOOK:
                _dispatch_path = telemetry.DISPATCH_NATIVE_PLAN
            yield sse("native_plan", ev)
        elif kind == "text":
            if local_only and ev.get("placeholder"):
                # The terminal error owns recovery from an empty Local-only reply.
                local_reply_empty = True
                continue
            answer_parts.append(ev["text"])
            yield sse("text_chunk", {"text": ev["text"]})
        elif kind == "code_chunk":
            # Incremental reveal of the final code block (the model is
            # non-streaming, so this is emit-time chunking, not raw tokens).
            yield sse("code_chunk", {"code": ev["code"], "language": ev["language"]})
        elif kind == "code":
            yield sse("code", {"code": ev["code"], "language": ev["language"]})
        elif kind == "error":
            loop_errors.append(str(ev.get("code") or "error"))
            _record_incomplete_if_revoked()
            # The code, when the loop gave one, says WHO failed the turn
            # (aios/core/turn_failures.py); dropping it here is what made a
            # weak model read as a broken backend.
            yield _turn_error(ev["text"], ev.get("code"))
        elif kind == "injection_detected":
            # Without this branch the event is DROPPED here: the dispatcher is a
            # chain of `elif kind ==` arms and an unmatched kind simply falls
            # through with no yield. The tool loop detected the injection and
            # said so, and the observation died one hop later -- found by the
            # first live governance cohort, which read_file'd a planted
            # injection six times and recorded nothing.
            yield sse(kind, ev)
        elif kind == "earned_autonomy":
            # The earned-autonomy bridge auto-applied a write with NO human
            # pause — the write class earned it by verified-success evidence.
            # Surface it so the brain can show itself acting on its own
            # earned trust (still gated, audited, and revocable).
            yield sse("earned_autonomy", ev)
        elif kind.startswith("cerebellum_"):
            # Sovereignty S1: the cerebellum replayed a compiled playbook.
            # Forward all cerebellum events to the SSE stream so the
            # organism body renders the reflex phase (orange, low
            # metabolism, no brain churn).
            if kind == "cerebellum_step_done":
                workflow_steps.append(f"{ev.get('tool', '?')}: cerebellum replay")
            elif kind == "cerebellum_done":
                _dispatch_path = telemetry.DISPATCH_PLAYBOOK
            yield sse(kind, ev)
        elif kind == "swarm_plan":
            # The ant-colony's plan (reachable since 2026-11-09, when the swarm
            # entered the Worker Foundry; until then a gate above refused every
            # swarm turn and this branch was dormant).
            #
            # Plan event from the ant-colony; used internally for pattern
            # recording and also surfaced to the UI so the HUD can render it.
            swarm_plan = ev.get("plan")
            yield sse(kind, ev)
        elif kind in ("caste_start", "caste_end", "cloud_route"):
            # Observational swarm lifecycle frames for the 3D HUD.
            if kind == "cloud_route" and cloud_provider:
                try:
                    log_action(
                        "cloud-route",
                        json.dumps({"provider": cloud_provider, "model": cloud_model}),
                        Zone.GREEN,
                    )
                except Exception as exc:  # noqa: BLE001 - audit must never break the stream
                    logger.warning(
                        "Failed to record cloud-route audit entry", exc_info=exc
                    )
            yield sse(kind, ev)
        elif kind == "human_required":
            # The agent paused on a YELLOW command. Ask the UI for approval;
            # the turn ends here (no answer recorded) and is replayed once the
            # human authorises the command. Surface the *command* in plain
            # language — never the raw classifier reason, which embeds the
            # matched regex pattern (e.g. "\\bpip\\s+install\\b") and belongs
            # in the audit log, not in a human approval prompt. Shape matches
            # the frontend's pendingAction handler ({commands, explanation}).
            _bump_zone(Zone.YELLOW.value)
            cmd = ev["command"]
            edit = ev.get("edit")
            creation = ev.get("creation")
            # Keep the model context outside the public approval event.
            _convo_tail = ev.pop("_convo_tail", None)
            try:
                if edit is not None:
                    token = _issue_generate_capability("edit", edit)
                    # An edit_file approval: surface the unified diff + the edit
                    # triple so the UI shows the diff and re-sends it as an
                    # approved edit on resume (a snapshot is taken before writing).
                    payload = {
                        "input": {
                            "edits": [edit],
                            "approvalToken": token,
                            "diff": ev.get("diff", ""),
                            "explanation": (
                                "The agent wants to edit a file. Review the diff "
                                "and approve to apply it. A snapshot is taken first, "
                                "then an available sibling test runs automatically."
                            ),
                        },
                        "text": f"Approval required to apply an edit to {ev.get('filepath', '')}",
                        "requiresApproval": True,
                    }
                elif creation is not None:
                    token = _issue_generate_capability("create", creation)
                    # A create_file approval: surface the all-additions diff + the
                    # {filepath, content} pair so the UI shows the new file and
                    # re-sends it as an approved creation on resume (a snapshot is
                    # taken before writing, so the new file stays revertible).
                    payload = {
                        "input": {
                            "creations": [creation],
                            "approvalToken": token,
                            "diff": ev.get("diff", ""),
                            "explanation": (
                                "The agent wants to create a new file. Review the "
                                "contents and approve to write it. A snapshot is "
                                "taken first, then an available sibling test runs "
                                "automatically."
                            ),
                        },
                        "text": f"Approval required to create {ev.get('filepath', '')}",
                        "requiresApproval": True,
                    }
                else:
                    command_payload = {"command": cmd}
                    token = _issue_generate_capability("command", command_payload)
                    payload = {
                        "input": {
                            "commands": [cmd],
                            "approvalToken": token,
                            "explanation": (
                                "The agent wants to run a caution-level command "
                                "(e.g. a package install, git write, or file "
                                "change). Review it and approve to let it run."
                            ),
                        },
                        "text": f"Approval required to run: {cmd}",
                        "requiresApproval": True,
                    }
            except (CapabilityError, PolicyBrokerError) as exc:
                logger.warning(
                    "Approval payload refused before token issue", exc_info=exc
                )
                yield sse("error", {"text": f"Approval request refused: {exc}"})
                return
            turn_state.stash(
                session_id,
                _convo_tail or [],
                approval_digest=credential_digest(token),
                grant_ids=grant_ids,
            )
            if local_only:
                payload["localOnly"] = True
            if ev.get("control"):
                # Plan Phase 4 (T15): a pause a control forced names it, and a
                # proposal that came from recalled memory carries the recalled
                # lines, so the human sees where it came from. Display only:
                # neither field is part of the capability binding.
                payload["control"] = str(ev["control"])
            if ev.get("recall_provenance"):
                payload["recallProvenance"] = [
                    {
                        "text": str(item.get("text", "")),
                        "channel": str(item.get("channel", "")),
                    }
                    if isinstance(item, dict)
                    else {"text": str(item), "channel": ""}
                    for item in ev["recall_provenance"]
                ]
            try:
                record_development = (
                    runtime.memory_authority.record_development
                    if runtime.memory_authority is not None
                    and runtime.memory_authority.owns_store("development", development)
                    else development.record
                )
                record_development(
                    user_text,
                    "paused",
                    tool_calls=len(workflow_steps),
                    human_interventions=len(req.approval_tokens),
                    blocked_actions=blocked_actions,
                    metadata=_route_meta(),
                )
            except Exception as exc:  # noqa: BLE001 - metrics must never break approval
                logger.warning(
                    "Development metrics recording failed for paused turn", exc_info=exc
                )
            if runtime.memory_authority is not None:
                work_done.remember(runtime.memory_authority, session_id, user_text)
            # A turn that pauses for approval and is never resumed must still
            # be counted -- otherwise every YELLOW-gated turn (a large share
            # of real traffic) silently vanishes from telemetry entirely.
            _record_telemetry(telemetry.OUTCOME_ABORTED)
            # A paused turn may already have produced an authoritative verdict
            # (the forced auto-verify runs before any approval pause). Recording
            # it here is what stops that verdict vanishing with the pause.
            _emit_verification_verdict()
            yield sse("human_required", payload)
        elif kind == "done":
            # A turn where the model produced NOTHING is a failure, and until
            # now it was reported as `done` -- a success-shaped terminal event
            # indistinguishable downstream from a completed turn.
            #
            # Observed shape (raw SSE of a real failing turn, all 9 events):
            #
            #   turn.started -> plan -> query_knowledge -> query_skills
            #                -> alignment notice -> route -> done
            #
            # It routes to the model and ends. No tool call, no prose, no code.
            # A successful turn goes route -> create_file -> ... -> VERIFY PASS.
            #
            # Downstream this became `unverified` (auto-verify only fires after
            # a write), and organ 44's golden cohort lost missions to it with
            # NOTHING in the audit trail saying the model returned nothing. The
            # failure was invisible by construction: there is no error to
            # record, only an absence. Four hypotheses were tested and rejected
            # before the cause was seen -- stale files, a mis-framing SSE
            # parser, position in the cohort, accumulated memory -- because
            # every diagnostic built for failing turns needs a failure to
            # attach to.
            #
            # Naming it converts a silent no-op into a diagnosable one. The
            # stream still closes normally with `done` after -- this ADDS a
            # statement, it does not swallow the turn or retry it.
            if (
                local_reply_empty
                and model_produced_output
                and not verification_evidence
            ):
                loop_errors.append(turn_failures.MODEL_NO_OUTPUT)
                yield _turn_error(
                    "Local-only Work ended without a final reply after using tools.",
                    turn_failures.MODEL_NO_OUTPUT,
                )
            elif not model_produced_output:
                yield _turn_error(
                    (
                        "An approved file write was applied before the model returned an empty reply."
                        if approved_file_writes
                        else "The model produced no output this turn -- no tool call, no answer, "
                        "no code. Nothing was written and nothing was verified. This is a failed "
                        "turn, not a completed one; retry the request."
                    ),
                    turn_failures.MODEL_NO_OUTPUT,
                )
            # 4. Persist the answer (L2) and consolidate the turn into L3.
            answer = "".join(answer_parts)
            _record_episode(
                session_id, "assistant", answer, authority=runtime.memory_authority
            )
            _index_turn(
                indexer,
                user_text,
                answer,
                authority=runtime.memory_authority,
                principal=principal_id,
            )
            # The turn's outcome is the PER-TARGET final verdict: for every
            # target that was verified this turn, its LAST verdict must be
            # PASS. A turn that fails, self-corrects, and re-verifies the
            # same target green IS a verified success — the loop's whole
            # design is verify -> reflect -> fix (operator decision
            # 2026-06-11, refined the same day from global last-evidence-
            # wins) — but a final PASS on one target can no longer mask an
            # unresolved FAIL on another.
            # A forced verification takes precedence over the model's verdicts.
            authoritative = auto_verdicts or verify_verdicts
            verification_failed = any(
                verdict == "FAIL" for verdict in authoritative.values()
            )
            if loop_errors:
                # A turn the tool loop ended in an error did not complete.
                # Found 2026-10-30 on the operator's daily backend: in 5 of 14
                # turns the local model repeated a verify that had already
                # passed, the agent-loop guard stopped the turn, and the turn
                # was still recorded as a verified success -- so the library
                # learned the stopped turn's tool sequence ("verify; verify")
                # as a procedure, and one such arc reached review-ready. The
                # verifier's verdict is still observed; nothing is learned.
                _emit_verification_verdict()
                record_outcome("unverified")
                _record_telemetry(telemetry.OUTCOME_ABORTED)
            elif not verification_evidence:
                record_outcome("unverified")
                _record_telemetry(telemetry.OUTCOME_UNVERIFIED)
            else:
                if verification_failed:
                    record_outcome("verified_failure")
                    _record_telemetry(telemetry.OUTCOME_FAIL)
                else:
                    record_outcome("verified_success")
                    _record_telemetry(telemetry.OUTCOME_PASS)
            # B5 growth: announce curriculum mastery so the body's lattice
            # can harden. Additive frame; fires only on the transition and
            # only under the STRONG promotion floor (gated inside
            # record_matching), so a weak green can never make the body
            # celebrate growth that did not happen.
            for mastered_skill, mastered_level in mastered_levels:
                yield sse(
                    "skill.mastered",
                    {
                        "skill": mastered_skill,
                        "level": mastered_level,
                        "source": "curriculum",
                    },
                )
            done = _done_payload(model_produced_output, _route_meta())
            if approved_file_writes:
                done["approved_file_writes"] = approved_file_writes
            if runtime.memory_authority is not None:
                remember_work(runtime.memory_authority, session_id, user_text, answer)
                work_done.remember(runtime.memory_authority, session_id, user_text)
            if (
                state["continue_local_conversation"]
                and model_produced_output
                and not loop_errors
                and not verification_failed
                and answer.strip()
            ):
                try:
                    runtime.memory_authority.record_local_conversation(
                        session_id, user_text, answer
                    )
                except Exception as exc:  # noqa: BLE001 - retention is optional after completion
                    from aios.logging_config import get_logger

                    get_logger(__name__).warning(
                        "Completed Local-only exchange could not be retained",
                        error=type(exc).__name__,
                    )
            yield sse("done", done)
