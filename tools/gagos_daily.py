#!/usr/bin/env python3
"""GAGOS's daily work on its own frontend (D14): propose, review, report, deliver.

docs/learning/PAYOFF_PREREGISTRATION.md D14. Each step is its own command, so a
day can stop anywhere and resume, and every outcome is in the ledger
(``<AIOS_DATA_DIR>/gagos_daily/ledger.db``):

  propose   lint the frontend of --project (a clean checkout of master); for up
            to --budget findings (one file, one rule), ask GAGOS's writers
            (Claude Sonnet and Haiku through Claude Code on the operator's plan,
            and Bedrock models within his monthly AWS ceiling, several at once,
            each finding to one, routed by their accepted record)
            through the one gateway for the whole corrected file, and run the
            unattended static checks. Nothing a model wrote is executed.
  test      each proposal awaiting review has its tests run in the executor's
            sandbox (no network, read-only, nothing from the host's
            environment), judged against its base: one that breaks a test
            passing without it is refused before review. Python only, so far.
  review    --reviewer codex|claude: each open proposal is reviewed by a fresh,
            read-only, tool-less session that sees the rule, the warnings, the
            whole original file and the diff, and returns a schema-checked
            verdict. A proposal is accepted when Claude Code accepts (Codex no
            longer, operator 2026-11-02); a reject from either rejects it.
  deliver   apply the accepted proposals to a daily branch in --worktree (reset
            to origin/master), each checked there (parse, no ESLint error, the
            tests that import it) and committed on its own; a check that fails
            on master without the change too says nothing about it, and CI
            judges it. --open-pr pushes and opens one PR. The operator merges;
            CI gates.
  report    the day's work and D14's running numbers, as Markdown.
  score     the completion scoreboard (2026-11-10): what each hour's batch
            measured on master before asking any model -- warnings, those in
            and out of GAGOS's rules, frontend modules with no test, test files
            that can skip, organs green -- the latest against the first hour.
  reflect   D15 (2026-11-11, docs/learning/PAYOFF_PREREGISTRATION.md): settle the
            playbook's credit, then reflect on up to three rules with new
            verdicts: a strong model reads why their proposals were and were not
            accepted (reasons, never code) and the curator keeps its general
            strategies and pitfalls. Run by `daily` after the reviews.
  d15       D15's decided counts per arm; `--final` runs its one pre-registered
            analysis (H1, H1c with Holm, harm), only at the stopping rule.
  task      the operator's own work (2026-11-03): ``task add --file REL TEXT``
            queues a change in his words on one file, or on up to four more
            (``--also REL``, repeatable); propose takes open tasks before any
            lint finding, and they are tested, reviewed against his words and
            delivered like the rest. A task over several files is one writer
            call, one proposal per changed file (grouped, all or nothing), one
            test run, one review and one commit. ``task list``, ``task cancel``.

The model call needs, by GAGOS's own law, the "coding" task allowed to the cloud
(constitution intersected with the runtime profile: AIOS_ROUTER_CLOUD_TASKS), and
for a Bedrock writer Bedrock credentials; without either it refuses and says
which. Run it with
AIOS_DATA_DIR set to the operator's data, so the call is bound to his enrolled
identity and constitution, and is recorded in his model-call ledger.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from aios import config  # noqa: E402
from aios.core import cloud_spend  # noqa: E402
from aios.core.model_availability import needs_sign_in  # noqa: E402
from aios.domain.reviews import queen_review  # noqa: E402
from aios.maintenance import goal_intake  # noqa: E402
from aios.maintenance.daily_work import (  # noqa: E402
    ARM_ON,
    ARM_OFF,
    REFLECT_PER_SIDE,
    REFLECTIONS_PER_BATCH,
    REFLECTOR_SYSTEM,
    ReflectionRefused,
    d15_arm,
    parse_reflection,
    reflection_prompt,
    BEHAVIOUR_RULES,
    UNTESTED_BEHAVIOUR,
    ledger_path,
    FIRST_RULES,
    MISSING_TEST,
    NO_MODEL,
    OP_CREATE,
    OP_DELETE,
    UNSHOWABLE,
    PYTHON_RULES,
    is_python_rule,
    MASK_TOKEN,
    MAX_TASK_FILE_CHARS,
    MAX_TASK_TOTAL_CHARS,
    REVIEW_SCHEMA,
    REQUIRED_REVIEWERS,
    REVIEWERS,
    MAX_TASK_FILES,
    TASK_RULE,
    TASK_STATUSES,
    TESTER_SYSTEM,
    TaskRefused,
    DailyLedger,
    Direction,
    load_direction,
    set_direction,
    Finding,
    MaskingFailed,
    StaticVerdict,
    ProposalRefused,
    digest,
    findings,
    first_test_prompt,
    first_test_review_prompt,
    first_test_verdict,
    is_python,
    mask_aligned,
    mask_like,
    mask_lines,
    missing_tests,
    is_edit_answer,
    parse_edits,
    parse_proposal,
    parse_review,
    parse_task_edits,
    parse_task_files,
    project_facts,
    proposal_prompt,
    proposer_system,
    review_prompt,
    static_verdict,
    subject_of,
    task_files_prompt,
    task_files_review_prompt,
    task_files_system,
    task_prompt,
    task_review_prompt,
    task_system,
    task_verdict,
    unified_diff,
    unmask,
)
from aios.maintenance.frontend_static import (  # noqa: E402
    PORT_MANIFEST,
    StaticCheckUnavailable,
    check_texts,
    editable_frontend_files,
    port_manifest_after,
)
from aios.maintenance.python_static import (  # noqa: E402
    FROZEN,
    PYTHON_SCOPE,
    check_python_texts,
    editable_python_files,
    format_python_text,
    import_refusal,
)

# One derivation for the workshop and the counter (2026-11-03): how a Codex
# session is sealed, and where the real Claude Code binary is.
from aios.application.governance.emergency_stop import EmergencyStopError  # noqa: E402
from aios.application.workers.workshop_foundry import (  # noqa: E402
    WorkshopFoundry,
    WriterLeg,
)
from aios.core.plan_cli import CLAUDE_SEALED, CODEX_SEALED  # noqa: E402
from aios.core.plan_cli import claude_executable as _claude_executable  # noqa: E402
from aios.core.plan_cli import codex_executable as _codex_executable  # noqa: E402
from aios.maintenance.sandbox_tests import (  # noqa: E402
    BROKE_PREFIX,
    NEW_TESTS_FAIL_PREFIX,
    PASSED,
    UNAVAILABLE,
    BaseTrees,
    SandboxVerdict,
    run_change_tests,
)

DEFAULT_MODEL = "mistral.mistral-large-3-675b-instruct"
#: A whole-file proposal for a longer file would not fit one answer reliably.
MAX_FILE_CHARS = 40_000
#: The longest answer a writer may give, in tokens.
MAX_OUTPUT_TOKENS = 12_000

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
        ("Claude", CLAUDE_WRITERS, PLAN_PROPOSALS_PER_BATCH),
        ("OpenAI", CODEX_WRITERS, CODEX_PROPOSALS_PER_BATCH),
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
    return (chars_in / CHARS_PER_TOKEN * price_in + MAX_OUTPUT_TOKENS * price_out) / 1e6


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


def _direction_path() -> Path:
    return config.DATA_DIR / "gagos_daily" / "direction.json"


def cmd_direct(args: argparse.Namespace) -> int:
    """Record the operator's direction, relayed by his chief architect. Shows
    the direction in force when given nothing to change."""
    path = _direction_path()
    current = load_direction(path)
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
    return _aligned_redact(text, egress_redact)


def plan_mask_redact(text: str) -> str:
    """:func:`mask_redact` on the operator's plans' route: what his Claude and
    Codex plans may not be shown of GAGOS's code (keys, credentials, local
    paths), wherever it lands in a prompt."""
    return _aligned_redact(text, plan_egress_redact)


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
    words = egress_redact(" ".join((raw or "").split()))[:NO_EDIT_EXCERPT]
    return "the writer made no edit" + (
        f": {words!r}" if words else " (an empty answer)"
    )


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
        provider = plan_writer(model)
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
                max_tokens=MAX_OUTPUT_TOKENS,
                temperature=0.0,
            ),
            model=model,
        )
    complete = _governed(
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
        ledger().record_plan_call(family, error)
    except Exception as exc:  # noqa: BLE001 - a record must not break the work
        print(f"  (the plan call was not recorded: {type(exc).__name__}: {exc})")


def _governed(provider, desired_outcome: str):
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
            target="cloud",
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
AGENT_TIMEOUT_S = 2400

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
    """Whether a mission's writers are agents: ``AIOS_GAGOS_AGENT_WORKERS=1``.
    Off until a complete live run has proven them on GAGOS's own code; each
    agent holds a Claude Code process and a masked copy (about 1-2 GB), so the
    operator says when the laptop runs one."""
    return os.environ.get("AIOS_GAGOS_AGENT_WORKERS", "0").strip() == "1"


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
        + ", ".join(files),
        "Change nothing else. Read whatever you need. When you think your change "
        "works, call the run_tests tool; fix what it reports and call it again, "
        "until it answers PASSED or you can say exactly why not. Finish with a "
        "short summary of what you changed and the last run_tests answer.",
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
                            str(REPO / "tools" / "gagos_crew_mcp.py"),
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


def agent_completer(model: str, *, workdir: Path, mcp_config: Path):
    """``complete(prompt, system, request_id) -> str``: one agent worker's whole
    session through organ 32's gateway, as one governed call."""
    from aios.core.plan_cli import PlanAgentClient

    return _governed(
        PlanAgentClient(
            model,
            workdir=workdir,
            mcp_config=mcp_config,
            max_turns=AGENT_MAX_TURNS,
            timeout_s=AGENT_TIMEOUT_S,
        ),
        "one mission worker's change to GAGOS's own code, made with file tools "
        "in a masked copy and tested in the sandbox, for review before the "
        "operator merges",
    )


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
            check = check_python_texts if is_python(rel) else check_texts
            before = check(root, {rel: bases[rel]}, inline_off=True)[rel]
            after = check(root, {rel: texts[rel]}, inline_off=True)[rel]
        except StaticCheckUnavailable as exc:
            verdicts[rel], why[rel] = None, f"static checks unavailable: {exc}"
            continue
        verdict = task_verdict(rel, bases[rel], texts[rel], before, after)
        if verdict.passed and is_python(rel) and path.is_file():
            taken = import_refusal(root, rel, bases[rel], texts[rel])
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


# --------------------------------------------------------------------- propose


def task_jobs(
    led: DailyLedger,
    root: Path,
    head: str,
    busy: set[str],
    notes: tuple[str, ...],
    facts: tuple[str, ...],
    budget: int,
) -> list[tuple]:
    """The operator's open tasks made ready, oldest first, as the same jobs the
    batch makes of lint findings (elements 8 and 9 are the task's id and, for a
    task over several files, every file's ``(rel, text, masked, mapping,
    facts)``; None for a task over one; the tenth is the job as the full
    filter shows it, see :func:`job_for`). What GAGOS cannot do is refused
    here with a reason, and no model is asked. A task one of whose files
    another unmerged GAGOS change or an earlier task of this batch holds waits,
    open, for a later hour. Every file of a task must be one GAGOS may edit,
    readable, within the bound, maskable; the files together within
    ``MAX_TASK_TOTAL_CHARS``: the writer returns every changed file whole in one
    answer (:func:`build_task_job`).

    A goal the council has (move A3, 2026-11-13: originated as a mission, or
    run as one) is withheld: its mission's worker is the writer, never a
    second one beside it. So is a goal queued for the council alone, while it
    waits for a slot of the operator's envelope."""
    jobs: list[tuple] = []
    editable: dict[bool, set[str] | Exception] = {}
    held: set[str] = set()
    # Goals through the clerk (2026-11-11): the writer reads the clerk's
    # briefing beside the operator's words. The clerk is advisory: a goal it
    # has not briefed (no model qualified yet) is worked on as before.
    intakes = led.intakes() if goals_through_clerk() else {}
    with_council = council_goals(led) | led.held_for_council()
    for task in led.tasks(status="open"):
        if len(jobs) >= budget:
            break
        tid = task["task_id"]
        if tid in with_council:
            continue
        made = {
            plan: build_task_job(
                root,
                head,
                task,
                notes=notes,
                facts=facts,
                intakes=intakes,
                editable=editable,
                busy=busy | held,
                plan=plan,
            )
            for plan in (True, False)
        }
        kind, value = both_routes(made[True], made[False])
        if kind == "refuse":
            led.refuse_task(tid, value)
            print(f"  task {tid} refused: {value}")
        elif kind == "wait":
            print(f"  task {tid} waits: {value}")
        else:
            held.update(task["files"])
            jobs.append(value)
    return jobs


def both_routes(plan: tuple[str, Any], full: tuple[str, Any]) -> tuple[str, Any]:
    """One job of a task built for both routes (:func:`build_task_job`):
    ``("job", job)`` with the plans' build first and the full one as its tenth
    element (:func:`job_for`), the full build for every writer when only it
    could be made, or the full build's refusal or wait."""
    if full[0] == "wait":
        return full
    if plan[0] == "job":
        return "job", (*plan[1], full[1])
    if full[0] == "job":
        return "job", (*full[1], None)
    return full


def creatable(root: Path, rel: str, allowed: set[str]) -> bool:
    """Whether a task may create *rel* (2026-11-15, the operator: "624 utilize
    also as per GAGOS"): it does not exist at the base, and its folder already
    holds a file GAGOS may edit with the same suffix. A new file only ever joins
    an editable neighbour of its kind: never in the frozen core, never in a
    folder GAGOS has no file in."""
    if (root / rel).exists() or rel.startswith(FROZEN):
        return False
    folder, suffix = Path(rel).parent.as_posix(), Path(rel).suffix
    return bool(suffix) and any(
        Path(other).parent.as_posix() == folder and Path(other).suffix == suffix
        for other in allowed
    )


def build_task_job(
    root: Path,
    head: str,
    task: dict,
    *,
    notes: tuple[str, ...],
    facts: tuple[str, ...],
    intakes: dict,
    editable: dict[bool, set[str] | Exception],
    busy: set[str] = frozenset(),
    plan: bool = False,
    grouped: bool = False,
) -> tuple[str, Any]:
    """One of the operator's tasks made ready as a writer's job: ``("job",
    job)``, or ``("refuse", reason)`` for what GAGOS cannot do, or ``("wait",
    reason)`` while another unmerged GAGOS change holds one of its files.
    *editable* caches which files GAGOS may edit, by kind, across calls. No
    model is asked here. *plan*: masked as the operator's plans' route filters
    GAGOS's code (identifiers shown); else under the full filter. The operator's
    own words are scrubbed with the full filter on either route. *grouped*: a
    job over one file is asked and recorded as one over several, under the
    task's id, as a colony's part is (:meth:`MissionWork.write`)."""
    tid = task["task_id"]
    files = task["files"]
    parts: list[tuple[str, str, str, dict, tuple[str, ...]]] = []
    # The files the task creates (:func:`creatable`): shown to the writer as
    # new, the job always one over several files, so record_task_files records
    # each as a creation.
    new_files: list[str] = []
    waits: str | None = None
    # Each file under a prefix of its own: a placeholder moved between
    # files is never restored as the wrong span.
    floor = 1
    for rel in files:
        python = is_python(rel)
        if python not in editable:
            # The same files its lint work may change: never the frozen core
            # nor an organ's entrypoint.
            try:
                editable[python] = set(
                    editable_python_files(root)
                    if python
                    else editable_frontend_files(root)
                )
            except (StaticCheckUnavailable, subprocess.CalledProcessError) as exc:
                editable[python] = exc
        allowed = editable[python]
        if isinstance(allowed, Exception):
            return "wait", f"which files GAGOS may edit is unknown: {allowed}"
        new = rel not in allowed and creatable(root, rel, allowed)
        if rel not in allowed and not new:
            return "refuse", (
                f"{rel} is not a file GAGOS may edit: it is frozen core or an "
                "organ's entrypoint, or it does not exist here and its folder holds "
                "no file of its kind GAGOS may edit"
            )
        if rel in busy:
            waits = waits or f"another GAGOS change holds {rel}"
            continue
        if new:
            text = ""
            new_files.append(rel)
        else:
            try:
                text = (root / rel).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                return "refuse", f"{rel} cannot be read as text: {exc}"
        if len(text) > MAX_TASK_FILE_CHARS:
            return "refuse", (
                f"{rel} is {len(text)} characters; the bound for a file a task "
                f"changes is {MAX_TASK_FILE_CHARS}"
            )
        try:
            masked, mapping = mask_lines(
                text, plan_mask_redact if plan else mask_redact, min_width=floor
            )
        except MaskingFailed as exc:
            return "refuse", str(exc)
        if mapping:
            floor = next(iter(mapping))[:-4].count("Q") + 1
        parts.append((rel, text, masked, mapping, notes if python else facts))
    if waits:
        return "wait", waits
    if len(files) > 1:
        # Measured as sent: a placeholder can be longer than what it hides,
        # so the masked texts are what must fit one answer (a reviewer of
        # D14, 2026-11-03).
        total = max(
            sum(len(part[1]) for part in parts),
            sum(len(part[2]) for part in parts),
        )
        if total > MAX_TASK_TOTAL_CHARS:
            return "refuse", (
                f"the task's {len(files)} files are {total} characters together; "
                f"the bound for a task over several files is "
                f"{MAX_TASK_TOTAL_CHARS} (what one writer's prompt may carry)"
            )
    rel, text, masked, mapping, known = parts[0]
    # His words are scrubbed like his direction notes before any model
    # reads them.
    said = egress_redact(task["text"])
    briefing = egress_redact(goal_intake.writer_briefing(intakes.get(tid)))
    grouped = grouped or bool(new_files)
    if len(files) == 1 and not grouped:
        prompt = task_prompt(
            rel, said, masked, masked=bool(mapping), facts=known, briefing=briefing
        )
        system = task_system(rel)
    else:
        prompt = task_files_prompt(
            said,
            [(p[0], p[2]) for p in parts],
            masked=any(p[3] for p in parts),
            # Facts that fit every file: a mix of kinds gets the frontend's,
            # which hold the operator's notes too.
            facts=notes if all(is_python(p[0]) for p in parts) else facts,
            briefing=briefing,
            new=new_files,
        )
        system = task_files_system(files)
    altered = (plan_would_be_altered if plan else would_be_altered)(prompt, system)
    if altered:
        return "refuse", altered
    common = dict(base_text=text, base_commit=head, facts=known)
    return "job", (
        Finding(rel, TASK_RULE, ()),
        text,
        masked,
        mapping,
        prompt,
        system,
        common,
        tid,
        parts if len(files) > 1 or grouped else None,
    )


def record_task_files(
    led: DailyLedger,
    root: Path,
    lint: threading.Lock,
    job: tuple,
    *,
    model: str,
    raw: str,
    took,
    started: float,
) -> None:
    """A writer's answer to a task over several files, read, checked and
    recorded: one proposal per CHANGED file, each grouped under the task's id,
    and the task taken by the first. All or nothing: when any file's change is
    refused, every file of the group is, saying which and why. An answer that
    cannot be read, or changes nothing, is one refused proposal on the task's
    first file, as for a task over one."""
    f, _text, _masked, _mapping, _prompt, _system, common, task_id, parts = job
    head = common["base_commit"]
    whole = dict(common, model=model)

    def refused(why: str) -> None:
        pid = led.record_proposal(f, **whole, new_text=None, verdict=None, refusal=why)
        took(pid)
        print(f"  {pid} {f.rel} ({model}): refused: {why}")

    try:
        why = no_edit_refusal(raw)
        if why:
            raise ProposalRefused(why)
        answered = (
            parse_task_edits(raw, [p[2] for p in parts])
            if is_edit_answer(raw)
            # A file the task creates ends with a newline, as a first test does.
            else parse_task_files(raw, [p[1] or "\n" for p in parts])
        )
        changed: dict[int, str] = {}
        for i, new in sorted(answered.items()):
            rel, text, masked, mapping, _facts = parts[i]
            # Each file's own placeholders may repeat, as in a task over one
            # file (record_one_file); another file's are refused just below.
            new_text = unmask(new, mapping, masked=masked, repeat=True)
            # A placeholder of another file's mask stays in the text, unrestored:
            # the writer moved it, and it would be written into the file.
            strange = set(MASK_TOKEN.findall(new_text)) - set(MASK_TOKEN.findall(text))
            if strange:
                raise ProposalRefused(
                    f"the answer puts a placeholder of another file into {rel}: "
                    f"{sorted(strange)[0]}"
                )
            if new_text != text:
                changed[i] = new_text
    except ProposalRefused as exc:
        refused(str(exc))
        return
    if not changed:
        refused(
            "the writer returned every file unchanged: the task may need more than "
            "these files"
        )
        return
    # Each changed file once more through the static checks, both texts, each
    # also with inline configuration off (see task_verdict).
    verdicts: dict[int, StaticVerdict | None] = {}
    why: dict[int, str] = {}
    for i, new_text in changed.items():
        rel, text, _masked, _mapping, _facts = parts[i]
        try:
            if is_python(rel):
                # The layout the required format gate accepts (2026-11-04).
                new_text = changed[i] = format_python_text(root, rel, new_text)
            check = check_python_texts if is_python(rel) else check_texts
            with lint:
                before = check(root, {rel: text}, inline_off=True)[rel]
                after = check(root, {rel: new_text}, inline_off=True)[rel]
        except StaticCheckUnavailable as exc:
            verdicts[i], why[i] = None, f"static checks unavailable: {exc}"
            continue
        verdict = task_verdict(rel, text, new_text, before, after)
        if verdict.passed and is_python(rel):
            # Ruff sees one file; what other modules take from it is checked here.
            taken = import_refusal(root, rel, text, new_text)
            if taken:
                verdict = StaticVerdict(False, taken, verdict.changed_lines)
        verdicts[i] = verdict
        if not verdict.passed:
            why[i] = verdict.reason
    first = min(why) if why else None
    ids = []
    for i, new_text in changed.items():
        rel, text, _masked, _mapping, known = parts[i]
        own = dict(
            base_text=text,
            base_commit=head,
            model=model,
            facts=known,
            group_id=task_id,
        )
        refusal = None
        if first is not None and i != first:
            refusal = (
                f"{parts[first][0]} was refused ({why[first]}); a task over several "
                "files is all or nothing"
            )
        elif first == i and verdicts[i] is None:
            refusal = why[i]
        ids.append(
            led.record_proposal(
                Finding(rel, TASK_RULE, ()),
                **own,
                new_text=new_text,
                verdict=verdicts[i],
                refusal=refusal,
                # A file the task creates (build_task_job's new files).
                op=OP_CREATE if not text and not (root / rel).exists() else None,
            )
        )
    took(ids[0])
    state = (
        "PASSED static checks"
        if first is None
        else f"REFUSED: {parts[first][0]}: {why[first]}"
    )
    lines = sum((v.changed_lines if v else 0) for v in verdicts.values())
    print(
        f"  {ids[0]} {TASK_RULE} in {len(changed)} file(s) from {f.rel} ({model}): "
        f"{state} ({lines} lines, {time.monotonic() - started:.0f}s)"
    )


