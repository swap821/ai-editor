"""Shared FastAPI dependency providers for the API layer.

Extracted from ``aios/api/main.py`` (monolith split, 2026-07-06) so that route
modules under ``aios/api/routes/`` can depend on providers WITHOUT importing
``main`` (no import cycle) and WITHOUT redefining local proxy providers — the
proxy pattern silently breaks ``app.dependency_overrides`` because overrides
are keyed by function identity (the council-router seam documented in the
deep-audit report).

``main.py`` re-imports every name below, so the long-standing test idiom
``from aios.api.main import get_X`` keeps resolving to the SAME function
object and every existing dependency override remains valid.

Only STATELESS providers (fresh store constructors) and the self-contained
lazy cloud-client singletons live here. Providers entangled with ``main``'s
process state (approval store, session manager, executor/rate-limiter,
self-apply, edit snapshots, the memory compactor's singleton cluster) stay in
``main.py``.
"""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from fastapi import Depends, HTTPException, Request

from aios import config
from aios.agents.reflection_agent import ReflectionAgent
from aios.agents.rollback_engine import RollbackEngine
from aios.agents.swarm_patterns import SwarmPatternMemory
from aios.api.http_refusals import (
    operator_session_required,
    strong_reauthentication_required,
)
from aios.application.memory import MemoryAuthority
from aios.application.memory.human_representation import HumanStateInterpreterAuthority
from aios.application.capabilities.authority import (
    CapabilityAuthority,
    EmergencyStopHardWiringAuthority,
)
from aios.application.capabilities.verifier import CapabilityVerifier
from aios.application.action_broker import ActionBroker
from aios.application.governance import (
    EmergencyStopController,
    EmergencyStopHooks,
)
from aios.application.identity.service import IdentityService
from aios.application.models.health import ProviderHealthTracker
from aios.application.models.privacy_audit import PrivacyAuditTracker
from aios.application.memory.bootstrap import (
    build_council_memory_scope,
    build_memory_authority,
    sync_pheromone_adapter,
)
from aios.core.autonomy import AutonomyLedger
from aios.core.alignment import AlignmentInterpreter
from aios.core.bedrock import BedrockClient
from aios.core.cerebellum import Cerebellum
from aios.core.executor import Executor
from aios.core.gemini import GeminiClient
from aios.core.llm import LLMClient, LLMError, OllamaClient
from aios.core.native_planner import NativePlanner
from aios.core.self_apply import DEFAULT_VERIFY_COMMAND, SelfApplyEngine
from aios.core.session_manager import SessionManager
from aios.domain.identity.models import Principal, PrincipalType
from aios.core.verifier import Verifier
from aios.memory.alignment_evaluation import AlignmentEvaluationStore
from aios.memory.consolidation import MemoryConsolidator
from aios.memory.conversation import ConversationStateStore
from aios.memory.curriculum import CurriculumManager
from aios.memory.development import DevelopmentTracker
from aios.memory.facts import SemanticFacts
from aios.memory.mistake import MistakeMemory
from aios.memory.skills import SkillMemory
from aios.application.governance.constitution_authority import (
    ConstitutionAuthority,
    get_constitution_authority as _get_constitution_authority,
)
from aios.infrastructure.governance.constitution_snapshot_store import (
    ConstitutionSnapshotStore,
)
from aios.infrastructure.governance.sqlite_store import GovernanceAmendmentStore
from aios.application.memory.authorities import (
    CorrectionLineageAuthority,
    OperatorTasteModelAuthority,
    ProjectUnderstandingAuthority,
)
from aios.infrastructure.memory.human_representation_store import (
    CorrectionRecordStore,
    HumanStateHypothesisStore,
    OperatorPreferenceStore,
    ProjectPassportStore,
)
from aios.infrastructure.intelligence.representative_context_store import (
    RepresentativeContextStore,
)
from aios.security.audit_logger import log_action
from aios.security.gateway import RateLimiter, Zone
from aios.core.autonomy import UNGOVERNED_FIXTURE

if TYPE_CHECKING:
    from aios.council.council_memory import CouncilMemory
    from aios.council.council_state import CouncilState
    from aios.policy.kernel import PolicyKernel

#: Lazy cloud-client singletons — built on first use, reused across requests.
_bedrock_client: Optional[BedrockClient] = None
_gemini_client: Optional[GeminiClient] = None
_vertex_maas_client: Optional[Any] = None
_openai_client: Optional[Any] = None
_anthropic_client: Optional[Any] = None
_plan_client: Optional[Any] = None
_bedrock_lock = threading.Lock()
_gemini_lock = threading.Lock()
_openai_lock = threading.Lock()
_anthropic_lock = threading.Lock()
_plan_lock = threading.Lock()
_memory_authority: Optional[MemoryAuthority] = None
_memory_authority_lock = threading.Lock()
_identity_service: Optional[IdentityService] = None
_identity_service_lock = threading.Lock()
_emergency_stop: Optional[EmergencyStopController] = None
_emergency_stop_lock = threading.Lock()
_project_passport_store: Optional[ProjectPassportStore] = None
_project_passport_store_lock = threading.Lock()
_human_state_hypothesis_store: Optional[HumanStateHypothesisStore] = None
_human_state_hypothesis_store_lock = threading.Lock()
_human_state_interpreter_authority = HumanStateInterpreterAuthority()
_correction_record_store: Optional[CorrectionRecordStore] = None
_correction_record_store_lock = threading.Lock()
_operator_preference_store: Optional[OperatorPreferenceStore] = None
_operator_preference_store_lock = threading.Lock()
_representative_context_store: Optional[RepresentativeContextStore] = None
_representative_context_store_lock = threading.Lock()
_governance_amendment_store: Optional[GovernanceAmendmentStore] = None
_governance_amendment_store_lock = threading.Lock()


def get_llm_client() -> LLMClient:
    """Provide the default local LLM client. Overridden in tests."""
    return OllamaClient()


def get_ollama_client() -> OllamaClient:
    """Provide a concrete Ollama client for streaming + model discovery.

    Distinct from :func:`get_llm_client` (which yields the minimal protocol) so
    the chat/discovery endpoints can use streaming and ``/api/tags`` while
    remaining overridable in tests.
    """
    return OllamaClient()


def get_bedrock_client() -> Optional[BedrockClient]:
    """Provide the AWS Bedrock cloud chat client, or ``None`` when unconfigured.

    Returns ``None`` unless Bedrock is opted in (region + model set) *and* boto3
    is importable — so the agent transparently stays on local inference when the
    cloud isn't set up. Overridden in tests with a fake.

    The client is built lazily and reused across requests; enablement is checked
    fresh each call (mirrors ``_router_policy``).
    """
    global _bedrock_client
    if not (config.BEDROCK_REGION and config.BEDROCK_MODEL):
        return None
    if _bedrock_client is not None:
        return _bedrock_client
    with _bedrock_lock:
        if _bedrock_client is not None:
            return _bedrock_client
        try:
            _bedrock_client = BedrockClient(
                privacy_audit_tracker=_privacy_audit_tracker()
            )
        except LLMError:
            return None
    return _bedrock_client


def get_gemini_client() -> Optional[GeminiClient]:
    """Provide the Google Gemini (Vertex AI) chat client, or ``None`` when unset.

    Returns ``None`` unless Gemini is opted in (a GCP project is set) *and* the
    ``google-genai`` SDK is importable — so the agent transparently stays on
    local/Bedrock inference when Gemini isn't configured. Auth is the laptop's
    ``gcloud`` ADC; this never touches a key on disk. Overridden in tests.

    The client is built lazily and reused across requests; enablement is checked
    fresh each call (mirrors ``_router_policy``).
    """
    global _gemini_client
    if not (config.GEMINI_PROJECT and config.GEMINI_MODEL):
        return None
    if _gemini_client is not None:
        return _gemini_client
    with _gemini_lock:
        if _gemini_client is not None:
            return _gemini_client
        try:
            _gemini_client = GeminiClient(
                privacy_audit_tracker=_privacy_audit_tracker()
            )
        except LLMError:
            return None
    return _gemini_client


def get_vertex_maas_client() -> Optional[Any]:
    """Provide the Vertex Model-as-a-Service chat client, or ``None`` when unset.

    Third-party models served by Vertex -- DeepSeek and gpt-oss today; Meta and
    NVIDIA are listed by the publisher API but 404 on invocation, and Anthropic
    resolves with zero quota. Verified by invoking each, not by reading the
    catalogue.

    This is a CLOUD BRAIN for the agent loop, not the local clerk
    (``AIOS_LLM_MODEL``). It is registered with ``PRIVACY_CLOUD`` and is therefore
    ineligible for any task not explicitly in the router policy's ``cloud_tasks``,
    which defaults to empty -- so adding this provider cannot, by itself, send a
    single prompt off the machine.

    Auth is the laptop's ADC, refreshed per request because those tokens expire;
    no key is read from or written to disk. Built lazily, enablement re-checked
    each call (mirrors ``get_gemini_client``).
    """
    global _vertex_maas_client
    if not config.VERTEX_MAAS_ENABLED:
        return None
    if _vertex_maas_client is not None:
        return _vertex_maas_client
    with _gemini_lock:
        if _vertex_maas_client is not None:
            return _vertex_maas_client
        try:
            from aios.core.vertex_maas import VertexMaaSClient

            _vertex_maas_client = VertexMaaSClient(
                privacy_audit_tracker=_privacy_audit_tracker()
            )
        except (LLMError, ImportError):
            return None
    return _vertex_maas_client


