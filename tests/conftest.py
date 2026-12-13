"""Session-wide test isolation.

CRITICAL ORDERING: pytest imports this file BEFORE any test module, and therefore
before ``aios.config`` is first imported (config is only pulled in by the test
modules). We exploit that ordering to point the whole test session at a throwaway
``AIOS_DATA_DIR`` *before* config derives its paths — so tests never read or write
the real ``data/`` (the SQLite memory/audit DBs and the FAISS index).

``aios.config`` reads ``AIOS_DATA_DIR`` via ``_env_path`` at import time and
derives ``DATA_DIR`` and, from it, ``MEMORY_DB_PATH`` / ``AUDIT_DB_PATH`` /
``FAISS_INDEX_PATH`` / ``ROLLBACK_DIR``. Setting the env var here thus isolates the
entire run to a fresh temp directory with an empty index — which also makes the
old per-test ``hybrid_search`` stub unnecessary: ``hybrid_search`` short-circuits
to ``[]`` on an empty index without ever loading the embedding model.

Nothing from ``aios`` may be imported above this assignment, or config would bind
to the real ``data/`` first.
"""

from __future__ import annotations

import atexit
import getpass
import os
import shutil
from pathlib import Path
from uuid import uuid4
import _pytest.pathlib as pytest_pathlib
import pytest

# Patch TestClient to always include a local Origin so mutation protection allows it
from fastapi.testclient import TestClient

_original_testclient_init = TestClient.__init__
_original_testclient_request = TestClient.request
_TEST_OPERATOR_CREDENTIAL = None


def _router_contains_path(route, target: str) -> bool:
    """Find a path through FastAPI's eager and lazy included-router wrappers."""
    if getattr(route, "path", "") == target:
        return True
    original = getattr(route, "original_router", None)
    if original is not None:
        return any(_router_contains_path(child, target) for child in original.routes)
    return False


def _patched_testclient_init(self, *args, **kwargs):
    _original_testclient_init(self, *args, **kwargs)
    if "Origin" not in self.headers:
        self.headers["Origin"] = "http://localhost:5173"
    if "Host" not in self.headers:
        self.headers["Host"] = "localhost:8000"
    # Browser mutation tests need the same session-bound proof as the real UI.
    # Bootstrap only loopback clients for the main API app; remote-client and
    # non-API tests must retain their unauthenticated behavior.
    client_addr = kwargs.get("client")
    app_instance = args[0] if args else kwargs.get("app")
    has_session_route = bool(
        app_instance
        and any(
            _router_contains_path(route, "/api/v1/auth/session")
            for route in app_instance.routes
        )
    )
    if has_session_route and client_addr and client_addr[0] in {"127.0.0.1", "::1"}:
        # Endpoint-rate-limit buckets are process-wide policy state. Reset them
        # at the test-client boundary so one test cannot make a later
        # authorization assertion observe a synthetic 429. Resolve the live
        # kernel and clear its bucket in place -- never cache a reference to
        # the bucket dict itself, which would go stale across a kernel reset
        # (see aios.policy.kernel.reset_policy_kernel).
        from aios.policy.kernel import get_policy_kernel

        get_policy_kernel().clear_endpoint_hits()
        # Seed an explicitly authenticated Human Sovereign session without
        # spending the API's endpoint-rate-limit bucket during TestClient setup.
        # Tests that need an anonymous-but-valid session call /auth/session or
        # clear the cookie explicitly; the default fixture must not impersonate
        # operator authority with a bare session id.
        from aios.api.deps import get_identity_service

        global _TEST_OPERATOR_CREDENTIAL
        identity = get_identity_service()
        if not identity.is_enrolled():
            enrollment = identity.enroll_operator(display_name="Test Human Sovereign")
            _TEST_OPERATOR_CREDENTIAL = enrollment.enrollment_credential
        if not _TEST_OPERATOR_CREDENTIAL:
            raise RuntimeError("test operator credential was not initialized")
        authenticated = identity.authenticate_credential(_TEST_OPERATOR_CREDENTIAL)
        # Privileged route fixtures model the real UI flow: credential login
        # establishes identity, then a fresh re-authentication event upgrades
        # the rotated session before any control-plane mutation is exercised.
        authenticated = identity.reauthenticate(
            authenticated.session_cookie, _TEST_OPERATOR_CREDENTIAL
        )
        csrf_token = identity.sessions.ensure_csrf_token(authenticated.session_cookie)
        self.cookies.set("session_id", authenticated.session_cookie)
        self.cookies.set("csrf_token", csrf_token)


