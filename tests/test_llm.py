"""Contract tests for the local Ollama client using fakes and loopback fixtures."""

from __future__ import annotations

import asyncio
import io
import json
import ssl
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Thread

import pytest

from aios import config
from aios.core import llm
from aios.core.llm import LLMError, OllamaClient


class FakeResponse:
    def __init__(
        self, body: bytes = b"", *, lines: list[bytes] | None = None, status: int = 200
    ):
        self.body = body
        self.lines = lines or []
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self.body

    def __iter__(self):
        return iter(self.lines)


@pytest.mark.parametrize("outcome", ["redirect", "unavailable", "timeout"])
def test_controlled_local_chat_preserves_transport_and_failure_contract(
    monkeypatch, outcome
):
    import httpx

    targets = []

    async def receive(request):
        targets.append(str(request.url))
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "qwen", "digest": "installed"}]}
            )
        if outcome == "timeout":
            await asyncio.sleep(5)
        if outcome == "redirect":
            return httpx.Response(307, headers={"Location": "http://192.0.2.42/follow"})
        return httpx.Response(503, text="model unavailable")

    async_client = httpx.AsyncClient

    def local_http_client(**kwargs):
        assert kwargs["trust_env"] is False
        return async_client(transport=httpx.MockTransport(receive), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", local_http_client)
    host = "http://127.0.0.1:11434"
    client = OllamaClient("qwen", host=host, timeout_s=0.15).for_local_work()
    error_type = llm.LocalModelInferenceTimeout if outcome == "timeout" else LLMError
    message = {
        "redirect": "HTTP 307",
        "unavailable": "model unavailable",
        "timeout": "took too long",
    }[outcome]
    with (
        llm.local_ollama_stop_scope(lambda: None),
        pytest.raises(error_type, match=message),
    ):
        client.chat([{"role": "user", "content": "LOCAL"}])

    assert targets == [f"{host}/api/tags", f"{host}/api/chat"]


@pytest.mark.parametrize("certificate_ip", ["127.0.0.1", "127.0.0.2"])
def test_controlled_local_chat_uses_the_admission_tls_trust(
    monkeypatch, tmp_path, certificate_ip
):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    identity = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "GAGOS loopback test")]
    )
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(identity)
        .issuer_name(identity)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip_address(certificate_ip))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, True, True, None, None),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "loopback.pem", tmp_path / "fixture-key.pem"
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_file))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)

    class LocalOllamaHTTPS(BaseHTTPRequestHandler):
        def _send(self, payload):
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send({"models": [{"name": "qwen", "digest": "installed"}]})

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self._send({"message": {"role": "assistant", "content": "LOCAL"}})

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalOllamaHTTPS) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        try:
            client = OllamaClient(
                "qwen", host=f"https://127.0.0.1:{server.server_port}"
            ).for_local_work()
            if certificate_ip == "127.0.0.1":
                client.require_local_model("qwen")
                with llm.local_ollama_stop_scope(lambda: None):
                    assert (
                        client.chat([{"role": "user", "content": "LOCAL"}])["content"]
                        == "LOCAL"
                    )
            else:
                with (
                    llm.local_ollama_stop_scope(lambda: None),
                    pytest.raises(llm.LocalModelInventoryUnavailable),
                ):
                    client.chat([{"role": "user", "content": "LOCAL"}])
        finally:
            server.shutdown()
            serving.join(timeout=2)


def _payload(request) -> dict:
    return json.loads(request.data.decode("utf-8"))


def test_local_work_rejects_an_off_box_ollama_before_opening_transport() -> None:
    with pytest.raises(LLMError, match="loopback"):
        OllamaClient("qwen", host="http://192.0.2.42:11434").for_local_work()


def test_compose_local_work_pins_the_docker_injected_address(
    monkeypatch, tmp_path
) -> None:
    hosts = tmp_path / "hosts"
    hosts.write_text(
        "192.168.65.254 host.docker.internal\nfd00::254 host.docker.internal\n"
    )
    marker = tmp_path / ".dockerenv"
    marker.touch()
    monkeypatch.setattr(config, "LOCAL_WORK_DOCKER_HOST_GATEWAY", True, raising=False)
    monkeypatch.setattr(llm, "_DOCKER_HOSTS", hosts, raising=False)
    monkeypatch.setattr(llm, "_DOCKER_MARKER", marker, raising=False)
    client = OllamaClient("qwen", host="http://host.docker.internal:11434")
    assert client.for_local_work().host == "http://192.168.65.254:11434"
    assert client.host == "http://host.docker.internal:11434"


