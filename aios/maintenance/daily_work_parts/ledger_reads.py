"""DailyLedger, part two: what it reads back."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from aios.core.model_availability import is_usage_limit_error, needs_sign_in
from aios.maintenance import daily_work as _dw


class _LedgerReads:
    """What DailyLedger reads back: proposals, measures, spend, writers."""

    # reads
    def proposals(
        self, *, status: str | None = None, day: str | None = None
    ) -> list[dict]:
        query, args = "SELECT * FROM proposals WHERE 1=1", []
        if status:
            query += " AND status = ?"
            args.append(status)
        if day:
            query += " AND day = ?"
            args.append(day)
        with self._db() as db:
            return [dict(r) for r in db.execute(query + " ORDER BY created_at", args)]

    def reviews(self, proposal_id: str) -> dict[str, dict]:
        with self._db() as db:
            return {
                r["reviewer"]: dict(r)
                for r in db.execute(
                    "SELECT * FROM reviews WHERE proposal_id = ?", (proposal_id,)
                )
            }

    def awaiting(self, reviewer: str) -> list[dict]:
        """Proposals that passed the unattended checks and *reviewer* has not
        reviewed. A proposal the other reviewer already rejected is still
        reviewed: D14 reports how often the two disagree, which needs both
        verdicts on every proposal."""
        with self._db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT p.* FROM proposals p WHERE p.status IN "
                    "('proposed', 'rejected') AND NOT "
                    "EXISTS (SELECT 1 FROM reviews r WHERE r.proposal_id = "
                    "p.proposal_id AND r.reviewer = ?) ORDER BY p.created_at",
                    (reviewer,),
                )
            ]

    def attempted(self, rel: str, rule: str, base_digest: str) -> bool:
        """Whether this exact file content was already proposed for this rule:
        the same work is never asked of the model twice. A call the provider
        refused asked nothing of a model, so it is not an attempt (2026-11-02,
        20:50 UTC: Bedrock refused the account, and each failed hour would
        otherwise have used up ten findings no model ever saw).

        Nor is a refusal unsent whose warnings were a React Compiler page
        (stored with a line break; :func:`warning_text` keeps one line since
        2026-12-07): the page's local path and link were refused, not the
        file. Each such finding is tried once more, its warnings as they are
        sent now. (The hour asks :meth:`may_attempt`, which says the same.)"""
        with self._db() as db:
            rows = db.execute(
                "SELECT status, refusal, warnings FROM proposals "
                "WHERE rel = ? AND rule = ? AND base_digest = ?",
                (rel, rule, base_digest),
            ).fetchall()
        return any(
            not (
                r["status"] == "refused"
                and (r["refusal"] or "").startswith("model call failed")
            )
            and not _dw._unsent_for_a_page(dict(r))
            for r in rows
        )

    def refusal_reasons(self, rule: str, *, limit: int = 3) -> list[str]:
        """The most recent reasons this rule's proposals were refused, by the
        checks or by a reviewer: what GAGOS learns from real refusals."""
        with self._db() as db:
            rows = db.execute(
                "SELECT reason, created_at FROM ("
                " SELECT p.refusal AS reason, p.created_at FROM proposals p"
                "  WHERE p.rule = ? AND p.status = 'refused' AND p.refusal IS NOT NULL"
                " UNION ALL"
                " SELECT r.reviewer || ': ' || r.reason, r.created_at FROM reviews r"
                "  JOIN proposals p ON p.proposal_id = r.proposal_id"
                "  WHERE p.rule = ? AND r.verdict = 'reject'"
                ") ORDER BY created_at DESC LIMIT ?",
                (rule, rule, limit),
            ).fetchall()
        return [r["reason"] for r in rows]

    # the clerk and the days
    def record_clerk(
        self,
        proposal_id: str,
        *,
        model: str | None,
        status: str,
        summary: str | None = None,
        crux: str | None = None,
        reason: str | None = None,
    ) -> None:
        """What GAGOS's clerk did with a disagreement: its summary, or why it
        could not (no admitted model is recorded as honestly as a summary)."""
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO clerk_jobs VALUES (?,?,?,?,?,?,?)",
                (proposal_id, model, status, summary, crux, reason, _dw._now()),
            )

    def clerk_job(self, proposal_id: str) -> dict | None:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM clerk_jobs WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
        return dict(row) if row else None

    def disagreements_without_clerk(self) -> list[dict]:
        """Proposals both reviewers judged differently that the clerk has not
        yet summarised."""
        out = []
        for p in self.proposals(status="rejected"):
            reviews = self.reviews(p["proposal_id"])
            if (
                all(r in reviews for r in _dw.REVIEWERS)
                and len({reviews[r]["verdict"] for r in _dw.REVIEWERS}) == 2
                and self.clerk_job(p["proposal_id"]) is None
            ):
                out.append(p)
        return out

    def record_day(self, day: str, status: str, reason: str | None = None) -> None:
        """How a day went: ``ran``, ``blocked`` (and why) or ``idle``. Blocked
        days are recorded and never caught up (agreed with Codex, 2026-10-30).
        A day whose batch ran stays ``ran``: a later blocked hour does not
        unsay it (the claim itself lives in ``day_claims``)."""
        with self._db() as db:
            db.execute(
                "INSERT INTO days VALUES (?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
                "status = excluded.status, reason = excluded.reason, "
                "updated_at = excluded.updated_at "
                "WHERE days.status != 'ran' OR excluded.status = 'ran'",
                (day, status, reason, _dw._now()),
            )

    def days(self) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM days ORDER BY day")]

    def record_measures(self, slot: str, head: str, values: Mapping[str, int]) -> None:
        """How complete GAGOS measured itself in this hour's batch, on master at
        *head* (the completion scoreboard, 2026-11-10). A second measure in the
        same hour replaces the first."""
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO measures VALUES (?,?,?,?)",
                (slot, head, _dw._now(), json.dumps(dict(values), sort_keys=True)),
            )

    def record_plan_call(self, family: str, error: BaseException | str | None) -> None:
        """One call of GAGOS's hours to a plan CLI (*family*: ``claude`` for
        Claude Code, ``codex`` for Codex) and how it ended: *error* None for an
        answer, else what the CLI said. Kept, one row per family: a failure
        to sign in, so the brief can say since when GAGOS cannot sign in and
        why (2026-12-06: five days of "OAuth session expired" reached only the
        hourly log); and a usage limit, so it can say since when the plan has
        rested (2026-12-08: a 5-hour limit refused 12 calls of one hour and
        the doorbell said nothing). An answer clears both. Other failures are
        not this record's business."""
        now = _dw._now()
        with self._db() as db:
            if error is None:
                db.execute(
                    "INSERT INTO plan_sign_in (family, last_ok_at, failures) "
                    "VALUES (?, ?, 0) ON CONFLICT(family) DO UPDATE SET "
                    "last_ok_at = excluded.last_ok_at, failing_since = NULL, "
                    "last_failed_at = NULL, failures = 0, detail = NULL",
                    (family, now),
                )
                db.execute("DELETE FROM plan_limit WHERE family = ?", (family,))
            elif is_usage_limit_error(error):
                db.execute(
                    "INSERT INTO plan_limit (family, limited_since, last_limited_at, "
                    "calls, detail) VALUES (?, ?, ?, 1, ?) "
                    "ON CONFLICT(family) DO UPDATE SET "
                    "last_limited_at = excluded.last_limited_at, "
                    "calls = calls + 1, detail = excluded.detail",
                    (family, now, now, str(error)[-200:]),
                )
            elif needs_sign_in(error):
                db.execute(
                    "INSERT INTO plan_sign_in (family, failing_since, last_failed_at, "
                    "failures, detail) VALUES (?, ?, ?, 1, ?) "
                    "ON CONFLICT(family) DO UPDATE SET "
                    "failing_since = COALESCE(failing_since, excluded.failing_since), "
                    "last_failed_at = excluded.last_failed_at, "
                    "failures = failures + 1, detail = excluded.detail",
                    (family, now, now, str(error)[-200:]),
                )

    def plan_limit(self) -> dict[str, dict]:
        """Each plan CLI family at a usage limit since its last answer:
        ``limited_since``, ``last_limited_at``, ``calls`` and ``detail``."""
        with self._db() as db:
            return {
                r["family"]: dict(r) for r in db.execute("SELECT * FROM plan_limit")
            }

    def plan_sign_in(self) -> dict[str, dict]:
        """Each plan CLI family's sign-in record: ``last_ok_at``,
        ``failing_since`` (None while it answers), ``last_failed_at``,
        ``failures`` and ``detail``."""
        with self._db() as db:
            return {
                r["family"]: dict(r) for r in db.execute("SELECT * FROM plan_sign_in")
            }

    def measures(self) -> list[dict]:
        """Every hour's measures, oldest first: ``slot``, ``head``,
        ``measured_at`` and ``values`` (measure name -> count)."""
        with self._db() as db:
            rows = db.execute(
                "SELECT slot, head, measured_at, data FROM measures ORDER BY slot"
            ).fetchall()
        return [
            {
                "slot": r["slot"],
                "head": r["head"],
                "measured_at": r["measured_at"],
                "values": json.loads(r["data"]),
            }
            for r in rows
        ]

    def merged_prs(self) -> set[str]:
        """The PRs GitHub once answered MERGED. Merged is final, so they are
        never asked about again (2026-11-21)."""
        with self._db() as db:
            return {r["pr_url"] for r in db.execute("SELECT pr_url FROM merged_prs")}

    def record_merged(self, pr_url: str) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO merged_prs VALUES (?, ?)", (pr_url, _dw._now())
            )

    def pr_urls(self) -> list[str]:
        """Every PR a delivery opened, newest first (whether still open is
        GitHub's to say)."""
        with self._db() as db:
            return [
                r["pr_url"]
                for r in db.execute(
                    "SELECT pr_url, MAX(created_at) AS t FROM deliveries WHERE "
                    "pr_url IS NOT NULL GROUP BY pr_url ORDER BY t DESC"
                )
            ]

    def reserve_spend(
        self, *, month: str, model: str, purpose: str, usd: float, ceiling: float
    ) -> int | None:
        """Hold *usd*, a call's worst case, against *month*'s ceiling,
        atomically across threads and processes. Returns the hold's id, or
        None when it would pass the ceiling; then no call may be made."""
        db = self._db()
        db.isolation_level = None  # this transaction is managed by hand
        try:
            db.execute("BEGIN IMMEDIATE")
            (spent,) = db.execute(
                "SELECT COALESCE(SUM(usd), 0) FROM spend WHERE month = ?", (month,)
            ).fetchone()
            if spent + usd > ceiling:
                db.execute("ROLLBACK")
                return None
            hold = db.execute(
                "INSERT INTO spend (month, model, purpose, usd, settled, created_at) "
                "VALUES (?, ?, ?, ?, 0, ?)",
                (month, model, purpose, usd, _dw._now()),
            ).lastrowid
            db.execute("COMMIT")
            return hold
        finally:
            db.close()

    def settle_spend(
        self, hold: int, *, usd: float, chars_in: int, chars_out: int
    ) -> None:
        """Replace a hold's worst case with the call's estimated cost."""
        with self._db() as db:
            db.execute(
                "UPDATE spend SET usd = ?, settled = 1, chars_in = ?, chars_out = ? "
                "WHERE id = ?",
                (usd, chars_in, chars_out, hold),
            )

    def month_spend(self, month: str) -> dict[str, float]:
        """Estimated spend per model in *month*, holds included."""
        with self._db() as db:
            return {
                r["model"]: r["usd"]
                for r in db.execute(
                    "SELECT model, SUM(usd) AS usd FROM spend WHERE month = ? "
                    "GROUP BY model ORDER BY model",
                    (month,),
                )
            }

    def model_outcomes(self, *, rule: str | None = None) -> dict[str, tuple[int, int]]:
        """Per writing model, for one *rule* or all: (proposals both reviewers
        accepted, proposals decided). Decided: accepted, rejected by a
        reviewer, failed the delivery checks, or refused for what the model
        wrote. A failed call (the provider's refusal, not the model's work), or
        a proposal no model was asked for, decides nothing."""
        out: dict[str, list[int]] = {}
        for p in self.proposals():
            if rule and p["rule"] != rule:
                continue
            won = _dw.outcome_of(p)
            if won is None:
                continue
            tally = out.setdefault(p["model"], [0, 0])
            tally[0] += won
            tally[1] += 1
        return {m: (w, d) for m, (w, d) in out.items()}

    def refused_writers(self, models: Iterable[str]) -> list[str]:
        """The writers among *models* whose most recent call failed (the
        provider refused it, or it gave no answer), the longest refused first.
        A writer never asked, or whose last call was answered, is not one."""
        wanted = set(models)
        last: dict[str, dict] = {}
        for p in self.proposals():
            if p["model"] in wanted:
                last[p["model"]] = p
        failed = [
            p
            for p in last.values()
            if p["status"] == "refused"
            and (p["refusal"] or "").startswith("model call failed")
            and not is_usage_limit_error(p["refusal"])
        ]
        return [p["model"] for p in sorted(failed, key=lambda p: p["created_at"])]

    def resting_writers(self, models: Iterable[str]) -> list[str]:
        """The writers among *models* whose most recent call hit a usage limit
        (a plan's session or weekly limit), the longest resting first.

        Not refused: a limit lifts by itself, so each is tried on one finding
        a batch and rejoins the moment it answers. Until 2026-11-09 a limit
        counted as a refusal, and the one probe a batch went to the longest
        refused writer first, so a plan writer waited behind every writer AWS
        had refused. Classified as the router classifies failures
        (aios/core/model_availability.py)."""
        wanted = set(models)
        last: dict[str, dict] = {}
        for p in self.proposals():
            if p["model"] in wanted:
                last[p["model"]] = p
        resting = [
            p
            for p in last.values()
            if p["status"] == "refused" and is_usage_limit_error(p["refusal"] or "")
        ]
        return [p["model"] for p in sorted(resting, key=lambda p: p["created_at"])]