def record_one_file(
    led: DailyLedger,
    root: Path,
    lint: threading.Lock,
    job: tuple,
    *,
    model: str,
    raw: str,
    took,
    started: float,
) -> None:
    """A writer's answer to a job over one file (a lint finding, a first test,
    or a task over one file), read, checked and recorded as one proposal: the
    proposal is *took* when the model answered, passed or refused. The batch
    and a council mission's writer (move A3) record answers the same way."""
    f, text, masked, mapping, _prompt, _system, common, task_id, _parts = job
    common = dict(common, model=model)
    try:
        # A new test takes its module's line endings, and ends with one.
        shape = text if f.rule != MISSING_TEST else ("\r\n" if "\r\n" in text else "\n")
        why = no_edit_refusal(raw) if f.rule == TASK_RULE else None
        if why:
            raise ProposalRefused(why)
        answer = (
            parse_edits(raw, original=masked)
            if f.rule == TASK_RULE and is_edit_answer(raw)
            else parse_proposal(raw, original=shape)
        )
        # A first test and a task may repeat a placeholder the file holds: a
        # test calls the module's functions again, and a hidden name is hidden
        # at every call (2026-11-14: the council's goal gt-15f3457c24 asked for
        # five more calls of a name the secret scanner hides, and every
        # correct answer was refused). A lint fix still may not.
        new_text = unmask(
            answer, mapping, masked=masked, repeat=f.rule in (MISSING_TEST, TASK_RULE)
        )
    except ProposalRefused as exc:
        pid = led.record_proposal(
            f, **common, new_text=None, verdict=None, refusal=str(exc)
        )
        took(pid)
        print(f"  {pid} {f.rel} ({model}): refused: {exc}")
        return
    try:
        if is_python(f.rel):
            # The layout the required format gate accepts (2026-11-04).
            new_text = format_python_text(root, f.rel, new_text)
        # Both texts once more, each also with inline configuration off,
        # so what disable comments hide can be compared (static_verdict).
        check = check_python_texts if is_python(f.rel) else check_texts
        with lint:
            if f.rule == MISSING_TEST:
                before = None
            else:
                before = check(root, {f.rel: text}, inline_off=True)[f.rel]
            after = check(root, {f.rel: new_text}, inline_off=True)[f.rel]
    except StaticCheckUnavailable as exc:
        pid = led.record_proposal(
            f,
            **common,
            new_text=new_text,
            verdict=None,
            refusal=f"static checks unavailable: {exc}",
        )
        took(pid)
        print(f"  {pid} {f.rel} ({model}): {exc}")
        return
    if task_id:
        verdict = task_verdict(f.rel, text, new_text, before, after)
    elif before is None:
        verdict = first_test_verdict(f, new_text, after)
    else:
        verdict = static_verdict(f, text, new_text, before, after)
    if verdict.passed and is_python(f.rel):
        # Ruff sees one file; what other modules take from it is checked here.
        taken = import_refusal(root, f.rel, text, new_text)
        if taken:
            verdict = StaticVerdict(False, taken, verdict.changed_lines)
    pid = led.record_proposal(f, **common, new_text=new_text, verdict=verdict)
    took(pid)
    state = "PASSED static checks" if verdict.passed else f"REFUSED: {verdict.reason}"
    print(
        f"  {pid} {f.rule} in {f.rel} ({model}): {state} "
        f"({verdict.changed_lines} lines, {time.monotonic() - started:.0f}s)"
    )


def job_for(job: tuple, model: str) -> tuple | str:
    """The job as *model*'s route may be shown it. A job is built for the
    operator's plans (identifiers shown) and for every other route (the full
    filter); its tenth element is the other build: the full one, a refusal
    when the full filter could not show it, or None when both are the same.
    Returns the nine-element job, or why this writer may not take it."""
    primary, other = tuple(job[:9]), job[9] if len(job) > 9 else None
    if model in PLAN_WRITERS or other is None:
        return primary
    return other


def job_files(job: tuple) -> list[str]:
    """The files one batch job writes: a task's several, or its finding's one."""
    parts = job[8]
    return [part[0] for part in parts] if parts else [job[0].rel]


def cortex_bus():
    """The cortex bus's outbox the backend reads, or None when the bus is off:
    where the hour's writers and the council's missions it runs post their
    events, so the face's portrait sees GAGOS's work (2026-11-13: the missions
    ran with no bus, and the portrait could not count one)."""
    from aios.runtime.cortex_bus import CortexBus

    return CortexBus() if config.CORTEX_BUS else None


def writers_foundry() -> WorkshopFoundry:
    """The Worker Foundry the batch's writers are admitted by: under the
    operator's durable emergency stop (the one the gateway already obeys) and on
    the cortex bus's outbox, which the backend reads."""
    from aios.api.deps import get_emergency_stop

    return WorkshopFoundry(
        emergency_stop=get_emergency_stop(),
        bus=cortex_bus(),
        writers_at_once=writers_at_once(),
    )


def writers_at_once(free_mb: float | None = None) -> int:
    """How many writers run at once now: :data:`WRITERS_AT_ONCE`, fewer when
    the laptop has less free memory than they and :data:`SPARE_MB` need, and
    never fewer than one (2026-11-11)."""
    if free_mb is None:
        try:
            import psutil

            free_mb = psutil.virtual_memory().available / 2**20
        except Exception:  # unknown: the configured bound stands
            return WRITERS_AT_ONCE
    room = int((free_mb - SPARE_MB) // WRITER_MB)
    return max(1, min(WRITERS_AT_ONCE, room))


def cmd_propose(args: argparse.Namespace) -> int:
    root = Path(args.project).resolve()
    led = ledger()
    head = _git(root, "rev-parse", "HEAD")
    direction = load_direction(_direction_path())
    # The operator's taste reaches the proposer and both reviewers, scrubbed
    # like everything else that leaves the machine.
    notes = tuple(
        f"The operator's direction: {egress_redact(note)}" for note in direction.notes
    )
    facts = project_facts(root) + notes
    if _git(root, "status", "--porcelain", "--", "frontend/src", *PYTHON_SCOPE):
        print(f"refused: GAGOS's files have uncommitted changes in {root}")
        return 2
    rules = tuple(args.rules or direction.rules or WORK_RULES)
    texts = {
        rel: (root / rel).read_bytes().decode("utf-8")
        for rel in editable_frontend_files(root)
    }
    try:
        results = check_texts(root, texts)
    except StaticCheckUnavailable as exc:
        print(f"refused: {exc}")
        return 2
    python_checked = False
    if any(is_python_rule(r) for r in rules):
        # Its backend and itself; unavailable, the frontend's work goes on.
        try:
            py_texts = {
                rel: (root / rel).read_bytes().decode("utf-8")
                for rel in editable_python_files(root)
            }
            results.update(check_python_texts(root, py_texts))
            texts.update(py_texts)
            python_checked = True
        except (StaticCheckUnavailable, subprocess.CalledProcessError) as exc:
            print(f"Python work skipped this batch: {exc}")
    every = Counter(m.rule for r in results.values() for m in r.warnings())
    busy = set(getattr(args, "skip", None) or ())

    def base_of(f: Finding) -> str:
        # A first test's base is its module: a changed module is new work.
        return texts[subject_of(f.rel)] if f.rule == MISSING_TEST else texts[f.rel]

    candidates = findings(results, rules=[r for r in rules if r != MISSING_TEST])
    if MISSING_TEST in rules:
        candidates += missing_tests(texts, lambda rel: (root / rel).exists())
    work = direction.steer(
        [
            f
            for f in candidates
            if f.rel not in busy
            and led.may_attempt(f.rel, f.rule, digest(base_of(f)))
            # D16: an attempt is not spent before its rule's playbook exists
            # (while D15's playbook is on; it ended 2026-12-01).
            and not (D15_PLAYBOOK_ON and led.awaits_first_reflection(f.rule))
        ]
    )
    if busy:
        print(f"left alone, GAGOS's unmerged work touches them: {len(busy)} file(s)")
    print(
        f"{root} @ {head[:12]}: {len(texts)} editable files, "
        f"{sum(every.values())} warnings; {len(work)} findings not yet attempted "
        f"for {', '.join(rules)}"
    )
    waiting = {rule: n for rule, n in every.items() if rule not in rules}
    if waiting:
        print(
            "not attempted (their fix can change behaviour or spans files): "
            + ", ".join(f"{rule} {n}" for rule, n in sorted(waiting.items(), key=str))
        )
    if args.dry_run:
        theirs = council_goals(led) | led.held_for_council()
        open_tasks = [t for t in led.tasks(status="open") if t["task_id"] not in theirs]
        for t in open_tasks[: args.budget]:
            print(f"  would take task {t['task_id']} in {t['rel']}")
        for f in work[: args.budget]:
            print(f"  would propose: {f.rule} in {f.rel} ({len(f.warnings)})")
        return 0
    # Measured here, on master and before any model: whether the cloud may be
    # asked this hour or not, the scoreboard has its hour.
    led.record_measures(
        _slot(),
        head,
        completion_measures(root, texts, every, rules, python_checked=python_checked),
    )
    allowed, why = cloud_coding_allowed()
    if not allowed:
        print(
            f"refused by GAGOS's egress law: the '{TASK}' task may not go to the "
            f"cloud ({why}). Run with AIOS_ROUTER_CLOUD_TASKS including {TASK}."
        )
        return 2
    # Each finding is made ready here, one at a time and without a model:
    # what cannot be sent is recorded and costs nothing of the batch. The
    # operator's tasks come first (2026-11-03), oldest first.
    jobs = task_jobs(led, root, head, busy, notes, facts, args.budget)
    # A file a task takes this batch is the task's: a lint fix on it would be a
    # second proposal on the same base, and one of the two would go stale
    # (both reviewers of the tasks build, 2026-11-03).
    tasked = {
        rel
        for job in jobs
        for rel in ([part[0] for part in job[8]] if job[8] else [job[0].rel])
    }
    for f in work:
        if len(jobs) >= args.budget:
            break
        if f.rel in tasked:
            continue
        text = base_of(f)
        known = notes if is_python(f.rel) else facts
        common = dict(base_text=text, base_commit=head, facts=known)
        # D15: the finding's arm is fixed by its path, rule and base; the ON
        # arm's writer is shown the rule's playbook, the OFF arm's is not.
        # Off since D15 ended (D15_PLAYBOOK_ON): no arm, nothing shown.
        arm = d15_arm(f.rel, f.rule, digest(text)) if D15_PLAYBOOK_ON else None
        active = led.playbook(f.rule)
        shown = active if arm == ARM_ON else []
        if len(text) > MAX_FILE_CHARS:
            led.record_proposal(
                f,
                **common,
                model=NO_MODEL,
                new_text=None,
                verdict=None,
                refusal=f"file is {len(text)} characters; the bound for a "
                f"whole-file proposal is {MAX_FILE_CHARS}",
            )
            continue
        # What the scrubbers would redact stays here, behind placeholders: for
        # the operator's plans as his plans' route filters GAGOS's code
        # (identifiers shown), and for every other writer under the full
        # filter (job_for picks).
        refusals = [egress_redact(r) for r in led.refusal_reasons(f.rule)]

        def built(plan: bool) -> tuple[str, Any]:
            try:
                masked, mapping = mask_lines(
                    text, plan_mask_redact if plan else mask_redact
                )
            except MaskingFailed as exc:
                return "masking", str(exc)
            if f.rule == MISSING_TEST:
                system = TESTER_SYSTEM
                prompt = first_test_prompt(
                    f,
                    masked,
                    example=_example_test(texts, f.rel),
                    prior_refusals=refusals,
                    masked=bool(mapping),
                    facts=known,
                    playbook=shown,
                )
            else:
                system = proposer_system(f.rel)
                prompt = proposal_prompt(
                    f,
                    masked,
                    prior_refusals=refusals,
                    masked=bool(mapping),
                    facts=known,
                    playbook=shown,
                )
            altered = (plan_would_be_altered if plan else would_be_altered)(
                prompt, system
            )
            if altered:
                return "altered", altered
            return "job", (masked, mapping, prompt, system)

        for_plan, full = built(True), built(False)
        if for_plan[0] != "job" and full[0] != "job":
            if full[0] == "altered":
                common.update(
                    arm=arm,
                    playbook_seen=[e["entry_id"] for e in shown],
                    playbook_active=len(active),
                )
            led.record_proposal(
                f,
                **common,
                model=NO_MODEL,
                new_text=None,
                verdict=None,
                refusal=full[1],
            )
            print(f"  skipped {f.rel}: {full[1]}")
            continue
        common.update(
            arm=arm,
            playbook_seen=[e["entry_id"] for e in shown],
            playbook_active=len(active),
        )
        first, second = (for_plan, full) if for_plan[0] == "job" else (full, None)
        other = None
        if second is not None:
            other = (
                (f, text, *second[1], common, None, None)
                if second[0] == "job"
                else second[1]
            )
        jobs.append((f, text, *first[1], common, None, None, other))
    if args.model:
        roster, probe = (args.model,), None
    else:
        workforce = (*WORKFORCE, *bedrock_writers())
        if any(m in BEDROCK_WRITERS for m in workforce):
            from aios.core.bedrock import credentials_available

            # With no key, the Bedrock writers cannot be asked; the others can.
            if not credentials_available(args.region):
                print("  the Bedrock writers wait: no Bedrock key")
                workforce = tuple(m for m in workforce if m not in BEDROCK_WRITERS)
        # A writer whose last call its provider refused (AWS refused the
        # account on 2026-11-02; the operator's plan has usage limits) is given
        # one finding a batch, the longest refused first, until it answers: the
        # rest of the work goes to writers that answer.
        refused = led.refused_writers(workforce)
        # A writer at its plan's usage limit is not refused: each such writer
        # is tried on one finding a batch, so it rejoins when the limit lifts.
        resting = led.resting_writers(workforce)
        roster = tuple(m for m in workforce if m not in refused and m not in resting)
        probe = refused[0] if refused else None
        if refused:
            print(
                f"  their last call was refused: {', '.join(refused)}; "
                f"{probe} is tried on one finding"
            )
        if resting:
            print(
                f"  at a usage limit: {', '.join(resting)}; each is tried on one finding"
            )
    # Writers are compared within one rule, never across rules of different
    # difficulty (Codex's review of #580).
    by_rule: dict[str, list[int]] = {}
    for i, job in enumerate(jobs):
        by_rule.setdefault(job[0].rule, []).append(i)
    writers = [""] * len(jobs)
    for rule, idx in by_rule.items():
        for i, m in zip(idx, allocate(len(idx), led.model_outcomes(rule=rule), roster)):
            writers[i] = m
    if not args.model:
        tried = [probe] if probe else []
        tried += resting
        # A writer that may not answer never takes the last finding a writer
        # that answers could: found 2026-11-09, when one finding was left and
        # went to a refused Bedrock writer for seven runs in a row while the
        # plans' writers stood idle.
        spare = len(jobs) - 1 if roster else len(jobs)
        for k, writer in enumerate(tried[: max(0, spare)]):
            writers[len(jobs) - 1 - k] = writer
    elif probe and jobs:
        writers[-1] = probe
    # Not proposals: the findings no writer takes stay unattempted for a later
    # hour.
    capped = []
    for name, plan, cap in plan_shares():
        over = [i for i, m in enumerate(writers) if m in plan][cap:]
        for i in over:
            writers[i] = ""
        if over:
            print(
                f"  {len(over)} finding(s) wait for a later hour: the operator's "
                f"{name} plan takes {cap} a batch"
            )
        capped += over
    idle = writers.count("") - len(capped)
    if idle:
        print(f"  {idle} finding(s) wait for a later hour: no writer answers")
    jobs, writers = (
        [j for j, m in zip(jobs, writers) if m],
        [m for m in writers if m],
    )
    month, slot, lint = _month(), _slot(), threading.Lock()
    # Each job's files are claimed before any writer is asked, all of a job's
    # or none, durably and across processes: two batches running at once (an
    # hourly one and one started by hand) never write the same file
    # (Codex's design conditions, 2026-11-02; built 2026-11-10).
    holder = f"batch:{slot}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    claimed = [
        (job, model)
        for job, model in zip(jobs, writers)
        if led.claim_files(job_files(job), holder)
    ]
    if len(claimed) < len(jobs):
        print(
            f"  {len(jobs) - len(claimed)} finding(s) left alone: another batch "
            "has claimed their files"
        )
    jobs, writers = [j for j, _ in claimed], [m for _, m in claimed]
    completers = {m: governed_completer(m, args.region) for m in dict.fromkeys(writers)}

    def attempt(n: int, job: tuple, model: str) -> None:
        picked = job_for(job, model)
        if isinstance(picked, str):
            # Masked for the operator's plans only: what the full filter
            # would hide cannot be shown to this writer.
            led.record_proposal(
                job[0],
                **dict(job[6], model=model),
                new_text=None,
                verdict=None,
                refusal=picked,
            )
            print(f"  {job[0].rel} ({model}): refused: {picked}")
            return
        job = picked
        f, text, masked, mapping, prompt, system, common, task_id, parts = job
        common = dict(common, model=model)

        def took(pid: str) -> None:
            # A proposal with a model's answer takes the operator's task, passed
            # or refused by the checks; one for a failed call does not, so the
            # task is tried again next hour.
            if task_id:
                led.take_task(task_id, pid)

        chars_in = len(prompt) + len(system)
        # A call on the operator's plan costs nothing against the AWS ceiling;
        # it is still held and settled, so its request id is its own.
        on_aws = model not in PLAN_WRITERS
        hold = led.reserve_spend(
            month=month,
            model=model,
            purpose=f"propose {f.rule} in {f.rel}"
            + (f" and {len(parts) - 1} more" if parts else ""),
            usd=worst_case_usd(chars_in) if on_aws else 0.0,
            ceiling=MONTHLY_AWS_USD if on_aws else float("inf"),
        )
        if hold is None:
            # Not a proposal: the finding stays unattempted for a later month.
            print(
                f"  not asked: {f.rel} would pass this month's AWS ceiling "
                f"(${MONTHLY_AWS_USD:.0f}, the operator's)"
            )
            return
        started = time.monotonic()
        cloud_spend.forget_last_usage()
        try:
            raw = completers[model](prompt, system, f"gagos:{slot}:spend-{hold}")
        except (
            Exception
        ) as exc:  # the model or the gateway refused; recorded, never hidden
            led.settle_spend(
                hold,
                usd=estimate_usd(chars_in, 0) if on_aws else 0.0,
                chars_in=chars_in,
                chars_out=0,
            )
            pid = led.record_proposal(
                f,
                **common,
                new_text=None,
                verdict=None,
                refusal=f"model call failed: {type(exc).__name__}: {exc}"[:600],
            )
            print(f"  {pid} {f.rel} ({model}): model call failed: {exc}")
            return
        # What the provider reported the call used, where it reported it
        # (2026-11-10); the character estimate only where it did not.
        used = cloud_spend.last_usage()
        reported = used is not None and used.get("model") == model
        led.settle_spend(
            hold,
            usd=(
                (float(used["usd"]) if reported else estimate_usd(chars_in, len(raw)))
                if on_aws
                else 0.0
            ),
            chars_in=chars_in,
            chars_out=len(raw),
        )
        (record_task_files if parts else record_one_file)(
            led, root, lint, job, model=model, raw=raw, took=took, started=started
        )

    if jobs:
        print(
            f"  {len(jobs)} finding(s) to {len(set(writers))} writer(s): "
            + ", ".join(f"{m} {writers.count(m)}" for m in dict.fromkeys(writers))
        )
    # Each writer is a worker the Worker Foundry admits (the consistency plan's
    # "one engine for work", 2026-11-10): the operator's emergency stop at
    # admission, WRITERS_AT_ONCE at a time, its lifecycle on the cortex bus.
    try:
        outcomes = writers_foundry().run_batch(
            f"gagos-{slot}",
            [
                WriterLeg(
                    model,
                    tuple(job_files(job)),
                    functools.partial(attempt, n, job, model),
                )
                for n, (job, model) in enumerate(zip(jobs, writers), 1)
            ],
        )
    finally:
        led.release_claims(holder)
    stopped = [o for o in outcomes if isinstance(o, EmergencyStopError)]
    if stopped:
        print(
            f"  {len(stopped)} writer(s) not admitted: {stopped[0]}; their findings "
            "stay for a later hour"
        )
    failed = [o for o in outcomes if o is not None and o not in stopped]
    if failed:
        raise failed[0]
    return 0