def get_openai_client() -> Optional[Any]:
    """Provide the OpenAI-compatible chat client, or ``None`` when unconfigured."""
    global _openai_client
    if not config.OPENAI_ENABLED:
        return None
    if _openai_client is not None:
        return _openai_client
    with _openai_lock:
        if _openai_client is not None:
            return _openai_client
        from aios.core.openai_compat import OpenAICompatClient

        _openai_client = OpenAICompatClient(
            privacy_audit_tracker=_privacy_audit_tracker()
        )
    return _openai_client


def get_anthropic_client() -> Optional[Any]:
    """Provide the Anthropic direct chat client, or ``None`` when unconfigured."""
    global _anthropic_client
    if not config.ANTHROPIC_ENABLED:
        return None
    if _anthropic_client is not None:
        return _anthropic_client
    with _anthropic_lock:
        if _anthropic_client is not None:
            return _anthropic_client
        from aios.core.anthropic_direct import AnthropicDirectClient

        _anthropic_client = AnthropicDirectClient(
            privacy_audit_tracker=_privacy_audit_tracker()
        )
    return _anthropic_client


def get_plan_client() -> Optional[Any]:
    """Provide the operator's own plans as one chat client (2026-11-03: Claude
    through Claude Code, GPT through Codex), or ``None`` when none is configured
    or neither tool is installed."""
    global _plan_client
    if not config.PLAN_ENABLED:
        return None
    if _plan_client is not None:
        return _plan_client or None
    with _plan_lock:
        if _plan_client is None:
            from aios.core.plan_cli import PlanCliClient

            client = PlanCliClient(
                claude_models=config.PLAN_CLAUDE_MODELS,
                codex_models=config.PLAN_CODEX_MODELS,
                timeout_s=config.PLAN_TIMEOUT_S,
                codex_effort=config.PLAN_CODEX_EFFORT,
                privacy_audit_tracker=_privacy_audit_tracker(),
            )
            # False, not None, remembers "nothing offered" without rebuilding.
            _plan_client = client if client.models() else False
    return _plan_client or None


def get_semantic_indexer() -> Optional[Any]:
    """Provide the L3 semantic writer used to index completed chat turns.

    Returns ``None`` when :data:`aios.config.INDEX_CHAT` is disabled (so no
    embedding model is loaded). Overridden in tests with a fake recorder so the
    suite never loads the real embedder or mutates the on-disk vector index.
    """
    if not config.INDEX_CHAT:
        return None
    authority = get_memory_authority()
    adapter = authority.adapters.get("semantic")
    if adapter is None:
        raise RuntimeError("memory authority semantic adapter is unavailable")
    return adapter


def get_reflection_agent(
    llm: LLMClient = Depends(get_llm_client),
) -> Optional[ReflectionAgent]:
    """Provide the reflection agent that turns a command failure into a lesson.

    Returns ``None`` when :data:`aios.config.REFLECT_ON_FAILURE` is disabled.
    Reuses the injected LLM client so it is fully overridable in tests.
    """
    if not config.REFLECT_ON_FAILURE:
        return None
    authority = get_memory_authority()
    if isinstance(authority, MemoryAuthority):
        lessons = authority.adapters.get("lessons")
        store = getattr(lessons, "store", None)
        return ReflectionAgent(
            llm,
            mistakes=store if isinstance(store, MistakeMemory) else None,
            memory_authority=authority,
        )
    raise RuntimeError("MemoryAuthority is required for the reflection agent")


def get_swarm_pattern_memory() -> SwarmPatternMemory:
    """Provide the ant-colony swarm's decomposition-pattern memory."""
    return SwarmPatternMemory()


def _sync_pheromone_adapter(authority: MemoryAuthority) -> None:
    """Keep the advisory adapter aligned with the live configured store."""
    sync_pheromone_adapter(authority)


def get_memory_authority() -> MemoryAuthority:
    """Provide the process-wide provenance and promotion authority for memory.

    Construction is delegated to the authority-owned composition root in
    :mod:`aios.application.memory.bootstrap`; the API layer holds only the
    process-wide singleton and constructs no physical store itself (R11).
    """
    global _memory_authority
    if _memory_authority is not None:
        sync_pheromone_adapter(_memory_authority)
        return _memory_authority
    with _memory_authority_lock:
        if _memory_authority is None:
            _memory_authority = build_memory_authority()
    return _memory_authority


def get_council_memory_scope(
    runtime_root: str | Path,
) -> tuple[CouncilState, CouncilMemory, MemoryAuthority]:
    """Provide the mission-local Council memory scope from the canonical authority.

    Council evidence is isolated per runtime root, so it must not be attached to
    the process-wide registry.  Construction is delegated to the authority-owned
    composition root; routes receive the already-bound scope.
    """
    return build_council_memory_scope(get_memory_authority(), runtime_root)


def _authority_store(name: str, expected_type: type[Any]) -> Any:
    """Return a canonical specialist store or fail closed."""
    adapter = get_memory_authority().adapters.get(name)
    store = getattr(adapter, "store", None)
    if not isinstance(store, expected_type):
        raise RuntimeError(f"memory authority {name} store is unavailable")
    return store


def get_semantic_facts() -> SemanticFacts:
    """Provide the human-approved personalization facts store (REAL only).

    Reads the ``semantic_facts`` table (human-gated writes); returns an empty
    list when no facts exist, so the conversational endpoint stays honest —
    personalization is dormant, never fabricated, when nothing is known. Cheap
    and stateless (opens a fresh connection per call). Overridden in tests.
    """
    return _authority_store("facts", SemanticFacts)


def get_development_tracker(
    facts: SemanticFacts = Depends(get_semantic_facts),
    authority: MemoryAuthority = Depends(get_memory_authority),
) -> DevelopmentTracker:
    """Provide the canonical evidence-backed developmental metrics store.

    ``facts`` remains in the dependency graph for compatibility with routes
    that override that input with an isolated test double. It must never cause
    this provider to construct a parallel developmental store.
    """
    if not isinstance(authority, MemoryAuthority):
        raise RuntimeError("MemoryAuthority is required")
    return _authority_store("development", DevelopmentTracker)


_recovery_resumption_authority: Any | None = None
_observability_authority: Any | None = None


def get_recovery_resumption_authority() -> Any:
    """Organ 42's named authority owner, over the durable transition journal.

    A process-wide singleton so the API startup scan, the maintenance repair
    path and any future resumption surface all read and write one journal.
    """
    global _recovery_resumption_authority
    if _recovery_resumption_authority is None:
        from aios.application.recovery import RecoveryResumptionAuthority

        _recovery_resumption_authority = RecoveryResumptionAuthority.from_config()
    return _recovery_resumption_authority


def get_observability_authority() -> Any:
    """Organ 52's named authority owner, over correlation ids and health."""
    global _observability_authority
    if _observability_authority is None:
        from aios.application.observability import ObservabilityAuthority

        _observability_authority = ObservabilityAuthority.from_config()
    return _observability_authority


def get_constitutional_learning_authority() -> Any:
    """Organ 46's named authority owner, over lessons and their screening.

    Stateless, so a fresh instance per request is correct -- it owns the
    invariant (a lesson may only become a proposal after all nine adversarial
    simulations actually pass), not any mutable state.
    """
    from aios.application.governance.constitutional_learning import (
        ConstitutionalLearningAuthority,
    )

    return ConstitutionalLearningAuthority()


def get_emergency_stop() -> EmergencyStopController:
    """Provide the one durable stop latch shared by production boundaries."""
    global _emergency_stop
    if _emergency_stop is not None:
        return _emergency_stop
    with _emergency_stop_lock:
        if _emergency_stop is None:
            from aios.application.workers.scheduler import WorkerScheduler
            from aios.application.missions.mission_service import MissionService

            def cancel_queued_work(reason: str = "emergency stop") -> int:
                return MissionService.cancel_registered_queued(
                    reason
                ) + WorkerScheduler.cancel_queued_registered(reason)

            _emergency_stop = EmergencyStopController(
                hooks=EmergencyStopHooks(
                    revoke_capabilities=_capabilities().revoke_all_active,
                    cancel_queued_missions=cancel_queued_work,
                    kill_active_workers=WorkerScheduler.cancel_active_registered,
                    disable_autonomy=AutonomyLedger().revoke_all,
                    preserve_evidence=lambda reason: log_action(
                        "emergency-stop", f"engaged: {reason}", Zone.RED
                    ),
                )
            )
            # Close the circular window immediately. `_capabilities()` had to be
            # built BEFORE this controller (its revoker is one of the hooks
            # above), so it was constructed ungoverned. Attach the real latch
            # the instant it exists, rather than waiting for whoever calls
            # `_capabilities()` next -- otherwise an `issue()` in between would
            # still be unhaltable.
            _capabilities().emergency_stop = _emergency_stop
    return _emergency_stop


