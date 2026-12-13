from __future__ import annotations

from typing import Any, Callable, Mapping, Optional, Sequence

from fastapi import HTTPException

from aios import config
from aios.core import catalog, model_availability, router
from aios.core.catalog import catalog_models
from aios.core.failover import FailoverChatClient
from aios.core.model_selector import (
    TASK_FAST,
    select_model,
    supports_tool_protocol,
)
from aios.logging_config import get_logger

logger = get_logger(__name__)

__all__ = [
    "_resolve_local_model",
    "_AUTO_IDS",
    "_router_policy",
    "_build_providers",
    "_client_for",
    "_maybe_llm_picker",
    "_provider_name",
    "_active_route",
    "_route_metrics",
    "_select_chat_client",
]


def _resolve_local_model(model_id: Optional[str]) -> str:
    """Map a UI model id to a local Ollama tag (``ollama.x`` -> ``x``).

    Non-local ids (or none) fall back to the configured default local model, so
    the local-first backend always has something to run.
    """
    if model_id and model_id.startswith("ollama."):
        return model_id[len("ollama.") :]
    return config.LLM_MODEL


#: UI model ids meaning "let the agent choose the best installed local model".
_AUTO_IDS = frozenset({"auto", "auto.best", "ollama.auto"})


def _router_policy() -> router.Policy:
    """Build the cross-provider routing policy from the active runtime profile.

    The privacy boundary is now owned by ``PolicyKernel`` via the runtime
    profile. The profile is read fresh each call so operator overrides stay
    effective; an empty ``cloud_tasks`` set means local-first (cloud off).
    """
    # Imported lazily to keep the router wiring free of API-layer imports at
    # module-load time.
    from aios.api.deps import get_policy_kernel

    return get_policy_kernel().router_policy()


def _provider_health_tracker() -> Any:
    """The process-wide provider-health circuit-breaker singleton (organ 34).

    Lazily imported for the same reason as ``_router_policy`` above. Never
    raises: a construction failure here must not break routing, so a lookup
    error yields ``None`` (the failover client stays fully functional, just
    unobserved for this one call).
    """
    try:
        from aios.api.deps import get_provider_health

        return get_provider_health()
    except Exception:  # noqa: BLE001 - observability must never break routing
        return None


def _privacy_audit_tracker_singleton() -> Any:
    """The process-wide privacy-audit tracker singleton (organ 50).

    Same fail-soft contract as ``_provider_health_tracker`` above: a lookup
    error must never break routing, so it yields ``None`` (the failover
    client stays fully functional, just unobserved for this one call).
    """
    try:
        from aios.api.deps import get_privacy_audit_tracker

        return get_privacy_audit_tracker()
    except Exception:  # noqa: BLE001 - observability must never break routing
        return None


def _plan_client() -> Any:
    """The operator's own plans as one chat client (2026-11-03), or ``None``
    when none is configured. Fetched here rather than threaded through every
    turn pipeline; a lookup error yields ``None``, as above."""
    try:
        from aios.api.deps import get_plan_client

        return get_plan_client()
    except Exception:  # noqa: BLE001 - a missing plan must never break routing
        return None


#: ``plan`` was not given: :func:`clients_by_provider` fetches it.
_FETCH: Any = object()


def clients_by_provider(
    ollama: Any,
    bedrock: Optional[Any] = None,
    gemini: Optional[Any] = None,
    *,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
    plan: Any = _FETCH,
) -> dict[str, Any]:
    """Every brain's live client by its router name, one entry per registry brain.

    The one mapping both directions use: :func:`_client_for` (a name to its
    client) and :func:`_provider_name` (a client back to its name), and the
    hiring service and its status route. They were hand-written ladders, and on
    2026-11-04 the second lacked Vertex, so a turn Vertex served outside
    failover was recorded as ``ollama``, a local brain. A brain added to the
    registry without a client here is a :class:`KeyError`, never a silent
    fallback. ``plan`` is fetched from :mod:`aios.api.deps` unless given.
    """
    clients = {
        router.PROVIDER_OLLAMA: ollama,
        router.PROVIDER_BEDROCK: bedrock,
        router.PROVIDER_GEMINI: gemini,
        router.PROVIDER_OPENAI: openai,
        router.PROVIDER_ANTHROPIC: anthropic,
        router.PROVIDER_VERTEX_MAAS: vertex_maas,
        router.PROVIDER_PLAN: _plan_client() if plan is _FETCH else plan,
    }
    return {name: clients[name] for name in router.PROVIDER_NAMES}