@pytest.mark.parametrize(
    ("host", "entries", "enabled", "in_docker"),
    [
        (
            "http://host.docker.internal:11434",
            "192.168.65.254 host.docker.internal",
            False,
            True,
        ),
        (
            "http://host.docker.internal:11434",
            "192.168.65.254 host.docker.internal",
            True,
            False,
        ),
        ("http://host.docker.internal:11434", "", True, True),
        (
            "http://host.docker.internal:11434",
            "203.0.113.42 host.docker.internal",
            True,
            True,
        ),
        (
            "http://host.docker.internal:11434",
            "192.168.2.2 host.docker.internal\n192.168.2.3 host.docker.internal",
            True,
            True,
        ),
        (
            "http://another-host:11434",
            "192.168.65.254 host.docker.internal",
            True,
            True,
        ),
        (
            "http://host.docker.internal:8080",
            "192.168.65.254 host.docker.internal",
            True,
            True,
        ),
    ],
)
def test_compose_gateway_fails_closed_without_dns_or_http(
    monkeypatch, tmp_path, host, entries, enabled, in_docker
):
    hosts = tmp_path / "hosts"
    hosts.write_text(entries)
    marker = tmp_path / ".dockerenv"
    if in_docker:
        marker.touch()
    monkeypatch.setattr(
        config, "LOCAL_WORK_DOCKER_HOST_GATEWAY", enabled, raising=False
    )
    monkeypatch.setattr(llm, "_DOCKER_HOSTS", hosts, raising=False)
    monkeypatch.setattr(llm, "_DOCKER_MARKER", marker, raising=False)
    monkeypatch.setattr(
        "socket.getaddrinfo", lambda *_: pytest.fail("Unexpected DNS lookup")
    )
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.build_opener",
        lambda *_: pytest.fail("Opened untrusted transport"),
    )
    with pytest.raises(LLMError, match="loopback|Docker host"):
        OllamaClient("qwen", host=host).for_local_work()


def test_local_inventory_retries_a_timeout_only_before_sending_inference(monkeypatch):
    seen = []
    client = OllamaClient("qwen", host="http://127.0.0.1:11434").for_local_work()

    def read(request, timeout):
        seen.append(request.get_method())
        if len(seen) == 1:
            raise urllib.error.URLError(TimeoutError("inventory timed out"))
        return FakeResponse(b'{"models":[{"name":"qwen","digest":"local"}]}')

    monkeypatch.setattr(client, "_open", read)
    client.require_local_model("qwen")
    assert seen == ["GET", "GET"]


@pytest.mark.parametrize(
    ("status", "recovery", "expected_timeouts"),
    [
        (500, True, [4, 6]),
        (500, False, [4, 6]),
        (403, False, [4]),
    ],
)
def test_local_inventory_retries_one_ollama_internal_error(
    monkeypatch, status, recovery, expected_timeouts
):
    attempts = []
    host = "http://127.0.0.1:11434"
    client = OllamaClient("qwen", host=host).for_local_work()

    def read(request, timeout):
        attempts.append(timeout)
        assert (request.get_method(), request.full_url) == ("GET", f"{host}/api/tags")
        if recovery and len(attempts) == 2:
            return FakeResponse(b'{"models":[{"name":"qwen","digest":"local"}]}')
        raise urllib.error.HTTPError(
            request.full_url, status, "Inventory unavailable", None, None
        )

    monkeypatch.setattr(client, "_open", read)
    if recovery:
        client.require_local_model("qwen")
    else:
        with pytest.raises(llm.LocalModelInventoryUnavailable):
            client.require_local_model("qwen")
    assert attempts == expected_timeouts


@pytest.mark.parametrize("recovers", [True, False])
def test_local_chat_retries_an_empty_reply_once_before_any_actions(
    monkeypatch, recovers
):
    seen = []
    client = OllamaClient("qwen", host="http://127.0.0.1:11434").for_local_work()

    def read(request, timeout):
        seen.append(request.get_method())
        if request.get_method() == "GET":
            return FakeResponse(b'{"models":[{"name":"qwen","digest":"local"}]}')
        content = "LOCAL" if recovers and seen.count("POST") == 2 else " "
        return FakeResponse(json.dumps({"message": {"content": content}}).encode())

    monkeypatch.setattr(
        client,
        "_read_response",
        lambda request, timeout, **_: read(request, timeout).read(),
    )
    reply = client.chat([{"role": "user", "content": "Answer LOCAL"}])
    assert reply["content"].strip() == ("LOCAL" if recovers else "")
    assert seen == ["GET", "POST", "GET", "POST"]


