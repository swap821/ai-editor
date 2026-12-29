"""GAGOS's writers: the workforce, the model calls, the agent workers."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from aios import config
from aios.core import cloud_spend
from aios.maintenance import goal_intake
from aios.maintenance.daily_work import (
    BEHAVIOUR_RULES,
    ledger_path,
    FIRST_RULES,
    MISSING_TEST,
    OP_CREATE,
    PYTHON_RULES,
    TASK_RULE,
    DailyLedger,
    Direction,
    set_direction,
    Finding,
    StaticVerdict,
    TASK_TEST_WRITING_NOTE,
    is_python,
    is_edit_answer,
    task_verdict,
)
from aios.maintenance.frontend_static import StaticCheckUnavailable
from aios.maintenance.python_static import (
    check_python_texts,
    fence_refusal,
    format_python_text,
    import_refusal,
)
from tools import gagos_daily as _g


# --------------------------------------------------------------------- the workforce

#: GAGOS's Claude writers: Sonnet and Haiku through Claude Code on the
#: operator's own plan, with no API key (the operator, 2026-11-03: "GAGOS can
#: use several SONNET AND HAIKU AGENTS", through his plan). Each answered a live
#: call on his plan that day.
CLAUDE_WRITERS = ("claude-sonnet-5-5", "claude-haiku-5-5")
#: At most this many findings a batch go to the Claude writers; the rest wait
#: for a later hour. 4 until 2026-11-11, when the operator raised it: "I have a
#: good plan of Claude don't worry use as many sonnet and haiku models
#: simultaneously at same time (multi-agent)".
PLAN_PROPOSALS_PER_BATCH = 16
#: GAGOS's Codex writers: the two GPT models the operator named, through Codex
#: on his OpenAI plan (2026-11-03: "use its models also like GPT 6.1 terra or
#: GPT 6 Luna ... like using sonnet and haiku"). Each answered a sealed call
#: that day. Claude Code stays the reviewer: a different family judges.
CODEX_WRITERS = ("gpt-6.1-terra", "gpt-6-luna")
#: His OpenAI plan is shared with his own Codex sessions (it hit its usage
#: limit on 2026-11-02), so it too takes at most this many a batch.
CODEX_PROPOSALS_PER_BATCH = 4
PLAN_WRITERS = (*CLAUDE_WRITERS, *CODEX_WRITERS)


def plan_shares() -> tuple[tuple[str, tuple[str, ...], int], ...]:
    """Each of his plans: its name, its writers, and its share of a batch."""
    return (
        ("Claude", CLAUDE_WRITERS, _g.PLAN_PROPOSALS_PER_BATCH),
        ("OpenAI", CODEX_WRITERS, _g.CODEX_PROPOSALS_PER_BATCH),
    )


#: GAGOS's Bedrock writers (the operator, 2026-11-02: "multi models agent
#: simultaneously together"). Each answered a live call on GAGOS's own key in
#: us-east-1 on 2026-11-02; at 20:50 UTC that day AWS refused the account.
BEDROCK_WRITERS = (
    "mistral.devstral-2-123b",
    "qwen.qwen3-coder-next",
    "deepseek.v3.2",
    "mistral.mistral-large-3-675b-instruct",
    "moonshotai.kimi-k2.5",
)
#: GAGOS's writers, several working at once: the operator's plans. The Bedrock
#: writers are out of it since his word of 2026-11-13 ("Bedrock is not
#: available from now"; AWS refused the account's key, and each hour one
#: finding went to a writer that could not answer). They come back only with
#: AIOS_GAGOS_BEDROCK_WRITERS=1 (:func:`bedrock_writers`).
WORKFORCE = (*CLAUDE_WRITERS, *CODEX_WRITERS)


def bedrock_writers() -> tuple[str, ...]:
    """The Bedrock writers, when the operator has turned them back on."""
    return (
        BEDROCK_WRITERS if os.environ.get("AIOS_GAGOS_BEDROCK_WRITERS") == "1" else ()
    )


#: Where the hour finds GAGOS's Bedrock key: its scheduled job copies it there
#: from GAGOS's keystore.
BEDROCK_KEY_ENV = "AWS_BEARER_TOKEN_BEDROCK"


def withhold_bedrock_key() -> bool:
    """Take GAGOS's Bedrock key out of the hour unless the operator has turned
    the Bedrock writers back on; whether one was taken.

    Bedrock is out of the hour, not only out of its writers. On 2026-11-14 the
    council's dissent reasoner took the first configured cloud brain in the
    registry's order, and that was still Bedrock, on the keystore's key AWS has
    refused since 2026-11-02. The deliberation report went to AWS, was refused
    ("Authentication failed"), and the mission went on without its second
    opinion. Without the key no Bedrock client is built, so nothing the hour
    asks reaches Bedrock."""
    if bedrock_writers():
        return False
    return os.environ.pop(BEDROCK_KEY_ENV, None) is not None


#: The council's dissent reasoner in the hour: the operator's Claude plan (his
#: word of 2026-11-14), the first of his Claude writers.
COUNCIL_DISSENT_PLAN = CLAUDE_WRITERS[:1]


def offer_plan_to_council() -> bool:
    """Offer the operator's Claude plan to the hour's council for its dissent,
    unless a plan is already configured; whether it was offered now.

    Inside the hour only the council's dissent reasoner asks the registry for
    a cloud brain (``build_dissent_llm_client``): the King is Ollama, and the
    writers, the reviewer and D15's reflector already ask his plans directly.
    With Bedrock out and no other cloud key, that reasoner found no brain at
    all (measured 2026-11-14), and missions were deliberated without a second
    opinion. The plan client keeps the full privacy filter, as the counter's
    does: the deliberation report carries his goal's words."""
    if config.PLAN_ENABLED:
        return False
    config.PLAN_CLAUDE_MODELS = COUNCIL_DISSENT_PLAN
    config.PLAN_ENABLED = True
    return True


