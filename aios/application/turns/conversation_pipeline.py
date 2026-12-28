"""Application-owned pipeline for ordinary conversational turns.

The HTTP route supplies validated request data and injected runtime services;
this module owns prompt assembly, provider selection, streaming, persistence,
and the terminal lifecycle frame.  Callbacks in ``RuntimeDeps.extra`` are
deliberately small infrastructure seams so the application layer does not
import the FastAPI module back into itself.
"""

from __future__ import annotations

import time
from functools import partial
from typing import Any, Iterator

from aios.application.memory.human_representation import classify_human_state
from aios.application.turns.turn_context import TurnContext
from aios.application.turns.turn_coordinator import RuntimeDeps
from aios.core.events import CanonicalEvent, CanonicalEventType, EventPhase, TrustLevel
from aios.application.intelligence.gateway import (
    IntelligenceGatewayError,
    stream_compatibility_intelligence_request,
)
from aios.core.llm import LLMError
from aios.core.prompt_writer import PromptSection, PromptWriter
from aios.core.router import PROVIDER_PLAN
from aios.memory.fact_extraction import extract_candidates


def _active_route(
    runtime: RuntimeDeps, chat_client: Any, model: str
) -> tuple[str, str]:
    resolver = runtime.extra["active_route"]
    return resolver(
        chat_client,
        runtime.bedrock,
        runtime.gemini,
        model,
        openai=runtime.openai_client,
        anthropic=runtime.anthropic_client,
        vertex_maas=runtime.vertex_maas_client,
    )