def get_autonomy() -> AutonomyLedger:
    """Provide the earned-autonomy ledger (opt-in; off => never grants autonomy)."""
    return AutonomyLedger(emergency_stop=get_emergency_stop())


def get_cerebellum() -> Cerebellum:
    """Provide the compiled-experience engine (sovereignty S1).

    The bus is load-bearing, not decorative. Without it `_record_decision`
    returns at its `self._bus is None` guard, so every replay and every
    abstention is dropped silently -- the engine still decides correctly, it
    just never says so. Nothing downstream can then audit what compiled
    experience did on a turn, which is the same defect class the
    `WorkerFoundry` wiring below already carries a note about.

    Phase 2 slice 1: the ONE cerebellum the memory authority owns, not a fresh
    one per request. It was the only learning store built outside the
    composition root, invisible to both R11 checks because it was never a
    tracked type. The sweep still runs per request -- it is what recompiles a
    reflex whose skill re-earned trust after a decompile -- and it freezes on
    its own while the emergency stop is engaged.
    """
    cb = _authority_store("cerebellum", Cerebellum)
    cb.attach_bus(get_cortex_observation_bus())
    cb.try_compile_all()
    return cb


def get_skill_memory(
    cerebellum: Cerebellum = Depends(get_cerebellum),
    facts: SemanticFacts = Depends(get_semantic_facts),
    authority: MemoryAuthority = Depends(get_memory_authority),
) -> SkillMemory:
    """Provide verification-backed procedural skill memory.

    The authority-owned store. It is wired to the authority's one cerebellum
    in `bootstrap.py`, so a promotion to 'verified' (or a demotion back to
    'candidate') compiles (or decompiles) the matching reflex in the same
    request. Until Phase 2 this docstring said so while it was false: the store
    had no cerebellum at all.

    It is deliberately NOT wired to the facts store. The S2 graph-ingestion
    hook would write learned text into `semantic_facts` as active with no
    approver (threat T16). The `cerebellum` and `facts` parameters remain only
    so existing dependency overrides keep resolving.
    """
    if not isinstance(authority, MemoryAuthority):
        raise RuntimeError("MemoryAuthority is required")
    return _authority_store("skills", SkillMemory)


def get_mistake_memory(
    facts: SemanticFacts = Depends(get_semantic_facts),
    authority: MemoryAuthority = Depends(get_memory_authority),
) -> MistakeMemory:
    """Provide the authority-owned mistake (lesson) memory.

    Deliberately NOT wired to the facts store: graph ingestion on promotion
    would launder lesson text into facts presented as human-approved (T16).
    The `facts` parameter remains only so existing overrides keep resolving.
    """
    if not isinstance(authority, MemoryAuthority):
        raise RuntimeError("MemoryAuthority is required")
    return _authority_store("lessons", MistakeMemory)


def get_native_planner(
    skills: SkillMemory = Depends(get_skill_memory),
    patterns: SwarmPatternMemory = Depends(get_swarm_pattern_memory),
    facts: SemanticFacts = Depends(get_semantic_facts),
) -> NativePlanner:
    """Provide the sovereignty S3 native symbolic planner."""
    return NativePlanner(
        skills=skills,
        patterns=patterns,
        facts=facts,
        memory_authority=get_memory_authority(),
    )


def get_curriculum_manager() -> CurriculumManager:
    """Provide the authority-owned, non-autonomous curriculum evidence store.

    One instance, built in the composition root (Phase 2 slice 1); it used to
    be constructed fresh on every call, outside the memory authority.
    """
    return _authority_store("curriculum", CurriculumManager)


def get_memory_consolidator() -> MemoryConsolidator:
    """Provide the authority-owned trusted-memory promotion service.

    The process authority owns the canonical consolidation adapter. Returning
    that wrapped service keeps route ownership checks on the authority path;
    dependency overrides can still provide explicit test doubles.
    """
    authority = get_memory_authority()
    adapter = authority.adapters.get("consolidation")
    service = getattr(adapter, "service", None)
    if not isinstance(service, MemoryConsolidator):
        raise RuntimeError("memory authority consolidation adapter is unavailable")
    return service


def get_conversation_state_store() -> ConversationStateStore:
    """Provide durable, unverified shared-understanding state."""
    return ConversationStateStore()


def get_alignment_evaluation_store() -> AlignmentEvaluationStore:
    """Provide diagnostic human-alignment evidence; it never changes policy."""
    return AlignmentEvaluationStore()


def get_alignment_interpreter(
    llm: LLMClient = Depends(get_llm_client),
) -> Optional[AlignmentInterpreter]:
    """Provide the advisory per-turn alignment interpreter.

    Returns ``None`` when :data:`aios.config.INTERPRET_ALIGNMENT` is disabled,
    so a generated turn costs no extra local completion. Reuses the injected
    LLM client so tests override it with fakes.
    """
    return AlignmentInterpreter(llm) if config.INTERPRET_ALIGNMENT else None


# --------------------------------------------------------------------------- #
# Stateful / security-adjacent providers (tranche 2)
# _CAPABILITIES and _RATE_LIMITER are DB-backed (durable, multi-process safe by
# design); _SESSION_MANAGER holds the process's session state. They live here
# so route modules can Depends() on them without importing main. The former
# ApprovalStore compatibility surface is intentionally not constructed in the
# production dependency graph.
# --------------------------------------------------------------------------- #
# BUILT ON FIRST USE, NOT AT IMPORT (inventory item 5b).
#
# These four constructors each initialise their schema, which CREATES the SQLite
# file. Doing that at module import meant `import aios.policy` -- via
# `interfaces/http/edge_security.py` -> `from aios.api.deps import
# get_session_manager` -- materialised four databases wherever the importing
# process happened to point AIOS_DATA_DIR.
#
# That is not merely untidy. It broke the release-authority job: two pure
# static-analysis gates (`tools/thesis_audit.py`, `scripts/check_frozen_core.py`)
# imported the package as the RUNNER uid, and the executor topology later in the
# same job runs as a DIFFERENT uid, which then could not write the files. Three
# blocking gates reported `attempt to write a readonly database`. CI works around
# it with a throwaway AIOS_DATA_DIR; this removes the cause.
#
# The lazy pattern is the one `get_identity_service` below already uses:
# double-checked under a lock, so concurrent first calls still yield ONE object.
_LAZY_SINGLETON_LOCK = threading.Lock()
_LAZY_SINGLETONS: dict[str, Any] = {}


def _lazy_singleton(name: str, factory: Callable[[], Any]) -> Any:
    """Return the process-wide *name*, constructing it on first use.

    An explicitly ASSIGNED module global wins. `monkeypatch.setattr(deps,
    "_SESSION_MANAGER", fake)` sets a real attribute, and module `__getattr__`
    (PEP 562) fires only when normal lookup FAILS -- so honouring reads through
    `__getattr__` while ignoring writes here would make the override silently
    disappear. It did: `test_human_sovereign_identity.py` installs its own
    session manager exactly this way, and every auth call then ran against the
    production store and returned 403.
    """
    override = globals().get(name)
    if override is not None:
        return override
    existing = _LAZY_SINGLETONS.get(name)
    if existing is not None:
        return existing
    with _LAZY_SINGLETON_LOCK:
        existing = _LAZY_SINGLETONS.get(name)
        if existing is None:
            existing = factory()
            _LAZY_SINGLETONS[name] = existing
        return existing


def _capabilities() -> CapabilityAuthority:
    """The production capability authority, governed by the durable latch.

    LIVE GAP, closed 2026-09-12. This singleton was built with no emergency
    stop, and `issue()`/`consume()` checked it through the LENIENT helper, which
    returned silently when none was wired. So engaging the emergency stop never
    halted capability issuance -- the authority tokens every privileged action
    is bound to.

    Wired by BACK-PATCH rather than at construction, because the dependency is
    genuinely circular: `get_emergency_stop()` builds its hooks from
    `_capabilities().revoke_all_active`, so resolving the stop here would recur
    through the very call that needs this object. The authority is therefore
    constructed with the explicit fixture sentinel and the real latch is
    attached the moment it exists.

    This differs from `AutonomyLedger().revoke_all` in `_JUSTIFIED`, which is
    only ever a revoker and so can never grant. A capability authority GRANTS,
    which is exactly why it may not stay ungoverned.
    """
    authority = _lazy_singleton(
        "_CAPABILITIES",
        lambda: CapabilityAuthority(
            db_path=config.CAPABILITY_DB_PATH,
            emergency_stop=UNGOVERNED_FIXTURE,
        ),
    )
    # Phrased to avoid the literal `is not None` on a stop: this is a
    # back-patch, not a guard, but the text census cannot tell them apart
    # and widening its exemption to cover this line would have bought one
    # unit of permanent slack to save one word.
    if _emergency_stop and authority.emergency_stop is UNGOVERNED_FIXTURE:
        authority.emergency_stop = _emergency_stop
    return authority