#: GAGOS's work when the operator names none (2026-11-02): the lint rules
#: whose fix keeps behaviour, in its frontend and in its Python (its backend and
#: itself), then a first test for each frontend module that has none.
WORK_RULES = (*FIRST_RULES, *PYTHON_RULES, *BEHAVIOUR_RULES, MISSING_TEST)
#: An existing test shown to the test writer for this codebase's conventions,
#: when one this short sits beside the module and needs no masking.
MAX_EXAMPLE_CHARS = 6_000

#: Model calls in flight at most: Codex's starting point was 2 (2026-11-02);
#: raised to 4 on 2026-11-11 at the operator's word, from measured capacity:
#: each writer is a Claude Code or Codex process of about 0.4 to 0.6 GB, and the
#: laptop had about 3 GB free beside the backend and the sandbox's VM. Fewer run
#: when less is free (writers_at_once). The ESLint checks still run one at a
#: time, so a batch never holds more than one lint's memory.
WRITERS_AT_ONCE = 4
#: Memory a writer process is given room for, and memory left to everything
#: else, in MB (writers_at_once).
WRITER_MB = 600
SPARE_MB = 1200
#: A writer is tried on this many decided proposals before its record steers
#: how much work it gets.
EXPLORE = 5

#: The operator, 2026-11-02: "$100 a month for AWS". Every Bedrock call holds
#: its worst case against the UTC month's total first, and makes no call past it.
#: One setting with the gateway's ceiling over every metered call
#: (AIOS_CLOUD_MONTHLY_USD, 2026-11-10), which also holds this workshop's calls.
MONTHLY_AWS_USD = config.CLOUD_MONTHLY_USD
#: A deliberately high price for every writer, USD per million tokens (input,
#: output), and characters over-counted as tokens at 3 each where a provider
#: reports no tokens: one source with the gateway's ceiling
#: (aios/core/cloud_spend.py). Since 2026-11-10 a call is settled from the
#: tokens its provider reports; the price is still not AWS's bill.
PRICE_PER_MTOK = cloud_spend.PRICE_PER_MTOK
CHARS_PER_TOKEN = cloud_spend.CHARS_PER_TOKEN


def _month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def estimate_usd(chars_in: int, chars_out: int) -> float:
    price_in, price_out = PRICE_PER_MTOK
    return (chars_in * price_in + chars_out * price_out) / CHARS_PER_TOKEN / 1e6


