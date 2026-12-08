"""GAGOS's agent workers: the crew posture (2026-12-07, step 2 of the colony
order the operator agreed).

An agent is a Claude Code session with file tools in a masked copy of GAGOS's
code and one MCP tool, GAGOS's sandboxed ``run_tests``: no shell, no web. It
can read what its file uses, run the tests and the type check, and fix what
they report before it answers, which a one-shot writer cannot. The first live
agent (2026-12-07) wrote ``retargetTubeGeometry.test.ts``, whose one-shot
attempts the sandbox had refused six times for type errors: it called
run_tests, fixed, and finished on "PASSED: 4 tests; tsc --noEmit is clean".

The same live run found what had kept agents from working at all: the egress
law redacts any text shaped like a path of two or more slashes, so the agent
was told its file was ``frontend[PATH REDACTED]`` and rightly refused to guess.
An agent is now told each file by the shortest of its name and its
``folder/name`` that no other file of its copy shares, text the law leaves as
it is. And building the masked copy took 401 seconds: it is built once per base
and scopes in a process and copied for each agent.
"""

from __future__ import annotations

import atexit
import dataclasses
import os
import shutil
import tempfile
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from aios.maintenance.daily_work import (
    MISSING_TEST,
    TESTER_SYSTEM,
    DailyLedger,
    Finding,
    ProposalRefused,
    digest,
    first_test_verdict,
    outcome_of,
    subject_of,
)
from aios.maintenance.frontend_static import StaticCheckUnavailable
from tools import gagos_daily as _g

#: The free memory, in MB, an agent session needs before it starts: its Claude
#: Code process, its copy and the sandbox its run_tests starts (measured
#: 2026-12-07: free memory fell from 3.6 GB to 3.1 GB during one agent, with
#: the sandbox up), with the margin the writers keep (``SPARE_MB``).
AGENT_MB = 1500
#: The most agent sessions at once, in this process (step 4 of the colony
#: order, 2026-12-07: the swarm's width). A ceiling, never a target: free
#: memory decides the width below it, at the moment each session takes its
#: seat (:func:`agent_take_seat`). Each holds AGENT_MB beside the backend,
#: Docker's VM and the hour's writers on a 16 GB laptop. Two, not three: at
#: 20:50 on 2026-12-07, the first hour with width, three agents ran at once,
#: each with its sandbox; free memory fell to 0.74 GB and Docker's VM grew
#: from 1.0 to 2.7 GB, which it keeps after the sandboxes end.
AGENTS_MAX = 2
#: The seats held now: each its start (monotonic).
_SEATS: list[float] = []
_SEATS_CHANGED = threading.Condition()
#: The seat this thread's session runs in (:func:`agent_in_seat`).
_HELD = threading.local()
#: The most seats held at once in this process: the swarm's width, measured.
_PEAK = [0]
#: The agent time one run of GAGOS's hour may spend, in seconds, first tests
#: and mission parts together. Once spent, no session starts: a mission's part
#: goes to its one-shot writer, as before agents. The last session may still
#: run to its own timeout.
AGENT_HOUR_S = 1800
#: Agent seconds spent in this process (one run of the hour).
_SPENT = [0.0]
#: The most first tests an hour's batch gives to agents, as many at once as
#: the memory seats (:func:`agent_take_seat`). Each is a session on the
#: operator's plan, all within AGENT_HOUR_S; the rest of the batch's first
#: tests go to the one-shot writers as before.
AGENT_FIRST_TESTS = 3
#: How long one first test's session may take: a test is one file, and the
#: first live one took 67 seconds. A mission's part has AGENT_TIMEOUT_S.
FIRST_TEST_TIMEOUT_S = 900
#: After this long the batch's agents start no further session, so the hour's
#: one-shot writers are not kept waiting (the first copy alone took 401 s).
AGENT_LANE_S = 1500
FIRST_TEST_PURPOSE = (
    "one first test for GAGOS's own code, written with file tools in a masked "
    "copy and run in the sandbox, for review before the operator merges"
)
#: The models an agent runs, each on the operator's own plan: Claude Code's
#: Sonnet, and Codex's GPT-6.2 sol (2026-12-08, the operator: "codex models as
#: agent just like claude code and both should work simultaneously"). Codex
#: holds the crew posture with GAGOS's confined file tools in place of its own
#: (tools/codex_agent_probe.py judges it; aios.core.plan_cli.CodexAgentClient).
AGENT_MODEL = "claude-sonnet-5-5"
CODEX_AGENT_MODEL = "gpt-6.2-sol"
AGENT_MODELS = (AGENT_MODEL, CODEX_AGENT_MODEL)
#: How the ledger names an agent's proposals, so what agents land is measured
#: apart from what the same model lands one-shot.
AGENT_SUFFIX = "+agent"
#: An agent's own attempts at one first test on one base of its module; a
#: changed module opens it again. The one-shot writers' MAX_ATTEMPTS does not
#: close a test to the agents: the tests they could not write are the agents'
#: work. Measured 2026-12-07 on a copy of the live ledger: all 30 missing tests
#: at master were closed to the one-shot writers, 23 after three or more
#: attempts (seven for spineFlashBridge.test.ts, by six models) and 7 within
#: their day's wait. Without this the agents would have had no work.
AGENT_ATTEMPTS = 1