TestClient.__init__ = _patched_testclient_init


def _capability_aware_request(self, method, url, **kwargs):
    """Exercise the real two-request YELLOW protocol in legacy API tests.

    Ordinary historical tests predate exact capabilities and issue one request
    to a YELLOW route.  The production boundary now returns an opaque token
    without invoking the handler.  Automatically retry the identical request
    with that server-issued token so those tests continue to assert the route's
    application behavior; new adversarial tests can set
    ``X-AIOS-No-Auto-Capability: 1`` to inspect the challenge itself.
    """
    response = _original_testclient_request(self, method, url, **kwargs)
    if response.status_code != 428:
        return response
    headers = dict(kwargs.get("headers") or {})
    if headers.get("X-AIOS-No-Auto-Capability") == "1":
        return response
    try:
        detail = response.json().get("detail", {})
        token = detail.get("approvalToken")
    except (AttributeError, ValueError):
        token = None
    if not token:
        return response
    headers["X-AIOS-Capability"] = token
    headers.pop("X-AIOS-No-Auto-Capability", None)
    retry_kwargs = dict(kwargs)
    retry_kwargs["headers"] = headers
    return _original_testclient_request(self, method, url, **retry_kwargs)


TestClient.request = _capability_aware_request

if os.name == "nt":
    _original_make_numbered_dir = pytest_pathlib.make_numbered_dir

    def _sandbox_make_numbered_dir(root: Path, prefix: str, mode: int = 0o700) -> Path:
        # Pytest's default 0o700 temp dirs reject creating the per-dir .lock file
        # under this Windows sandbox. Use a writable directory mode instead.
        return _original_make_numbered_dir(root, prefix, mode=0o777)

    pytest_pathlib.make_numbered_dir = _sandbox_make_numbered_dir

# Keep pytest's own numbered tmp root on a writable scratch path. With no
# explicit --basetemp, pytest reads PYTEST_DEBUG_TEMPROOT lazily when tmp_path
# is first used, so setting it here is early enough for the session.
#
# Session/data dir suffixes use only 8 hex chars (not a full 32-char uuid4().hex)
# to leave headroom under Windows' 260-char MAX_PATH: this root gets nested under
# pytest-of-<user>/pytest-N/<test-name>/... plus per-test subdirs (mission/worker/
# git-repo trees), and a git worktree checkout adds its own long prefix on top of
# the repo root. 8 hex chars (~4e9 values) is still effectively collision-free for
# a single machine's concurrent local runs.
_DEFAULT_SCRATCH_ROOT = (
    Path(__file__).resolve().parents[1] / ".aios" / "tmp" / "pytest-root"
)
#: A pytest session started from inside another (a test that runs pytest in a
#: subprocess) inherits PYTEST_DEBUG_TEMPROOT below, so its "own" session root
#: is its parent's. Deleting it at exit deleted the parent's data dir mid-run
#: (2026-10-29: 178 sqlite errors after one such test). Only a root this
#: process created is deleted.
_SESSION_ROOT_IS_OURS = "PYTEST_DEBUG_TEMPROOT" not in os.environ
_PYTEST_SESSION_ROOT = Path(
    os.environ.get(
        "PYTEST_DEBUG_TEMPROOT",
        _DEFAULT_SCRATCH_ROOT / f"pytest-session-{uuid4().hex[:8]}",
    )
)
_PYTEST_SESSION_ROOT.mkdir(parents=True, exist_ok=True)
_PYTEST_USER_ROOT = _PYTEST_SESSION_ROOT / f"pytest-of-{getpass.getuser() or 'unknown'}"
_PYTEST_USER_ROOT.mkdir(parents=True, exist_ok=True)
os.environ["PYTEST_DEBUG_TEMPROOT"] = str(_PYTEST_SESSION_ROOT)