def worst_case_usd(chars_in: int) -> float:
    price_in, price_out = PRICE_PER_MTOK
    return (
        chars_in / CHARS_PER_TOKEN * price_in + _g.MAX_OUTPUT_TOKENS * price_out
    ) / 1e6


def allocate(
    n: int, outcomes: dict[str, tuple[int, int]], roster: tuple[str, ...]
) -> list[str]:
    """Which writer takes each of *n* findings. A writer still being tried
    (fewer than EXPLORE decided proposals) gets one first; the rest go to
    every writer in proportion to its record, (accepted + 1) / (decided + 2),
    largest remainder first. GAGOS gives more work to the writers whose work
    is accepted: what it learns from experience is measured, not prompted."""
    if n <= 0 or not roster:
        return []
    record = {m: outcomes.get(m, (0, 0)) for m in roster}
    picks = [m for m in roster if record[m][1] < EXPLORE][:n]
    rest = n - len(picks)
    if rest:
        score = {m: (w + 1) / (d + 2) for m, (w, d) in record.items()}
        quota = {m: rest * score[m] / sum(score.values()) for m in roster}
        share = {m: int(quota[m]) for m in roster}
        by_remainder = sorted(roster, key=lambda m: share[m] - quota[m])
        for m in by_remainder[: rest - sum(share.values())]:
            share[m] += 1
        picks += [m for m in roster for _ in range(share[m])]
    return picks


TASK = "coding"


def operator_sentences() -> tuple[str, ...]:
    """What the operator approved about themselves, for the self-critic, which decides
    what GAGOS works on. It thinks on the operator's own plans; with the Bedrock
    writers back on it might not, and none goes out."""
    from aios.api.deps import get_memory_authority
    from aios.application.memory import about_operator as about

    if bedrock_writers():
        return ()
    # The memory reads its key when it is first built, and this may build it.
    _g._keys_missing((_g.LEARNING_KEY,))
    said = about.for_own_plans(get_memory_authority(), about.enrolled_operator())
    return tuple(_g.plan_egress_redact(sentence) for sentence in said)


def _direction_path() -> Path:
    return config.DATA_DIR / "gagos_daily" / "direction.json"


def cmd_direct(args: argparse.Namespace) -> int:
    """Record the operator's direction, relayed by his chief architect. Shows
    the direction in force when given nothing to change."""
    path = _direction_path()
    current = _g.load_direction(path)
    if not any([args.note, args.rules, args.focus, args.avoid, args.clear]):
        print(json.dumps(current.as_dict(), indent=2))
        return 0
    base = Direction() if args.clear else current
    updated = Direction(
        notes=base.notes + tuple(args.note or ()),
        rules=tuple(args.rules) if args.rules else base.rules,
        focus=tuple(args.focus) if args.focus else base.focus,
        avoid=tuple(args.avoid) if args.avoid else base.avoid,
    )
    stamped = set_direction(path, updated, said=args.said or "")
    print(json.dumps(stamped.as_dict(), indent=2))
    return 0


def ledger() -> DailyLedger:
    return DailyLedger(ledger_path())


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    ).stdout.strip()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


# --------------------------------------------------------------------- the model


def cloud_coding_allowed() -> tuple[bool, str]:
    """GAGOS's egress law for the "coding" task: the same derivation the router
    uses (constitution intersected with the active runtime profile)."""
    from aios.api.deps import get_policy_kernel
    from aios.core import router

    policy = get_policy_kernel().router_policy()
    probe = router.Provider(
        name="gagos-daily-probe",
        privacy=router.PRIVACY_CLOUD,
        cost=router.COST_HIGH,  # Bedrock's class (aios/core/router_wiring.py)
        available=True,
        models=("bedrock",),
    )
    allowed = router.policy_allows(policy, TASK, probe)
    return allowed, (
        f"cloud tasks in force {sorted(policy.cloud_tasks)}, max cost {policy.max_cost}"
    )


def egress_redact(text: str) -> str:
    """What GAGOS's egress scrubbers would send in place of *text*: the
    gateway's secret policy, then the privacy filter every route but the
    operator's plans keeps (Bedrock's). The oracle for :func:`mask_lines`,
    never a copy of their patterns."""
    return _egress(text, identifiers_shown=False)


