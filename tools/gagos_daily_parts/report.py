"""report: the day's work in Markdown; D15's reflector; completion."""

from __future__ import annotations

import argparse
import json
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from aios import config
from aios.maintenance.daily_work import (
    ARM_ON,
    ARM_OFF,
    REFLECT_PER_SIDE,
    REFLECTIONS_PER_BATCH,
    REFLECTOR_SYSTEM,
    ReflectionRefused,
    parse_reflection,
    reflection_prompt,
    REQUIRED_REVIEWERS,
    REVIEWERS,
    TASK_STATUSES,
    DailyLedger,
    missing_tests,
)
from aios.maintenance.sandbox_tests import SandboxVerdict
from tools.gagos_daily_parts.writers import CLAUDE_WRITERS
from tools.gagos_daily_parts.goals import RETURNED
from tools import gagos_daily as _g


def task_section(led: DailyLedger, scrub=lambda text: text) -> list[str]:
    """The report's lines on the operator's tasks: counts by status, and each
    task still moving (open, or taken and not yet delivered). Never his words."""
    progress = led.task_progress()
    if not progress:
        return []
    by = Counter(t["status"] for t in progress)
    out = [
        "**Tasks** (the operator's, in his words; "
        + ", ".join(f"{s} {by[s]}" for s in TASK_STATUSES)
        + "):"
    ]
    intakes = led.intakes()
    missions = led.originations()
    theirs = led.held_for_council()
    for t in progress:
        # A task over several files names each, and each one's proposal.
        files = ", ".join(f"`{scrub(rel)}`" for rel in t["files"])
        council = " (the council's goal)" if t["task_id"] in theirs else ""
        if t["status"] == "open" and t["task_id"] in intakes:
            seen = intakes[t["task_id"]]
            why = f" ({scrub(seen['reason'])})" if seen.get("reason") else ""
            out.append(
                f"- `{t['task_id']}` in {files}{council}: with the clerk, "
                f"{seen['state']}{why}"
            )
        elif t["status"] == "open":
            out.append(f"- `{t['task_id']}` in {files}{council}: open")
        elif t["status"] == "taken":
            p = t["proposal"]
            if len(t["proposals"]) > 1:
                made = ", proposals " + ", ".join(
                    f"`{m['proposal_id']}` ({scrub(m['rel'])}) {m['status']}"
                    for m in t["proposals"]
                )
            else:
                made = f", proposal `{p['proposal_id']}` {p['status']}" if p else ""
            out.append(f"- `{t['task_id']}` in {files}: taken" + made)
        if t["task_id"] in missions:
            m = missions[t["task_id"]]
            why = f" ({scrub(m['reason'])})" if m.get("reason") else ""
            what = f"mission `{m['mission_id']}` " if m.get("mission_id") else ""
            out.append(f"  - with the council: {what}{m['state']}{why}")
    return [*out, ""]


#: A mission's latest state, as the report says it (RUN_STATES and SLOT_SPENT).
MISSION_STATES = {
    "completed": "completed",
    "failed": "failed in deliberation",
    "blocked": "blocked by the council",
    "run_failed": "failed in its run",
    "run_refused": "refused at its run by the envelope",
    RETURNED: "given back, never judged",
    "awaiting_approval": "not yet run",
}


def mission_section(led: DailyLedger) -> list[str]:
    """How many of the operator's goals the council completed (2026-11-13):
    every mission a goal became, by its latest state, in all and by the day it
    was sent. Completed is written, verified in the sandbox, accepted by the
    reviewer and promoted; the rate is of the missions decided, not of those
    still to run. Descriptive: the operator writes the goals and signs the
    envelopes, so it measures the council on his goals and nothing else."""
    every = led.missions()
    if not every:
        return []

    def counts(missions: list[dict]) -> str:
        by = Counter(m["state"] for m in missions)
        # A run whose sandbox could not run decided nothing (2026-11-15).
        decided = len(missions) - by["awaiting_approval"] - by[_g.RETURNED]
        rate = (
            f" ({100 * by['completed'] // decided}% of {decided} decided)"
            if decided
            else ""
        )
        named = [
            f"{label} {by[state]}"
            for state, label in MISSION_STATES.items()
            if by[state] and state != "completed"
        ]
        other = sum(n for state, n in by.items() if state not in MISSION_STATES)
        return (
            f"sent {len(missions)}; completed {by['completed']}{rate}"
            + "".join(f"; {part}" for part in named)
            + (f"; other {other}" if other else "")
        )

    days: dict[str, list[dict]] = {}
    for m in every:
        days.setdefault(m["sent_at"][:10], []).append(m)
    return [
        "**The council's missions** (the operator's goals, each sent inside his "
        "envelope; by its latest state):",
        f"- in all: {counts(every)}",
        *(f"- {day}: {counts(ms)}" for day, ms in sorted(days.items())),
        *colony_lines(led),
        "",
    ]