def _example_test(texts: dict[str, str], test_rel: str) -> str | None:
    """The shortest existing test beside *test_rel*, for the writer to follow
    this codebase's conventions; only one with nothing to mask, so no other
    file's placeholders reach the answer."""
    folder = str(Path(test_rel).parent.as_posix())
    near = sorted(
        (len(text), rel)
        for rel, text in texts.items()
        if Path(rel).parent.as_posix() == folder
        and (".test." in Path(rel).name or ".spec." in Path(rel).name)
        and len(text) <= MAX_EXAMPLE_CHARS
    )
    for _size, rel in near:
        try:
            masked, mapping = mask_lines(texts[rel], mask_redact)
        except MaskingFailed:
            continue
        if not mapping:
            return masked
    return None


# --------------------------------------------------------------------- review


class ReviewUnavailable(RuntimeError):
    """The reviewer did not return a verdict; the proposal stays open."""


def _schema_file(tmp: str) -> Path:
    path = Path(tmp, "verdict.schema.json")
    path.write_text(json.dumps(REVIEW_SCHEMA), encoding="utf-8")
    return path


def codex_settings() -> dict[str, str]:
    """The operator's chosen Codex model and effort, read from his config, so a
    reviewer that ignores the rest of that config (its MCP servers) still runs
    on his model."""
    import tomllib

    path = Path.home() / ".codex" / "config.toml"
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {
        key: str(raw[key])
        for key in ("model", "model_reasoning_effort")
        if isinstance(raw.get(key), str)
    }


