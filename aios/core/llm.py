"""Local LLM client abstraction (Ollama-backed).

Defines the minimal :class:`LLMClient` protocol the reflection agent and planner
depend on, plus :class:`OllamaClient`, which talks to a local Ollama server's
HTTP API. Buffered requests inside a controlled Local-only turn can cancel
their connection while waiting on Ollama. Agents depend on the protocol and
can inject a fake client in tests.
"""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import io
import json
import logging
import re
import ssl
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from copy import copy
import urllib.error
import urllib.request
from pathlib import Path
from time import monotonic
from typing import Any, Iterator, Optional, Protocol, TypeVar, runtime_checkable
from urllib.parse import urlsplit, urlunsplit

from aios import config
from aios.core import model_calls

_LOGGER = logging.getLogger(__name__)
_T = TypeVar("_T")


class LLMError(RuntimeError):
    """Raised when a local LLM request fails."""


class LocalModelInferenceTimeout(LLMError):
    """Ollama did not return a Local-only chat result within its deadline."""


class LocalModelOutOfMemory(LLMError):
    """The pinned local Ollama request failed because model memory could not be allocated."""


class LocalModelLoadCrashed(LLMError):
    """Ollama's worker died while it loaded the model. Nothing was generated."""


class LocalModelInventoryUnavailable(LLMError):
    """The local Ollama inventory could not be read or understood."""


#: How Ollama reports a crashed load, always with HTTP 500.
_LOAD_CRASHED = re.compile(
    r"process (?:has terminated|no longer running)(?:: (exit status \w+))?"
)


def _what_it_said(exc: urllib.error.HTTPError) -> str:
    """Ollama's own words for a refused request (out of memory, unknown model)."""
    try:
        return exc.read().decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - best-effort detail extraction
        return ""


def _refusal(exc: urllib.error.HTTPError, model: str, said: str) -> LLMError:
    crash = _LOAD_CRASHED.search(said) if exc.code == 500 else None
    if crash:
        return LocalModelLoadCrashed(
            f"Ollama crashed while it loaded '{model}' ({crash[1] or 'no exit status'}), "
            "so there is no answer. Try again; if it keeps happening, restart Ollama."
        )
    return LLMError(
        f"Ollama returned HTTP {exc.code} for model '{model}': {said or exc.reason}"
    )


def _again_after_a_crash(once: Callable[[float], _T], limit: float) -> _T:
    """Call *once* with the time *limit*, and once more, with what is left of it,
    when the load it needed crashed.

    On the operator's laptop 5 of 91 loads crashed (2026-12-11 to 12-23) and the
    next one worked. Nothing has been generated then, so nothing is said or done
    twice.
    """
    deadline = monotonic() + limit
    try:
        return once(limit)
    except LocalModelLoadCrashed as crash:
        left = deadline - monotonic()
        if left <= 1:
            raise
        _LOGGER.warning("%s Trying once more now.", crash)
        return once(left)


_ollama_stop_checkpoint: ContextVar[Callable[[], None] | None] = ContextVar(
    "ollama_stop_checkpoint",
    default=None,
)


@contextmanager
def local_ollama_stop_scope(checkpoint: Callable[[], None]) -> Iterator[None]:
    """Bind the admitted turn's Stop check while its synchronous iterator advances."""
    token = _ollama_stop_checkpoint.set(checkpoint)
    try:
        yield
    finally:
        _ollama_stop_checkpoint.reset(token)


