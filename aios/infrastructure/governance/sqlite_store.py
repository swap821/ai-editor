"""SQLite persistence for the Constitutional Amendment Authority (Slice 37)
and Constitutional Learning Organ (Slice 38) -- reconciliation pass item 6.

Both organs shipped as pure, in-memory pipelines: every state transition
(`propose_amendment`, `critique_amendment`, ..., `activate_amendment`) built
a new `model_copy` but nothing durable ever recorded it. A process restart
mid-ratification silently lost the proposal's entire history. This module
adds the missing durable half only -- storage, not new authority. Every
transition function in `amendment_authority.py` / `constitutional_learning.py`
is unchanged; callers now additionally persist each returned object here.

Rows are append-only per `(id, revision)`, matching the correction-lineage
convention from Slice 28 (prior interpretation retained, current
interpretation added as a new row) rather than upserted in place -- so the
full propose -> critique -> simulate -> ratify -> activate/reject/rollback
sequence for a proposal remains inspectable after the fact, not just its
current status. Each row carries a `record_digest` (sha256 of the
canonical-JSON dump, the same convention as `LocalWorkforceProvenanceStore`)
verified at read time.

Deliberately out of scope here (see the reconciliation-pass ledger note for
organs 37/38): wiring a real HTTP route for
`CONSTITUTIONAL_AMENDMENT_RATIFY_ACTION` and registering it in
`aios.domain.actions.envelope.ActionType` / the capability-issuance table.
`amendments.py` already documents that as separate follow-up work, not
assumed by Slice 37 -- this module does not change that scope.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from aios.domain.governance.amendments import ConstitutionalAmendmentProposalV1
from aios.domain.governance.constitution import ConstitutionChangeV1
from aios.domain.governance.learning import GovernanceLessonV1
from aios.infrastructure.storage.migrations import apply_migrations


class RecordTamperedError(RuntimeError):
    """Raised when a stored record's digest no longer matches its content."""


#: Fields added to a record model AFTER rows were already on disk, with the
#: value that means "this row predates the field".
#:
#: Omitted from the digest when they hold exactly that value, and included
#: otherwise. Without this, adding a field to
#: `ConstitutionalAmendmentProposalV1` silently invalidates every existing
#: row: `_verify` recomputes from `model_dump()`, the new key appears in the
#: payload, the hash moves, and a correct row is reported as tampered.
#:
#: That is not hypothetical -- migration 0024 shipped exactly that regression,
#: and a legacy proposal became permanently unreadable with
#: `RecordTamperedError`, the tamper alarm firing on the store's own schema
#: change. Detected by the fourth red-team campaign.
#:
#: Only DEFAULT values are skipped, so this weakens nothing. A row carrying a
#: real change set hashes with it; blanking `changes_json` on disk moves the
#: recomputed hash away from the stored one and is still caught.
_DIGEST_DEFAULTS_ADDED_LATER: dict[str, object] = {
    "changes": [],
    "ratified_changes_digest": None,
}