def first_cloud_brain(clients: Mapping[str, Any]) -> Optional[tuple[str, Any]]:
    """The cloud brain a side job uses when it needs any one, as ``(name,
    client)``, or ``None``.

    The first in the registry's order whose client is configured and whose
    model this account has not refused (as the router skips it). The council's
    dissent reasoner, CRAG's cloud source and the swarm's cloud burst each
    picked their own until 2026-11-09: the registry's order, "gemini or
    bedrock", and "bedrock or gemini". Each keeps its own switch; only which
    brain answers is decided here.
    """
    for spec in router.cloud_providers():
        client = clients.get(spec.name)
        if client is None:
            continue
        model = str(getattr(client, "model", "") or "")
        if model and model_availability.is_unavailable(spec.name, model):
            continue
        return spec.name, client
    return None


def side_job_cloud(
    ollama: Any,
    bedrock: Optional[Any],
    gemini: Optional[Any],
    *,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
) -> Optional[tuple[str, Any]]:
    """:func:`first_cloud_brain` over a turn's clients."""
    return first_cloud_brain(
        clients_by_provider(
            ollama,
            bedrock,
            gemini,
            openai=openai,
            anthropic=anthropic,
            vertex_maas=vertex_maas,
        )
    )


def _build_providers(
    ollama: Any,
    bedrock: Optional[Any],
    gemini: Optional[Any],
    *,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
    plan: Any = _FETCH,
) -> list[router.Provider]:
    """Describe the live providers as router :class:`~aios.core.router.Provider` rows.

    Local Ollama is always present (available iff it can list chat models); each
    cloud provider appears only when its client is configured. Fail-soft: a flaky
    Ollama listing yields an *unavailable* local provider rather than raising.
    """
    try:
        local_models = (ollama.list_models() or {}).get("models") or []
    except Exception as exc:  # noqa: BLE001 - discovery must never break a turn
        logger.warning("Local model discovery failed", exc_info=exc)
        local_models = []
    # One local model for every local pick, when the operator says so and it is
    # installed (config.ONE_LOCAL_MODEL, 2026-12-13): the 4 GB GPU holds one
    # model, and each other one picked evicted and reloaded it.
    if config.ONE_LOCAL_MODEL and config.LLM_MODEL in local_models:
        local_models = [config.LLM_MODEL]
    local = router.provider_spec(router.PROVIDER_OLLAMA)
    providers = [
        router.Provider(
            name=local.name,
            privacy=local.privacy,
            cost=local.cost,
            available=bool(local_models),
            models=tuple(m for m in local_models if isinstance(m, str)),
        )
    ]
    # BREADTH: one candidate per model the provider actually offers (its catalog),
    # not just the configured default — so auto + failover + calibration span the
    # many models AWS/Vertex expose. Discovery is account-accurate + cached.
    for cloud, name, default in (
        (bedrock, router.PROVIDER_BEDROCK, config.BEDROCK_MODEL),
        (gemini, router.PROVIDER_GEMINI, config.GEMINI_MODEL),
    ):
        if cloud is None:
            continue
        spec = router.provider_spec(name)
        for mid in catalog_models(cloud, name, default):
            # A model this account refused is not offered until the refusal
            # expires (aios/core/model_availability.py).
            if model_availability.is_unavailable(name, mid):
                continue
            cap = catalog.cloud_capability(mid) + (
                catalog.DEFAULT_BONUS if mid == default else 0
            )
            providers.append(
                router.Provider(
                    name=name,
                    privacy=spec.privacy,
                    cost=spec.cost,
                    available=True,
                    models=(mid,),
                    capability=cap,
                )
            )
    # OpenAI-compatible and Anthropic direct — no multi-model catalog discovery;
    # each registers its configured default model only.
    for client, name, default in (
        (openai, router.PROVIDER_OPENAI, config.OPENAI_MODEL),
        (anthropic, router.PROVIDER_ANTHROPIC, config.ANTHROPIC_MODEL),
        (vertex_maas, router.PROVIDER_VERTEX_MAAS, config.VERTEX_MAAS_MODEL),
    ):
        if client is None:
            continue
        spec = router.provider_spec(name)
        cap = catalog.cloud_capability(default) + catalog.DEFAULT_BONUS
        providers.append(
            router.Provider(
                name=name,
                privacy=spec.privacy,
                cost=spec.cost,
                available=True,
                models=(default,),
                capability=cap,
            )
        )
    # The operator's own plans: one candidate per model he offers.
    plan = _plan_client() if plan is _FETCH else plan
    spec = router.provider_spec(router.PROVIDER_PLAN)
    for mid in plan.models() if plan is not None else ():
        if model_availability.is_unavailable(router.PROVIDER_PLAN, mid):
            continue
        providers.append(
            router.Provider(
                name=spec.name,
                privacy=spec.privacy,
                cost=spec.cost,
                available=True,
                models=(mid,),
                capability=catalog.cloud_capability(mid),
            )
        )
    return providers