@pytest.mark.parametrize("recovers", [True, False])
def test_local_chat_retries_a_startup_memory_failure_with_the_remaining_budget(
    monkeypatch, recovers
):
    calls = []
    elapsed = 0.0
    client = OllamaClient(
        "qwen", host="http://127.0.0.1:11434", timeout_s=9
    ).for_local_work()

    def read(request, timeout):
        nonlocal elapsed
        method = request.get_method()
        calls.append((method, timeout))
        if method == "GET":
            return FakeResponse(b'{"models":[{"name":"qwen","digest":"local"}]}')
        if recovers and len(calls) == 4:
            return FakeResponse(b'{"message":{"content":"LOCAL"}}')
        elapsed += 4
        payload = b'{"error":"llama-server reported out-of-memory during startup: unable to allocate CUDA_Host buffer"}'
        raise urllib.error.HTTPError(
            request.full_url, 500, "Internal Server Error", None, io.BytesIO(payload)
        )

    monkeypatch.setattr(llm, "monotonic", lambda: elapsed)
    monkeypatch.setattr(
        client,
        "_read_response",
        lambda request, timeout, **_: read(request, timeout).read(),
    )
    messages = [{"role": "user", "content": "Answer LOCAL"}]
    if recovers:
        assert client.chat(messages)["content"] == "LOCAL"
    else:
        with pytest.raises(LLMError) as failure:
            client.chat(messages)
        assert type(failure.value).__name__ == "LocalModelOutOfMemory"
    assert calls == [("GET", 4), ("POST", 9), ("GET", 4), ("POST", 5)]


def test_retry_inventory_cannot_extend_the_local_chat_deadline(monkeypatch):
    calls = []
    elapsed = 0.0
    client = OllamaClient(
        "qwen", host="http://127.0.0.1:11434", timeout_s=9
    ).for_local_work()

    def read(request, timeout):
        nonlocal elapsed
        calls.append((request.get_method(), timeout))
        if len(calls) == 1:
            return FakeResponse(b'{"models":[{"name":"qwen","digest":"local"}]}')
        if len(calls) == 2:
            elapsed += 7
            raise urllib.error.HTTPError(
                request.full_url,
                500,
                "Internal Server Error",
                None,
                io.BytesIO(
                    b'{"error":"llama-server reported out-of-memory during startup"}'
                ),
            )
        elapsed += timeout
        raise TimeoutError("inventory timed out")

    monkeypatch.setattr(llm, "monotonic", lambda: elapsed)
    monkeypatch.setattr(
        client,
        "_read_response",
        lambda request, timeout, **_: read(request, timeout).read(),
    )
    with pytest.raises(llm.LocalModelOutOfMemory):
        client.chat([{"role": "user", "content": "Answer LOCAL"}])
    assert calls == [("GET", 4), ("POST", 9), ("GET", 2)]
    assert elapsed == 9


def test_strict_chat_without_stop_enforces_total_timeout_on_memory_retry(monkeypatch):
    import httpx

    calls = []
    catalog = b'{"models":[{"name":"qwen","digest":"installed"}]}'
    error = b'{"error":"llama-server reported out-of-memory during startup"}'
    answer = b'{"message":{"content":"LOCAL"}}'
    host = "http://127.0.0.1:11434"
    client = OllamaClient("qwen", host=host, timeout_s=1.1).for_local_work()
    async_client = httpx.AsyncClient
    posts = 0

    async def receive(request):
        nonlocal posts
        calls.append((request.method, str(request.url)))
        if request.method == "GET":
            return httpx.Response(200, content=catalog)
        posts += 1
        if posts == 1:
            return httpx.Response(500, content=error)
        await asyncio.sleep(3)
        return httpx.Response(200, content=answer)

    def idle_timeout_only(request, timeout):
        nonlocal posts
        calls.append((request.get_method(), request.full_url))
        if request.get_method() == "GET":
            return FakeResponse(catalog)
        posts += 1
        if posts == 1:
            raise urllib.error.HTTPError(
                request.full_url, 500, "Internal Server Error", None, io.BytesIO(error)
            )
        return FakeResponse(answer)

    monkeypatch.setattr(llm, "monotonic", lambda: 0)
    monkeypatch.setattr(client, "_open", idle_timeout_only)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: async_client(transport=httpx.MockTransport(receive), **kw),
    )
    with pytest.raises(llm.LocalModelInferenceTimeout):
        client.chat([{"role": "user", "content": "Answer LOCAL"}])
    assert calls == [("GET", f"{host}/api/tags"), ("POST", f"{host}/api/chat")] * 2


