"""GAGOS speaks first: the brief it gives the operator when he opens the face.

2026-11-24, the operator: "remember GAGOS ~ jarvis, it should honestly behave
like one". Measured that day, most of GAGOS's being only woke inside a turn he
started, and he had stopped starting them; nothing told him what GAGOS had done,
what waited on him, or what had broken. A Jarvis says so unasked.

The brief is three short lists of facts, each read from GAGOS's own stores:

* **did** -- since he last looked: the pull requests GAGOS delivered, its
  changes accepted, rejected and refused by their reviewers, the goals it took;
* **waiting** -- now: GAGOS's pull requests not yet seen merged, an envelope
  that has ended, organs whose evidence waits on his attestation;
* **broke** -- now: the emergency stop engaged, an hour that was blocked or
  failed, the hourly job gone silent while the laptop was awake, no backup for days.

A fourth list, **standing**, says how things stand when nothing is wrong and
nothing is his to do: checks still running, when GitHub was last read. The
doorbell never rings for it; it answers him when he asks "update?" (2026-12-22).

The **questions** are what GAGOS itself asks him: whether it was useful on the day
before (from 8 January 2027; the doorbell does not ring for it), council goals the
clerk escalated, which run only on his word (2026-12-08), and sentences about him
that become memory only on his yes. The face puts the answers beside each (2026-12-27);
the doorbell reads them among what waits.

The **plan** is not GAGOS's own finding: it is the short list at the top of
HONEST_STATE.md, what is open, what waits for him and what is decided, as whoever
wrote the day's state left it. It answers "everything done?" (2026-12-27).

It is facts only, composed here without a model, so a line is never a guess.
:func:`compose` is pure; :func:`gather` reads the stores read-only (organ 52,
Observability and Health, beside the aliveness pulse) and changes nothing.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from aios.maintenance.daily_work_parts.ledger import REQUIRED_REVIEWERS
from aios.operations.doctor import newest_backup_age_seconds

#: The hourly job runs every hour; this long without a recorded hour is silence.
#: Only the time the laptop was awake counts: sleep is the operator's choice.
SILENT_AFTER = timedelta(hours=3)
#: The health watch runs every half hour. Between two of its runs that are farther
#: apart than this, the laptop slept or was off.
_WATCH_GAP = timedelta(minutes=45)
#: So much of the end of its log is read: about three days of runs.
_WATCH_TAIL = 64 * 1024
_WATCH_RAN = re.compile(r'^\{"ts": "([^"]+)"', re.MULTILINE)
#: A change of GAGOS's still unjudged this long is a stall, said as broken.
UNJUDGED_AFTER = timedelta(hours=6)
#: A usage limit last met longer ago than this is not said: a plan's session
#: limit has lifted by then, and a longer one is met again at the next call.
LIMIT_FRESH = timedelta(hours=6)
#: Each plan CLI's name and what signs it in again (only the operator can).
_SIGN_IN_CLI = {
    "claude": ("Claude Code", "run /login in Claude Code"),
    "codex": ("Codex", "run codex login"),
}
#: GitHub as the health watch last read it (every 30 minutes) is how things are
#: only this long; after that it is said as what was, and when: the laptop slept,
#: and a pull request called ready may be merged since.
PULLS_FRESH = timedelta(hours=2)
#: How a line about an open pull request starts, and the line for a red master:
#: the doorbell tells them from the rest by these.
PULL_REQUEST = "Pull request #"
MASTER_FAILED = "Master's checks failed"
#: A backup is made every night. Without one this long, it is said as broken:
#: from 12-12 to 12-22 none was made, and nothing told him.
BACKUP_MISSING_AFTER = timedelta(days=3)
#: A pull request's title is said up to this many characters, a goal's first
#: sentence up to the second.
_TITLE_SHOWN = 90
_ASKED = 180
#: At most this many lines in a list; the rest are counted, never dropped silently.
MAX_LINES = 6
_PR_NUMBER = re.compile(r"/pull/(\d+)$")
#: The short list: its heading carries its date, and it ends at the next heading
#: of that size. It stands at the top, so only this much of the file is read.
_PLAN = re.compile(
    r"^## In short, (\d{4}-\d{2}-\d{2})\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL
)
_PLAN_WITHIN = 12_000
_PLAN_PARTS = {"open": "open", "waiting for you": "waiting", "decided": "decided"}


def _pr(url: str) -> str:
    match = _PR_NUMBER.search(url or "")
    return f"#{match.group(1)}" if match else url


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


@dataclass(frozen=True)
class Brief:
    """What GAGOS tells him first: facts, in lists; every line is kept."""

    since: str
    now: str
    did: tuple[str, ...] = ()
    waiting: tuple[str, ...] = ()
    broke: tuple[str, ...] = ()
    standing: tuple[str, ...] = ()
    #: :func:`short_list`; ``None``: there is none.
    plan: Mapping[str, Any] | None = None
    #: What GAGOS asks him: ``kind`` ("goal", "sentences"), ``id``, ``text``, and the
    #: whole ``detail`` of a goal.
    questions: tuple[Mapping[str, Any], ...] = ()

    @property
    def quiet(self) -> bool:
        return not (self.did or self.waiting or self.broke or self.questions)

    def as_dict(self, *, whole: bool = False) -> dict[str, Any]:
        """The brief as it is shown: at most ``MAX_LINES`` lines a list, the rest
        counted. The doorbell takes it *whole*: behind an unchanged "and 3 more"
        it would miss a new wait, and it has no buttons, so it says the questions
        as lines that wait."""
        shown = list if whole else _capped
        asked = [f"GAGOS asks: {q['text']}" for q in self.questions]
        return {
            "since": self.since,
            "now": self.now,
            "did": list(shown(self.did)),
            "waiting": list(shown(self.waiting)) + (asked if whole else []),
            "questions": [dict(question) for question in self.questions],
            "broke": list(shown(self.broke)),
            "standing": list(shown(self.standing)),
            "plan": dict(self.plan) if self.plan is not None else None,
            "quiet": self.quiet,
        }


#: The ledger's state of a goal its council passed with a warning (2026-12-29).
WARNED = "warned"


def goal_question(goal: Mapping[str, Any]) -> dict[str, Any]:
    """How GAGOS asks for its operator's word on a *goal* its clerk escalated or its
    council warned of, in its first message of a day and in the room Jobs."""
    name = PurePosixPath(str(goal.get("rel") or "")).name
    warning = str(goal.get("warning") or "")
    text = (
        f"May I still work on {name}? {warning}"
        if warning
        else f"May I work on {name}? {_first_sentence(goal.get('text'))}"
    )
    return {
        "kind": "goal",
        "id": goal["task_id"],
        "text": text.strip(),
        "detail": str(goal.get("text") or ""),
    }


def _capped(lines: Sequence[str]) -> tuple[str, ...]:
    if len(lines) <= MAX_LINES:
        return tuple(lines)
    rest = len(lines) - (MAX_LINES - 1)
    return tuple(lines[: MAX_LINES - 1]) + (f"and {rest} more",)


@dataclass(frozen=True)
class Facts:
    """The facts a brief is composed from; every field is read from a store."""

    since: datetime
    now: datetime
    #: GAGOS's deliveries: ``pr_url``, ``created_at`` (ISO).
    deliveries: tuple[Mapping[str, Any], ...] = ()
    #: The pull requests GAGOS has seen merged.
    merged: frozenset[str] = frozenset()
    #: Its proposals since *since*: ``status`` of each.
    proposal_statuses: tuple[str, ...] = ()
    #: Goals it took since *since*.
    goals_taken: int = 0
    #: ``status()`` of the mission envelope and of the skill envelope.
    mission_envelope: Mapping[str, Any] = field(default_factory=dict)
    skill_envelope: Mapping[str, Any] = field(default_factory=dict)
    #: Organs not green whose reason asks for him: (id, name, reason).
    organ_waits: tuple[tuple[int, str, str], ...] = ()
    stop_engaged: bool = False
    #: When the newest backup was made; ``None``: there is none. Said only when
    #: *backups_read*.
    newest_backup: datetime | None = None
    backups_read: bool = False
    #: Its hours: ``day`` (slot), ``status``, ``reason``, ``updated_at``.
    hours: tuple[Mapping[str, Any], ...] = ()
    #: Its changes not yet judged (``proposed``): ``rel``, ``created_at``,
    #: ``reviewed`` (the reviewers who have judged it, comma-separated),
    #: oldest first.
    unjudged: tuple[Mapping[str, Any], ...] = ()
    #: Every change needs each of these to accept it before delivery.
    required_reviewers: tuple[str, ...] = REQUIRED_REVIEWERS
    #: The plan CLIs that cannot sign in since their last answer: ``family``,
    #: ``failing_since``, ``failures``, ``detail`` (the ledger's
    #: ``plan_sign_in``).
    sign_in: tuple[Mapping[str, Any], ...] = ()
    #: The plan CLIs at a usage limit since their last answer: ``family``,
    #: ``limited_since``, ``last_limited_at``, ``calls``, ``detail`` (the
    #: ledger's ``plan_limit``).
    limits: tuple[Mapping[str, Any], ...] = ()
    #: Goals waiting for the operator's word, because the clerk escalated them or
    #: their council warns: ``task_id``, ``rel``, ``text``, ``severity``, ``area``,
    #: ``warning``, oldest first.
    escalated: tuple[Mapping[str, Any], ...] = ()
    #: Every open pull request, whoever opened it, as the health watch last read
    #: them: ``number``, ``title``, ``state``, ``failing`` (check names).
    #: ``None``: never read.
    pulls: tuple[Mapping[str, Any], ...] | None = None
    #: When that was read; whether master's last finished checks failed then
    #: (``None``: not known), and whether newer ones were still running.
    pulls_read_at: datetime | None = None
    master_failed: bool | None = None
    master_running: bool = False
    #: The short list of HONEST_STATE.md, as it stands there.
    plan: Mapping[str, Any] | None = None
    #: Sentences about him that wait for his yes.
    sentences_waiting: int = 0
    #: What GAGOS asks after a day they used it (``thirty_days.question``).
    was_it_useful: Mapping[str, str] | None = None
    #: When the health watch ran lately. ``None``: there is no watch, so nothing
    #: tells sleep from silence and every hour counts.
    watch_runs: tuple[datetime, ...] | None = None


def _first_sentence(text: Any) -> str:
    first = re.split(r"(?<=[.!?])\s", " ".join(str(text or "").split()), maxsplit=1)[0]
    return first if len(first) <= _ASKED else first[: _ASKED - 1].rstrip() + "…"


def _when(value: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _ago(span: timedelta) -> str:
    minutes = int(span.total_seconds() // 60)
    if minutes < 2:
        return "just now"
    if minutes < 120:
        return f"{minutes} minutes ago"
    hours = minutes // 60
    return f"{hours} hours ago" if hours < 48 else f"{hours // 24} days ago"


def _silence(facts: Facts, last: datetime) -> str:
    """What to say of an hourly job whose *last* hour is long ago, or ""."""
    whole = facts.now - last
    awake, runs = whole, facts.watch_runs
    if runs is not None:
        moments = [last, *sorted(r for r in runs if last < r < facts.now), facts.now]
        steps = [after - before for before, after in zip(moments, moments[1:])]
        awake = sum((s for s in steps if s <= _WATCH_GAP), timedelta())
    since = f"{last.strftime('%Y-%m-%d %H:%M')} UTC"
    if awake > SILENT_AFTER:
        slept = awake < whole
        return (
            f"GAGOS's hourly job has been silent for {int(awake.total_seconds() // 3600)} hours "
            f"{'in which the laptop was awake ' if slept else ''}(last at {since})."
        )
    if runs is not None and facts.now - max(runs, default=last) > SILENT_AFTER:
        # Asleep, or both dead: from here that cannot be told apart.
        return (
            f"Neither GAGOS's hourly job nor its watch has run since {since}. After a "
            "sleep both start again by themselves within the hour."
        )
    return ""


def _github_lines(facts: Facts) -> tuple[list[str], list[str], list[str]]:
    """(waiting, broke, standing) from the health watch's last reading of the
    open pull requests and master."""
    if facts.pulls is None or facts.pulls_read_at is None:
        unread = (
            "I have not read GitHub, so I cannot say which pull requests are ready."
        )
        return [], [], [unread]
    age = facts.now - facts.pulls_read_at
    ago = _ago(age)
    old = age > PULLS_FRESH
    waiting: list[str] = []
    broke: list[str] = []
    standing = [f"I last read GitHub {ago}."]
    for pull in sorted(facts.pulls, key=lambda p: int(p["number"])):
        name = f"{PULL_REQUEST}{pull['number']}"
        state = pull.get("state")
        title = str(pull.get("title") or "").strip()
        if len(title) > _TITLE_SHOWN:
            title = title[: _TITLE_SHOWN - 1].rstrip() + "…"
        titled = f": {title}" if title else "."
        if state == "ready" and pull.get("failing"):
            # GitHub cancels a check it has no machine for; the ones master
            # requires have passed.
            missed = ", ".join(str(n) for n in pull["failing"])
            titled = f" ({missed} did not run){titled}"
        if state == "outside":
            # A stranger's: never called ready, and its title is their words.
            waiting.append(
                f"{name} comes from outside this repository. "
                "Read it before you merge it."
            )
        elif state == "ready":
            waiting.append(
                f"{name} was ready for your merge {ago}{titled}"
                if old
                else f"{name} is ready for your merge{titled}"
            )
        elif state == "behind":
            waiting.append(
                f"{name} needed your Update branch click {ago}{titled}"
                if old
                else f"{name} needs your Update branch click, then its checks "
                f"run once more{titled}"
            )
        elif old:
            continue  # long since finished, or fixed
        elif state == "conflict":
            standing.append(f"{name} conflicts with master and cannot merge yet.")
        elif state == "failing":
            names = [str(n) for n in pull.get("failing") or []]
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            standing.append(f"{name} has failing checks: {', '.join(names[:3])}{more}.")
        elif state == "running":
            standing.append(f"{name}: its checks are still running.")
        elif state == "draft":
            standing.append(f"{name} is a draft.")
        else:
            standing.append(
                f"{name} passed its checks, but GitHub does not let it merge yet."
            )
    if facts.master_failed is not None and not old:
        newer = "; newer ones are still running." if facts.master_running else "."
        if facts.master_failed:
            broke.append(MASTER_FAILED + newer)
        else:
            standing.append("Master's checks passed" + newer)
    return waiting, broke, standing


def compose(facts: Facts) -> Brief:
    """The brief, from *facts* alone: deterministic, no model, no store."""
    did: list[str] = []
    recent = [
        d
        for d in facts.deliveries
        if (w := _when(d.get("created_at"))) is not None and w >= facts.since
    ]
    delivered = sorted({_pr(d["pr_url"]) for d in recent if d.get("pr_url")})
    if delivered:
        did.append(
            f"Delivered {_plural(len(delivered), 'pull request')}: {', '.join(delivered)}."
        )
    counts: dict[str, int] = {}
    for status in facts.proposal_statuses:
        counts[status] = counts.get(status, 0) + 1
    judged = [
        (counts.get("delivered", 0) + counts.get("accepted", 0), "accepted"),
        (counts.get("rejected", 0), "rejected by its reviewer"),
        (counts.get("refused", 0), "refused before review"),
    ]
    parts = [f"{n} {what}" for n, what in judged if n]
    if parts:
        did.append(f"Its changes: {', '.join(parts)}.")
    if facts.goals_taken:
        did.append(f"Took {_plural(facts.goals_taken, 'goal')}.")

    waiting: list[str] = []
    open_prs = sorted(
        {
            d["pr_url"]
            for d in facts.deliveries
            if d.get("pr_url") and d["pr_url"] not in facts.merged
        },
        key=lambda u: int(m.group(1)) if (m := _PR_NUMBER.search(u)) else 0,
    )
    github_waiting, github_broke, standing = _github_lines(facts)
    waiting.extend(github_waiting)
    if facts.pulls is None:
        # Only while GitHub was never read: GAGOS's own record never learns that
        # one was closed unmerged, and six such lines hid the pull requests that
        # did wait on him (audit F0451).
        for url in open_prs:
            waiting.append(f"GAGOS's pull request {_pr(url)} is not yet seen merged.")
    mission = facts.mission_envelope
    if not mission.get("live"):
        waiting.append(
            "No mission envelope is live"
            + (f" ({mission['reason']})" if mission.get("reason") else "")
            + ", so GAGOS starts no council missions."
        )
    skill = facts.skill_envelope
    if skill and not skill.get("live"):
        waiting.append(
            "No skill envelope is live"
            + (f" ({skill['reason']})" if skill.get("reason") else "")
            + ", so GAGOS activates no skills."
        )
    # 2026-12-08, his choice A: a council goal the clerk escalates runs only on
    # his word. The self-critic's first two of that day waited unseen.
    questions: list[Mapping[str, Any]] = (
        [facts.was_it_useful] if facts.was_it_useful else []
    )
    questions += [goal_question(goal) for goal in facts.escalated]
    if facts.sentences_waiting:
        n = facts.sentences_waiting
        questions.append(
            {
                "kind": "sentences",
                "id": "sentences",
                "text": f"May I remember this about you? {_plural(n, 'sentence')} "
                f"{'waits' if n == 1 else 'wait'} for your yes.",
            }
        )
    for organ_id, name, reason in facts.organ_waits:
        waiting.append(
            f"Organ {organ_id} ({name}) waits on you: {_first_clause(reason)}."
        )

    broke: list[str] = []
    #: Each plan reviewer that cannot judge now, and why, for the stall below.
    out: dict[str, str] = {}
    # 2026-12-01 to 12-06 every Claude call of GAGOS's hours failed with "OAuth
    # session expired"; the brief said only that changes waited to be judged,
    # once. Said with its cause and what brings it back, again each day.
    for row in facts.sign_in:
        since = _when(row.get("failing_since"))
        if since is None:
            continue
        cli = _SIGN_IN_CLI.get(str(row.get("family")), str(row.get("family")))
        out[str(row.get("family"))] = f"{cli[0]} cannot sign in until you {cli[1]}"
        days = (facts.now - since).days
        broke.append(
            f"GAGOS cannot sign in to {cli[0]} since "
            f"{since.strftime('%Y-%m-%d %H:%M')} UTC"
            + (f", {_plural(days, 'day')}" if days >= 1 else "")
            + f" ({_plural(int(row.get('failures') or 0), 'call')} refused"
            + (f": {_cause(str(row['detail']))}" if row.get("detail") else "")
            + f"); its writers and reviewer wait until you {cli[1]}."
        )
    # 2026-12-08 a 5-hour limit on his plan refused 12 calls of the 08:50 UTC
    # hour; the doorbell said nothing. Said once while it lasts: no count, so
    # the line stays the same and the doorbell rings at its start.
    for row in facts.limits:
        since = _when(row.get("limited_since"))
        last = _when(row.get("last_limited_at"))
        if since is None or last is None or facts.now - last > LIMIT_FRESH:
            continue
        cli = _SIGN_IN_CLI.get(str(row.get("family")), (str(row.get("family")), ""))
        lifts = _lifts(str(row.get("detail") or ""))
        out.setdefault(
            str(row.get("family")),
            f"{cli[0]} is at your plan's usage limit"
            + (f" ({lifts})" if lifts else ", until it lifts"),
        )
        broke.append(
            f"{cli[0]} has been at your plan's usage limit since "
            f"{since.strftime('%Y-%m-%d %H:%M')} UTC"
            + (f" ({_cause(str(row['detail']))})" if row.get("detail") else "")
            + "; GAGOS's work on it rests until the limit lifts."
        )
    if facts.stop_engaged:
        broke.append(
            "The emergency stop is engaged; GAGOS does nothing until you clear it."
        )
    if facts.backups_read:
        made = facts.newest_backup
        if made is None:
            broke.append("There is no backup of your data.")
        elif facts.now - made > BACKUP_MISSING_AFTER:
            # The date, not the days since: the doorbell rings once for it.
            day = made.astimezone()
            broke.append(
                f"There has been no backup since {day.day} {day:%B}; one should be "
                "made every night."
            )
    for hour in facts.hours:
        when = _when(hour.get("updated_at"))
        if when is None or when < facts.since:
            continue
        if hour.get("status") != "ran":
            broke.append(
                f"Hour {hour.get('day')} was {hour.get('status')}: {hour.get('reason')}."
            )
        elif hour.get("reason"):
            broke.append(f"Hour {hour.get('day')} failed: {hour.get('reason')}.")
    # A change left unjudged for hours is a stall even while every hour runs
    # (2026-11-24 to 11-28: one change waited 4 days for its reviewer, the
    # operator's plan at its usage limit, and the brief said nothing).
    stuck = [
        (when, u)
        for u in facts.unjudged
        if (when := _when(u.get("created_at"))) is not None
        and facts.now - when > UNJUDGED_AFTER
    ]
    if stuck:
        when, oldest = min(stuck, key=lambda pair: pair[0])
        # 2026-12-09 to 12-12 Codex judged every change, and all of them waited
        # three days for Claude Code's review at its weekly limit. The brief
        # said the limit and the wait apart, never that one held the other.
        reviewed_by = set(str(oldest.get("reviewed") or "").split(","))
        held = [
            out[r]
            for r in facts.required_reviewers
            if r not in reviewed_by and r in out
        ]
        names = " and ".join(
            _SIGN_IN_CLI.get(r, (r, ""))[0] for r in facts.required_reviewers
        )
        broke.append(
            f"GAGOS's changes have waited more than "
            f"{int(UNJUDGED_AFTER.total_seconds() // 3600)} hours to be judged "
            f"(the oldest, {PurePosixPath(str(oldest.get('rel'))).name}, since "
            f"{when.strftime('%Y-%m-%d %H:%M')} UTC)"
            + (
                f". Delivery is held: every change needs {names} to accept it, "
                f"and {'; '.join(held)}."
                if held
                else "."
            )
        )
    last = max(
        (w for h in facts.hours if (w := _when(h.get("updated_at"))) is not None),
        default=None,
    )
    if last is None:
        broke.append("GAGOS's hourly job has no recorded hour.")
    elif facts.now - last > SILENT_AFTER and (silence := _silence(facts, last)):
        broke.append(silence)

    return Brief(
        since=facts.since.isoformat(),
        now=facts.now.isoformat(),
        did=tuple(did),
        waiting=tuple(waiting),
        broke=tuple(broke + github_broke),
        standing=tuple(standing),
        plan=facts.plan,
        questions=tuple(questions),
    )


# -- reading the stores (read-only) ---------------------------------------------


def _readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def ledger_facts(ledger_db: Path, since: datetime) -> dict[str, Any]:
    """Deliveries, merges, proposals, goals and hours from GAGOS's daily ledger."""
    if not ledger_db.is_file():
        return {}
    cutoff = since.isoformat()
    conn = _readonly(ledger_db)
    try:
        deliveries = tuple(
            dict(r)
            for r in conn.execute(
                "SELECT pr_url, created_at FROM deliveries "
                "WHERE outcome = 'delivered' AND pr_url IS NOT NULL AND pr_url != ''"
            )
        )
        merged = frozenset(r[0] for r in conn.execute("SELECT pr_url FROM merged_prs"))
        statuses = tuple(
            r[0]
            for r in conn.execute(
                "SELECT status FROM proposals WHERE created_at >= ?", (cutoff,)
            )
        )
        taken = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status = 'taken' AND updated_at >= ?",
            (cutoff,),
        ).fetchone()[0]
        hours = tuple(
            dict(r)
            for r in conn.execute(
                "SELECT day, status, reason, updated_at FROM days "
                "ORDER BY updated_at DESC LIMIT 48"
            )
        )
        unjudged = tuple(
            dict(r)
            for r in conn.execute(
                "SELECT p.rel, p.created_at, (SELECT group_concat(r.reviewer) "
                "FROM reviews r WHERE r.proposal_id = p.proposal_id) AS reviewed "
                "FROM proposals p WHERE p.status = 'proposed' "
                "ORDER BY p.created_at LIMIT 20"
            )
        )
        try:
            sign_in = tuple(
                dict(r)
                for r in conn.execute(
                    "SELECT family, failing_since, failures, detail FROM plan_sign_in "
                    "WHERE failing_since IS NOT NULL ORDER BY family"
                )
            )
        except sqlite3.OperationalError:  # a ledger from before the record
            sign_in = ()
        try:
            limits = tuple(
                dict(r)
                for r in conn.execute(
                    "SELECT family, limited_since, last_limited_at, calls, detail "
                    "FROM plan_limit ORDER BY family"
                )
            )
        except sqlite3.OperationalError:  # a ledger from before the record
            limits = ()
        escalated = escalated_waiting(conn)
    finally:
        conn.close()
    return {
        "deliveries": deliveries,
        "merged": merged,
        "proposal_statuses": statuses,
        "goals_taken": int(taken),
        "hours": hours,
        "unjudged": unjudged,
        "sign_in": sign_in,
        "limits": limits,
        "escalated": escalated,
    }