def plan_egress_redact(text: str) -> str:
    """:func:`egress_redact` on the operator's plans' route for GAGOS's tracked
    code (his decision of 2026-11-11): keys, credentials and local paths
    hidden, identifiers shown (``PrivacyFilter(identifiers_shown=True)``)."""
    return _egress(text, identifiers_shown=True)


def _egress(text: str, *, identifiers_shown: bool) -> str:
    from aios.core.privacy_filter import PrivacyFilter
    from aios.runtime.secret_policy import SecretPolicy

    scrubbed = SecretPolicy().inspect_text(text).scrubbed
    safe, _audit = PrivacyFilter(identifiers_shown=identifiers_shown).filter(
        [{"role": "user", "content": scrubbed}]
    )
    return str(safe[0]["content"]) if safe else ""


#: The secret scanner's sliding window starts at every fifth character of the
#: WHOLE payload (``_sliding_window_entropy_scan``, frozen core), so whether a
#: span is redacted depends on where it lands in the prompt, modulo this.
SCAN_ALIGNMENTS = 5


def mask_redact(text: str) -> str:
    """The oracle masking asks: *text* as the egress scrubbers would leave it
    wherever it lands in a prompt. Each line is taken as redacted at the first
    of the scanner's window alignments that changes it; the whole text is
    redacted at each alignment, so every exemption still sees its context.

    2026-11-12: the operator's goal gt-838f049241 was refused unsent because
    ``ownsWorkSurface(writingTab.id, token)`` is scrubbed at offset 2 mod 5 and
    not at 0 -- the file was masked at one alignment, and the prompt checked at
    another."""
    return _aligned_redact(text, _g.egress_redact)


def plan_mask_redact(text: str) -> str:
    """:func:`mask_redact` on the operator's plans' route: what his Claude and
    Codex plans may not be shown of GAGOS's code (keys, credentials, local
    paths), wherever it lands in a prompt."""
    return _aligned_redact(text, _g.plan_egress_redact)


def _aligned_redact(text: str, egress_redact) -> str:
    """*text* as *egress_redact* leaves it at the first of the scanner's
    window alignments that changes each line (see :func:`mask_redact`)."""
    lines = text.splitlines(keepends=True)
    merged = list(lines)
    changed = [False] * len(lines)
    for shift in range(SCAN_ALIGNMENTS):
        pad = " " * shift
        whole = egress_redact(pad + text)
        found = whole[shift:].splitlines(keepends=True)
        if not whole.startswith(pad) or len(found) != len(lines):
            # A redaction took the padding or joined lines: judge each line
            # alone at this alignment.
            found = []
            for line in lines:
                alone = egress_redact(pad + line)
                found.append(alone[shift:] if alone.startswith(pad) else alone)
        for i, (line, other) in enumerate(zip(lines, found)):
            if not changed[i] and other != line:
                merged[i], changed[i] = other, True
    return "".join(merged)


#: How much of a failed delivery check's own output is kept with its reason.
SMOKE_EXCERPT = 600

#: The lines of a check's output that say what failed. Case-blind: Node's own
#: crash says "FATAL ERROR" (2026-11-15).
_FAILED_LINE = re.compile(
    r"FAIL|Error|×|✗|expected|Timeout|timed out|deadline|out of memory|Killed",
    re.IGNORECASE,
)
#: The first line of a step's detail: its exit code, not a reason.
_EXIT_LINE = re.compile(r"^exit -?\d+$")


def smoke_excerpt(steps: list) -> str:
    """The failing step's own last words, scrubbed, to keep beside a delivery
    check's reason: what the hour saw. Empty when no failed step said anything.

    2026-11-12: the UX-05 change failed delivery twice as "the tests related to
    the frontend targets did not pass", passed every reproduction outside the
    hour, and the output that would have said why was gone.

    2026-11-15: the exit code itself counted as a line that says why, so output
    with no other such line (a crash, a startup error) was cut to "exit 1".
    The exit code is kept, and with it the lines that say why or, when none
    does, the output's last lines."""
    failed = next((s for s in steps if not s.passed and (s.detail or "").strip()), None)
    if failed is None:
        return ""
    lines = [
        " ".join(line.split()) for line in failed.detail.splitlines() if line.strip()
    ]
    head = [line for line in lines[:1] if _EXIT_LINE.match(line)]
    rest = lines[len(head) :]
    said = head + ([line for line in rest if _FAILED_LINE.search(line)] or rest[-7:])
    # Kept in the local log and ledger only: a named credential is scrubbed, the
    # failing test's path is not (it is what says why).
    text = goal_intake.clerk_redact(" | ".join(said[-8:]))
    return f" ({failed.name}: {text[-SMOKE_EXCERPT:]})"