def colony_lines(led: DailyLedger) -> list[str]:
    """The ant colony's part in the missions (2026-11-14): goals over several
    files it worked, how their parts were found, and how they ended."""
    runs = led.colony_runs()
    if not runs:
        return []
    split = [r for r in runs if r["scout"] != "single"]
    done = sum(1 for r in split if r["outcome"] == "completed")
    return [
        f"- the colony: {len(runs)} goal(s) over several files; "
        f"{len(split)} split into parts ({sum(len(r['parts']) for r in split)} "
        f"parts in all, {sum(1 for r in split if r['scout'] == 'reused')} by a "
        f"verified split reused), {done} of them completed; "
        f"{len(runs) - len(split)} worked as one part"
    ]


def report(
    led: DailyLedger,
    *,
    day: str | None = None,
    in_pr: list[str] | None = None,
    footer: str = "",
    scrub=None,
    only: list[str] | None = None,
    aliveness: list[str] | None = None,
) -> str:
    """The day's work, every proposal and what happened to it (refused and
    rejected ones too: an honest day shows its misses), then D14's running
    numbers and the credits. *in_pr* marks the proposals a daily PR carries.
    *scrub* is applied to every free text -- the operator's direction, refusals,
    reasons, the clerk's words -- before a report leaves the machine (Codex's
    review of #566: a PR body carried his raw direction notes to GitHub)."""
    s = scrub or (lambda text: text)
    every = led.proposals()
    chosen = [p for p in every if day is None or p["day"] == day]
    # *only*: the per-proposal sections of these alone, the rest counted (a PR
    # body over GitHub's limit, 2026-11-11).
    others = [p for p in chosen if only is not None and p["proposal_id"] not in only]
    if only is not None:
        chosen = [p for p in chosen if p["proposal_id"] in only]
    by = Counter(p["status"] for p in every)
    reviewed = [led.reviews(p["proposal_id"]) for p in every]
    done = [r for r in reviewed if all(x in r for x in REQUIRED_REVIEWERS)]
    # Codex reviewed too until 2026-11-02; how often the two disagreed stays.
    both = [r for r in reviewed if all(x in r for x in REVIEWERS)]
    disagree = [r for r in both if r["codex"]["verdict"] != r["claude"]["verdict"]]
    blocked = [d for d in led.days() if d["status"] == "blocked"]
    out = [f"## GAGOS daily work{f' — {day}' if day else ''}", ""]
    direction = _g.load_direction(_g._direction_path())
    if direction.notes or direction.rules or direction.focus or direction.avoid:
        out += [
            f"**The operator's direction in force** (updated {direction.updated}):",
            *(f"- {s(note)}" for note in direction.notes),
            *([f"- rules: {', '.join(direction.rules)}"] if direction.rules else []),
            *(
                [f"- focus first: {', '.join(direction.focus)}"]
                if direction.focus
                else []
            ),
            *([f"- never: {', '.join(direction.avoid)}"] if direction.avoid else []),
            "",
        ]
    out += [
        "**D14 so far** (every proposal in the ledger; descriptive, not a test):",
        f"- proposals: {len(every)}; refused by the unattended checks or the model: "
        f"{by['refused']}; awaiting review: {by['proposed']}",
        f"- reviewed: {len(done)}; accepted: "
        f"{sum(1 for r in done if all(r[x]['verdict'] == 'accept' for x in REQUIRED_REVIEWERS))}; "
        f"Codex and Claude Code disagreed (while both reviewed, until 2026-11-02): "
        f"{len(disagree)}",
        f"- delivered: {by['delivered']}; stale: {by['stale']}; failed delivery checks: {by['failed']}",
        f"- batches blocked (days until 2026-11-02, hours since): {len(blocked)}",
        "- merged and reverted are not tracked automatically yet; read them from master.",
        "",
        (
            "**D15** (a playbook per rule; counts only until the stopping rule): "
            + ", ".join(f"{arm.upper()} {n}" for arm, n in d15_counts(led).items())
            + " decided in the population"
            if _g.D15_PLAYBOOK_ON
            else "**D15** ended at its stopping rule (240 decided, 2026-12-01) and "
            "was not met; the playbook is off, as pre-registered."
        ),
        "",
        "**Completion** (GAGOS's own measures each hour on master; `score` prints "
        "them):",
        *score_lines(led.measures()),
        "",
    ]
    out += task_section(led, s)
    out += mission_section(led)
    # 2026-11-12: which parts of GAGOS did real work (organ 52's pulse), so a
    # silent organ is seen every day, not found by accident.
    out += [s(line) for line in aliveness or []]
    month = _g._month()
    spent = led.month_spend(month)
    out += [
        f"**The workforce** (AWS {month}, from the tokens reported, priced high: "
        f"${sum(spent.values()):.2f} of the operator's ${_g.MONTHLY_AWS_USD:.0f}):",
        *(
            f"- {_g.model_name(m)}: {w} accepted of {d} decided; "
            + (
                "on the operator's plan"
                if m in _g.PLAN_WRITERS
                else f"${spent.get(m, 0.0):.2f} this month"
            )
            for m, (w, d) in sorted(led.model_outcomes().items())
        ),
        "",
        *_g.efficiency(every, sum(spent.values())),
    ]
    if others:
        kinds = Counter(p["status"] for p in others)
        out += [
            f"**This day's {len(others)} other proposal(s)** ("
            + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))
            + f") are in the day's full report, `reports/{day}.md` in GAGOS's data "
            "on the operator's laptop: listed here they would pass GitHub's limit.",
            "",
        ]
    for p in chosen:
        reviews = led.reviews(p["proposal_id"])
        carried = " (in this PR)" if in_pr and p["proposal_id"] in in_pr else ""
        out += [
            f"### {p['rule']} in `{p['rel']}` — {p['status']}{carried}",
            f"proposal `{p['proposal_id']}`, written by {_g.model_name(p['model'])}, "
            f"base `{p['base_commit'][:12]}`",
        ]
        if p.get("group_id"):
            out.append(
                f"- one of the files of task `{p['group_id']}`: judged, tested and "
                "delivered with the others"
            )
        if p["refusal"]:
            out.append(f"- refused: {s(p['refusal'])}")
        if p.get("sandbox"):
            tests = SandboxVerdict.from_json(p["sandbox"])
            out.append(
                f"- tests in the sandbox: **{tests.outcome}**: {s(tests.summary)}"
            )
        if p.get("prescreen"):
            word = json.loads(p["prescreen"])
            out.append(
                f"- the council's Critique queen (advisory): **{word.get('verdict')}**: "
                f"{s(str(word.get('reason') or ''))}"
            )
        for r in _g.REVIEW_ORDER:
            if r in reviews:
                rv = reviews[r]
                out.append(
                    f"- {_g.REVIEWER_LABELS[r]} ({_g.model_name(rv['model'])}): "
                    f"**{rv['verdict']}**: {s(rv['reason'])}"
                )
            elif r in REQUIRED_REVIEWERS and p["status"] in ("proposed", "rejected"):
                out.append(f"- {_g.REVIEWER_LABELS[r]}: not yet reviewed")
        job = led.clerk_job(p["proposal_id"])
        if job:
            if job["status"] == "completed":
                out.append(
                    f"- GAGOS's clerk ({job['model']}) on the disagreement: "
                    f"{s(job['summary'] or '')} Crux: {s(job['crux'] or '')}"
                )
            else:
                out.append(
                    f"- GAGOS's clerk could not summarise: {s(job['reason'] or '')}"
                )
        if p["diff"]:
            out += [
                "",
                "<details><summary>diff</summary>",
                "",
                _g._fence(p["diff"], "diff"),
                "",
                "</details>",
            ]
        out.append("")
    if in_pr:
        out += [*_g.credits(led, in_pr), ""]
    if footer:
        out += ["", footer]
    return "\n".join(out)


