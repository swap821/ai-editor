"""GAGOS's self-critic in its hour (2026-12-07, step 3 of the colony order):
once a day, a model that is neither a writer nor the reviewer reads GAGOS's own
evidence and sets at most two goals for its code, each quoting the line that
shows the problem. The rules that keep it honest are in
:mod:`aios.operations.self_critic`; here is where its evidence comes from,
which model it is, and how its goals join every other goal: queued for the
council alone, inside the operator's live envelope, then the same review,
sandbox and his merge.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator, Sequence

from aios import config
from aios.maintenance.daily_work import DailyLedger, TaskRefused
from aios.application.observability.how_it_went import (
    Request,
    failed,
    long_waits,
    read_requests,
)
from aios.operations import self_critic as sc
from tools import gagos_daily as _g

#: The self-critic's models: the top of each of the operator's plans, one a
#: day in turn (2026-12-08, his word: "reviews/critic should be top models of
#: both claude and codex (opus 5.5 and gpt 6.2 sol/astra)"). Until then it was
#: GPT-6.1 sol alone. The writers are Sonnet, Haiku, GPT-6.1 terra and GPT-6
#: luna, and the agents Sonnet and GPT-6.2 sol: the critic is none of them.
CRITIC_MODELS = ("gpt-6.2-astra", "claude-opus-5-5")
CRITIC_MODEL = CRITIC_MODELS[0]


def critic_model(day: str) -> str:
    """The critic of *day* (``YYYY-MM-DD``): the two in turn, day by day."""
    from datetime import date

    return CRITIC_MODELS[date.fromisoformat(day).toordinal() % len(CRITIC_MODELS)]


CRITIC_TIMEOUT_S = 600
#: How far back it reads: the hour logs of today and yesterday, the ledger's
#: refusals of a week, the doorbell's last two days.
CRITIC_LOG_DAYS = 2
CRITIC_REFUSAL_DAYS = 7
CRITIC_WATCH_LINES = 96
#: How many lines each source may give, so none crowds out the rest.
CRITIC_PER_SOURCE = {
    sc.THEIRS: 8,
    "self-model": 20,
    "hour log": 30,
    "ledger": 20,
    "CI watch": 10,
}
#: A folder of the envelope with at most this many files is listed to the
#: critic file by file (a Python file with its docstring's first sentence);
#: a larger one is named as a folder.
CRITIC_LIST_FILES = 40
#: The critic's own files: never a goal of its own, whatever the envelope
#: holds (its limits are its operator's).
CRITIC_OWN = frozenset(
    {"tools/gagos_daily_parts/critic.py", "aios/operations/self_critic.py"}
)
CRITIC_PURPOSE = (
    "GAGOS's self-critic: at most two goals for its own code, each quoting its "
    "own logs, ledger or CI, set through the same council, review, sandbox and "
    "the operator's merge"
)


#: Trouble the hour's machinery reports (a writer's or the sandbox's refusal in
#: the ledger, a line of the hour log) is fixed where those words are written.
#: Three goals named the nearest file the critic may change instead and failed:
#: proposing.py for tasks.py's SEARCH rule (gt-176f0e2794, rejected 12-16),
#: proposing.py for the sandbox's new-tests rule (gt-20c577f405, "the flow
#: isn't in proposing.py", 12-17) and goal_jobs.py for tasks.py's writer brief
#: (gt-8d2e0ee01b, 12-20). Such a goal must name a file that writes the words it
#: quotes, unless its quote names one of its files.
CRITIC_WRITTEN_SOURCES = frozenset({"ledger", "hour log"})
#: A literal counts as words a file writes from this length and word count:
#: shorter ones ("the file", "not found") are in too many files to say whose.
CRITIC_WRITTEN_MIN_CHARS = 16
CRITIC_WRITTEN_MIN_WORDS = 3
#: A value the message quotes (a writer's SEARCH line, a file's text) is the
#: file's content, not the words of the file that wrote the message.
_QUOTED_VALUE = re.compile(r"(?<![\w])(['\"`])[^'\"`]*\1(?![\w])")
_LITERAL_EDGES = " \t.,;:()[]{}'\"`-"


def _written_literals(source: str) -> set[str]:
    """The string literals of a Python *source* long enough to say who wrote
    them, whitespace-normalised; docstrings are said, not written."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    docstrings = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    out: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            piece = " ".join(node.value.split()).strip(_LITERAL_EDGES)
            if (
                len(piece) >= CRITIC_WRITTEN_MIN_CHARS
                and len(piece.split()) >= CRITIC_WRITTEN_MIN_WORDS
            ):
                out.add(piece)
    return out