#: How much of a writer's own words a refusal keeps, scrubbed, when it made no edit.
NO_EDIT_EXCERPT = 240
#: How that refusal begins.
NO_EDIT = "the writer made no edit"


def no_edit_refusal(raw: str) -> str | None:
    """The refusal for a task's answer with no edit and no fenced file: what the
    writer is told to give when a task cannot be done in its files
    (``TASK_SYSTEM``). It keeps the writer's own words, scrubbed and cut short,
    so the operator and the reviewers can see why. None for any other answer.

    2026-11-12: the PERF-04 goal was refused twice as "expected exactly one
    fenced code block, got 0", and what the writer said was lost; it had been
    shown the test file but not the store whose API the test needed."""
    if is_edit_answer(raw) or "```" in (raw or ""):
        return None
    words = _g.egress_redact(" ".join((raw or "").split()))[:NO_EDIT_EXCERPT]
    return NO_EDIT + (f": {words!r}" if words else " (an empty answer)")


def would_be_altered(prompt: str, system: str) -> str | None:
    """Why the prompt would not reach the model as written, if it would not.
    A file the secret policy or the privacy filter would change is not sent:
    the model would be proposing against a different file."""
    return _altered(prompt, system, identifiers_shown=False)


def plan_would_be_altered(prompt: str, system: str) -> str | None:
    """:func:`would_be_altered` as the operator's plans' route filters it
    (identifiers shown)."""
    return _altered(prompt, system, identifiers_shown=True)


def _altered(prompt: str, system: str, *, identifiers_shown: bool) -> str | None:
    from aios.core.privacy_filter import PrivacyFilter
    from aios.runtime.secret_policy import SecretPolicy

    if SecretPolicy().inspect_text(prompt).scrubbed != prompt:
        return "the secret policy would scrub this file, so it is not sent"
    # An empty system message is not sent (the filter drops it), so it is not
    # checked either: dropping it is not altering the prompt.
    messages = [
        *([{"role": "system", "content": system}] if system else []),
        {"role": "user", "content": prompt},
    ]
    safe, _audit = PrivacyFilter(identifiers_shown=identifiers_shown).filter(messages)
    if safe != messages:
        return "the privacy filter would redact this file, so it is not sent"
    return None


#: The longest a plan writer may take over one answer.
WRITER_TIMEOUT_S = 600


def plan_writer(model: str):
    """One of GAGOS's writers on the operator's plans: the counter's own
    :class:`~aios.core.plan_cli.PlanCliClient`, sealed the same way (no tools,
    no session, none of his MCP servers or plugins, an empty directory, the
    privacy filter first, on his plans' route: identifiers shown). A call that gives no answer raises, and is recorded
    as a failed call, never as the model's work."""
    from aios.core.plan_cli import PlanCliClient

    return PlanCliClient(
        claude_models=(model,) if model in CLAUDE_WRITERS else (),
        codex_models=(model,) if model in CODEX_WRITERS else (),
        timeout_s=WRITER_TIMEOUT_S,
        # GAGOS's own tracked code, to the operator's own plans: identifiers
        # shown, keys, credentials and paths hidden (his decision, 11-11).
        identifiers_shown=True,
    )