def cmd_report(args: argparse.Namespace) -> int:
    text = report(_g.ledger(), day=args.day, aliveness=_g.aliveness_lines())
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


# --------------------------------------------------------------------- D15: the reflector

#: The reflector's model (D15): Claude Sonnet through Claude Code on the
#: operator's plan, through the one gateway, sealed and tool-less.
REFLECTOR = CLAUDE_WRITERS[0]


def reflection_evidence(rows: list[dict]) -> tuple[list[str], list[str]]:
    """Why a rule's recent proposals were or were not accepted, newest first,
    up to :data:`REFLECT_PER_SIDE` a side: reviewer reasons, check refusals and
    sandbox summaries, never code, scrubbed for egress."""
    accepted: list[str] = []
    other: list[str] = []
    for p in rows:
        side = accepted if p["outcome"] else other
        if len(side) >= REFLECT_PER_SIDE:
            continue
        said = [f"reviewer: {rv['reason']}" for rv in (p.get("reviews") or {}).values()]
        if p.get("refusal"):
            said.append(f"refused: {p['refusal']}")
        if p.get("sandbox"):
            said.append(f"tests: {SandboxVerdict.from_json(p['sandbox']).summary}")
        if said:
            side.append(_g.egress_redact(" | ".join(said))[:600])
    return accepted, other