_COPIES: dict[tuple[str, str, tuple[str, ...]], Any] = {}
_COPIES_LOCK = threading.Lock()


def agent_admitted(free_mb: float | None = None, *, starting: int = 0) -> bool:
    """Whether one more agent session may start now: the run's agent time is
    not spent, a seat is free under AGENTS_MAX, and the laptop has the memory
    for it beside the *starting* sessions that have not yet taken theirs."""
    if _SPENT[0] >= AGENT_HOUR_S or len(_SEATS) >= AGENTS_MAX:
        return False
    if free_mb is None:
        try:
            import psutil

            free_mb = psutil.virtual_memory().available / 2**20
        except Exception:  # unknown: no agent, the one-shot writers go on
            return False
    return free_mb - starting * AGENT_MB >= AGENT_MB + _g.SPARE_MB


def _seat(now: float) -> float:
    """Take a seat (under ``_SEATS_CHANGED``); the seat."""
    _SEATS.append(now)
    _PEAK[0] = max(_PEAK[0], len(_SEATS))
    return now


def agent_take_seat(free_mb: float | None = None) -> float | None:
    """One of the agents' seats, or None: taken at once with the decision, so
    sessions starting together are each counted against the free memory
    (every seat held as AGENT_MB still to come). The width is whatever the
    memory admits, up to AGENTS_MAX."""
    with _SEATS_CHANGED:
        if len(_SEATS) >= AGENTS_MAX:
            return None
        now = time.monotonic()
        # Every seat held counts as AGENT_MB still to come, for its whole
        # session: its sandbox starts when it first calls run_tests, minutes
        # in, and grows Docker's VM then (a 180-second ramp admitted a third
        # agent on memory the first two were about to take, 2026-12-07).
        if not _g.agent_admitted(free_mb, starting=len(_SEATS)):
            return None
        return _seat(now)


def agent_leave_seat(seat: float) -> None:
    with _SEATS_CHANGED:
        if seat in _SEATS:
            _SEATS.remove(seat)
        _SEATS_CHANGED.notify_all()


def agent_seats_held() -> int:
    return len(_SEATS)


def agent_wait_for_seat(timeout_s: float) -> None:
    """Wait, at most *timeout_s*, for a seat to be left."""
    with _SEATS_CHANGED:
        _SEATS_CHANGED.wait(timeout_s)


@contextmanager
def agent_in_seat(seat: float):
    """Run this thread's agent session in *seat*, and leave it after."""
    _HELD.seat = seat
    try:
        yield
    finally:
        _HELD.seat = None
        agent_leave_seat(seat)


def agent_file_names(
    present: Iterable[str], files: Sequence[str]
) -> dict[str, str] | None:
    """How an agent is told each of *files*: its name, or its ``folder/name``
    when another file of its copy (*present*) has the same name. None when
    even that is shared: an agent never guesses which file is its own."""
    every = set(present) | set(files)
    names: dict[str, str] = {}
    for rel in files:
        segments = rel.split("/")
        for depth in (1, 2):
            shown = "/".join(segments[-depth:])
            matches = [o for o in every if o == shown or o.endswith("/" + shown)]
            if matches == [rel]:
                names[rel] = shown
                break
        else:
            return None
    return names


def agent_copy(root: Path, head: str, scopes: Sequence[str], dest: Path):
    """A masked copy of *root* at *head* over *scopes*, at *dest*, for one
    agent: built once per base and scopes in this process, then copied."""
    from aios.maintenance import crew_workspace as cw

    key = (str(Path(root).resolve()), head, tuple(scopes))
    with _COPIES_LOCK:
        template = _COPIES.get(key)
        if template is None:
            holder = Path(tempfile.mkdtemp(prefix="gagos-agent-base-"))
            atexit.register(shutil.rmtree, holder, True)
            template = cw.build(root, head, scopes, _g.plan_mask_redact, holder / "c")
            _COPIES[key] = template
    shutil.copytree(template.root, dest)
    return dataclasses.replace(template, root=Path(dest))


def agent_request_id(scope: str, rel: str) -> str:
    """One gateway record per session: a retried session is a new request."""
    return f"gagos:{scope}:agent:{rel}:{uuid.uuid4().hex[:8]}"