def governed_completer(model: str, region: str):
    """``complete(prompt, system, request_id) -> str`` through organ 32's
    gateway, bound to the enrolled operator and the active constitution."""
    from aios.application.intelligence.gateway import AdvisoryChatCompletionAdapter
    from aios.core.bedrock import BedrockClient, credentials_available

    if model in PLAN_WRITERS:
        provider = _g.plan_writer(model)
    elif not credentials_available(region):
        raise SystemExit(
            f"no Bedrock credentials for {region}: set AWS_BEARER_TOKEN_BEDROCK "
            "(the operator's keystore) before proposing"
        )
    else:
        provider = AdvisoryChatCompletionAdapter(
            BedrockClient(
                model=model,
                region=region,
                max_tokens=_g.MAX_OUTPUT_TOKENS,
                temperature=0.0,
            ),
            model=model,
        )
    complete = _g._governed(
        provider,
        "one proposed fix of lint warnings in one file of GAGOS's own code, for "
        "review before the operator merges",
    )
    if model not in PLAN_WRITERS:
        return complete
    from aios.core.plan_cli import family

    which = family(model)

    def recorded(prompt: str, system: str, request_id: str) -> str:
        try:
            answer = complete(prompt, system, request_id)
        except Exception as exc:
            note_plan_call(which, exc)
            raise
        note_plan_call(which, None)
        return answer

    return recorded


def note_plan_call(family: str, error: BaseException | str | None) -> None:
    """Record how one call to the operator's plans ended, for the brief
    (:meth:`DailyLedger.record_plan_call`). Never fails the call it records."""
    try:
        _g.ledger().record_plan_call(family, error)
    except Exception as exc:  # noqa: BLE001 - a record must not break the work
        print(f"  (the plan call was not recorded: {type(exc).__name__}: {exc})")


def _governed(provider, desired_outcome: str, *, target="cloud"):
    """``complete(prompt, system, request_id) -> str``: *provider*'s call
    through organ 32's gateway, bound to the enrolled operator, the active
    constitution and the emergency stop."""
    from aios.api.deps import get_constitution_authority, get_emergency_stop
    from aios.application.intelligence.gateway import GovernedAdvisoryCompletionClient
    from aios.infrastructure.identity.sqlite_store import credential_digest

    snapshot = get_constitution_authority().get_active_snapshot()
    emergency_stop = get_emergency_stop()

    def complete(prompt: str, system: str, request_id: str) -> str:
        client = GovernedAdvisoryCompletionClient(
            provider,
            request_id=request_id,
            operator_identity_digest=credential_digest(
                snapshot.ratified_by_operator_id
            ),
            constitution_digest=snapshot.snapshot_digest,
            target=target,
            desired_outcome=desired_outcome,
            emergency_stop=emergency_stop,
        )
        return client.complete(prompt, system=system)

    return complete


# ---------------------------------------------------------------- agent workers
#
# 2026-11-15, the operator: "624 utilize also as per GAGOS". #624's crew (a lead
# and Claude Code agents with file tools and GAGOS's sandboxed run_tests) ran
# beside GAGOS's organs. Here its agents are a mission's workers: the council,
# the envelope, the Foundry's admission, the gateway, the sandbox, the review,
# promotion and delivery are the mission's, unchanged. The colony's decomposer
# is the lead.

#: How many turns an agent worker may take, and for how long.
AGENT_MAX_TURNS = 80
#: 2400 until 2026-12-07; then 1200, as agents went on by default: a
#: colony's parts wait for the one agent slot in turn, and the hour's run
#: should not outlast its hour (the first live agent took 67 s).
AGENT_TIMEOUT_S = 1200

AGENT_RULES = (
    "You are one of GAGOS's mission workers, working on GAGOS's own code in a "
    "copy of it. Some spans are replaced by placeholders (GAGOSMASK followed by "
    "Qs, an underscore and four digits): they hide values that may not leave "
    "this machine; keep every one you keep exactly as written and never invent "
    "one. The operator's palette and textures are sacred: never change a colour "
    "token or a texture asset. Never add eslint-disable, @ts-ignore, "
    "@ts-nocheck, @ts-expect-error, noqa, type: ignore, nosec or pragma comments."
)


def agent_workers_on() -> bool:
    """Whether GAGOS's agents work: a mission's writers, and a batch's first
    tests (tools/gagos_daily_parts/agents.py). On since 2026-12-07, when a live
    agent proved the posture on GAGOS's own code (step 2 of the colony order),
    one session at a time and each only when the memory for it is free;
    ``AIOS_GAGOS_AGENT_WORKERS=0`` switches them off."""
    return os.environ.get("AIOS_GAGOS_AGENT_WORKERS", "1").strip() != "0"


