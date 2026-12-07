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
#: Agent sessions at once, in this process: one. Each holds 1-2 GB; the laptop
#: has 16 GB and the hour's other writers.
AGENTS_AT_ONCE = 1
_SESSIONS = threading.BoundedSemaphore(AGENTS_AT_ONCE)
#: The agent time one run of GAGOS's hour may spend, in seconds, first tests
#: and mission parts together. Once spent, no session starts: a mission's part
#: goes to its one-shot writer, as before agents. The last session may still
#: run to its own timeout.
AGENT_HOUR_S = 1800
#: Agent seconds spent in this process (one run of the hour).
_SPENT = [0.0]
#: The most first tests an hour's batch gives to agents. Each is a session on
#: the operator's plan and up to AGENT_TIMEOUT_S long; the rest of the batch's
#: first tests go to the one-shot writers as before.
AGENT_FIRST_TESTS = 2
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
#: The model an agent runs: Claude Code's, on the operator's plan. Codex's
#: agent mode is untested (2026-11-11), so Codex writers stay one-shot.
AGENT_MODEL = "claude-sonnet-5-5"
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


def agent_admitted(free_mb: float | None = None) -> bool:
    """Whether one more agent session may start now: the run's agent time is
    not spent, and the laptop has the memory for it."""
    if _SPENT[0] >= AGENT_HOUR_S:
        return False
    if free_mb is None:
        try:
            import psutil

            free_mb = psutil.virtual_memory().available / 2**20
        except Exception:  # unknown: no agent, the one-shot writers go on
            return False
    return free_mb >= AGENT_MB + _g.SPARE_MB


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
    """Run one agent session, one at a time in this process, its time
    counted against AGENT_HOUR_S."""
    with _SESSIONS:
        started = time.monotonic()
        try:
            return complete(*args)
        finally:
            _SPENT[0] += time.monotonic() - started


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
) -> str | None:
    """One first test written by an agent, recorded as the finding's proposal
    through the same static checks as a one-shot writer's; its id. None when no
    agent session ran (its file claimed elsewhere, or the session failed): the
    finding is left to the one-shot writers."""
    test_rel = finding.rel
    module = subject_of(test_rel)
    model = AGENT_MODEL + AGENT_SUFFIX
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
                    AGENT_MODEL,
                    workdir=ws.root,
                    mcp_config=config,
                    timeout_s=FIRST_TEST_TIMEOUT_S,
                    purpose=FIRST_TEST_PURPOSE,
                )
            else:
                complete = agent(AGENT_MODEL, workdir=ws.root, mcp_config=config)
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
    print(f"  {pid} first test {test_rel} (agent {AGENT_MODEL}): {state}")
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
    """The batch's first tests given to agents, at most AGENT_FIRST_TESTS, one
    at a time, each only when the memory for it is free and none after
    AGENT_LANE_S; the files they took. *work* is every missing test the batch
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
    for _tries, finding in ready[: _g.AGENT_FIRST_TESTS]:
        if not _g.agent_admitted(free_mb()):
            print("  the agents wait: not enough free memory for one")
            break
        if clock() - started > AGENT_LANE_S:
            print(f"  the agents stop: {AGENT_LANE_S}s of this batch spent")
            break
        if _g.agent_first_test(
            led, root, head, finding, module_text(finding), agent=agent
        ):
            taken.add(finding.rel)
    return taken