def quote_writers(root: Path, quote: str) -> list[str]:
    """The tracked Python files, tests and the critic's own aside, whose
    literals are words of *quote* once the values it quotes are taken out."""
    text = " ".join(_QUOTED_VALUE.sub(" ", quote).split())
    if len(text.split()) < CRITIC_WRITTEN_MIN_WORDS:
        return []
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--", "*.py"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    writers: list[str] = []
    for rel in listed:
        parts = rel.split("/")
        if rel in CRITIC_OWN or "tests" in parts[:-1] or parts[-1].startswith("test_"):
            continue
        try:
            source = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        # Every file is read: a writer's words may all be short ("is not a
        # line of the file"), so no word of the quote marks the files to read.
        if any(piece in text for piece in _written_literals(source)):
            writers.append(rel)
    return writers


def _names_in(line: str, rel: str) -> bool:
    """Whether *line* names *rel*, outside the values it quotes: its file name,
    or a stem long enough not to be a common word (a refusal about
    ``spineFlashBridge.test.ts`` names spineFlashBridge.ts's work only by its
    stem), each whole: ``day.py`` is not named by ``today.py``, nor
    ``approvals.py`` by ``required_approvals`` (2026-12-20 review)."""
    path = PurePosixPath(rel)
    text = _QUOTED_VALUE.sub(" ", line)
    names = [path.name] + ([path.stem] if len(path.stem) >= 8 else [])
    return any(
        re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE)
        for name in names
    )


def check_quote_writer(
    goal: sc.CriticGoal,
    evidence: dict[str, sc.Evidence],
    root: Path,
    editable: Sequence[str],
) -> None:
    """Refuse *goal* with :class:`~aios.operations.self_critic.CriticRefused`
    when it quotes trouble the hour's machinery reports but names no file that
    writes the words it quotes (see :data:`CRITIC_WRITTEN_SOURCES`). A goal
    on a file the quoted line itself names is about that file: a rule a
    proposal broke ("the test is 224 lines; the bound is 200") is said with
    the file it broke it in ("e.g. Surface.test.tsx: ..."), and the fix may
    be that file's (2026-12-20 review)."""
    lines = [
        evidence[eid].text
        for eid in goal.evidence
        if eid in evidence
        and evidence[eid].source in CRITIC_WRITTEN_SOURCES
        and goal.quote in evidence[eid].text
    ]
    if not lines:
        return
    if any(_names_in(line, rel) for line in lines for rel in goal.files):
        return
    try:
        writers = quote_writers(root, goal.quote)
    except Exception as exc:  # the check is advisory: the hour goes on
        # Unchecked is how every goal was before this check: let it be set,
        # and say why it was not checked.
        print(
            "  self-critic: could not read who writes the words a goal quotes "
            f"({type(exc).__name__}: {exc})"[:300]
        )
        return
    if not writers or set(writers) & set(goal.files):
        return
    mine = set(writers) & set(editable)
    # Some it may change and some not: say which are not, so the line does not
    # read as though naming any of them would do (tasks.py writes a SEARCH
    # miss; self_model.py only groups it). Its own are listed first, so one is
    # never hidden behind "and N more" (2026-12-20 review, round 2).
    writers = sorted(writers, key=lambda rel: rel not in mine)
    names = ", ".join(
        PurePosixPath(rel).name + ("" if not mine or rel in mine else " (not GAGOS's)")
        for rel in writers[:3]
    )
    if len(writers) > 3:
        names += f" and {len(writers) - 3} more"
    theirs = (
        ""
        if mine
        else "; GAGOS may not change "
        + ("it" if len(writers) == 1 else "them")
        + ", so that fix is its operator's"
    )
    raise sc.CriticRefused(
        f"the words it quotes are written by {names}, which it does not name{theirs}"
    )