def _client_for(
    provider: str,
    ollama: Any,
    bedrock: Optional[Any],
    gemini: Optional[Any],
    *,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
) -> Optional[Any]:
    """Map a router provider name back to its live chat client."""
    return clients_by_provider(
        ollama,
        bedrock,
        gemini,
        openai=openai,
        anthropic=anthropic,
        vertex_maas=vertex_maas,
    ).get(provider, ollama)


#: How the route picker reaches its model: runs the given zero-argument model
#: call through a gateway entrance and returns what the entrance returns. The
#: turn routes build it on the local-only compatibility entrance.
PickerGate = Callable[[Callable[[], str]], str]


def _maybe_llm_picker(
    ollama: Any,
    providers: list[router.Provider],
    cands: Sequence[router.Route],
    task: str,
    *,
    gate: Optional[PickerGate] = None,
) -> Optional[Any]:
    """Build the HYBRID local-LLM route picker, or ``None`` to stay deterministic.

    Returns a callable only when it would actually matter: the picker is enabled
    (:data:`config.ROUTER_LLM_PICK`), there are **2+ candidates** for the task (so
    there is a real choice — the single-candidate local path never reaches here, paying
    zero latency), and a local model exists to make the meta-decision. *cands* is
    the already-ranked candidate list (computed once by the caller, not re-derived).
    The picker asks a small/fast local model to choose from the allow-list; its
    answer is still validated against the allowed candidates in
    :func:`aios.core.router.pick_from`, so it can prefer but never escape the policy.

    The pick is a model call, so it passes the gateway like any other: *gate*
    runs it through an entrance (emergency-stop check, output redaction, a
    model-call ledger record). Without a gate there is no pick, and routing
    stays deterministic. Until 2026-10-28 the picker called Ollama directly; on
    the operator's machine its calls were the only ungated production calls in
    the model-call ledger (13 of 163, docs/ONE_GATEWAY.md).

    The reply is parsed INSIDE the gated call, and only the chosen allow-list
    position leaves it: redaction cannot tell some model ids from secrets
    (``qwen3-coder-480b-a35b-v1:0`` scans as high-entropy), so a redacted reply
    would silently lose that pick.
    """
    if gate is None or not config.ROUTER_LLM_PICK or len(cands) < 2:
        return None
    local_tags = next(
        (list(p.models) for p in providers if p.name == router.PROVIDER_OLLAMA), []
    )
    # A cheap local model just to choose — no tools needed for the meta-decision.
    meta_model = select_model(local_tags, task=TASK_FAST, require_tools=False)
    if not meta_model:
        return None  # no local model to decide with -> deterministic ranking wins

    def picker(candidates: Sequence[router.Route]) -> Optional[str]:
        def _pick_position() -> str:
            resp = ollama.chat(
                [
                    {"role": "system", "content": router.PICKER_SYSTEM},
                    {"role": "user", "content": router.picker_prompt(task, candidates)},
                ],
                tools=None,
                model=meta_model,
            )
            chosen = router.parse_pick((resp or {}).get("content", ""), candidates)
            ids = [r.model_id for r in candidates]
            return "" if chosen is None else str(ids.index(chosen))

        try:
            # An engaged emergency stop refuses here, before the model call;
            # the turn's own model call then meets the same stop.
            position = str(gate(_pick_position) or "").strip()
        except Exception as exc:  # noqa: BLE001 - a flaky local pick must never break routing
            logger.warning(
                "Local LLM route picker failed; falling back to deterministic",
                exc_info=exc,
            )
            return None
        if not position.isdigit() or int(position) >= len(candidates):
            return None
        return candidates[int(position)].model_id

    return picker


def _provider_name(
    chat_client: Any,
    bedrock: Optional[Any],
    gemini: Optional[Any],
    *,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
) -> str:
    """The router provider name for the selected *chat_client* (for evidence + UI)."""
    clients = clients_by_provider(
        None,
        bedrock,
        gemini,
        openai=openai,
        anthropic=anthropic,
        vertex_maas=vertex_maas,
    )
    for name, client in clients.items():
        if client is not None and chat_client is client:
            return name
    return router.PROVIDER_OLLAMA


