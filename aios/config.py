from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Final, Optional

from dotenv import load_dotenv

# Guardrail constants are DEFINED in the frozen core and re-exported here
# (inventory item 5). `limits` imports nothing from this module, so there is no
# cycle -- see its docstring for why its env helpers are local.
from aios.security import limits as _limits

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent


def _worker_sandbox_active() -> bool:
    """True inside a Council Runtime worker subprocess.

    ``ControlledSubprocessBackend`` scrubs every secret from the worker's
    environment and sets ``AIOS_WORKER_SANDBOX=1``. Re-reading ``.env`` here
    would re-inject the very secrets the spawner stripped, so dotenv loading is
    suppressed when this flag is present.
    """
    return os.getenv("AIOS_WORKER_SANDBOX", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


if not _worker_sandbox_active():
    load_dotenv(PROJECT_ROOT / ".env")

_LOGGER: Final[logging.Logger] = logging.getLogger(__name__)

_BOOL_TRUE: Final[frozenset[str]] = frozenset({"1", "true", "yes", "on"})
_BOOL_FALSE: Final[frozenset[str]] = frozenset({"0", "false", "no", "off"})


def _warn_unparseable(name: str, raw: str, default: object) -> None:
    _LOGGER.warning(
        "Unparseable AIOS env var; using default",
        extra={"var": name, "value": raw, "default": default},
    )


#: The profile GAGOS runs as when ``AIOS_PROFILE`` is unset: development and
#: test runs. The operator's daily backend says ``production`` itself
#: (tools/daily_backend.py, the operator's decision of 2026-11-09). Until then
#: the private executor service defaulted to production and every other reader
#: to development, so one process held two profiles.
DEFAULT_PROFILE = "development"


def profile() -> str:
    """The profile GAGOS runs as, read when asked (a test may set it)."""
    return os.environ.get("AIOS_PROFILE", DEFAULT_PROFILE).strip().lower()


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        _warn_unparseable(name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError:
        _warn_unparseable(name, raw, default)
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    norm = raw.strip().lower()
    if norm in _BOOL_TRUE:
        return True
    if norm in _BOOL_FALSE:
        return False
    _warn_unparseable(name, raw, default)
    return default


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    return Path(raw).expanduser().resolve()


def _env_scope_roots(name: str, default: tuple[Path, ...]) -> tuple[Path, ...]:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    return tuple(
        Path(part).expanduser().resolve() for part in raw.split(os.pathsep) if part
    )


DATA_DIR: Final[Path] = _env_path("AIOS_DATA_DIR", PROJECT_ROOT / "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)

# The project maintenance repairs are staged from, verified in and promoted
# into. Default: this checkout -- but its own DATA_DIR (where staging lives)
# is inside it, so staging it is refused (staged.py); point this at a clean
# git worktree of the project. Setting it enrols that path for promotion: the
# operator's act, by configuration.
MAINTENANCE_PROJECT_ROOT: Final[Path] = _env_path(
    "AIOS_MAINTENANCE_PROJECT_ROOT", PROJECT_ROOT
)
# The post-promotion smoke runs the tests that exercise a repaired file (88
# test files import aios/api/main.py); one deadline bounds all of its steps.
MAINTENANCE_SMOKE_TIMEOUT_S: Final[float] = _env_float(
    "AIOS_MAINTENANCE_SMOKE_TIMEOUT_S", 1800.0
)

MEMORY_DB_PATH: Final[Path] = DATA_DIR / "aios_memory.db"
OPERATIONAL_STATE_DB_PATH: Final[Path] = DATA_DIR / "aios_operational_state.db"
APPROVAL_DB_PATH: Final[Path] = DATA_DIR / "aios_approvals.db"
SESSION_DB_PATH: Final[Path] = DATA_DIR / "aios_sessions.db"
IDENTITY_DB_PATH: Final[Path] = DATA_DIR / "aios_identity.db"
CAPABILITY_DB_PATH: Final[Path] = DATA_DIR / "aios_capabilities.db"
AUDIT_DB_PATH: Final[Path] = DATA_DIR / "aios_audit.db"
LOCAL_WORKFORCE_PROVENANCE_DB_PATH: Final[Path] = (
    DATA_DIR / "aios_local_workforce_provenance.db"
)
GOVERNANCE_AMENDMENT_DB_PATH: Final[Path] = DATA_DIR / "aios_governance_amendments.db"
PROJECT_PASSPORT_DB_PATH: Final[Path] = DATA_DIR / "aios_project_passports.db"
DELIBERATION_DB_PATH: Final[Path] = DATA_DIR / "aios_deliberations.db"
API_TOKEN_ROTATION_DB_PATH: Final[Path] = DATA_DIR / "aios_api_token_rotation.db"
MISSION_TRANSITION_JOURNAL_DB_PATH: Final[Path] = (
    DATA_DIR / "aios_mission_transition_journal.db"
)
HUMAN_STATE_HYPOTHESIS_DB_PATH: Final[Path] = (
    DATA_DIR / "aios_human_state_hypotheses.db"
)
CORRECTION_RECORD_DB_PATH: Final[Path] = DATA_DIR / "aios_correction_records.db"
OPERATOR_PREFERENCE_DB_PATH: Final[Path] = DATA_DIR / "aios_operator_preferences.db"
PRIVACY_AUDIT_DB_PATH: Final[Path] = DATA_DIR / "aios_privacy_audits.db"
REPRESENTATIVE_CONTEXT_DB_PATH: Final[Path] = (
    DATA_DIR / "aios_representative_contexts.db"
)
CONSTITUTION_SNAPSHOT_DB_PATH: Final[Path] = DATA_DIR / "aios_constitution_snapshots.db"
BACKUP_DIR: Final[Path] = DATA_DIR / "backups"
FAISS_INDEX_PATH: Final[Path] = DATA_DIR / "vector_index.faiss"
ROLLBACK_DIR: Final[Path] = _env_path("AIOS_ROLLBACK_DIR", DATA_DIR / "rollback")
COUNCIL_RUNTIME_DIR: Final[Path] = _env_path(
    "AIOS_COUNCIL_RUNTIME_DIR", DATA_DIR / "council_runtime"
)
COUNCIL_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
# Phase 3A durable Council deliberation store (queen verdicts + events).
COUNCIL_STATE_DB: Final[Path] = COUNCIL_RUNTIME_DIR / "council_state.db"
# Slice 7 — authoritative mission state database (JSON ledgers/reports become exports only).
MISSION_STATE_DB: Final[Path] = DATA_DIR / "aios_missions.db"
MISSION_EXPORT_DIR: Final[Path] = _env_path(
    "AIOS_MISSION_EXPORT_DIR", COUNCIL_RUNTIME_DIR / "mission_exports"
)
MISSION_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
# Phase 3 "thinking Queens": LLM/memory-backed Queen reasoning. Gracefully
# degrades to deterministic when no LLM client is injected (the Queens check
# both this flag AND whether self._llm is not None before reasoning).
COUNCIL_REASONING: Final[bool] = _env_bool("AIOS_COUNCIL_REASONING", True)
# Phase: the Critique Queen — a deterministic second-order check that a PASSING
# verification was actually SUFFICIENT (strong + exercised the change). Off by
# default (opt-in); strengthen-only — it can only add caution, never relax a block.
COUNCIL_CRITIQUE: Final[bool] = _env_bool("AIOS_COUNCIL_CRITIQUE", False)
# Phase: the Reasoning King — an opt-in LLM that reasons over the Queens' verdicts to
# enrich the recommendation + rationale. Off by default; STRENGTHEN-ONLY (clamped so
# it can add caution but never override a block or approve below floor; see
# aios.council.king_reasoning). Requires an injected LLM `complete` callable.
COUNCIL_KING_REASONING: Final[bool] = _env_bool("AIOS_COUNCIL_KING_REASONING", False)
# Minimum verification strength eligible to calibrate the future (skills/patterns/
# confidence). STRONG = only behavior-asserting test suites; a weak green can't imprint.
VERIFICATION_PROMOTION_FLOOR: Final[str] = _env_str(
    "AIOS_VERIFICATION_PROMOTION_FLOOR", "STRONG"
)
# The floor for LEARNING specifically (which skills may promote), kept separate
# from the floor above, which also gates AUTHORITY — whether a YELLOW action
# class graduates to running unattended. Those are different questions and were
# sharing one answer.
#
# STRONG is only reachable from a recognized test runner, so with one floor a
# type-check, build, or lint skill could succeed forever and never promote: its
# evidence CEILING sat below the bar. Nothing reported that; the counters simply
# never moved. MEDIUM is reachable only from a recognized checker at the program
# position, so admitting it widens what the system can learn from without
# admitting anything unverified.
#
# Clamped so it can never fall below MEDIUM: WEAK means "exit 0, asserted
# nothing", and no configuration may make that teach the system anything.
LEARNING_PROMOTION_FLOOR: Final[str] = _env_str(
    "AIOS_LEARNING_PROMOTION_FLOOR", "MEDIUM"
)
# Phase 3 "real worker": opt-in LLM-driven worker that generates+applies the edit
# and self-corrects. Off by default → the deterministic heartbeat worker (CI-safe).
WORKER_REASONING: Final[bool] = _env_bool("AIOS_WORKER_REASONING", False)
# Max self-correction retries after a failed verification (<= WORKER_MAX_REPAIRS+1 attempts).
WORKER_MAX_REPAIRS: Final[int] = _env_int("AIOS_WORKER_MAX_REPAIRS", 2)
# Max bytes of LLM-proposed content the worker will write per edit (DoS guard).
WORKER_MAX_FILE_BYTES: Final[int] = _env_int("AIOS_WORKER_MAX_FILE_BYTES", 1_000_000)
# Max reason -> act steps in one agent turn before the loop stops for safety.
#
# Was a hardcoded 5, which could not accommodate the recovery path the system
# itself offers. The measured dominant failure in the golden cohort was
# edit_file BLOCKED on 'old_string not found' (7 of 10 unverified steps); the
# error names overwrite_file as the way forward, and taking it costs:
#
#   read_file 1, edit_file 2 (fails), overwrite_file 3, verify 4 (may fail),
#   fix 5, verify 6
#
# So the budget ran out exactly where the guidance began. 16 allows roughly two
# independent recovery cycles plus the initial multi-file creates. The downside
# stays bounded by the loop detector (which stops repetition since last
# progress) and by the turn timeout, not by this number.
AGENT_MAX_ITERS: Final[int] = _env_int("AIOS_AGENT_MAX_ITERS", 16)
# Mission origination over HTTP (chat -> council). When enabled, the
# /api/v1/council/originate endpoint accepts mission requests from the chat UI.
COUNCIL_ORIGINATION: Final[bool] = _env_bool("AIOS_COUNCIL_ORIGINATION", True)
# Sandboxed root that chat-originated missions must edit inside (scope is confined here).
COUNCIL_WORKSPACE_ROOT: Final[Path] = _env_path(
    "AIOS_COUNCIL_WORKSPACE_ROOT", DATA_DIR / "council_workspace"
)
COUNCIL_WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
# Global cap on concurrent worker subprocesses (fail-closed DoS guard, in-process).
COUNCIL_MAX_CONCURRENT_WORKERS: Final[int] = _env_int(
    "AIOS_COUNCIL_MAX_CONCURRENT_WORKERS", 4
)

EMBEDDING_MODEL: Final[str] = _env_str("AIOS_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
EMBEDDING_DIM: Final[int] = _env_int("AIOS_EMBEDDING_DIM", 384)

RETRIEVAL_ALPHA_BM25: Final[float] = _env_float("AIOS_ALPHA_BM25", 0.25)
RETRIEVAL_BETA_FAISS: Final[float] = _env_float("AIOS_BETA_FAISS", 0.45)
RETRIEVAL_GAMMA_RECENCY: Final[float] = _env_float("AIOS_GAMMA_RECENCY", 0.30)
RETRIEVAL_LAMBDA_DECAY_PER_HOUR: Final[float] = _env_float("AIOS_LAMBDA_DECAY", 0.05)

MEMORY_COMPACT_UNVERIFIED_CHAT_DAYS: Final[float] = _env_float(
    "AIOS_MEMORY_COMPACT_UNVERIFIED_CHAT_DAYS", 7.0
)
MEMORY_COMPACT_EPISODIC_DAYS: Final[float] = _env_float(
    "AIOS_MEMORY_COMPACT_EPISODIC_DAYS", 30.0
)
MEMORY_COMPACT_SEMANTIC_MAX_PER_TYPE: Final[int] = _env_int(
    "AIOS_MEMORY_COMPACT_SEMANTIC_MAX_PER_TYPE", 5_000
)
#: Plan Phase 6f: a pending lesson is recalled only into its own task and
#: promoted only by that task's success; one still pending after this many days
#: will never be either, and the operator's compaction forgets it.
MEMORY_COMPACT_PENDING_LESSON_DAYS: Final[float] = _env_float(
    "AIOS_MEMORY_COMPACT_PENDING_LESSON_DAYS", 30.0
)
MEMORY_COMPACT_WORKING_IDLE_MINUTES: Final[int] = _env_int(
    "AIOS_MEMORY_COMPACT_WORKING_IDLE_MINUTES", 60
)

SKILL_LAMBDA_DECAY_PER_HOUR: Final[float] = _env_float("AIOS_SKILL_LAMBDA_DECAY", 0.005)
SKILL_CONFIDENCE_BONUS_MAX: Final[float] = _env_float("AIOS_SKILL_BONUS_MAX", 0.2)
SKILL_REUSE_BOOST_MAX: Final[float] = _env_float("AIOS_SKILL_REUSE_BOOST_MAX", 0.15)
SKILL_REUSE_PENALTY_MAX: Final[float] = _env_float("AIOS_SKILL_REUSE_PENALTY_MAX", 0.60)
SKILL_REUSE_SUCCESS_K: Final[float] = _env_float("AIOS_SKILL_REUSE_SUCCESS_K", 3.0)
SKILL_REUSE_FAILURE_K: Final[float] = _env_float("AIOS_SKILL_REUSE_FAILURE_K", 1.5)
SKILL_REUSE_FACTOR_FLOOR: Final[float] = _env_float("AIOS_SKILL_REUSE_FLOOR", 0.25)
SKILL_REUSE_DEMOTE_NET_FAILURES: Final[int] = _env_int("AIOS_SKILL_REUSE_DEMOTE_NET", 3)
#: Bounded learning writes (plan Phase 6b, threat T10): at most this many
#: writes per learning table (lessons, skills, semantic memory, facts) in any
#: rolling minute, process-wide. A real turn writes a handful; a runaway loop
#: writes hundreds a second. See ``aios/application/memory/write_budget.py``.
LEARNING_WRITE_CAP_PER_MINUTE: Final[int] = _env_int(
    "AIOS_LEARNING_WRITE_CAP_PER_MINUTE", 60
)
#: Plan Phase 6d (threat T13): the negative-transfer quarantine. A learned
#: skill or lesson whose outcomes, when it is recalled, fall below its own
#: baseline is auto-suspended only after this many outcomes AND an exact
#: one-sided binomial test at this level; below the count it is flagged for
#: human review instead, so the rule neither never fires nor fires on noise.
#: See ``aios/application/learning/negative_transfer.py``.
NTQ_MIN_OBSERVATIONS: Final[int] = _env_int("AIOS_NTQ_MIN_OBSERVATIONS", 10)
NTQ_ALPHA: Final[float] = _env_float("AIOS_NTQ_ALPHA", 0.05)

#: There is no ``AIOS_SKILL_STORE_MODE`` any more. Since Phase 2 slice 2.4c-B
#: the institutional skill library is the only skill store
#: (docs/learning/PHASE2_DESIGN.md), and a ``.env`` line setting it is inert.

#: OFF by default, by operator decision 2026-08-17.
#:
#: Invariant II is "intelligence never grants itself authority", and earned
#: autonomy is precisely the system authorising its own write with no human in
#: the loop. A default of True inverted the one law this project exists to
#: demonstrate.
#:
#: The disagreement was not a typo -- it was a real split. This default said
#: True and `tests/adversarial/test_autonomy_safety.py` asserted True as
#: deliberate ("wonder phase active"), while `aios/core/autonomy.py`, AGENTS.md
#: and the cortex-core-fusion ADR all said OFF. Three documents against the code
#: and one test, on the most safety-critical default in the system.
#:
#: Resolved toward the invariant. The feature is UNCHANGED and still requires its
#: full evidence floor; only who must ask for it moved. Opting in is a deliberate
#: operator act: AIOS_EARNED_AUTONOMY=1.
#: DEFINED IN aios/security/limits.py, re-exported here (inventory item 5).
#: These are guardrail constants -- how far the system may reach and how much it
#: may do unattended -- so their definition belongs inside the frozen core, where
#: check_frozen_core.py guards it at the merge boundary and ConstitutionEnforcer
#: guards it at runtime. Re-exported so every existing `config.X` caller is
#: unchanged.
EARNED_AUTONOMY_ENABLED: Final[bool] = _limits.EARNED_AUTONOMY_ENABLED
EARNED_AUTONOMY_MIN_SUCCESSES: Final[int] = _limits.EARNED_AUTONOMY_MIN_SUCCESSES

# Learning loop stage 2: may a compiled playbook re-perform a write a human
# already approved, byte-for-byte, at the same path?
#
# A SEPARATE flag from EARNED_AUTONOMY_ENABLED on purpose. That one governs the
# glob-scoped, content-blind write grant in `tool_agent` -- once `src/*.py` is
# earned, any content to any .py under src/ runs unattended. This one governs a
# single exact decision a human already made. They are different claims with
# different blast radii, and an operator must be able to disable either without
# the other.
#
# Read from the environment here rather than from `aios.security.limits`
# because every .py in that package is hashed byte-for-byte by
# `compute_spine_hash`; adding a flag there would move the spine hash, which is
# operator-attested (SS VIII).
#
# Default OFF. A write path that turns itself on is not what was decided.
REPLAY_APPROVED_WRITES_ENABLED: Final[bool] = _env_bool(
    "AIOS_REPLAY_APPROVED_WRITES", False
)

# Replayed COMMANDS (plan Phase 5; aios/core/replay_commands.py): a compiled
# reflex may run a YELLOW command unattended only if the same principal approved
# exactly that command, in this workspace, through a capability token. Default
# OFF for the same reason as writes: a path that runs commands with no human is
# the operator's to turn on (AIOS_REPLAY_APPROVED_COMMANDS=1).
REPLAY_APPROVED_COMMANDS_ENABLED: Final[bool] = _env_bool(
    "AIOS_REPLAY_APPROVED_COMMANDS", False
)

# Mandatory plan stage (Product-Phase-1 close-out): run the deterministic
# Planner unconditionally on every non-reflex /api/generate turn and surface
# the confidence-partitioned plan as a `plan` SSE event + advisory context.
# Default flipped ON 2026-07-07: the gate the v1.0 plan committed to is met —
# the learning-loop prover scores a true 19/19 WITH the stage enabled
# (AIOS_PLAN_STAGE=1, 211s, `plan` SSE confirmed live). Set AIOS_PLAN_STAGE=0
# to opt back out. The stage is advisory (fail-open); its cost is one planner
# LLM call + latency per non-reflex turn.
PLAN_STAGE_ENABLED: Final[bool] = _env_bool("AIOS_PLAN_STAGE", True)

# What the operator approved about themselves goes in front of every prompt they
# may see it in (aios/application/memory/about_operator.py). 0 leaves it out at once.
OPERATOR_MEMORY_ENABLED: Final[bool] = _env_bool("AIOS_OPERATOR_MEMORY", True)

# Narrative self: inject a grounded, verified-only autobiographical self-model
# into the agent's recalled context. Local SQLite reads only — no model calls.
# Default on per the operator's 2026-07-02 four-layer directive (narrative
# 100% before the wonder phase); AIOS_NARRATIVE_SELF=false switches it off.
NARRATIVE_SELF_ENABLED: Final[bool] = _env_bool("AIOS_NARRATIVE_SELF", True)

SWARM_MAX_WORKERS: Final[int] = _env_int("AIOS_SWARM_MAX_WORKERS", 4)
SWARM_WORKER_CONCURRENCY: Final[int] = _env_int("AIOS_SWARM_WORKER_CONCURRENCY", 1)
#: Worker legs side by side when the turn's brain is a cloud or plan one
#: (2026-11-09, the operator: "multiple workers working"). A local brain
#: keeps SWARM_WORKER_CONCURRENCY: on one laptop, parallel local legs
#: contend for the same memory and model.
SWARM_CLOUD_CONCURRENCY: Final[int] = _env_int("AIOS_SWARM_CLOUD_CONCURRENCY", 3)
SWARM_REDUNDANCY: Final[int] = _env_int("AIOS_SWARM_REDUNDANCY", 1)
# AIOS_SWARM_CLOUD_BURST is retired (2026-11-10). It was a second egress path
# beside the router's (on by default until 2026-08-04, then off; since
# 2026-11-09 needed beside the egress law). The swarm's cloud burst now follows
# the one law alone: the active runtime profile's ``swarm_cloud_burst`` and
# the egress law for the leg's task (aios/application/turns/generate_pipeline.py
# ``profile_allows_cloud_burst``). Setting the variable does nothing; config
# says so once, below.
if os.getenv("AIOS_SWARM_CLOUD_BURST") not in (None, ""):
    logging.getLogger(__name__).warning(
        "AIOS_SWARM_CLOUD_BURST is retired (2026-11-10) and ignored: the swarm's "
        "cloud burst follows the active runtime profile (swarm_cloud_burst) and "
        "the egress law"
    )
SWARM_WORKER_BACKEND: Final[str] = _env_str("AIOS_SWARM_WORKER_BACKEND", "auto")
SWARM_PHEROMONE_FIDELITY: Final[str] = _env_str("AIOS_SWARM_PHEROMONE_FIDELITY", "fast")
SWARM_CONFLICT_STRATEGY: Final[str] = _env_str("AIOS_SWARM_CONFLICT_STRATEGY", "merge")
SWARM_CONFLICT_TIMEOUT_S: Final[int] = _env_int("AIOS_SWARM_CONFLICT_TIMEOUT_S", 30)
SWARM_SCOUT_TEMPERATURE: Final[str] = _env_str(
    "AIOS_SWARM_SCOUT_TEMPERATURE", "adaptive:1.0:0.01:0.95"
)
SWARM_SCOUT_EXPLORATION_BONUS: Final[float] = _env_float(
    "AIOS_SWARM_SCOUT_EXPLORATION_BONUS", 1.414
)
SWARM_ADAPTIVE_SIZING: Final[bool] = _env_bool("AIOS_SWARM_ADAPTIVE_SIZING", True)
SWARM_MIN_WORKERS: Final[int] = _env_int("AIOS_SWARM_MIN_WORKERS", 1)
SWARM_MEMORY_PER_WORKER_MB: Final[int] = _env_int(
    "AIOS_SWARM_MEMORY_PER_WORKER_MB", 256
)
RESOURCE_MODE: Final[str] = _env_str("AIOS_RESOURCE_MODE", "normal").strip().lower()

CONFIDENCE_THRESHOLD: Final[float] = _env_float("AIOS_CONFIDENCE_THRESHOLD", 0.72)
#: Guardrail — defined in aios/security/limits.py (see item 5 note above).
MAX_RED_ACTIONS_PER_SESSION: Final[int] = _limits.MAX_RED_ACTIONS_PER_SESSION
YELLOW_APPROVAL_TIMEOUT_MS: Final[int] = _env_int("AIOS_YELLOW_TIMEOUT_MS", 60_000)
RED_APPROVAL_TIMEOUT_MS: Final[int] = _env_int("AIOS_RED_TIMEOUT_MS", 30_000)

#: Guardrail — defined in aios/security/limits.py. Re-anchoring the audit chain
#: is how a rewritten history is made to verify, so the value lives behind the
#: freeze.
AUDIT_GENESIS_HASH: Final[str] = _limits.AUDIT_GENESIS_HASH

INJECTION_VECTOR_SHIELD: Final[bool] = _env_bool("AIOS_INJECTION_VECTOR_SHIELD", False)
INJECTION_VECTOR_THRESHOLD: Final[float] = _env_float(
    "AIOS_INJECTION_VECTOR_THRESHOLD", 0.6
)

#: Guardrail — defined in aios/security/limits.py. Widening where the system may
#: act at all is the single most consequential change in the product, so an agent
#: must not be able to do it without §VIII.
SCOPE_ROOTS: Final[tuple[Path, ...]] = _limits.SCOPE_ROOTS
#: The directory a forge turn is confined to when its request names none
#: (aios/application/turns/task_scope.py). Empty: turns are not bound. It can
#: only narrow: the frozen scope lock honours a bound root only inside
#: SCOPE_ROOTS, and a value it would not honour is refused, never ignored.
TASK_SCOPE: Final[str] = _env_str("AIOS_TASK_SCOPE", "")

VERIFY_RUNNER: Final[str] = _env_str("AIOS_VERIFY_RUNNER", "python -m pytest")
# Phase 2 (execution boundary): the container is the supported default for running
# arbitrary approved code. Host mode is a loud, explicit opt-out ("development
# only") — it runs approved commands as the backend OS user, NOT an isolation
# boundary. See aios/core/executor.py and the Phase 2 spec.
APPROVED_EXECUTION_BACKEND: Final[str] = (
    _env_str("AIOS_APPROVED_EXECUTION_BACKEND", "container").strip().lower()
)
CONTAINER_RUNTIME: Final[str] = _env_str("AIOS_CONTAINER_RUNTIME", "docker")
#: Image for the DISPOSABLE workload container that verification jobs run in.
#:
#: Defaulted to `aios-executor:local` until 2026-08-11, which meant every
#: verification job ran inside the privileged image that owns the Docker
#: socket. That image is deliberately minimal and has no test runner, so the
#: container whose job is running tests could not run them -- organ 44's first
#: working golden cohort failed 4 of 5 missions on `pip install pytest` being
#: refused by the approval allowlist.
#:
#: Pointing this at its own image keeps test tooling in the thing that gets
#: destroyed after each job, instead of widening the dependency surface of the
#: process that can create containers. Build it with
#: `docker compose build worker`.
CONTAINER_IMAGE: Final[str] = _env_str("AIOS_CONTAINER_IMAGE", "aios-worker:local")
CONTAINER_MEMORY_MB: Final[int] = _env_int("AIOS_CONTAINER_MEMORY_MB", 1024)
CONTAINER_CPUS: Final[float] = _env_float("AIOS_CONTAINER_CPUS", 1.0)
CONTAINER_PIDS_LIMIT: Final[int] = _env_int("AIOS_CONTAINER_PIDS_LIMIT", 128)
#: Largest single file a sandboxed command may create, in MiB (RLIMIT_FSIZE).
#:
#: THE ONE UNBOUNDED RESOURCE. Memory, CPU and PIDs were all capped; bytes
#: written were not -- and the scope roots are bind-mounted READ-WRITE from the
#: host, so the container's writable surface is the operator's disk. A command
#: that fills it takes the machine down without ever escaping containment, and
#: M12 hands this sandbox commands a model invented seconds earlier.
#:
#: 512 MiB is far above any verification run (the largest legitimate artefact a
#: mission produces is a test log) and far below "fills a laptop".
CONTAINER_FSIZE_MB: Final[int] = _env_int("AIOS_CONTAINER_FSIZE_MB", 512)
#: How long one sandboxed command may run before it is killed. The default is
#: the budget the executor always had. A deployment that verifies a real
#: repository's tests raises it: this repository's test files that load the API
#: app take 33-41 s in the 1-CPU sandbox (measured 2026-10-28), so at 30 s every
#: one of them was killed and reported TIMEOUT (docs/operations/WORK_SCOPE.md).
#: Bounded both ways, so a misconfiguration can neither make every command time
#: out nor let one run unbounded.
EXECUTOR_TIMEOUT_S_DEFAULT: Final[int] = 30
EXECUTOR_TIMEOUT_S_MIN: Final[int] = 5
EXECUTOR_TIMEOUT_S_MAX: Final[int] = 600
EXECUTOR_TIMEOUT_S: Final[int] = min(
    max(
        _env_int("AIOS_EXECUTOR_TIMEOUT_S", EXECUTOR_TIMEOUT_S_DEFAULT),
        EXECUTOR_TIMEOUT_S_MIN,
    ),
    EXECUTOR_TIMEOUT_S_MAX,
)
MAX_COMMAND_CHARS: Final[int] = _env_int("AIOS_MAX_COMMAND_CHARS", 8192)
MAX_COMMAND_OUTPUT_BYTES: Final[int] = _env_int(
    "AIOS_MAX_COMMAND_OUTPUT_BYTES", 1_048_576
)
EXECUTOR_URL: Final[str] = _env_str(
    "AIOS_EXECUTOR_URL", "http://127.0.0.1:8081"
).rstrip("/")
EXECUTOR_TOKEN: Final[str] = os.getenv("AIOS_EXECUTOR_TOKEN", "")
EXECUTOR_HTTP_TIMEOUT_S: Final[float] = _env_float("AIOS_EXECUTOR_HTTP_TIMEOUT_S", 30.0)
EXECUTOR_WORKSPACE_ROOT: Final[Path] = _env_path(
    "AIOS_EXECUTOR_WORKSPACE_ROOT", DATA_DIR / "executor-workspaces"
)
EXECUTOR_REMOTE_WORKSPACE_ROOT: Final[str] = _env_str(
    "AIOS_EXECUTOR_REMOTE_WORKSPACE_ROOT", "/workspace/jobs"
)

OLLAMA_HOST: Final[str] = _env_str("OLLAMA_HOST", "http://127.0.0.1:11434")
# Docker Compose supplies its host-gateway mapping. Native deployments use loopback.
LOCAL_WORK_DOCKER_HOST_GATEWAY: Final[bool] = _env_bool(
    "AIOS_LOCAL_WORK_DOCKER_HOST_GATEWAY", False
)
# The LOCAL CLERK model, not the cloud brain. It serves the default-on aliveness
# organs -- CRAG, reflection, narrative self-model, facts extraction -- which
# summarise and classify. They do not write code and they do not call tools.
#
# Was llama3.1:8b, which is 5.6GB resident and is pulled ONCE PER TURN even when
# every agent turn is cloud-routed (verified 2026-08-18: routing was correct
# throughout, Vertex calls only, while llama-server loaded alongside the backend
# regardless). On a 16GB host that reaches 96% memory within a minute and killed
# two consecutive 30-minute endurance runs -- reported by the harness as
# ConnectionResetError, which is indistinguishable from a killed backend and
# sent the first diagnosis down the wrong path entirely.
#
# qwen2.5:3b is 2.2GB resident. The endurance run that finally completed used it:
# 37 turns over 30.7 minutes, backend memory 556.5MB -> 563.8MB (growth 7.3MB),
# latency stable. Right-sized for clerk work and leaves the host ~4.6GB of head.
#
# Raise it deliberately if the clerk needs more (phi4-mini:3.8b and
# granite4.1:3b are the same weight class; qwen2.5-coder:7b is better at code and
# reintroduces the memory problem). The cloud brain is chosen per request and is
# unaffected by this.
LLM_MODEL: Final[str] = _env_str("AIOS_LLM_MODEL", "qwen2.5:3b")
LLM_REQUEST_TIMEOUT_S: Final[int] = _env_int("AIOS_LLM_TIMEOUT_S", 120)
LLM_TEMPERATURE: Final[float] = _env_float("AIOS_LLM_TEMPERATURE", 0.1)
LLM_NUM_CTX: Final[int] = _env_int("AIOS_LLM_NUM_CTX", 4096)


def _env_gpu_layers(name: str) -> dict[str, int]:
    """``"model=layers[,model=layers]"`` -> ``{model: layers}``; a malformed
    entry is warned about and skipped, never guessed."""
    raw = os.getenv(name) or ""
    out: dict[str, int] = {}
    for entry in (e.strip() for e in raw.split(",")):
        if not entry:
            continue
        model, _, layers = entry.rpartition("=")
        try:
            count = int(layers)
        except ValueError:
            count = -1
        if not model.strip() or count < 0:
            _warn_unparseable(name, entry, "skipped")
            continue
        out[model.strip()] = count
    return out


#: GPU layers per local model, sent with every call to that model (2026-12-13,
#: measured on the operator's RTX 3050 Laptop, 4 GB): left to itself Ollama put
#: 3 of qwen3.5:9b's 33 layers on the GPU and 4.4 GB of it in pinned RAM; with
#: 18 it answered at 10.1 tokens/s instead of 6.3 and held 2.7 GB of RAM; past
#: 20 the driver spills into shared memory and it fell to 4-6. A model not named
#: gets Ollama's own choice. Every caller of a model sends the same value, or
#: Ollama reloads it on each change of caller.
OLLAMA_NUM_GPU: Final[dict[str, int]] = _env_gpu_layers("AIOS_OLLAMA_NUM_GPU")
#: Whether a thinking model (qwen3.5) thinks before it answers, for every
#: OllamaClient not told otherwise (2026-12-13). Unset, nothing is sent: each
#: model's own default, as before. Left at its default qwen3.5 reasoned
#: silently for 51-64 s on clerical jobs that took 1.2-4.6 s without
#: (2026-10-12); a model that cannot think ignores think=false.
LLM_THINK: Final[Optional[bool]] = (
    None if not os.getenv("AIOS_LLM_THINK") else _env_bool("AIOS_LLM_THINK", False)
)
#: One local model for every local pick (2026-12-13, the operator: "qwen3.5:9b
#: for all"): the router's local routes and its route picker use LLM_MODEL when
#: it is installed, instead of the best installed model per task (the smallest
#: for "fast"). Four local models were in use and the 4 GB GPU holds one, so
#: each evicted and reloaded the others; at 08:51 UTC that day the 3B pushed the
#: 9B out with 295 MB of RAM free.
ONE_LOCAL_MODEL: Final[bool] = _env_bool("AIOS_ONE_LOCAL_MODEL", False)

INDEX_CHAT: Final[bool] = _env_bool("AIOS_INDEX_CHAT", True)
REFLECT_ON_FAILURE: Final[bool] = _env_bool("AIOS_REFLECT_ON_FAILURE", True)
INTERPRET_ALIGNMENT: Final[bool] = _env_bool("AIOS_INTERPRET_ALIGNMENT", True)
OFFLINE_MODE: Final[bool] = _env_bool("AIOS_OFFLINE_MODE", False)

#: Explicit operator grant for commands that FETCH AND EXECUTE remote code.
#:
#: `pip install`, `npm install`, `git clone` and friends are classified YELLOW by
#: the gateway -- one ordinary approval away -- while `curl` is RED. So the three
#: most common supply-chain RCE vectors were easier to reach than the obvious
#: one, and earned autonomy could clear them with NO approval at all.
#:
#: Approving "run a command" must never silently authorise downloading and
#: executing someone else's code. With this false (the default), such commands
#: are refused even after approval; setting it true is a deliberate, separate
#: operator act on top of the per-command approval, so a dependency install
#: stays possible but never incidental.
ALLOW_NETWORK_FETCH: Final[bool] = _env_bool("AIOS_ALLOW_NETWORK_FETCH", False)

BEDROCK_REGION: Final[str] = _env_str("AIOS_BEDROCK_REGION", "")
BEDROCK_MODEL: Final[str] = _env_str("AIOS_BEDROCK_MODEL", "amazon.nova-lite-v1:0")
BEDROCK_MAX_TOKENS: Final[int] = _env_int("AIOS_BEDROCK_MAX_TOKENS", 1024)
BEDROCK_ENABLED: Final[bool] = bool(BEDROCK_REGION and BEDROCK_MODEL)

GEMINI_PROJECT: Final[str] = _env_str("AIOS_GEMINI_PROJECT", "")
#: Vertex region. NOTE: every gemini-3.x model 404s here and answers in
#: "global" -- verified by invoking both on 2026-08-18. Left at
#: us-central1 because "global" gives up the region guarantee, which is
#: an operator data-residency call. Set AIOS_GEMINI_LOCATION=global to
#: reach the 3.x line. See CURATED_MODELS in aios/core/gemini.py.
GEMINI_LOCATION: Final[str] = _env_str("AIOS_GEMINI_LOCATION", "us-central1")
GEMINI_MODEL: Final[str] = _env_str("AIOS_GEMINI_MODEL", "gemini-2.5-flash")

# --- Vertex Model-as-a-Service (third-party models on Vertex) ----------------
# Vertex serves more than Gemini. Verified by invoking each id on 2026-08-18
# (a publisher listing shows the catalogue, not project access):
#   deepseek-ai/deepseek-r1-0528-maas  us-central1  200 OK, tool calls work
#   openai/gpt-oss-120b-maas           us-central1  429 throttled but reachable
#   meta/... , nvidia/nemotron-v3      every region 404 listed, not callable
#   anthropic/claude-opus-4-5          global       429 zero quota (request denied)
# These are CLOUD BRAIN models for the agent loop, not the local clerk
# (AIOS_LLM_MODEL) -- they are cloud-hosted and carry the same residency
# question as Gemini.
VERTEX_MAAS_MODEL: Final[str] = _env_str(
    "AIOS_VERTEX_MAAS_MODEL", "deepseek-ai/deepseek-r1-0528-maas"
)
VERTEX_MAAS_PROJECT: Final[str] = (
    _env_str("AIOS_VERTEX_MAAS_PROJECT", "") or GEMINI_PROJECT
)
VERTEX_MAAS_LOCATION: Final[str] = _env_str("AIOS_VERTEX_MAAS_LOCATION", "us-central1")
# Output budget. 8192, not the OPENAI_MAX_TOKENS default of 1024, for the same
# reason GEMINI_MAX_TOKENS is 8192: these models THINK before they answer, and
# the thinking comes out of the same budget.
#
# DeepSeek R1 emits its chain of thought in <think> blocks. At 1024 the entire
# allowance is consumed reasoning, the block never closes, it is stripped as the
# unterminated reasoning it is, and the turn ends with no answer and no tool
# call -- "The model produced no output this turn". Measured: a 5-mission cohort
# scored 0/5 with all five steps unverified, which looks exactly like a model
# that cannot do the task and is nothing of the kind. #222 fixed this same
# defect for Gemini; inheriting the OpenAI default reintroduced it here.
VERTEX_MAAS_MAX_TOKENS: Final[int] = _env_int("AIOS_VERTEX_MAAS_MAX_TOKENS", 8192)
VERTEX_MAAS_ENABLED: Final[bool] = bool(VERTEX_MAAS_PROJECT and VERTEX_MAAS_MODEL)
#: Output budget for Gemini. 8192, not 1024, because the 2.5 models THINK.
#:
#: `max_output_tokens` on Gemini 2.5 covers thinking tokens AND visible output,
#: and 2.5-pro cannot turn thinking off. Measured against the live API at the
#: old default of 1024, same prompt, four trials:
#:
#:     finish_reason=MAX_TOKENS  thoughts=~980  visible_output=~39 tokens
#:
#: The model spent ~96% of its budget reasoning and was cut off mid-sentence
#: with ~137 characters of usable text. Downstream that arrives as a turn that
#: did nothing -- no tool call, no answer -- which is exactly the failure organ
#: 44's golden cohort kept recording (2 of 4 failures in the 2026-08-16 run).
#:
#: At 8192 the same prompt finishes cleanly: finish_reason=STOP, 2528 thinking
#: tokens, 1430 output tokens, ~5000 characters of real answer.
#:
#: Capping thinking instead (thinking_budget=128) also frees output, but still
#: truncated at 1024 and it spends the operator's quality for a budget that was
#: never the constraint. Raise the ceiling; leave the model's reasoning alone.
GEMINI_MAX_TOKENS: Final[int] = _env_int("AIOS_GEMINI_MAX_TOKENS", 8192)
#: 0 means "send no thinking_config at all" -- the model's own default applies.
#: For 2.5-pro that is dynamic thinking and CANNOT be disabled, which is why
#: the output budget above has to accommodate it rather than assume it away.
GEMINI_THINKING_BUDGET: Final[int] = _env_int("AIOS_GEMINI_THINKING_BUDGET", 0)
GEMINI_ENABLED: Final[bool] = bool(GEMINI_PROJECT and GEMINI_MODEL)

# OpenAI-compatible providers (OpenAI, Groq, Together, vLLM, LM Studio)
OPENAI_API_KEY: Final[str] = _env_str("AIOS_OPENAI_API_KEY", "")
OPENAI_BASE_URL: Final[str] = _env_str(
    "AIOS_OPENAI_BASE_URL", "https://api.openai.com/v1"
)
OPENAI_MODEL: Final[str] = _env_str("AIOS_OPENAI_MODEL", "gpt-4o-mini")
OPENAI_MAX_TOKENS: Final[int] = _env_int("AIOS_OPENAI_MAX_TOKENS", 1024)
OPENAI_ENABLED: Final[bool] = bool(OPENAI_API_KEY)

# Anthropic direct API
ANTHROPIC_API_KEY: Final[str] = _env_str("AIOS_ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL: Final[str] = _env_str(
    "AIOS_ANTHROPIC_MODEL", "claude-sonnet-4-20250514"
)
ANTHROPIC_MAX_TOKENS: Final[int] = _env_int("AIOS_ANTHROPIC_MAX_TOKENS", 1024)
ANTHROPIC_ENABLED: Final[bool] = bool(ANTHROPIC_API_KEY)

# The operator's own plans at the counter (2026-11-03: "connect codex models to
# counter also and C"): Claude models through Claude Code, GPT models through
# Codex, comma-separated. Empty, the default, offers none.
PLAN_CLAUDE_MODELS: Final[tuple[str, ...]] = tuple(
    m.strip() for m in _env_str("AIOS_PLAN_CLAUDE_MODELS", "").split(",") if m.strip()
)
PLAN_CODEX_MODELS: Final[tuple[str, ...]] = tuple(
    m.strip() for m in _env_str("AIOS_PLAN_CODEX_MODELS", "").split(",") if m.strip()
)
#: A Claude model that may choose which files a job of the operator's touches
#: (aios/operations/job_scout.py) and does nothing else. The chat leaves Opus out, since it
#: spends the plan the operator shares with their own sessions fastest (2026-11-03): only
#: they say otherwise. Empty, the default: one the chat offers chooses.
PLAN_JOB_MODEL: Final[str] = _env_str("AIOS_PLAN_JOB_MODEL", "").strip()
PLAN_TIMEOUT_S: Final[int] = _env_int("AIOS_PLAN_TIMEOUT_S", 300)
PLAN_CODEX_EFFORT: Final[str] = _env_str("AIOS_PLAN_CODEX_EFFORT", "medium")
PLAN_ENABLED: Final[bool] = bool(PLAN_CLAUDE_MODELS or PLAN_CODEX_MODELS)
#: How often a day something may be looked up on the internet (aios/core/web_reader.py),
#: counted in the audit log. 0 switches it off.
WEB_LOOKUPS_PER_DAY: Final[int] = _env_int("AIOS_WEB_LOOKUPS_PER_DAY", 40)

CLOUD_HISTORY_WINDOW: Final[int] = _env_int("AIOS_CLOUD_HISTORY_WINDOW", 2)
CLOUD_CODING_HISTORY_WINDOW: Final[int] = _env_int(
    "AIOS_CLOUD_CODING_HISTORY_WINDOW", 4
)

# Cloud egress is OFF by default: no task class leaves the machine until the
# operator names one (operator decision, 2026-08-04).
#
# This REVERSES the 2026-06-29 decision that shipped ("reasoning", "coding") —
# the organism's source LLMs as local+cloud by nature, high-level tasks routed
# to cloud where small local models hit their ceiling. That reasoning was sound
# about *capability* and wrong about *consent*: it only held while no cloud
# provider was configured. The layer-down guarantee (cloud is eligible only when
# a provider is actually built — see router_wiring._build_providers) protects a
# fresh install with no creds, but the moment an operator adds Bedrock or Gemini
# credentials for one purpose, reasoning and coding content became cloud-eligible
# with no further consent step. "Local-first" has to mean local until told
# otherwise, not local until credentialed.
#
# Opt in per task class with AIOS_ROUTER_CLOUD_TASKS (e.g. "reasoning,coding"
# restores the old behavior). The capability argument is unchanged — a 7B local
# model does hit a ceiling on hard reasoning — so expect to set this deliberately
# for heavy work.
#
# The default and the valid names are the law's, in aios/security/limits.py, and
# nowhere else. Until 2026-11-04 this module kept its own copy of both (valid
# names "coding, reasoning, general, fast", two of which the law drops) and a
# default constant that the security test and the thesis audit checked while the
# law's own default went unchecked; tools/thesis_audit.shipped_cloud_tasks now
# reads the law itself.
#: Guardrail — defined in aios/security/limits.py. This decides what may LEAVE
#: the machine, so it belongs behind the freeze with the other egress controls.
ROUTER_CLOUD_TASKS: Final[tuple[str, ...]] = _limits.ROUTER_CLOUD_TASKS
ROUTER_PREFER_LOCAL: Final[bool] = _env_bool("AIOS_ROUTER_PREFER_LOCAL", True)
ROUTER_MAX_COST: Final[str] = _env_str("AIOS_ROUTER_MAX_COST", "high").strip().lower()
#: The ceiling, USD per UTC month, over every metered cloud call whatever its
#: entrance (2026-11-10; the operator, 2026-11-02: "$100 a month for AWS").
#: aios.core.model_calls refuses a metered call once aios.core.cloud_spend has
#: recorded this much this month; the local brain and his plans are not metered.
CLOUD_MONTHLY_USD: Final[float] = max(0.0, _env_float("AIOS_CLOUD_MONTHLY_USD", 100.0))
ROUTER_LLM_PICK: Final[bool] = _env_bool("AIOS_ROUTER_LLM_PICK", True)
#: Guardrails — defined in aios/security/limits.py, behind the freeze: whether
#: a model call that passed no Organ 32 entrance is refused before it leaves
#: (aios/core/model_calls.py, docs/ONE_GATEWAY.md), and who is exempt.
GATEWAY_ENFORCE: Final[Optional[bool]] = _limits.GATEWAY_ENFORCE
GATEWAY_UNJUDGED_SITES: Final[tuple[str, ...]] = _limits.GATEWAY_UNJUDGED_SITES
GATEWAY_EXEMPT_PROGRAMS: Final[tuple[str, ...]] = _limits.GATEWAY_EXEMPT_PROGRAMS

# ── Corrective-RAG (CRAG) ────────────────────────────────────────────────────
# Metacognitive gate on memory recall: evaluate retrieved context, drop junk,
# and refine the rest before it reaches the prompt. Deterministic and local
# (the LLM judge and external sources below stay independently opt-in); fails
# soft to the unrefined block on any error. Evidence for default-on: the repo's
# own ablation measured -5.1% accuracy when refinement is removed (see
# tests/test_crag.py docstring), and the operator's 2026-07-02 four-layer
# directive requires chemotaxis/narrative recall at full strength.
# AIOS_CRAG=false restores legacy unrefined recall. Thresholds are on a [0,1]
# confidence scale (max of semantic cosine and lexical relevance),
# operator-tunable per corpus. See
# docs/superpowers/specs/2026-06-29-crag-for-gagos-design.md.
CRAG: Final[bool] = _env_bool("AIOS_CRAG", True)
CRAG_UPPER: Final[float] = _env_float("AIOS_CRAG_UPPER", 0.6)
CRAG_LOWER: Final[float] = _env_float("AIOS_CRAG_LOWER", 0.2)
# Slice 3 — external corrective retrieval on a low-confidence (INCORRECT/AMBIGUOUS)
# local recall. Privacy-gated + default off; each source is independently opt-in and
# inert until its provider is configured. CRAG_CLOUD = the configured cloud model as
# a broader knowledge source (privacy-filtered inside the client). CRAG_WEBSEARCH =
# a real web-search provider (Slice 3b; needs a key).
CRAG_EXTERNAL: Final[bool] = _env_bool("AIOS_CRAG_EXTERNAL", False)
CRAG_CLOUD: Final[bool] = _env_bool("AIOS_CRAG_CLOUD", False)
# Optional local-LLM relevance judge for the evaluator — a CAUTION-ONLY clamp (it
# can only lower a hit's deterministic confidence, never rescue junk). Default off;
# adds a local model call per hit, so it is opt-in.
CRAG_LLM_JUDGE: Final[bool] = _env_bool("AIOS_CRAG_LLM_JUDGE", False)
CRAG_WEBSEARCH: Final[bool] = _env_bool("AIOS_CRAG_WEBSEARCH", False)
CRAG_SEARCH_ENDPOINT: Final[str] = _env_str("AIOS_CRAG_SEARCH_ENDPOINT", "")
CRAG_SEARCH_API_KEY: Final[str] = _env_str("AIOS_CRAG_SEARCH_API_KEY", "")
CRAG_DOCUMENTS: Final[bool] = _env_bool("AIOS_CRAG_DOCUMENTS", True)

# ── Knowledge ingestion ─────────────────────────────────────────────────────
KNOWLEDGE_MAX_UPLOAD_BYTES: Final[int] = _env_int(
    "AIOS_KNOWLEDGE_MAX_UPLOAD_BYTES", 10_000_000
)
KNOWLEDGE_CHUNK_MAX_TOKENS: Final[int] = _env_int(
    "AIOS_KNOWLEDGE_CHUNK_MAX_TOKENS", 300
)
KNOWLEDGE_CHUNK_OVERLAP_TOKENS: Final[int] = _env_int(
    "AIOS_KNOWLEDGE_CHUNK_OVERLAP_TOKENS", 40
)

ROUTER_CALIBRATION_WEIGHT: Final[float] = max(
    0.0, min(1.0, _env_float("AIOS_ROUTER_CALIBRATION_WEIGHT", 0.4))
)

# ── Developmental curriculum ─────────────────────────────────────────────────
# Fuzzy (deterministic lexical) matching lets organically phrased turns count
# toward curriculum tasks; exact prompt equality alone never fires outside
# literal replays. Exact matches keep absolute priority; a fuzzy match
# attributes ONLY when exactly one available task clears the threshold —
# ambiguity attributes nothing (fail-closed), and mastery still requires the
# STRONG verification floor plus held-out passes, so fuzzy widens attempts but
# can never launder mastery. Local-only and model-free. Default on per the
# operator's 2026-07-02 directive ("make this organism alive");
# AIOS_CURRICULUM_FUZZY=false restores exact-only matching.
CURRICULUM_FUZZY: Final[bool] = _env_bool("AIOS_CURRICULUM_FUZZY", True)
CURRICULUM_FUZZY_THRESHOLD: Final[float] = max(
    0.0, min(1.0, _env_float("AIOS_CURRICULUM_FUZZY_THRESHOLD", 0.5))
)

# ── Facts auto-extraction (supervised memory formation) ─────────────────────
# After a turn, deterministically extract fact candidates from the OPERATOR'S
# OWN statements only (never file contents or model output — memory-poisoning
# surfaces) into the quarantined fact_proposals table. Nothing reaches recall
# until a named human approves it through the contradiction check. Default on
# per the operator's 2026-07-02 four-layer directive; local and model-free.
FACTS_AUTO_EXTRACT: Final[bool] = _env_bool("AIOS_FACTS_AUTO_EXTRACT", True)

#: Mine curriculum proposals from a completed turn.
#:
#: `CurriculumMiner` was reachable only from `/api/v1/development/*`, so
#: proposals existed only when someone asked for them by hand -- the
#: "documented as canonical, called by nothing a real turn touches" shape
#: that the learning ledger's LC2 exists to catch. Default ON because a
#: curriculum nobody generates is not a curriculum; fail-OPEN because a
#: learning improvement that can break a chat turn is not an improvement.
CURRICULUM_MINING_ENABLED: Final[bool] = _env_bool(
    "AIOS_CURRICULUM_MINING_ENABLED", True
)
#: Proposals generated per turn. Small on purpose: this runs inside the
#: turn, and the cost is paid by the user waiting for their answer.
CURRICULUM_MINING_MAX_PER_TURN: Final[int] = max(
    1, _env_int("AIOS_CURRICULUM_MINING_MAX_PER_TURN", 3)
)
FACTS_AUTO_EXTRACT_MAX_PER_TURN: Final[int] = max(
    0, min(10, _env_int("AIOS_FACTS_AUTO_EXTRACT_MAX_PER_TURN", 3))
)

# ── Cortex bus (durable cold-path observation tier) ─────────────────────────
# The event tier for cold, re-derivable observers (self-model rebuild, future
# council triggers). Carries OBSERVATIONS, never authority — a decision stays
# synchronous on the verifier's return value. W2 moves self-model rebuild off
# the hot path; W3 conformance guard proves authority never touches the bus.
CORTEX_BUS: Final[bool] = _env_bool("AIOS_CORTEX_BUS", True)
CORTEX_BUS_DB: Final[Path] = DATA_DIR / "cortex_bus.db"
CORTEX_BUS_RETENTION_MAX: Final[int] = max(
    100, _env_int("AIOS_CORTEX_BUS_RETENTION", 10_000)
)
CORTEX_BUS_RETENTION_DAYS: Final[int] = max(
    1, _env_int("AIOS_CORTEX_BUS_RETENTION_DAYS", 7)
)

# ── Voice (local/private STT + TTS) ──────────────────────────────────────────
VOICE_STT_ENABLED: Final[bool] = _env_bool("AIOS_VOICE_STT", False)
VOICE_TTS_ENABLED: Final[bool] = _env_bool("AIOS_VOICE_TTS", False)
VOICE_STT_MODEL: Final[str] = _env_str("AIOS_VOICE_STT_MODEL", "base")
VOICE_STT_DEVICE: Final[str] = _env_str("AIOS_VOICE_STT_DEVICE", "auto")
VOICE_STT_COMPUTE_TYPE: Final[str] = _env_str("AIOS_VOICE_STT_COMPUTE_TYPE", "int8")
VOICE_TTS_MODEL: Final[str] = _env_str("AIOS_VOICE_TTS_MODEL", "en_US-lessac-medium")
VOICE_MODELS_DIR: Final[Path] = _env_path(
    "AIOS_VOICE_MODELS_DIR", DATA_DIR / "voice_models"
)
VOICE_MAX_AUDIO_BYTES: Final[int] = _env_int("AIOS_VOICE_MAX_AUDIO_BYTES", 10_485_760)

# ── Sovereign Roadmap: Phases 3B–7 ──────────────────────────────────────────
QUEEN_SERVICES: Final[bool] = _env_bool("AIOS_QUEEN_SERVICES", False)
QUEEN_SERVICE_QUEUE_DEPTH: Final[int] = _env_int("AIOS_QUEEN_SERVICE_QUEUE_DEPTH", 16)
PHEROMONE_ENABLED: Final[bool] = _env_bool("AIOS_PHEROMONE_ENABLED", False)
PHEROMONE_DB: Final[Path] = DATA_DIR / "pheromones.db"
PHEROMONE_LAMBDA_DECAY: Final[float] = _env_float("AIOS_PHEROMONE_LAMBDA_DECAY", 0.02)
PHEROMONE_FLOOR: Final[float] = _env_float("AIOS_PHEROMONE_FLOOR", 0.01)
LIVE_SURFACE: Final[bool] = _env_bool("AIOS_LIVE_SURFACE", False)
LIVE_SURFACE_DB: Final[Path] = DATA_DIR / "live_surface.db"
WORKTREE_BACKEND: Final[bool] = _env_bool("AIOS_WORKTREE_BACKEND", False)
WORKTREE_ROOT: Final[Path] = _env_path("AIOS_WORKTREE_ROOT", DATA_DIR / "worktrees")
ROLLBACK_REGISTRY: Final[bool] = _env_bool("AIOS_ROLLBACK_REGISTRY", False)
ROLLBACK_REGISTRY_DB: Final[Path] = DATA_DIR / "rollback_registry.db"
ROLLBACK_RETENTION_DAYS: Final[int] = _env_int("AIOS_ROLLBACK_RETENTION_DAYS", 30)
AUDIT_ANCHOR_API: Final[bool] = _env_bool("AIOS_AUDIT_ANCHOR_API", False)
SELF_CONSISTENCY: Final[bool] = _env_bool("AIOS_SELF_CONSISTENCY", False)
SELF_CONSISTENCY_N: Final[int] = max(3, _env_int("AIOS_SELF_CONSISTENCY_N", 3))
POLICY_ENGINE: Final[bool] = _env_bool("AIOS_POLICY_ENGINE", False)
POLICY_DB: Final[Path] = DATA_DIR / "policy.db"

API_HOST: Final[str] = _env_str("AIOS_API_HOST", "127.0.0.1")
API_PORT: Final[int] = _env_int("AIOS_API_PORT", 8000)
API_TOKEN: Final[str] = _env_str("AIOS_API_TOKEN", "")
PACKAGED_GATEWAY_HOST: Final[str] = _env_str("AIOS_PACKAGED_GATEWAY_HOST", "gateway")
TRUST_PROXY_HEADERS: Final[bool] = _env_bool("AIOS_TRUST_PROXY_HEADERS", False)
TRUSTED_PROXIES: Final[frozenset[str]] = frozenset(
    filter(None, _env_str("AIOS_TRUSTED_PROXIES", "").split(","))
)
#: Only this machine can reach the API: the operator's own laptop.
API_ON_THIS_MACHINE: Final[bool] = (
    API_HOST in {"127.0.0.1", "localhost", "::1"} and not TRUST_PROXY_HEADERS
)
#: How long one sign-in lasts. 12 hours on his own laptop (the operator's
#: decision, 2026-12-23); where others can reach the API, an hour as before.
OPERATOR_SIGN_IN_S: Final[int] = 12 * 3600 if API_ON_THIS_MACHINE else 3600
ENABLE_DOCS: Final[bool] = _env_bool("AIOS_ENABLE_DOCS", False)
API_CORS_ORIGINS: Final[tuple[str, ...]] = tuple(
    o.strip()
    for o in _env_str(
        "AIOS_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173"
        ",http://localhost:4173,http://127.0.0.1:4173"
        ",http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if o.strip()
)
PROBE_BASE: Final[str] = _env_str("AIOS_PROBE_BASE", "http://127.0.0.1:8000")


def startup_banner() -> dict[str, object]:
    return {
        "host": API_HOST,
        "port": API_PORT,
        "token_set": bool(API_TOKEN),
        "token_length": len(API_TOKEN),
        "trust_proxy_headers": TRUST_PROXY_HEADERS,
        "trusted_proxies_configured": bool(TRUSTED_PROXIES),
        "docs_enabled": ENABLE_DOCS,
        "probe_base": PROBE_BASE,
        "router_cloud_tasks": list(ROUTER_CLOUD_TASKS),
        "earned_autonomy": EARNED_AUTONOMY_ENABLED,
        "council_runtime_dir": str(COUNCIL_RUNTIME_DIR),
        "council_reasoning": COUNCIL_REASONING,
        "resource_mode": RESOURCE_MODE,
        "scope_roots": [str(p) for p in SCOPE_ROOTS],
        "offline_mode": OFFLINE_MODE,
    }


_INSECURE_SIGNING_KEYS: Final[frozenset[str]] = frozenset(
    {
        "aios-authority-verification-key-v1",
        "aios-authority-promotion-key-v1",
        "insecure-dev-verification-key-do-not-use-in-production",
        "insecure-dev-promotion-key-do-not-use-in-production",
        "aios-authority-key",
        "changeme",
        "secret",
        "default",
    }
)


def validate_authority_signing_keys(
    *,
    verification_key: str,
    promotion_key: str,
    checkpoint_key: str,
    is_production: bool = True,
) -> None:
    keys = {
        "VERIFICATION_AUTHORITY_KEY": verification_key,
        "PROMOTION_AUTHORITY_KEY": promotion_key,
        "CHECKPOINT_AUTHORITY_KEY": checkpoint_key,
    }
    for name, val in keys.items():
        if not val or not val.strip():
            raise ValueError(f"Signing key {name} is missing or empty")
        if len(val.strip()) < 32:
            raise ValueError(f"Signing key {name} must be at least 32 characters long")
        if val.strip() in _INSECURE_SIGNING_KEYS:
            raise ValueError(f"Signing key {name} uses insecure default value: {val!r}")

    vals = [v.strip() for v in keys.values()]
    if len(set(vals)) < len(vals):
        raise ValueError("Authority signing keys must not be equal to one another")


VERIFICATION_AUTHORITY_KEY: Final[str] = _env_str(
    "AIOS_VERIFICATION_AUTHORITY_KEY",
    _env_str("VERIFICATION_AUTHORITY_KEY", ""),
)
PROMOTION_AUTHORITY_KEY: Final[str] = _env_str(
    "AIOS_PROMOTION_AUTHORITY_KEY",
    _env_str("PROMOTION_AUTHORITY_KEY", ""),
)
CHECKPOINT_AUTHORITY_KEY: Final[str] = _env_str(
    "AIOS_CHECKPOINT_AUTHORITY_KEY",
    _env_str("CHECKPOINT_AUTHORITY_KEY", ""),
)


__all__ = [
    "PROJECT_ROOT",
    "DATA_DIR",
    "MEMORY_DB_PATH",
    "OPERATIONAL_STATE_DB_PATH",
    "APPROVAL_DB_PATH",
    "SESSION_DB_PATH",
    "IDENTITY_DB_PATH",
    "CAPABILITY_DB_PATH",
    "AUDIT_DB_PATH",
    "LOCAL_WORKFORCE_PROVENANCE_DB_PATH",
    "GOVERNANCE_AMENDMENT_DB_PATH",
    "PROJECT_PASSPORT_DB_PATH",
    "DELIBERATION_DB_PATH",
    "API_TOKEN_ROTATION_DB_PATH",
    "MISSION_TRANSITION_JOURNAL_DB_PATH",
    "HUMAN_STATE_HYPOTHESIS_DB_PATH",
    "CORRECTION_RECORD_DB_PATH",
    "OPERATOR_PREFERENCE_DB_PATH",
    "PRIVACY_AUDIT_DB_PATH",
    "REPRESENTATIVE_CONTEXT_DB_PATH",
    "CONSTITUTION_SNAPSHOT_DB_PATH",
    "BACKUP_DIR",
    "FAISS_INDEX_PATH",
    "ROLLBACK_DIR",
    "COUNCIL_RUNTIME_DIR",
    "COUNCIL_STATE_DB",
    "MISSION_STATE_DB",
    "MISSION_EXPORT_DIR",
    "COUNCIL_REASONING",
    "COUNCIL_CRITIQUE",
    "COUNCIL_KING_REASONING",
    "VERIFICATION_PROMOTION_FLOOR",
    "LEARNING_PROMOTION_FLOOR",
    "WORKER_REASONING",
    "WORKER_MAX_REPAIRS",
    "WORKER_MAX_FILE_BYTES",
    "COUNCIL_ORIGINATION",
    "COUNCIL_WORKSPACE_ROOT",
    "COUNCIL_MAX_CONCURRENT_WORKERS",
    "EMBEDDING_MODEL",
    "EMBEDDING_DIM",
    "RETRIEVAL_ALPHA_BM25",
    "RETRIEVAL_BETA_FAISS",
    "RETRIEVAL_GAMMA_RECENCY",
    "RETRIEVAL_LAMBDA_DECAY_PER_HOUR",
    "MEMORY_COMPACT_UNVERIFIED_CHAT_DAYS",
    "MEMORY_COMPACT_EPISODIC_DAYS",
    "MEMORY_COMPACT_SEMANTIC_MAX_PER_TYPE",
    "MEMORY_COMPACT_WORKING_IDLE_MINUTES",
    "SKILL_LAMBDA_DECAY_PER_HOUR",
    "SKILL_CONFIDENCE_BONUS_MAX",
    "SKILL_REUSE_BOOST_MAX",
    "SKILL_REUSE_PENALTY_MAX",
    "SKILL_REUSE_SUCCESS_K",
    "SKILL_REUSE_FAILURE_K",
    "SKILL_REUSE_FACTOR_FLOOR",
    "SKILL_REUSE_DEMOTE_NET_FAILURES",
    "EARNED_AUTONOMY_ENABLED",
    "REPLAY_APPROVED_WRITES_ENABLED",
    "REPLAY_APPROVED_COMMANDS_ENABLED",
    "EARNED_AUTONOMY_MIN_SUCCESSES",
    "NARRATIVE_SELF_ENABLED",
    "SWARM_MAX_WORKERS",
    "SWARM_WORKER_CONCURRENCY",
    "SWARM_REDUNDANCY",
    "SWARM_WORKER_BACKEND",
    "SWARM_PHEROMONE_FIDELITY",
    "SWARM_CONFLICT_STRATEGY",
    "SWARM_CONFLICT_TIMEOUT_S",
    "SWARM_SCOUT_TEMPERATURE",
    "SWARM_SCOUT_EXPLORATION_BONUS",
    "SWARM_ADAPTIVE_SIZING",
    "SWARM_MIN_WORKERS",
    "SWARM_MEMORY_PER_WORKER_MB",
    "RESOURCE_MODE",
    "CONFIDENCE_THRESHOLD",
    "MAX_RED_ACTIONS_PER_SESSION",
    "YELLOW_APPROVAL_TIMEOUT_MS",
    "RED_APPROVAL_TIMEOUT_MS",
    "AUDIT_GENESIS_HASH",
    "INJECTION_VECTOR_SHIELD",
    "INJECTION_VECTOR_THRESHOLD",
    "SCOPE_ROOTS",
    "VERIFY_RUNNER",
    "APPROVED_EXECUTION_BACKEND",
    "CONTAINER_RUNTIME",
    "CONTAINER_IMAGE",
    "CONTAINER_MEMORY_MB",
    "CONTAINER_CPUS",
    "CONTAINER_PIDS_LIMIT",
    "CONTAINER_FSIZE_MB",
    "EXECUTOR_TIMEOUT_S",
    "MAX_COMMAND_CHARS",
    "MAX_COMMAND_OUTPUT_BYTES",
    "EXECUTOR_URL",
    "EXECUTOR_TOKEN",
    "EXECUTOR_HTTP_TIMEOUT_S",
    "EXECUTOR_WORKSPACE_ROOT",
    "EXECUTOR_REMOTE_WORKSPACE_ROOT",
    "OLLAMA_HOST",
    "LOCAL_WORK_DOCKER_HOST_GATEWAY",
    "LLM_MODEL",
    "LLM_REQUEST_TIMEOUT_S",
    "LLM_TEMPERATURE",
    "LLM_NUM_CTX",
    "OLLAMA_NUM_GPU",
    "LLM_THINK",
    "ONE_LOCAL_MODEL",
    "INDEX_CHAT",
    "REFLECT_ON_FAILURE",
    "INTERPRET_ALIGNMENT",
    "OFFLINE_MODE",
    "ALLOW_NETWORK_FETCH",
    "BEDROCK_REGION",
    "CLOUD_MONTHLY_USD",
    "BEDROCK_MODEL",
    "BEDROCK_MAX_TOKENS",
    "BEDROCK_ENABLED",
    "GEMINI_PROJECT",
    "GEMINI_LOCATION",
    "VERTEX_MAAS_MODEL",
    "VERTEX_MAAS_PROJECT",
    "VERTEX_MAAS_LOCATION",
    "VERTEX_MAAS_MAX_TOKENS",
    "VERTEX_MAAS_ENABLED",
    "GEMINI_MODEL",
    "GEMINI_MAX_TOKENS",
    "GEMINI_THINKING_BUDGET",
    "GEMINI_ENABLED",
    "ROUTER_CLOUD_TASKS",
    "ROUTER_PREFER_LOCAL",
    "ROUTER_MAX_COST",
    "ROUTER_LLM_PICK",
    "ROUTER_CALIBRATION_WEIGHT",
    "CRAG",
    "CRAG_UPPER",
    "CRAG_LOWER",
    "CRAG_EXTERNAL",
    "CRAG_CLOUD",
    "CRAG_WEBSEARCH",
    "CRAG_SEARCH_ENDPOINT",
    "CRAG_SEARCH_API_KEY",
    "CRAG_LLM_JUDGE",
    "CURRICULUM_FUZZY",
    "CURRICULUM_FUZZY_THRESHOLD",
    "CURRICULUM_MINING_ENABLED",
    "CURRICULUM_MINING_MAX_PER_TURN",
    "FACTS_AUTO_EXTRACT",
    "FACTS_AUTO_EXTRACT_MAX_PER_TURN",
    "CORTEX_BUS",
    "CORTEX_BUS_DB",
    "CORTEX_BUS_RETENTION_MAX",
    "CORTEX_BUS_RETENTION_DAYS",
    "QUEEN_SERVICES",
    "QUEEN_SERVICE_QUEUE_DEPTH",
    "PHEROMONE_ENABLED",
    "PHEROMONE_DB",
    "PHEROMONE_LAMBDA_DECAY",
    "PHEROMONE_FLOOR",
    "LIVE_SURFACE",
    "LIVE_SURFACE_DB",
    "WORKTREE_BACKEND",
    "WORKTREE_ROOT",
    "ROLLBACK_REGISTRY",
    "ROLLBACK_REGISTRY_DB",
    "ROLLBACK_RETENTION_DAYS",
    "AUDIT_ANCHOR_API",
    "SELF_CONSISTENCY",
    "SELF_CONSISTENCY_N",
    "POLICY_ENGINE",
    "POLICY_DB",
    "API_HOST",
    "API_PORT",
    "API_TOKEN",
    "PACKAGED_GATEWAY_HOST",
    "TRUST_PROXY_HEADERS",
    "API_ON_THIS_MACHINE",
    "OPERATOR_SIGN_IN_S",
    "TRUSTED_PROXIES",
    "ENABLE_DOCS",
    "API_CORS_ORIGINS",
    "PROBE_BASE",
    "startup_banner",
]