def test_retry_is_not_dispatched_after_telemetry_consumes_its_deadline(monkeypatch):
    elapsed = 0.0
    observed = 0
    calls = []
    client = OllamaClient(
        "qwen", host="http://127.0.0.1:11434", timeout_s=5
    ).for_local_work()

    def observe(*_):
        nonlocal elapsed, observed
        observed += 1
        if observed == 2:
            elapsed = 6

    def read(request, timeout, **_):
        method = request.get_method()
        calls.append((method, elapsed))
        if method == "GET":
            return b'{"models":[{"name":"qwen","digest":"installed"}]}'
        if observed == 1:
            raise urllib.error.HTTPError(
                request.full_url,
                500,
                "Internal Server Error",
                None,
                io.BytesIO(
                    b'{"error":"llama-server reported out-of-memory during startup"}'
                ),
            )
        return b'{"message":{"content":"Late retry"}}'

    monkeypatch.setattr(llm, "monotonic", lambda: elapsed)
    monkeypatch.setattr(llm.model_calls, "observe", observe)
    monkeypatch.setattr(client, "_read_response", read)
    with pytest.raises(llm.LocalModelInferenceTimeout):
        client.chat([{"role": "user", "content": "Answer LOCAL"}])
    assert calls == [("GET", 0), ("POST", 0), ("GET", 0)]


def test_local_chat_returns_a_tool_call_without_retrying(monkeypatch):
    seen = []
    client = OllamaClient("qwen", host="http://127.0.0.1:11434").for_local_work()
    tool_calls = [{"function": {"name": "read_file", "arguments": {}}}]

    def read(request, timeout):
        seen.append(request.get_method())
        if request.get_method() == "GET":
            return FakeResponse(b'{"models":[{"name":"qwen","digest":"local"}]}')
        return FakeResponse(
            json.dumps({"message": {"content": "", "tool_calls": tool_calls}}).encode()
        )

    monkeypatch.setattr(
        client,
        "_read_response",
        lambda request, timeout, **_: read(request, timeout).read(),
    )
    assert (
        client.chat([{"role": "user", "content": "Read a file"}])["tool_calls"]
        == tool_calls
    )
    assert seen == ["GET", "POST"]


def test_local_chat_rechecks_model_locality_before_retrying(monkeypatch):
    seen = []
    client = OllamaClient("qwen", host="http://127.0.0.1:11434").for_local_work()

    def read(request, timeout):
        seen.append(request.get_method())
        if request.get_method() == "POST":
            return FakeResponse(b'{"message":{"content":""}}')
        model = {"name": "qwen", "digest": "local"}
        if len(seen) > 1:
            model["remote_model"] = "cloud-stub"
        return FakeResponse(json.dumps({"models": [model]}).encode())

    monkeypatch.setattr(
        client,
        "_read_response",
        lambda request, timeout, **_: read(request, timeout).read(),
    )
    with pytest.raises(LLMError, match="installed local model"):
        client.chat([{"role": "user", "content": "Answer LOCAL"}])
    assert seen == ["GET", "POST", "GET"]


def test_local_work_refuses_a_cloud_model_alias_before_inference(monkeypatch) -> None:
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append(request.full_url)
            return FakeResponse(
                b'{"models":[{"name":"qwen:latest","digest":"local","remote_host":"https://ollama.com"}]}'
            )

    monkeypatch.setattr(
        "aios.core.llm.urllib.request.build_opener", lambda *handlers: Opener()
    )
    client = OllamaClient("qwen", host="http://127.0.0.1:11434").for_local_work()
    with pytest.raises(LLMError, match="installed local model"):
        client.chat([{"role": "user", "content": "private fixture prompt"}])
    assert calls == ["http://127.0.0.1:11434/api/tags"]