def reflect(led: DailyLedger, rule: str, complete) -> str:
    """One reflection on *rule* (D15): the reflector reads its playbook and the
    reasons behind recent outcomes, and the curator keeps what it may. Marked
    reflected only when it ran; a failed call changes nothing."""
    accepted, other = reflection_evidence(led.decided_for(rule))
    entries = led.playbook(rule)
    prompt = reflection_prompt(rule, entries, accepted, other)
    altered = _g.would_be_altered(prompt, REFLECTOR_SYSTEM)
    if altered:
        led.mark_reflected(rule)
        return f"{rule}: not sent, {altered}"
    try:
        raw = complete(
            prompt,
            REFLECTOR_SYSTEM,
            f"gagos:{_g._slot()}:reflect:{rule}:{uuid.uuid4().hex[:8]}",
        )
        adds, retires = parse_reflection(raw)
    except ReflectionRefused as exc:
        # Read nothing: tried again next batch, like a failed call (D16).
        return f"{rule}: {exc}, tried next batch"
    except Exception as exc:  # the call failed: tried again next batch
        return f"{rule}: the reflector's call failed, tried next batch: {exc}"[:300]
    # An entry the privacy filter would alter would keep its ON arm's writers
    # from being asked at all: it is not kept.
    keep = [(k, t) for k, t in adds if _g.would_be_altered(t, "") is None]
    added, _ = led.add_playbook_entries(
        rule,
        keep,
        sources=[
            p["proposal_id"] for p in led.decided_for(rule)[: 2 * REFLECT_PER_SIDE]
        ],
    )
    known = {e["entry_id"] for e in entries}
    retired = [
        r
        for r in retires
        if r in known and led.retire_playbook_entry(r, "the reflector")
    ]
    led.mark_reflected(rule)
    return (
        f"{rule}: {len(added)} added, {len(retired)} retired, "
        f"{len(adds) - len(added)} not kept"
    )


#: D15 ended at its stopping rule (the 240th decided proposal, 2026-12-01
#: 17:34 UTC) and was NOT met: ON 61 of 126 accepted, OFF 55 of 114, the
#: difference +0.2 points (95% interval -12.3 to +12.6), H1 and H1c Holm p 1.0,
#: no harm (p 0.56); analysed 2026-12-06. As pre-registered ("Not met: ... the
#: playbook stays off by default after the run"), no writer is shown a
#: playbook, no finding is given an arm, none waits for a reflection, and the
#: reflector is not called. The playbooks and their credit stay in the ledger.
#: Turning it back on is the operator's decision, by a change here.
D15_PLAYBOOK_ON = False


def cmd_reflect(args: argparse.Namespace) -> int:
    """D15's reflections for this batch: at most :data:`REFLECTIONS_PER_BATCH`
    rules, the longest waiting first; then the credit is settled. While the
    playbook is off (:data:`D15_PLAYBOOK_ON`), only the credit is settled."""
    led = _g.ledger()
    credited = led.settle_playbook_credit()
    if credited:
        print(f"  D15: {credited} proposal(s) credited to the entries they were shown")
    if not _g.D15_PLAYBOOK_ON:
        print("  D15 ended at its stopping rule, not met: the playbook is off")
        return 0
    waiting = led.rules_awaiting_reflection()[
        : getattr(args, "limit", None) or REFLECTIONS_PER_BATCH
    ]
    if not waiting:
        print("  D15: no rule awaits a reflection")
        return 0
    allowed, why = _g.cloud_coding_allowed()
    if not allowed:
        print(f"  D15: no reflection, the egress law refuses the cloud ({why})")
        return 0
    complete = _g.governed_completer(
        REFLECTOR, getattr(args, "region", None) or config.BEDROCK_REGION
    )
    for rule in waiting:
        print(f"  D15 reflection, {reflect(led, rule, complete)}")
    return 0