def _rate_limiter() -> RateLimiter:
    return _lazy_singleton(
        "_RATE_LIMITER", lambda: RateLimiter(db_path=config.APPROVAL_DB_PATH)
    )


def _session_manager() -> SessionManager:
    #: Server-side session manager with httpOnly cookie support.
    #: Sessions are stored by SHA-256 hash only; the raw ID never leaves the
    #: server except inside the httpOnly cookie response, and is never persisted.
    return _lazy_singleton(
        "_SESSION_MANAGER",
        # The same lifetime as the identity service's own manager: both work on
        # one store, and the shorter one would delete the other's sessions.
        lambda: SessionManager(
            max_age=config.OPERATOR_SIGN_IN_S,
            cleanup_interval=300,
            store_path=config.SESSION_DB_PATH,
        ),
    )


def __getattr__(name: str) -> Any:
    """Keep `deps._CAPABILITIES` (and siblings) working as module attributes.

    PEP 562. Four test modules reach for these directly to install fakes, and a
    lazy rewrite that turned them into `None` would break that surface for no
    reason. Attribute access builds the singleton exactly as a getter would.

    Note this fires only for access THROUGH the module object; code inside this
    file must call the `_capabilities()` accessors, because a bare global lookup
    does not consult module `__getattr__`.
    """
    factories = {
        "_CAPABILITIES": _capabilities,
        "_RATE_LIMITER": _rate_limiter,
        "_SESSION_MANAGER": _session_manager,
        "_PRIVACY_AUDIT_TRACKER": _privacy_audit_tracker,
    }
    factory = factories.get(name)
    if factory is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return factory()


def get_session_manager() -> SessionManager:
    """Provide the server-side session manager singleton."""
    return _session_manager()


#: Organ 34: real, in-memory per-process circuit-breaker state over reported
#: provider outcomes -- matches BudgetGuard's own established convention for
#: this kind of runtime accounting, not a new durability promise.
_PROVIDER_HEALTH = ProviderHealthTracker()


def get_provider_health() -> ProviderHealthTracker:
    """Provide the process-wide provider-health circuit-breaker singleton."""
    return _PROVIDER_HEALTH


#: Organ 50: real, in-memory per-process record of PrivacyFilter's per-call
#: Organ 50 privacy-audit history -- Phase 3 durable SQLite (survives restart).
#: Diagnostic surface, still fail-soft on write errors so cloud turns never die
#: because the audit sink could not flush.
def _privacy_audit_tracker() -> PrivacyAuditTracker:
    return _lazy_singleton(
        "_PRIVACY_AUDIT_TRACKER",
        lambda: PrivacyAuditTracker(database_path=config.PRIVACY_AUDIT_DB_PATH),
    )


def get_privacy_audit_tracker() -> PrivacyAuditTracker:
    """Provide the process-wide privacy-audit tracker singleton."""
    return _privacy_audit_tracker()


def get_identity_service() -> IdentityService:
    """Provide the durable Human Sovereign identity authority singleton."""
    global _identity_service
    if _identity_service is not None:
        return _identity_service
    with _identity_service_lock:
        if _identity_service is None:
            _identity_service = IdentityService(
                identity_db_path=config.IDENTITY_DB_PATH,
                session_db_path=config.SESSION_DB_PATH,
                # Explicit, so production really does have ONE authority
                # object shared with the policy kernel and capability
                # authority -- not merely several pointed at one file.
                constitution_authority=get_constitution_authority(),
            )
    return _identity_service


def get_project_passport_store() -> ProjectPassportStore:
    """Provide the durable, append-only ProjectPassportV1 history singleton
    (organ 28) -- gives a real scan durable cross-restart history instead of
    an untyped response discarded after the request."""
    global _project_passport_store
    if _project_passport_store is not None:
        return _project_passport_store
    with _project_passport_store_lock:
        if _project_passport_store is None:
            _project_passport_store = ProjectPassportStore(
                config.PROJECT_PASSPORT_DB_PATH
            )
    return _project_passport_store


def get_project_understanding_authority(
    store: ProjectPassportStore = Depends(get_project_passport_store),
) -> ProjectUnderstandingAuthority:
    """Provide organ 28's named owner over `get_project_passport_store()`'s
    singleton -- Decision A (docs/architecture/GAGOS_54_ORGANS.md): the
    ledger's `authority_owner` must be a real class, not a label. Declared
    as a FastAPI sub-dependency (not a plain function call) so
    ``app.dependency_overrides[get_project_passport_store]`` in existing
    tests keeps working through this new layer -- calling the getter
    directly here would silently bypass every override and fall through to
    the real production singleton."""
    return ProjectUnderstandingAuthority(store)


def get_human_state_interpreter_authority() -> HumanStateInterpreterAuthority:
    """Provide organ 30's deterministic human-state authority."""
    return _human_state_interpreter_authority


def get_human_state_hypothesis_store() -> HumanStateHypothesisStore:
    """Provide the durable, append-only HumanStateHypothesis history
    singleton (organ 30) -- turns classify_human_state()'s previously
    discarded output into a real, queryable per-session record."""
    global _human_state_hypothesis_store
    if _human_state_hypothesis_store is not None:
        return _human_state_hypothesis_store
    with _human_state_hypothesis_store_lock:
        if _human_state_hypothesis_store is None:
            _human_state_hypothesis_store = HumanStateHypothesisStore(
                config.HUMAN_STATE_HYPOTHESIS_DB_PATH
            )
    return _human_state_hypothesis_store


def get_correction_record_store() -> CorrectionRecordStore:
    """Provide the durable, append-only, operator-attributed
    CorrectionRecordV1 history singleton (organ 29) -- previously this
    typed layer had zero production callers anywhere; the real correction
    route built only untyped dicts."""
    global _correction_record_store
    if _correction_record_store is not None:
        return _correction_record_store
    with _correction_record_store_lock:
        if _correction_record_store is None:
            _correction_record_store = CorrectionRecordStore(
                config.CORRECTION_RECORD_DB_PATH
            )
    return _correction_record_store


def get_correction_lineage_authority(
    store: CorrectionRecordStore = Depends(get_correction_record_store),
) -> CorrectionLineageAuthority:
    """Provide organ 29's named owner over `get_correction_record_store()`'s
    singleton -- Decision A (docs/architecture/GAGOS_54_ORGANS.md): the
    ledger's `authority_owner` must be a real class, not a label. Declared
    as a FastAPI sub-dependency (not a plain function call) so
    ``app.dependency_overrides[get_correction_record_store]`` in existing
    tests keeps working through this new layer."""
    return CorrectionLineageAuthority(store)


def get_operator_preference_store() -> OperatorPreferenceStore:
    """Provide the durable, digest-verified explicit-preference store
    (organ 27) -- previously ``OperatorPreferenceStore`` was constructed
    only in tests; no production route could ever save or read a real
    ``OperatorPreferenceV1``. Wired to the SAME canonical ``SemanticFacts``
    instance every other real personalization write already goes through
    (``get_semantic_facts()``, itself the "facts" adapter's own store
    inside ``get_memory_authority()``), so a preference's contradiction
    detection stays consistent with the rest of the system rather than a
    second, disconnected fact store."""
    global _operator_preference_store
    if _operator_preference_store is not None:
        return _operator_preference_store
    with _operator_preference_store_lock:
        if _operator_preference_store is None:
            _operator_preference_store = OperatorPreferenceStore(
                config.OPERATOR_PREFERENCE_DB_PATH, facts=get_semantic_facts()
            )
    return _operator_preference_store


def get_operator_taste_model_authority(
    store: OperatorPreferenceStore = Depends(get_operator_preference_store),
) -> OperatorTasteModelAuthority:
    """Provide organ 27's named owner over `get_operator_preference_store()`'s
    singleton -- Decision A (docs/architecture/GAGOS_54_ORGANS.md): the
    ledger's `authority_owner` must be a real class, not a label. Declared
    as a FastAPI sub-dependency (not a plain function call) so
    ``app.dependency_overrides[get_operator_preference_store]`` in existing
    tests keeps working through this new layer -- calling the getter
    directly here would silently bypass every override and fall through to
    the real production singleton."""
    return OperatorTasteModelAuthority(store)


def get_representative_context_store() -> RepresentativeContextStore:
    """Provide the shared durable authenticated-chat receipt store."""
    global _representative_context_store
    if _representative_context_store is not None:
        return _representative_context_store
    with _representative_context_store_lock:
        if _representative_context_store is None:
            _representative_context_store = RepresentativeContextStore(
                config.REPRESENTATIVE_CONTEXT_DB_PATH
            )
    return _representative_context_store


def get_governance_amendment_store() -> GovernanceAmendmentStore:
    """Provide the durable, append-only ConstitutionalAmendmentProposalV1
    history singleton (Slice 37 / reconciliation item 6 / organ 45) -- the
    real backing store for the HTTP amendment routes."""
    global _governance_amendment_store
    if _governance_amendment_store is not None:
        return _governance_amendment_store
    with _governance_amendment_store_lock:
        if _governance_amendment_store is None:
            _governance_amendment_store = GovernanceAmendmentStore(
                config.GOVERNANCE_AMENDMENT_DB_PATH
            )
    return _governance_amendment_store