# Set BEFORE importing anything from aios so config picks up the temp location.
# Use the repo's ignored scratch area by default so the suite does not depend on
# the host OS temp directory being writable (sandboxed runs often block it).
_TEST_TMP_ROOT = Path(
    os.environ.get(
        "AIOS_TEST_TMP_ROOT",
        _PYTEST_SESSION_ROOT / "aios-test-data",
    )
)
_TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
_TEST_DATA_DIR_PATH = _TEST_TMP_ROOT / f"aios-test-data-{uuid4().hex[:8]}"
_TEST_DATA_DIR_PATH.mkdir(parents=True, exist_ok=False)
os.environ["AIOS_DATA_DIR"] = str(_TEST_DATA_DIR_PATH)

# The suite measures the shipped defaults, so the operator's own user-wide
# AIOS_ROUTER_CLOUD_TASKS (his cloud-first routing) is not inherited: with it,
# the two tests of the local-only default failed on his laptop and nowhere else
# (2026-11-09). A test that needs cloud tasks sets them itself.
os.environ.pop("AIOS_ROUTER_CLOUD_TASKS", None)


def _session_learning_key() -> None:
    """A throwaway LIVE learning key for this session, pinned in a session file.

    Plan Phase 3c: recall admits only learned rows whose provenance verifies
    under a PINNED live key. The suite gets its own key, so rows it learns
    through the authority are signed and recalled exactly as in production,
    and the operator's key -- in the repository's .env -- is never read: every
    learning variable is set here, and load_dotenv fills only what is absent.
    The names mirror ``aios.memory.provenance`` (nothing from aios may be
    imported yet). Tests of the refusals build their own signers and gates.
    """
    import json as _json

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )

    key = Ed25519PrivateKey.generate()
    os.environ["AIOS_LEARNING_KEY_LIVE"] = key.private_bytes(
        Encoding.Raw, PrivateFormat.Raw, NoEncryption()
    ).hex()
    os.environ["AIOS_LEARNING_KEY_HARNESS"] = ""
    os.environ["AIOS_LEARNING_KEY_SYNTHETIC"] = ""
    pins = _TEST_DATA_DIR_PATH / "learning_public_keys.json"
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    pins.write_text(_json.dumps({"keys": {"live": [public]}}), encoding="utf-8")
    os.environ["AIOS_LEARNING_PUBLIC_KEYS"] = str(pins)


_session_learning_key()

# Point COUNCIL_RUNTIME_DIR at the session root so _safe_resolve's containment
# check (startswith) passes for every test's tmp_path — which is always a child
# of _PYTEST_SESSION_ROOT.  Set as env var (not monkeypatch) so subprocess workers
# spawned by the council runtime inherit it automatically.
os.environ["AIOS_COUNCIL_RUNTIME_DIR"] = str(_PYTEST_SESSION_ROOT)

# Best-effort cleanup at interpreter exit (the OS would reclaim the temp dir
# anyway, but tidy up so repeated local runs don't accumulate scratch dirs).
atexit.register(shutil.rmtree, _TEST_DATA_DIR_PATH, ignore_errors=True)
if _SESSION_ROOT_IS_OURS:
    atexit.register(shutil.rmtree, _PYTEST_SESSION_ROOT, ignore_errors=True)