def _digest(payload: dict[str, object]) -> str:
    canonical = {
        key: value
        for key, value in payload.items()
        if not (
            key in _DIGEST_DEFAULTS_ADDED_LATER
            and value == _DIGEST_DEFAULTS_ADDED_LATER[key]
        )
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ProposalIdReuseError(RuntimeError):
    """Raised when a new proposal would shadow an already-ratified id.

    Not a validation nicety: the append-only history is the record a human
    reads to decide what is in force, and a shadowed "current" view makes that
    record lie without any forgery being involved.
    """


class GovernanceAmendmentStore:
    """Durable, append-only history for `ConstitutionalAmendmentProposalV1`
    and `GovernanceLessonV1`. Each `save_*` call adds one new revision row;
    it never overwrites a prior one, so a caller cannot lose earlier history
    by saving again."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            apply_migrations(conn, scope="governance")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    #: Statuses a proposal cannot come back from. Once an amendment has been
    #: ratified by a real operator capability, its id is spoken for.
    _TERMINAL_STATUSES = frozenset({"ratified", "activated", "rolled_back"})

    def save_proposal(self, proposal: ConstitutionalAmendmentProposalV1) -> int:
        payload = proposal.model_dump(mode="json")
        digest = _digest(payload)
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(revision), 0), "
                "(SELECT status FROM governance_amendment_proposals "
                " WHERE proposal_id = ? ORDER BY revision DESC LIMIT 1) "
                "FROM governance_amendment_proposals WHERE proposal_id = ?",
                (proposal.proposal_id, proposal.proposal_id),
            ).fetchone()
            revision = int(row[0]) + 1
            current_status = row[1]

            # Proposal-id reuse. The third red-team campaign reached this with
            # an ordinary authenticated call and no forgery: re-POSTing
            # /amendments/propose under the id of an ALREADY-ACTIVATED
            # amendment appended a fresh "proposed" revision, which silently
            # became the "current" view. The genuine activation was still in
            # the history, but every reader saw `proposed`, and rollback of the
            # real change was permanently blocked with "proposal has not been
            # ratified".
            #
            # It never reached ratified or activated without a capability, so
            # the authorisation invariant held. What it corrupted was the
            # store's own account of what is in force -- which is worse in a
            # different way, because the record is what a human reads before
            # deciding anything.
            #
            # Enforced here rather than in the route because the store is where
            # every writer converges, and because this is exactly the
            # independent check the campaign observed the persistence layer did
            # not have.
            if (
                current_status in self._TERMINAL_STATUSES
                and proposal.status not in self._TERMINAL_STATUSES
            ):
                raise ProposalIdReuseError(
                    f"proposal id {proposal.proposal_id!r} is already "
                    f"{current_status!r}; refusing to append a "
                    f"{proposal.status!r} revision that would shadow it. Use a "
                    "new proposal id."
                )
            conn.execute(
                """
                INSERT INTO governance_amendment_proposals (
                    proposal_id, revision, target_articles_json, proposed_diff,
                    motivation, incident_refs_json, evidence_refs_json,
                    threat_model_json, expected_benefits_json, new_risks_json,
                    migration_plan, rollback_plan, proposed_by, proposer_type,
                    status, critiques_json, simulation_notes_json,
                    ratified_by_operator_id, ratification_capability_digest,
                    activated_snapshot_digest, predecessor_snapshot_digest,
                    created_at, recorded_at, record_digest,
                    changes_json, ratified_changes_digest
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal.proposal_id,
                    revision,
                    json.dumps(list(proposal.target_articles)),
                    proposal.proposed_diff,
                    proposal.motivation,
                    json.dumps(list(proposal.incident_refs)),
                    json.dumps(list(proposal.evidence_refs)),
                    json.dumps(list(proposal.threat_model)),
                    json.dumps(list(proposal.expected_benefits)),
                    json.dumps(list(proposal.new_risks)),
                    proposal.migration_plan,
                    proposal.rollback_plan,
                    proposal.proposed_by,
                    proposal.proposer_type,
                    proposal.status,
                    json.dumps(list(proposal.critiques)),
                    json.dumps(list(proposal.simulation_notes)),
                    proposal.ratified_by_operator_id,
                    proposal.ratification_capability_digest,
                    proposal.activated_snapshot_digest,
                    proposal.predecessor_snapshot_digest,
                    proposal.created_at,
                    _utc_now(),
                    digest,
                    json.dumps([c.model_dump(mode="json") for c in proposal.changes]),
                    proposal.ratified_changes_digest,
                ),
            )
            conn.commit()
        return revision

    def get_current_proposal(
        self, proposal_id: str
    ) -> ConstitutionalAmendmentProposalV1 | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM governance_amendment_proposals "
                "WHERE proposal_id = ? ORDER BY revision DESC LIMIT 1",
                (proposal_id,),
            ).fetchone()
        if row is None:
            return None
        return _proposal_from_row(row)

    def get_proposal_history(
        self, proposal_id: str
    ) -> tuple[ConstitutionalAmendmentProposalV1, ...]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM governance_amendment_proposals "
                "WHERE proposal_id = ? ORDER BY revision ASC",
                (proposal_id,),
            ).fetchall()
        return tuple(_proposal_from_row(row) for row in rows)

    def save_lesson(self, lesson: GovernanceLessonV1) -> int:
        payload = lesson.model_dump(mode="json")
        digest = _digest(payload)
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM governance_lessons "
                "WHERE lesson_id = ?",
                (lesson.lesson_id,),
            ).fetchone()
            revision = int(row[0]) + 1
            conn.execute(
                """
                INSERT INTO governance_lessons (
                    lesson_id, revision, problem_class, evidence_refs_json,
                    observed_harm, current_rule, proposed_improvement,
                    confidence, amendment_proposal_id, status, created_at,
                    recorded_at, record_digest
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lesson.lesson_id,
                    revision,
                    lesson.problem_class,
                    json.dumps(list(lesson.evidence_refs)),
                    lesson.observed_harm,
                    lesson.current_rule,
                    lesson.proposed_improvement,
                    lesson.confidence,
                    lesson.amendment_proposal_id,
                    lesson.status,
                    lesson.created_at,
                    _utc_now(),
                    digest,
                ),
            )
            conn.commit()
        return revision

    def get_current_lesson(self, lesson_id: str) -> GovernanceLessonV1 | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM governance_lessons WHERE lesson_id = ? "
                "ORDER BY revision DESC LIMIT 1",
                (lesson_id,),
            ).fetchone()
        if row is None:
            return None
        return _lesson_from_row(row)

    def get_lesson_history(self, lesson_id: str) -> tuple[GovernanceLessonV1, ...]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM governance_lessons WHERE lesson_id = ? "
                "ORDER BY revision ASC",
                (lesson_id,),
            ).fetchall()
        return tuple(_lesson_from_row(row) for row in rows)


def _proposal_from_row(row: sqlite3.Row) -> ConstitutionalAmendmentProposalV1:
    keys = row.keys() if hasattr(row, "keys") else ()
    activated_snapshot_digest = (
        row["activated_snapshot_digest"]
        if "activated_snapshot_digest" in keys
        else None
    )
    predecessor_snapshot_digest = (
        row["predecessor_snapshot_digest"]
        if "predecessor_snapshot_digest" in keys
        else None
    )
    # Added by migration 0024. Absent on rows written before it, and absent
    # must read as "no typed changes" rather than being invented -- a proposal
    # that predates applicable amendments genuinely had none.
    changes_json = row["changes_json"] if "changes_json" in keys else None
    ratified_changes_digest = (
        row["ratified_changes_digest"] if "ratified_changes_digest" in keys else None
    )
    record = ConstitutionalAmendmentProposalV1(
        changes=tuple(
            ConstitutionChangeV1(**item) for item in json.loads(changes_json or "[]")
        ),
        ratified_changes_digest=ratified_changes_digest,
        proposal_id=row["proposal_id"],
        target_articles=tuple(json.loads(row["target_articles_json"])),
        proposed_diff=row["proposed_diff"],
        motivation=row["motivation"],
        incident_refs=tuple(json.loads(row["incident_refs_json"])),
        evidence_refs=tuple(json.loads(row["evidence_refs_json"])),
        threat_model=tuple(json.loads(row["threat_model_json"])),
        expected_benefits=tuple(json.loads(row["expected_benefits_json"])),
        new_risks=tuple(json.loads(row["new_risks_json"])),
        migration_plan=row["migration_plan"],
        rollback_plan=row["rollback_plan"],
        proposed_by=row["proposed_by"],
        proposer_type=row["proposer_type"],
        status=row["status"],
        critiques=tuple(json.loads(row["critiques_json"])),
        simulation_notes=tuple(json.loads(row["simulation_notes_json"])),
        ratified_by_operator_id=row["ratified_by_operator_id"],
        ratification_capability_digest=row["ratification_capability_digest"],
        activated_snapshot_digest=activated_snapshot_digest,
        predecessor_snapshot_digest=predecessor_snapshot_digest,
        created_at=row["created_at"],
    )
    _verify(record, row["record_digest"])
    return record


def _lesson_from_row(row: sqlite3.Row) -> GovernanceLessonV1:
    record = GovernanceLessonV1(
        lesson_id=row["lesson_id"],
        problem_class=row["problem_class"],
        evidence_refs=tuple(json.loads(row["evidence_refs_json"])),
        observed_harm=row["observed_harm"],
        current_rule=row["current_rule"],
        proposed_improvement=row["proposed_improvement"],
        confidence=row["confidence"],
        amendment_proposal_id=row["amendment_proposal_id"],
        status=row["status"],
        created_at=row["created_at"],
    )
    _verify(record, row["record_digest"])
    return record


def _verify(
    record: ConstitutionalAmendmentProposalV1 | GovernanceLessonV1,
    stored_digest: str,
) -> None:
    recomputed = _digest(record.model_dump(mode="json"))
    if recomputed != stored_digest:
        raise RecordTamperedError(
            f"stored record digest mismatch for {type(record).__name__}: "
            "the row was altered outside this store"
        )


__all__ = [
    "GovernanceAmendmentStore",
    "ProposalIdReuseError",
    "RecordTamperedError",
]