def critic_on() -> bool:
    """Whether the self-critic works: on unless ``AIOS_GAGOS_SELF_CRITIC=0``."""
    return os.environ.get("AIOS_GAGOS_SELF_CRITIC", "1").strip() != "0"


def critic_state_path() -> Path:
    """Where the day the critic was last answered is kept."""
    return _g.ledger_path().parent / "self_critic.json"


def critic_completer(model: str = CRITIC_MODEL):
    """``complete(prompt, system, request_id) -> str``: the critic on the
    operator's plan, sealed as his writers are (no tools, the privacy filter
    first, identifiers shown), one governed call through organ 32's gateway."""
    from aios.core.plan_cli import PlanCliClient, family

    client = PlanCliClient(
        claude_models=(model,) if model.startswith("claude-") else (),
        codex_models=(model,) if model.startswith("gpt-") else (),
        timeout_s=CRITIC_TIMEOUT_S,
        identifiers_shown=True,
    )
    complete = _g._governed(client, CRITIC_PURPOSE)
    which = family(model)

    def recorded(prompt: str, system: str, request_id: str) -> str:
        try:
            answer = complete(prompt, system, request_id)
        except Exception as exc:
            _g.note_plan_call(which, exc)
            raise
        _g.note_plan_call(which, None)
        return answer

    return recorded


def _refusal_lines(led: DailyLedger, since: str) -> list[str]:
    """The ledger's refusals since *since*, one line per reason, the commonest
    first, with how often and on which files."""
    seen: Counter[str] = Counter()
    where: dict[str, list[str]] = {}
    for p in led.proposals(status="refused"):
        if (p.get("created_at") or "") < since:
            continue
        reason = " ".join(str(p.get("refusal") or "").split())[:200]
        # A failed call (a plan's limit, a sign-in) is not GAGOS's work and
        # decides nothing in its ledger; no change to its code would fix it.
        if not reason or reason.startswith("model call failed"):
            continue
        seen[reason] += 1
        names = where.setdefault(reason, [])
        name = Path(str(p.get("rel") or "")).name
        if name and name not in names:
            names.append(name)
    return [
        f"{n} refusal(s) in {CRITIC_REFUSAL_DAYS} days, e.g. "
        f"{', '.join(where[reason][:3])}: {reason}"
        for reason, n in seen.most_common()
    ]


def _watch_lines(path: Path) -> list[str]:
    """The doorbell's records of the last two days that found something: CI
    failing on master, the brief broken, a sandbox image missing, a finding."""
    try:
        rows = path.read_text(encoding="utf-8").splitlines()[-CRITIC_WATCH_LINES:]
    except OSError:
        return []
    out = []
    for row in rows:
        try:
            r = json.loads(row)
        except ValueError:
            continue
        ci, brief, box = r.get("ci") or {}, r.get("brief") or {}, r.get("sandbox") or {}
        missing = [k for k, ok in (box.get("images") or {}).items() if not ok]
        parts = []
        if ci.get("failed"):
            parts.append(
                f"CI on master: {ci['failed']} failed run(s), {ci.get('new', 0)} new"
            )
        if brief.get("broke"):
            parts.append(f"the brief: {brief['broke']} broke")
        if missing:
            parts.append(f"sandbox images missing: {', '.join(missing)}")
        for f in r.get("findings") or []:
            # A watch finding is kind/title/detail (tools/health_watch.py's
            # Finding); it once printed here as a raw dict (2026-12-20 review).
            if isinstance(f, dict):
                parts.append(str(f.get("title") or f.get("what") or f))
            else:
                parts.append(str(f))
        if parts:
            out.append("; ".join(parts))
    return out