def escalated_waiting(conn: sqlite3.Connection) -> tuple[dict[str, Any], ...]:
    """The open goals that wait for the operator's word, oldest first: the same set
    as the ledger's ``escalated_waiting``, read here without writing (a ledger from
    before any of the tables has none)."""
    try:
        rows = conn.execute(
            "SELECT t.task_id, t.rel, t.text, i.clerk, "
            "CASE WHEN m.state = ? THEN m.reason ELSE '' END AS warning "
            "FROM tasks t LEFT JOIN goal_intake i ON i.task_id = t.task_id "
            "LEFT JOIN goal_missions m ON m.id = ("
            "SELECT max(id) FROM goal_missions WHERE task_id = t.task_id) "
            "WHERE t.status = 'open' "
            "AND t.task_id NOT IN (SELECT task_id FROM operator_lets) "
            "AND (m.state = ? OR (i.state = 'escalated' "
            "AND t.task_id IN (SELECT task_id FROM council_goals))) "
            "ORDER BY t.created_at",
            (WARNED, WARNED),
        ).fetchall()
    except sqlite3.OperationalError:
        return ()
    out = []
    for r in rows:
        try:
            triage = (json.loads(r["clerk"] or "{}") or {}).get("triage") or {}
        except ValueError:
            triage = {}
        out.append(
            {
                "task_id": r["task_id"],
                "rel": r["rel"],
                "text": r["text"],
                "severity": triage.get("severity"),
                "area": triage.get("area"),
                "warning": str(r["warning"] or ""),
            }
        )
    return tuple(out)