def _active_route(
    chat_client: Any,
    bedrock: Optional[Any],
    gemini: Optional[Any],
    model: str,
    *,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
) -> tuple[str, str]:
    """The ``(provider, model)`` that ACTUALLY served — truthful under failover.

    A :class:`FailoverChatClient` reports the candidate currently serving the turn
    (which may differ from the top pick once it has ridden a failover), so the
    audit + the router's evidence calibration credit the model that did the work.
    """
    if isinstance(chat_client, FailoverChatClient):
        return chat_client.active_provider, chat_client.active_model
    return _provider_name(
        chat_client,
        bedrock,
        gemini,
        openai=openai,
        anthropic=anthropic,
        vertex_maas=vertex_maas,
    ), model


def _route_metrics(development: Any, model_id: Optional[str]) -> dict:
    """Measured per-(provider,model,task) success rates for evidence calibration.

    Read only when it can change the route — an ``auto`` turn with cloud opted in
    and calibration on — so a common local-only or explicit-model path never pays for a
    DB read. Fail-soft: any error yields ``{}`` (the router falls back to heuristic).

    "CLOUD OPTED IN" IS ASKED OF THE POLICY, NOT OF THE ENV VAR. There are two
    independent statements of which tasks may leave the machine: the active
    RUNTIME PROFILE (what `_router_policy` enforces, and what the operator
    actually switches) and `config.ROUTER_CLOUD_TASKS` (an env var). This
    function used the second while the routing decision used the first, so
    selecting the `operator` profile — the documented way to enable cloud —
    opened cloud routing and left calibration switched off. The router would
    route to cloud on every turn and never learn a thing from the outcomes,
    which is precisely the capability calibration exists to provide.

    One derivation, two callers: the gate below now reads the same policy the
    route is ranked under, so the two can no longer disagree.
    """
    try:
        cloud_opted_in = bool(_router_policy().cloud_tasks)
    except Exception as exc:  # noqa: BLE001 - calibration must never break a turn
        logger.warning("Route policy unavailable for calibration", exc_info=exc)
        cloud_opted_in = False
    if (
        model_id not in _AUTO_IDS
        or not cloud_opted_in
        or config.ROUTER_CALIBRATION_WEIGHT <= 0
    ):
        return {}
    # The operator's own benchmark is the prior; live verified evidence
    # overrides it per (provider, model, task) -- aios/core/benchmark_rates.py.
    from aios.core.benchmark_rates import merged_rates

    try:
        live = development.model_task_success_rates()
    except Exception as exc:  # noqa: BLE001 - calibration metrics must never break a turn
        logger.warning("Route calibration metrics unavailable", exc_info=exc)
        live = {}
    return merged_rates(live)