def _with_writers(root: Path, request: Request) -> str:
    """How a request of the operator went, and which files write the words it ended
    with: the critic changes files, and a message names none."""
    try:
        writers = quote_writers(root, request.why_without_contents)[:3]
    except (OSError, subprocess.SubprocessError):  # the line is good without them
        writers = []
    names = ", ".join(PurePosixPath(rel).name for rel in writers)
    return request.for_a_healer + (f"; written in {names}" if names else "")


def critic_evidence(
    led: DailyLedger,
    root: Path,
    *,
    now: datetime,
    data: Path | None = None,
    model: Any = None,
) -> list[sc.Evidence]:
    """GAGOS's own evidence, numbered, as the critic will read it: its
    self-model's gaps, the trouble its hour logs report, its ledger's
    refusals by reason, and what its doorbell found."""
    from aios.operations import self_model

    data = Path(data or config.DATA_DIR)
    # Where the time went in each request that failed or waited: a weakness alone
    # ("the model took too long") told the critic nothing to change (2026-12-27).
    asked = read_requests(
        data / Path(config.REPRESENTATIVE_CONTEXT_DB_PATH).name,
        data / Path(config.CORTEX_BUS_DB).name,
        now - timedelta(days=CRITIC_REFUSAL_DAYS),
        now,
    )
    theirs = [_with_writers(root, r) for r in (*failed(asked), *long_waits(asked))]
    if model is None:
        model = _g.self_model_now(led, root, now=now)
    gaps = [g.what for g in model.owned(self_model.GAGOS)]
    logs: list[str] = []
    for back in range(CRITIC_LOG_DAYS - 1, -1, -1):
        day = (now - timedelta(days=back)).strftime("%Y-%m-%d")
        try:
            logs += (
                (data / "gagos_daily" / "logs" / f"{day}.log")
                .read_text(encoding="utf-8", errors="replace")
                .splitlines()
            )
        except OSError:
            continue
    since = (now - timedelta(days=CRITIC_REFUSAL_DAYS)).isoformat()
    sources = [
        (sc.THEIRS, theirs[::-1]),
        ("self-model", gaps),
        ("hour log", sc.trouble_lines(logs, limit=CRITIC_PER_SOURCE["hour log"])),
        ("ledger", _refusal_lines(led, since)),
        ("CI watch", _watch_lines(data / "health_watch" / "health_watch.jsonl")),
    ]
    sources = [(name, lines[: CRITIC_PER_SOURCE[name]]) for name, lines in sources]
    return sc.evidence_pack(sources, redact=_g.plan_egress_redact)


def critic_files(root: Path, status: dict) -> list[str]:
    """The files the critic's goals may name: tracked, inside the operator's
    live envelope's folders and kinds, and not its own."""
    from aios.domain.capabilities.envelope import EnvelopeTerms, is_test_file
    from aios.operations import self_goals

    folders = list((status.get("terms") or {}).get("folders") or [])
    if not folders:
        return []
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--", *folders],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return [
        rel
        for rel in listed
        if rel not in _g.CRITIC_OWN
        and self_goals.within(
            status, rel, terms_from=EnvelopeTerms.from_payload, is_test=is_test_file
        )
    ]