def run_codex(
    prompt: str, *, model: str | None, timeout_s: float
) -> tuple[str, str, str]:
    # The plan client's lookup: a .cmd shim is refused, since cmd.exe would
    # re-read its arguments (2026-11-04: this used shutil.which alone).
    codex = _codex_executable()
    if codex is None:
        raise ReviewUnavailable(
            "the Codex CLI is not installed (a .cmd shim is refused)"
        )
    settings = codex_settings()
    model = model or settings.get("model")
    with tempfile.TemporaryDirectory(prefix="gagos-review-") as tmp:
        out = Path(tmp, "verdict.json")
        argv = [
            codex,
            *CODEX_SEALED,
            "--output-schema",
            str(_schema_file(tmp)),
            "-o",
            str(out),
        ]
        if model:
            argv += ["-m", model]
        if settings.get("model_reasoning_effort"):
            argv += [
                "-c",
                f"model_reasoning_effort={settings['model_reasoning_effort']}",
            ]
        try:
            proc = subprocess.run(
                [*argv, "-"],
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=tmp,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise ReviewUnavailable(f"Codex timed out after {timeout_s}s") from exc
        log = (proc.stdout or "") + (proc.stderr or "")
        used = re.search(r"^model: (\S+)", log, re.MULTILINE)
        if (
            proc.returncode != 0
            or not out.is_file()
            or not out.read_text(encoding="utf-8").strip()
        ):
            errors = [
                line
                for line in log.splitlines()
                if "ERROR" in line and "rmcp::transport" not in line
            ]
            raise ReviewUnavailable(
                (errors[-1] if errors else f"Codex exited {proc.returncode}")[:400]
            )
        verdict, reason = parse_review(out.read_text(encoding="utf-8"))
        return (
            verdict,
            reason,
            used.group(1) if used else (model or "codex (configured)"),
        )


def claude_said(proc: subprocess.CompletedProcess) -> str:
    """What the Claude Code CLI said when it failed. It reports a usage limit
    in its JSON's ``result`` on stdout, not on stderr: 2026-11-24 to 11-28
    the reviewer logged "Claude Code exited 1:" with nothing after it, 69
    hours running, while the operator's plan was at its limit. Scrubbed whole,
    then shortened (a cut could split a secret), as the plan client does."""
    from aios.core.privacy_filter import scrub_exception

    try:
        data = json.loads(proc.stdout or "")
    except ValueError:
        data = {}
    result = data.get("result") if isinstance(data, dict) else None
    return scrub_exception(str(result or proc.stderr or ""))[-300:]


def _claude_failed(proc: subprocess.CompletedProcess) -> ReviewUnavailable:
    from aios.core.model_availability import is_usage_limit_error

    said = claude_said(proc)
    if is_usage_limit_error(said):
        return ReviewUnavailable(f"Claude Code is at a usage limit: {said}")
    return ReviewUnavailable(f"Claude Code exited {proc.returncode}: {said}")


def run_claude(
    prompt: str, *, model: str | None, timeout_s: float
) -> tuple[str, str, str]:
    claude = _claude_executable()
    if claude is None:
        raise ReviewUnavailable("the Claude Code CLI is not installed")
    argv = [claude, *CLAUDE_SEALED, "--json-schema", json.dumps(REVIEW_SCHEMA)]
    if model:
        argv += ["--model", model]
    with tempfile.TemporaryDirectory(prefix="gagos-review-") as tmp:
        try:
            proc = subprocess.run(
                argv,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=tmp,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise ReviewUnavailable(
                f"Claude Code timed out after {timeout_s}s"
            ) from exc
    # A failed process gives no verdict, whatever it printed (Codex's
    # post-merge review of #566); the proposal keeps waiting for Claude.
    if proc.returncode != 0:
        raise _claude_failed(proc)
    try:
        data = json.loads(proc.stdout or "")
    except ValueError as exc:
        raise _claude_failed(proc) from exc
    if data.get("is_error") or data.get("structured_output") is None:
        raise ReviewUnavailable(
            f"Claude Code returned no verdict: {str(data.get('result'))[:300]}"
        )
    verdict, reason = parse_review(data["structured_output"])
    used = ",".join(data.get("modelUsage") or {}) or model or "claude (configured)"
    return verdict, reason, used


REVIEWER_RUNNERS = {"codex": run_codex, "claude": run_claude}


def _mask_floor(mapping: dict[str, str], floor: int) -> int:
    """The prefix width the next file's mask starts at, after one that used
    *mapping*: each file of a task masks under a prefix of its own."""
    return next(iter(mapping))[:-4].count("Q") + 1 if mapping else floor


def _group_evidence(p: dict, facts: list) -> tuple[str, bool, bool]:
    """The review prompt of a task over several files: the task and every
    changed file's masked original and diff, each file under a mask of its own
    and masked like a single file's (what the writer added too). Returns
    ``(prompt, some span hidden, some added span hidden)``."""
    led = ledger()
    task = led.task(p["group_id"])
    if task is None:
        raise MaskingFailed(f"{UNSHOWABLE}: the task of this proposal is unknown")
    parts, floor, hidden, hid_added = [], 1, False, False
    for m in led.group_members(p["group_id"]):
        masked_base, mapping = mask_lines(
            m["base_text"], plan_mask_redact, min_width=floor
        )
        floor = _mask_floor(mapping, floor)
        masked_new = mask_aligned(m["new_text"], m["base_text"], masked_base, mapping)
        masked_new, added = mask_lines(masked_new, plan_mask_redact, min_width=floor)
        floor = _mask_floor(added, floor)
        diff = unified_diff(Path(m["rel"]).name, masked_base, masked_new)
        said = {
            OP_CREATE: "This change creates the file.\n",
            OP_DELETE: "This change deletes the file.\n",
        }.get(m.get("op"), "")
        parts.append((m["rel"], masked_base, said + diff))
        hidden, hid_added = hidden or bool(mapping), hid_added or bool(added)
    prompt = task_files_review_prompt(egress_redact(task["text"]), parts, facts=facts)
    return prompt, hidden, hid_added


def review_evidence(p: dict, finding: Finding) -> str:
    """The review prompt, under the same mask as the proposer's (Codex's review
    of #566: reviews sent the unmasked file and diff to two cloud models).
    Raises ``MaskingFailed`` when the change cannot be shown without exposing
    what may not leave the machine. A proposal of a task over several files is
    shown with the whole task: one review is of the group, never of a member."""
    facts = json.loads(p.get("facts") or "[]")
    if p.get("group_id"):
        # Every member's facts, in order, once each.
        for m in ledger().group_members(p["group_id"]):
            facts += [f for f in json.loads(m.get("facts") or "[]") if f not in facts]
        prompt, mapping, added = _group_evidence(p, facts)
        return _review_notes(prompt, p, mapping, added)
    # Both reviewers are the operator's plans (Claude Code, Codex): the
    # change is shown as his plans' route filters GAGOS's code.
    masked_base, mapping = mask_lines(p["base_text"], plan_mask_redact)
    if finding.rule == MISSING_TEST:
        # The module and the whole new test, under the module's mask.
        masked_new = mask_like(p["new_text"], mapping)
    else:
        # Kept lines exactly as in the masked original, so the diff shows
        # only what the proposal changed.
        masked_new = mask_aligned(p["new_text"], p["base_text"], masked_base, mapping)
    # What the writer added that the scrubbers would redact is hidden too, behind
    # placeholders of its own (2026-11-03: three new test files by Sonnet and
    # Haiku could not be shown, for a relative import, a regex the filter took
    # for a path, and a fixed test UUID, none of them in the module). Under a
    # prefix of their own: with the module's, the first added span took the
    # module's GAGOSMASKQ_0000, one placeholder for two values, and on
    # 2026-11-13 a correct first test (gd-f98e938baf) was rejected for
    # importing what the reviewer read as the name in the module's comment.
    masked_new, added = mask_lines(
        masked_new, plan_mask_redact, min_width=_mask_floor(mapping, 1)
    )
    if finding.rule == MISSING_TEST:
        prompt = first_test_review_prompt(finding, masked_base, masked_new, facts=facts)
    elif finding.rule == TASK_RULE:
        # The reviewer is shown the operator's task, scrubbed, in place of a
        # rule and its warnings.
        task = ledger().task_of_proposal(p["proposal_id"])
        if task is None:
            raise MaskingFailed(f"{UNSHOWABLE}: the task of this proposal is unknown")
        diff = unified_diff(Path(finding.rel).name, masked_base, masked_new)
        prompt = task_review_prompt(
            finding.rel, egress_redact(task["text"]), masked_base, diff, facts=facts
        )
    else:
        # The file's name, never its path: paths do not leave the machine.
        diff = unified_diff(Path(finding.rel).name, masked_base, masked_new)
        prompt = review_prompt(finding, masked_base, diff, facts=facts)
    return _review_notes(prompt, p, mapping, added)


def _review_notes(prompt: str, p: dict, mapping, added) -> str:
    """What every review prompt ends with: how the placeholders read, the
    sandbox's report, and the last check that nothing would be altered."""
    if mapping or added:
        prompt += (
            "\n\nSome spans are shown as placeholders (GAGOSMASK...): they hide "
            "paths or values that may not leave this machine. Judge the change "
            "around them; a placeholder is the same text before and after."
        )
    if added:
        prompt += (
            " A placeholder that appears only in the change hides something the "
            "writer added (a path, a long name, an id); judge the code around it."
        )
    if p.get("sandbox"):
        # GAGOS's own report of its tests, scrubbed like everything else that
        # leaves the machine (2026-11-03: the privacy filter took the test name
        # `test_get_executor_and_rollback_engine_return_real_instances` for
        # something sensitive, and two correct changes could not be shown).
        prompt += "\n\n" + egress_redact(
            SandboxVerdict.from_json(p["sandbox"]).for_reviewer()
        )
    if p.get("prescreen"):
        word = json.loads(p["prescreen"])
        prompt += "\n\n" + egress_redact(
            "The council's Critique queen, a deterministic check of whether the "
            "tests' pass was earned (advisory; it decides nothing), says "
            f"{word.get('verdict')}: {word.get('reason')}"
        )
    altered = plan_would_be_altered(prompt, "")
    if altered:
        raise MaskingFailed(f"{UNSHOWABLE}: {altered}")
    return prompt


def whole_tasks(led: DailyLedger, rows: list[dict]) -> list[list[dict]]:
    """*rows* as the units the work goes by: a proposal of a task over several
    files stands for its whole group (every member, in order), once; any other
    is a unit of its own. A group is tested and reviewed once, never by member."""
    units: list[list[dict]] = []
    seen: set[str] = set()
    for p in rows:
        gid = p.get("group_id")
        if not gid:
            units.append([p])
        elif gid not in seen:
            seen.add(gid)
            units.append(led.group_members(gid))
    return units


def awaits_tests(p: dict) -> bool:
    """A behaviour-changing fix whose tests have not yet run and passed, or a
    first test the sandbox has not yet run (it waits, see :func:`cmd_test`)."""
    if p["rule"] == MISSING_TEST:
        return not p.get("sandbox")
    if p["rule"] not in BEHAVIOUR_RULES:
        return False
    if not p.get("sandbox"):
        return True
    return SandboxVerdict.from_json(p["sandbox"]).outcome != PASSED


def cmd_review(args: argparse.Namespace) -> int:
    led = ledger()
    again = set(getattr(args, "again", None) or ())
    # A task over several files is reviewed again whole.
    every = {p["proposal_id"]: p for p in led.proposals()}
    for pid in sorted(again):
        gid = (every.get(pid) or {}).get("group_id")
        if gid:
            again |= {m["proposal_id"] for m in led.group_members(gid)}
    for pid in sorted(again):
        if led.reopen(pid):
            print(f"  {pid}: reopened; it was refused only for how it was shown")
    if again:
        # A verdict given on wrong evidence is given again, by a fresh session
        # on the evidence as it is shown now; the new verdict replaces it.
        pending = [
            p
            for p in led.proposals()
            if p["proposal_id"] in again
            and p["status"] in ("proposed", "accepted", "rejected")
        ]
    else:
        # A fix that can change behaviour is read only after its tests ran in
        # the sandbox and passed (2026-11-04).
        pending = [p for p in led.awaiting(args.reviewer) if not awaits_tests(p)]
    units = whole_tasks(led, pending)
    if not again:
        units = units[: args.limit]
    if not units:
        print(f"nothing awaits {args.reviewer}")
        return 0
    # Both reviewers are cloud models: GAGOS's egress law decides, as for the
    # proposer. Revoked, the reviews wait.
    allowed, why = cloud_coding_allowed()
    if not allowed:
        print(f"reviews wait: the '{TASK}' task may not go to the cloud ({why})")
        return 2
    unavailable = 0
    live = ("proposed", "accepted", "rejected")
    for unit in units:
        p = unit[0]
        ids = ", ".join(m["proposal_id"] for m in unit)
        files = ", ".join(m["rel"] for m in unit)
        gone = [m for m in unit if m["status"] not in live]
        if gone:
            # All or nothing: a group with a member out of the work is out.
            for m in unit:
                if m["status"] in live:
                    led.refuse(
                        m["proposal_id"],
                        f"{gone[0]['rel']} of the same task was refused; a task over "
                        "several files is all or nothing",
                    )
            print(f"  {ids}: refused with {gone[0]['rel']}, its task's other file")
            continue
        finding = Finding(
            rel=p["rel"],
            rule=p["rule"],
            warnings=tuple(tuple(w) for w in json.loads(p["warnings"])),
        )
        try:
            prompt = review_evidence(p, finding)
        except MaskingFailed as exc:
            for m in unit:
                led.refuse(m["proposal_id"], str(exc))
            print(f"  {ids}: refused: {exc}")
            continue
        try:
            verdict, reason, model = REVIEWER_RUNNERS[args.reviewer](
                prompt, model=args.model, timeout_s=args.timeout
            )
        except (ReviewUnavailable, ValueError) as exc:
            unavailable += 1
            note_plan_call(args.reviewer, exc)
            print(f"  {ids}: {args.reviewer} gave no verdict: {exc}")
            if "at a usage limit" in str(exc):
                # Every review after it would hit the same limit this hour.
                print(f"  the other reviews wait: {args.reviewer} is at a usage limit")
                break
            if needs_sign_in(exc):
                # Every review after it would fail the same way, until he signs in.
                print(
                    f"  the other reviews wait: {args.reviewer} must be signed in "
                    "again by the operator"
                )
                break
            continue
        note_plan_call(args.reviewer, None)
        # One verdict for the whole task, recorded on every file of it.
        for m in unit:
            status = led.record_review(
                m["proposal_id"],
                args.reviewer,
                model=model,
                verdict=verdict,
                reason=reason,
            )
        print(
            f"  {ids} {files}: {args.reviewer} ({model}) {verdict.upper()}: {reason} -> {status}"
        )
    return 1 if unavailable else 0


# --------------------------------------------------------------------- test


def cmd_test(args: argparse.Namespace) -> int:
    """Each proposal awaiting review has its tests run in the sandbox, judged
    against its base, before any reviewer reads it (the operator, 2026-11-03:
    "Yes honestly"). One at a time: each container takes two CPUs and 2 GiB. A
    task over several files is tested once, all its changes in place together,
    and the verdict is recorded on every file of it. Every change goes through
    :func:`run_change_tests`, which says why when it cannot run (the frontend
    has no sandbox yet)."""
    root = Path(args.project).resolve()
    led = ledger()
    again = set(getattr(args, "again", None) or ())
    pending = (
        [p for p in led.proposals(status="proposed") if p["proposal_id"] in again]
        if again
        else led.awaiting_tests()
    )
    if not pending:
        print("no proposal awaits its tests")
        return 0
    with BaseTrees(root) as trees:
        for unit in whole_tasks(led, pending):
            # Those still awaiting review: a member already out of the work
            # leaves the group's tests with nothing to judge.
            unit = [m for m in unit if m["status"] == "proposed"]
            if not unit:
                continue
            p = unit[0]
            verdict = run_change_tests(
                trees,
                base_commit=p["base_commit"],
                changes={m["rel"]: m["new_text"] for m in unit},
            )
            refusal = verdict.refusal
            if verdict.outcome == UNAVAILABLE and any(
                m["rule"] == MISSING_TEST for m in unit
            ):
                # A first test is nothing but tests: run nowhere, a reviewer
                # can only guess that it passes, and delivery runs no tests
                # (2026-12-07: gd-ab6c400fe7 reached review and #809 so, the
                # frontend image not yet built for the new lockfile; the
                # sandbox refused 4 first tests whose own tests failed in the 7
                # days before). It waits for a sandbox that runs, like a fix
                # that can change behaviour.
                print(
                    f"  {', '.join(m['proposal_id'] for m in unit)}: waits, "
                    f"its tests could not run: {verdict.summary}"
                )
                continue
            if (
                refusal is None
                and verdict.outcome != PASSED
                and any(m["rule"] in BEHAVIOUR_RULES for m in unit)
            ):
                # A fix that can change behaviour reaches review only with
                # tests that ran and passed (2026-11-04, GAGOS completing
                # itself). The sandbox not running is not its fault: it waits.
                if verdict.outcome == UNAVAILABLE:
                    print(
                        f"  {', '.join(m['proposal_id'] for m in unit)}: waits, "
                        f"its tests could not run: {verdict.summary}"
                    )
                    continue
                refusal = f"{UNTESTED_BEHAVIOUR}: {verdict.summary}"
            for m in unit:
                led.record_sandbox(m["proposal_id"], verdict.to_json(), refusal=refusal)
            print(
                f"  {', '.join(m['proposal_id'] for m in unit)} "
                f"{', '.join(m['rel'] for m in unit)}: tests "
                f"{verdict.outcome.upper()}: {verdict.summary} "
                f"({verdict.seconds:.0f}s)"
            )
            if refusal is None:
                word = council_prescreen(unit, verdict)
                for m in unit:
                    led.record_prescreen(m["proposal_id"], json.dumps(word))
                print(f"    the council's Critique queen (advisory): {word['verdict']}")
    return 0


def council_prescreen(unit: list[dict], verdict: SandboxVerdict) -> dict[str, str]:
    """The council's Critique queen on a proposal's tests, before any reviewer
    reads it (Codex's design conditions, 2026-11-02: a council pre-screen,
    advisory; built 2026-11-10). Deterministic, no model, nothing leaves the
    machine: was the pass earned -- did a test runner assert behaviour, and did
    what ran exercise the change? Its word is in the review vocabulary
    (aios/domain/reviews.py) and is shown to the reviewer and the operator; it
    decides nothing."""
    from aios.council.queens.critique import CritiqueQueen
    from aios.runtime.contracts import MissionContract, QueenVerdict

    rels = [m["rel"] for m in unit]
    ran = verdict.outcome == PASSED and bool(verdict.tests)
    testing = QueenVerdict(
        queen="testing",
        verdict="allow",
        risk="GREEN" if ran else "YELLOW",
        reason=verdict.summary,
        metadata={"verification_strength": "STRONG" if ran else "NONE"},
    )
    contract = MissionContract(
        mission_id=f"gagos-{unit[0]['proposal_id']}",
        goal="a proposal of GAGOS's workshop",
        worker_type="code",
        created_by="gagos",
        workspace_root=".",
        allowed_files=rels,
        # What ran, and why it was chosen: the sandbox runs the tests that
        # import the changed files (and a new test, itself).
        verification_commands=(
            [f"the tests that exercise {', '.join(rels)}: " + ", ".join(verdict.tests)]
            if ran
            else []
        ),
    )
    word, reason = queen_review(
        CritiqueQueen().review(contract=contract, testing_verdict=testing)
    )
    return {"queen": "critique", "verdict": word, "reason": reason}


# --------------------------------------------------------------------- deliver


#: GAGOS's own work is committed as GAGOS: it proposed it. Its reviewers are
#: named in the message, never as authors (operator, 2026-10-30: "GAGOS only
#: make its own PR for its own work, u and codex are reviewer and u r chief").
#: With its GitHub App stored, GAGOS commits and opens PRs as the App's bot.
GAGOS_IDENTITY = ("GAGOS", "gagos@localhost")
REVIEWER_LABELS = {"claude": "Claude Code, chief reviewer", "codex": "Codex"}
#: The chief first, wherever reviews are listed.
REVIEW_ORDER = ("claude", "codex")
#: The frontier models are credited by name for what they wrote and judged
#: (operator, 2026-10-30: "give frontier models their credit").
MODEL_NAMES = {
    "mistral.mistral-large-3-675b-instruct": "Mistral Large 3 (Mistral AI, on Amazon Bedrock)",
    "mistral.devstral-2-123b": "Devstral 2 (Mistral AI, on Amazon Bedrock)",
    "deepseek.v3.2": "DeepSeek V3.2 (DeepSeek, on Amazon Bedrock)",
    "qwen.qwen3-coder-next": "Qwen3 Coder Next (Qwen, on Amazon Bedrock)",
    "moonshotai.kimi-k2.5": "Kimi K2.5 (Moonshot AI, on Amazon Bedrock)",
    "us.anthropic.claude-sonnet-4-6": "Claude Sonnet 4.6 (Anthropic, on Amazon Bedrock)",
    "gpt-6.1-sol": "GPT-6.1 sol (OpenAI, via Codex)",
    "claude-opus-5-5": "Claude Opus 5.5 (Anthropic, via Claude Code)",
    "claude-sonnet-5-5": "Claude Sonnet 5.5 (Anthropic, via Claude Code)",
    "claude-haiku-5-5": "Claude Haiku 5.5 (Anthropic, via Claude Code)",
    "gpt-6.1-terra": "GPT-6.1 terra (OpenAI, via Codex)",
    "gpt-6-luna": "GPT-6 luna (OpenAI, via Codex)",
}


def model_name(model_id: str | None) -> str:
    return MODEL_NAMES.get(model_id or "", model_id or "unknown model")


def credit_email(model_id: str) -> str:
    """A credit address that is plainly not a person's or a company's inbox."""
    slug = re.sub(r"[^a-z0-9]+", "-", model_id.lower()).strip("-")
    return f"{slug}@models.invalid"


PR_FOOTER_NO_APP = (
    "Opened by GAGOS's delivery step. GAGOS has no GitHub identity of its own "
    "yet, so GitHub shows the operator's account as the opener; every commit "
    "here is authored by GAGOS. Every change here was accepted by its "
    "reviewer, Claude Code. The operator merges."
)
#: Accurate about merging (Codex's post-merge review of #566): GitHub would let
#: the App's token merge a PR whose checks pass; that GAGOS never merges is a
#: rule of its code, not a GitHub restriction.
PR_FOOTER_APP = (
    "Opened by GAGOS itself, through its own GitHub App. GAGOS pushes its "
    "branch and opens the PR; it has no code that merges, and only the "
    "operator merges (GitHub itself would allow the App to merge once the "
    "checks pass: that is a rule GAGOS keeps, not a lock). Every change here "
    "was accepted by its reviewer, Claude Code."
)
#: Kept for callers of the first version.
PR_FOOTER = PR_FOOTER_NO_APP


def commit_message(
    p: dict,
    reviews: dict,
    *,
    moot: str | None = None,
    task: dict | None = None,
    group: list[dict] | None = None,
) -> str:
    """GAGOS's commit for one delivered change: what it did, how it was
    checked, who reviewed it, and the frontier model credited as co-author.
    *moot*: the delivery check that fails on master without the change too.
    *task*: the operator's task, for a proposal made for one. *group*: every
    proposal of a task over several files, delivered as the one commit this
    message is, which names every file."""
    warnings = json.loads(p["warnings"])
    sandbox = SandboxVerdict.from_json(p["sandbox"]) if p.get("sandbox") else None
    tested = (
        [f"Before review, its tests ran in the sandbox: {sandbox.summary}."]
        if sandbox is not None and sandbox.outcome == PASSED
        else []
    )
    checked = (
        "it compiles, and the tests that import it pass."
        if is_python(p["rel"])
        else "it parses, has no ESLint error, and the tests that import it pass."
    )
    if group:
        kinds = {is_python(m["rel"]) for m in group}
        checked = (
            "they compile, and the tests that import them pass."
            if kinds == {True}
            else "they parse, have no ESLint error, and the tests that import "
            "them pass."
            if kinds == {False}
            else "the Python files compile, the frontend files parse and have no "
            "ESLint error, and the tests that import them pass."
        )
    if moot:
        it = "them" if group else "it"
        checked = (
            f"this check fails on master without {it} too ({moot}), so it says "
            f"nothing about {it}; CI judges it."
        )
    if p["rule"] == MISSING_TEST:
        head = [
            f"GAGOS: a first test for {subject_of(p['rel'])}",
            "",
            f"GAGOS found that this module had no test and wrote one (proposal "
            f"{p['proposal_id']}); {model_name(p['model'])} wrote it. Unattended "
            "checks passed: it parses, has no ESLint message, imports its module "
            "and reaches nothing outside itself. Checked on master: it parses, has "
            "no ESLint error, and it passes.",
        ]
    elif p["rule"] == TASK_RULE and group:
        n_files = f"{len(group)} file{'s' if len(group) > 1 else ''}"
        said = egress_redact((task or {}).get("text", "").strip())
        first = (said.splitlines() or [""])[0]
        title = first if len(first) <= 60 else first[:57].rstrip() + "..."
        head = [
            f"GAGOS: the operator's task in {n_files}: {title}",
            "",
            f"The operator wrote this task in plain words (task "
            f"{(task or {}).get('task_id', 'unknown')}): {first}",
            f"GAGOS proposed this change over {n_files} (proposals "
            f"{', '.join(m['proposal_id'] for m in group)}); "
            f"{model_name(p['model'])} wrote it. Unattended checks passed: each "
            "file parses and adds no lint message. Checked again on master, all "
            "together: " + checked,
            "",
            "Files:",
            *(f"  - {m['rel']}" for m in group),
        ]
    elif p["rule"] == TASK_RULE:
        # His words, scrubbed like everything else that leaves the machine.
        said = egress_redact((task or {}).get("text", "").strip())
        first = (said.splitlines() or [""])[0]
        title = first if len(first) <= 60 else first[:57].rstrip() + "..."
        head = [
            f"GAGOS: the operator's task in {p['rel']}: {title}",
            "",
            f"The operator wrote this task in plain words (task "
            f"{(task or {}).get('task_id', 'unknown')}): {first}",
            f"GAGOS proposed this change (proposal {p['proposal_id']}); "
            f"{model_name(p['model'])} wrote it. Unattended checks passed: it "
            "parses and adds no lint message. Checked again on master: " + checked,
        ]
    else:
        head = [
            f"GAGOS: fix {p['rule']} in {p['rel']}",
            "",
            f"GAGOS found {len(warnings)} {p['rule']} warning(s) in this file and "
            f"proposed this change (proposal {p['proposal_id']}); "
            f"{model_name(p['model'])} wrote it. Unattended checks passed: it "
            "parses, the warnings are gone, nothing new. Checked again on master: "
            + checked,
        ]
    return "\n".join(
        [
            *head,
            *([""] + tested if tested else []),
            "",
            "",
            *(
                f"{REVIEWER_LABELS[r]}, {model_name(reviews[r]['model'])}, accepted: "
                f"{reviews[r]['reason']}"
                for r in REVIEW_ORDER
                if r in reviews
            ),
            "",
            "Proposed-by: GAGOS",
            f"Co-authored-by: {model_name(p['model'])} <{credit_email(p['model'])}>",
            *(
                f"Reviewed-by: {REVIEWER_LABELS[r]}, {model_name(reviews[r]['model'])}"
                for r in REVIEW_ORDER
                if r in reviews
            ),
        ]
    )


def _owner_repo(root: Path) -> tuple[str, str]:
    url = _git(root, "remote", "get-url", "origin")
    path = url.split("github.com", 1)[1].lstrip(":/").removesuffix(".git")
    owner, repo = path.split("/")[:2]
    return owner, repo


class PublishFailed(RuntimeError):
    """The branch could not be pushed or its PR not opened; the work stays
    committed and the next day retries before anything new is proposed."""


def _github_app(root: Path):
    """``(token, (name, email), owner, repo)`` when GAGOS's App is stored and
    installed here; None when no App is stored: then GAGOS uses the
    operator's ``gh`` login (authorised before the App existed) and its PR
    says so. A stored App that cannot act, a partly stored one, or a store
    that cannot be read raises ``PublishFailed``: a broken identity never
    quietly becomes the operator's (Codex's reviews of #566 and #567)."""
    from aios.operations import github_app as gha
    from aios.operations.keystore import default_keystore

    try:
        store = default_keystore()
        creds = gha.stored_credentials(store)
        partly = creds is None and gha.stored_any(store)
    except Exception as exc:  # noqa: BLE001 - an unreadable store is not "no App"
        raise PublishFailed(
            f"GAGOS's key store cannot be read: {type(exc).__name__}: {exc}"[:300]
        ) from exc
    if partly:
        raise PublishFailed(
            "GAGOS's App is only partly stored (its id, slug and key must all be there)"
        )
    if creds is None:
        return None
    owner, repo = _owner_repo(root)
    try:
        token = gha.installation_token(creds, owner=owner, repo=repo)
        identity = gha.bot_identity(creds)
    except Exception as exc:  # noqa: BLE001 - any failure is a broken identity
        raise PublishFailed(
            f"GAGOS's App cannot act here: {type(exc).__name__}: {exc}"[:300]
        ) from exc
    return token, identity, owner, repo


def _branch_prs(root: Path, branch: str, app) -> list[dict]:
    """Every PR GitHub has for *branch*, in any state, each as ``{url, state,
    head}`` (state OPEN, CLOSED or MERGED; head the commit it holds)."""
    if app:
        import httpx

        token, _identity, owner, repo = app
        response = httpx.get(
            f"https://api.github.com/repos/{owner}/{repo}/pulls",
            params={"head": f"{owner}:{branch}", "state": "all"},
            headers={
                "Authorization": f"token {token}",
                "Accept": "application/vnd.github+json",
            },
            timeout=30,
        )
        if response.status_code >= 300:
            raise PublishFailed(f"cannot list PRs: {response.status_code}")
        return [
            {
                "url": str(pr["html_url"]),
                "state": "MERGED"
                if pr.get("merged_at")
                else str(pr.get("state", "")).upper(),
                "head": str(pr["head"]["sha"]),
            }
            for pr in response.json()
        ]
    proc = subprocess.run(
        [
            "gh",
            "pr",
            "list",
            "--head",
            branch,
            "--state",
            "all",
            "--json",
            "url,state,headRefOid",
        ],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise PublishFailed(f"cannot list PRs: {(proc.stderr or '').strip()[:200]}")
    try:
        found = json.loads(proc.stdout or "[]")
        return [
            {
                "url": str(pr["url"]),
                "state": str(pr["state"]),
                "head": str(pr["headRefOid"]),
            }
            for pr in found
        ]
    except (ValueError, KeyError, TypeError) as exc:
        raise PublishFailed(f"cannot read the PR list: {exc}") from exc


#: GitHub refuses a PR body over 65,536 characters (measured 2026-11-11: three
#: hours of accepted work could not be published); this leaves room.
PR_BODY_LIMIT = 60_000


def aliveness_lines() -> list[str]:
    """The aliveness pulse's report lines (aios.application.observability
    .aliveness), measured now on GAGOS's data; none, said, when it cannot be."""
    try:
        from aios.application.observability import aliveness

        return aliveness.report_lines(aliveness.pulse(Path(config.DATA_DIR)))
    except Exception as exc:  # the report goes out without it, saying why
        return [f"**Aliveness**: not measured ({type(exc).__name__}: {exc})"[:300], ""]


def pr_body(led: DailyLedger, ids: list[str], footer: str) -> str:
    """The PR's body: the day's whole report while it fits GitHub's limit;
    else this PR's own proposals in full and the day's others counted; cut at
    the limit, saying so, only if even that is too long."""
    day = _today()
    alive = aliveness_lines()
    body = report(
        led, day=day, in_pr=ids, footer=footer, scrub=egress_redact, aliveness=alive
    )
    if len(body) <= PR_BODY_LIMIT:
        return body
    body = report(
        led,
        day=day,
        in_pr=ids,
        footer=footer,
        scrub=egress_redact,
        only=ids,
        aliveness=alive,
    )
    if len(body) <= PR_BODY_LIMIT:
        return body
    cut = (
        "\n\n(cut here at GitHub's limit for a PR body; the full report is "
        f"`reports/{day}.md` in GAGOS's data on the operator's laptop)\n\n"
    )
    keep = PR_BODY_LIMIT - len(cut) - len(footer)
    return body[:keep] + cut + footer


def publish(
    led: DailyLedger,
    root: Path,
    branch: str,
    ids: list[str],
    app,
    *,
    pr_footer: str = "",
) -> str:
    """Push the exact commit that holds *ids* and open its PR, or find the PR
    that already holds that commit. Only then are they delivered (Codex's
    review of #566).

    Bound to the commit, not the branch (Codex's post-merge review of #566):
    a PR on the branch at another commit, such as an earlier delivery's that
    was merged or closed, never absorbs new work; the work stays committed
    and the day waits."""
    head = led.commit_of(ids[-1])
    if not head:
        raise PublishFailed(f"no commit is recorded for {ids[-1]}")
    prs = _branch_prs(root, branch, app)
    holding = [pr for pr in prs if pr["head"] == head]
    if holding:
        # Created before its response was lost (or merged since): found,
        # never opened twice.
        led.set_pr(ids, holding[0]["url"])
        return holding[0]["url"]
    if prs:
        raise PublishFailed(
            f"{branch} already has a PR at another commit ({prs[0]['url']}, "
            f"{prs[0]['state']}); {head[:12]} is not in it"
        )
    # The exact commit is pushed: a push that succeeds means GitHub's branch
    # now holds it, and a branch that moved elsewhere refuses (no force).
    refspec = f"{head}:refs/heads/{branch}"
    title = (
        f"GAGOS: daily improvements {_today()} "
        f"({len({led.commit_of(i) for i in ids})} change(s), "
        "each accepted by its reviewer)"
    )
    footer = pr_footer or (PR_FOOTER_APP if app else PR_FOOTER_NO_APP)
    body = pr_body(led, ids, footer)
    try:
        if app:
            from aios.operations import github_app as gha

            token, _identity, owner, repo = app
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "push",
                    "-q",
                    f"https://github.com/{owner}/{repo}.git",
                    refspec,
                ],
                env={**os.environ, **gha.git_auth_env(token)},
                check=True,
                capture_output=True,
                text=True,
            )
            url = gha.open_pull_request(
                token,
                owner=owner,
                repo=repo,
                head=branch,
                base="master",
                title=title,
                body=body,
            )
        else:
            _git(root, "push", "-q", "origin", refspec)
            with tempfile.NamedTemporaryFile(
                "w", suffix=".md", delete=False, encoding="utf-8"
            ) as fh:
                fh.write(body)
            try:
                url = (
                    subprocess.run(
                        [
                            "gh",
                            "pr",
                            "create",
                            "--base",
                            "master",
                            "--head",
                            branch,
                            "--title",
                            title,
                            "--body-file",
                            fh.name,
                        ],
                        cwd=str(root),
                        capture_output=True,
                        text=True,
                        check=True,
                        encoding="utf-8",
                    )
                    .stdout.strip()
                    .splitlines()[-1]
                )
            finally:
                os.unlink(fh.name)
    except (subprocess.CalledProcessError, OSError, RuntimeError) as exc:
        raise PublishFailed(f"{type(exc).__name__}: {exc}"[:300]) from exc
    led.set_pr(ids, url)
    return url


def delivery_branch(led: DailyLedger) -> str:
    """Today's branch, or a fresh one when a delivery already committed to it
    today: a branch whose PR may be merged or closed never takes later work
    (Codex's post-merge review of #566). Only one PR is open at a time; the
    day blocks while one is."""
    base = f"gagos/daily-{_today()}"
    used = led.delivery_branches()
    if base not in used:
        return base
    n = 2
    while f"{base}-{n}" in used:
        n += 1
    return f"{base}-{n}"


def publish_pending(led: DailyLedger, root: Path) -> str | None:
    """Publish what an earlier day committed but could not publish. Returns
    why the day must wait, or None when nothing is left unpublished."""
    pending = led.pending_publication()
    if not pending:
        return None
    try:
        app = _github_app(root)
    except PublishFailed as exc:
        return f"GAGOS's committed work is not published yet: {exc}"
    for branch, ids in pending.items():
        try:
            url = publish(led, root, branch, ids, app)
            print(f"published {branch}: {url}")
        except PublishFailed as exc:
            return f"GAGOS's committed work on {branch} is not published yet: {exc}"
    return None


def cmd_deliver(args: argparse.Namespace) -> int:
    """Apply what reviewers accepted to a daily branch, each change checked
    there and committed. A task over several files is one change: delivered only
    when every file of it is accepted, applied together, checked together, ONE
    commit naming every file; stale, or failed, together."""
    from aios.application.promotion.smoke import (
        SmokeStep,
        frontend_smoke,
        python_smoke,
    )

    root = Path(args.worktree).resolve()
    led = ledger()
    accepted = led.proposals(status="accepted")
    if not accepted:
        print("nothing accepted by its reviewer awaits delivery")
        return 0
    if _git(root, "status", "--porcelain"):
        print(f"refused: {root} has uncommitted changes")
        return 2
    try:
        app = _github_app(root) if args.open_pr else None
    except PublishFailed as exc:
        print(f"not delivered, still accepted: {exc}")
        return 1
    name, email = app[1] if app else GAGOS_IDENTITY
    branch = args.branch or delivery_branch(led)

    def check(rels: list[str]) -> str | None:
        """The delivery check of *rels* as they now stand, together: None when
        it passes. Python files compile and the tests that import them pass;
        frontend files parse, have no ESLint error and their tests pass."""
        reasons: list[str] = []
        python = [rel for rel in rels if is_python(rel)]
        if python:
            smoke = python_smoke(root, python, timeout_s=args.check_timeout)
            if not smoke.passed:
                reasons.append(smoke.reason)
        frontend = [root / rel for rel in rels if not is_python(rel)]
        if frontend:
            steps: list[SmokeStep] = []
            failure = frontend_smoke(
                root,
                frontend,
                deadline=time.monotonic() + args.check_timeout,
                steps=steps,
            )
            if failure is not None:
                reasons.append(failure + smoke_excerpt(steps))
        return "; ".join(reasons) if reasons else None

    manifest = root / PORT_MANIFEST

    def put_new(unit: list[dict]) -> list[str]:
        """Write the unit's new texts (creating a new file's folders, removing a
        deleted file), and the port's manifest with them when any is a file the
        port carries (2026-11-11, "GAGOS through the port"): the paths to
        commit, deletions included. The manifest is worked out before the
        files are written, so it can tell a new file from one already there."""
        ported = port_manifest_after(
            root,
            {
                p["rel"]: None if p.get("op") == OP_DELETE else p["new_text"]
                for p in unit
            },
        )
        for p in unit:
            path = root / p["rel"]
            if p.get("op") == OP_DELETE:
                path.unlink(missing_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(p["new_text"].encode("utf-8"))
        if ported is None:
            return [p["rel"] for p in unit]
        manifest.write_bytes(ported.encode("utf-8"))
        return [p["rel"] for p in unit] + [PORT_MANIFEST]

    # The changes to deliver: a proposal alone, or a task's every file together.
    units: list[list[dict]] = []
    seen: set[str] = set()
    for p in accepted:
        gid = p.get("group_id")
        if not gid:
            units.append([p])
        elif gid not in seen:
            seen.add(gid)
            members = led.group_members(gid)
            if all(m["status"] == "accepted" for m in members):
                units.append(members)
            else:
                print(
                    f"  {', '.join(m['proposal_id'] for m in members)}: waits, a "
                    "task over several files is delivered only when every file "
                    "of it is accepted"
                )

    _git(root, "fetch", "-q", "origin", "master")
    _git(root, "checkout", "-q", "-B", branch, "origin/master")
    committed: list[str] = []
    for unit in units:
        currents: dict[str, str | None] = {}
        fresh: dict[str, bool] = {}
        for p in unit:
            path = root / p["rel"]
            current = path.read_bytes().decode("utf-8") if path.is_file() else None
            currents[p["proposal_id"]] = current
            if p.get("op") == OP_CREATE:
                # A new file: still no file of its name.
                fresh[p["proposal_id"]] = current is None
            elif p["rule"] == MISSING_TEST:
                # A first test: still no file of its name, and its module as it was.
                module = root / subject_of(p["rel"])
                base = module.read_bytes().decode("utf-8") if module.is_file() else None
                ok = current is None and base is not None
                fresh[p["proposal_id"]] = ok and digest(base) == p["base_digest"]
            else:
                fresh[p["proposal_id"]] = (
                    current is not None and digest(current) == p["base_digest"]
                )
        if not all(fresh.values()):
            first_stale = next(p for p in unit if not fresh[p["proposal_id"]])
            for p in unit:
                led.record_delivery(p["proposal_id"], branch=branch, outcome="stale")
                if not fresh[p["proposal_id"]]:
                    print(
                        f"  {p['proposal_id']} {p['rel']}: STALE, the file changed "
                        "on master since the proposal"
                    )
                else:
                    print(
                        f"  {p['proposal_id']} {p['rel']}: STALE with "
                        f"{first_stale['rel']}, the files of one task go together"
                    )
            continue

        manifest_before = manifest.read_bytes() if manifest.is_file() else None
        staged = put_new(unit)
        # A deleted file has nothing left to check; what it breaks is checked
        # through the files that stay (and was by the sandbox's type check).
        present = [p["rel"] for p in unit if p.get("op") != OP_DELETE]
        failure = check(present) if present else None
        moot = None
        if failure is not None:
            for p in unit:
                path, current = root / p["rel"], currents[p["proposal_id"]]
                if current is None:
                    path.unlink()
                else:
                    path.write_bytes(current.encode("utf-8"))
            if manifest_before is not None:
                manifest.write_bytes(manifest_before)
            if all(c is not None for c in currents.values()):
                # The same check on master without it (2026-11-02: an accepted
                # change failed its delivery on a test that times out on this
                # laptop with or without it). Failing there too, it says
                # nothing about the change.
                if check(present) == failure:
                    moot = failure
            if moot is None:
                for p in unit:
                    led.record_delivery(
                        p["proposal_id"],
                        branch=branch,
                        outcome=f"failed checks: {failure}",
                    )
                    print(
                        f"  {p['proposal_id']} {p['rel']}: FAILED delivery checks: "
                        f"{failure}"
                    )
                continue
            staged = put_new(unit)
            for p in unit:
                print(
                    f"  {p['proposal_id']} {p['rel']}: the delivery check fails on "
                    f"master without it too ({failure}); not its doing, CI judges it"
                )
        _git(root, "add", "--", *staged)
        first = unit[0]
        _git(
            root,
            "-c",
            f"user.name={name}",
            "-c",
            f"user.email={email}",
            "commit",
            "-q",
            "-m",
            commit_message(
                first,
                led.reviews(first["proposal_id"]),
                moot=moot,
                task=led.task_of_proposal(first["proposal_id"]),
                group=unit if first.get("group_id") else None,
            ),
        )
        sha = _git(root, "rev-parse", "HEAD")
        for p in unit:
            led.record_delivery(
                p["proposal_id"], branch=branch, outcome="committed", commit_sha=sha
            )
            committed.append(p["proposal_id"])
            print(f"  {p['proposal_id']} {p['rel']}: COMMITTED {sha[:12]}")
    if not (committed and args.open_pr):
        return 0
    try:
        url = publish(led, root, branch, committed, app, pr_footer=args.pr_footer)
    except PublishFailed as exc:
        print(f"not published, kept committed for the next day: {exc}")
        return 1
    print(f"PR: {url}")
    return 0


# --------------------------------------------------------------------- report


def _fence(text: str, lang: str = "") -> str:
    return f"```{lang}\n{text.rstrip()}\n```"


def credits(led: DailyLedger, ids: list[str]) -> list[str]:
    """Who did the work in these proposals, by name: the frontier models that
    wrote and judged it, and GAGOS's clerk where it summarised."""
    writers: Counter = Counter()
    judges: dict[str, set] = {r: set() for r in REVIEW_ORDER}
    clerks: set = set()
    for pid in ids:
        [p] = [x for x in led.proposals() if x["proposal_id"] == pid]
        writers[model_name(p["model"])] += 1
        for r, review in led.reviews(pid).items():
            judges[r].add(model_name(review["model"]))
        job = led.clerk_job(pid)
        if job and job["status"] == "completed":
            clerks.add(job["model"])
    lines = ["**Credits**"]
    lines += [f"- written by {name} ({n} change(s))" for name, n in writers.items()]
    lines += [
        f"- reviewed by {REVIEWER_LABELS[r]}: {', '.join(sorted(judges[r]))}"
        for r in REVIEW_ORDER
        if judges[r]
    ]
    if clerks:
        lines.append(
            f"- disagreements summarised by GAGOS's clerk: {', '.join(sorted(clerks))}"
        )
    lines.append("- orchestrated, checked and delivered by GAGOS")
    return lines


#: Where a proposal can be lost, in the order the work meets them.
LOSSES = (
    "not sent (privacy filter or size)",
    "the model call failed",
    "the answer's form",
    "the static checks",
    "the sandbox tests",
    "the reviewer",
)


def lost_at(p: dict) -> str | None:
    """Where *p* was lost, one of :data:`LOSSES`, or None while it lives."""
    if p["status"] == "rejected":
        return "the reviewer"
    if p["status"] != "refused":
        return None
    why = p["refusal"] or ""
    if why.startswith((BROKE_PREFIX, NEW_TESTS_FAIL_PREFIX)):
        return "the sandbox tests"
    if why.startswith("model call failed"):
        return "the model call failed"
    if p["model"] == NO_MODEL or "cannot be shown to a reviewer" in why:
        return "not sent (privacy filter or size)"
    if any(
        k in why
        for k in ("fenced code block", "file is empty", "placeholder", "duplicates")
    ):
        return "the answer's form"
    return "the static checks"


def efficiency(every: list[dict], spent: float) -> list[str]:
    """What GAGOS's work costs per change that survives review, and where the
    rest is lost: the numbers its efficiency is judged by (the operator,
    2026-11-02: "cross-system efficiency"). Descriptive, from the ledger."""
    kept = [
        p
        for p in every
        if p["status"] in ("accepted", "committed", "delivered", "stale", "failed")
    ]
    lost = Counter(lost_at(p) for p in every)
    per = f"${spent / len(kept):.3f}" if kept else "none yet"
    return [
        "**Efficiency** (this month's estimated spend; every proposal in the ledger):",
        f"- accepted by review: {len(kept)} of {len(every)} proposals; "
        f"cost per accepted change: {per}",
        "- lost at: "
        + "; ".join(f"{where} {lost[where]}" for where in LOSSES)
        + f"; awaiting review {lost[None] - len(kept)}",
        "",
    ]


#: Goals the clerk takes in, at most, in one hour (each is three local jobs).
GOALS_PER_HOUR = 3


def goals_through_clerk() -> bool:
    """Whether open tasks go to the clerk first (the one-system plan, phase 1):
    on unless ``AIOS_GAGOS_GOALS_THROUGH_CLERK=0``."""
    return os.environ.get("AIOS_GAGOS_GOALS_THROUGH_CLERK", "1").strip() != "0"


def goals_hour(led: DailyLedger, root: Path, *, service=None) -> None:
    """The clerk's part of the hour: up to GOALS_PER_HOUR open tasks not yet
    briefed go through the clerk's context check, triage and briefing
    (aios.maintenance.goal_intake). Each job is recorded in the clerk's own
    provenance by its service; the outcome is recorded here. A clerk that
    cannot answer leaves the goal waiting, saying why."""
    if not goals_through_clerk():
        return
    todo = goal_intake.pending(led.tasks(status="open"), led.intakes())[:GOALS_PER_HOUR]
    if not todo:
        return
    if service is None:
        from aios.operations.clerk_admin import default_service

        service = default_service()
    for task in todo:
        try:
            outcome = goal_intake.intake(
                task, service, project_root=str(root), redact=goal_intake.clerk_redact
            )
        except Exception as exc:  # said, never hidden; the goal waits
            outcome = {
                "state": goal_intake.AWAITING_CLERK,
                "clerk": {},
                "reason": f"the clerk could not be asked: {type(exc).__name__}: {exc}"[
                    :400
                ],
                "mission_request": None,
            }
        led.record_intake(task["task_id"], outcome)
        print(
            f"  goal {task['task_id']}: {outcome['state']}"
            + (f" -- {outcome['reason']}" if outcome.get("reason") else "")
        )


#: Goals originated as council missions per hour: each convenes the council
#: (its King and Planner on the local model).
MISSIONS_PER_HOUR = 2
#: Origination outcomes that spent an envelope slot: never tried again.
SLOT_SPENT = ("awaiting_approval", "blocked", "failed")
#: What became of a mission GAGOS ran (move A3): its worker's change was
#: promoted, the run failed, or the envelope no longer approved it.
RUN_STATES = ("completed", "run_failed", "run_refused")
#: A run that judged nothing: its sandbox could not run (2026-11-15) or a model
#: it needed could not be reached (2026-11-24). The goal goes back to open,
#: once, for a later slot. Its slot stays spent: a consumed envelope slot is
#: never granted again.
RETURNED = "run_unavailable"


def council_goals(led: DailyLedger) -> set[str]:
    """The goals the council has: originated as missions (a slot spent) or run
    as one, or given back to wait for a later slot. The workshop's writers
    leave them to the mission's worker."""
    return {
        tid
        for tid, o in led.originations().items()
        if o.get("state") in (*SLOT_SPENT, *RUN_STATES, RETURNED)
    }


def missions_hour(
    led: DailyLedger, root: Path, *, envelope=None, originate=None
) -> None:
    """The council's part of the hour (move A2b, 2026-11-12): up to
    MISSIONS_PER_HOUR goals the clerk briefed are originated as council
    missions inside the operator's daily envelope
    (aios.operations.council_origination). Without a live envelope nothing is
    asked, and the hour says why. Nothing here approves or runs a mission."""
    if not goals_through_clerk():
        return
    give_back_stranded(led)
    from aios.operations import council_origination

    if envelope is None:
        envelope = _envelope_authority()
    intakes, done = led.intakes(), led.originations()
    # Only a goal still open: a taken one already has the workshop's writer's
    # proposal, delivered or refused (TASK_STATUSES has no "delivered"), and a
    # mission for it would spend a slot of the operator's envelope on finished
    # work. Found before the first envelope was signed (2026-11-13): every
    # briefed goal in his ledger was taken, PERF-04 and UX-05 delivered.
    todo = [
        t
        for t in led.tasks(status="open")
        if intakes.get(t["task_id"], {}).get("state") == goal_intake.BRIEFED
        and done.get(t["task_id"], {}).get("state") not in (*SLOT_SPENT, *RUN_STATES)
    ]
    # The goals queued for the council alone first, each group oldest first:
    # the writers would take any other goal, the council's would wait a day.
    theirs = led.held_for_council()
    todo = sorted(todo, key=lambda t: t["task_id"] not in theirs)[:MISSIONS_PER_HOUR]
    if not todo:
        return
    status = envelope.status()
    if not status.get("live"):
        print(f"  missions: none originated -- {status.get('reason')}")
        return
    if originate is None:
        # The council's deliberation builds its verification authority, which
        # signs with a key: loaded here, before any slot is taken (2026-11-13:
        # the first envelope's two slots were spent on deliberations that
        # failed at once for want of AIOS_VERIFICATION_AUTHORITY_KEY, loaded
        # only for the runs, one step later).
        missing = mission_keys_missing()
        if missing:
            print(
                "  missions: none originated -- the council signs its "
                "verification with keys not in the operator's keystore: "
                f"{', '.join(missing)}"
            )
            return
        workspace = council_origination.gagos_workspace(config.COUNCIL_WORKSPACE_ROOT)
        config.COUNCIL_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

        def originate(task, seen):
            return council_origination.originate_goal(
                task,
                seen,
                envelope=envelope,
                workspace_root=workspace,
                runtime_root=config.COUNCIL_RUNTIME_DIR,
                bus=cortex_bus(),
            )

    for task in todo:
        try:
            outcome = originate(task, intakes[task["task_id"]])
        except Exception as exc:  # said, never hidden; tried again next hour
            outcome = {
                "state": "refused",
                "reason": f"origination failed: {type(exc).__name__}: {exc}"[:400],
            }
        led.record_origination(task["task_id"], outcome)
        print(
            f"  mission for {task['task_id']}: {outcome['state']}"
            + (f" {outcome['mission_id']}" if outcome.get("mission_id") else "")
            + (f" -- {outcome['reason']}" if outcome.get("reason") else "")
        )
        for skill in outcome.get("skills") or []:
            print(
                f"    skills: guided by {skill['skill_id']}@{skill['version']}, "
                "which the clerk admitted"
            )
        for note in outcome.get("skill_notes") or []:
            print(f"    skills: {note}")


#: The writer of a GAGOS mission: the workshop's own, on the operator's plan.
MISSION_WRITER = CLAUDE_WRITERS[0]
#: How long the mission's reviewer may take, as the hour's reviews.
MISSION_REVIEW_TIMEOUT_S = 900
#: How long one colony leg (the decomposer, or one writer) may take before the
#: Foundry frees its slot: a writer's call on a long file, with room.
COLONY_LEG_TIMEOUT_S = 900


def colony_on() -> bool:
    """Whether a council goal over several files is worked by the ant colony
    (2026-11-14): on, unless ``AIOS_GAGOS_COLONY=0``."""
    return os.environ.get("AIOS_GAGOS_COLONY", "1").strip() != "0"


def _colony_admission(mission_id: str):
    """Each colony leg admitted as a worker of the mission by the swarm's
    Foundry: the emergency stop checked at admission, the scheduler's bound,
    and the leg's lifecycle on the cortex bus, as every swarm leg's."""
    from aios.api.deps import get_swarm_foundry

    foundry = get_swarm_foundry()
    return lambda caste, run: foundry.admit(
        mission_id, caste, run, timeout_seconds=COLONY_LEG_TIMEOUT_S
    )


#: The keys a mission's run signs with: its verification (organ 15) and its
#: promotion (organ 16). The daily backend loads the same two from the
#: operator's keystore (tools/daily_backend.py KEYS); the hour has no others.
MISSION_KEYS = ("AIOS_VERIFICATION_AUTHORITY_KEY", "AIOS_PROMOTION_AUTHORITY_KEY")
#: The key what the hour learns is signed with (Plan Phase 3b): a mission's
#: memory, its trajectory and the skill it drafts, and a skill's activation.
#: The memory authority reads it once, when the hour first builds it, and a
#: mission builds it: loaded only at the skills' part, it came too late
#: (2026-11-29: the first skill activated in the operator's skill envelope was
#: left inert, and no mission since 2026-11-14 left a signed row).
LEARNING_KEY = "AIOS_LEARNING_KEY_LIVE"


def _keys_missing(names: tuple[str, ...], store=None) -> list[str]:
    """Load into this process, and no further, the keys among *names* it lacks,
    from the operator's keystore (each by its name, nothing else read); return
    the names still missing. A value is never printed, logged or recorded."""
    lacking = [name for name in names if not os.environ.get(name)]
    if lacking:
        try:
            if store is None:
                from aios.operations.keystore import default_keystore

                store = default_keystore()
            for name in lacking:
                value = store.get(name)
                if value:
                    os.environ[name] = value
        except Exception:  # noqa: BLE001 - no keystore: said as missing below
            pass
    return [name for name in names if not os.environ.get(name)]


def mission_keys_missing(store=None) -> list[str]:
    """The mission keys still missing once loaded (:func:`_keys_missing`).
    The learning key is loaded with them, before a mission builds the memory
    authority, but not required: a mission without it runs, and what it
    learns is unsigned, as the skills' part says."""
    _keys_missing((LEARNING_KEY,), store)
    return _keys_missing(MISSION_KEYS, store)


#: The keys a skill's activation needs. The learning service is built with
#: organ 15's verification and organ 16's promotion authorities, which refuse
#: to exist without their keys -- the very keys a mission's run signs with
#: (2026-11-21: the first hour under the operator's envelope failed there, as
#: missions once did) -- and the activation is signed with
#: AIOS_LEARNING_KEY_LIVE (Plan Phase 4c-2); an unsigned skill is active and
#: inert. The daily backend loads all three from the same keystore
#: (tools/daily_backend.py KEYS); without any of them the hour activates none.
SKILL_KEYS = (LEARNING_KEY, *MISSION_KEYS)
#: Who originates an activation inside the skill envelope: never the operator
#: who signed it (INVARIANT III).
SKILL_ORIGINATOR = "GAGOS (its hour)"


def skill_keys_missing(store=None) -> list[str]:
    """The skill keys still missing once loaded (:func:`_keys_missing`)."""
    return _keys_missing(SKILL_KEYS, store)


def _skill_envelope_authority():
    """The skill envelope authority over the capabilities store, under the
    operator's emergency stop, beside the mission envelope's."""
    from aios.api.deps import get_emergency_stop
    from aios.application.capabilities.skill_envelope import SkillEnvelopeAuthority

    return SkillEnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


def _skill_attest():
    """The memory authority's signing of an activation, as the activation
    route signs it (``attest_activation``); None when it has none."""
    from aios.api.deps import get_memory_authority

    adapter = getattr(get_memory_authority(), "adapters", {}).get("skills")
    return getattr(adapter, "attest_activation", None)


def skills_hour(*, authority=None, service=None, attest=None, store=None) -> list[str]:
    """GAGOS activates its review-ready candidate skills inside the operator's
    standing skill envelope (2026-11-18, the operator: "only once, not again
    and again"). Without a live skill envelope, or without the keys an
    activation needs, nothing is activated and the hour says why. Each skill's own
    rules are the learning service's (only a review-ready candidate, never a
    suspended skill); the envelope's are its authority's. Returns the lines
    said."""
    from aios.application.learning.service import SkillActivationDenied
    from aios.application.memory.institutional_skills import is_review_ready

    said: list[str] = []

    def say(line: str) -> None:
        print(f"  skills: {line}")
        said.append(line)

    authority = authority or _skill_envelope_authority()
    status = authority.status()
    if not status.get("live"):
        say(f"none activated -- {status.get('reason')}")
        return said
    # Before the learning service is built: building it needs a key too.
    missing = skill_keys_missing(store)
    if missing:
        say(
            "none activated -- keys an activation needs are not in the "
            f"operator's keystore ({', '.join(missing)}); without them no skill "
            "is activated, and an unsigned skill is inert"
        )
        return said
    if service is None:
        from aios.api.deps import get_learning_service

        service = get_learning_service()
    ready = [
        r
        for r in service.skill_repository.list_skills()
        if r.state == "candidate" and is_review_ready(r)
    ]
    if not ready:
        say("no review-ready skill awaits activation")
        return said
    attest = attest if attest is not None else _skill_attest()
    if not callable(attest):
        say("none activated -- the memory authority cannot sign an activation")
        return said
    for record in ready:
        label = f"{record.skill_id}@{record.version}"
        try:
            skill, admission = service.activate_skill_within_envelope(
                record.skill_id,
                record.version,
                envelope=authority,
                originator=SKILL_ORIGINATOR,
            )
        except (SkillActivationDenied, KeyError) as exc:
            say(f"{label} not activated -- {exc}")
            if not authority.status().get("live") or "activations are used" in str(exc):
                break
            continue
        try:
            signed = bool(
                attest(skill.skill_id, skill.version, approver=admission.operator_id)
            )
        except Exception as exc:  # noqa: BLE001 - said; the skill stays active and inert
            signed = False
            say(f"{label} signing failed -- {type(exc).__name__}: {exc}"[:300])
        say(
            f"{label} activated -- {admission.reason()}; "
            + ("signed" if signed else "NOT signed, so inert until signed")
        )
    return said


class MissionWork:
    """What GAGOS's writer does as a council mission's worker (move A3,
    2026-11-13): the workshop's own steps, recorded in the workshop's ledger
    as for any task, so its report and delivery see them.

    * :meth:`write` makes the goal ready (:func:`build_task_job`), asks the
      writer, and reads and records its answer (:func:`record_task_files` /
      :func:`record_one_file`); a change its static checks refuse is no change;
    * :meth:`verify` runs the change's tests in the sandbox against the base,
      recorded on the proposals (:func:`run_change_tests`);
    * :meth:`review` is the chief reviewer judging the change against the
      operator's words, the same evidence and the same runner as the hour's
      reviews (:func:`review_evidence`, :func:`run_claude`).

    The worker writes into its stage; delivery is the workshop's, once the
    council promoted the change and the reviewer accepted it.

    A goal over several files is worked by the ant colony (2026-11-14, the
    operator: "writers can be within colony as it was meant";
    :func:`aios.agents.swarm.run_writer_colony`): a verified split is reused or
    the decomposer splits the goal over its files, and one writer per part
    writes side by side, each leg admitted by the swarm's Foundry. Every part
    is recorded in the task's one group, so the sandbox, the reviewer and the
    delivery see one change; any part refused refuses all of it.

    A goal a mission skill guides is offered first to the operator's local
    writer (2026-11-15, the operator: "best of both"; :meth:`_local_first`):
    its change must pass the static checks and the sandbox, or the goal goes
    to the frontier writer with the skill's procedure as its guidance."""

    def __init__(
        self,
        led: DailyLedger,
        root: Path,
        head: str,
        task: dict,
        *,
        region: str,
        model: str = MISSION_WRITER,
        complete=None,
        reviewer=None,
        admit=None,
        patterns=None,
        local_complete=None,
        agent=None,
    ) -> None:
        self.led, self.root, self.head, self.task = led, root, head, task
        self.model, self.region = model, region
        self.complete = complete
        self.local_complete = local_complete
        #: How an agent worker is asked (:func:`agent_completer`'s shape):
        #: ``agent(model, workdir=, mcp_config=)`` -> ``complete``.
        self.agent = agent
        #: Which writer's change the mission carries: the local writer's, when
        #: its first attempt passed.
        self.wrote_with = model
        #: The last change the sandbox verified, and its verdict: the local
        #: attempt's, verified once, not twice.
        self._verified: tuple[dict, SandboxVerdict] | None = None
        self.reviewer = reviewer or functools.partial(
            run_claude, model=None, timeout_s=MISSION_REVIEW_TIMEOUT_S
        )
        self.admit = admit
        self.patterns = patterns
        #: What the colony did, when the goal was worked by one.
        self.colony = None
        self.proposal_ids: list[str] = []
        #: The task's proposals from before this attempt: an earlier run of a
        #: goal given back, or a local attempt set aside (:meth:`_escalate`).
        #: Never this attempt's. 2026-12-06: every run of a goal shares the
        #: task's one group, and the second run of gt-49a17f859d (its sandbox
        #: built by then) failed on the first run's withdrawn parts, "the
        #: writer: the council's mission mission-162566209b7e: the sandbox:
        #: unavailable", its own three parts passed and never judged.
        self._earlier: set[str] = {
            r["proposal_id"] for r in led.group_members(task["task_id"])
        }
        #: The mission skills whose procedure the writers were given
        #: (2026-11-15): each learns how the mission went.
        self.guided: list[dict] = []

    def _rows(self) -> list[dict]:
        """Every proposal this attempt's writers recorded: each one's whole
        group, and an unreadable answer (recorded outside any group) too, so
        no part's refusal goes unseen. The group's proposals from before this
        attempt are not its own (:attr:`_earlier`)."""
        if not self.proposal_ids:
            return []
        by_id = {p["proposal_id"]: p for p in self.led.proposals()}
        rows: dict[str, dict] = {}
        for pid in list(self.proposal_ids):
            p = by_id[pid]
            gid = p.get("group_id")
            for r in self.led.group_members(gid) if gid else [p]:
                if r["proposal_id"] not in self._earlier:
                    rows.setdefault(r["proposal_id"], r)
        return list(rows.values())

    def _context(self, contract=None) -> dict:
        intakes = self.led.intakes() if goals_through_clerk() else {}
        direction = load_direction(_direction_path())
        notes = tuple(
            f"The operator's direction: {egress_redact(note)}"
            for note in direction.notes
        )
        # The mission skills the clerk admitted for this goal when it was
        # originated (2026-11-15): their procedures, as the writers' guidance.
        metadata = getattr(contract, "metadata", None) or {}
        self.guided = [g for g in metadata.get("skill_guidance") or [] if g.get("line")]
        notes += tuple(egress_redact(str(g["line"])) for g in self.guided)
        return dict(
            notes=notes, facts=project_facts(self.root) + notes, intakes=intakes
        )

    def _job(self, task: dict, context: dict, *, grouped: bool = False):
        from aios.runtime.gagos_writer import WriterRefused

        # Shown as the writer's own route shows GAGOS's code: the operator's
        # plans see identifiers (his decision of 2026-11-11, #651).
        kind, job = build_task_job(
            self.root,
            self.head,
            task,
            editable={},
            plan=self.model in PLAN_WRITERS,
            grouped=grouped,
            **context,
        )
        if kind != "job":
            raise WriterRefused(job)
        return job

    def _ask(self, contract, prompt: str, system: str, who: str) -> tuple[str, float]:
        """One model call of the mission, as the batch's are held and settled;
        on the operator's plan a call costs nothing against the AWS ceiling."""
        from aios.runtime.gagos_writer import WriterRefused

        complete = self.complete or governed_completer(self.model, self.region)
        on_aws = self.model not in PLAN_WRITERS
        chars_in = len(prompt) + len(system)
        hold = self.led.reserve_spend(
            month=_month(),
            model=self.model,
            purpose=f"mission {contract.mission_id} for task {self.task['task_id']}"
            f" ({who})",
            usd=worst_case_usd(chars_in) if on_aws else 0.0,
            ceiling=MONTHLY_AWS_USD if on_aws else float("inf"),
        )
        if hold is None:
            raise WriterRefused(f"{who} would pass this month's AWS ceiling")
        started = time.monotonic()
        raw = ""
        try:
            raw = complete(prompt, system, f"gagos:{contract.mission_id}:spend-{hold}")
        finally:
            self.led.settle_spend(
                hold,
                usd=estimate_usd(chars_in, len(raw)) if on_aws else 0.0,
                chars_in=chars_in,
                chars_out=len(raw),
            )
        return raw, started

    def _record(
        self, job, raw: str, started: float, lint: threading.Lock, *, model=None
    ) -> None:
        def took(pid: str) -> None:
            self.proposal_ids.append(pid)
            self.led.take_task(self.task["task_id"], pid)

        record = record_task_files if job[8] else record_one_file
        record(
            self.led,
            self.root,
            lint,
            job,
            model=model or self.model,
            raw=raw,
            took=took,
            started=started,
        )

    def _edits(self) -> dict[str, str]:
        from aios.runtime.gagos_writer import WriterRefused

        rows = self._rows()
        if not rows:
            raise WriterRefused("the writer's answer was not recorded")
        refused = [r for r in rows if r["status"] != "proposed"]
        if refused:
            raise WriterRefused(refused[0].get("refusal") or refused[0]["status"])
        return {r["rel"]: r["new_text"] for r in rows}

    def write(self, contract) -> dict[str, str]:
        context = self._context(contract)
        local = self._local_first(contract, context)
        if local is not None:
            return local
        if colony_on() and len(self.task["files"]) > 1:
            return self._colony_write(contract, context)
        if agent_workers_on():
            self._agent_part(contract, context, self.task["files"])
            return self._edits()
        job = self._job(self.task, context)
        raw, started = self._ask(contract, job[4], job[5], "the writer")
        self._record(job, raw, started, threading.Lock())
        return self._edits()

    def _local_first(self, contract, context: dict) -> dict[str, str] | None:
        """The local writer's attempt at a goal a mission skill guides (step 16
        of the README's flow, the operator's "best of both"): the same job the
        frontier writer gets, with the skill's procedure in it, on his own
        machine. Its change is kept only if the static checks and the sandbox
        pass it; otherwise its proposals are refused, said, and None hands the
        goal to the frontier writer (step 17, escalation). Not tried without a
        skill, with local-first off, or on files too big for the laptop."""
        model = local_writer()
        if not self.guided or not model:
            return None
        files = [str(f) for f in self.task["files"]]
        size = sum(
            (self.root / f).stat().st_size for f in files if (self.root / f).is_file()
        )
        if size > LOCAL_FIRST_MAX_CHARS:
            print(
                f"    local first: not tried -- the goal's files hold {size} "
                f"characters, more than the {LOCAL_FIRST_MAX_CHARS} a local writer "
                "rewrites"
            )
            return None
        try:
            job = self._job(self.task, context, grouped=len(files) > 1)
            complete = self.local_complete or local_completer(model)
            started = time.monotonic()
            raw = complete(job[4], job[5], f"gagos:{contract.mission_id}:local")
            self._record(job, raw, started, threading.Lock(), model=model)
            edits = self._edits()
        except Exception as exc:  # the frontier writer takes the goal; said
            return self._escalate(model, f"was refused: {type(exc).__name__}: {exc}")
        verdict = self.verify(edits)
        if verdict.outcome != PASSED:
            return self._escalate(
                model, f"failed the sandbox: {verdict.refusal or verdict.outcome}"
            )
        self.wrote_with = model
        print(f"    local first: {model} wrote it, guided; the sandbox passes")
        return edits

    def _escalate(self, model: str, why: str) -> None:
        """The local attempt is set aside: each of its proposals is refused, its
        own refusal (the static checks', the sandbox's) kept and the escalation
        added, and the goal goes to the frontier."""
        reason = f"the local writer {model} {why}"[:600]
        for r in self._rows():
            self.led.refuse(
                r["proposal_id"],
                f"{r.get('refusal') or reason}; the goal escalated to {self.model}",
            )
            self._earlier.add(r["proposal_id"])
        self.proposal_ids.clear()
        self._verified = None
        print(f"    local first: {reason[:300]}; escalated to {self.model}")
        return None

    def _colony_write(self, contract, context: dict) -> dict[str, str]:
        from aios.agents.swarm import COLONY_DECOMPOSER_SYSTEM, run_writer_colony
        from aios.agents.swarm_patterns import SwarmPatternMemory

        whole = self._job(self.task, context, grouped=True)
        lint = threading.Lock()

        def decompose() -> str:
            # The goal and every file, masked as the writers see them.
            return self._ask(
                contract, whole[4], COLONY_DECOMPOSER_SYSTEM, "the colony's decomposer"
            )[0]

        def write_part(part) -> None:
            if agent_workers_on():
                # The part's agent: its files, and the decomposer's words for
                # its share of the goal (2026-11-15).
                one = list(part.files) == list(self.task["files"])
                self._agent_part(
                    contract, context, part.files, "" if one else part.work
                )
                return
            if list(part.files) == list(self.task["files"]):
                task = self.task  # one part over every file: the goal as it is
            else:
                task = dict(
                    self.task,
                    rel=part.files[0],
                    also=list(part.files[1:]),
                    files=list(part.files),
                    text=f"{self.task['text']}\n\nYour part of this goal, the only "
                    "one you do; the colony's other writers do the rest, in their "
                    f"own files: {part.work}",
                )
            job = self._job(task, context, grouped=True)
            raw, started = self._ask(
                contract, job[4], job[5], f"a colony writer on {', '.join(part.files)}"
            )
            self._record(job, raw, started, lint)

        self.patterns = self.patterns or SwarmPatternMemory()
        self.colony = run_writer_colony(
            str(self.task["text"]),
            list(self.task["files"]),
            decompose=decompose,
            write_part=write_part,
            admit=self.admit or _colony_admission(contract.mission_id),
            pattern_memory=self.patterns,
            concurrency=writers_at_once(),
        )
        return self._edits()

    def _agent_refusal(self, files: Sequence[str]) -> str | None:
        """Why an agent may not change *files*, or None: each must be a file
        GAGOS may edit, or one a task may create (:func:`creatable`). An agent
        edits in place, so the one-shot writers' size bounds do not apply."""
        allowed: dict[bool, set[str]] = {}
        for rel in files:
            python = is_python(rel)
            if python not in allowed:
                allowed[python] = set(
                    editable_python_files(self.root)
                    if python
                    else editable_frontend_files(self.root)
                )
            if rel not in allowed[python] and not creatable(
                self.root, rel, allowed[python]
            ):
                return (
                    f"{rel} is not a file GAGOS may edit: it is frozen core or an "
                    "organ's entrypoint, or it does not exist here and its folder "
                    "holds no file of its kind GAGOS may edit"
                )
        return None

    def _agent_part(
        self, contract, context: dict, files: Sequence[str], part: str = ""
    ) -> None:
        """One agent worker over *files*: the whole goal, or a colony's *part*
        (2026-11-15, #624's crew through the mission path). It works in a masked
        copy of the base with file tools and GAGOS's ``run_tests``, its session
        one governed call through the gateway; what it changed is read back,
        restored, held to *files* (no deletion, no stray file) and recorded
        through the same static checks as any task's change. The sandbox, the
        review and the council's promotion then judge it as they judge any
        writer's."""
        from aios.maintenance import crew_workspace as cw
        from aios.runtime.gagos_writer import WriterRefused
        from tools.gagos_crew_mcp import save_state

        files = [str(f) for f in files]
        why = self._agent_refusal(files)
        if why:
            raise WriterRefused(why)
        tid = self.task["task_id"]
        holder = Path(tempfile.mkdtemp(prefix="gagos-agent-"))
        try:
            ws = cw.build(
                self.root,
                self.head,
                agent_scopes(files),
                plan_mask_redact,
                holder / "c",
            )
            unshown = [rel for rel in files if rel in ws.left_out]
            if unshown:
                raise WriterRefused(
                    f"the agent's copy cannot hold {unshown[0]}: "
                    f"{ws.left_out[unshown[0]]}"
                )
            state = holder / "state.json"
            save_state(ws, state)
            config = agent_mcp_config(self.root, state, holder / "mcp.json")
            complete = (self.agent or agent_completer)(
                self.model, workdir=ws.root, mcp_config=config
            )
            prompt = agent_prompt(
                egress_redact(self.task["text"]),
                files,
                part=egress_redact(part) if part else "",
                briefing=egress_redact(
                    goal_intake.writer_briefing(context["intakes"].get(tid))
                ),
                facts=context["facts"],
            )
            started = time.monotonic()
            said = complete(
                prompt, AGENT_RULES, f"gagos:{contract.mission_id}:agent:{files[0]}"
            )
            try:
                changed = cw.restore(ws, cw.changes(ws))
                problem = None
            except ProposalRefused as exc:
                changed, problem = {}, str(exc)
        finally:
            shutil.rmtree(holder, ignore_errors=True)
        # An agent's file tools may write the platform's line endings: each
        # file keeps its base's (a new one LF), as a one-shot writer's answer
        # does, and a file that changed only in its endings did not change.
        for rel, text in list(changed.items()):
            if text is None:
                continue
            path = self.root / rel
            base = path.read_bytes().decode("utf-8") if path.is_file() else None
            text = text.replace("\r\n", "\n")
            if base is not None and "\r\n" in base:
                text = text.replace("\n", "\r\n")
            if text == base:
                del changed[rel]
            else:
                changed[rel] = text
        stray = sorted(rel for rel in changed if rel not in files)
        gone = sorted(rel for rel, text in changed.items() if text is None)
        if problem is None and stray:
            problem = f"the agent changed {stray[0]}, a file outside its own"
        elif problem is None and gone:
            problem = f"the agent deleted {gone[0]}; a mission worker may not, yet"
        elif problem is None and not changed:
            problem = "the agent changed nothing"
        took = time.monotonic() - started
        if problem is not None:
            first = self.root / files[0]
            pid = self.led.record_proposal(
                Finding(files[0], TASK_RULE, ()),
                base_text=first.read_bytes().decode("utf-8") if first.is_file() else "",
                base_commit=self.head,
                model=self.model,
                new_text=None,
                verdict=None,
                refusal=problem,
                group_id=tid,
            )
            self.proposal_ids.append(pid)
            self.led.take_task(tid, pid)
            print(f"    {pid} agent {self.model} on {files[0]}: refused: {problem}")
            return
        ids = record_agent_change(
            self.led, self.root, self.head, tid, changed, model=self.model
        )
        self.proposal_ids.extend(ids)
        self.led.take_task(tid, ids[0])
        print(
            f"    {ids[0]} agent {self.model} on {', '.join(files)}: "
            f"{len(changed)} file(s) in {took:.0f}s; it said: "
            f"{egress_redact(str(said)).strip()[:200]}"
        )

    def verify(self, edits) -> SandboxVerdict:
        # The same change the sandbox already verified (the local attempt's)
        # keeps its verdict: the council asks once more, and gets it again.
        if self._verified is not None and self._verified[0] == dict(edits):
            return self._verified[1]
        with BaseTrees(self.root) as trees:
            verdict = run_change_tests(
                trees, base_commit=self.head, changes=dict(edits)
            )
        for r in self._rows():
            self.led.record_sandbox(
                r["proposal_id"], verdict.to_json(), refusal=verdict.refusal
            )
        self._verified = (dict(edits), verdict)
        return verdict

    def sandbox_could_not_run(self) -> bool:
        """The last change the sandbox was asked to verify was never judged:
        its tests could not run (2026-11-15: the frontend sandbox's /tmp
        filled). Not the writers' failure, the split's or a skill's."""
        return self._verified is not None and self._verified[1].outcome == UNAVAILABLE

    def review(self, edits, verdict) -> tuple[bool, str]:
        rows = self._rows()
        p = rows[0]
        finding = Finding(rel=p["rel"], rule=p["rule"], warnings=())
        try:
            prompt = review_evidence(p, finding)
        except MaskingFailed as exc:
            return False, str(exc)
        word, reason, used = self.reviewer(prompt)
        for r in rows:
            self.led.record_review(
                r["proposal_id"], "claude", model=used, verdict=word, reason=reason
            )
        return word == "accept", reason

    def accepted_change(self) -> str:
        """The mission's change as its reviewer was shown it, masked the same
        way: what the skill's drafter reads (2026-11-15)."""
        p = self._rows()[0]
        return review_evidence(p, Finding(rel=p["rel"], rule=p["rule"], warnings=()))

    def withdraw(self, reason: str) -> None:
        """The council did not promote the change: none of it is delivered."""
        for r in self._rows():
            if r["status"] in ("proposed", "accepted", "rejected"):
                self.led.refuse(r["proposal_id"], reason)


def model_unreachable(outcome: Mapping[str, Any]) -> bool:
    """The run failed because a model it needed could not be reached at all
    (an ``LLMError``): nothing was judged. 2026-11-24: the operator's Claude
    plan ran out of sessions mid-hour and both of the day's missions failed
    at the council's dissent call, before any writer wrote; the goals stayed
    with the council for good, never to be worked."""
    from aios.core.llm import LLMError

    return f"{LLMError.__name__}:" in str(outcome.get("reason") or "")


def give_back_stranded(led: DailyLedger) -> list[str]:
    """Each goal still open whose last run failed because a model it needed
    could not be reached, and never given back, is given back now, once
    (2026-11-29). A run's give-back is decided when the run ends, and the rule
    for an unreachable model came in on the afternoon of 2026-11-24. A run
    that ended that morning, when the operator's plan ran out of sessions,
    kept its goal with the council for good: gt-8639d9d8ce, GAGOS's own,
    briefed, open and never run again. A goal a writer took is left as it is:
    its work was refused, or a newer goal replaced it."""
    open_now = {t["task_id"] for t in led.tasks(status="open")}
    returned = led.returned_goals()
    stranded = [
        (tid, o)
        for tid, o in led.originations().items()
        if o.get("state") == "run_failed"
        and tid in open_now
        and tid not in returned
        and model_unreachable(o)
    ]
    for tid, o in stranded:
        led.record_origination(
            tid,
            {
                "state": RETURNED,
                "reason": o.get("reason"),
                "mission_id": o.get("mission_id"),
                "envelope_id": o.get("envelope_id"),
                "slot": o.get("slot"),
            },
        )
        print(
            f"  {tid} is open again for a later slot of the envelope: its mission "
            f"{o.get('mission_id')} failed when a model it needed could not be "
            "reached, before such a goal was given back (a goal is given back "
            "once; the slot stays spent)"
        )
    return [tid for tid, _ in stranded]


def runs_hour(
    led: DailyLedger, root: Path, *, region: str, envelope=None, run=None
) -> None:
    """The missions' part of the hour (move A3, 2026-11-13): up to
    MISSIONS_PER_HOUR goals the council deliberated and GAGOS originated are
    run, each approved by the slot it holds in the operator's envelope and
    executed by the council with GAGOS's writer as the worker
    (aios.operations.council_origination.run_gagos_mission). A change the
    council promoted and the reviewer accepted is delivered with the hour's
    work; anything else is withdrawn, and the hour says why."""
    if not goals_through_clerk():
        return
    waiting = [
        (tid, o)
        for tid, o in led.originations().items()
        if o.get("state") == "awaiting_approval" and o.get("mission_id")
    ][:MISSIONS_PER_HOUR]
    if not waiting:
        return
    allowed, why = cloud_coding_allowed()
    if not allowed:
        print(f"  missions wait: the '{TASK}' task may not go to the cloud ({why})")
        return
    head = _git(root, "rev-parse", "HEAD")
    if run is None:
        missing = mission_keys_missing()
        if missing:
            print(
                "  missions wait: a run signs its evidence and promotion with keys "
                f"not in the operator's keystore: {', '.join(missing)}"
            )
            return
        from aios.operations import council_origination

        if envelope is None:
            envelope = _envelope_authority()

        def run(task, mission_id, work):
            return council_origination.run_gagos_mission(
                mission_id,
                envelope=envelope,
                runtime_root=config.COUNCIL_RUNTIME_DIR,
                repo_root=root,
                base_commit=head,
                write=work.write,
                verify=work.verify,
                review=work.review,
                bus=cortex_bus(),
            )

    states = {
        "completed": "completed",
        "failed": "run_failed",
        "refused": "run_refused",
    }
    for tid, o in waiting:
        task = led.task(tid)
        work = MissionWork(led, root, head, task, region=region)
        try:
            outcome = run(task, o["mission_id"], work)
        except Exception as exc:  # said, never hidden; the goal stays with the council
            outcome = {
                "state": "failed",
                "reason": f"the run failed: {type(exc).__name__}: {exc}"[:400],
            }
        state = states.get(outcome.get("state"), "run_failed")
        # A run whose sandbox could not run judged nothing (2026-11-15: its
        # /tmp filled). The goal goes back to open for a later slot, once, and
        # neither the colony's trail nor a skill learns from it.
        # So does a run whose model could not be reached (2026-11-24).
        sandbox_down = work.sandbox_could_not_run()
        unjudged = state == "run_failed" and (
            sandbox_down or model_unreachable(outcome)
        )
        give_back = unjudged and tid not in led.returned_goals()
        if give_back:
            state = RETURNED
        if state != "completed":
            work.withdraw(
                f"the council's mission {o['mission_id']}: {outcome.get('reason')}"
            )
        colony_trail(
            led,
            tid,
            o["mission_id"],
            work,
            completed=state == "completed",
            judged=not unjudged,
        )
        led.record_origination(
            tid,
            {
                "state": state,
                "reason": outcome.get("reason") or None,
                "mission_id": o["mission_id"],
                "envelope_id": o.get("envelope_id"),
                "slot": o.get("slot"),
            },
        )
        print(
            f"  mission {o['mission_id']} for {tid}: {state}"
            + (f" -- {outcome['reason']}" if outcome.get("reason") else "")
        )
        why = (
            "its sandbox could not run"
            if sandbox_down
            else "a model it needed could not be reached"
        )
        # A goal no writer took (the run failed before any wrote) is open
        # already; it is given back all the same, for the council's next slot.
        if give_back and (
            led.return_task(tid, f"given back: mission {o['mission_id']}: {why}")
            or led.task(tid)["status"] == "open"
        ):
            print(
                f"    {tid} is open again for a later slot of the envelope: {why}, "
                "so the change was never judged (a goal is given back once; the "
                "slot stays spent)"
            )
        elif unjudged and not give_back:
            print(f"    {tid} is not given back again: it was given back once already")
        # A skill that guided the writers learns how it went, when they wrote
        # and the sandbox judged it.
        if not unjudged:
            skill_outcome(work, completed=state == "completed")
        if state == "completed":
            trajectory = mission_trajectory(work, o, head)
            mission_memory(o)
            mission_skill(work, o, trajectory, head)


def skill_outcome(work, *, completed: bool, record=None) -> None:
    """Each mission skill whose procedure guided the mission's writers
    (2026-11-15) learns how the mission went, through organ 43's lifecycle: a
    completed mission raises its confidence, a written change the sandbox, the
    reviewer or the council refused lowers it. A mission that ended before its
    writers wrote tells the skill nothing."""
    if not work.guided or not work.proposal_ids:
        return
    try:
        updated = (record or _record_skill_outcome)(work.guided, success=completed)
    except Exception as exc:  # said; the mission stands as it is
        print(
            f"    skills: the outcome was not recorded -- {type(exc).__name__}: {exc}"[
                :400
            ]
        )
        return
    for skill in updated:
        print(
            f"    skills: {skill.skill_id}@{skill.version} "
            f"{'helped' if completed else 'did not help'} "
            f"(confidence {skill.confidence:.2f}, {skill.state})"
        )


def _record_skill_outcome(*args, **kwargs):
    from aios.operations.mission_learning import record_skill_outcome

    return record_skill_outcome(*args, **kwargs)


def mission_skill(
    work, origination: dict, trajectory, head: str, *, draft=None
) -> None:
    """A captured trajectory becomes a candidate skill (step 14 of the README's
    flow, 2026-11-15; :func:`aios.operations.mission_learning
    .draft_mission_skill`): the mission's own writer drafts the kind of goal
    and how to do it, from the change as its reviewer saw it. A candidate
    only: activating it is the operator's act. A refusal is said and changes
    nothing."""
    if trajectory is None:
        return
    if getattr(work, "guided", None):
        # Its kind already has a skill, which this mission's outcome credited.
        names = ", ".join(f"{g['skill_id']}@{g['version']}" for g in work.guided)
        print(f"    learning: no new skill -- the mission was guided by {names}")
        return
    mission = SimpleNamespace(mission_id=origination["mission_id"])
    try:
        record = (draft or _draft_mission_skill)(
            trajectory.trajectory_id,
            runtime_root=config.COUNCIL_RUNTIME_DIR,
            draft=lambda prompt, system: work._ask(
                mission, prompt, system, "the skill's drafter"
            )[0],
            evidence=work.accepted_change(),
            drafted_by=work.model,
            validated_version=head,
        )
    except Exception as exc:  # said, never hidden; the mission stands as it is
        print(f"    learning: no candidate skill -- {type(exc).__name__}: {exc}"[:400])
        return
    print(
        f"    learning: candidate skill {record.skill_id}@{record.version} drafted "
        f"({record.provenance.get('kind', '')[:120]}); the operator's to activate: "
        f"tools/activate_skills.py --activate {record.skill_id}@{record.version}"
    )


def _draft_mission_skill(*args, **kwargs):
    from aios.operations.mission_learning import draft_mission_skill

    return draft_mission_skill(*args, **kwargs)


def mission_memory(origination: dict, *, remember=None) -> None:
    """A mission the council completed is remembered through the Memory
    Authority (organ 18, 2026-11-14;
    :func:`aios.operations.mission_learning.remember_mission`), so the
    council recalls it when a later goal touches the same files. A refusal is
    said and changes nothing: the memory is the mission's afterlife."""
    try:
        record = (remember or _remember_mission)(
            origination["mission_id"], runtime_root=config.COUNCIL_RUNTIME_DIR
        )
    except Exception as exc:  # said, never hidden; the mission stands as it is
        print(f"    memory: not remembered -- {type(exc).__name__}: {exc}"[:400])
        return
    print(f"    memory: mission remembered ({record.record_id})")


def _remember_mission(*args, **kwargs):
    from aios.operations.mission_learning import remember_mission

    return remember_mission(*args, **kwargs)


def mission_trajectory(work, origination: dict, head: str, *, capture=None):
    """A mission the council completed becomes the learning service's
    trajectory (2026-11-14; :mod:`aios.operations.mission_learning`): its
    writing, its sandbox and its review as the observations, its evidence
    from the organs' durable stores. A refusal is said and changes nothing:
    the learning is the mission's afterlife, never its outcome. Returns the
    trajectory's record, or None."""
    from aios.domain.learning.contracts import ToolObservation

    def digest(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    rows = work._rows()
    observations = [
        ToolObservation(
            observation_id=f"{r['proposal_id']}:written",
            tool="writer",
            result_digest=digest(r.get("new_text") or ""),
            status="completed" if r.get("new_text") else "failed",
        )
        for r in rows
    ]
    colony = getattr(work, "colony", None)
    if colony is not None and colony.scout != "single":
        observations.append(
            ToolObservation(
                observation_id=f"{origination['mission_id']}:split",
                tool="colony",
                result_digest=digest(json.dumps([p.subtask() for p in colony.parts])),
                status="completed",
            )
        )
    if rows and rows[0].get("sandbox"):
        observations.append(
            ToolObservation(
                observation_id=f"{rows[0]['proposal_id']}:sandbox",
                tool="sandbox",
                result_digest=digest(rows[0]["sandbox"]),
                status="completed"
                if SandboxVerdict.from_json(rows[0]["sandbox"]).outcome == PASSED
                else "failed",
            )
        )
    edits = {r["rel"]: r.get("new_text") or "" for r in rows}
    envelope = origination.get("envelope_id")
    # The writer whose change the mission carries: the local writer's, when
    # its first attempt passed (2026-11-15).
    wrote = getattr(work, "wrote_with", None) or work.model
    provider = (
        "plan"
        if wrote in PLAN_WRITERS
        else "ollama"
        if wrote != work.model
        else "bedrock"
    )
    try:
        record = (capture or _capture_trajectory)(
            origination["mission_id"],
            runtime_root=config.COUNCIL_RUNTIME_DIR,
            observations=observations,
            expert_provider=provider,
            expert_model=wrote,
            project_digest=head,
            context_digest=digest(
                json.dumps([str(work.task["text"]), list(work.task["files"])])
            ),
            proposal_digest=digest(json.dumps(edits, sort_keys=True)),
            human_intervention_ids=(f"envelope:{envelope}",) if envelope else (),
        )
    except Exception as exc:  # said, never hidden; the mission stands as it is
        print(f"    learning: no trajectory -- {type(exc).__name__}: {exc}"[:400])
        return None
    print(f"    learning: trajectory {record.trajectory_id} captured")
    return record


def _capture_trajectory(*args, **kwargs):
    from aios.operations.mission_learning import capture_mission_trajectory

    return capture_mission_trajectory(*args, **kwargs)


def colony_trail(
    led: DailyLedger,
    task_id: str,
    mission_id: str,
    work,
    *,
    completed: bool,
    judged: bool = True,
) -> None:
    """After the council decided a mission the colony worked: the run is
    recorded, and a split it found or reused lays its trail in the swarm's
    pattern memory, a success only when the change was verified in the sandbox,
    accepted by the reviewer and promoted (strong evidence), a failure
    otherwise. A goal worked as one part lays no trail: nothing was split. Nor
    does a run whose sandbox could not run (2026-11-15): it judged nothing, so
    it is recorded ``unjudged``."""
    colony = getattr(work, "colony", None)
    if colony is None:
        return
    led.record_colony(
        task_id,
        mission_id,
        scout=colony.scout,
        parts=[part.files for part in colony.parts],
        pattern_id=colony.pattern_id,
        outcome="completed" if completed else "failed" if judged else "unjudged",
    )
    print(
        f"    the colony for {task_id}: {len(colony.parts)} part(s), "
        + {"reused": "a verified split reused", "fresh": "split by the decomposer"}.get(
            colony.scout, "worked as one part"
        )
    )
    if colony.scout == "single" or work.patterns is None or not judged:
        return
    from aios.core.verification_strength import VerificationStrength

    try:
        work.patterns.record_attempt(
            str(work.task["text"]),
            [part.subtask() for part in colony.parts],
            success=completed,
            strength=VerificationStrength.STRONG,
        )
    except Exception as exc:  # the trail is memory, not the mission: said
        print(f"    the colony's trail was not laid: {type(exc).__name__}: {exc}"[:300])


def _envelope_authority():
    """Organ 9's envelope authority over the capabilities store, under the
    operator's emergency stop."""
    from aios.api.deps import get_emergency_stop
    from aios.application.capabilities.envelope import EnvelopeAuthority

    return EnvelopeAuthority(
        db_path=config.CAPABILITY_DB_PATH, emergency_stop=get_emergency_stop()
    )


def understanding_hour(root: Path, *, understand=None) -> Any:
    """GAGOS's understanding of itself through organ 28 (2026-11-15, the
    operator: "honestly understand itself first"): its own code, as this hour's
    checkout of master has it, scanned into its passport once per commit and
    read by the council when it plans a mission
    (aios.operations.self_understanding). Nothing leaves the laptop."""
    from aios.operations import self_understanding

    head = _git(root, "rev-parse", "HEAD")
    passport, scanned = (understand or self_understanding.understand_self)(root, head)
    stack = passport.architecture_summary.split(";")[0] if passport else "nothing"
    print(
        f"  understanding: GAGOS's own passport at {head[:12]}, "
        f"{'scanned' if scanned else 'as it was'}: {stack}"
    )
    return passport


def knowledge_hour(root: Path, *, ingestor=None) -> dict:
    """GAGOS's own documents kept in its knowledge base (move C, the operator's
    word of 2026-11-13: "GAGOS's own docs"): the README, AGENTS.md,
    HONEST_STATE.md and the architecture docs, as this hour's checkout of master
    has them, where the counter's corrective retrieval reads
    (aios.memory.self_knowledge). Unchanged documents cost a hash; the
    operator's own uploads are never touched; nothing leaves the laptop."""
    from aios.memory import self_knowledge

    if ingestor is None:
        from aios.memory.doc_ingest import DocumentIngestor

        ingestor = DocumentIngestor()
    out = self_knowledge.refresh(root, ingestor=ingestor)
    print(
        f"  knowledge: {len(out['kept']) + len(out['changed'])} of GAGOS's documents "
        f"in its knowledge base ({len(out['changed'])} changed, "
        f"{len(out['removed'])} removed)"
        + (f"; not read: {'; '.join(out['failed'])}" if out["failed"] else "")
    )
    return out


#: How far back GAGOS's self-model reads its own refusals.
SELF_MODEL_DAYS = 7
#: At most this many goals GAGOS takes on itself in one hour (step 2 starts small).
SELF_GOALS_PER_HOUR = 1


def self_goals_hour(
    led: DailyLedger,
    root: Path,
    *,
    envelope=None,
    busy: Sequence[str] | set[str] = (),
) -> list[str]:
    """The goals GAGOS takes on itself from its own gaps (2026-11-24, the
    operator's step 2): findings refused because their file is over the
    whole-file bound, still true on this hour's checkout, inside his live
    mission envelope's folders and kinds -- set as goals, which are applied as
    edits (aios.operations.self_goals). Without a live envelope it takes none
    and says so."""
    from aios.domain.capabilities.envelope import EnvelopeTerms, is_test_file
    from aios.operations import self_goals

    envelope = envelope or _envelope_authority()
    status = envelope.status()
    if not status.get("live"):
        print(
            "  self-goals: none -- no live mission envelope "
            f"({status.get('reason')}), so I take no goals on myself"
        )
        return []

    def digest_now(rel: str) -> str | None:
        try:
            return digest((root / rel).read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            return None

    found = self_goals.candidates(
        led.proposals(status="refused"),
        digest_now=digest_now,
        rules=[r for r in WORK_RULES if r != MISSING_TEST],
    )
    tasks = led.tasks()
    taken: list[str] = []
    skipped: list[str] = []
    for candidate in found:
        if len(taken) >= SELF_GOALS_PER_HOUR:
            break
        name = Path(candidate.rel).name
        if candidate.rel in set(busy):
            skipped.append(f"{name} (my unmerged work touches it)")
            continue
        if not self_goals.within(
            status,
            candidate.rel,
            terms_from=EnvelopeTerms.from_payload,
            is_test=is_test_file,
        ):
            skipped.append(f"{name} (outside the envelope)")
            continue
        if not self_goals.unclaimed(candidate, tasks):
            continue
        size = len((root / candidate.rel).read_bytes().decode("utf-8"))
        text = self_goals.goal_text(candidate, size=size, bound=MAX_FILE_CHARS)
        # The same oracle the goal's text passes on its way to every writer
        # (egress_redact, as the batch sends task["text"]): a narrower check
        # could pass a goal its writer then sees altered.
        if egress_redact(text) != text:
            skipped.append(f"{name} (its words would not reach a writer)")
            continue
        try:
            task_id = led.add_task(
                candidate.rel, text, said_by=f"{self_goals.SAID_BY}, {candidate.marker}"
            )
        except TaskRefused as exc:
            skipped.append(f"{name} ({exc})")
            continue
        taken.append(task_id)
        print(
            f"  self-goals: {task_id} on {name}: {len(candidate.findings)} finding(s) "
            "refused for size, taken on as a goal"
        )
    if not taken:
        print(
            f"  self-goals: none this hour ({len(found)} still-true size refusal(s)"
            + (f"; skipped: {'; '.join(skipped)}" if skipped else "")
            + ")"
        )
    return taken


def consistency_summary(root: Path) -> dict[str, Any] | None:
    """GAGOS's consistency audit of *root*, as ``scripts/consistency_audit.py``
    measures it -- the same module the operator runs by hand, loaded from the
    tree, never a second derivation -- or None when it cannot be run."""
    import importlib.util

    path = root / "scripts" / "consistency_audit.py"
    try:
        spec = importlib.util.spec_from_file_location("gagos_consistency_audit", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        # Its dataclasses resolve their module by name while the class is built.
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
            result = module.audit(module.load(), root)
        finally:
            sys.modules.pop(spec.name, None)
    except Exception:  # noqa: BLE001 - an audit that cannot run is a gap, said
        return None
    return {
        "rows": len(result.rows),
        "covered": len(result.covered),
        "open": [row.id for row in result.open],
        "errors": list(result.errors),
    }


def self_model_hour(
    led: DailyLedger,
    root: Path,
    *,
    now: datetime | None = None,
    readings=None,
    envelope=None,
    consistency: dict[str, Any] | None | bool = True,
) -> Any:
    """GAGOS's own honest list of what it is missing, and whose it is to fix
    (2026-11-24, the operator: "my jarvis which is GAGOS should understand
    itself honestly and then complete itself first"): read from its refusals,
    the files its writers never see, its hour's measures, the aliveness pulse
    and the organ ledger -- no new measurement (aios.operations.self_model)."""
    from aios.application.observability import aliveness
    from aios.operations import self_model

    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=SELF_MODEL_DAYS)).isoformat()
    if readings is None:
        readings = aliveness.pulse(Path(config.DATA_DIR), now=now)
    envelope = envelope or _envelope_authority()
    if consistency is True:
        consistency = consistency_summary(root)
    model = self_model.compose(
        self_model.friction_gaps(led.friction(since), days=SELF_MODEL_DAYS),
        self_model.withheld_gaps(led.writer_withholdings(since), days=SELF_MODEL_DAYS),
        self_model.measure_gaps(self_model.latest_measures(led)),
        self_model.dormant_gaps(
            readings,
            turn_events=aliveness.TURN,
            mission=aliveness.MISSION,
            mission_envelope_live=bool(envelope.status().get("live")),
        ),
        self_model.organ_gaps(
            self_model.organ_ledger(
                root / ".aios" / "state" / "ORGAN_GREEN_LEDGER.json"
            )
        ),
        self_model.consistency_gaps(consistency or None),
    )
    for line in self_model.report_lines(model):
        print(f"  {line}")
    return model


def governance_hour(
    led: DailyLedger, *, now: datetime | None = None, store=None
) -> list:
    """The friction GAGOS keeps meeting, proposed to organ 46 as governance
    lessons (the operator's word of 2026-11-15, "yes on organ46";
    :mod:`aios.operations.governance_lessons`): from the ledger's own refusals,
    with no model, each recurring friction once. A lesson is a proposal only:
    drafting an amendment from it, and ratifying one, are the operator's."""
    from aios.operations import governance_lessons as gl

    now = now or datetime.now(timezone.utc)
    rows = led.friction(since=(now - timedelta(days=gl.WINDOW_DAYS)).isoformat())
    outcomes = gl.propose_lessons(rows, now=now, store=store)
    if not outcomes:
        print("  governance: no friction recurred enough to propose a lesson")
    for found, outcome in outcomes:
        lesson = found.friction.lesson_id
        line = (
            f"lesson {lesson} proposed to organ 46"
            if outcome == "proposed"
            else f"{lesson}: {outcome}"
        )
        print(
            f"  governance: {line} ({found.friction.problem_class}, "
            f"{found.count} in {gl.WINDOW_DAYS} days)"
        )
    return outcomes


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
        decided = len(missions) - by["awaiting_approval"] - by[RETURNED]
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
    direction = load_direction(_direction_path())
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
            if D15_PLAYBOOK_ON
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
    month = _month()
    spent = led.month_spend(month)
    out += [
        f"**The workforce** (AWS {month}, from the tokens reported, priced high: "
        f"${sum(spent.values()):.2f} of the operator's ${MONTHLY_AWS_USD:.0f}):",
        *(
            f"- {model_name(m)}: {w} accepted of {d} decided; "
            + (
                "on the operator's plan"
                if m in PLAN_WRITERS
                else f"${spent.get(m, 0.0):.2f} this month"
            )
            for m, (w, d) in sorted(led.model_outcomes().items())
        ),
        "",
        *efficiency(every, sum(spent.values())),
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
            f"proposal `{p['proposal_id']}`, written by {model_name(p['model'])}, "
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
        for r in REVIEW_ORDER:
            if r in reviews:
                rv = reviews[r]
                out.append(
                    f"- {REVIEWER_LABELS[r]} ({model_name(rv['model'])}): "
                    f"**{rv['verdict']}**: {s(rv['reason'])}"
                )
            elif r in REQUIRED_REVIEWERS and p["status"] in ("proposed", "rejected"):
                out.append(f"- {REVIEWER_LABELS[r]}: not yet reviewed")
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
                _fence(p["diff"], "diff"),
                "",
                "</details>",
            ]
        out.append("")
    if in_pr:
        out += [*credits(led, in_pr), ""]
    if footer:
        out += ["", footer]
    return "\n".join(out)


def cmd_report(args: argparse.Namespace) -> int:
    text = report(ledger(), day=args.day, aliveness=aliveness_lines())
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
            side.append(egress_redact(" | ".join(said))[:600])
    return accepted, other


def reflect(led: DailyLedger, rule: str, complete) -> str:
    """One reflection on *rule* (D15): the reflector reads its playbook and the
    reasons behind recent outcomes, and the curator keeps what it may. Marked
    reflected only when it ran; a failed call changes nothing."""
    accepted, other = reflection_evidence(led.decided_for(rule))
    entries = led.playbook(rule)
    prompt = reflection_prompt(rule, entries, accepted, other)
    altered = would_be_altered(prompt, REFLECTOR_SYSTEM)
    if altered:
        led.mark_reflected(rule)
        return f"{rule}: not sent, {altered}"
    try:
        raw = complete(
            prompt,
            REFLECTOR_SYSTEM,
            f"gagos:{_slot()}:reflect:{rule}:{uuid.uuid4().hex[:8]}",
        )
        adds, retires = parse_reflection(raw)
    except ReflectionRefused as exc:
        # Read nothing: tried again next batch, like a failed call (D16).
        return f"{rule}: {exc}, tried next batch"
    except Exception as exc:  # the call failed: tried again next batch
        return f"{rule}: the reflector's call failed, tried next batch: {exc}"[:300]
    # An entry the privacy filter would alter would keep its ON arm's writers
    # from being asked at all: it is not kept.
    keep = [(k, t) for k, t in adds if would_be_altered(t, "") is None]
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
    led = ledger()
    credited = led.settle_playbook_credit()
    if credited:
        print(f"  D15: {credited} proposal(s) credited to the entries they were shown")
    if not D15_PLAYBOOK_ON:
        print("  D15 ended at its stopping rule, not met: the playbook is off")
        return 0
    waiting = led.rules_awaiting_reflection()[
        : getattr(args, "limit", None) or REFLECTIONS_PER_BATCH
    ]
    if not waiting:
        print("  D15: no rule awaits a reflection")
        return 0
    allowed, why = cloud_coding_allowed()
    if not allowed:
        print(f"  D15: no reflection, the egress law refuses the cloud ({why})")
        return 0
    complete = governed_completer(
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
    led = ledger()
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
    print("\n".join(score_lines(ledger().measures())))
    return 0


# --------------------------------------------------------------------- the clerk

#: What the clerk returns for a disagreement, in the form the local workforce
#: service reads: field name -> type. The service takes this mapping's keys as
#: the exact set of fields, so a JSON-Schema object here ("type", "properties",
#: "required") made it reject the right answer as extra fields. That was
#: GAGOS's first day, 2026-11-02: "Extra fields rejected: ['crux', 'summary']".
CLERK_SCHEMA = {"summary": "str", "crux": "str"}


def clerk_summarise(p: dict, reviews: dict, *, service=None) -> dict:
    """GAGOS's clerk -- a local model, nothing leaves the machine -- summarises
    for the operator why the two reviewers disagreed. Advisory only: it decides
    nothing (a disagreement never ships). With no model the operator admitted,
    the clerk's service refuses, and that refusal is recorded as honestly."""
    from datetime import timedelta

    from aios.domain.local_workforce.contracts import LocalJobProfile, LocalJobRequest

    if service is None:
        from aios.operations.clerk_admin import default_service

        service = default_service()
    payload = "\n".join(
        [
            f"A proposed change to {p['rel']} (ESLint rule {p['rule']}).",
            "Two independent reviewers disagreed about it:",
            *(
                f"- {REVIEWER_LABELS[r]}: {reviews[r]['verdict']}: {reviews[r]['reason']}"
                for r in REVIEW_ORDER
            ),
            "",
            "The change:",
            p["diff"] or "",
            "",
            "In two sentences, summarise the disagreement for the operator, and "
            "name its crux: the one fact that would settle it.",
        ]
    )
    request = LocalJobRequest(
        job_id=f"gagos-daily-{p['proposal_id']}",
        job_profile=LocalJobProfile.SUMMARISE_DISAGREEMENT,
        input_schema_version="1.0",
        evidence_references=frozenset({p["proposal_id"]}),
        redacted_payload=payload,
        token_budget=400,
        deadline=datetime.now(timezone.utc) + timedelta(seconds=180),
        required_output_schema=CLERK_SCHEMA,
    )
    result = service.run_advisory_job(request)
    output = dict(result.structured_output or {})
    return {
        "status": result.status,
        "model": result.model_id,
        "summary": output.get("summary"),
        "crux": output.get("crux"),
        "reason": result.failure_reason,
    }


def cmd_clerk(args: argparse.Namespace) -> int:
    led = ledger()
    for p in led.disagreements_without_clerk():
        try:
            job = clerk_summarise(p, led.reviews(p["proposal_id"]))
        except Exception as exc:  # recorded, never hidden
            job = {
                "status": "failed",
                "model": None,
                "reason": f"{type(exc).__name__}: {exc}"[:300],
            }
        led.record_clerk(
            p["proposal_id"],
            model=job.get("model"),
            status=job["status"],
            summary=job.get("summary"),
            crux=job.get("crux"),
            reason=job.get("reason"),
        )
        print(
            f"  {p['proposal_id']}: clerk {job['status']}"
            + (f" ({job.get('reason')})" if job["status"] != "completed" else "")
        )
    return 0


# --------------------------------------------------------------------- the day

#: At most this many proposals in one hour's batch, rejections included. A
#: ceiling, not a delivery target (Codex, 2026-10-30). Until 2026-11-02 GAGOS
#: ran one batch of 2 a day: the hourly interval Codex and Claude Code agreed
#: was meant for their own review loop, not for GAGOS's work. The operator
#: corrected it: "GAGOS will work 24/7 continously". It now runs a batch every
#: hour; one review pass covers a batch. 10 until 2026-11-11, raised with the
#: Claude writers' share at the operator's word.
BATCH_PROPOSALS = 20

#: At most this many proposals each reviewer reviews in one run.
REVIEW_LIMIT = 20


def _slot() -> str:
    """This batch's slot: the UTC hour. One batch per slot."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")


def in_flight(led: DailyLedger, open_prs: list[str]) -> set[str]:
    """Files GAGOS's unmerged work touches: under review, accepted, committed
    but unpublished, or in a PR not yet merged or closed. A new proposal on
    one would go stale against GAGOS's own change, so a batch leaves them
    alone until that work merges or is turned down. Files another batch has
    claimed and not yet released are left alone too."""
    busy = {
        p["rel"]
        for p in led.proposals()
        if p["status"] in ("proposed", "accepted", "committed")
    }
    return busy | led.rels_in_prs(open_prs) | led.claimed_files()


def unsettled_prs(led, state=None) -> list[str]:
    """GAGOS's PRs not known to be merged or closed, whose files stay its own
    and whose being open holds delivery. A PR GitHub once called MERGED is
    remembered and never asked about again: merged is final, and asking about
    every PR ever opened, each hour, let one failed lookup (UNKNOWN, which
    fails closed) hold delivery for an hour on a PR merged long before
    (2026-11-18 #635, 2026-11-21 #675). CLOSED is asked each time, since a
    closed PR can be reopened; UNKNOWN still holds."""
    state = state or _pr_state
    merged = led.merged_prs()
    unsettled = []
    for url in led.pr_urls():
        if url in merged:
            continue
        answer = state(url)
        if answer == "MERGED":
            led.record_merged(url)
        elif answer != "CLOSED":
            unsettled.append(url)
    return unsettled


def _pr_state(url: str) -> str:
    """OPEN, MERGED or CLOSED; UNKNOWN when GitHub cannot be asked (which
    blocks the day: fail closed)."""
    try:
        return (
            subprocess.run(
                ["gh", "pr", "view", url, "--json", "state", "-q", ".state"],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            ).stdout.strip()
            or "UNKNOWN"
        )
    except Exception:
        return "UNKNOWN"


def cmd_daily(args: argparse.Namespace) -> int:
    """GAGOS's hour, run by its own scheduler around the clock, needing no one
    to start it: one batch, then the reviews, then delivery. An open GAGOS PR
    holds back only delivery; proposing and reviewing go on, on files no
    unmerged GAGOS work touches (the operator, 2026-11-02)."""
    root = Path(args.project).resolve()
    led = ledger()
    today = _today()
    slot = _slot()
    if withhold_bedrock_key():
        print(
            "  Bedrock is out of this hour: the key in GAGOS's keystore is not used "
            "(AIOS_GAGOS_BEDROCK_WRITERS=1 brings it back)"
        )
    offer_plan_to_council()
    # Work an earlier hour committed but could not publish comes first: it is
    # published (or its PR found) before anything new is delivered.
    held = publish_pending(led, root)
    # Asked whether publishing failed or not: the files of every PR not known
    # to be merged or closed stay GAGOS's, whatever else went wrong (Codex's
    # review of #580: a failed publication left an open PR's files unguarded).
    open_prs = unsettled_prs(led)
    if held is None and open_prs:
        held = f"GAGOS's previous PR is not merged or closed: {', '.join(open_prs)}"
    if held:
        print(f"{slot}: delivery waits -- {held}")
    if not led.reserve_day(slot):
        # The hour is claimed atomically before any proposal: two overlapping
        # runs can never both propose (Codex's review of #566).
        print(f"{slot}: this hour's batch already ran or is running")
    else:
        if _git(root, "status", "--porcelain"):
            led.record_day(slot, "blocked", f"{root} has uncommitted changes")
            print(f"refused: {root} has uncommitted changes")
            return 2
        _git(root, "fetch", "-q", "origin", "master")
        _git(root, "checkout", "-q", "--detach", "origin/master")
        # GAGOS's understanding of itself first (organ 28): the council reads
        # it when it plans this hour's missions.
        try:
            understanding_hour(root)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  understanding: no passport this hour: {type(exc).__name__}: {exc}"[
                    :400
                ]
            )
        # The goals GAGOS takes on itself from its own gaps (step 2), before the
        # clerk briefs this hour's goals, so they are briefed with the rest.
        try:
            self_goals_hour(led, root, busy=in_flight(led, open_prs))
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  self-goals: none this hour: {type(exc).__name__}: {exc}"[:400])
        # Goals first through the clerk (the one-system plan, phase 1).
        try:
            goals_hour(led, root)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  goals: the clerk's intake failed: {type(exc).__name__}: {exc}"[:400]
            )
        # Then briefed goals to the council, inside his envelope (move A2b).
        try:
            missions_hour(led, root)
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  missions: origination failed: {type(exc).__name__}: {exc}"[:400])
        # Then the missions the council deliberated run, inside his envelope
        # (move A3), before the batch: their goals are withheld from it.
        try:
            runs_hour(led, root, region=args.region)
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  missions: the runs failed: {type(exc).__name__}: {exc}"[:400])
        # Its review-ready skills, activated inside his standing skill envelope
        # (2026-11-18), never without one.
        try:
            skills_hour()
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  skills: none activated: {type(exc).__name__}: {exc}"[:400])
        # GAGOS's own documents, kept current in its knowledge base (move C).
        try:
            knowledge_hour(root)
        except Exception as exc:  # the hour's other work goes on; said
            print(f"  knowledge: the refresh failed: {type(exc).__name__}: {exc}"[:400])
        # The friction it keeps meeting, proposed to organ 46 as lessons.
        try:
            governance_hour(led)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  governance: no lessons this hour: {type(exc).__name__}: {exc}"[:400]
            )
        # What it is missing, in its own words, and whose it is to fix.
        try:
            self_model_hour(led, root)
        except Exception as exc:  # the hour's other work goes on; said
            print(
                f"  self-model: not read this hour: {type(exc).__name__}: {exc}"[:400]
            )
        rc = cmd_propose(
            argparse.Namespace(
                project=str(root),
                budget=BATCH_PROPOSALS,
                model=args.model,
                region=args.region,
                rules=None,
                dry_run=False,
                skip=in_flight(led, open_prs),
            )
        )
        # The claim stands whatever propose did: a failed batch is not a
        # reason to run a second one this hour.
        led.record_day(slot, "ran", None if rc == 0 else f"propose exited {rc}")
    # Before any reviewer reads a proposal, its tests run in the sandbox.
    cmd_test(argparse.Namespace(project=str(root), again=None))
    # Finishing earlier reviews is not a new batch.
    for reviewer in REQUIRED_REVIEWERS:
        cmd_review(
            argparse.Namespace(
                reviewer=reviewer, limit=REVIEW_LIMIT, model=None, timeout=900
            )
        )
    for pid in led.resettle():
        print(f"  {pid}: decided by the reviews already recorded")
    # D15: credit the decided proposals, then reflect on rules with new verdicts.
    cmd_reflect(argparse.Namespace(region=args.region, limit=None))
    cmd_clerk(argparse.Namespace())
    if not held:
        cmd_deliver(
            argparse.Namespace(
                worktree=str(root),
                branch=None,
                check_timeout=600,
                open_pr=True,
                pr_footer="",
            )
        )
    reports = config.DATA_DIR / "gagos_daily" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / f"{today}.md").write_text(report(led, day=today), encoding="utf-8")
    return 0


def cmd_lessons(args: argparse.Namespace) -> int:
    """The governance lessons GAGOS proposed to organ 46, for the operator to
    read: each friction's lesson as organ 46's store holds it, or that none
    was proposed. Read only; what to do with a lesson is his."""
    from aios.operations import governance_lessons as gl

    store = gl.lesson_store()
    for friction in gl.FRICTIONS:
        lesson = store.get_current_lesson(friction.lesson_id)
        if lesson is None:
            print(f"{friction.key}: not proposed")
            continue
        print(f"{lesson.lesson_id} ({lesson.status}, {lesson.problem_class})")
        print(f"  seen:     {lesson.observed_harm}")
        print(f"  rule now: {lesson.current_rule}")
        print(f"  proposed: {lesson.proposed_improvement}")
        print(
            f"  evidence: {len(lesson.evidence_refs)} ledger row(s), "
            f"confidence {lesson.confidence}"
        )
        if lesson.status == "proposed":
            print(
                "  yours:    draft an amendment from it (POST /api/v1/governance/"
                f"lessons/{lesson.lesson_id}/draft-amendment), or leave it"
            )
    return 0


def file_reach(text: str, *, redact=None, mask=None) -> str:
    """How a file reaches GAGOS's writers today, on the operator's plans'
    route the writers use: as it is, with placeholders where the scrubbers
    would hide a span (masked as delivery masks, by the alignment-aware
    oracle), or withheld when no masking can make it pass. Counts only; never
    what was matched. *redact* and *mask* stand in for the route in tests."""
    redact = redact or plan_egress_redact
    if redact(text) == text:
        return "sent as it is"
    try:
        masked, mapping = mask(text) if mask else mask_lines(text, plan_mask_redact)
    except Exception:  # noqa: BLE001 - any failure to mask withholds the file
        return "withheld: it cannot be masked"
    if redact(masked) != masked:
        return "withheld: still altered after masking"
    return f"sent with {len(mapping)} placeholder(s)"


def cmd_withheld(args: argparse.Namespace) -> int:
    """The files GAGOS's writers could not work on as written (organ 46's
    lesson "privacy-withheld-file", the operator's yes of 2026-11-16): each
    file a refusal withheld from a writer, or whose answer came back scrubbed,
    with what did it, how often and when last, and how it reaches the writers
    today. What was matched is never printed: he decides file by file whether
    it holds a real secret to move out of the code or a false match."""
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).isoformat()
    rows = ledger().writer_withholdings(since)
    if not rows:
        print(
            f"in the last {args.days} days no file was withheld from a writer, "
            "and no answer came back scrubbed"
        )
        return 0
    root = Path(args.project) if args.project else REPO
    print(f"in the last {args.days} days, {len(rows)} file(s) by what withheld them:")
    for row in rows:
        path = root / row["rel"]
        try:
            today = file_reach(path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            today = "not readable here"
        print(
            f"- {row['rel']}: {row['kind']}, {row['times']} time(s), "
            f"last {row['last_at'][:16]}; today: {today}"
        )
    return 0


# --------------------------------------------------------------------- tasks


def cmd_task(args: argparse.Namespace) -> int:
    """The operator's tasks (2026-11-03): add one, list them, cancel an open one."""
    led = ledger()
    if args.task_command == "add":
        try:
            tid = led.add_task(
                args.file,
                args.text,
                said_by="the operator (command line)",
                also=getattr(args, "also", None) or (),
                council=bool(getattr(args, "council", False)),
            )
        except TaskRefused as exc:
            print(f"refused: {exc}")
            return 2
        print(tid)
        return 0
    if args.task_command == "cancel":
        if led.cancel_task(args.task_id):
            print(f"{args.task_id}: cancelled")
            return 0
        task = led.task(args.task_id)
        print(
            f"{args.task_id}: not cancelled, "
            + (f"it is {task['status']}, not open" if task else "no such task")
        )
        return 2
    for t in led.task_progress():
        p = t["proposal"]
        state = t["status"]
        if p and len(t["proposals"]) > 1:
            state += " -> proposals " + ", ".join(
                f"{m['proposal_id']} {m['status']}" for m in t["proposals"]
            )
            if p["pr_url"]:
                state += f" {p['pr_url']}"
        elif p:
            state += f" -> proposal {p['proposal_id']} {p['status']}"
            if p["pr_url"]:
                state += f" {p['pr_url']}"
        elif t["status"] == "refused" and t["reason"]:
            state += f" ({t['reason']})"
        first = (t["text"].splitlines() or [""])[0]
        print(f"{t['task_id']} {state} {','.join(t['files'])}: {first}")
    return 0


# --------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("propose")
    p.add_argument("--project", required=True, help="a clean checkout of master")
    p.add_argument(
        "--budget", type=int, default=2, help="model calls in this batch (default 2)"
    )
    p.add_argument(
        "--model", default=None, help="one writer; default: GAGOS's workforce"
    )
    p.add_argument(
        "--region",
        default=os.environ.get("AIOS_BEDROCK_REGION") or config.BEDROCK_REGION,
    )
    p.add_argument("--rules", nargs="*", help=f"default: {' '.join(FIRST_RULES)}")
    p.add_argument("--dry-run", action="store_true", help="list the work; ask no model")
    p.set_defaults(func=cmd_propose)

    r = sub.add_parser("review")
    r.add_argument("--reviewer", required=True, choices=REVIEWERS)
    r.add_argument(
        "--model", default=None, help="default: the reviewer's own configured model"
    )
    r.add_argument("--limit", type=int, default=10)
    r.add_argument("--timeout", type=float, default=900)
    r.add_argument(
        "--again",
        nargs="+",
        metavar="PROPOSAL",
        help="review these proposals again (a verdict given on wrong evidence)",
    )
    r.set_defaults(func=cmd_review)

    t = sub.add_parser("test", help="run proposals' tests in the sandbox")
    t.add_argument(
        "--project", required=True, help="a checkout holding the proposals' bases"
    )
    t.add_argument(
        "--again",
        nargs="+",
        metavar="PROPOSAL",
        help="run these proposals' tests again",
    )
    t.set_defaults(func=cmd_test)

    d = sub.add_parser("deliver")
    d.add_argument(
        "--worktree",
        required=True,
        help="a dedicated, clean worktree; reset to origin/master",
    )
    d.add_argument("--branch", default=None)
    d.add_argument("--check-timeout", type=float, default=600)
    d.add_argument("--open-pr", action="store_true")
    d.add_argument("--pr-footer", default="")
    d.set_defaults(func=cmd_deliver)

    c = sub.add_parser("clerk", help="the clerk summarises today's disagreements")
    c.set_defaults(func=cmd_clerk)

    y = sub.add_parser(
        "daily", help="GAGOS's hour: a batch, the reviews, delivery (run hourly)"
    )
    y.add_argument("--project", required=True, help="GAGOS's own dedicated worktree")
    y.add_argument(
        "--model", default=None, help="one writer; default: GAGOS's workforce"
    )
    y.add_argument(
        "--region",
        default=os.environ.get("AIOS_BEDROCK_REGION") or config.BEDROCK_REGION,
    )
    y.set_defaults(func=cmd_daily)

    g = sub.add_parser(
        "direct", help="record the operator's direction (taste, priorities)"
    )
    g.add_argument(
        "--note", action="append", help="a direction in his words; repeatable"
    )
    g.add_argument("--rules", nargs="+")
    g.add_argument("--focus", nargs="+", help="path prefixes to work first")
    g.add_argument("--avoid", nargs="+", help="path prefixes never to touch")
    g.add_argument("--clear", action="store_true", help="start from no direction")
    g.add_argument("--said", default="", help="what he said, verbatim, for the history")
    g.set_defaults(func=cmd_direct)

    k = sub.add_parser(
        "task",
        help="the operator's tasks: a change in his words, over one to five files",
    )
    ksub = k.add_subparsers(dest="task_command", required=True)
    ka = ksub.add_parser("add", help="queue a task for GAGOS's writers")
    ka.add_argument("--file", required=True, help="the project-relative file")
    ka.add_argument(
        "--also",
        action="append",
        default=[],
        metavar="FILE",
        help=f"one more file the task changes together with the first (repeat; at "
        f"most {MAX_TASK_FILES - 1})",
    )
    ka.add_argument(
        "--council",
        action="store_true",
        help="the council's goal alone: the writers never take it; it waits for "
        "a slot of the operator's envelope",
    )
    ka.add_argument("text", help="the change, in plain words")
    ksub.add_parser("list", help="every task and what became of it")
    kc = ksub.add_parser("cancel", help="withdraw a task no writer has taken")
    kc.add_argument("task_id")
    k.set_defaults(func=cmd_task)

    o = sub.add_parser("report")
    o.add_argument("--day", default=None)
    o.add_argument("--out", default=None)
    o.set_defaults(func=cmd_report)

    s = sub.add_parser(
        "score", help="how complete GAGOS is by its own measures, first hour to latest"
    )
    s.set_defaults(func=cmd_score)

    rf = sub.add_parser(
        "reflect", help="D15: reflect on the rules with new verdicts, and settle credit"
    )
    rf.add_argument("--limit", type=int, default=None)
    rf.add_argument(
        "--region",
        default=os.environ.get("AIOS_BEDROCK_REGION") or config.BEDROCK_REGION,
    )
    rf.set_defaults(func=cmd_reflect)

    d15 = sub.add_parser("d15", help="D15's counts; --final runs its one analysis")
    d15.add_argument("--final", action="store_true")
    d15.set_defaults(func=cmd_d15)

    ls = sub.add_parser(
        "lessons", help="the governance lessons GAGOS proposed to organ 46"
    )
    ls.set_defaults(func=cmd_lessons)

    wh = sub.add_parser(
        "withheld",
        help="the files GAGOS's writers could not work on as written, and why",
    )
    wh.add_argument("--days", type=int, default=7)
    wh.add_argument("--project", help="the checkout to read the files from")
    wh.set_defaults(func=cmd_withheld)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