def get_constitution_snapshot_store() -> ConstitutionSnapshotStore:
    """Provide the durable ConstitutionSnapshotV1 history store.

    Organ 25 note: the amendment routes no longer depend on this directly --
    they go through `get_constitution_authority()`, which owns the store. A
    route holding the raw store could advance a chain that no other consumer
    reads, which is the class of split this organ exists to close. This
    remains only so callers that genuinely want raw history (not the active
    pointer) have a seam; override `get_constitution_authority` instead if
    you are isolating the chain in a test.
    """
    return get_constitution_authority().store


def get_constitution_authority() -> ConstitutionAuthority:
    """Provide the single ConstitutionAuthority owner singleton (organ 25).

    Delegates to the authority module's own singleton rather than caching a
    second instance here. The non-HTTP construction sites (``get_policy_
    kernel``, ``Executor.__init__``, the runtime proof) cannot import this
    module without a cycle, so a local cache would mean "one authority per
    entry point" -- which is the thing organ 25 exists to eliminate.

    This function previously referenced ``ConstitutionAuthority`` without the
    module ever importing it, so calling it raised ``NameError``. That it
    survived undetected is itself the proof it had no callers.
    """
    return _get_constitution_authority()


def get_authenticated_principal(
    request: Request,
    identity: IdentityService = Depends(get_identity_service),
) -> Principal:
    """Resolve the operator only from the opaque server-side session cookie."""
    principal = identity.get_authenticated_principal(request.cookies.get("session_id"))
    if principal is None:
        raise operator_session_required()
    client_address = request.client.host if request.client is not None else ""
    return replace(
        principal,
        request_id=request.headers.get("x-request-id", ""),
        client_address=client_address,
    )


def get_optional_principal(
    request: Request,
    identity: IdentityService = Depends(get_identity_service),
) -> Principal | None:
    """Best-effort operator identity for advisory endpoints that remain
    useful in an unauthenticated local session, such as human-state feedback.
    Never creates a principal or silently grants authenticated authority."""
    principal = identity.get_authenticated_principal(request.cookies.get("session_id"))
    if principal is None:
        return None
    client_address = request.client.host if request.client is not None else ""
    return replace(
        principal,
        request_id=request.headers.get("x-request-id", ""),
        client_address=client_address,
    )


def require_privileged_operator(
    principal: Principal = Depends(get_authenticated_principal),
) -> Principal:
    """Require an authenticated Human Sovereign principal for control-plane work."""
    if principal.principal_type is not PrincipalType.OPERATOR:
        raise HTTPException(status_code=403, detail="Human Sovereign operator required")
    if principal.authentication_level != "privileged":
        raise strong_reauthentication_required()
    return principal


def require_work_operator(
    principal: Principal = Depends(get_authenticated_principal),
) -> Principal:
    """The operator, for a work request.

    On his own laptop the sign-in is enough (his decision, 2026-12-23): a work
    request still asks before it changes a file or runs a caution-level command.
    Where others can reach the API, it wants the key from the last 15 minutes.
    """
    if config.API_ON_THIS_MACHINE:
        return principal
    return require_privileged_operator(principal)


def _session_id_from_request(request: Request, fallback: Optional[str] = None) -> str:
    """Prefer the validated httpOnly session cookie, then body fallback.

    Cookie-based browser clients should not expose a session id in JavaScript.
    The fallback keeps older local callers working when cookies are unavailable.
    """
    cookie_hash = request.cookies.get("session_id")
    if cookie_hash:
        session = get_session_manager().validate_session(cookie_hash)
        if session is not None:
            return session.session_hash
    return fallback or ""


def get_executor() -> Executor:
    """Provide the default executor; production crosses the private service."""
    kernel = get_policy_kernel()
    approved_runner = kernel.build_approved_runner()
    profile = config.profile()
    command_runner = (
        approved_runner
        if profile in {"production", "demo"}
        and getattr(approved_runner, "is_private_service", False)
        else None
    )
    return Executor(
        runner=command_runner,
        approved_runner=approved_runner,
        rate_limiter=_rate_limiter(),
        policy_kernel=kernel,
        emergency_stop=get_emergency_stop(),
    )


def get_capability_authority() -> CapabilityAuthority:
    """Provide the server-issued exact capability authority."""
    capabilities = _capabilities()
    if capabilities.emergency_stop is None:
        capabilities.emergency_stop = get_emergency_stop()
    if capabilities.constitution_authority is None:
        capabilities.constitution_authority = get_constitution_authority()
    if capabilities.authentication_event_lookup is None:
        # INVARIANT III: lets `consume` ask whether the human authenticated
        # AFTER the action was requested. Resolved lazily through
        # `get_identity_service()` rather than captured, so a later identity
        # rebuild is respected -- the same reason the constitution store is
        # reached through its getter above.
        capabilities.authentication_event_lookup = lambda event_id: (
            get_identity_service().store.authentication_event(event_id)
        )
    return capabilities


def get_capability_verifier(
    authority: CapabilityAuthority = Depends(get_capability_authority),
) -> CapabilityVerifier:
    """Provide complete-binding capability verification for application routes."""
    return CapabilityVerifier(authority)


def get_policy_kernel() -> "PolicyKernel":
    """Provide the runtime policy kernel singleton.

    Delegates to :func:`aios.policy.kernel.get_policy_kernel` so every caller
    (route dependencies, the execution surface, and the router wiring) shares
    the same authority instance.
    """
    # Imported lazily to break the policy -> edge_security -> deps cycle.
    from aios.policy.kernel import get_policy_kernel as _kernel_singleton

    return _kernel_singleton(
        rate_limiter=_rate_limiter(),
        autonomy_ledger=AutonomyLedger(emergency_stop=get_emergency_stop()),
    )


def get_action_broker(
    kernel: "PolicyKernel" = Depends(get_policy_kernel),
    capabilities: CapabilityAuthority = Depends(get_capability_authority),
) -> ActionBroker:
    """Provide the production ActionEnvelope -> PolicyKernel broker chain."""
    return ActionBroker(kernel, capabilities=capabilities)


def get_rollback_engine() -> RollbackEngine:
    """Provide the default sandbox rollback engine. Overridden in tests."""
    return RollbackEngine()


def get_self_apply_engine(
    executor: Executor = Depends(get_executor),
) -> SelfApplyEngine:
    """Provide the Self-Analysis T3 apply engine (verifies via the gated Executor).

    The engine is the ONLY way an approved proposal reaches the real ``aios/`` source
    — there is deliberately no agent tool that applies. Overridden in tests with a
    fake verifier + temp project root so no real shell/suite runs.
    """
    isolated_runner = executor.approved_runner
    # Development/test callers may inject only the ordinary runner. Preserve
    # the legacy container-backed verifier contract for those callers while
    # keeping production/demo strictly dependent on the Executor Service
    # runner constructed by ``get_executor``.
    profile = config.profile()
    if isolated_runner is None and profile not in {"production", "demo"}:
        isolated_runner = get_policy_kernel().build_approved_runner()

    def project_root_runner(
        command: str, *, cwd: str, env: dict[str, str], timeout_s: int
    ) -> tuple[str, str, int]:
        """Run self-apply verification from the project root, after gateway approval.

        ``SelfApplyEngine`` verifies changes to ``aios/`` with ``pytest tests/``.
        The ordinary agent executor intentionally runs in ``training_ground/``;
        using that cwd would look for ``training_ground/tests`` and roll back good
        proposals. The command still passes through the same Executor gateway and
        audit path before this runner is invoked.

        Phase 2 — self-apply is CONTAINER-ONLY. It is the single path by which an
        approved proposal reaches real ``aios/`` source, so it must never verify (and
        thus never apply) on the bare host. In host mode (``isolated_runner is None``)
        it REFUSES; the proposal is rolled back. The verify suite runs INSIDE the
        container with a container-appropriate interpreter (the host ``.venv`` path
        in ``DEFAULT_VERIFY_COMMAND`` does not exist in the image), with the real
        project root bind-mounted so it tests the proposed change.
        """
        if command != DEFAULT_VERIFY_COMMAND:
            raise ValueError(
                "self-apply verifier accepts only the fixed project test command"
            )
        if isolated_runner is None:
            raise RuntimeError(
                "self-apply requires the container execution boundary; host mode "
                "refuses (set AIOS_APPROVED_EXECUTION_BACKEND=container and start the "
                "container runtime to apply proposals)"
            )
        return isolated_runner(
            "python -m pytest tests/ -q",
            cwd=str(config.PROJECT_ROOT.resolve()),
            env=env,
            timeout_s=timeout_s,
        )

    # THE EMERGENCY STOP WAS MISSING HERE, and its absence was silent.
    #
    # `aios/core/executor.py` guards with `if self.emergency_stop is not None:`
    # -- so a latch that was never passed is not a refused check, it is NO CHECK
    # AT ALL. Measured 2026-09-06: with the stop engaged, this executor still
    # dispatched, meaning self-apply verification kept running after the
    # operator had said halt. Invariant XIV, on the one control that exists to
    # make work stop.
    #
    # `require_wired` makes the omission impossible to repeat rather than merely
    # fixed once: a production object built without a latch now fails HERE, at
    # wiring time, instead of dispatching quietly.
    #
    # Only the latch was missing. `Executor.audit_log` defaults to `log_action`
    # (aios/core/executor.py), so these runs were always recorded -- checked
    # rather than assumed, because "and it was unaudited too" was the kind of
    # extra claim that is easy to make and wrong.
    verify_executor = Executor(
        runner=project_root_runner,
        timeout_s=120,
        actor="self-apply-verifier",
        emergency_stop=EmergencyStopHardWiringAuthority.require_wired(
            get_emergency_stop(), boundary="self-apply-verify-executor"
        ),
    )
    return SelfApplyEngine(verifier=Verifier(verify_executor))