def d15_counts(led: DailyLedger) -> dict[str, int]:
    """Decided proposals in D15's population, per arm (counts only)."""
    population = led.d15_population()
    return {
        arm: sum(1 for p in population if p["arm"] == arm) for arm in (ARM_ON, ARM_OFF)
    }


#: D15's stopping rule: this many decided proposals in the population, or this
#: many days after the first batch.
D15_STOP_N = 240
D15_STOP_DAYS = 30


def d15_at_stop(population: list[dict]) -> list[dict]:
    """The population as it stood when the stopping rule was reached: in the
    order decided, those decided within :data:`D15_STOP_DAYS` of the first,
    then at most the first :data:`D15_STOP_N`. GAGOS went on deciding
    proposals after the stop (2026-12-01 to 12-06, unseen); those are not in
    the one analysis."""
    rows = sorted(population, key=lambda r: (r["decided_at"], r["proposal_id"]))
    if not rows:
        return []
    first = datetime.fromisoformat(rows[0]["decided_at"])
    until = first + timedelta(days=D15_STOP_DAYS)
    inside = [r for r in rows if datetime.fromisoformat(r["decided_at"]) <= until]
    return inside[:D15_STOP_N]


def d15_analysis(population: list[dict]) -> dict:
    """D15's one analysis (H1, H1c, harm), as pre-registered."""
    from scipy.stats import fisher_exact

    def table(rows, key):
        on = [key(r) for r in rows if r["arm"] == ARM_ON]
        off = [key(r) for r in rows if r["arm"] == ARM_OFF]
        return [[sum(on), len(on) - sum(on)], [sum(off), len(off) - sum(off)]], on, off

    t1, on, off = table(population, lambda r: r["outcome"])
    findings: dict[tuple, dict] = {}
    for r in population:
        k = (r["rel"], r["rule"], r["base_digest"])
        findings.setdefault(k, {"arm": r["arm"], "outcome": 0})
        findings[k]["outcome"] |= r["outcome"]
    t2, _, _ = table(list(findings.values()), lambda r: r["outcome"])
    p1 = fisher_exact(t1, alternative="greater").pvalue
    p2 = fisher_exact(t2, alternative="greater").pvalue
    harm = fisher_exact(t1, alternative="less").pvalue
    ordered = sorted([("H1", p1), ("H1c", p2)], key=lambda x: x[1])
    holm, running = {}, 0.0
    for i, (name, pv) in enumerate(ordered):
        running = max(running, min(1.0, (len(ordered) - i) * pv))
        holm[name] = running

    def rate(xs: list[int]) -> float | None:
        return sum(xs) / len(xs) if xs else None

    return {
        "on": {"n": len(on), "accepted": sum(on), "rate": rate(on)},
        "off": {"n": len(off), "accepted": sum(off), "rate": rate(off)},
        "H1": {"p": p1, "holm": holm["H1"], "met": holm["H1"] < 0.05},
        "H1c": {
            "p": p2,
            "holm": holm["H1c"],
            "met": holm["H1c"] < 0.05,
            "findings": len(findings),
        },
        "harm": {"p": harm, "seen": harm < 0.05},
    }


def cmd_d15(args: argparse.Namespace) -> int:
    """D15's counts; with --final, its one analysis (only at the stopping rule)."""
    led = _g.ledger()
    counts = d15_counts(led)
    print(f"D15 decided in the population: ON {counts[ARM_ON]}, OFF {counts[ARM_OFF]}")
    if not args.final:
        print("  (rates and tests are computed once, at the stopping rule: --final)")
        return 0
    registered = d15_at_stop(led.d15_population())
    print(
        f"  the one analysis: {len(registered)} decided, the last at "
        f"{registered[-1]['decided_at'] if registered else '-'}"
    )
    print(json.dumps(d15_analysis(registered), indent=2, default=lambda o: o.item()))
    return 0


# --------------------------------------------------------------------- completion

