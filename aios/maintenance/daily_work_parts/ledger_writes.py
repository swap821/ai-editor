"""DailyLedger, part one: what it records."""

from __future__ import annotations

from typing import TYPE_CHECKING
import json
import sqlite3
import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from aios.maintenance import daily_work as _dw

if TYPE_CHECKING:
    from aios.maintenance.daily_work import Finding, StaticVerdict


class _LedgerWrites:
    """What DailyLedger records: proposals, reviews, deliveries, the day's claims."""

    #: How the refusal of a proposal that was set aside ends.
    _SET_ASIDE = " (set aside: the task was written once more)"

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(_dw._SCHEMA)
            # Additive migrations for a ledger created by an earlier version.
            have = {r["name"] for r in db.execute("PRAGMA table_info(proposals)")}
            if "facts" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN facts TEXT")
            if "sandbox" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN sandbox TEXT")
            # The council's advisory word on a proposal's tests (2026-11-10).
            if "prescreen" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN prescreen TEXT")
            # D15 (2026-11-11): the proposal's arm, the playbook entries its
            # writer was shown, how many were active, and whether they were
            # credited with its outcome.
            if "arm" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN arm TEXT")
            if "playbook_seen" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN playbook_seen TEXT")
            if "playbook_active" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN playbook_active INTEGER")
            if "credited" not in have:
                db.execute(
                    "ALTER TABLE proposals ADD COLUMN credited INTEGER NOT NULL DEFAULT 0"
                )
            # A task over several files records one proposal per file, grouped.
            if "group_id" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN group_id TEXT")
            # A crew's change may create or delete a file (2026-11-11): NULL is
            # an edit, else "create" (base text empty) or "delete" (new text
            # empty).
            if "op" not in have:
                db.execute("ALTER TABLE proposals ADD COLUMN op TEXT")
            task_cols = {r["name"] for r in db.execute("PRAGMA table_info(tasks)")}
            if "also" not in task_cols:
                db.execute(
                    "ALTER TABLE tasks ADD COLUMN also TEXT NOT NULL DEFAULT '[]'"
                )
            # A day an earlier version recorded as run keeps its claim.
            db.execute(
                "INSERT OR IGNORE INTO day_claims SELECT day, updated_at FROM days "
                "WHERE status = 'ran'"
            )

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=_dw.LEDGER_BUSY_TIMEOUT_S)
        db.row_factory = sqlite3.Row
        return db

    # writes
    def record_proposal(
        self,
        finding: Finding,
        *,
        base_text: str,
        base_commit: str,
        model: str,
        new_text: str | None,
        verdict: StaticVerdict | None,
        refusal: str | None = None,
        day: str | None = None,
        facts: Sequence[str] = (),
        group_id: str | None = None,
        arm: str | None = None,
        playbook_seen: Sequence[str] = (),
        playbook_active: int = 0,
        op: str | None = None,
    ) -> str:
        """*group_id*: the task whose several files this proposal is one of;
        the group is tested, reviewed and delivered together. *arm*,
        *playbook_seen* and *playbook_active*: D15's record (the finding's arm,
        the entries its writer was shown, how many were active). *op*: None for
        an edit, :data:`OP_CREATE` (its *base_text* is empty) or
        :data:`OP_DELETE` (its *new_text* is empty)."""
        if op not in (None, _dw.OP_CREATE, _dw.OP_DELETE):
            raise ValueError(f"unknown proposal op: {op!r}")
        if op == _dw.OP_DELETE and new_text not in (None, ""):
            raise ValueError("a deletion's new text is empty")
        if op == _dw.OP_CREATE and base_text:
            raise ValueError("a new file has no base text")
        proposal_id = f"gd-{uuid.uuid4().hex[:10]}"
        passed = verdict is not None and verdict.passed and refusal is None
        reason = refusal or (None if passed else (verdict.reason if verdict else None))
        # A new test's base is its module, kept for the reviewers; its diff is
        # the whole new file.
        diff = (
            _dw.unified_diff(
                finding.rel,
                "" if finding.rule == _dw.MISSING_TEST else base_text,
                new_text,
            )
            if new_text is not None
            else None
        )
        with self._db() as db:
            db.execute(
                "INSERT INTO proposals (proposal_id, day, created_at, rel, rule, "
                "warnings, base_digest, base_commit, base_text, model, status, "
                "refusal, new_text, new_digest, diff, changed_lines, facts, group_id, "
                "arm, playbook_seen, playbook_active, op) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    proposal_id,
                    day or datetime.now(timezone.utc).date().isoformat(),
                    _dw._now(),
                    finding.rel,
                    finding.rule,
                    json.dumps(finding.warnings),
                    _dw.digest(base_text),
                    base_commit,
                    base_text,
                    model,
                    "proposed" if passed else "refused",
                    reason,
                    new_text,
                    _dw.digest(new_text) if new_text is not None else None,
                    diff,
                    verdict.changed_lines if verdict else None,
                    json.dumps(list(facts)),
                    group_id,
                    arm,
                    json.dumps(list(playbook_seen)),
                    int(playbook_active),
                    op,
                ),
            )
        return proposal_id

    def group_members(self, group_id: str) -> list[dict]:
        """The proposals of one task over several files, in the order recorded:
        every attempt at it (each run of the task shares its one group)."""
        with self._db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM proposals WHERE group_id = ? "
                    "ORDER BY created_at, rowid",
                    (group_id,),
                )
            ]

    def current_members(self, group_id: str) -> list[dict]:
        """The task as it now stands: for each of its files, the newest
        proposal, in the order recorded. What is tested, reviewed and
        delivered together; an earlier attempt at a file is history
        (:meth:`group_members`). 2026-12-14: gt-f493b8d54f's second run had
        both its files accepted, and delivery waited, for ever, on the first
        run's refusal of one of them (a usage limit, not the change). A change
        :meth:`set_aside` is history too, also where the next one leaves its
        file alone (2026-12-27)."""
        newest: dict[str, dict] = {}
        for m in self.group_members(group_id):
            if (m["refusal"] or "").endswith(self._SET_ASIDE):
                continue
            newest.pop(m["rel"], None)
            newest[m["rel"]] = m
        return list(newest.values())

    def resettle(self) -> list[str]:
        """Proposals awaiting review that the reviews already recorded now
        decide, under today's required reviewers; returns them. When Codex left
        the chain (2026-11-02), proposals Claude Code had accepted were still
        waiting for Codex, and no new review would ever touch them again."""
        moved = []
        with self._db() as db:
            for row in db.execute(
                "SELECT proposal_id FROM proposals WHERE status = 'proposed'"
            ).fetchall():
                verdicts = {
                    r["reviewer"]: r["verdict"]
                    for r in db.execute(
                        "SELECT reviewer, verdict FROM reviews WHERE proposal_id = ?",
                        (row["proposal_id"],),
                    )
                }
                if "reject" in verdicts.values():
                    status = "rejected"
                elif all(verdicts.get(r) == "accept" for r in _dw.REQUIRED_REVIEWERS):
                    status = "accepted"
                else:
                    continue
                db.execute(
                    "UPDATE proposals SET status = ? WHERE proposal_id = ?",
                    (status, row["proposal_id"]),
                )
                moved.append(row["proposal_id"])
        return moved

    def record_review(
        self, proposal_id: str, reviewer: str, *, model: str, verdict: str, reason: str
    ) -> str:
        """Record one reviewer's verdict; returns the proposal's new status."""
        if reviewer not in _dw.REVIEWERS:
            raise ValueError(f"unknown reviewer {reviewer!r}")
        if verdict not in ("accept", "reject"):
            raise ValueError(f"unknown verdict {verdict!r}")
        with self._db() as db:
            row = db.execute(
                "SELECT status FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            if row is None:
                raise KeyError(proposal_id)
            if row["status"] not in ("proposed", "accepted", "rejected"):
                raise ValueError(f"{proposal_id} is {row['status']}, not reviewable")
            db.execute(
                "INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
                (proposal_id, reviewer, model, verdict, reason, _dw._now()),
            )
            verdicts = {
                r["reviewer"]: r["verdict"]
                for r in db.execute(
                    "SELECT reviewer, verdict FROM reviews WHERE proposal_id = ?",
                    (proposal_id,),
                )
            }
            if "reject" in verdicts.values():
                status = "rejected"
            elif all(verdicts.get(r) == "accept" for r in _dw.REQUIRED_REVIEWERS):
                status = "accepted"
            else:
                status = "proposed"
            db.execute(
                "UPDATE proposals SET status = ? WHERE proposal_id = ?",
                (status, proposal_id),
            )
        return status

    def record_delivery(
        self,
        proposal_id: str,
        *,
        branch: str,
        outcome: str,
        commit_sha: str | None = None,
        pr_url: str | None = None,
    ) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?,?,?)",
                (proposal_id, branch, commit_sha, pr_url, outcome, _dw._now()),
            )
            db.execute(
                "UPDATE proposals SET status = ? WHERE proposal_id = ?",
                (
                    outcome
                    if outcome in ("committed", "delivered", "stale")
                    else "failed",
                    proposal_id,
                ),
            )

    def set_pr(self, proposal_ids: Iterable[str], pr_url: str) -> None:
        """The PR exists: only now are its changes delivered (Codex's review
        of #566: a failed push must not leave work marked delivered)."""
        ids = list(proposal_ids)
        with self._db() as db:
            db.executemany(
                "UPDATE deliveries SET pr_url = ?, outcome = 'delivered' WHERE proposal_id = ?",
                [(pr_url, pid) for pid in ids],
            )
            db.executemany(
                "UPDATE proposals SET status = 'delivered' WHERE proposal_id = ?",
                [(pid,) for pid in ids],
            )

    def pending_publication(self) -> dict[str, list[str]]:
        """Committed work whose push or PR is not confirmed, by branch."""
        out: dict[str, list[str]] = {}
        with self._db() as db:
            for row in db.execute(
                "SELECT d.branch, d.proposal_id FROM deliveries d JOIN proposals p "
                "ON p.proposal_id = d.proposal_id WHERE p.status = 'committed' "
                "ORDER BY d.created_at"
            ):
                out.setdefault(row["branch"], []).append(row["proposal_id"])
        return out

    def commit_of(self, proposal_id: str) -> str | None:
        """The commit a delivery made for *proposal_id*, if any."""
        with self._db() as db:
            row = db.execute(
                "SELECT commit_sha FROM deliveries WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
        return row["commit_sha"] if row else None

    def delivery_branches(self) -> set[str]:
        """Every branch a delivery committed to: such a branch never takes
        later work (its PR may already be merged or closed)."""
        with self._db() as db:
            return {
                r["branch"]
                for r in db.execute(
                    "SELECT DISTINCT branch FROM deliveries WHERE commit_sha IS NOT NULL"
                )
            }

    def refuse(self, proposal_id: str, reason: str) -> None:
        """Refuse a proposal after the fact (it cannot be shown to the
        reviewers without exposing what may not leave the machine)."""
        with self._db() as db:
            db.execute(
                "UPDATE proposals SET status = 'refused', refusal = ? WHERE proposal_id = ?",
                (reason, proposal_id),
            )

    def set_aside(self, proposal_id: str, why: str) -> None:
        """Refuse a proposal whose task is written once more: *why*, and that it
        is no part of the task as it now stands (:meth:`current_members`)."""
        self.refuse(proposal_id, why + self._SET_ASIDE)

    def set_aside_for(self, task_id: str) -> list[str]:
        """Why earlier changes of a task over several files were :meth:`set_aside`."""
        noes = [m["refusal"] or "" for m in self.group_members(task_id)]
        ours = [n for n in noes if n.endswith(self._SET_ASIDE)]
        return list(dict.fromkeys(n.removesuffix(self._SET_ASIDE) for n in ours))

    def record_sandbox(
        self, proposal_id: str, verdict: str, *, refusal: str | None = None
    ) -> None:
        """What the proposal's tests did in the sandbox (a
        :class:`~aios.maintenance.sandbox_tests.SandboxVerdict` as JSON); a
        *refusal* when they show the proposal broke what passes without it."""
        with self._db() as db:
            db.execute(
                "UPDATE proposals SET sandbox = ? WHERE proposal_id = ?",
                (verdict, proposal_id),
            )
            if refusal is not None:
                db.execute(
                    "UPDATE proposals SET status = 'refused', refusal = ? "
                    "WHERE proposal_id = ? AND status = 'proposed'",
                    (refusal, proposal_id),
                )

    def park_change(
        self,
        task_id: str,
        proposal_ids: Sequence[str],
        *,
        base_commit: str,
        reason: str,
    ) -> None:
        """Keep a mission's change the sandbox passed when a reviewer could not
        answer (2026-12-13, 5b of the plan): the goal's next run reviews it
        again instead of asking a writer anew. One parked change per goal."""
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO parked_changes VALUES (?,?,?,?,?)",
                (
                    task_id,
                    json.dumps(list(proposal_ids)),
                    base_commit,
                    reason,
                    _dw._now(),
                ),
            )

    def parked_change(self, task_id: str) -> dict | None:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM parked_changes WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            return None
        return {**dict(row), "proposal_ids": json.loads(row["proposal_ids"])}

    def unpark(self, task_id: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM parked_changes WHERE task_id = ?", (task_id,))

    def repropose(
        self,
        proposal_ids: Sequence[str],
        *,
        base_commit: str,
        unpark: str | None = None,
    ) -> list[str]:
        """The parked proposals again, as new proposals awaiting review on
        *base_commit*: the same files, base texts and new texts, which the
        caller has put through the static checks again; the sandbox runs again,
        and every reviewer judges anew. What judged the old proposal is not
        copied: its status, refusal, sandbox verdict, the council's pre-screen
        and the playbook's credit. Returns the new ids, in order.

        *unpark* names the goal whose parked change these are: its parking is
        removed in the same transaction, so that a run stopped half way leaves
        the change parked, never neither parked nor proposed (2026-12-13)."""
        new_ids: list[str] = []
        with self._db() as db:
            for pid in proposal_ids:
                new_id = f"gd-{uuid.uuid4().hex[:10]}"
                done = db.execute(
                    "INSERT INTO proposals (proposal_id, day, created_at, rel, rule, "
                    "warnings, base_digest, base_commit, base_text, model, status, "
                    "refusal, new_text, new_digest, diff, changed_lines, facts, "
                    "sandbox, group_id, prescreen, arm, playbook_seen, "
                    "playbook_active, credited, op) "
                    "SELECT ?, ?, ?, rel, rule, warnings, base_digest, ?, base_text, "
                    "model, 'proposed', NULL, new_text, new_digest, diff, "
                    "changed_lines, facts, NULL, group_id, NULL, arm, playbook_seen, "
                    "playbook_active, 0, op FROM proposals WHERE proposal_id = ?",
                    (
                        new_id,
                        datetime.now(timezone.utc).date().isoformat(),
                        _dw._now(),
                        base_commit,
                        pid,
                    ),
                )
                if done.rowcount != 1:
                    raise KeyError(f"no proposal {pid}")
                new_ids.append(new_id)
            if unpark is not None:
                db.execute("DELETE FROM parked_changes WHERE task_id = ?", (unpark,))
        return new_ids

    def record_prescreen(self, proposal_id: str, prescreen: str) -> None:
        """The council's advisory pre-screen of a proposal's tests, as JSON
        (``queen``, ``verdict`` in the review vocabulary, ``reason``). It
        decides nothing: the proposal's status is the reviewers'."""
        with self._db() as db:
            db.execute(
                "UPDATE proposals SET prescreen = ? WHERE proposal_id = ?",
                (prescreen, proposal_id),
            )

    def awaiting_tests(self) -> list[dict]:
        """Proposals awaiting review whose tests have not run in the sandbox."""
        with self._db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM proposals WHERE status = 'proposed' AND "
                    "sandbox IS NULL ORDER BY created_at"
                )
            ]

    def reopen(self, proposal_id: str) -> bool:
        """Put back for review a proposal refused only because it could not be
        shown to a reviewer: it passed the unattended checks, and the cause
        was how it was shown (2026-11-02: GAGOS's own placeholders looked like
        secrets). Any other refusal stays. True when it was reopened."""
        with self._db() as db:
            done = db.execute(
                "UPDATE proposals SET status = 'proposed', refusal = NULL "
                "WHERE proposal_id = ? AND status = 'refused' AND refusal LIKE ?",
                (proposal_id, f"{_dw.UNSHOWABLE}%"),
            )
            return done.rowcount == 1

    def reserve_day(self, day: str) -> bool:
        """Claim *day* for GAGOS's one batch, atomically across processes
        (Codex's review of #566: two overlapping runs each proposed two).
        True for exactly one caller per day; a day only blocked can still be
        claimed later the same day, never twice, and never caught up.

        The claim is its own row, written once and never replaced: a later
        report of how the day went cannot clear it (Codex's post-merge review
        of #566: a ``blocked`` record over ``ran`` let a second batch run)."""
        db = self._db()
        db.isolation_level = None  # this transaction is managed by hand
        try:
            db.execute("BEGIN IMMEDIATE")
            claimed = db.execute(
                "INSERT OR IGNORE INTO day_claims VALUES (?, ?)", (day, _dw._now())
            ).rowcount
            if claimed != 1:
                db.execute("ROLLBACK")
                return False
            db.execute(
                "INSERT INTO days VALUES (?, 'ran', NULL, ?) ON CONFLICT(day) DO "
                "UPDATE SET status = 'ran', reason = NULL, updated_at = excluded.updated_at",
                (day, _dw._now()),
            )
            db.execute("COMMIT")
            return True
        finally:
            db.close()

    def claim_files(self, rels: Iterable[str], holder: str) -> bool:
        """Claim every file in *rels* for *holder*, all or none, atomically
        across processes (Codex's design conditions, 2026-11-02: durable atomic
        claims; built 2026-11-10). False when any of them is claimed by another
        holder whose claim is still live. A holder may claim again what it
        holds."""
        wanted = sorted(set(rels))
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=_dw.CLAIM_TTL_S)
        ).isoformat()
        db = self._db()
        db.isolation_level = None  # this transaction is managed by hand
        try:
            db.execute("BEGIN IMMEDIATE")
            # A claim older than a batch can live is a batch that died with it.
            db.execute("DELETE FROM claims WHERE claimed_at < ?", (cutoff,))
            for rel in wanted:
                row = db.execute(
                    "SELECT holder FROM claims WHERE rel = ?", (rel,)
                ).fetchone()
                if row is not None and row["holder"] != holder:
                    db.execute("ROLLBACK")
                    return False
            now = _dw._now()
            db.executemany(
                "INSERT OR REPLACE INTO claims VALUES (?, ?, ?)",
                [(rel, holder, now) for rel in wanted],
            )
            db.execute("COMMIT")
            return True
        finally:
            db.close()

    def release_claims(self, holder: str) -> int:
        """Release every file *holder* claimed; how many."""
        with self._db() as db:
            return db.execute("DELETE FROM claims WHERE holder = ?", (holder,)).rowcount

    def claimed_files(self) -> set[str]:
        """Files a live claim holds, whoever holds it."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=_dw.CLAIM_TTL_S)
        ).isoformat()
        with self._db() as db:
            return {
                r["rel"]
                for r in db.execute(
                    "SELECT rel FROM claims WHERE claimed_at >= ?", (cutoff,)
                )
            }