def test_local_work_uses_a_direct_opener_with_no_redirects(monkeypatch) -> None:
    seen = []

    class Opener:
        def open(self, request, timeout):
            seen.append(request.full_url)
            if request.full_url.endswith("/api/tags"):
                return FakeResponse(
                    b'{"models":[{"name":"qwen:latest","digest":"local"}]}'
                )
            return FakeResponse(b'{"response":"done"}')

    def build_opener(*handlers):
        proxy, redirect = handlers
        assert proxy.proxies == {}
        assert (
            redirect.redirect_request(
                None, None, 302, "redirect", {}, "https://example.com"
            )
            is None
        )
        return Opener()

    monkeypatch.setattr("aios.core.llm.urllib.request.build_opener", build_opener)
    client = OllamaClient("qwen", host="http://127.0.0.1:11434").for_local_work()
    assert client.complete("local answer") == "done"
    assert seen == [
        "http://127.0.0.1:11434/api/tags",
        "http://127.0.0.1:11434/api/generate",
    ]


def test_complete_sends_options_and_system(monkeypatch) -> None:
    seen = {}

    def urlopen(request, timeout):
        seen.update(request=request, timeout=timeout)
        return FakeResponse(b'{"response":"done"}')

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient(
        "qwen", host="http://ollama/", timeout_s=9, temperature=0.2, num_ctx=4096
    )

    assert client.complete("build it", system="be precise") == "done"
    assert seen["request"].full_url == "http://ollama/api/generate"
    assert seen["timeout"] == 9
    assert _payload(seen["request"]) == {
        "model": "qwen",
        "prompt": "build it",
        "stream": False,
        "options": {"temperature": 0.2, "num_ctx": 4096},
        "system": "be precise",
    }


def test_json_mode_requests_ollama_format_constraint(monkeypatch) -> None:
    seen = {}

    def urlopen(request, timeout):
        seen.update(request=request)
        return FakeResponse(b'{"response":"{}"}')

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient("qwen", host="http://ollama")

    # json_mode=True constrains decoding to a valid JSON object...
    client.complete("reflect", system="schema", json_mode=True)
    assert _payload(seen["request"]).get("format") == "json"

    # ...and is absent by default so ordinary completions stream free text.
    client.complete("chat")
    assert "format" not in _payload(seen["request"])


def test_complete_surfaces_http_transport_and_decode_errors(monkeypatch) -> None:
    client = OllamaClient("qwen", host="http://ollama")

    error = urllib.error.HTTPError(
        "http://ollama/api/generate",
        500,
        "server error",
        None,
        io.BytesIO(b"out of memory"),
    )
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    with pytest.raises(LLMError, match="out of memory"):
        client.complete("x")

    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("offline")),
    )
    with pytest.raises(LLMError, match="request.*failed"):
        client.complete("x")

    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: FakeResponse(b"not-json"),
    )
    with pytest.raises(LLMError, match="non-JSON"):
        client.complete("x")


def test_chat_sends_tools_and_model_override(monkeypatch) -> None:
    seen = {}
    reply = {
        "message": {"role": "assistant", "content": "", "tool_calls": [{"id": "x"}]}
    }

    def urlopen(request, timeout):
        seen["request"] = request
        return FakeResponse(json.dumps(reply).encode("utf-8"))

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient("default", host="http://ollama")
    tools = [{"type": "function", "function": {"name": "read_file"}}]

    assert (
        client.chat(
            [{"role": "user", "content": "read"}], tools=tools, model="tool-model"
        )
        == reply["message"]
    )
    assert _payload(seen["request"])["model"] == "tool-model"
    assert _payload(seen["request"])["tools"] == tools


def test_chat_returns_safe_empty_message_for_malformed_response(monkeypatch) -> None:
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: FakeResponse(b'{"message":"not-an-object"}'),
    )
    assert OllamaClient().chat([]) == {"role": "assistant", "content": ""}


def test_chat_surfaces_http_transport_and_decode_errors(monkeypatch) -> None:
    client = OllamaClient("qwen")
    error = urllib.error.HTTPError(
        "http://ollama/api/chat", 404, "not found", None, io.BytesIO(b"unknown model")
    )
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    with pytest.raises(LLMError, match="unknown model"):
        client.chat([])

    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("offline")),
    )
    with pytest.raises(LLMError, match="chat.*failed"):
        client.chat([])

    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: FakeResponse(b"not-json"),
    )
    with pytest.raises(LLMError, match="non-JSON"):
        client.chat([])