def critic_scope(root: Path, files: Sequence[str], status: dict) -> list[str]:
    """What the critic is told it may change, by names the egress law leaves
    whole: each envelope folder with at most :data:`CRITIC_LIST_FILES` files
    file by file (its shortest unshared name, and a Python file's first
    docstring sentence), a larger one by its last two segments."""
    import ast

    shortest: dict[str, str] = {}
    for name, rel in sc.name_index(files).items():
        if len(name) < len(shortest.get(rel, rel + "?")):
            shortest[rel] = name
    out: list[str] = []
    for folder in (status.get("terms") or {}).get("folders") or []:
        inside = [rel for rel in files if rel.startswith(folder)]
        if not inside:
            continue
        if len(inside) > _g.CRITIC_LIST_FILES:
            short = "/".join(folder.rstrip("/").split("/")[-2:])
            out.append(f"- any of the {len(inside)} files under {short}/")
            continue
        for rel in inside:
            about = ""
            if rel.endswith(".py"):
                try:
                    doc = ast.get_docstring(
                        ast.parse((root / rel).read_text(encoding="utf-8"))
                    )
                except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
                    doc = None
                if doc:
                    about = ": " + " ".join(doc.split(". ")[0].split())
            out.append(f"- {shortest.get(rel, rel)}{about}"[: sc.MAX_LINE])
    return out


#: A file's name in a line of evidence.
_FILE_NAME = re.compile(r"[\w-]+(?:\.[\w-]+)*\.(?:py|tsx?|jsx?|mjs|css)\b")


def same_names(files: Sequence[str], evidence: Sequence[sc.Evidence]) -> list[str]:
    """For each file name of *evidence* that several of *files* carry, how the critic
    names the one it means. Five of its goals were lost for "self_model.py", which is
    two files (counted 2026-12-27)."""
    named = dict.fromkeys(name for e in evidence for name in _FILE_NAME.findall(e.text))
    index = sc.name_index(files)
    out = []
    for name in named:
        carriers = [rel for rel in files if PurePosixPath(rel).name == name]
        if len(carriers) > 1:
            each = ["/".join(PurePosixPath(rel).parts[-2:]) for rel in carriers]
            told = [short for short in each if short in index]
            out.append(
                f"- {name} is {len(carriers)} files; name the one you mean: "
                + ", ".join(told[:6])
            )
    return out