async def _read_interruptible_ollama_response(
    request: urllib.request.Request,
    timeout: float,
    checkpoint: Callable[[], None] | None,
    *,
    deadline: float | None = None,
) -> bytes:
    # This path is only used after for_local_work has pinned a local address.
    # Keep both ambient proxies and redirects off at the new transport boundary.
    import httpx

    # Match urllib admission's system trust and hostname checks for HTTPS.
    verify = ssl.create_default_context() if request.type == "https" else True
    if deadline is not None:
        timeout = min(timeout, deadline - monotonic())
        if timeout <= 0:
            raise TimeoutError("Local Ollama deadline expired before dispatch")
    try:
        async with (
            asyncio.timeout(timeout),
            httpx.AsyncClient(
                trust_env=False,
                follow_redirects=False,
                verify=verify,
                timeout=timeout,
            ) as client,
        ):
            if checkpoint is not None:
                checkpoint()

            async def send():
                if deadline is not None and monotonic() >= deadline:
                    raise TimeoutError("Local Ollama deadline expired before dispatch")
                return await client.request(
                    request.get_method(),
                    request.full_url,
                    content=request.data,
                    headers=request.header_items(),
                )

            pending = asyncio.create_task(send())
            try:
                while checkpoint is not None and not pending.done():
                    await asyncio.wait((pending,), timeout=0.2)
                    checkpoint()
                response = await pending
            finally:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
    except httpx.TimeoutException as exc:
        raise TimeoutError(str(exc)) from exc
    except httpx.NetworkError as exc:
        raise ConnectionError(str(exc)) from exc
    except httpx.RequestError as exc:
        raise OSError(str(exc)) from exc

    if not response.is_success:
        raise urllib.error.HTTPError(
            request.full_url,
            response.status_code,
            response.reason_phrase,
            None,
            io.BytesIO(response.content),
        )
    return response.content


_DOCKER_MARKER = Path("/.dockerenv")
_DOCKER_HOSTS = Path("/etc/hosts")
_DOCKER_OLLAMA_HOSTNAME = "host.docker.internal"
_DOCKER_OLLAMA_URL = f"http://{_DOCKER_OLLAMA_HOSTNAME}:11434"
_DOCKER_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)


def _docker_ollama_authority() -> str:
    """Pin an address injected by Docker under the launcher-owned trust contract."""
    try:
        if not config.LOCAL_WORK_DOCKER_HOST_GATEWAY or not _DOCKER_MARKER.is_file():
            raise ValueError
        addresses = set()
        for row in _DOCKER_HOSTS.read_text(encoding="utf-8").splitlines():
            fields = row.partition("#")[0].split()
            if _DOCKER_OLLAMA_HOSTNAME in fields[1:]:
                address = ipaddress.ip_address(fields[0])
                if getattr(address, "scope_id", None) is not None or not any(
                    address in network for network in _DOCKER_PRIVATE_NETWORKS
                ):
                    raise ValueError
                addresses.add(address)
        ipv4 = [address for address in addresses if address.version == 4]
        ipv6 = [address for address in addresses if address.version == 6]
        if not addresses or len(ipv4) > 1 or len(ipv6) > 1:
            raise ValueError
    except (OSError, ValueError) as exc:
        raise LLMError(
            "Local-only Work could not verify the Docker host gateway"
        ) from exc
    return f"{ipv4[0]}:11434" if ipv4 else f"[{ipv6[0]}]:11434"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@runtime_checkable
class LLMClient(Protocol):
    """Anything that can turn a prompt into a completion string."""

    def complete(
        self, prompt: str, *, system: Optional[str] = None, json_mode: bool = False
    ) -> str:
        """Return the model's text completion for *prompt* (optional *system*)."""
        ...


#: An OllamaClient not told whether to think takes the operator's setting
#: (config.LLM_THINK); one told None sends nothing, the model's own default.
CONFIGURED = object()