def _select_chat_client(
    model_id: Optional[str],
    ollama: Any,
    bedrock: Optional[Any],
    *,
    gemini: Optional[Any] = None,
    openai: Optional[Any] = None,
    anthropic: Optional[Any] = None,
    vertex_maas: Optional[Any] = None,
    task: str = "coding",
    metrics: Optional[dict] = None,
    calibration_weight: float = 0.0,
    data_classification: str = "PROJECT_INTERNAL",
    llm_picker: bool = True,
    picker_gate: Optional[PickerGate] = None,
) -> tuple[Any, str]:
    """Pick the ``(chat_client, model)`` for the requested UI model id.

    *picker_gate* is the gateway entrance the hybrid route picker's model call
    goes through; without one, ``auto`` ranks deterministically.

    ``auto`` runs the **cross-provider router**: the agent picks the best model for
    *task* across local + (policy-permitted) cloud providers. The privacy boundary
    is deterministic and operator-owned (:func:`_router_policy`). The live config
    currently ships ``reasoning,coding`` cloud-eligible; setting
    ``AIOS_ROUTER_CLOUD_TASKS=""`` keeps ``auto`` local-only. ``ollama.x`` always
    runs locally on ``x``. A
    ``gemini.x`` id routes to Google Gemini; ``openai.x`` to the OpenAI-compatible
    endpoint; ``anthropic.x`` to Anthropic direct; any other explicit id routes to
    Bedrock. Each explicit cloud pick fails clearly when that provider is
    unavailable. No id means the local default.
    """
    if model_id in _AUTO_IDS:
        providers = _build_providers(
            ollama,
            bedrock,
            gemini,
            openai=openai,
            anthropic=anthropic,
            vertex_maas=vertex_maas,
        )
        policy = _router_policy()
        # Enforce classification-bound routing: let the PrivacyBroker filter the
        # provider list before candidates are ranked.  Lazy import keeps the core
        # wiring module free of application-layer imports at load time.
        from aios.application.models.privacy_broker import PrivacyBroker
        from aios.domain.privacy import (
            DataClassification,
            ModelCallRequest,
            PrivacyPolicy,
        )

        try:
            dc = DataClassification(data_classification)
        except ValueError:
            dc = DataClassification.PROJECT_INTERNAL
        _broker_request = ModelCallRequest(
            request_id="routing",
            principal_id="system",
            purpose="model_routing",
            prompt="",
            data_classification=dc,
            policy=PrivacyPolicy(
                data_classification=dc,
                local_only=not bool(policy.cloud_tasks),
                allowed_providers=tuple(p.name for p in providers),
            ),
        )
        _decision = PrivacyBroker().evaluate(_broker_request)
        providers = [p for p in providers if p.name in _decision.allowed_providers]
        cands = router.candidates(
            task,
            providers,
            policy=policy,
            require_tools=True,
            metrics=metrics,
            calibration_weight=calibration_weight,
        )
        chosen = router.pick_from(
            cands,
            # ``llm_picker=False``: a turn a compiled reflex will serve consults
            # no model, so the route is ranked deterministically. The picker
            # only PREFERS among the same policy-allowed candidates.
            picker=_maybe_llm_picker(ollama, providers, cands, task, gate=picker_gate)
            if llm_picker
            else None,
        )
        if chosen is not None:
            ordered = [chosen] + [r for r in cands if r is not chosen]
            cascade = []
            for r in ordered:
                client = _client_for(
                    r.provider,
                    ollama,
                    bedrock,
                    gemini,
                    openai=openai,
                    anthropic=anthropic,
                    vertex_maas=vertex_maas,
                )
                if client is not None:
                    cascade.append((client, r.model, r.provider))
            if len(cascade) == 1:
                return cascade[0][0], cascade[0][1]
            if cascade:
                return (
                    FailoverChatClient(
                        cascade,
                        provider_health=_provider_health_tracker(),
                        privacy_audit_tracker=_privacy_audit_tracker_singleton(),
                    ),
                    cascade[0][1],
                )
        return ollama, config.LLM_MODEL
    if model_id and model_id.startswith("ollama."):
        local_model = _resolve_local_model(model_id)
        if not supports_tool_protocol(local_model):
            raise HTTPException(
                status_code=422,
                detail=f"local model '{local_model}' cannot accept the agent tool protocol",
            )
        return ollama, local_model
    if model_id and model_id.startswith("gemini."):
        if gemini is not None:
            return gemini, model_id[len("gemini.") :]
        raise HTTPException(
            status_code=503,
            detail="Gemini model selected but Google Gemini is not configured",
        )
    if model_id and model_id.startswith("openai."):
        if openai is not None:
            return openai, model_id[len("openai.") :]
        raise HTTPException(
            status_code=503,
            detail="OpenAI model selected but OpenAI-compatible provider is not configured",
        )
    if model_id and model_id.startswith("anthropic."):
        if anthropic is not None:
            return anthropic, model_id[len("anthropic.") :]
        raise HTTPException(
            status_code=503,
            detail="Anthropic model selected but Anthropic direct is not configured",
        )
    if model_id and model_id.startswith("plan."):
        plan = _plan_client()
        if plan is not None and model_id[len("plan.") :] in plan.models():
            return plan, model_id[len("plan.") :]
        raise HTTPException(
            status_code=503,
            detail="a plan model was selected but that plan is not offered here",
        )
    if model_id and model_id.startswith("vertexmaas."):
        if vertex_maas is not None:
            return vertex_maas, model_id[len("vertexmaas.") :]
        raise HTTPException(
            status_code=503,
            detail=(
                "Vertex MaaS model selected but the provider is not configured "
                "(set AIOS_VERTEX_MAAS_PROJECT, or AIOS_GEMINI_PROJECT)"
            ),
        )
    if model_id and bedrock is not None:
        return bedrock, model_id
    if model_id:
        raise HTTPException(
            status_code=503,
            detail="cloud model selected but AWS Bedrock is not configured",
        )
    return ollama, config.LLM_MODEL