#: Who an organ that is not green waits on, by what its recorded reason asks
#: for: the ONE rule the brief and GAGOS's self-model both read (2026-11-24:
#: each had its own, and they named different organs).
OWNER_GAGOS, OWNER_OPERATOR, OWNER_OUTSIDE = "gagos", "operator", "outside"


def organ_owner(blocker: str) -> str:
    """``outside`` for another machine or a human red-team, ``operator`` for an
    attestation (or a stale one), else ``gagos``. Outside is asked first: a
    blocker that says no signature can discharge it names attestation only to
    say so (2026-11-29, organ 55's outside-machine blocker was read as his)."""
    lowered = str(blocker or "").lower()
    if (
        "outside-machine" in lowered
        or "machine other than" in lowered
        or "human red-team" in lowered
    ):
        return OWNER_OUTSIDE
    if "attestation" in lowered:
        return OWNER_OPERATOR
    return OWNER_GAGOS


def organ_reason(organ: Mapping[str, Any]) -> str:
    return str((organ.get("known_blockers") or [""])[0])


def organs_waiting_on_operator(
    organs: Iterable[Mapping[str, Any]],
) -> tuple[tuple[int, str, str], ...]:
    """Organs not green whose reason asks for him: (id, name, reason)."""
    return tuple(
        (int(o["organ_id"]), str(o.get("name", "")), organ_reason(o))
        for o in organs
        if o.get("status") != "green" and organ_owner(organ_reason(o)) == OWNER_OPERATOR
    )


