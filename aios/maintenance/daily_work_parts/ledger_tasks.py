"""DailyLedger, part three: tasks."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from aios.maintenance import daily_work as _dw

#: The origination state of a goal its council passed with a warning: it waits for the
#: operator's word (``council_origination.WARNED_STATE``, 2026-12-29).
WARNED = "warned"


class _LedgerTasks:
    """DailyLedger's tasks: the operator's, the intake's, the colony's."""

    # tasks the operator writes
    def add_task(
        self,
        rel: str,
        text: str,
        *,
        said_by: str,
        also: Sequence[str] = (),
        council: bool = False,
    ) -> str:
        """Queue the operator's task on one file, and on up to
        ``MAX_TASK_FILES - 1`` more (*also*); returns its id. Refuses an empty
        or over-long text, a path that is not project-relative, a file named
        twice, or more files than the bound.

        With *council*, the goal is the council's alone (2026-11-13): the
        workshop's writers never take it, and it waits, open, for a slot of
        the operator's envelope. Without, a goal finding no live envelope goes
        to the writers within the hour, so his goals measured nothing of the
        council."""
        body = (text or "").strip()
        if not body:
            raise _dw.TaskRefused("a task needs words")
        if len(body) > _dw.MAX_TASK_CHARS:
            raise _dw.TaskRefused(
                f"a task is at most {_dw.MAX_TASK_CHARS} characters; this is {len(body)}"
            )
        who = (said_by or "").strip()
        if not who:
            raise _dw.TaskRefused("a task says who wrote it")
        first = _dw.task_path(rel)
        more = [_dw.task_path(r) for r in also]
        files = [first, *more]
        if len(set(files)) != len(files):
            raise _dw.TaskRefused("a file is named twice in the task")
        if len(files) > _dw.MAX_TASK_FILES:
            raise _dw.TaskRefused(
                f"a task changes at most {_dw.MAX_TASK_FILES} files; this names {len(files)}"
            )
        task_id = f"gt-{uuid.uuid4().hex[:10]}"
        now = _dw._now()
        with self._db() as db:
            db.execute(
                "INSERT INTO tasks (task_id, created_at, rel, text, said_by, status, "
                "proposal_id, reason, updated_at, also) "
                "VALUES (?, ?, ?, ?, ?, 'open', NULL, NULL, ?, ?)",
                (task_id, now, first, body, who[:200], now, json.dumps(more)),
            )
            if council:
                db.execute(
                    "INSERT INTO council_goals (task_id, held_at) VALUES (?, ?)",
                    (task_id, now),
                )
        return task_id

    def held_for_council(self) -> set[str]:
        """The goals queued for the council alone (``add_task(council=True)``)."""
        with self._db() as db:
            return {
                r["task_id"] for r in db.execute("SELECT task_id FROM council_goals")
            }

    def let_goal(self, task_id: str, *, said_by: str) -> str | None:
        """The operator lets a goal the clerk escalated run as a council mission
        (2026-12-08, his choice A: an escalated goal waits for his word). None
        when his word is recorded; otherwise why it is not. Only an open goal
        for the council alone, escalated by the clerk, takes it, and one its
        council warned of (2026-12-29): a goal the clerk briefed needs no word,
        and the writers take every other goal.

        His word is not a mission: the hour still needs a slot of his signed
        envelope, and the council, the sandbox, the reviewer and his merge
        each still decide."""
        task = self.task(task_id)
        if task is None:
            return "no such task"
        if task["status"] != "open":
            return f"it is {task['status']}, not open"
        mission = self.originations().get(task_id) or {}
        if mission.get("state") != WARNED:
            if task_id not in self.held_for_council():
                return "it is not a goal for the council alone: the writers take it"
            state = (self.intakes().get(task_id) or {}).get("state")
            if state != "escalated":
                return f"the clerk has not escalated it ({state or 'not taken in yet'})"
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO operator_lets (task_id, said_at, said_by) "
                "VALUES (?, ?, ?)",
                (task_id, _dw._now(), said_by[:200]),
            )
        return None

    def operator_lets(self) -> dict[str, dict]:
        """The operator's word on each escalated goal he let run, by task id."""
        with self._db() as db:
            return {
                r["task_id"]: dict(r)
                for r in db.execute("SELECT * FROM operator_lets ORDER BY said_at")
            }

    def escalated_waiting(self) -> list[dict]:
        """The open goals that wait for the operator's word, oldest first: those
        for the council alone that the clerk escalated, each with the clerk's
        ``severity`` and ``area``, and those a council passed with a ``warning``
        (2026-12-29; "" for the others)."""
        lets, intakes = self.operator_lets(), self.intakes()
        council, missions = self.held_for_council(), self.originations()
        out = []
        for task in self.tasks(status="open"):
            tid = task["task_id"]
            if tid in lets:
                continue
            seen, mission = intakes.get(tid) or {}, missions.get(tid) or {}
            warned = mission.get("state") == WARNED
            if warned or (tid in council and seen.get("state") == "escalated"):
                triage = (seen.get("clerk") or {}).get("triage") or {}
                out.append(
                    {
                        **task,
                        "severity": triage.get("severity"),
                        "area": triage.get("area"),
                        "warning": str(mission.get("reason") or "") if warned else "",
                    }
                )
        return out

    def missions(self) -> list[dict]:
        """Every council mission a goal became, each by its latest record, in
        the order they were sent: the goal, its mission, the envelope, the
        state and why, and the day it was sent (2026-11-13: the measure of
        how many of the operator's goals the council completes)."""
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM goal_missions WHERE mission_id IS NOT NULL ORDER BY id"
            ).fetchall()
        first: dict[str, str] = {}
        latest: dict[str, dict] = {}
        for r in rows:
            first.setdefault(r["mission_id"], r["created_at"])
            latest[r["mission_id"]] = dict(r)
        return [
            {**latest[m], "sent_at": sent}
            for m, sent in sorted(first.items(), key=lambda item: item[1])
        ]

    # Goals through the clerk (2026-11-11, the one-system plan's phase 1).
    def record_intake(self, task_id: str, outcome: Mapping[str, Any]) -> None:
        """The clerk's intake of the task *task_id* (goal_intake.intake's
        outcome), replacing an earlier one (a goal that waited for the clerk is
        taken in again)."""
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO goal_intake (task_id, state, clerk, reason, "
                "mission_request, updated_at) VALUES (?,?,?,?,?,?)",
                (
                    task_id,
                    outcome["state"],
                    json.dumps(outcome.get("clerk") or {}),
                    outcome.get("reason") or None,
                    json.dumps(outcome["mission_request"])
                    if outcome.get("mission_request")
                    else None,
                    _dw._now(),
                ),
            )

    def record_origination(self, task_id: str, outcome: Mapping[str, Any]) -> None:
        """One attempt to originate the goal *task_id* as a council mission
        (aios.operations.council_origination.originate_goal's outcome). Every
        attempt is kept: a refusal spends no slot and is tried again."""
        with self._db() as db:
            db.execute(
                "INSERT INTO goal_missions (task_id, state, reason, mission_id, "
                "envelope_id, slot, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    task_id,
                    outcome["state"],
                    outcome.get("reason") or None,
                    outcome.get("mission_id"),
                    outcome.get("envelope_id"),
                    outcome.get("slot"),
                    _dw._now(),
                ),
            )

    def originations(self) -> dict[str, dict]:
        """Each goal's latest origination attempt, by task id."""
        with self._db() as db:
            out: dict[str, dict] = {}
            for r in db.execute("SELECT * FROM goal_missions ORDER BY id"):
                out[r["task_id"]] = dict(r)
            return out

    def record_colony(
        self,
        task_id: str,
        mission_id: str,
        *,
        scout: str,
        parts: Sequence[Sequence[str]],
        pattern_id: int | None,
        outcome: str,
    ) -> None:
        """One colony that worked a council mission (2026-11-14): how its parts
        were found (``reused``, ``fresh`` or ``single``), each part's files, the
        verified split it reused if any, and the mission's outcome."""
        with self._db() as db:
            db.execute(
                "INSERT INTO colony_runs (task_id, mission_id, scout, parts, "
                "pattern_id, outcome, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    task_id,
                    mission_id,
                    scout,
                    json.dumps([list(p) for p in parts]),
                    pattern_id,
                    outcome,
                    _dw._now(),
                ),
            )

    def colony_runs(self) -> list[dict]:
        """Every colony run, oldest first, its parts decoded."""
        with self._db() as db:
            rows = [
                dict(r) for r in db.execute("SELECT * FROM colony_runs ORDER BY id")
            ]
        for r in rows:
            r["parts"] = json.loads(r["parts"])
        return rows

    def friction(self, since: str) -> list[dict]:
        """What GAGOS was refused since *since*, oldest first (organ 46's
        evidence, 2026-11-15): each proposal's refusal and each goal mission's
        reason, as ``source``, ``ref``, ``subject`` (the file, the goal),
        ``text`` and ``created_at``."""
        with self._db() as db:
            rows = [
                {
                    "source": "proposal",
                    "ref": r["proposal_id"],
                    "subject": r["rel"],
                    "text": r["refusal"],
                    "created_at": r["created_at"],
                }
                for r in db.execute(
                    "SELECT proposal_id, rel, refusal, created_at FROM proposals "
                    "WHERE refusal IS NOT NULL AND created_at >= ?",
                    (since,),
                )
            ]
            rows += [
                {
                    "source": "goal_mission",
                    "ref": str(r["id"]),
                    "subject": r["task_id"],
                    "text": r["reason"],
                    "created_at": r["created_at"],
                }
                for r in db.execute(
                    "SELECT id, task_id, reason, created_at FROM goal_missions "
                    "WHERE reason IS NOT NULL AND created_at >= ?",
                    (since,),
                )
            ]
        return sorted(rows, key=lambda r: r["created_at"])

    def goals_turned_away_by_a_full_envelope(self, since: str) -> list[dict]:
        """The goals an envelope with every mission slot used refused since
        *since* (organ 46's lesson "envelope-slots-used", 2026-11-16): each
        with ``task_id``, ``times``, ``first_at``, ``last_at`` and its task's
        ``status`` (``open`` while it still waits), oldest first."""
        with self._db() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT m.task_id AS task_id, COUNT(*) AS times, "
                    "MIN(m.created_at) AS first_at, MAX(m.created_at) AS last_at, "
                    "t.status AS status "
                    "FROM goal_missions m LEFT JOIN tasks t ON t.task_id = m.task_id "
                    "WHERE m.created_at >= ? AND m.reason LIKE ? "
                    "GROUP BY m.task_id ORDER BY first_at",
                    (since, f"%{_dw.SLOTS_USED}%"),
                )
            ]

    def writer_withholdings(self, since: str) -> list[dict]:
        """The proposals refused since *since* because a file could not reach a
        writer as written, or a writer's answer could not come back as written
        (organ 46's lesson "privacy-withheld-file", 2026-11-16): ``rel``,
        ``kind`` (what withheld it), ``times`` and ``last_at``, by file, most
        recent first. The refusals' words only; never the matched text."""
        with self._db() as db:
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT rel, refusal, created_at FROM proposals "
                    "WHERE created_at >= ? AND refusal IS NOT NULL",
                    (since,),
                )
            ]
        out: dict[tuple[str, str], dict] = {}
        for row in rows:
            kind = _dw.withholding_kind(row["refusal"])
            if kind is None:
                continue
            seen = out.setdefault(
                (row["rel"], kind),
                {"rel": row["rel"], "kind": kind, "times": 0, "last_at": ""},
            )
            seen["times"] += 1
            seen["last_at"] = max(seen["last_at"], row["created_at"])
        return sorted(out.values(), key=lambda r: r["last_at"], reverse=True)

    def intakes(self) -> dict[str, dict]:
        """Every goal's intake, by task id."""
        with self._db() as db:
            out = {}
            for r in db.execute("SELECT * FROM goal_intake"):
                row = dict(r)
                row["clerk"] = json.loads(row["clerk"] or "{}")
                row["mission_request"] = (
                    json.loads(row["mission_request"])
                    if row["mission_request"]
                    else None
                )
                out[row["task_id"]] = row
            return out

    def task(self, task_id: str) -> dict | None:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        return _dw._task_dict(row) if row else None

    def tasks(self, *, status: str | None = None) -> list[dict]:
        """Tasks, oldest first; with *status*, only those."""
        query, args = "SELECT * FROM tasks", []
        if status:
            query += " WHERE status = ?"
            args.append(status)
        with self._db() as db:
            return [
                _dw._task_dict(r)
                for r in db.execute(query + " ORDER BY created_at", args)
            ]

    def _move_task(
        self,
        task_id: str,
        to: str,
        *,
        proposal_id: str | None = None,
        reason: str | None = None,
    ) -> bool:
        # Only an open task moves, and only once: a writer and a cancel cannot
        # both take it.
        with self._db() as db:
            done = db.execute(
                "UPDATE tasks SET status = ?, proposal_id = ?, reason = ?, "
                "updated_at = ? WHERE task_id = ? AND status = 'open'",
                (to, proposal_id, reason, _dw._now(), task_id),
            )
            return done.rowcount == 1

    def take_task(self, task_id: str, proposal_id: str) -> bool:
        """A writer's proposal for the task is recorded. True when it was open."""
        return self._move_task(task_id, "taken", proposal_id=proposal_id)

    def refuse_task(self, task_id: str, reason: str) -> bool:
        """GAGOS cannot do the task; *reason* says why. True when it was open."""
        return self._move_task(task_id, "refused", reason=reason)

    def cancel_task(self, task_id: str) -> bool:
        """The operator withdraws an open task. True when it was open."""
        return self._move_task(task_id, "cancelled", reason="withdrawn by the operator")

    def drop_task(self, task_id: str, reason: str) -> bool:
        """GAGOS drops an open goal of its own, *reason* said: a goal it set
        itself, escalated by its clerk, that the operator did not let run in
        time (2026-12-13). Not his withdrawal, so not said as one. True when
        it was open."""
        return self._move_task(task_id, "cancelled", reason=reason)

    def return_task(self, task_id: str, reason: str) -> bool:
        """A taken task goes back to open, *reason* said: its mission's sandbox
        could not run, so the change was never judged and the goal is not done
        (2026-11-15, the operator: a sandbox out of space spent his envelope's
        slot and closed his goal). Only a taken task moves. True when it moved."""
        with self._db() as db:
            done = db.execute(
                "UPDATE tasks SET status = 'open', proposal_id = NULL, reason = ?, "
                "updated_at = ? WHERE task_id = ? AND status = 'taken'",
                (reason, _dw._now(), task_id),
            )
            return done.rowcount == 1

    def returned_goals(self) -> set[str]:
        """The goals already given back once after a run whose sandbox could
        not run (state ``run_unavailable``)."""
        with self._db() as db:
            return {
                r["task_id"]
                for r in db.execute(
                    "SELECT DISTINCT task_id FROM goal_missions "
                    "WHERE state = 'run_unavailable'"
                )
            }

    def task_progress(self) -> list[dict]:
        """Every task, oldest first, with what became of its proposal: the one
        read the counter and the face show. ``proposal`` is None until a writer
        takes the task."""
        out = []
        with self._db() as db:
            # A task over several files: every file's proposal, in order. Read once: the
            # table holds whole texts, and reading it for each task took 2.4 seconds.
            groups: dict[str, list[dict]] = {}
            for m in db.execute(
                "SELECT group_id, proposal_id, rel, status, refusal, changed_lines "
                "FROM proposals WHERE group_id IS NOT NULL ORDER BY created_at"
            ):
                member = dict(m)
                groups.setdefault(member.pop("group_id"), []).append(member)
            for t in db.execute("SELECT * FROM tasks ORDER BY created_at"):
                task = _dw._task_dict(t)
                task["proposal"] = None
                task["proposals"] = []
                if task["proposal_id"]:
                    p = db.execute(
                        "SELECT proposal_id, model, status, refusal, changed_lines, "
                        "sandbox FROM proposals WHERE proposal_id = ?",
                        (task["proposal_id"],),
                    ).fetchone()
                    if p:
                        sandbox = None
                        if p["sandbox"]:
                            try:
                                sandbox = json.loads(p["sandbox"]).get("outcome")
                            except (ValueError, AttributeError):
                                sandbox = None
                        delivered = db.execute(
                            "SELECT pr_url FROM deliveries WHERE proposal_id = ?",
                            (p["proposal_id"],),
                        ).fetchone()
                        task["proposal"] = {
                            "proposal_id": p["proposal_id"],
                            "model": p["model"],
                            "status": p["status"],
                            "refusal": p["refusal"],
                            "changed_lines": p["changed_lines"],
                            "sandbox": sandbox,
                            "reviews": {
                                r["reviewer"]: {
                                    "verdict": r["verdict"],
                                    "reason": r["reason"],
                                }
                                for r in db.execute(
                                    "SELECT reviewer, verdict, reason FROM reviews "
                                    "WHERE proposal_id = ?",
                                    (p["proposal_id"],),
                                )
                            },
                            "pr_url": delivered["pr_url"] if delivered else None,
                        }
                        task["proposals"] = [task["proposal"]]
                members = groups.get(task["task_id"], [])
                if len(members) > 1:
                    task["proposals"] = members
                out.append(task)
        return out

    def task_of_proposal(self, proposal_id: str) -> dict | None:
        """The task a proposal was made for, or None (a lint fix has none). A
        task over several files is found from any one of its proposals."""
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM tasks WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            if row is None:
                row = db.execute(
                    "SELECT t.* FROM tasks t JOIN proposals p ON p.group_id = "
                    "t.task_id WHERE p.proposal_id = ?",
                    (proposal_id,),
                ).fetchone()
        return dict(row) if row else None

    def rels_in_prs(self, pr_urls: Iterable[str]) -> set[str]:
        """The files the proposals delivered in these PRs change."""
        wanted = set(pr_urls)
        if not wanted:
            return set()
        with self._db() as db:
            return {
                r["rel"]
                for r in db.execute(
                    "SELECT p.rel, d.pr_url FROM proposals p JOIN deliveries d ON "
                    "p.proposal_id = d.proposal_id WHERE d.pr_url IS NOT NULL"
                )
                if r["pr_url"] in wanted
            }