# The default RollbackEngine leaves training_ground/.git pointing into this
# session's data dir (tests/rollback_pointer_hygiene.py). Heal one an earlier,
# crashed session left dangling; remove this session's own at exit -- only one
# into THIS process's data dir, so a nested session never removes its parent's
# live pointer. atexit runs last-registered first, so this runs before the
# data dir above is deleted.
from tests.rollback_pointer_hygiene import remove_pytest_pointer  # noqa: E402

_TRAINING_GROUND = Path(__file__).resolve().parents[1] / "training_ground"
remove_pytest_pointer(_TRAINING_GROUND, _DEFAULT_SCRATCH_ROOT, only_if_dangling=True)
atexit.register(
    remove_pytest_pointer,
    _TRAINING_GROUND,
    _TEST_DATA_DIR_PATH,
    only_if_dangling=False,
)

# Allow tests to instantiate PromotionAuthority and VerificationAuthority without
# a 32-char production signing key.  In production, this env var is NOT set, so
# the authority classes will refuse an unset or short key (Blocker 13 fix).
os.environ.setdefault("AIOS_TEST_SIGNING_KEYS_ALLOWED", "1")

# GAGOS's self-critic is on by default since 2026-12-07 (step 3 of the
# colony order) and asks a cloud model once a day. No test may: it is off
# here, and its own tests switch it on with a stand-in model
# (tests/test_gagos_self_critic.py).
os.environ["AIOS_GAGOS_SELF_CRITIC"] = "0"

# The bounded-learning-writes cap (plan Phase 6b) is a per-minute burst limit
# on the ONE process-wide memory authority, and the suite drives hundreds of
# turns through that authority in minutes. Pinned out of the way here, so no
# test depends on how fast its neighbours ran; the cap's own tests build their
# own budgets (tests/test_phase6b_write_cap.py).
os.environ["AIOS_LEARNING_WRITE_CAP_PER_MINUTE"] = "1000000"

# GAGOS's agent workers are on by default since 2026-12-07 (step 2 of the
# colony order). In the suite an agent is a stand-in a test provides: no test
# may start a real Claude Code session, so they are off here, and a test of
# them switches them on itself (tests/test_gagos_agent_*.py).
os.environ["AIOS_GAGOS_AGENT_WORKERS"] = "0"

# No test leaves a judge of GAGOS changed for the tests after it
# (tests/judge_guard.py; item 7's red-team, 2026-12-13). Installed here, after
# the environment above and before any test module imports a judge; it imports
# nothing from aios itself.
from tests import judge_guard as _judge_guard  # noqa: E402

_JUDGES = _judge_guard.install()


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    """A test module that changed a judge while it was imported fails, by name."""
    report = yield
    if isinstance(collector, pytest.Module):
        _JUDGES.relied_on_changed(collector.path)
        left = _JUDGES.left_changed()
        if left:
            report.outcome = "failed"
            report.longrepr = _judge_guard.message(collector.path, left)
    return report


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """Once a test module's last test is torn down (its fixtures, a
    ``monkeypatch`` among them, undone), every judge holds what it held."""
    result = yield
    if nextitem is None or nextitem.path != item.path:
        _JUDGES.relied_on_changed(item.path)
        left = _JUDGES.left_changed()
        if left:
            raise AssertionError(_judge_guard.message(item.path, left))
    return result


def pytest_terminal_summary(terminalreporter):
    """What the judges rely on that a test module left changed: reported, not
    yet failed, until today's leaks are fixed (tests/judge_guard.py)."""
    if _JUDGES.reports:
        terminalreporter.section("what the judges of GAGOS rely on, left changed")
        for line in _JUDGES.reports:
            terminalreporter.write_line(line)