def agent_scopes(files: Sequence[str]) -> list[str]:
    """What an agent's copy holds: the frontend's sources for a frontend file,
    the top package for any other, so it can read what its files use."""
    return sorted(
        {
            "frontend/src/"
            if rel.startswith("frontend/src/")
            else rel.split("/", 1)[0] + "/"
            for rel in files
        }
    )


def agent_prompt(
    goal: str,
    files: Sequence[str],
    *,
    part: str = "",
    others: Sequence[tuple[Sequence[str], str]] = (),
    briefing: str = "",
    facts: Sequence[str] = (),
) -> str:
    """An agent worker's prompt: the goal (already scrubbed), its part when
    the colony split the goal, the only files it may change, how to prove the
    change with ``run_tests``, and the other workers' files it must leave."""
    lines = ["The operator's goal:", goal]
    if part:
        lines += [
            "",
            "Your part of it, the only one you do (other workers do the rest):",
            part,
        ]
    if briefing:
        lines += [
            "",
            "The local clerk's briefing (advisory; the goal above decides):",
            briefing,
        ]
    if facts:
        lines += ["", "Facts about this project, and the operator's direction:"]
        lines += [f"  - {fact}" for fact in facts]
    lines += [
        "",
        "You may change ONLY these files (create one if it does not exist yet): "
        + ", ".join(files)
        + ". Each is named by its file name, or folder/name when another file "
        "shares its name: find it with your file tools.",
        "Change nothing else. Read whatever you need. When you think your change "
        "works, call the run_tests tool; fix what it reports and call it again, "
        "until it answers PASSED or you can say exactly why not. Finish with a "
        "short summary of what you changed and the last run_tests answer.",
        TASK_TEST_WRITING_NOTE,
    ]
    if others:
        lines += ["", "Other workers change, in parallel (never touch their files):"]
        lines += [f"  - {', '.join(f)}: {work}" for f, work in others]
    return "\n".join(lines)


