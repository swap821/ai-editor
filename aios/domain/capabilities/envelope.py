"""GAGOS's daily envelope: the operator's once-a-day authority for its missions.

The operator's decision (2026-11-11, chosen again on 2026-11-12, "Envelope via
organs 9+10"): he approves GAGOS's own work once a day, as an envelope -- the
folders it may change, the kinds of change, how many missions, delivery by PR
only -- and merging stays his. Organ 9's one-action capability is not loosened
for it. An envelope is a capability of its own kind:

* signed by a privileged operator (a recent strong re-authentication), never
  by GAGOS, so the principal that requests a mission is never the one that
  authorises it (INVARIANT III);
* holding a fixed number of slots; each GAGOS mission inside it consumes one,
  atomically, and its record names the envelope and the slot, never his click;
* ended by expiry, by his revocation, by a newer envelope, or by any
  engagement of the emergency stop after it was signed.

A standing envelope (the operator's decision, 2026-11-24: GAGOS should work
like Jarvis, on his authority, without a fresh signature each morning) is the
same capability signed for whole days, up to :data:`MAX_DAYS`, like his skill
envelope. Its ``max_missions`` is a cap per UTC day, and every other rule is
unchanged. A day envelope's terms carry no ``days``, so its digest is the one
it always had.

This module holds the terms and their rules only. It reads no store and calls
nothing; :mod:`aios.application.capabilities.envelope` is the authority.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from aios.domain.capabilities.digest import payload_digest

#: The kinds of change an envelope can allow. ``tests``: only test files.
#: ``code``: any file inside its folders.
KINDS = ("tests", "code")
#: The most missions one envelope may hold.
MAX_MISSIONS = 20
#: The longest an envelope may live, in hours.
MAX_HOURS = 24
#: The longest a standing envelope may live, in days (as his skill envelope).
MAX_DAYS = 30
#: One day of a standing envelope, the window its per-day cap counts in.
DAY_SECONDS = 86400
#: The only delivery an envelope allows: a pull request, merged by him.
DELIVERY = "pr"
#: Never inside an envelope, whatever its folders say (lower-case prefixes).
FORBIDDEN_PREFIXES = (
    "aios/security/",
    ".git/",
    ".github/",
    ".aios/",
    "data/",
)
#: The files that enforce GAGOS's gates (the operator, 2026-12-07: "yes
#: fence"): never inside an envelope, whatever its folders say, and never a
#: file GAGOS's writers may change (:func:`aios.maintenance.python_static.
#: editable_python_files`). His envelope widened GAGOS's reach to its own
#: pipeline (``tools/gagos_daily_parts/``, ``aios/maintenance/daily_work_parts/``)
#: so that it can improve itself; never so that it can loosen what judges it.
#: Each is a gate: who writes and under what egress (``writers.py``), the
#: agents' posture (``agents.py``), the review and the sandbox (``review.py``),
#: the static checks and refusals (``checking.py``), the reviewers and refusal
#: rules (``ledger.py``), the one delivery PR (``deliver.py``), the self-critic
#: and its rules (``critic.py``, ``self_critic.py``), the two refusals that
#: hold this fence for agents and tasks (``missions.py``' agent refusal,
#: ``task_jobs.py``' editable-file refusal), and which goals become missions,
#: where a goal the clerk escalated runs only on the operator's word
#: (``goals.py``, ``council_origination.py``' ``admitted``; 2026-12-08).
#: Found 2026-12-13, applying those rules from files GAGOS could change: a
#: proposal accepted only when every required reviewer accepts
#: (``ledger_writes.py``), the operator's let of a goal (``ledger_tasks.py``),
#: and the unattended checks of a task's change (``tasks.py``) and of a first
#: test (``reviewing.py``), each of which refuses an added silencer.
#: Outside the pipeline's folders,
#: and fenced too in case an envelope ever reaches them: this module and the
#: envelope's authority, the writers' editable list
#: (``python_static.py``), the sandbox (``sandbox_tests.py``) and the agents'
#: tools and permissions (``plan_cli.py``). His merge changes them; GAGOS
#: never does.
GATE_FILES = frozenset(
    {
        "aios/application/capabilities/envelope.py",
        "aios/core/plan_cli.py",
        "aios/domain/capabilities/envelope.py",
        "aios/maintenance/python_static.py",
        "aios/maintenance/sandbox_tests.py",
        "aios/maintenance/daily_work_parts/checking.py",
        "aios/maintenance/daily_work_parts/ledger.py",
        # 2026-12-13: what ledger.py's rules were applied by, and the
        # unattended checks of a task's change and of a first test.
        "aios/maintenance/daily_work_parts/ledger_tasks.py",
        "aios/maintenance/daily_work_parts/ledger_writes.py",
        "aios/maintenance/daily_work_parts/reviewing.py",
        "aios/maintenance/daily_work_parts/tasks.py",
        "aios/operations/council_origination.py",
        "aios/operations/self_critic.py",
        "tools/gagos_daily_parts/agents.py",
        "tools/gagos_daily_parts/critic.py",
        "tools/gagos_daily_parts/deliver.py",
        "tools/gagos_daily_parts/goals.py",
        "tools/gagos_daily_parts/missions.py",
        "tools/gagos_daily_parts/outward.py",
        "tools/gagos_daily_parts/review.py",
        "tools/gagos_daily_parts/task_jobs.py",
        "tools/gagos_daily_parts/writers.py",
    }
)
#: The operator's law, whole folders (2026-12-13, his yes to "finish the
#: transitive fence"): his policy and constitution (``aios/policy/``: the
#: egress law, the policy engine, the constitution's enforcer), capabilities
#: and their proofs, governance and its ledger, promotion and verification.
#: Measured that day: GAGOS's writers could change each of these files, which
#: no gate file imports, so the fence of 12-07 never saw them. Fenced like a
#: gate file; a test of one stays a test GAGOS may write.
AUTHORITY_PREFIXES = (
    "aios/policy/",
    "aios/domain/capabilities/",
    "aios/application/capabilities/",
    "aios/domain/governance/",
    "aios/application/governance/",
    "aios/domain/promotion/",
    "aios/application/promotion/",
    "aios/domain/verification/",
    "aios/domain/policy/",
    "aios/domain/privacy/",
)
#: What the gates rely on (2026-12-13, the same yes): each is imported by a
#: gate file, or by one of these, and its code states a rule, a threshold or a
#: signed record that decides a gate's outcome. Measured that day: the 17 gate
#: files reached 390 modules, 265 of them files GAGOS's writers could change.
#: Each module a fenced file imports is either fenced or named, with its
#: reason, as no gate (``tests/test_gate_fence_transitive.py``).
GATE_SUPPORT = frozenset(
    {
        # The two switchboards every gate reads its names through: a name
        # rebound there is rebound for every gate. And the rest of the ledger
        # that records each proposal, review, spend and goal.
        "tools/gagos_daily.py",
        "aios/maintenance/daily_work.py",
        "aios/maintenance/daily_work_parts/ledger_playbook.py",
        "aios/maintenance/daily_work_parts/ledger_reads.py",
        # The clerk's models: only those the operator granted, admitted and
        # qualified, and when a job goes past the local clerk.
        "aios/domain/local_workforce/admission.py",
        "aios/domain/local_workforce/registry.py",
        "aios/application/local_workforce/dispatcher.py",
        "aios/application/local_workforce/qualification_evidence.py",
        "aios/application/local_workforce/service.py",
        # The fence itself: the frontend's editable list, and a mission's scope.
        "aios/maintenance/frontend_static.py",
        "aios/maintenance/goal_intake.py",
        # What may leave for a cloud model, and what a worker's process holds.
        "aios/core/privacy_filter.py",
        "aios/runtime/secret_policy.py",
        # Which sentences about the operator, and what of a request of theirs that
        # went wrong, others may read (2026-12-27).
        "aios/application/memory/about_operator.py",
        "aios/application/intelligence/transport_target.py",
        "aios/application/observability/how_it_went.py",
        "aios/core/injection_scan.py",
        # Its one door to the internet, and who reads behind it (2026-12-27).
        "aios/core/web_page.py",
        "aios/core/web_reader.py",
        # How often it looks there for itself, what it asks and what it takes.
        "aios/operations/looks_outward.py",
        # Which goals are the operator's own, and what of their words a model reads to
        # find the files (2026-12-27): their jobs go first and past the clerk.
        "aios/operations/job_scout.py",
        "aios/operations/operator_jobs.py",
        "tools/gagos_daily_parts/job.py",
        "aios/maintenance/crew_workspace.py",
        "tools/gagos_crew_files.py",
        "aios/runtime/backends.py",
        "aios/runtime/spawner.py",
        # Signed records and the keys that sign them, and the authority a
        # mission's evidence is recorded through.
        "aios/application/evidence/authority.py",
        "aios/operations/audit_seal.py",
        "tools/gagos_daily_parts/record.py",
        "aios/operations/keystore.py",
        "aios/infrastructure/capabilities/envelope_store.py",
        "aios/infrastructure/capabilities/skill_envelope_store.py",
        "aios/runtime/run_ledger.py",
        # Verdicts, strength and the mission's own state.
        "aios/domain/reviews.py",
        "aios/council/queen_verdict.py",
        "aios/council/queens/critique.py",
        "aios/council/queens/planner.py",
        "aios/council/sandbox_spec.py",
        "aios/council/queens/security.py",
        # It can deny a mission outright on a strong match with a past failure:
        # a veto over which goals run, so never GAGOS's to rewrite (the
        # chief architect's review and the operator's yes, 2026-12-13).
        "aios/council/queens/memory.py",
        "aios/core/verification_strength.py",
        "aios/runtime/contracts.py",
        "aios/runtime/gagos_writer.py",
        "aios/runtime/snapshots.py",
        "aios/agents/rollback_engine.py",
        "aios/domain/missions/mission_contract.py",
        "aios/domain/missions/mission_state.py",
        "aios/infrastructure/missions/sqlite_mission_repository.py",
        # When a reviewer rests, what the cloud may cost, the operator's own
        # clerk grants, and the identity that opens GAGOS's pull requests.
        "aios/core/model_availability.py",
        "aios/core/cloud_spend.py",
        "aios/operations/clerk_admin.py",
        "aios/operations/github_app.py",
        # His approval of an action, before its route runs, and the autonomy
        # a command may earn.
        "aios/api/action_guard.py",
        "aios/core/autonomy.py",
        # The egress law's other half and where it is applied: the runtime
        # profile he switches, the router that honours the policy the law
        # gives it, and what may go to which model.
        "aios/runtime/profiles.py",
        "aios/core/router.py",
        "aios/core/router_wiring.py",
        "aios/application/models/model_router.py",
        "aios/application/models/privacy_broker.py",
        "aios/domain/intelligence/broker.py",
        "aios/domain/intelligence/privacy.py",
        "aios/domain/intelligence/local_work.py",
        "aios/runtime/budget_guard.py",
        # The settings every gate reads (the paths to its records, the flags
        # that switch a law), the keys that sign, the capability store, and
        # the frozen injection shield's semantic half.
        "aios/config.py",
        "aios/core/signing_keys.py",
        "aios/infrastructure/capabilities/sqlite_store.py",
        "aios/memory/embeddings.py",
        # Which model is which (local or cloud, and its cost class, which the
        # egress law ranks), the tools an agent is given in its masked copy,
        # and the Foundry that admits each writer under his emergency stop.
        "aios/core/catalog.py",
        "tools/gagos_crew_mcp.py",
        "aios/application/workers/workshop_foundry.py",
    }
)
_TEST_FILE = re.compile(r"(\.test\.(ts|tsx|js|jsx|mjs)$)|(^test_.*\.py$)")
#: Wildcards, control characters, and what Windows reads specially: ``:``
#: (drive letters, alternate data streams), ``<>"|``, and 8.3 short names
#: (``SECURI~1``), any of which can name a path the rules below never saw.
_UNSAFE = re.compile(r"[*?\[\]\x00-\x1f:<>\"|]|~\d")


class EnvelopeError(ValueError):
    """Terms that cannot be an envelope, or a request outside one."""


def normalise_path(path: str) -> str:
    """A repo-relative POSIX path, or :class:`EnvelopeError`. Absolute paths,
    drive letters, ``..``, wildcards and control characters are refused."""
    text = str(path or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if not text or _UNSAFE.search(text):
        raise EnvelopeError(f"not a plain repo-relative path: {path!r}")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise EnvelopeError(f"an absolute path is never inside an envelope: {path!r}")
    parts = PurePosixPath(text).parts
    if any(part in ("..", ".") for part in parts):
        raise EnvelopeError(f"a path may not climb: {path!r}")
    # Windows drops a name's trailing dots and spaces: "security." IS
    # "security", so it would slip past the forbidden prefixes.
    if any(part != part.strip() or part.endswith(".") for part in parts):
        raise EnvelopeError(f"a path segment may not end in a dot or a space: {path!r}")
    return "/".join(parts)


def _package_inits(*paths: str) -> frozenset[str]:
    """Every package ``__init__.py`` above *paths*: Python runs each before a
    module of its package, so one GAGOS could change could rebind a fenced
    module's names before any gate reads them (2026-12-13)."""
    inits = set()
    for path in paths:
        parts = path.rstrip("/").split("/")
        for depth in range(1, len(parts)):
            inits.add("/".join(parts[:depth]) + "/__init__.py")
    return frozenset(inits)