def agent_session(complete: Callable[[str, str, str], str], *args: str) -> str:
    """Run one agent session in this thread's seat, its time counted against
    AGENT_HOUR_S. A caller that took no seat waits for one under AGENTS_MAX,
    as every session waited its turn before the swarm had width."""
    taken = None
    if getattr(_HELD, "seat", None) is None:
        with _SEATS_CHANGED:
            _SEATS_CHANGED.wait_for(lambda: len(_SEATS) < AGENTS_MAX)
            taken = _seat(time.monotonic())
    started = time.monotonic()
    try:
        return complete(*args)
    finally:
        with _SEATS_CHANGED:
            _SPENT[0] += time.monotonic() - started
        if taken is not None:
            agent_leave_seat(taken)


def agent_changes(
    ws, root: Path, files: Sequence[str], *, shape: Mapping[str, str] | None = None
) -> tuple[dict[str, str], str | None]:
    """What the agent in *ws* changed, restored, and why it is refused, or
    None. Each file keeps its base's line endings (a new one LF, or its
    *shape*'s); a file changed only in its endings did not change; a file
    outside *files*, a deletion, or no change at all refuses the whole."""
    from aios.maintenance import crew_workspace as cw

    try:
        changed = cw.restore(ws, cw.changes(ws))
    except ProposalRefused as exc:
        return {}, str(exc)
    out: dict[str, str] = {}
    gone = []
    for rel, text in changed.items():
        if text is None:
            gone.append(rel)
            continue
        path = Path(root) / rel
        base = path.read_bytes().decode("utf-8") if path.is_file() else None
        like = base if base is not None else (shape or {}).get(rel, "")
        text = text.replace("\r\n", "\n")
        if "\r\n" in like:
            text = text.replace("\n", "\r\n")
        if text != base:
            out[rel] = text
    stray = sorted(rel for rel in out if rel not in files)
    if stray:
        return out, f"the agent changed {stray[0]}, a file outside its own"
    if gone:
        return out, f"the agent deleted {sorted(gone)[0]}; an agent may not, yet"
    if not out:
        return out, "the agent changed nothing"
    return out, None


def first_test_goal(names: Mapping[str, str], test_rel: str) -> str:
    """The goal an agent writing a first test is given: the tester's rules,
    with its file tools in place of a fenced answer."""
    rules = TESTER_SYSTEM.replace(
        "Reply with the complete test file in ONE fenced code block and nothing else. ",
        "Write it with your file tools, beside its module. ",
    )
    return (
        f"Write the first test for {names[subject_of(test_rel)]}: the new file "
        f"{names[test_rel]}, beside it. Rules for the test: {rules}"
    )


def agent_first_test(
    led: DailyLedger,
    root: Path,
    head: str,
    finding: Finding,
    module_text: str,
    *,
    agent: Callable[..., Any] | None = None,
    runs: str = AGENT_MODEL,
) -> str | None:
    """One first test written by an agent running *runs*, recorded as the
    finding's proposal through the same static checks as a one-shot writer's;
    its id. None when no agent session ran (its file claimed elsewhere, or the
    session failed): the finding is left to the one-shot writers."""
    test_rel = finding.rel
    module = subject_of(test_rel)
    model = runs + AGENT_SUFFIX
    holder = f"agent:{_g._slot()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    if not led.claim_files([test_rel], holder):
        return None
    place = Path(tempfile.mkdtemp(prefix="gagos-agent-"))
    try:
        ws = _g.agent_copy(root, head, _g.agent_scopes([test_rel]), place / "c")
        names = _g.agent_file_names([*ws.shown, *ws.left_out], [test_rel, module])
        why = None
        if names is None:
            why = "the agent cannot be told its file: another file shares its name"
        elif module in ws.left_out:
            why = f"the agent's copy cannot hold {module}: {ws.left_out[module]}"
        if why is None:
            from tools.gagos_crew_mcp import save_state

            state = place / "state.json"
            save_state(ws, state)
            config = _g.agent_mcp_config(root, state, place / "mcp.json")
            if agent is None:
                complete = _g.agent_completer(
                    runs,
                    workdir=ws.root,
                    mcp_config=config,
                    timeout_s=FIRST_TEST_TIMEOUT_S,
                    purpose=FIRST_TEST_PURPOSE,
                )
            else:
                complete = agent(runs, workdir=ws.root, mcp_config=config)
            prompt = _g.agent_prompt(
                _g.egress_redact(first_test_goal(names, test_rel)), [names[test_rel]]
            )
            try:
                _g.agent_session(
                    complete,
                    prompt,
                    _g.AGENT_RULES,
                    _g.agent_request_id(_g._slot(), test_rel),
                )
            except Exception as exc:  # the session failed: no attempt spent
                print(f"  agent on {test_rel}: no answer ({type(exc).__name__}: {exc})")
                return None
            shape = {test_rel: "\r\n" if "\r\n" in module_text else "\n"}
            changed, why = _g.agent_changes(ws, root, [test_rel], shape=shape)
    finally:
        shutil.rmtree(place, ignore_errors=True)
        led.release_claims(holder)
    common = dict(base_text=module_text, base_commit=head, model=model)
    if why is not None:
        pid = led.record_proposal(
            finding, **common, new_text=None, verdict=None, refusal=why
        )
        print(f"  {pid} agent on {test_rel}: refused: {why}")
        return pid
    text = changed[test_rel]
    if not text.endswith(("\n", "\r\n")):
        text += shape[test_rel]
    try:
        after = _g.check_texts(root, {test_rel: text}, inline_off=True)[test_rel]
    except StaticCheckUnavailable as exc:
        pid = led.record_proposal(
            finding,
            **common,
            new_text=text,
            verdict=None,
            refusal=f"static checks unavailable: {exc}",
        )
        return pid
    verdict = first_test_verdict(finding, text, after)
    pid = led.record_proposal(finding, **common, new_text=text, verdict=verdict)
    state = "PASSED static checks" if verdict.passed else f"REFUSED: {verdict.reason}"
    print(f"  {pid} first test {test_rel} (agent {runs}): {state}")
    return pid