#: GAGOS's completion scoreboard (the operator said yes on 2026-11-03; built
#: 2026-11-10): each hour's batch measures, on master, how far GAGOS is from
#: complete by its own measures. Name -> (what it counts, +1 when more is
#: better, -1 when fewer is, 0 when neither).
MEASURES: dict[str, tuple[str, int]] = {
    "warnings": ("warnings the checks find in GAGOS's editable files", -1),
    "in_reach": ("of them, of the rules GAGOS works on", -1),
    "waiting": ("of them, of rules whose fix can change behaviour or spans files", -1),
    "untested": ("frontend modules with no test beside them", -1),
    "can_skip": ("test files with a skip in them (a skip may be conditional)", -1),
    "organs_green": ("organs green in the organ ledger", 1),
    "organs": ("organs in the organ ledger", 0),
}
#: A skip in a test file, Python's or the frontend's.
_SKIP_MARK = re.compile(
    r"\bpytest\.mark\.skip(?:if)?\b|\bpytest\.skip\(|"
    r"\b(?:it|test|describe)\.(?:skip|skipIf|todo)\("
)
_FRONTEND_TEST = re.compile(r"\.(?:test|spec)\.[jt]sx?$")


def skipping_test_files(root: Path) -> list[str]:
    """Test files that can skip: the backend's ``tests/test_*.py`` and the
    frontend's ``*.test.*``/``*.spec.*`` under ``frontend/src``."""
    found = [
        *sorted((root / "tests").rglob("test_*.py")),
        *sorted(
            p
            for p in (root / "frontend" / "src").rglob("*")
            if p.is_file() and _FRONTEND_TEST.search(p.name)
        ),
    ]
    return [
        p.relative_to(root).as_posix()
        for p in found
        if _SKIP_MARK.search(p.read_text(encoding="utf-8", errors="replace"))
    ]


def organ_counts(root: Path) -> tuple[int, int] | None:
    """(green, all) from the organ ledger at *root*, or None when it cannot be
    read: an organ count is never guessed."""
    try:
        organs = json.loads(
            (root / ".aios" / "state" / "ORGAN_GREEN_LEDGER.json").read_text(
                encoding="utf-8"
            )
        )
    except (OSError, ValueError):
        return None
    if not isinstance(organs, list):
        return None
    rows = [o for o in organs if isinstance(o, dict)]
    return sum(1 for o in rows if o.get("status") == "green"), len(rows)


def completion_measures(
    root: Path,
    texts: dict[str, str],
    every: Counter,
    rules: tuple[str, ...] | list[str],
    *,
    python_checked: bool,
) -> dict[str, int]:
    """This hour's measures at *root*. *every* counts the checks' warnings by
    rule; *rules* are the rules GAGOS works on this hour. ``python`` records
    whether the Python checks ran, so a count without them is known as one."""
    warnings = sum(every.values())
    in_reach = sum(n for rule, n in every.items() if rule in rules)
    out = {
        "warnings": warnings,
        "in_reach": in_reach,
        "waiting": warnings - in_reach,
        "untested": len(missing_tests(texts, lambda rel: (root / rel).exists())),
        "can_skip": len(skipping_test_files(root)),
        "python": int(python_checked),
    }
    organs = organ_counts(root)
    if organs:
        out["organs_green"], out["organs"] = organs
    return out


def score_lines(rows: list[dict]) -> list[str]:
    """The scoreboard: each measure now, against the first hour and the hour
    before."""
    if not rows:
        return ["- not measured yet: GAGOS's next hourly batch records the first"]
    first, latest = rows[0], rows[-1]
    before = rows[-2] if len(rows) > 1 else None
    out = [
        f"- measured {len(rows)} time(s): first {first['slot']} at "
        f"`{first['head'][:12]}`, latest {latest['slot']} at `{latest['head'][:12]}`"
    ]
    for name, (what, better) in MEASURES.items():
        now = latest["values"].get(name)
        if now is None:
            out.append(f"- {what}: not measured")
            continue
        line = f"- {what}: {now}"
        then = first["values"].get(name)
        if before is not None and then is not None:
            change = now - then
            trend = (
                ""
                if change == 0 or better == 0
                else (", better" if (change > 0) == (better > 0) else ", worse")
            )
            line += f" (first {then}, {change:+d}{trend})"
            last = before["values"].get(name)
            if last is not None and last != now:
                line += f"; the hour before: {last}"
        out.append(line)
    if not latest["values"].get("python"):
        out.append(
            "- the Python checks did not run in the latest hour: its warnings are "
            "the frontend's alone"
        )
    return out


def cmd_score(args: argparse.Namespace) -> int:
    print("GAGOS's completion, by its own measures each hour on master:")
    print("\n".join(score_lines(_g.ledger().measures())))
    return 0