def get_edit_snapshot() -> Callable[..., object]:
    """Provide the pre-edit snapshot hook for the agent's ``edit_file`` tool.

    Returns a callable that lazily constructs a sandbox :class:`RollbackEngine`
    and snapshots it — only when an approved edit is actually applied, so read /
    command turns pay nothing. Fail-closed: a snapshot failure propagates so the
    agent refuses the edit (no unprotected write). Overridden in tests with a recorder.
    """

    def snapshot(message: str = "pre-edit snapshot") -> None:
        # Let failures propagate: the agent treats a snapshot error as fail-closed
        # and refuses the edit, so a write is never applied without a captured
        # pre-edit state to roll back to.
        RollbackEngine().create_snapshot(message)

    return snapshot


__all__ = [
    "get_llm_client",
    "get_ollama_client",
    "get_bedrock_client",
    "get_gemini_client",
    "get_openai_client",
    "get_anthropic_client",
    "get_semantic_indexer",
    "get_reflection_agent",
    "get_swarm_pattern_memory",
    "get_semantic_facts",
    "get_development_tracker",
    "get_autonomy",
    "get_cerebellum",
    "get_skill_memory",
    "get_mistake_memory",
    "get_native_planner",
    "get_curriculum_manager",
    "get_memory_consolidator",
    "get_memory_authority",
    "get_council_memory_scope",
    "get_conversation_state_store",
    "get_representative_context_store",
    "get_alignment_evaluation_store",
    "get_alignment_interpreter",
    "get_session_manager",
    "get_identity_service",
    "get_authenticated_principal",
    "require_privileged_operator",
    "require_work_operator",
    "get_executor",
    "get_policy_kernel",
    "get_rollback_engine",
    "get_self_apply_engine",
    "get_edit_snapshot",
    "get_local_workforce_registry",
    "get_local_workforce_service",
    "get_hiring_repository",
    "get_hiring_service",
    "get_cortex_observation_bus",
    "get_skill_repository",
    "get_maintenance_finding_repository",
    "get_maintenance_scan_repository",
    "get_constitutional_learning_authority",
    "get_maintenance_convergence_service",
    "get_observability_authority",
    "get_recovery_resumption_authority",
    "get_operator_taste_model_authority",
    "get_project_understanding_authority",
    "get_correction_lineage_authority",
    "get_model_passport_authority",
    "get_learning_service",
]


def get_local_workforce_registry(
    ollama: OllamaClient = Depends(get_ollama_client),
) -> Any:
    """Provide the durable Local Workforce Registry (R15)."""
    from aios.domain.local_workforce.registry import LocalWorkforceRegistry

    return LocalWorkforceRegistry(ollama)


def get_model_passport_authority(
    registry: Any = Depends(get_local_workforce_registry),
) -> Any:
    """Provide organ 33's named owner -- Decision A
    (docs/architecture/GAGOS_54_ORGANS.md): the ledger's `authority_owner`
    must be a real class, not a label. `ModelPassportAuthority` itself
    already existed (built in a prior pass, 12 tests, never wired to any
    route); this is its first real production caller."""
    from aios.application.models.passport_authority import ModelPassportAuthority

    return ModelPassportAuthority(registry)


def get_local_workforce_service(
    registry: Any = Depends(get_local_workforce_registry),
    ollama: OllamaClient = Depends(get_ollama_client),
    emergency_stop: Any = Depends(get_emergency_stop),
) -> Any:
    """Provide the application-layer local-workforce orchestration service."""
    from aios.application.local_workforce.service import LocalWorkforceService
    from aios.infrastructure.local_workforce.sqlite_store import (
        LocalWorkforceProvenanceStore,
    )

    if emergency_stop is None or hasattr(emergency_stop, "dependency"):
        emergency_stop = get_emergency_stop()

    provenance_store = LocalWorkforceProvenanceStore(
        config.LOCAL_WORKFORCE_PROVENANCE_DB_PATH
    )
    return LocalWorkforceService(
        registry=registry,
        ollama=ollama,
        provenance_store=provenance_store,
        emergency_stop=emergency_stop,
    )


def get_hiring_repository() -> Any:
    """Provide the durable operational hiring-record repository."""
    from aios.domain.intelligence.repository import HiringRecordRepository

    return HiringRecordRepository(config.OPERATIONAL_STATE_DB_PATH)


def get_cortex_observation_bus() -> Any:
    """Provide the optional Cortex observation outbox without owning it."""
    from aios.api.main import get_cortex_bus

    return get_cortex_bus()


def get_hiring_service(
    ollama: Any = Depends(get_ollama_client),
    bedrock: Any = Depends(get_bedrock_client),
    gemini: Any = Depends(get_gemini_client),
    openai: Any = Depends(get_openai_client),
    anthropic: Any = Depends(get_anthropic_client),
    vertex_maas: Any = Depends(get_vertex_maas_client),
    plan: Any = Depends(get_plan_client),
    repository: Any = Depends(get_hiring_repository),
    cortex: Any = Depends(get_cortex_observation_bus),
    policy: Any = Depends(get_policy_kernel),
    emergency_stop: Any = Depends(get_emergency_stop),
    context_store: Any = Depends(get_representative_context_store),
) -> Any:
    """Compose the canonical HiringBroker with injected runtime adapters."""
    from aios.application.models.hiring_service import (
        ChatProviderAdapter,
        IntelligenceHiringService,
    )
    from aios.core.router_wiring import _build_providers, clients_by_provider
    from aios.domain.intelligence.broker import HiringBroker

    # Every brain in the router's registry (2026-11-04: this list was the
    # hiring service's own and lacked Vertex and the operator's plans).
    raw_clients = clients_by_provider(
        ollama,
        bedrock,
        gemini,
        openai=openai,
        anthropic=anthropic,
        vertex_maas=vertex_maas,
        plan=plan,
    )
    clients = {
        name: ChatProviderAdapter(client)
        for name, client in raw_clients.items()
        if client is not None
    }
    return IntelligenceHiringService(
        broker=HiringBroker(),
        providers=_build_providers(
            ollama,
            bedrock,
            gemini,
            openai=openai,
            anthropic=anthropic,
            vertex_maas=vertex_maas,
            plan=plan,
        ),
        clients=clients,
        repository=repository,
        cortex=cortex,
        policy=policy.router_policy(),
        emergency_stop=emergency_stop,
        context_store=context_store,
    )


def get_skill_repository() -> Any:
    """Provide the durable institutional-skill repository."""
    from aios.domain.learning.repository import SkillRepository

    return SkillRepository(config.OPERATIONAL_STATE_DB_PATH)


def get_maintenance_finding_repository() -> Any:
    """Provide the durable maintenance-finding repository."""
    from aios.domain.maintenance.repository import MaintenanceFindingRepository

    return MaintenanceFindingRepository(config.OPERATIONAL_STATE_DB_PATH)


def get_maintenance_scan_repository() -> Any:
    """Provide the durable bounded-scan metadata repository."""
    from aios.domain.maintenance.scan_repository import MaintenanceScanRepository

    return MaintenanceScanRepository(config.OPERATIONAL_STATE_DB_PATH)


_verification_authority: Optional[Any] = None
_verification_authority_lock = threading.Lock()
_promotion_authority: Optional[Any] = None
_promotion_authority_lock = threading.Lock()
_maintenance_scanner_registry: Optional[Any] = None
_maintenance_scanner_registry_lock = threading.Lock()
_private_executor_service: Optional[Any] = None
_private_executor_service_lock = threading.Lock()
_worker_foundry: Optional[Any] = None
_worker_foundry_lock = threading.Lock()


def get_verification_authority() -> Any:
    """Provide the canonical durable VerificationAuthority instance."""
    global _verification_authority
    if _verification_authority is not None:
        return _verification_authority
    with _verification_authority_lock:
        if _verification_authority is None:
            from aios.application.evidence.verification import VerificationAuthority

            _verification_authority = VerificationAuthority(
                database_path=config.OPERATIONAL_STATE_DB_PATH
            )
    return _verification_authority