def test_stream_complete_skips_invalid_lines_and_stops_at_done(monkeypatch) -> None:
    seen = {}

    def urlopen(request, timeout):
        seen["request"] = request
        return FakeResponse(
            lines=[
                b"\n",
                b"not-json\n",
                b'{"response":"one"}\n',
                b'{"response":"two","done":true}\n',
                b'{"response":"ignored"}\n',
            ]
        )

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient("default", host="http://ollama")

    assert list(client.stream_complete("go", system="rules", model="selected")) == [
        "one",
        "two",
    ]
    payload = _payload(seen["request"])
    assert payload["model"] == "selected"
    assert payload["stream"] is True
    assert payload["system"] == "rules"


def test_stream_complete_surfaces_transport_error(monkeypatch) -> None:
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("offline")),
    )
    with pytest.raises(LLMError, match="stream.*failed"):
        list(OllamaClient().stream_complete("go"))


def test_stream_complete_surfaces_http_error_detail(monkeypatch) -> None:
    error = urllib.error.HTTPError(
        "http://ollama/api/generate",
        500,
        "server error",
        None,
        io.BytesIO(b"model crashed"),
    )
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    with pytest.raises(LLMError, match="model crashed"):
        list(OllamaClient("qwen").stream_complete("go"))


def test_loading_the_model_sends_its_options_and_no_prompt(monkeypatch) -> None:
    """Other options than the next call's would make Ollama load it twice."""
    asked = []

    def urlopen(request, timeout):
        asked.append(request)
        return FakeResponse(b'{"done":true,"done_reason":"load"}')

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient("qwen", host="http://ollama")
    client.load_model()
    (request,) = asked
    payload = _payload(request)
    assert request.full_url == "http://ollama/api/generate"
    assert payload["options"] == client._options("qwen")
    assert "prompt" not in payload and "messages" not in payload


def test_reading_ahead_ends_inside_the_system_prompt(monkeypatch) -> None:
    """Ollama goes on from a place just before the end of what it read. After a whole
    chat request that lies behind the marks of an answer, where no message goes on."""
    asked = []

    def urlopen(request, timeout):
        asked.append(request)
        assert timeout <= 20, "the memory encoder waits for it"
        return FakeResponse(b'{"done":true}')

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient("qwen3.5:9b", host="http://ollama")
    client.read_ahead("You are GAGOS.")
    (request,) = asked
    payload = _payload(request)
    assert request.full_url == "http://ollama/api/generate"
    assert payload["raw"] is True
    assert payload["prompt"] == "<|im_start|>system\nYou are GAGOS."
    # Other options than the next call's would make Ollama load the model again.
    assert payload["options"] == {**client._options("qwen3.5:9b"), "num_predict": 1}

    OllamaClient("llama3", host="http://ollama").read_ahead("You are GAGOS.")
    assert len(asked) == 1, "a model with other marks would read it for nothing"


def test_a_model_that_does_not_load_is_an_llm_error(monkeypatch) -> None:
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("offline")),
    )
    with pytest.raises(LLMError, match="could not load 'qwen'"):
        OllamaClient("qwen").load_model()


def _streaming(monkeypatch, lines: list[bytes]) -> dict:
    """Ollama answering with *lines*; what it was asked, and how far it was read."""
    seen: dict = {"read": 0}

    def reading():
        for line in lines:
            seen["read"] += 1
            yield line

    def urlopen(request, timeout):
        seen["request"] = request
        response = FakeResponse()
        response.__class__ = type(
            "Streamed", (FakeResponse,), {"__iter__": lambda _: reading()}
        )
        return response

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    return seen