def critic_hour(
    led: DailyLedger,
    root: Path,
    *,
    busy: Sequence[str] | set[str] = (),
    envelope=None,
    complete: Callable[[str, str, str], str] | None = None,
    now: datetime | None = None,
    state: Path | None = None,
    data: Path | None = None,
    model: Any = None,
) -> list[str]:
    """The self-critic's part of the hour: asked once a UTC day, inside the
    operator's live envelope and his egress law, for at most
    :data:`~aios.operations.self_critic.GOALS_PER_DAY` goals; each it sets is
    queued for the council alone. Every goal it gives that GAGOS does not take
    is said, with why."""
    if not critic_on():
        return []
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    state = state or critic_state_path()

    def tally_now() -> str:
        # Counted when said: the first live hour (2026-12-07 17:50) printed
        # "0 set" on the line after the goal it had just set.
        tally = sc.outcomes(led.task_progress(), led.merged_prs())
        return (
            f"its goals so far: {tally['set']} set, {tally['delivered']} "
            f"delivered, {tally['merged']} merged"
        )

    so_far = tally_now()
    try:
        last = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if last.get("day") == today:
        print(f"  self-critic: asked today already; {so_far}")
        return []
    envelope = envelope or _g._envelope_authority()
    status = envelope.status()
    if not status.get("live"):
        print(
            "  self-critic: not asked -- no live mission envelope "
            f"({status.get('reason')}), so it could set no goal"
        )
        return []
    allowed, why = _g.cloud_coding_allowed()
    if not allowed:
        print(f"  self-critic: not asked -- GAGOS's egress law: {why}")
        return []
    set_today = [
        t
        for t in led.tasks()
        if str(t.get("said_by") or "").startswith(sc.SAID_BY)
        and str(t.get("created_at") or "")[:10] == today
    ]
    room = sc.GOALS_PER_DAY - len(set_today)
    if room <= 0:
        print(f"  self-critic: today's {sc.GOALS_PER_DAY} goals are set; {so_far}")
        return []
    files = critic_files(root, status)
    index = sc.name_index(files)
    evidence = critic_evidence(led, root, now=now, data=data, model=model)
    if not evidence:
        print("  self-critic: not asked -- no evidence of trouble to read")
        return []
    critic = critic_model(today)
    complete = complete or _g.critic_completer(critic)
    request_id = f"gagos:self-critic:{today}:{uuid.uuid4().hex[:8]}"
    scope = [_g.plan_egress_redact(line) for line in critic_scope(root, files, status)]
    private = _g.operator_sentences()
    by_id = {e.eid: e for e in evidence}
    # A goal not yet taken holds its files; a taken one holds them only while
    # its work is unmerged, which *busy* already says. Counting every taken
    # task held 79 at the first live hour (2026-12-07), 37 delivered and 42
    # refused, rejected or failed: a file was closed to the critic for good
    # once any goal on it had ever been taken.
    open_files = {rel for t in led.tasks(status="open") for rel in t["files"]}
    taken: list[str] = []
    refused: list[str] = []

    def goals() -> Iterator[dict[str, Any]]:
        """What the critic answers: first to what went wrong for the operator, and
        only with room left to its own trouble."""
        theirs = [e for e in evidence if e.source == sc.THEIRS]
        own = [e for e in evidence if e.source != sc.THEIRS]
        asked = ((theirs, sc.THEIRS_SYSTEM, "theirs"), (own, sc.CRITIC_SYSTEM, "own"))
        for lines, system, which in asked:
            if not lines or len(taken) >= room:
                continue
            prompt = sc.critic_prompt(
                lines, [*scope, *same_names(files, lines)], private
            )
            try:
                answer = complete(prompt, system, f"{request_id}:{which}")
            except Exception as exc:  # no answer: asked again next hour
                why = f"{type(exc).__name__}: {exc}"
                print(f"  self-critic: {critic} gave no answer ({why})"[:400])
                return
            state.write_text(
                json.dumps({"day": today, "model": critic, "evidence": len(evidence)}),
                encoding="utf-8",
            )
            try:
                yield from sc.parse_goals(answer)
            except sc.CriticRefused as exc:
                refused.append(f"no goal taken: {exc}")

    for n, raw in enumerate(goals(), 1):
        if len(taken) >= room:
            refused.append(f"goal {n}: more than its day's {sc.GOALS_PER_DAY}")
            continue
        try:
            goal = sc.check_goal(raw, by_id, index.get, private)
            check_quote_writer(goal, by_id, root, files)
            text = sc.task_text(goal, by_id)
            if _g.egress_redact(text) != text:
                raise sc.CriticRefused("its words would not reach a writer as written")
            held = [rel for rel in goal.files if rel in set(busy) or rel in open_files]
            if held:
                raise sc.CriticRefused(
                    f"{Path(held[0]).name} already has open or unmerged work"
                )
            task_id = led.add_task(
                goal.files[0],
                text,
                said_by=f"{sc.SAID_BY} ({critic}), citing {', '.join(goal.evidence)}",
                also=goal.files[1:],
                council=True,
            )
        except (sc.CriticRefused, TaskRefused) as exc:
            refused.append(f"goal {n}: {exc}")
            continue
        taken.append(task_id)
        open_files.update(goal.files)
        print(
            f"  self-critic ({critic}): {task_id} on "
            f"{', '.join(Path(rel).name for rel in goal.files)}, citing "
            f"{', '.join(goal.evidence)}: {goal.goal[:160]}"
        )
    print(
        f"  self-critic ({critic}): read {len(evidence)} line(s) of evidence; "
        f"{len(taken)} goal(s) set, {len(refused)} not taken"
        + (f" ({'; '.join(refused)})" if refused else "")
        + f"; {tally_now()}"
    )
    return taken