class OllamaClient:
    """:class:`LLMClient` backed by a local Ollama server via its HTTP API."""

    def __init__(
        self,
        model: str = config.LLM_MODEL,
        *,
        host: str = config.OLLAMA_HOST,
        timeout_s: int = config.LLM_REQUEST_TIMEOUT_S,
        temperature: float = config.LLM_TEMPERATURE,
        num_ctx: int = config.LLM_NUM_CTX,
        think: Optional[bool] | object = CONFIGURED,
    ) -> None:
        self.model = model
        self.host = host.rstrip("/")
        self.timeout_s = timeout_s
        self.temperature = temperature
        self.num_ctx = num_ctx
        # Ollama's `think`. A thinking model (qwen3.5) left at its default
        # reasons silently before every answer -- measured 2026-10-12 at 51-64 s
        # per clerical job that took 1.2-4.6 s with think=false, for the same
        # correct answer. None sends nothing: the model's own default. Unsaid,
        # it is config.LLM_THINK (2026-12-13), which is None unless the operator
        # sets AIOS_LLM_THINK; a model that cannot think ignores think=false.
        self.think = config.LLM_THINK if think is CONFIGURED else think
        self._local_opener: urllib.request.OpenerDirector | None = None

    def _options(self, model: str) -> dict[str, object]:
        """The options every call to *model* carries: its temperature, its
        context, and the GPU layers the operator set for it
        (config.OLLAMA_NUM_GPU, 2026-12-13). Every caller sends the same
        layers for a model, so Ollama never reloads it for a change of caller."""
        options: dict[str, object] = {
            "temperature": self.temperature,
            "num_ctx": self.num_ctx,
        }
        layers = config.OLLAMA_NUM_GPU.get(model)
        if layers is not None:
            options["num_gpu"] = layers
        return options

    def for_local_work(self, model: str | None = None) -> OllamaClient:
        """Copy this client with a direct, pinned same-machine transport."""
        from aios.application.intelligence.transport_target import is_loopback_http_url

        if self.host == _DOCKER_OLLAMA_URL:
            target = f"http://{_docker_ollama_authority()}"
        else:
            try:
                parsed = urlsplit(self.host)
                hostname = parsed.hostname
                address = ipaddress.ip_address(
                    "127.0.0.1" if hostname == "localhost" else hostname or ""
                )
            except ValueError as exc:
                raise LLMError(
                    "Local-only Work requires a loopback IP or localhost"
                ) from exc
            if not is_loopback_http_url(self.host):
                raise LLMError("Local-only Work requires a loopback Ollama address")
            authority = f"[{address}]" if address.version == 6 else str(address)
            if parsed.port is not None:
                authority = f"{authority}:{parsed.port}"
            target = urlunsplit((parsed.scheme, authority, parsed.path, "", ""))
        strict = copy(self)
        strict.host = target
        strict.model = model or self.model
        strict._local_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )
        return strict

    def _open(self, request: urllib.request.Request, timeout: float):
        if self._local_opener is not None:
            return self._local_opener.open(request, timeout=timeout)
        return urllib.request.urlopen(request, timeout=timeout)

    def _read_response(
        self,
        request: urllib.request.Request,
        timeout: float,
        *,
        deadline: float | None = None,
    ) -> bytes:
        checkpoint = _ollama_stop_checkpoint.get()
        if self._local_opener is not None and (
            checkpoint is not None or deadline is not None
        ):
            # Strict chat uses a wall-clock timeout even when the turn has no
            # Stop record. The HTTP request closes before this step returns.
            return asyncio.run(
                _read_interruptible_ollama_response(
                    request, timeout, checkpoint, deadline=deadline
                )
            )
        with self._open(request, timeout=timeout) as response:
            return response.read()

    def require_local_model(self, model: str, *, deadline: float | None = None) -> None:
        """Fail closed on absent weights or an Ollama cloud stub."""
        if self._local_opener is None:
            return
        if model.lower().endswith((":cloud", "-cloud")):
            raise LLMError("Local-only Work requires an installed local model")
        request = urllib.request.Request(f"{self.host}/api/tags")
        for limit in (4, 6):
            timeout = limit if deadline is None else min(limit, deadline - monotonic())
            if timeout <= 0:
                raise LocalModelInventoryUnavailable(
                    "The retry deadline expired during local model revalidation"
                )
            try:
                catalog = json.loads(
                    self._read_response(request, timeout, deadline=deadline)
                )
                break
            except (OSError, ValueError) as exc:
                reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
                retryable = isinstance(reason, (TimeoutError, ConnectionError))
                if isinstance(exc, urllib.error.HTTPError):
                    # The local daemon can briefly fail listing installed models.
                    retryable = exc.code == 500
                    exc.close()
                if limit == 4 and retryable:
                    continue
                raise LocalModelInventoryUnavailable(
                    "Ollama did not provide a readable local model inventory"
                ) from exc
        rows = catalog.get("models") if isinstance(catalog, dict) else None
        if not isinstance(rows, list):
            raise LocalModelInventoryUnavailable(
                "Ollama did not provide a readable local model inventory"
            )
        matches = [
            row
            for row in rows
            if isinstance(row, dict)
            and str(row.get("name") or row.get("model") or "").removesuffix(":latest")
            == model.removesuffix(":latest")
        ]
        if (
            len(matches) != 1
            or not matches[0].get("digest")
            or any(matches[0].get(key) for key in ("remote_host", "remote_model"))
        ):
            raise LLMError("Local-only Work requires an installed local model")

    def _with_think(self, payload: dict[str, object]) -> dict[str, object]:
        if self.think is not None:
            payload["think"] = self.think
        return payload

    def complete(
        self, prompt: str, *, system: Optional[str] = None, json_mode: bool = False
    ) -> str:
        """Generate a single non-streaming completion from the local model.

        When *json_mode* is set, Ollama's ``format: "json"`` grammar constraint is
        requested so small local models (e.g. ``llama3.2:3b``) emit a single valid
        JSON object instead of trailing off into prose — the difference between an
        unparseable reflection and a reliable one.

        Raises:
            LLMError: On any transport or decoding failure.
        """
        payload: dict[str, object] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": self._options(self.model),
        }
        if system:
            payload["system"] = system
        if json_mode:
            payload["format"] = "json"

        request = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(self._with_think(payload)).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return _again_after_a_crash(
            lambda limit: self._complete_once(request, limit), self.timeout_s
        )

    def _complete_once(self, request: urllib.request.Request, limit: float) -> str:
        self.require_local_model(self.model)
        model_calls.observe("ollama", self.model, "complete")
        try:
            body = json.loads(self._read_response(request, limit).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise _refusal(exc, self.model, _what_it_said(exc)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"Ollama request to {self.host} failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise LLMError(f"Ollama returned a non-JSON response: {exc}") from exc

        return str(body.get("response", ""))

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
    ) -> dict[str, Any]:
        """Single non-streaming chat turn via Ollama ``/api/chat``.

        Used by the agentic tool loop: when *tools* are supplied and the model
        supports function calling, the returned message may carry a
        ``tool_calls`` list instead of (or alongside) ``content``.

        Args:
            messages: Ollama chat messages (``role`` + ``content`` [+ ``tool_calls``]).
            tools: Optional OpenAI-style function tool specs.
            model: Per-call model override.

        Returns:
            The assistant ``message`` dict (``role``/``content``/``tool_calls``).

        Raises:
            LLMError: On any transport or decoding failure.
        """
        output_tokens = max_tokens
        if output_tokens is not None and output_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        options = self._options(model or self.model)
        if output_tokens is not None:
            options["num_predict"] = output_tokens
        payload: dict[str, object] = {
            "model": model or self.model,
            "messages": messages,
            "stream": False,
            "options": options,
        }
        if tools:
            payload["tools"] = tools

        request = urllib.request.Request(
            f"{self.host}/api/chat",
            data=json.dumps(self._with_think(payload)).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        selected_model = model or self.model
        self.require_local_model(selected_model)
        deadline = monotonic() + self.timeout_s
        try:
            message = self._chat_once(
                request,
                selected_model,
                timeout=self.timeout_s,
                deadline=deadline if self._local_opener is not None else None,
            )
        except (LocalModelOutOfMemory, LocalModelLoadCrashed) as failure:
            left = deadline - monotonic()
            if self._local_opener is None and left > 1:
                _LOGGER.warning("%s Trying once more now.", failure)
                return self._chat_once(request, selected_model, timeout=left)
            retried = self._retry_local_chat(request, selected_model, deadline)
            if retried is None:
                raise
            return retried
        if self._local_opener is not None and not (
            str(message.get("content") or "").strip() or message.get("tool_calls")
        ):
            retried = self._retry_local_chat(request, selected_model, deadline)
            if retried is not None:
                return retried
        return message

    def _retry_local_chat(
        self,
        request: urllib.request.Request,
        model: str,
        deadline: float,
    ) -> dict[str, Any] | None:
        # The buffered first response provided no action. Recheck the model
        # and use only the original deadline's remainder on the same endpoint.
        if self._local_opener is None or deadline - monotonic() <= 1:
            return None
        try:
            self.require_local_model(model, deadline=deadline)
        except LocalModelInventoryUnavailable:
            if monotonic() >= deadline:
                return None
            raise
        remaining = deadline - monotonic()
        if remaining <= 0:
            return None
        message = self._chat_once(request, model, timeout=remaining, deadline=deadline)
        if monotonic() > deadline:
            raise LocalModelInferenceTimeout("The local model took too long to reply.")
        return message

    def _chat_once(
        self,
        request: urllib.request.Request,
        model: str,
        *,
        timeout: float,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        model_calls.observe("ollama", model, "chat")
        try:
            if deadline is not None:
                timeout = min(timeout, deadline - monotonic())
                if timeout <= 0:
                    raise TimeoutError("Local Ollama deadline expired before dispatch")
            body = json.loads(
                self._read_response(request, timeout, deadline=deadline).decode("utf-8")
            )
        except urllib.error.HTTPError as exc:
            detail = _what_it_said(exc)
            if (
                self._local_opener is not None
                and exc.code == 500
                and (
                    "out of memory" in detail.lower()
                    or "out-of-memory" in detail.lower()
                )
            ):
                raise LocalModelOutOfMemory(
                    "Ollama ran out of memory while running the local model."
                ) from exc
            raise _refusal(exc, model, detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            if self._local_opener is not None and isinstance(reason, TimeoutError):
                raise LocalModelInferenceTimeout(
                    "The local model took too long to reply."
                ) from exc
            raise LLMError(f"Ollama chat to {self.host} failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise LLMError(f"Ollama returned a non-JSON response: {exc}") from exc

        message = body.get("message") if isinstance(body, dict) else None
        if not isinstance(message, dict):
            return {"role": "assistant", "content": ""}
        return message

    def load_model(self) -> None:
        """Have Ollama load the model, with the options every call to it carries,
        so that the next call need not wait for it. No prompt is sent and nothing
        is generated, but it is a request to a model: recorded, and refused when
        it does not come through the gateway.

        Raises:
            LLMError: When it could not be loaded.
        """
        request = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(
                {
                    "model": self.model,
                    "options": self._options(self.model),
                    "stream": False,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        _again_after_a_crash(
            lambda limit: self._load_once(request, limit), self.timeout_s
        )

    def read_ahead(self, system: str) -> None:
        """Have the model read *system* now, the beginning of a system prompt. Ollama
        keeps what was read last, and a chat that begins with it goes on from there.

        Raw, so that it ends inside the system prompt: Ollama can only go on from a
        place just before the end of what it read, and a whole chat request ends with
        the marks of an answer. Only for models with these marks (Qwen's); another
        would read it for nothing. It takes 5 to 13 s on the operator's laptop, and
        what waits behind it waits no longer than 20.

        Raises:
            LLMError: When it could not be read.
        """
        if not self.model.startswith("qwen"):
            return
        self.require_local_model(self.model)
        model_calls.observe("ollama", self.model, "read_ahead")
        request = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(
                {
                    "model": self.model,
                    "prompt": f"<|im_start|>system\n{system}",
                    "raw": True,
                    "options": {**self._options(self.model), "num_predict": 1},
                    "stream": False,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            self._read_response(request, 20.0)
        except (urllib.error.HTTPError, http.client.HTTPException, OSError) as exc:
            raise LLMError(f"'{self.model}' could not read ahead: {exc}") from exc

    def _load_once(self, request: urllib.request.Request, limit: float) -> None:
        self.require_local_model(self.model)
        model_calls.observe("ollama", self.model, "load_model")
        try:
            self._read_response(request, limit)
        except urllib.error.HTTPError as exc:
            raise _refusal(exc, self.model, _what_it_said(exc)) from exc
        except (http.client.HTTPException, OSError) as exc:
            raise LLMError(f"Ollama could not load '{self.model}': {exc}") from exc

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        model: Optional[str] = None,
    ) -> Iterator[str]:
        """Yield a chat reply as the local model writes it (``/api/chat``).

        The cloud clients had this and the local one did not, so a chat turn
        waited for the whole local reply before showing its first word: 39-62 s
        on the operator's laptop for a reply that starts after 3 (measured
        2026-12-22). With *tools* the reply is not streamed: a tool call is
        only usable whole.

        Raises:
            LLMError: On any transport or decoding failure.
        """
        if tools:
            message = self.chat(messages, tools=tools, model=model)
            content = str(message.get("content") or "")
            if content:
                yield content
            return
        selected = model or self.model
        yield from self._stream(
            "/api/chat",
            {
                "model": selected,
                "messages": messages,
                "stream": True,
                "options": self._options(selected),
            },
            method="stream_chat",
            piece_of=lambda chunk: (chunk.get("message") or {}).get("content"),
        )

    def stream_complete(
        self, prompt: str, *, system: Optional[str] = None, model: Optional[str] = None
    ) -> Iterator[str]:
        """Yield completion text chunks as the local model produces them.

        Talks to Ollama's streaming ``/api/generate``, yielding each
        ``response`` fragment so callers can forward tokens to a client in real
        time. *model* overrides the instance default for a single call (used
        when the UI selects a specific local model).

        Raises:
            LLMError: On any transport or decoding failure.
        """
        selected = model or self.model
        payload: dict[str, object] = {
            "model": selected,
            "prompt": prompt,
            "stream": True,
            "options": self._options(selected),
        }
        if system:
            payload["system"] = system
        yield from self._stream(
            "/api/generate",
            payload,
            method="stream_complete",
            piece_of=lambda chunk: chunk.get("response"),
        )

    def _stream(
        self,
        path: str,
        payload: dict[str, object],
        *,
        method: str,
        piece_of: Callable[[dict[str, Any]], object],
    ) -> Iterator[str]:
        """Ollama's newline-delimited JSON stream, one piece of text at a time.

        A stream that reports an error, or ends before ``done``, raises: what
        came before it is not a finished reply. Closing this generator closes
        the connection, which makes Ollama stop generating.
        """
        model = str(payload["model"])
        request = urllib.request.Request(
            f"{self.host}{path}",
            data=json.dumps(self._with_think(payload)).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _again_after_a_crash(
                lambda limit: self._open_stream(request, model, method, limit),
                self.timeout_s,
            ) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("error"):
                        raise LLMError(
                            f"Ollama stopped for model '{model}': {chunk['error']}"
                        )
                    piece = piece_of(chunk)
                    if piece:
                        yield str(piece)
                    if chunk.get("done"):
                        return
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            TimeoutError,
            OSError,
        ) as exc:
            raise LLMError(f"Ollama stream to {self.host} failed: {exc}") from exc
        raise LLMError(f"Ollama's reply for model '{model}' ended before it was done")

    def _open_stream(
        self, request: urllib.request.Request, model: str, method: str, limit: float
    ) -> Any:
        self.require_local_model(model)
        model_calls.observe("ollama", model, method)
        try:
            return self._open(request, timeout=limit)
        except urllib.error.HTTPError as exc:
            raise _refusal(exc, model, _what_it_said(exc)) from exc

    def list_models(self) -> dict[str, Any]:
        """Return installed local models as ``{"available": bool, "models": [str]}``.

        ``available`` reports whether the Ollama server answered at all, so the
        UI can distinguish "engine down" from "engine up but nothing pulled".
        Never raises — failures collapse to ``{"available": False, "models": []}``.
        """
        try:
            request = urllib.request.Request(f"{self.host}/api/tags", method="GET")
            with urllib.request.urlopen(request, timeout=4) as response:
                body = json.loads(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - discovery must never raise
            return {"available": False, "models": []}
        names = [
            str(m.get("name", "")) for m in body.get("models", []) if m.get("name")
        ]
        return {"available": True, "models": names}

    def list_detailed_models(self) -> list[dict[str, Any]]:
        """Return installed local models with all available Ollama metadata."""
        try:
            request = urllib.request.Request(f"{self.host}/api/tags", method="GET")
            with urllib.request.urlopen(request, timeout=4) as response:
                body = json.loads(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return []
        return [
            m for m in body.get("models", []) if isinstance(m, dict) and "name" in m
        ]

    def running_model_metrics(self) -> dict[str, Any]:
        """Return real resident-model memory metrics from Ollama's /api/ps."""
        try:
            request = urllib.request.Request(f"{self.host}/api/ps", method="GET")
            with urllib.request.urlopen(request, timeout=4) as response:
                body = json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - qualification records unknown state
            return {"available": False, "models": [], "error_type": type(exc).__name__}
        models = body.get("models", [])
        return {
            "available": isinstance(models, list),
            "models": [model for model in models if isinstance(model, dict)],
        }

    def is_available(self) -> bool:
        """Return True if the Ollama server answers a tags probe within 4s."""
        try:
            request = urllib.request.Request(f"{self.host}/api/tags", method="GET")
            with urllib.request.urlopen(request, timeout=4) as response:
                return response.status == 200
        except Exception:  # noqa: BLE001 - availability check must never raise
            return False
