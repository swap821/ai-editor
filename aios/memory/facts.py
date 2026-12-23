"""L3 semantic facts: entity-relation triples with contradiction detection.

Stores ``(subject, predicate, object)`` facts — project entities, user
preferences, codebase facts — and, before committing a new fact, checks for an
existing **active** fact on the same ``(subject, predicate)`` with a *different*
object. A contradiction is **not** silently committed: it is surfaced so the
caller can route it to the Reflection Agent or a human for reconciliation
(Blueprint 5.3 contradiction-detection flow). Exact duplicates are idempotent.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from aios.memory.learning_freeze import assert_learning_permitted
from aios import config
from aios.memory.db import get_connection, init_memory_db
from aios.security.secret_scanner import scan_and_redact
from aios.memory.construction_ledger import record_construction


_TRAVERSE_ROW_LIMIT = 256
_MAX_FANOUT = 32


@dataclass(frozen=True)
class FactWriteResult:
    """Outcome of attempting to write a fact."""

    committed: bool
    fact_id: Optional[int]
    reason: (
        str  # 'committed' | 'already present' | 'reconciled' | 'contradiction' | ...
    )
    conflict_id: Optional[int] = None
    conflict_object: Optional[str] = None


@dataclass(frozen=True)
class WeightedEdge:
    """One edge in a confidence-weighted traversal."""

    subject: str
    predicate: str
    object: str
    depth: int
    confidence: float
    path_confidence: float
    path: str


@dataclass(frozen=True)
class ProposalResult:
    """Outcome of proposing an auto-extracted fact for human review."""

    proposed: bool
    proposal_id: Optional[int]
    reason: str  # 'proposed' | 'already proposed' | 'already known' | ...


class SemanticFacts:
    """CRUD + contradiction-aware writes over the ``semantic_facts`` table."""

    def __init__(self, db_path: Path = config.MEMORY_DB_PATH) -> None:
        record_construction("SemanticFacts")
        self.db_path = db_path

    def find_conflict(
        self,
        subject: str,
        predicate: str,
        obj: str,
        principal_id: Optional[str] = None,
    ) -> Optional[sqlite3.Row]:
        """Return an active fact OF *principal_id* with the same subject+predicate
        but a *different* object (the contradiction), or ``None``. Another
        principal's fact is never a contradiction (plan Phase 4c)."""
        with get_connection(self.db_path) as conn:
            return conn.execute(
                "SELECT * FROM semantic_facts "
                "WHERE subject = ? AND predicate = ? AND object <> ? AND status = 'active' "
                "AND principal_id IS ? "
                "ORDER BY id DESC LIMIT 1",
                (subject, predicate, obj, principal_id),
            ).fetchone()

    def add_fact(
        self,
        subject: str,
        predicate: str,
        obj: str,
        *,
        approved_by: Optional[str] = None,
        confidence: float = 1.0,
        principal_id: Optional[str] = None,
    ) -> FactWriteResult:
        """Commit a fact unless it contradicts an existing active fact.

        Everything below is per principal (plan Phase 4c): *principal_id* is
        part of a fact's identity, so another principal's fact is never a
        contradiction, a duplicate, or a row this write may change.

        - Empty component -> not committed.
        - Same subject+predicate, *different* object -> ``contradiction`` (not
          committed); the caller reconciles (Blueprint 5.3).
        - Exact ``(subject, predicate, object)`` already present -> idempotent,
          returns the existing id.
        - Otherwise -> inserted.
        """
        assert_learning_permitted("facts.add_fact")
        subject = scan_and_redact(subject.strip()).scrubbed
        predicate = scan_and_redact(predicate.strip()).scrubbed
        obj = scan_and_redact(obj.strip()).scrubbed
        approved_by = scan_and_redact((approved_by or "").strip()).scrubbed or None
        if not (subject and predicate and obj):
            return FactWriteResult(False, None, "empty subject/predicate/object")

        with get_connection(self.db_path) as conn:
            # Serialize contradiction check + insert across local workers. Without
            # this transaction, two concurrent writers can both observe no active
            # fact and commit conflicting objects.
            conn.execute("BEGIN IMMEDIATE")
            conflict = conn.execute(
                "SELECT * FROM semantic_facts "
                "WHERE subject = ? AND predicate = ? AND object <> ? AND status = 'active' "
                "AND principal_id IS ? "
                "ORDER BY id DESC LIMIT 1",
                (subject, predicate, obj, principal_id),
            ).fetchone()
            if conflict is not None:
                return FactWriteResult(
                    committed=False,
                    fact_id=None,
                    reason="contradiction",
                    conflict_id=int(conflict["id"]),
                    conflict_object=str(conflict["object"]),
                )
            existing = conn.execute(
                "SELECT id FROM semantic_facts "
                "WHERE subject = ? AND predicate = ? AND object = ? AND status = 'active' "
                "AND principal_id IS ?",
                (subject, predicate, obj, principal_id),
            ).fetchone()
            if existing is not None:
                if approved_by is not None:
                    conn.execute(
                        "UPDATE semantic_facts "
                        "SET approved_by = COALESCE(approved_by, ?), "
                        "    confidence = MAX(confidence, ?) "
                        "WHERE id = ?",
                        (
                            approved_by,
                            max(0.0, min(1.0, confidence)),
                            int(existing["id"]),
                        ),
                    )
                return FactWriteResult(True, int(existing["id"]), "already present")
            cur = conn.execute(
                "INSERT INTO semantic_facts "
                "(subject, predicate, object, approved_by, confidence, principal_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    subject,
                    predicate,
                    obj,
                    approved_by,
                    max(0.0, min(1.0, confidence)),
                    principal_id,
                ),
            )
            return FactWriteResult(True, int(cur.lastrowid), "committed")

    def reconcile(
        self,
        subject: str,
        predicate: str,
        new_obj: str,
        *,
        approved_by: Optional[str] = None,
        principal_id: Optional[str] = None,
    ) -> FactWriteResult:
        """Resolve a contradiction: supersede every active fact OF *principal_id*
        on this subject+predicate and commit *new_obj* as its active fact."""
        assert_learning_permitted("facts.reconcile")
        subject = scan_and_redact(subject.strip()).scrubbed
        predicate = scan_and_redact(predicate.strip()).scrubbed
        new_obj = scan_and_redact(new_obj.strip()).scrubbed
        approved_by = scan_and_redact((approved_by or "").strip()).scrubbed or None
        if not (subject and predicate and new_obj):
            return FactWriteResult(False, None, "empty subject/predicate/object")
        with get_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE semantic_facts SET status = 'superseded' "
                "WHERE subject = ? AND predicate = ? AND status = 'active' "
                "AND principal_id IS ?",
                (subject, predicate, principal_id),
            )
            cur = conn.execute(
                "INSERT INTO semantic_facts "
                "(subject, predicate, object, approved_by, principal_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (subject, predicate, new_obj, approved_by, principal_id),
            )
            return FactWriteResult(True, int(cur.lastrowid), "reconciled")

    def get(self, fact_id: int) -> Optional[sqlite3.Row]:
        """Return the row for *fact_id*, or ``None``."""
        with get_connection(self.db_path) as conn:
            return conn.execute(
                "SELECT * FROM semantic_facts WHERE id = ?", (fact_id,)
            ).fetchone()

    def facts_for(
        self,
        subject: str,
        predicate: Optional[str] = None,
        principal_id: Optional[str] = None,
    ) -> list[sqlite3.Row]:
        """Return active facts of *principal_id* for *subject* (optionally
        filtered by *predicate*)."""
        sql = (
            "SELECT * FROM semantic_facts WHERE subject = ? AND status = 'active' "
            "AND principal_id IS ?"
        )
        params: list[object] = [subject, principal_id]
        if predicate is not None:
            sql += " AND predicate = ?"
            params.append(predicate)
        sql += " ORDER BY id DESC"
        with get_connection(self.db_path) as conn:
            return conn.execute(sql, params).fetchall()

    def neighbors(
        self, subject: str, principal_id: Optional[str] = None
    ) -> list[sqlite3.Row]:
        """Return ACTIVE facts adjacent to *subject* — both outgoing edges
        (where *subject* is the subject) and incoming edges (where *subject* is
        the object). This is the single-hop neighborhood used to enrich a recalled
        fact with its immediate context.

        Example: with facts ``alice --likes--> tea`` and ``bob --knows--> alice``,
        ``neighbors('alice')`` returns both rows.
        """
        subject = (subject or "").strip()
        if not subject:
            return []
        sql = """
        SELECT subject, predicate, object, 'out' AS direction
        FROM semantic_facts
        WHERE subject = ? AND status = 'active' AND principal_id IS ?
        UNION ALL
        SELECT subject, predicate, object, 'in' AS direction
        FROM semantic_facts
        WHERE object = ? AND status = 'active' AND principal_id IS ?
        ORDER BY direction, subject, predicate
        """
        with get_connection(self.db_path) as conn:
            return conn.execute(
                sql, (subject, principal_id, subject, principal_id)
            ).fetchall()

    def traverse(
        self, start: str, max_depth: int = 2, principal_id: Optional[str] = None
    ) -> list[sqlite3.Row]:
        """Walk the ACTIVE fact graph outward from *start*, following
        ``object -> subject`` links up to *max_depth* hops — the multi-hop
        reasoning that single-hop :meth:`facts_for` cannot do.

        Each active fact ``(s, p, o)`` is an edge ``s --p--> o``; the walk
        follows each object as the next subject. Returns rows with the hop
        ``depth`` (1 = directly stated) and a delimiter-bounded ``path``,
        ordered by depth. A path-membership check guards against cycles, and
        *max_depth* is clamped to ``[1, 4]`` (the path string grows with depth,
        so the recursion stays cheap). Example: ``traverse('project')`` can
        surface ``project --uses--> FastAPI --needs--> uvicorn`` at depth 2.

        Uses ``idx_facts_sp (subject, predicate)`` to accelerate each hop's
        ``f.subject = g.object`` join. Pure read; no writes, no security path.
        """
        start = (start or "").strip()
        if not start:
            return []
        depth = max(1, min(int(max_depth), 3))
        sql = """
        WITH RECURSIVE graph(subject, predicate, object, depth, path) AS (
            SELECT subject, predicate, object, 1,
                   '→' || subject || '→' || object || '→'
            FROM semantic_facts
            WHERE subject = :start AND status = 'active'
              AND principal_id IS :principal
              AND rowid IN (
                  SELECT rowid FROM semantic_facts
                  WHERE subject = :start AND status = 'active'
                    AND principal_id IS :principal
                  ORDER BY rowid LIMIT :max_fanout
              )
            UNION ALL
            SELECT f.subject, f.predicate, f.object, g.depth + 1,
                   g.path || f.object || '→'
            FROM semantic_facts f
            JOIN graph g ON f.subject = g.object
            WHERE g.depth < :max_depth
              AND f.status = 'active'
              AND g.path NOT LIKE '%→' || f.object || '→%'
              AND f.principal_id IS :principal
              AND f.rowid IN (
                  SELECT rowid FROM semantic_facts
                  WHERE subject = g.object AND status = 'active'
                    AND principal_id IS :principal
                  ORDER BY rowid LIMIT :max_fanout
              )
        )
        SELECT subject, predicate, object, depth, path
        FROM graph
        ORDER BY depth, subject, predicate
        LIMIT :row_limit
        """
        with get_connection(self.db_path) as conn:
            return conn.execute(
                sql,
                {
                    "start": start,
                    "max_depth": depth,
                    "row_limit": _TRAVERSE_ROW_LIMIT,
                    "max_fanout": _MAX_FANOUT,
                    "principal": principal_id,
                },
            ).fetchall()

    def traverse_weighted(
        self,
        start: str,
        max_depth: int = 3,
        *,
        min_path_confidence: float = 0.1,
        decay: float = 0.85,
        principal_id: Optional[str] = None,
    ) -> list[WeightedEdge]:
        """Walk the ACTIVE fact graph with confidence decay per hop.

        Like traverse(), but each hop's contribution decays by *decay*
        starting at depth 2. A direct fact (depth 1) at confidence 1.0
        stays 1.0. A 2-hop path decays to 0.85. A 3-hop path to ~0.72.
        Paths below *min_path_confidence* are pruned.
        """
        start = (start or "").strip()
        if not start:
            return []
        depth = max(1, min(int(max_depth), 3))
        sql = """
        WITH RECURSIVE graph(
            subject, predicate, object, depth, path,
            edge_confidence, path_confidence
        ) AS (
            SELECT subject, predicate, object, 1,
                   '→' || subject || '→' || object || '→',
                   COALESCE(confidence, 1.0),
                   COALESCE(confidence, 1.0)
            FROM semantic_facts
            WHERE subject = :start AND status = 'active'
              AND principal_id IS :principal
              AND rowid IN (
                  SELECT rowid FROM semantic_facts
                  WHERE subject = :start AND status = 'active'
                    AND principal_id IS :principal
                  ORDER BY rowid LIMIT :max_fanout
              )
            UNION ALL
            SELECT f.subject, f.predicate, f.object, g.depth + 1,
                   g.path || f.object || '→',
                   COALESCE(f.confidence, 1.0),
                   g.path_confidence * COALESCE(f.confidence, 1.0) * :decay
            FROM semantic_facts f
            JOIN graph g ON f.subject = g.object
            WHERE g.depth < :max_depth
              AND f.status = 'active'
              AND g.path NOT LIKE '%→' || f.object || '→%'
              AND g.path_confidence * COALESCE(f.confidence, 1.0) * :decay >= :min_conf
              AND f.principal_id IS :principal
              AND f.rowid IN (
                  SELECT rowid FROM semantic_facts
                  WHERE subject = g.object AND status = 'active'
                    AND principal_id IS :principal
                  ORDER BY rowid LIMIT :max_fanout
              )
        )
        SELECT subject, predicate, object, depth, path,
               edge_confidence, path_confidence
        FROM graph
        ORDER BY path_confidence DESC, depth ASC
        LIMIT :row_limit
        """
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                sql,
                {
                    "start": start,
                    "max_depth": depth,
                    "decay": decay,
                    "min_conf": min_path_confidence,
                    "row_limit": _TRAVERSE_ROW_LIMIT,
                    "max_fanout": _MAX_FANOUT,
                    "principal": principal_id,
                },
            ).fetchall()
        return [
            WeightedEdge(
                subject=str(row["subject"]),
                predicate=str(row["predicate"]),
                object=str(row["object"]),
                depth=int(row["depth"]),
                confidence=float(row["edge_confidence"]),
                path_confidence=float(row["path_confidence"]),
                path=str(row["path"]),
            )
            for row in rows
        ]

    def search(
        self, query: str, principal_id: Optional[str] = None
    ) -> list[sqlite3.Row]:
        """Return ACTIVE facts whose subject or object contains a token from *query*.

        This is a simple, deterministic token match (case-insensitive)
        intended for prompt-time recall. It is NOT semantic search; the semantic
        memory layer covers that. Tokens shorter than 3 characters are ignored
        to avoid noise. Returns deduplicated rows ordered by id DESC.
        """
        query = (query or "").strip().lower()
        tokens = [t for t in set(query.split()) if len(t) >= 3]
        if not tokens:
            return []
        # Build a dynamic OR clause matching any token against subject/object.
        conditions = " OR ".join(
            "(lower(subject) LIKE '%' || ? || '%' OR lower(object) LIKE '%' || ? || '%')"
            for _ in tokens
        )
        params: list[object] = [principal_id]
        for token in tokens:
            params.extend([token, token])
        sql = f"""
        SELECT MAX(id) AS id, subject, predicate, object
        FROM semantic_facts
        WHERE status = 'active'
          AND principal_id IS ?
          AND ({conditions})
        GROUP BY subject, predicate, object
        ORDER BY MAX(id) DESC
        """
        with get_connection(self.db_path) as conn:
            return conn.execute(sql, params).fetchall()

    # ── Auto-extracted proposals (supervised memory formation) ────────────────
    #
    # Proposals live in ``fact_proposals`` — a separate table no recall path
    # reads — so an unreviewed candidate is structurally incapable of reaching
    # a prompt. Only a named human approval moves knowledge across the boundary,
    # and it moves through the same contradiction-aware ``add_fact`` gate.

    def propose(
        self,
        subject: str,
        predicate: str,
        obj: str,
        *,
        source: str = "auto-extract",
        principal_id: Optional[str] = None,
    ) -> ProposalResult:
        """Queue a fact candidate for human review; never enters recall.

        Idempotent: an identical active fact ('already known') or identical
        pending proposal ('already proposed') creates no new row.
        """
        assert_learning_permitted("facts.propose")
        subject = scan_and_redact(subject.strip()).scrubbed
        predicate = scan_and_redact(predicate.strip()).scrubbed
        obj = scan_and_redact(obj.strip()).scrubbed
        source = scan_and_redact((source or "").strip()).scrubbed or "auto-extract"
        if not (subject and predicate and obj):
            return ProposalResult(False, None, "empty subject/predicate/object")
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                "SELECT id FROM semantic_facts "
                "WHERE subject = ? AND predicate = ? AND object = ? AND status = 'active' "
                "AND principal_id IS ?",
                (subject, predicate, obj, principal_id),
            ).fetchone()
            if active is not None:
                return ProposalResult(False, None, "already known")
            pending = conn.execute(
                "SELECT id FROM fact_proposals "
                "WHERE subject = ? AND predicate = ? AND object = ? AND status = 'pending' "
                "AND principal_id IS ?",
                (subject, predicate, obj, principal_id),
            ).fetchone()
            if pending is not None:
                return ProposalResult(False, int(pending["id"]), "already proposed")
            cur = conn.execute(
                "INSERT INTO fact_proposals "
                "(subject, predicate, object, source, principal_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (subject, predicate, obj, source, principal_id),
            )
            return ProposalResult(True, int(cur.lastrowid), "proposed")

    def pending_proposals(
        self, limit: int = 100, principal_id: Optional[str] = None
    ) -> list[sqlite3.Row]:
        """Return *principal_id*'s pending fact proposals, newest first."""
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            return conn.execute(
                "SELECT * FROM fact_proposals WHERE status = 'pending' "
                "AND principal_id IS ? ORDER BY id DESC LIMIT ?",
                (principal_id, max(1, int(limit))),
            ).fetchall()

    def approve_proposal(
        self,
        proposal_id: int,
        *,
        approved_by: str,
        principal_id: Optional[str] = None,
    ) -> FactWriteResult:
        """Promote one pending proposal THROUGH the contradiction-aware write.

        A contradiction is returned, not committed, and the proposal stays
        pending for an explicit human ``reconcile``. Idempotent under retries:
        if the fact already landed, the proposal is still marked approved.
        """
        assert_learning_permitted("facts.approve_proposal")
        approver = (approved_by or "").strip()
        if not approver:
            return FactWriteResult(False, None, "approver required")
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM fact_proposals WHERE id = ?", (int(proposal_id),)
            ).fetchone()
        if row is None or str(row["status"]) != "pending":
            return FactWriteResult(False, None, "not pending")
        if row["principal_id"] != principal_id:
            # Plan Phase 4c: a principal approves only its own proposals, and the
            # fact belongs to that principal.
            return FactWriteResult(False, None, "another principal's proposal")
        result = self.add_fact(
            str(row["subject"]),
            str(row["predicate"]),
            str(row["object"]),
            approved_by=approver,
            principal_id=principal_id,
        )
        if result.committed:
            with get_connection(self.db_path) as conn:
                conn.execute(
                    "UPDATE fact_proposals SET status = 'approved', resolved_by = ?, "
                    "resolved_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'",
                    (approver, int(proposal_id)),
                )
        return result

    def reject_proposal(
        self,
        proposal_id: int,
        *,
        rejected_by: str,
        principal_id: Optional[str] = None,
    ) -> bool:
        """Resolve *principal_id*'s pending proposal as rejected; ``False`` if
        it is not pending or not theirs."""
        assert_learning_permitted("facts.reject_proposal")
        resolver = (rejected_by or "").strip()
        if not resolver:
            return False
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE fact_proposals SET status = 'rejected', resolved_by = ?, "
                "resolved_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending' "
                "AND principal_id IS ?",
                (resolver, int(proposal_id), principal_id),
            )
            return cur.rowcount == 1

    def strengthen_or_propose(
        self,
        subject: str,
        predicate: str,
        obj: str,
        *,
        source: str = "auto-extract",
        principal_id: Optional[str] = None,
    ) -> ProposalResult:
        """Propose a fact OR strengthen confidence if already approved.

        - Already-approved exact match: bump confidence by 0.05 (cap 1.0),
          return ``ProposalResult(False, None, 'strengthened')``.
        - Already pending: no-op, return 'already proposed'.
        - Novel: insert a new proposal for human review.
        """
        assert_learning_permitted("facts.strengthen_or_propose")
        subject_clean = scan_and_redact(subject.strip()).scrubbed
        predicate_clean = scan_and_redact(predicate.strip()).scrubbed
        obj_clean = scan_and_redact(obj.strip()).scrubbed
        if not (subject_clean and predicate_clean and obj_clean):
            return ProposalResult(False, None, "empty subject/predicate/object")
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                "SELECT id, confidence FROM semantic_facts "
                "WHERE subject = ? AND predicate = ? AND object = ? AND status = 'active' "
                "AND principal_id IS ?",
                (subject_clean, predicate_clean, obj_clean, principal_id),
            ).fetchone()
            if active is not None:
                new_conf = min(1.0, float(active["confidence"]) + 0.05)
                conn.execute(
                    "UPDATE semantic_facts SET confidence = ? WHERE id = ?",
                    (round(new_conf, 3), int(active["id"])),
                )
                return ProposalResult(False, None, "strengthened")
            pending = conn.execute(
                "SELECT id FROM fact_proposals "
                "WHERE subject = ? AND predicate = ? AND object = ? AND status = 'pending' "
                "AND principal_id IS ?",
                (subject_clean, predicate_clean, obj_clean, principal_id),
            ).fetchone()
            if pending is not None:
                return ProposalResult(False, int(pending["id"]), "already proposed")
            cur = conn.execute(
                "INSERT INTO fact_proposals "
                "(subject, predicate, object, source, principal_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    subject_clean,
                    predicate_clean,
                    obj_clean,
                    scan_and_redact((source or "").strip()).scrubbed or "auto-extract",
                    principal_id,
                ),
            )
            return ProposalResult(True, int(cur.lastrowid), "proposed")
