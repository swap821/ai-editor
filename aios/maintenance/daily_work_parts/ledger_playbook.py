"""DailyLedger, part four: D15's supply and playbook."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from aios.maintenance import daily_work as _dw


class _LedgerPlaybook:
    """DailyLedger's D15 supply: attempts, the playbook, its credit."""

    # D15: supply, the playbook, credit and the population
    def may_attempt(self, rel: str, rule: str, base_digest: str) -> bool:
        """Whether a writer may take this finding now (D15's supply): never
        attempted on this base, or never accepted, with fewer than
        :data:`MAX_ATTEMPTS` model-answered attempts, none still awaiting a
        decision, and the last at least :data:`RETRY_AFTER_HOURS` before.

        A refusal unsent for a React Compiler page in its warnings is not an
        attempt either (see :meth:`attempted`). 2026-12-07: #807 said so only
        in :meth:`attempted`, which the hour does not ask; the hour asks this,
        and 15 findings each refused three times for the page stayed shut."""
        with self._db() as db:
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT model, status, refusal, warnings, created_at "
                    "FROM proposals WHERE rel = ? AND rule = ? AND base_digest = ?",
                    (rel, rule, base_digest),
                )
            ]
        answered = [
            r
            for r in rows
            if not (
                r["status"] == "refused"
                and (r["refusal"] or "").startswith("model call failed")
            )
            and not _dw._unsent_for_a_page(r)
        ]
        if not answered:
            return True
        if any(_dw.outcome_of(r) == 1 for r in answered) or any(
            r["status"] in ("proposed", "accepted", "committed") for r in answered
        ):
            return False
        if len(answered) >= _dw.MAX_ATTEMPTS:
            return False
        last = max(datetime.fromisoformat(r["created_at"]) for r in answered)
        return datetime.now(timezone.utc) - last >= timedelta(
            hours=_dw.RETRY_AFTER_HOURS
        )

    def playbook(self, rule: str, *, active_only: bool = True) -> list[dict]:
        """A rule's playbook entries, oldest first: by time, then in the order
        they were kept. Two entries kept within one tick of the clock tie on
        time, and the tie was broken by their random ids, so "oldest" was a
        coin toss (CI on Windows, 2026-11-13), and with it which entry the
        curator retires first."""
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM playbook WHERE rule = ? ORDER BY created_at, rowid",
                (rule,),
            ).fetchall()
        return [
            {**dict(r), "sources": json.loads(r["sources"] or "[]")}
            for r in rows
            if not active_only or r["status"] == "active"
        ]

    def add_playbook_entries(
        self, rule: str, entries: Iterable[tuple[str, str]], *, sources: Sequence[str]
    ) -> tuple[list[str], list[str]]:
        """The curator (no model): each (kind, text) is kept whole unless it is
        malformed, names a path, or repeats an active entry; past
        :data:`PLAYBOOK_MAX_ACTIVE`, the lowest-scoring active entry is retired.
        Nothing is ever rewritten. Returns (ids added, reasons dropped)."""
        added, dropped = [], []
        active = self.playbook(rule)
        for kind, text in list(entries)[: _dw.PLAYBOOK_ADDS_PER_REFLECTION]:
            why = _dw.entry_refusal(kind, text)
            if why is None and _dw.repeats(text, [e["text"] for e in active]):
                why = "it repeats an entry already kept"
            if why:
                dropped.append(f"{text[:60]!r}: {why}")
                continue
            entry_id = f"pb-{uuid.uuid4().hex[:8]}"
            now = _dw._now()
            with self._db() as db:
                db.execute(
                    "INSERT INTO playbook (entry_id, rule, kind, text, sources, "
                    "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    (entry_id, rule, kind, text, json.dumps(list(sources)), now, now),
                )
            added.append(entry_id)
            active = self.playbook(rule)
        while len(active) > _dw.PLAYBOOK_MAX_ACTIVE:
            worst = min(
                active, key=lambda e: (e["helpful"] - e["harmful"], e["created_at"])
            )
            self.retire_playbook_entry(
                worst["entry_id"],
                f"over {_dw.PLAYBOOK_MAX_ACTIVE} active: the lowest score",
            )
            active = self.playbook(rule)
        return added, dropped

    def retire_playbook_entry(self, entry_id: str, reason: str) -> bool:
        with self._db() as db:
            return (
                db.execute(
                    "UPDATE playbook SET status = 'retired', retired_reason = ?, "
                    "updated_at = ? WHERE entry_id = ? AND status = 'active'",
                    (reason, _dw._now(), entry_id),
                ).rowcount
                == 1
            )

    def settle_playbook_credit(self) -> int:
        """Credit each decided ON-arm proposal's outcome to the entries its
        writer was shown, once; retire an entry harmful at least
        :data:`RETIRE_HARMFUL_AT` times and at least twice helpful plus one.
        Returns how many proposals were credited."""
        credited = 0
        for p in self.proposals():
            if p.get("arm") != _dw.ARM_ON or p.get("credited"):
                continue
            seen = json.loads(p.get("playbook_seen") or "[]")
            won = _dw.outcome_of(p)
            if not seen or won is None:
                continue
            with self._db() as db:
                for entry_id in seen:
                    if won:
                        db.execute(
                            "UPDATE playbook SET helpful = helpful + 1, updated_at = ? "
                            "WHERE entry_id = ?",
                            (_dw._now(), entry_id),
                        )
                    else:
                        db.execute(
                            "UPDATE playbook SET harmful = harmful + 1, updated_at = ? "
                            "WHERE entry_id = ?",
                            (_dw._now(), entry_id),
                        )
                db.execute(
                    "UPDATE proposals SET credited = 1 WHERE proposal_id = ?",
                    (p["proposal_id"],),
                )
            credited += 1
        with self._db() as db:
            harmful = db.execute(
                "SELECT entry_id FROM playbook WHERE status = 'active' AND "
                "harmful >= ? AND harmful >= 2 * (helpful + 1)",
                (_dw.RETIRE_HARMFUL_AT,),
            ).fetchall()
        for row in harmful:
            self.retire_playbook_entry(row["entry_id"], "harmed more than it helped")
        return credited

    def decided_for(self, rule: str) -> list[dict]:
        """A rule's decided proposals, newest first, each with ``outcome`` and
        its reviewers' verdicts."""
        out = []
        for p in sorted(
            (p for p in self.proposals() if p["rule"] == rule),
            key=lambda p: p["created_at"],
            reverse=True,
        ):
            won = _dw.outcome_of(p)
            if won is None:
                continue
            out.append({**p, "outcome": won, "reviews": self.reviews(p["proposal_id"])})
        return out

    def rules_awaiting_reflection(self) -> list[str]:
        """Rules with a proposal decided since their last reflection, the
        longest waiting first (never reflected on, first of all). The
        operator's tasks have no playbook."""
        counts: dict[str, int] = {}
        for p in self.proposals():
            if p["rule"] == _dw.TASK_RULE or _dw.outcome_of(p) is None:
                continue
            counts[p["rule"]] = counts.get(p["rule"], 0) + 1
        with self._db() as db:
            seen = {
                r["rule"]: (r["decided_seen"], r["reflected_at"])
                for r in db.execute("SELECT * FROM reflections")
            }
        waiting = [rule for rule, n in counts.items() if n > seen.get(rule, (0, ""))[0]]
        return sorted(waiting, key=lambda rule: (seen.get(rule, (0, ""))[1], rule))

    def awaits_first_reflection(self, rule: str) -> bool:
        """Whether *rule* has decided proposals but was never reflected on
        (deviation D16): its findings wait, so no attempt is spent before its
        playbook exists."""
        with self._db() as db:
            if db.execute(
                "SELECT 1 FROM reflections WHERE rule = ?", (rule,)
            ).fetchone():
                return False
        return any(
            p["rule"] == rule and _dw.outcome_of(p) is not None
            for p in self.proposals()
        )

    def mark_reflected(self, rule: str) -> None:
        decided = sum(
            1
            for p in self.proposals()
            if p["rule"] == rule and _dw.outcome_of(p) is not None
        )
        with self._db() as db:
            db.execute(
                "INSERT INTO reflections VALUES (?,?,?) ON CONFLICT(rule) DO UPDATE "
                "SET decided_seen = excluded.decided_seen, "
                "reflected_at = excluded.reflected_at",
                (rule, decided, _dw._now()),
            )

    def d15_population(self) -> list[dict]:
        """D15's analysis population: decided proposals with an arm (not tasks),
        whose rule had at least one active entry when they were assigned, in
        the order they were decided. ``decided_at`` is the time of a proposal's
        last review, or of the proposal itself when no reviewer saw it (a
        refusal), so the stopping rule can be found from the ledger alone."""
        with self._db() as db:
            reviewed = {
                r[0]: r[1]
                for r in db.execute(
                    "SELECT proposal_id, MAX(created_at) FROM reviews"
                    " GROUP BY proposal_id"
                )
            }
        rows = [
            {
                **p,
                "outcome": _dw.outcome_of(p),
                "decided_at": reviewed.get(p["proposal_id"]) or p["created_at"],
            }
            for p in self.proposals()
            if p.get("arm") in (_dw.ARM_ON, _dw.ARM_OFF)
            and (p.get("playbook_active") or 0) >= 1
            and _dw.outcome_of(p) is not None
        ]
        return sorted(rows, key=lambda r: (r["decided_at"], r["proposal_id"]))