def test_a_chat_reply_streams_as_it_is_written(monkeypatch) -> None:
    """Without this the chat waited 39-62 s for the whole reply (2026-12-22)."""
    seen = _streaming(
        monkeypatch,
        [
            b'{"message":{"role":"assistant","content":"Bilkul"}}\n',
            b'{"message":{"content":"","thinking":"hmm"}}\n',
            b'{"message":{"content":", yaar"}}\n',
            b'{"message":{"content":""},"done":true}\n',
            b'{"message":{"content":"ignored"}}\n',
        ],
    )
    client = OllamaClient("default", host="http://ollama", think=False)
    turn = [{"role": "user", "content": "hi"}]

    reply = client.stream_chat(turn, model="selected")
    assert next(reply) == "Bilkul" and seen["read"] == 1, "before the rest exists"
    assert list(reply) == [", yaar"] and seen["read"] == 4

    assert seen["request"].full_url == "http://ollama/api/chat"
    payload = _payload(seen["request"])
    assert payload["model"] == "selected" and payload["messages"] == turn
    assert payload["stream"] is True and payload["think"] is False


def test_a_chat_with_tools_is_answered_whole(monkeypatch) -> None:
    body = b'{"message":{"content":"done","tool_calls":[{"function":{"name":"x"}}]}}'
    asked: list[bytes] = []

    def urlopen(request, timeout):
        asked.append(request.data)
        return FakeResponse(body)

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    reply = OllamaClient("qwen").stream_chat([], tools=[{"type": "function"}])
    assert list(reply) == ["done"]
    assert b'"stream": false' in asked[0] and b'"tools"' in asked[0]


@pytest.mark.parametrize(
    ("last", "said"),
    [
        (b'{"error":"model runner has crashed"}\n', "runner has crashed"),
        (b'{"message":{"content":" half"}}\n', "ended before it was done"),
    ],
)
def test_half_a_reply_is_never_passed_off_as_whole(monkeypatch, last, said) -> None:
    _streaming(monkeypatch, [b'{"message":{"content":"Only"}}\n', last])
    heard: list[str] = []
    with pytest.raises(LLMError, match=said):
        for piece in OllamaClient("qwen").stream_chat([]):
            heard.append(piece)
    assert heard[0] == "Only"


def test_a_connection_lost_mid_reply_is_an_llm_error(monkeypatch) -> None:
    import http.client

    def broken():
        yield b'{"message":{"content":"Only"}}\n'
        raise http.client.IncompleteRead(b"")

    response = FakeResponse()
    response.__class__ = type(
        "Broken", (FakeResponse,), {"__iter__": lambda _: broken()}
    )
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen", lambda *a, **k: response
    )
    with pytest.raises(LLMError, match="stream.*failed"):
        list(OllamaClient("qwen").stream_chat([]))


def test_model_discovery_and_availability_fail_soft(monkeypatch) -> None:
    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: FakeResponse(
            b'{"models":[{"name":"qwen"},{"name":""},{"other":1}]}'
        ),
    )
    client = OllamaClient()
    assert client.list_models() == {"available": True, "models": ["qwen"]}
    assert client.is_available() is True

    monkeypatch.setattr(
        "aios.core.llm.urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("offline")),
    )
    assert client.list_models() == {"available": False, "models": []}
    assert client.is_available() is False


@pytest.mark.parametrize("think", [False, True])
def test_think_is_sent_on_every_endpoint_when_set(monkeypatch, think) -> None:
    """A thinking model at its default reasons silently before every answer:
    51-64 s per clerical job that took 1.2-4.6 s with think=false (2026-10-12)."""
    payloads: list[dict] = []

    def urlopen(request, timeout):
        payloads.append(_payload(request))
        if request.full_url.endswith("/api/chat"):
            return FakeResponse(b'{"message":{"role":"assistant","content":"ok"}}')
        if _payload(request).get("stream"):
            return FakeResponse(lines=[b'{"response":"ok","done":true}'])
        return FakeResponse(b'{"response":"ok"}')

    monkeypatch.setattr("aios.core.llm.urllib.request.urlopen", urlopen)
    client = OllamaClient("qwen3.5:9b", host="http://ollama", think=think)
    client.complete("x", json_mode=True)
    client.chat([{"role": "user", "content": "x"}])
    list(client.stream_complete("x"))
    assert [p["think"] for p in payloads] == [think, think, think]


def test_the_clerk_asks_its_models_not_to_think() -> None:
    from aios.application.local_workforce.service import LocalWorkforceService

    service = LocalWorkforceService.__new__(LocalWorkforceService)
    service.ollama = OllamaClient("base", host="http://ollama")
    client = service._default_model_client("qwen3.5:9b")
    assert isinstance(client, OllamaClient)
    assert client.model == "qwen3.5:9b"
    assert client.think is False