#: The packages of every fenced file and folder.
FENCED_PACKAGE_INITS = _package_inits(
    *FORBIDDEN_PREFIXES[:1], *AUTHORITY_PREFIXES, *GATE_FILES, *GATE_SUPPORT
)


def forbidden(path: str) -> bool:
    """True when *path* (normalised) is never inside an envelope: the frozen
    security core, the repository's own control files, GAGOS's data, the
    files that enforce its gates (:data:`GATE_FILES`), the operator's law
    (:data:`AUTHORITY_PREFIXES`), what the gates rely on
    (:data:`GATE_SUPPORT`), the packages above any of these
    (:data:`FENCED_PACKAGE_INITS`), and any ``.env`` file."""
    lowered = path.lower()
    if any(
        lowered.startswith(prefix)
        for prefix in (*FORBIDDEN_PREFIXES, *AUTHORITY_PREFIXES)
    ):
        return True
    if lowered in GATE_FILES or lowered in GATE_SUPPORT:
        return True
    if lowered in FENCED_PACKAGE_INITS:
        return True
    return any(part.startswith(".env") for part in lowered.split("/"))


def is_test_file(path: str) -> bool:
    """A test file: ``*.test.ts(x)``/``.js(x)``/``.mjs``, or ``test_*.py``."""
    return bool(_TEST_FILE.search(PurePosixPath(path).name))