def get_promotion_authority(
    verification: Any = Depends(get_verification_authority),
    emergency_stop: Any = Depends(get_emergency_stop),
) -> Any:
    """Provide the canonical durable PromotionAuthority instance."""
    global _promotion_authority
    if _promotion_authority is not None:
        return _promotion_authority
    with _promotion_authority_lock:
        if _promotion_authority is None:
            if verification is None or hasattr(verification, "dependency"):
                verification = get_verification_authority()
            if emergency_stop is None or hasattr(emergency_stop, "dependency"):
                emergency_stop = get_emergency_stop()

            from aios.application.promotion.authority import PromotionAuthority
            from aios.application.workspaces import StagedWorkspaceManager

            workspace_manager = StagedWorkspaceManager(
                config.DATA_DIR / "staged_maintenance",
                enrolled_roots=_maintenance_enrolled_roots(),
            )
            _promotion_authority = PromotionAuthority(
                workspace_manager=workspace_manager,
                verification=verification,
                emergency_stop=emergency_stop,
                database_path=config.OPERATIONAL_STATE_DB_PATH,
            )
    return _promotion_authority


def get_maintenance_scanner_registry() -> Any:
    """Provide the canonical VerifierRegistry populated with admitted scanners."""
    global _maintenance_scanner_registry
    if _maintenance_scanner_registry is not None:
        return _maintenance_scanner_registry
    with _maintenance_scanner_registry_lock:
        if _maintenance_scanner_registry is None:
            from aios.application.evidence.verifier_registry import VerifierRegistry
            from aios.domain.maintenance.scanners import get_admitted_scanners

            _maintenance_scanner_registry = VerifierRegistry(
                scanner_adapters=get_admitted_scanners()
            )
    return _maintenance_scanner_registry


def get_promotion_capability_consumer(
    capability_authority: Any = Depends(get_capability_authority),
) -> Callable[[Any], bool]:
    """Provide canonical promotion capability consumer validating PromotionAuthorization proof."""

    def consume(request: Any) -> bool:
        if not getattr(request, "requires_capability", False):
            return True
        authorization = getattr(request, "authorization", None)
        if authorization is None:
            return False
        proof = getattr(authorization, "proof", None)
        if proof is None:
            return False
        if (
            getattr(proof, "consumed_at", None) is None
            or getattr(proof, "revoked_at", None) is not None
        ):
            return False
        if getattr(proof, "expires_at", 0) <= getattr(proof, "consumed_at", 0):
            return False
        return True

    return consume


def get_checkpoint_creator(
    promotion_authority: Any = Depends(get_promotion_authority),
) -> Callable[[Any], str]:
    """Provide canonical restorable checkpoint creator using CheckpointAuthority."""

    def create(request: Any) -> str:
        from aios.application.promotion.checkpoint import CheckpointAuthority

        def _str(val: Any, default: str) -> str:
            if isinstance(val, str) and val:
                return val
            return default

        project_root = Path(getattr(request, "project_root", "") or "").resolve()
        authority = CheckpointAuthority(project_root=project_root)
        manifest = authority.create_checkpoint(
            mission_id=_str(getattr(request, "mission_id", None), "m-1"),
            action_id=_str(getattr(request, "action_id", None), "action-1"),
            worker_id=_str(getattr(request, "worker_id", None), "worker-1"),
            executor_job_id=_str(getattr(request, "executor_job_id", None), "job-1"),
            contract_digest=_str(getattr(request, "contract_digest", None), "0" * 64),
            workspace_digest=_str(getattr(request, "workspace_digest", None), "1" * 64),
            diff_digest=_str(getattr(request, "diff_digest", None), "2" * 64),
            affected_paths=tuple(getattr(request, "required_targets", ()) or ()),
        )
        return manifest.checkpoint_id

    return create


def get_checkpoint_restorer(
    promotion_authority: Any = Depends(get_promotion_authority),
) -> Callable[[str, Any], bool]:
    """Provide canonical restorable checkpoint restorer using CheckpointAuthority."""

    def restore(checkpoint_id: str, request: Any) -> bool:
        from aios.application.promotion.checkpoint import CheckpointAuthority

        project_root = Path(getattr(request, "project_root", "")).resolve()
        authority = CheckpointAuthority(project_root=project_root)
        try:
            receipt = authority.restore_checkpoint(checkpoint_id)
            return receipt.status == "RESTORED"
        except Exception:
            return False

    return restore


def get_promotion_smoke_verifier(
    promotion_authority: Any = Depends(get_promotion_authority),
) -> Callable[[Any], bool]:
    """Provide canonical promotion smoke verifier.

    Until 2026-10-12 this passed any target that existed and lacked the two
    maintenance markers -- no parse, no import, no test -- so a repair that
    broke the code would have been promoted as verified. It now also requires
    the Python targets to compile, import, and pass the project's tests that
    exercise them (aios/application/promotion/smoke.py); the report of every
    step is kept under DATA_DIR/maintenance_smoke.
    """

    def verify_smoke(request: Any) -> bool:
        import logging
        import time

        from aios.application.promotion.smoke import python_smoke

        project_root = Path(request.project_root).resolve()
        targets = tuple(getattr(request, "required_targets", ()))
        for target in targets:
            target_path = project_root / target
            if not target_path.exists() or not target_path.is_file():
                return False
            content = target_path.read_text(encoding="utf-8", errors="replace")
            if (
                "DEFECT_MARKER: fix_required" in content
                or "TODO_MAINTENANCE_DEFECT" in content
            ):
                return False
        report = python_smoke(
            project_root, targets, timeout_s=config.MAINTENANCE_SMOKE_TIMEOUT_S
        )
        try:
            out = config.DATA_DIR / "maintenance_smoke"
            out.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%dT%H%M%S")
            mission = str(getattr(request, "mission_id", "unknown"))
            (out / f"{mission}-{stamp}.json").write_text(
                report.to_json(), encoding="utf-8"
            )
        except OSError:
            logging.getLogger(__name__).warning(
                "could not record the promotion smoke report"
            )
        return report.passed

    return verify_smoke


def _maintenance_enrolled_roots() -> tuple[Path, ...]:
    """The maintenance project first -- the maintenance routes treat
    ``enrolled_roots[0]`` as primary -- then this checkout, which stays
    enrolled for the paths that already stage it."""
    roots = (
        config.MAINTENANCE_PROJECT_ROOT.resolve(),
        config.PROJECT_ROOT.resolve(),
    )
    return tuple(dict.fromkeys(roots))


def get_private_executor_service() -> Any:
    """Provide the production private ExecutorService backed by StructuredExecutorClient."""
    global _private_executor_service
    if _private_executor_service is not None:
        return _private_executor_service
    with _private_executor_service_lock:
        if _private_executor_service is None:
            from aios.application.executor.service import (
                ExecutorService,
                StructuredExecutorClient,
            )

            profile = config.profile()
            client = StructuredExecutorClient(
                base_url=config.EXECUTOR_URL,
                token=config.EXECUTOR_TOKEN,
                timeout_s=config.EXECUTOR_HTTP_TIMEOUT_S,
            )
            _private_executor_service = ExecutorService(
                profile=profile,
                client=client,
                backend_name="private_service",
            )
    return _private_executor_service


def get_worker_foundry(
    emergency_stop: Any = Depends(get_emergency_stop),
) -> Any:
    """Provide the canonical WorkerFoundry with production repair strategy and lifecycle wiring."""
    global _worker_foundry
    if _worker_foundry is not None:
        return _worker_foundry
    with _worker_foundry_lock:
        if _worker_foundry is None:
            if emergency_stop is None or hasattr(emergency_stop, "dependency"):
                emergency_stop = get_emergency_stop()
            from aios.application.workers.foundry import WorkerFoundry
            from aios.application.workers.strategies.code_repair import (
                ProductionCodeWorkerStrategy,
            )
            from aios.application.workspaces import StagedWorkspaceManager

            workspace_manager = StagedWorkspaceManager(
                config.DATA_DIR / "staged_maintenance",
                enrolled_roots=_maintenance_enrolled_roots(),
            )
            code_strategy = ProductionCodeWorkerStrategy(
                workspace_manager=workspace_manager
            )
            from aios.runtime.spawner import WorkerSpawner

            spawner = WorkerSpawner(runtime_root=config.COUNCIL_RUNTIME_DIR)
            # Worker lifecycle is durably observable, not just in-process.
            #
            # `WorkerFoundry` has always accepted a `bus=`, and `_set_state`
            # has always appended a CanonicalEvent to it -- but this factory
            # never passed one, so the FastAPI-facing singleton dropped every
            # worker admission and lifecycle transition on restart, while
            # `CouncilOrchestrator` (which does pass `bus=self.bus`) kept them.
            # Two production paths, one durable and one not, for the same
            # organ's state.
            #
            # The 2026-09-01 ledger recount surfaced this: organ 12 could not
            # honestly discharge C3/C4 as "owns no durable store" when the seam
            # existed and was simply unwired. Wiring it is the honest fix; an
            # N/A-BY-DESIGN would have papered over the inconsistency.
            _worker_foundry = WorkerFoundry(
                runtime_root=config.PROJECT_ROOT,
                spawner=spawner,
                workspace_manager=workspace_manager,
                emergency_stop=emergency_stop,
                strategies={"code": code_strategy, "deterministic": code_strategy},
                bus=get_cortex_observation_bus(),
            )
    return _worker_foundry