_EXITED = re.compile(r"^.*?exited -?\d+:\s*")


def _cause(detail: str, limit: int = 90) -> str:
    """What a plan CLI said, without its exit code: "Failed to authenticate:
    OAuth session expired and could not be refreshed"."""
    said = _EXITED.sub("", detail.strip()).strip().rstrip(".")
    return said if len(said) <= limit else said[: limit - 1].rstrip() + "…"


#: When a plan CLI says its limit lifts, in its own words: Claude Code's
#: "resets Dec 12, 9:30pm (Asia/Kolkata)", Codex's "try again at 10:22 PM".
_LIFTS = re.compile(r"\b(resets [^·]+?|try again at [^.]+?)\s*(?:·|\.(?:\s|$)|$)")


def _lifts(detail: str) -> str:
    match = _LIFTS.search(detail)
    return match.group(1).strip() if match else ""


def _first_clause(text: str, limit: int = 110) -> str:
    clause = str(text or "").split(": ")[0].split(". ")[0].rstrip(".")
    return clause if len(clause) <= limit else clause[: limit - 1].rstrip() + "…"


def organ_ledger(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def open_pulls(path: Path) -> dict[str, Any]:
    """The health watch's last reading of GitHub (``tools/health_watch.py``
    writes it). One that cannot be read counts as never made."""
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
        pulls = tuple(
            p
            for p in seen["pulls"]
            if isinstance(p, dict) and isinstance(p.get("number"), int)
        )
        read_at = _when(seen["read_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if read_at is None:
        return {}
    failed = seen.get("master_failed")
    return {
        "pulls": pulls,
        "pulls_read_at": read_at,
        "master_failed": failed if isinstance(failed, bool) else None,
        "master_running": seen.get("master_running") is True,
    }


def watch_runs(log: Path) -> tuple[datetime, ...] | None:
    """When the health watch ran lately, from the end of its *log*, oldest first.
    ``None``: there is no watch here."""
    try:
        with log.open("rb") as runs:
            runs.seek(max(0, log.stat().st_size - _WATCH_TAIL))
            tail = runs.read().decode("utf-8", "replace")
    except OSError:
        return None
    found = (_when(ran) for ran in _WATCH_RAN.findall(tail))
    return tuple(when for when in found if when is not None)


def short_list(path: Path) -> dict[str, Any] | None:
    """What is open, waits for him and is decided, from the top of *path*
    (HONEST_STATE.md): ``as_of`` and the three lists. ``None``: it has none."""
    try:
        with path.open(encoding="utf-8") as state:
            found = _PLAN.search(state.read(_PLAN_WITHIN))
    except (OSError, UnicodeDecodeError):
        return None
    if found is None:
        return None
    lists: dict[str, list[str]] = {part: [] for part in _PLAN_PARTS.values()}
    into: list[str] | None = None
    for line in found[2].splitlines():
        if line.startswith("### "):
            into = lists.get(_PLAN_PARTS.get(line[4:].strip().lower(), ""))
        elif line.startswith("- ") and into is not None:
            into.append(line[2:].strip())
    return {"as_of": found[1], **lists}


def gather(
    *,
    since: datetime,
    now: datetime,
    ledger_db: Path,
    organ_ledger_path: Path,
    mission_envelope: Mapping[str, Any],
    skill_envelope: Mapping[str, Any],
    stop_engaged: bool,
    pulls_path: Path | None = None,
    backup_dir: Path | None = None,
    state_path: Path | None = None,
    sentences_waiting: int = 0,
    was_it_useful: Mapping[str, str] | None = None,
    watched: tuple[datetime, ...] | None = None,
) -> Brief:
    """The brief from the stores as they are now; reads only."""
    found = ledger_facts(ledger_db, since)
    if pulls_path is not None:
        found |= open_pulls(pulls_path)
    if backup_dir is not None:
        age = newest_backup_age_seconds(backup_dir)
        found |= {
            "backups_read": True,
            "newest_backup": None if age is None else now - timedelta(seconds=age),
        }
    if state_path is not None:
        found["plan"] = short_list(state_path)
    return compose(
        Facts(
            since=since,
            now=now,
            mission_envelope=mission_envelope,
            skill_envelope=skill_envelope,
            organ_waits=organs_waiting_on_operator(organ_ledger(organ_ledger_path)),
            stop_engaged=stop_engaged,
            sentences_waiting=sentences_waiting,
            was_it_useful=was_it_useful,
            watch_runs=watched,
            **found,
        )
    )


__all__ = [
    "BACKUP_MISSING_AFTER",
    "Brief",
    "Facts",
    "LIMIT_FRESH",
    "MASTER_FAILED",
    "MAX_LINES",
    "PULLS_FRESH",
    "PULL_REQUEST",
    "SILENT_AFTER",
    "UNJUDGED_AFTER",
    "organ_owner",
    "organs_waiting_on_operator",
    "compose",
    "gather",
    "ledger_facts",
    "open_pulls",
    "short_list",
    "watch_runs",
]