def _folder(folder: str) -> str:
    path = normalise_path(folder).rstrip("/")
    if not path:
        raise EnvelopeError("the repository root is never one folder of an envelope")
    path += "/"
    if forbidden(path):
        raise EnvelopeError(f"never inside an envelope: {folder!r}")
    return path


@dataclass(frozen=True)
class EnvelopeTerms:
    """What the operator signs: folders, kinds of change, missions, hours --
    and, for a standing envelope, days."""

    folders: tuple[str, ...]
    kinds: tuple[str, ...]
    max_missions: int
    hours: int
    delivery: str = DELIVERY
    #: 0 for a day envelope; 1 to :data:`MAX_DAYS` for a standing one, whose
    #: ``max_missions`` is then a cap per UTC day and whose ``hours`` is 24.
    days: int = 0

    @classmethod
    def build(
        cls,
        *,
        folders: list[str] | tuple[str, ...],
        kinds: list[str] | tuple[str, ...],
        max_missions: int,
        hours: int,
        delivery: str = DELIVERY,
        days: int = 0,
    ) -> "EnvelopeTerms":
        """Validated, normalised terms, or :class:`EnvelopeError` saying why."""
        normalised = tuple(sorted({_folder(f) for f in folders}))
        if not normalised:
            raise EnvelopeError("an envelope names at least one folder")
        chosen = tuple(sorted(set(kinds)))
        if not chosen or any(kind not in KINDS for kind in chosen):
            raise EnvelopeError(f"kinds must be some of {', '.join(KINDS)}")
        if isinstance(max_missions, bool) or not isinstance(max_missions, int):
            raise EnvelopeError("max_missions must be a whole number")
        if not 1 <= max_missions <= MAX_MISSIONS:
            raise EnvelopeError(f"max_missions must be 1 to {MAX_MISSIONS}")
        if isinstance(hours, bool) or not isinstance(hours, int):
            raise EnvelopeError("hours must be a whole number")
        if not 1 <= hours <= MAX_HOURS:
            raise EnvelopeError(f"hours must be 1 to {MAX_HOURS}")
        if delivery != DELIVERY:
            raise EnvelopeError(f"delivery is by {DELIVERY} only; merging stays his")
        if isinstance(days, bool) or not isinstance(days, int):
            raise EnvelopeError("days must be a whole number")
        if not 0 <= days <= MAX_DAYS:
            raise EnvelopeError(f"days must be 0 (a day envelope) to {MAX_DAYS}")
        if days and hours != MAX_HOURS:
            raise EnvelopeError(
                f"a standing envelope runs whole days: its hours are {MAX_HOURS}"
            )
        return cls(normalised, chosen, max_missions, hours, delivery, days)

    @property
    def standing(self) -> bool:
        """A standing envelope: whole days, a mission cap per UTC day."""
        return self.days > 0

    @property
    def lifetime_seconds(self) -> int:
        return self.days * DAY_SECONDS if self.standing else self.hours * 3600

    @property
    def total_slots(self) -> int:
        """The most missions the envelope can hold over its whole life."""
        return self.max_missions * self.days if self.standing else self.max_missions

    def as_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "folders": list(self.folders),
            "kinds": list(self.kinds),
            "max_missions": self.max_missions,
            "hours": self.hours,
            "delivery": self.delivery,
        }
        # Only a standing envelope names its days, so every day envelope's
        # payload, and therefore its digest, is the one it was signed with.
        if self.standing:
            payload["days"] = self.days
        return payload

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "EnvelopeTerms":
        return cls.build(**payload)

    def digest(self) -> str:
        return payload_digest(self.as_payload())

    def refusal(self, files: list[str] | tuple[str, ...], kind: str) -> str | None:
        """Why a mission changing *files* as *kind* is outside these terms, or
        None when it is inside them."""
        if kind not in self.kinds:
            return f"the envelope allows {', '.join(self.kinds)}, not {kind!r}"
        if not files:
            return "a mission names at least one file"
        for raw in files:
            try:
                path = normalise_path(raw)
            except EnvelopeError as exc:
                return str(exc)
            if forbidden(path):
                return f"never inside an envelope: {path}"
            if not any(path.lower().startswith(f.lower()) for f in self.folders):
                return f"{path} is outside the envelope's folders"
            if kind == "tests" and not is_test_file(path):
                return f"{path} is not a test file, and the envelope allows tests"
        return None


def slot_digest(
    *,
    envelope_id: str,
    terms_digest: str,
    slot: int,
    mission_id: str,
    kind: str,
    files: list[str] | tuple[str, ...],
) -> str:
    """The digest a mission's approval records for the slot it consumed."""
    return payload_digest(
        {
            "envelope_id": envelope_id,
            "terms_digest": terms_digest,
            "slot": slot,
            "mission_id": mission_id,
            "kind": kind,
            "files": sorted(normalise_path(f) for f in files),
        }
    )


__all__ = [
    "DELIVERY",
    "EnvelopeError",
    "EnvelopeTerms",
    "FORBIDDEN_PREFIXES",
    "GATE_FILES",
    "KINDS",
    "DAY_SECONDS",
    "MAX_DAYS",
    "MAX_HOURS",
    "MAX_MISSIONS",
    "forbidden",
    "is_test_file",
    "normalise_path",
    "slot_digest",
]