def agent_mcp_config(project: Path, state: Path, dest: Path) -> Path:
    """The one MCP server an agent may use: GAGOS's run_tests on its copy."""
    dest.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "gagos": {
                        "command": sys.executable,
                        "args": [
                            str(_g.REPO / "tools" / "gagos_crew_mcp.py"),
                            "--project",
                            str(project),
                            "--state",
                            str(state),
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    return dest


def agent_completer(
    model: str,
    *,
    workdir: Path,
    mcp_config: Path,
    timeout_s: int = AGENT_TIMEOUT_S,
    purpose: str = (
        "one mission worker's change to GAGOS's own code, made with file tools "
        "in a masked copy and tested in the sandbox, for review before the "
        "operator merges"
    ),
):
    """``complete(prompt, system, request_id) -> str``: one agent worker's whole
    session through organ 32's gateway, as one governed call: Claude Code for
    a Claude model, Codex for a GPT one (2026-12-08), each in the same
    posture."""
    from aios.core.plan_cli import CodexAgentClient, PlanAgentClient, family

    if family(model) == "codex":
        client: Any = CodexAgentClient(
            model, workdir=workdir, mcp_config=mcp_config, timeout_s=timeout_s
        )
    else:
        client = PlanAgentClient(
            model,
            workdir=workdir,
            mcp_config=mcp_config,
            max_turns=AGENT_MAX_TURNS,
            timeout_s=timeout_s,
        )
    return _g._governed(client, purpose)


def record_agent_change(
    led: DailyLedger,
    root: Path,
    head: str,
    task_id: str,
    changed: Mapping[str, str],
    *,
    model: str,
) -> list[str]:
    """An agent's change as proposals grouped under the task, through the same
    static checks as any task's: all or nothing (#624's crew, carried). A file
    absent at *head* is recorded as a creation. *root* is the project at
    *head*, as the mission's writer reads it."""
    verdicts: dict[str, StaticVerdict | None] = {}
    why: dict[str, str] = {}
    bases: dict[str, str] = {}
    texts = dict(changed)
    for rel in sorted(texts):
        path = root / rel
        bases[rel] = path.read_bytes().decode("utf-8") if path.is_file() else ""
        try:
            if is_python(rel):
                texts[rel] = format_python_text(root, rel, texts[rel])
            check = check_python_texts if is_python(rel) else _g.check_texts
            before = check(root, {rel: bases[rel]}, inline_off=True)[rel]
            after = check(root, {rel: texts[rel]}, inline_off=True)[rel]
        except StaticCheckUnavailable as exc:
            verdicts[rel], why[rel] = None, f"static checks unavailable: {exc}"
            continue
        verdict = task_verdict(rel, bases[rel], texts[rel], before, after)
        if verdict.passed and is_python(rel):
            # A test the agent wrote, changed or new, may not name what judges
            # GAGOS (2026-12-08); a removed import is checked where one was.
            taken = (
                import_refusal(root, rel, bases[rel], texts[rel])
                if path.is_file()
                else None
            ) or fence_refusal(root, rel, texts[rel])
            if taken:
                verdict = StaticVerdict(False, taken, verdict.changed_lines)
        verdicts[rel] = verdict
        if not verdict.passed:
            why[rel] = verdict.reason
    first = min(why) if why else None
    ids = []
    for rel in sorted(texts):
        refusal = None
        if first is not None and rel != first:
            refusal = (
                f"{first} was refused ({why[first]}); an agent's change is all or "
                "nothing"
            )
        elif first == rel and verdicts.get(rel) is None:
            refusal = why[rel]
        ids.append(
            led.record_proposal(
                Finding(rel, TASK_RULE, ()),
                base_text=bases[rel],
                base_commit=head,
                model=model,
                new_text=texts[rel],
                verdict=verdicts.get(rel),
                refusal=refusal,
                group_id=task_id,
                op=None if (root / rel).is_file() else OP_CREATE,
            )
        )
    return ids


#: The local writer a goal a mission skill guides is offered to first
#: (2026-11-15, the operator: "best of both"): his own local model, the one he
#: kept (2026-10-20). ``AIOS_GAGOS_LOCAL_WRITER`` names another; empty turns
#: local-first off.
LOCAL_WRITER = "qwen3.5:9b"
#: The most a local first attempt may read and rewrite, in characters: at about
#: 7 tokens a second on his laptop, a bigger file would hold it half an hour.
LOCAL_FIRST_MAX_CHARS = 8_000
#: How long the local writer may take, and the context that holds a whole file,
#: its instructions and its answer (Ollama's default of 4,096 tokens would cut
#: the prompt silently).
LOCAL_WRITER_TIMEOUT_S = 900
LOCAL_WRITER_NUM_CTX = 16_384


def local_writer() -> str:
    """The local writer's model, or "" when local-first is off."""
    return os.environ.get("AIOS_GAGOS_LOCAL_WRITER", LOCAL_WRITER).strip()


def local_completer(model: str):
    """``complete(prompt, system, request_id) -> str`` on the operator's own
    machine (2026-11-15): his Ollama model, through organ 32's gateway as every
    writer's call goes, with the local target. Nothing leaves the laptop; its
    thinking is off, so its time goes to the answer."""
    from aios.api.deps import get_constitution_authority, get_emergency_stop
    from aios.application.intelligence.gateway import (
        AdvisoryChatCompletionAdapter,
        GovernedAdvisoryCompletionClient,
    )
    from aios.core.llm import OllamaClient
    from aios.infrastructure.identity.sqlite_store import credential_digest

    provider = AdvisoryChatCompletionAdapter(
        OllamaClient(
            model=model,
            timeout_s=LOCAL_WRITER_TIMEOUT_S,
            temperature=0.0,
            num_ctx=LOCAL_WRITER_NUM_CTX,
            think=False,
        ),
        model=model,
    )
    snapshot = get_constitution_authority().get_active_snapshot()
    emergency_stop = get_emergency_stop()

    def complete(prompt: str, system: str, request_id: str) -> str:
        client = GovernedAdvisoryCompletionClient(
            provider,
            request_id=request_id,
            operator_identity_digest=credential_digest(
                snapshot.ratified_by_operator_id
            ),
            constitution_digest=snapshot.snapshot_digest,
            target="local",
            desired_outcome=(
                "one proposed change for a goal of a kind GAGOS learned, in GAGOS's "
                "own code, verified and reviewed before the operator merges"
            ),
            emergency_stop=emergency_stop,
        )
        return client.complete(prompt, system=system)

    return complete
