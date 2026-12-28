"""``/api/v1/chat`` -- moved out of ``aios/api/main.py`` (2026-10-18).

Behaviour unchanged; ``main`` includes this router and re-exports ``chat``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from aios import config
from aios.api.action_guard import enforce_action_boundary
from aios.api.deps import (
    _session_id_from_request,
    get_anthropic_client,
    get_bedrock_client,
    get_constitution_authority,
    get_conversation_state_store,
    get_correction_lineage_authority,
    get_correction_record_store,
    get_emergency_stop,
    get_gemini_client,
    get_human_state_hypothesis_store,
    get_human_state_interpreter_authority,
    get_memory_authority,
    get_ollama_client,
    get_openai_client,
    get_operator_preference_store,
    get_operator_taste_model_authority,
    get_optional_principal,
    get_project_passport_store,
    get_project_understanding_authority,
    get_representative_context_store,
    get_semantic_facts,
    get_semantic_indexer,
    get_vertex_maas_client,
)
from aios.api.turn_http import (
    CHAT_SYSTEM_PROMPT,
    ChatRequest,
    _build_turn_context,
    _check_prompt_injection,
    _enforce_conversation_rate_limit,
    _sse_writer,
    _stream_chat_chunks,
    get_compactor,
)
from aios.api.turn_pipeline import (
    _index_turn,
    _recall_memory,
    _record_episode,
    _record_human_state,
)
from aios.application.capabilities.authority import EmergencyStopHardWiringAuthority
from aios.application.intelligence.authenticated_chat import (
    AuthenticatedChatRepresentation,
    begins_with,
    work_requests_done,
)
from aios.application.intelligence.gateway import (
    complete_compatibility_intelligence_request,
)
from aios.application.intelligence.transport_target import classify_chat_client
from aios.application.memory.about_operator import about_operator
from aios.application.turns import (
    RuntimeDeps,
    TurnCoordinator,
    production_handlers,
)
from aios.application.turns.crag_model_calls import crag_model_calls
from aios.core import (
    router,
    telemetry,
)
from aios.core.bedrock import BedrockClient
from aios.core.gemini import GeminiClient
from aios.core.llm import LLMError, OllamaClient
from aios.core.model_selector import infer_task
from aios.core.plan_cli import WEB
from aios.core.router_wiring import (
    _AUTO_IDS,
    _active_route,
    _select_chat_client,
    side_job_cloud,
)
from aios.domain.identity.models import Principal
from aios.memory.compaction import MemoryCompactor
from aios.memory.conversation import ConversationStateStore
from aios.memory.embeddings import EmbeddingModel, cached_embedding_loads
from aios.memory.facts import SemanticFacts
from aios.memory.relevance import signature as task_signature
from aios.memory.semantic import SemanticMemory
from fastapi import (
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
)
from fastapi.responses import StreamingResponse
from functools import partial
from typing import (
    Any,
    Optional,
)


def _main():
    """aios.api.main, read at CALL time: it owns the cortex bus and the API
    logger, and importing it at import time would be circular."""
    from aios.api import main

    return main


api_router = APIRouter()


def _load_memory_encoder() -> None:
    """Load the encoder that semantic memory reads and writes with.

    The first turn after a start loaded it itself, 9 to 27 s (measured
    2026-12-23): a work request before it reached the model, a chat when it files
    the exchange. Only files that are already on the laptop are read; when that
    fails, the first turn loads it as before.
    """
    try:
        with cached_embedding_loads():
            EmbeddingModel.instance()
    except Exception:  # noqa: BLE001 - nobody waits for it
        _main().logger.info("The memory encoder is not loaded yet", exc_info=True)


def _read_ahead(
    client: OllamaClient, principal: Principal, memory_authority: Any, stop: Any
) -> None:
    """Have the local model read what the prompt of every message begins with.

    The first message after a pause waited 5 s for it (883 tokens, measured on the
    operator's laptop on 2026-12-27); each later one goes on from there. Nobody waits
    for it here: when it fails, the first message reads it, as before. It is the prompt
    of a chat that stays on this machine, so no model on another one gets it.
    """
    if (
        classify_chat_client(provider=router.PROVIDER_OLLAMA, chat_client=client)
        != "local"
    ):
        return
    try:
        beginning = begins_with(
            chat_system_prompt=CHAT_SYSTEM_PROMPT,
            known=about_operator(
                memory_authority,
                principal.principal_id,
                chat_client=client,
                provider=router.PROVIDER_OLLAMA,
            ),
            model=config.LLM_MODEL,  # what a chat without a chosen model is served by
            target="local",
            done=work_requests_done(
                partial(memory_authority.local_conversation_history, thread="done"),
                principal.session_id,
            ),
        )
        complete_compatibility_intelligence_request(
            request_id=f"chat-read-ahead:{uuid.uuid4().hex}",
            target="local",
            model_call=lambda: client.read_ahead(beginning) or "",
            emergency_stop=stop,
        )
    except Exception:  # noqa: BLE001 - nobody waits for it
        _main().logger.info("The chat's beginning is not read yet", exc_info=True)


@api_router.post("/api/v1/chat/warm", dependencies=[Depends(enforce_action_boundary)])
def warm_chat_model(
    background: BackgroundTasks,
    client: OllamaClient = Depends(get_ollama_client),
    indexer: Optional[SemanticMemory] = Depends(get_semantic_indexer),
    memory_authority=Depends(get_memory_authority),
    principal: Principal | None = Depends(get_optional_principal),
    emergency_stop=Depends(get_emergency_stop),
) -> dict[str, Any]:
    """Load the local chat model before the first message needs it.

    Ollama drops a model after five idle minutes, and loading it again takes the
    operator's laptop about 18 s (measured 2026-12-23), nearly all of the wait
    for a first answer. The face asks for it at his first click or key in the
    chat box. Once the model is there it reads what every message begins with, and
    then the memory encoder is loaded.
    """
    EmergencyStopHardWiringAuthority.assert_operational(
        emergency_stop, boundary="api-main"
    )
    # Asked before: a model that is there but busy takes as long to answer as one
    # that is loaded now, and it holds a conversation.
    held = {m.get("name") for m in client.running_model_metrics()["models"]}
    try:
        complete_compatibility_intelligence_request(
            request_id=f"chat-warm:{uuid.uuid4().hex}",
            target="local",
            model_call=lambda: client.load_model() or "",
            emergency_stop=emergency_stop,
        )
    except LLMError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if principal is not None and client.model not in held:
        background.add_task(
            _read_ahead, client, principal, memory_authority, emergency_stop
        )
    if indexer is not None:  # None: finished turns are not filed
        background.add_task(_load_memory_encoder)
    return {"model": client.model}


@api_router.post("/api/v1/chat", dependencies=[Depends(enforce_action_boundary)])
def chat(
    req: ChatRequest,
    request: Request,
    client: OllamaClient = Depends(get_ollama_client),
    bedrock: Optional[BedrockClient] = Depends(get_bedrock_client),
    gemini: Optional[GeminiClient] = Depends(get_gemini_client),
    openai_client: Optional[Any] = Depends(get_openai_client),
    anthropic_client: Optional[Any] = Depends(get_anthropic_client),
    vertex_maas_client: Optional[Any] = Depends(get_vertex_maas_client),
    indexer: Optional[SemanticMemory] = Depends(get_semantic_indexer),
    facts: SemanticFacts = Depends(get_semantic_facts),
    compactor: MemoryCompactor = Depends(get_compactor),
    memory_authority=Depends(get_memory_authority),
    human_state_store=Depends(get_human_state_hypothesis_store),
    human_state_interpreter=Depends(get_human_state_interpreter_authority),
    principal: Principal | None = Depends(get_optional_principal),
    constitution_authority=Depends(get_constitution_authority),
    preference_store=Depends(get_operator_preference_store),
    preference_authority=Depends(get_operator_taste_model_authority),
    project_passport_store=Depends(get_project_passport_store),
    project_passport_authority=Depends(get_project_understanding_authority),
    correction_store=Depends(get_correction_record_store),
    correction_authority=Depends(get_correction_lineage_authority),
    conversation_state: ConversationStateStore = Depends(get_conversation_state_store),
    representative_context_store=Depends(get_representative_context_store),
    emergency_stop=Depends(get_emergency_stop),
) -> StreamingResponse:
    """Stream a lean conversational reply (the GAGOS voice mind).

    This is CONVERSATION, not the agentic forge: it reuses the cross-provider
    router (so the operator's local-first privacy gate is fully intact), recalls
    relevant memory, and injects REAL personalization facts, then calls the chat
    client ONCE for a single reply — NO ``ToolAgent`` loop, NO file-write/coding
    tools. Providers with streaming support forward real chunks; non-streaming
    clients fall back to word-by-word chunks so every route keeps one wire shape.
    Frames, in order:

      * ``turn.started`` — the turn has begun.
      * ``human_state``  — organ 30's advisory, non-authoritative guess at the
        operator's state (``HumanStateHypothesis.as_dict()``); always visible
        and user-correctable, never gates or grants anything.
      * ``route``        — the provider/model that served + a privacy indicator.
      * ``text_chunk``   — the reply, as a sequence of ``{"text": ...}`` frames.
      * ``done``         — terminal frame (``{}``), or ``error`` on transport failure.

    The user + assistant turns are persisted to L2 episodic memory, the
    human-state hypothesis is persisted to its own append-only history
    (best-effort), and the completed turn is embedded into L3
    (self-reinforcing recall), exactly like ``/api/generate``. Best-effort
    persistence never breaks the chat.
    """
    # Organ 32 / foundation law "human can stop, revoke and correct".
    #
    # This dependency was already injected here, but it was only ever handed to
    # AuthenticatedChatRepresentation -- so an ANONYMOUS turn (principal None)
    # reached a live, possibly cloud, provider with the stop engaged, and the
    # reply reached the client. Measured, not inferred: with the stop engaged
    # the provider spy was still called and its text still streamed back.
    #
    # Chat is a GREEN action, so it never issues or consumes a capability, and
    # assert_operational() is only reached from CapabilityAuthority.issue()/
    # .consume(). The gateway checks the stop too, but the anonymous path never
    # enters the gateway. Nothing on this route checked it.
    #
    # Routing anonymous chat through the gateway needs an answer to "what is an
    # anonymous caller's identity digest?", which is a real open design
    # question. Refusing to serve ANY chat turn while the operator has hit stop
    # does not -- so it is not deferred with it. EmergencyStopError is already
    # mapped to a 503 by the handler above.
    EmergencyStopHardWiringAuthority.assert_operational(
        emergency_stop, boundary="api-main"
    )

    session_id = (
        principal.session_id
        if principal is not None
        else _session_id_from_request(request, req.session_id)
    )
    authority_adapters = getattr(memory_authority, "adapters", {})
    if "compaction" in authority_adapters and memory_authority.owns_store(
        "compaction", compactor
    ):
        memory_authority.touch_working_session(session_id)
    else:
        compactor.touch_working_session(session_id)
    _enforce_conversation_rate_limit(session_id)
    user_text = req.transcript.strip()
    if injection_reason := _check_prompt_injection(user_text):
        raise HTTPException(
            status_code=400, detail=f"[SECURITY BLOCK] {injection_reason}"
        )

    ctx = _build_turn_context(
        session_id,
        user_text,
        model_id=req.model_id,
        approval_tokens=[],
        operator_id=principal.principal_id if principal is not None else None,
    )

    authenticated_representation = (
        AuthenticatedChatRepresentation(
            principal=principal,
            constitution_authority=constitution_authority,
            preference_store=preference_store,
            preference_authority=preference_authority,
            project_passport_authority=project_passport_authority,
            project_passport_store=project_passport_store,
            correction_authority=correction_authority,
            correction_store=correction_store,
            conversation_state=conversation_state,
            representative_context_store=representative_context_store,
            emergency_stop=emergency_stop,
            conversation=partial(
                memory_authority.local_conversation_history, thread="chat"
            ),
            work_done=partial(
                memory_authority.local_conversation_history, thread="done"
            ),
            # The reader of the web gets the question alone (web_reader.py), so the
            # receipt must not say that sentences about the operator went along.
            about_operator=None
            if (req.model_id or "").endswith(WEB)
            else partial(about_operator, memory_authority, principal.principal_id),
        )
        if principal is not None
        else None
    )

    # The application handler owns provider selection, prompt construction,
    # streaming, persistence, and terminal lifecycle.  The HTTP route only
    # supplies validated input plus injected infrastructure callbacks.
    from aios.application.turns.conversation_pipeline import stream_conversation

    crag_judge, crag_cloud_source = crag_model_calls(
        turn_id=ctx.turn_id,
        principal=principal,
        local_provider=client,
        # The registry's first configured cloud brain (2026-11-09: "gemini
        # or bedrock" here, a different pick in each side job).
        cloud_provider=(
            side_job_cloud(
                client,
                bedrock,
                gemini,
                openai=openai_client,
                anthropic=anthropic_client,
                vertex_maas=vertex_maas_client,
            )
            or (None, None)
        )[1],
        context_store=representative_context_store,
        emergency_stop=emergency_stop,
    )

    task = infer_task(user_text)
    # Runs when the stream has ended, also when the face hung up at "done".
    after_the_answer = BackgroundTasks()
    turn = TurnCoordinator(
        deps=RuntimeDeps(
            bedrock=bedrock,
            gemini=gemini,
            openai_client=openai_client,
            anthropic_client=anthropic_client,
            vertex_maas_client=vertex_maas_client,
            indexer=indexer,
            facts=facts,
            memory_authority=memory_authority,
            compactor=compactor,
            extra={
                "route": "/api/v1/chat",
                "user_text": user_text,
                "model_id": req.model_id,
                "task": task,
                "select_chat_client": lambda selected_task: _select_chat_client(
                    req.model_id,
                    client,
                    bedrock,
                    gemini=gemini,
                    openai=openai_client,
                    anthropic=anthropic_client,
                    # Without it /api/v1/chat could not select a Vertex model
                    # that /api/generate serves (2026-11-09).
                    vertex_maas=vertex_maas_client,
                    task=selected_task,
                    data_classification=ctx.data_classification,
                    # The route picker's model call passes the gateway, as
                    # on /api/generate (aios/core/router_wiring.py).
                    picker_gate=lambda pick: (
                        complete_compatibility_intelligence_request(
                            request_id=f"{ctx.turn_id}:route-pick",
                            target="local",
                            model_call=pick,
                            emergency_stop=emergency_stop,
                        )
                    ),
                ),
                "active_route": _active_route,
                "sse_writer": _sse_writer,
                "stream_chat_chunks": _stream_chat_chunks,
                "ollama_client": client,
                "ollama_model": config.LLM_MODEL,
                "emergency_stop": emergency_stop,
                "record_episode": _record_episode,
                "interpret_human_state": human_state_interpreter.classify,
                "record_human_state": lambda sid, tid, hyp: _record_human_state(
                    sid, tid, hyp, store=human_state_store
                ),
                "authenticated_representation": authenticated_representation,
                "index_turn": _index_turn,
                "after_the_answer": after_the_answer.add_task,
                # CRAG's judge and cloud source are model calls: this route
                # passes them gated, as /api/generate does. With none passed,
                # recall used to call the model itself (docs/ONE_GATEWAY.md).
                "recall_memory": partial(
                    _recall_memory,
                    crag_judge=crag_judge,
                    crag_cloud_source=crag_cloud_source,
                ),
                # Plan Phase 4c: whose turn this is; None (unauthenticated)
                # recalls no learned row and records unattributed ones.
                "principal_id": (
                    str(principal.principal_id) if principal is not None else None
                ),
                "chat_system_prompt": CHAT_SYSTEM_PROMPT,
                "facts_auto_extract": config.FACTS_AUTO_EXTRACT,
                "facts_auto_extract_max": config.FACTS_AUTO_EXTRACT_MAX_PER_TURN,
                "cortex_bus": _main()._cortex_bus,
                "logger": _main().logger,
                "telemetry": telemetry,
                "task_signature": task_signature,
                "ollama_provider": router.PROVIDER_OLLAMA,
                "auto_ids": _AUTO_IDS,
            },
        ),
        # Every mode streams as conversation here: this route is talk only.
        # With no factory, a read-only directive ("what is ...", "explain
        # ...") classified ADVISORY found no stream and raised -- a 500 for
        # the most ordinary questions (found by tools/model_call_inventory.py).
        handlers=production_handlers(stream_conversation),
    ).coordinate(ctx)
    return StreamingResponse(
        turn.events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        background=after_the_answer,
    )