@pytest.fixture(autouse=True)
def _reset_constitution_singletons():
    """Drop the process-wide constitution/kernel singletons around every test.

    `AIOS_DATA_DIR` above is session-scoped, so without this the FIRST test to
    touch `get_policy_kernel()` pins `_KERNEL.constitution_authority` to
    whatever authority existed at that moment, for the rest of the pytest run.
    A later test's `app.dependency_overrides[get_constitution_authority]` only
    reaches FastAPI's own DI graph -- it never reaches that cached kernel, so
    an assertion about the kernel's constitution could pass by reading another
    test's accumulated chain rather than the activation under test.

    That failure mode is silent and order-dependent: the test still goes
    green, for the wrong reason. Resetting makes each test start from a clean
    constitutional world.

    `aios.policy.kernel._KERNEL` is deliberately NOT reset here. Doing so
    measured ~20% slower across the suite (test_api.py alone went 1m57 ->
    2m20) because every kernel rebuild re-opens the rate-limiter and autonomy
    databases and re-runs migrations. A test that overrides the constitution
    authority AND asserts on what the kernel serves must call
    `aios.policy.kernel.reset_policy_kernel()` itself.
    """
    from aios.application.governance import constitution_authority as _ca

    def _reset() -> None:
        _ca.reset_constitution_authority()
        import aios.api.deps as _deps

        _deps._CAPABILITIES.constitution_authority = None

    _reset()
    yield
    _reset()


#: The answer a test gets when it reaches for the laptop's own local model.
NO_LIVE_MODEL = (
    "tests may not reach the local model (opt in: AIOS_OLLAMA_INTEGRATION=1, "
    "or an e2e_live test with AIOS_E2E_LIVE=1)"
)


def _opted_in(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def live_model_allowed(node) -> bool:
    """Whether the test *node* may reach a real local model: the run opted in
    to the live local suites (``AIOS_OLLAMA_INTEGRATION=1``: CI's
    local-clerk-live job, organs 35 and 37's integration proof, and the same
    files run by hand), or the test is a live end-to-end one (``e2e_live``)
    and ``AIOS_E2E_LIVE=1`` opts in."""
    if _opted_in("AIOS_OLLAMA_INTEGRATION"):
        return True
    return bool(node.get_closest_marker("e2e_live")) and _opted_in("AIOS_E2E_LIVE")


@pytest.fixture(autouse=True)
def _no_live_local_model(request, monkeypatch):
    """No test reaches a real local model unless the run opts in
    (:func:`live_model_allowed`): every other test finds the Ollama port
    closed, as the full suite's CI job does (it runs no Ollama).

    2026-12-13: the first API test's ``TestClient`` enrols a test operator into
    the session's data folder, and from then on every council deliberation in
    the run builds a real Ollama client (``build_council_llm_client`` needs an
    enrolled operator, nothing else). In CI the call fails and the council
    falls back to its deterministic plan. On the operator's laptop, Ollama
    answers: ``tests/test_gagos_mission_approval.py`` asked it five times per
    run, 2.5 to 9 seconds each, and each run loaded qwen2.5:3b (the configured
    default where no ``.env`` is read) onto the GPU beside the 9B his GAGOS
    hour runs, at 14:03 and 14:11 UTC. Run in his checkout, whose ``.env``
    config reads, it would have asked his 9B. The port is closed at the
    socket, so no setting a test pins (``OLLAMA_HOST`` and its default)
    changes."""
    import socket
    from urllib.parse import urlsplit

    if live_model_allowed(request.node):
        yield
        return
    from aios import config

    ports = {11434}
    try:
        ports.add(urlsplit(config.OLLAMA_HOST).port or 11434)
    except ValueError:
        pass
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def _closed(address) -> bool:
        try:
            return isinstance(address, tuple) and int(address[1]) in ports
        except (TypeError, ValueError, IndexError):
            return False

    def connect(self, address):
        if _closed(address):
            raise ConnectionRefusedError(NO_LIVE_MODEL)
        return real_connect(self, address)

    def connect_ex(self, address):
        if _closed(address):
            return 111  # ECONNREFUSED
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    yield