def agent_may_attempt(rows: Sequence[Mapping[str, Any]]) -> bool:
    """Whether an agent may write the first test whose proposals on this base
    are *rows*: none accepted or still awaiting a decision, and fewer than
    AGENT_ATTEMPTS answered by an agent (a failed call answers nothing)."""
    if any(
        outcome_of(r) == 1 or r["status"] in ("proposed", "accepted", "committed")
        for r in rows
    ):
        return False
    tried = [
        r
        for r in rows
        if (r["model"] or "").endswith(AGENT_SUFFIX)
        and not (
            r["status"] == "refused"
            and (r["refusal"] or "").startswith("model call failed")
        )
    ]
    return len(tried) < AGENT_ATTEMPTS


def agent_first_tests(
    led: DailyLedger,
    root: Path,
    head: str,
    work: Sequence[Finding],
    module_text: Callable[[Finding], str],
    *,
    agent: Callable[..., Any] | None = None,
    free_mb: Callable[[], float | None] = lambda: None,
    clock: Callable[[], float] = time.monotonic,
) -> set[str]:
    """The batch's first tests given to agents, at most AGENT_FIRST_TESTS, as
    many at once as the memory seats (:func:`agent_take_seat`), the rest each
    waiting for a seat to be left, and none started after AGENT_LANE_S; the
    files they took. *work* is every missing test the batch
    may touch, closed to the one-shot writers or not: an agent takes those
    :func:`agent_may_attempt` allows, the most attempted first, and the rest
    go to the one-shot writers as their own attempts allow."""
    taken: set[str] = set()
    if not _g.agent_workers_on():
        return taken
    wanted = [f for f in work if f.rule == MISSING_TEST]
    if not wanted:
        return taken
    on_base: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for p in led.proposals():
        if p["rule"] == MISSING_TEST:
            on_base[(p["rel"], p["base_digest"])].append(p)
    ready = []
    for f in wanted:
        rows = on_base[(f.rel, digest(module_text(f)))]
        if agent_may_attempt(rows):
            ready.append((len(rows), f))
    ready.sort(key=lambda pair: -pair[0])  # the hardest first, stable otherwise
    started = clock()
    peak_before, _PEAK[0] = _PEAK[0], len(_SEATS)

    def one(seat: float, finding: Finding, runs: str) -> None:
        with _g.agent_in_seat(seat):
            if _g.agent_first_test(
                led, root, head, finding, module_text(finding), agent=agent, runs=runs
            ):
                taken.add(finding.rel)

    # As many at once as the memory seats; the rest wait for a seat to be
    # left, until the lane's time is spent.
    with ThreadPoolExecutor(max_workers=AGENTS_MAX, thread_name_prefix="agent") as pool:
        # Claude Code's and Codex's agents in turn, so both work at once.
        for n, (_tries, finding) in enumerate(ready[: _g.AGENT_FIRST_TESTS]):
            seat = None
            while seat is None:
                if clock() - started > AGENT_LANE_S:
                    print(f"  the agents stop: {AGENT_LANE_S}s of this batch spent")
                    break
                seat = _g.agent_take_seat(free_mb())
                if seat is None and not _g.agent_seats_held():
                    print("  the agents wait: not enough free memory for one")
                    break
                if seat is None:
                    _g.agent_wait_for_seat(5.0)
            if seat is None:
                break
            pool.submit(one, seat, finding, AGENT_MODELS[n % len(AGENT_MODELS)])
    if taken:
        print(
            f"  the agents wrote {len(taken)} first test(s), at most {_PEAK[0]} at once"
        )
    _PEAK[0] = max(_PEAK[0], peak_before)
    return taken