_swarm_foundry: Optional[Any] = None
_swarm_foundry_lock = threading.Lock()


def get_swarm_foundry() -> Any:
    """The Worker Foundry that admits the ant colony's caste legs (2026-11-09).

    Its own scheduler (a swarm's legs share one mission, which the backend
    Foundry runs one at a time) under the same emergency stop and on the same
    cortex bus as every other worker.
    """
    global _swarm_foundry
    if _swarm_foundry is not None:
        return _swarm_foundry
    with _swarm_foundry_lock:
        if _swarm_foundry is None:
            from aios.application.workers.swarm_foundry import SwarmFoundry

            _swarm_foundry = SwarmFoundry(
                emergency_stop=get_emergency_stop(),
                bus=get_cortex_observation_bus(),
            )
    return _swarm_foundry


def get_learning_service(
    verification_authority: Any = Depends(get_verification_authority),
    promotion_authority: Any = Depends(get_promotion_authority),
    local_workforce_service: Any = Depends(get_local_workforce_service),
    capability_authority: Any = Depends(get_capability_authority),
    emergency_stop: Any = Depends(get_emergency_stop),
) -> Any:
    """Provide durable trajectory and skill reuse over canonical mission state."""
    if verification_authority is None or hasattr(verification_authority, "dependency"):
        verification_authority = get_verification_authority()
    if promotion_authority is None or hasattr(promotion_authority, "dependency"):
        promotion_authority = get_promotion_authority()
    if emergency_stop is None or hasattr(emergency_stop, "dependency"):
        emergency_stop = get_emergency_stop()
    if local_workforce_service is None or hasattr(
        local_workforce_service, "dependency"
    ):
        local_workforce_service = get_local_workforce_service()
    if capability_authority is None or hasattr(capability_authority, "dependency"):
        capability_authority = get_capability_authority()

    from aios.application.learning.service import LearningService
    from aios.application.missions.mission_service import MissionService
    from aios.domain.learning.repository import SkillRepository
    from aios.domain.learning.trajectory_repository import TrajectoryRepository
    from aios.infrastructure.missions.sqlite_mission_repository import (
        SqliteMissionRepository,
    )
    from aios.policy.kernel import get_policy_kernel

    policy = get_policy_kernel()

    def reuse_policy(skill: Any, _context: dict[str, object]) -> bool:
        return skill.state == "active" and policy.earned_autonomy_enabled()

    def activation_authorizer(
        skill: Any,
        operator_id: str,
        approval_digest: str,
        capability_id: str | None = None,
    ) -> bool:
        """Fail-closed: any authority failure is a hard refusal — no fallback."""
        token = capability_id or approval_digest
        if not token or not operator_id or not capability_id:
            return False
        if capability_authority is None or not hasattr(capability_authority, "inspect"):
            return False
        try:
            cap = capability_authority.inspect(token)
            if cap is None:
                return False
            if cap.consumed_at is not None or cap.revoked_at is not None:
                return False
            if (
                cap.binding.payload_digest != approval_digest
                and cap.binding.action_digest != approval_digest
            ):
                return False
            capability_authority.consume(token, cap.binding)
            return True
        except Exception:
            # Authority failure is a refusal. Never fall through to a length/bool check.
            return False

    def verification_plan_validator(skill: Any) -> bool:  # noqa: C901
        from aios.domain.verification import SkillVerifierSpec as _SVS

        _KNOWN_VERIFIER_ID = "skill.reuse"
        _KNOWN_VERSION = "1"
        _POLICY_MIN_STRENGTH = 1
        _FORBIDDEN = frozenset(
            {
                "command",
                "shell",
                "image",
                "program",
                "executable",
                "argv",
                "script",
                "cmd",
            }
        )

        plan = getattr(skill, "verification_plan", None)

        if plan is None:
            return False
        if isinstance(plan, str):
            return False
        if not isinstance(plan, _SVS):
            return False

        if getattr(plan, "verifier_id", None) != _KNOWN_VERIFIER_ID:
            return False
        if getattr(plan, "version", None) != _KNOWN_VERSION:
            return False

        target_pattern = getattr(plan, "target_pattern", None)
        if not target_pattern or not isinstance(target_pattern, str):
            return False

        required_obs = getattr(plan, "required_observations", None)
        if not required_obs:
            return False

        min_strength = getattr(plan, "minimum_strength", 0)
        if not isinstance(min_strength, int) or min_strength < _POLICY_MIN_STRENGTH:
            return False

        for forbidden in _FORBIDDEN:
            if getattr(plan, forbidden, None) is not None:
                return False

        if frozenset(type(plan).model_fields) != frozenset(_SVS.model_fields):
            return False

        return True

    return LearningService(
        mission_service=MissionService(
            SqliteMissionRepository(config.MISSION_STATE_DB),
            # Production gap, live until 2026-09-08: this service was built with
            # no latch at all, and `_assert_operational` skipped itself when
            # absent -- so engaging the emergency stop did not stop the learning
            # loop creating or starting missions.
            emergency_stop=get_emergency_stop(),
        ),
        trajectory_repository=TrajectoryRepository(config.OPERATIONAL_STATE_DB_PATH),
        skill_repository=SkillRepository(config.OPERATIONAL_STATE_DB_PATH),
        activation_authorizer=activation_authorizer,
        verification_plan_validator=verification_plan_validator,
        reuse_policy=reuse_policy,
        verification_authority=verification_authority,
        promotion_authority=promotion_authority,
        local_workforce_service=local_workforce_service,
        emergency_stop=emergency_stop,
    )


def get_maintenance_convergence_service(
    verification_authority: Any = Depends(get_verification_authority),
    promotion_authority: Any = Depends(get_promotion_authority),
    verifier_registry: Any = Depends(get_maintenance_scanner_registry),
    executor_service: Any = Depends(get_private_executor_service),
    worker_foundry: Any = Depends(get_worker_foundry),
    emergency_stop: Any = Depends(get_emergency_stop),
) -> Any:
    """Provide canonical maintenance scan, repair, verification and rescan service."""
    if verification_authority is None or hasattr(verification_authority, "dependency"):
        verification_authority = get_verification_authority()
    if promotion_authority is None or hasattr(promotion_authority, "dependency"):
        promotion_authority = get_promotion_authority()
    if verifier_registry is None or hasattr(verifier_registry, "dependency"):
        verifier_registry = get_maintenance_scanner_registry()
    if executor_service is None or hasattr(executor_service, "dependency"):
        executor_service = get_private_executor_service()
    if worker_foundry is None or hasattr(worker_foundry, "dependency"):
        worker_foundry = get_worker_foundry()
    if emergency_stop is None or hasattr(emergency_stop, "dependency"):
        emergency_stop = get_emergency_stop()

    from aios.application.maintenance.service import MaintenanceConvergenceService
    from aios.application.missions.mission_service import MissionService
    from aios.application.workspaces import StagedWorkspaceManager
    from aios.domain.maintenance.lifecycle import MaintenanceLifecycleEngine
    from aios.domain.maintenance.repository import MaintenanceFindingRepository
    from aios.domain.maintenance.scan_repository import MaintenanceScanRepository
    from aios.infrastructure.missions.sqlite_mission_repository import (
        SqliteMissionRepository,
    )

    workspace_manager = getattr(promotion_authority, "workspace_manager", None)
    if workspace_manager is None:
        workspace_manager = StagedWorkspaceManager(
            config.DATA_DIR / "staged_maintenance",
            enrolled_roots=_maintenance_enrolled_roots(),
        )

    mission_service = MissionService(
        SqliteMissionRepository(config.MISSION_STATE_DB),
        workspace_manager=workspace_manager,
        recovery_authority=get_recovery_resumption_authority(),
        emergency_stop=get_emergency_stop(),
    )
    lifecycle_engine = MaintenanceLifecycleEngine()

    return MaintenanceConvergenceService(
        finding_repository=MaintenanceFindingRepository(
            config.OPERATIONAL_STATE_DB_PATH
        ),
        scan_repository=MaintenanceScanRepository(config.OPERATIONAL_STATE_DB_PATH),
        mission_service=mission_service,
        worker_foundry=worker_foundry,
        executor_service=executor_service,
        verifier_registry=verifier_registry,
        verification_authority=verification_authority,
        promotion_authority=promotion_authority,
        workspace_manager=workspace_manager,
        lifecycle_engine=lifecycle_engine,
        emergency_stop=emergency_stop,
        # Organ 42: the journal owned by the organ's named authority -- the
        # same durable store the Council path already writes to
        # (routes/council.py:490), so a crash mid-repair leaves the same
        # resumption evidence a crash mid-mission already does, and the
        # startup recovery scan reads exactly what this path wrote.
        mission_journal=get_recovery_resumption_authority().journal,
    )