def stream_conversation(context: TurnContext, runtime: RuntimeDeps) -> Iterator[str]:
    """Execute one conversation turn as a synchronous SSE iterator."""
    extra = runtime.extra
    user_text = str(extra.get("user_text", "")).strip()
    model_id = extra.get("model_id")
    task = str(extra["task"])
    compatibility_stream = None
    sse = extra["sse_writer"](context.turn_id)
    telemetry = extra["telemetry"]
    started = time.perf_counter()
    selector = extra["select_chat_client"]
    chat_client, model = selector(task)
    _, model = _active_route(runtime, chat_client, model)
    yield sse("turn.started", {"mode": context.mode.value})

    def record_telemetry(outcome: str) -> None:
        if compatibility_stream is not None:
            provider = extra["ollama_provider"]
            served_model = str(extra.get("ollama_model", model))
        else:
            provider, served_model = _active_route(runtime, chat_client, model)
        telemetry.record_run(
            session_id=context.session_id,
            task_signature=extra["task_signature"](user_text) if user_text else None,
            dispatch_path=telemetry.DISPATCH_LLM,
            provider=provider,
            model=served_model,
            verified_outcome=outcome,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )

    if not user_text:
        record_telemetry(telemetry.OUTCOME_ABORTED)
        yield sse("error", {"text": "No transcript provided."})
        return

    interpret_human_state = extra.get("interpret_human_state", classify_human_state)
    human_state = interpret_human_state(user_text)
    yield sse("human_state", human_state.as_dict())
    human_state_hypothesis_id = extra["record_human_state"](
        context.session_id, context.turn_id, human_state
    )

    # Authenticated chat is intentionally a separate, injected application
    # path. It must reach the provider only through the Organ 32 streaming
    # gateway and never compose legacy raw fact/recall prompt sections.
    authenticated_representation = extra.get("authenticated_representation")
    representation_stream = None
    if authenticated_representation is not None:
        try:
            provider, _ = _active_route(runtime, chat_client, model)
            representation_stream = authenticated_representation.stream(
                context=context,
                user_text=user_text,
                task=task,
                provider=provider,
                chat_client=chat_client,
                model=model,
                human_state=human_state,
                human_state_hypothesis_id=human_state_hypothesis_id,
                stream_chat_chunks=extra["stream_chat_chunks"],
                chat_system_prompt=extra["chat_system_prompt"],
            )
        except IntelligenceGatewayError as exc:
            record_telemetry(telemetry.OUTCOME_ABORTED)
            yield sse("error", {"text": str(exc)})
            return
        yield sse(
            "representative_context",
            {
                "context_digest": representation_stream.context.context_digest,
                "receipt_digest": representation_stream.receipt.receipt_digest,
                "expires_at": representation_stream.receipt.expires_at,
            },
        )
    else:
        prompt_sections = [
            PromptSection(
                name="recall",
                priority=70,
                render=lambda: extra["recall_memory"](
                    user_text, principal=extra["principal_id"]
                ),
                max_tokens=1500,
            ),
        ]
        system_prompt = PromptWriter(
            extra["chat_system_prompt"], prompt_sections, total_budget=4000
        ).assemble(user_text)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ]

        try:
            compatibility_stream = stream_compatibility_intelligence_request(
                request_id=context.turn_id,
                target="local",
                emergency_stop=extra.get("emergency_stop"),
                model_call=lambda: extra["stream_chat_chunks"](
                    extra.get("ollama_client", chat_client),
                    messages,
                    model=str(extra.get("ollama_model", model)),
                ),
            )
        except IntelligenceGatewayError as exc:
            record_telemetry(telemetry.OUTCOME_ABORTED)
            yield sse("error", {"text": str(exc)})
            return
    extra["record_episode"](context.session_id, "user", user_text)
    route_sent = False
    text_parts: list[str] = []

    def route_payload() -> dict[str, Any]:
        if compatibility_stream is not None:
            provider = extra["ollama_provider"]
            served_model = str(extra.get("ollama_model", model))
        else:
            provider, served_model = _active_route(runtime, chat_client, model)
        return {
            "provider": provider,
            "model": served_model,
            "privacy": "local" if provider == extra["ollama_provider"] else "cloud",
            "task": task,
            "auto": model_id in extra["auto_ids"],
            "turn_id": context.turn_id,
            "mode": context.mode.value,
        }

    try:
        chunk_stream = (
            representation_stream.chunks
            if representation_stream is not None
            else compatibility_stream.chunks
            if compatibility_stream is not None
            else extra["stream_chat_chunks"](chat_client, messages, model=model)
        )
        for chunk in chunk_stream:
            if not route_sent:
                yield sse("route", route_payload())
                route_sent = True
            text_parts.append(str(chunk))
            yield sse("text_chunk", {"text": str(chunk)})
    except LLMError as exc:
        record_telemetry(telemetry.OUTCOME_ABORTED)
        yield sse("error", {"text": str(exc)})
        return

    if not route_sent:
        yield sse("route", route_payload())
    text = "".join(text_parts).strip() or "(no answer)"
    if not text_parts or not "".join(text_parts).strip():
        yield sse("text_chunk", {"text": text})

    extra["record_episode"](context.session_id, "assistant", text)
    if (
        "".join(text_parts).strip()
        and representation_stream is not None
        and (
            getattr(representation_stream.receipt, "target", None) == "local"
            or provider == PROVIDER_PLAN
        )
        and runtime.memory_authority is not None
    ):
        # The next message can then say "explain it", also when Claude gave this
        # answer. The exchange is kept on the laptop, screened, and read only by
        # brains that may read the chat (one_conversation.py).
        try:
            runtime.memory_authority.record_local_conversation(
                context.session_id, user_text, text, thread="chat"
            )
        except Exception:  # noqa: BLE001 - the reply is already given
            extra["logger"].warning(
                "The exchange could not be kept for the next message", exc_info=True
            )
    file_the_exchange = partial(
        extra["index_turn"],
        runtime.indexer,
        user_text,
        text,
        authority=runtime.memory_authority,
        principal=extra["principal_id"],
    )
    # The face sends the next message when it has read "done". Filing may first load
    # the encoder: on 2026-12-28 the operator had his whole answer and waited another
    # 87 s for that. So a caller that can, files when the turn is over.
    after_the_answer = extra.get("after_the_answer")
    if after_the_answer is not None:
        after_the_answer(file_the_exchange)
    else:
        file_the_exchange()
    if extra["facts_auto_extract"]:
        try:
            proposed_count = 0
            for subject, predicate, obj in extract_candidates(
                user_text,
                max_candidates=extra["facts_auto_extract_max"],
            ):
                if (
                    runtime.memory_authority is not None
                    and runtime.memory_authority.owns_store("facts", runtime.facts)
                ):
                    result = runtime.memory_authority.facts_strengthen_or_propose(
                        subject, predicate, obj, principal=extra["principal_id"]
                    )
                else:
                    result = runtime.facts.strengthen_or_propose(
                        subject, predicate, obj, principal_id=extra["principal_id"]
                    )
                if result.proposed or result.reason == "strengthened":
                    proposed_count += 1
            cortex_bus = extra["cortex_bus"]
            if proposed_count and cortex_bus:
                canonical = CanonicalEvent(
                    event_type=CanonicalEventType.FACTS_PROPOSED.value,
                    phase=EventPhase.WONDER.value,
                    status="success",
                    trust=TrustLevel.VERIFIED.value,
                    source="chat",
                    session_id=context.session_id,
                    turn_id=context.turn_id,
                    payload={"count": proposed_count},
                )
                cortex_bus.append(canonical)
        except Exception:
            extra["logger"].warning("Chat fact extraction failed", exc_info=True)
    record_telemetry(telemetry.OUTCOME_UNVERIFIED)
    yield sse("done", {})
