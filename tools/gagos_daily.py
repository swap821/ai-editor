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
            ``task let ID`` (2026-12-08): his word that a council goal the
            clerk escalated may run as a mission; until he says it, it waits,
            and his brief and each hour say so.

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

if __name__ == "__main__":
    # Run as a script, this file would load twice: as __main__ here and as
    # tools.gagos_daily when a part imports its switchboard. One namespace
    # only: the importable module runs, this copy defines nothing.
    from tools.gagos_daily import main as _main

    raise SystemExit(_main())

from aios import config  # noqa: E402
from aios.core import cloud_spend  # noqa: E402
from aios.core.model_availability import needs_sign_in  # noqa: E402
from aios.domain.reviews import queen_review  # noqa: E402
from aios.maintenance import goal_intake  # noqa: E402
from aios.operations import audit_seal  # noqa: E402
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


from tools.gagos_daily_parts.writers import (  # noqa: E402
    AGENT_MAX_TURNS,
    AGENT_RULES,
    AGENT_TIMEOUT_S,
    BEDROCK_KEY_ENV,
    BEDROCK_WRITERS,
    CHARS_PER_TOKEN,
    CLAUDE_WRITERS,
    CODEX_PROPOSALS_PER_BATCH,
    CODEX_WRITERS,
    COUNCIL_DISSENT_PLAN,
    EXPLORE,
    LOCAL_FIRST_MAX_CHARS,
    LOCAL_WRITER,
    LOCAL_WRITER_NUM_CTX,
    LOCAL_WRITER_TIMEOUT_S,
    MAX_EXAMPLE_CHARS,
    MONTHLY_AWS_USD,
    NO_EDIT,
    NO_EDIT_EXCERPT,
    PLAN_PROPOSALS_PER_BATCH,
    PLAN_WRITERS,
    PRICE_PER_MTOK,
    SCAN_ALIGNMENTS,
    SMOKE_EXCERPT,
    SPARE_MB,
    TASK,
    WORKFORCE,
    WORK_RULES,
    WRITERS_AT_ONCE,
    WRITER_MB,
    WRITER_TIMEOUT_S,
    _EXIT_LINE,
    _FAILED_LINE,
    _aligned_redact,
    _altered,
    _direction_path,
    _egress,
    _git,
    _governed,
    _month,
    _today,
    agent_completer,
    agent_mcp_config,
    agent_prompt,
    agent_scopes,
    agent_workers_on,
    allocate,
    bedrock_writers,
    operator_sentences,
    cloud_coding_allowed,
    cmd_direct,
    egress_redact,
    estimate_usd,
    governed_completer,
    ledger,
    local_completer,
    local_writer,
    mask_redact,
    no_edit_refusal,
    note_plan_call,
    offer_plan_to_council,
    plan_egress_redact,
    plan_mask_redact,
    plan_shares,
    plan_would_be_altered,
    plan_writer,
    record_agent_change,
    smoke_excerpt,
    withhold_bedrock_key,
    worst_case_usd,
    would_be_altered,
)
from tools.gagos_daily_parts.task_jobs import (  # noqa: E402
    SEARCH_RETRIES,
    _checked_again,
    _still_fresh,
    ask_writer,
    both_routes,
    build_task_job,
    cortex_bus,
    creatable,
    job_files,
    job_for,
    park_verified,
    record_one_file,
    record_task_files,
    reusable_masks,
    reuse_masks,
    search_miss,
    search_retry_note,
    second_note,
    second_try,
    take_parked,
    task_jobs,
    writers_at_once,
    writers_foundry,
)
from tools.gagos_daily_parts.propose import (  # noqa: E402
    _example_test,
    cmd_propose,
)
from tools.gagos_daily_parts.review import (  # noqa: E402
    REVIEWER_MODELS,
    REVIEWER_RUNNERS,
    ReviewUnavailable,
    _claude_failed,
    _group_evidence,
    _mask_floor,
    _review_notes,
    _schema_file,
    awaits_tests,
    claude_said,
    cmd_review,
    cmd_test,
    codex_settings,
    council_prescreen,
    review_evidence,
    run_claude,
    run_codex,
    whole_tasks,
)
from tools.gagos_daily_parts.deliver import (  # noqa: E402
    GAGOS_IDENTITY,
    MODEL_NAMES,
    PR_BODY_LIMIT,
    PR_FOOTER,
    PR_FOOTER_APP,
    PR_FOOTER_NO_APP,
    PublishFailed,
    REVIEWER_LABELS,
    REVIEW_ORDER,
    _branch_prs,
    _github_app,
    _owner_repo,
    aliveness_lines,
    cmd_deliver,
    commit_message,
    credit_email,
    delivery_branch,
    model_name,
    outside_fence,
    pr_body,
    publish,
    publish_pending,
)
from tools.gagos_daily_parts.goals import (  # noqa: E402
    ENDED,
    never_to_run,
    CODING_RESTS_UNTIL,
    coding_rests,
    COLONY_LEG_TIMEOUT_S,
    ESCALATED_WAIT_DAYS,
    GOALS_PER_HOUR,
    LEARNING_KEY,
    LOSSES,
    MISSIONS_PER_HOUR,
    MISSION_KEYS,
    MISSION_FALLBACK_WRITER,
    MISSION_REVIEW_TIMEOUT_S,
    MISSION_WRITER,
    RETURNED,
    RUN_STATES,
    SKILL_KEYS,
    SKILL_ORIGINATOR,
    SLOT_SPENT,
    _colony_admission,
    _envelope_authority,
    _fence,
    _keys_missing,
    _skill_attest,
    _skill_envelope_authority,
    colony_on,
    council_goals,
    credits,
    drop_unlet,
    efficiency,
    escalated_until,
    goals_hour,
    goals_through_clerk,
    lost_at,
    mission_keys_missing,
    mission_writer,
    missions_hour,
    own_goal,
    skill_keys_missing,
    skills_hour,
)
from tools.gagos_daily_parts.missions import (  # noqa: E402
    MAX_LESSON_CHARS,
    MAX_MEMORY_LESSONS,
    MissionWork,
    _when,
    give_back_stranded,
    memory_lessons,
    model_unreachable,
    reviewers_resting,
    runs_hour,
    usage_limited,
)
from tools.gagos_daily_parts.learning import (  # noqa: E402
    SELF_GOALS_PER_HOUR,
    SELF_MODEL_DAYS,
    _capture_trajectory,
    _draft_mission_skill,
    _record_skill_outcome,
    _remember_mission,
    colony_trail,
    consistency_summary,
    governance_hour,
    knowledge_hour,
    mission_memory,
    mission_skill,
    mission_trajectory,
    self_goals_hour,
    self_model_hour,
    self_model_now,
    skill_outcome,
    understanding_hour,
)
from tools.gagos_daily_parts.outward import (  # noqa: E402
    OUTWARD_MODEL,
    OUTWARD_PURPOSE,
    OUTWARD_TRIES,
    _ReadsUp,
    outward_completer,
    outward_hour,
    outward_on,
    outward_path,
)
from tools.gagos_daily_parts.diary import DIARY_RULES, DIARY_TRIES, diary_hour  # noqa: E402
from tools.gagos_daily_parts.job import (  # noqa: E402
    in_the_way,
    job_of,
    job_pull,
    job_pulls,
    job_waits,
    jobs_hour,
    ring,
    run_job,
    unfinished,
    warned_of,
)
from tools.gagos_daily_parts.record import (  # noqa: E402
    SIGNED_BY,
    _ROWS,
    _signed_until,
    record_hour,
    work_between,
)
from tools.gagos_daily_parts.critic import (  # noqa: E402
    _LITERAL_EDGES,
    _names_in,
    _QUOTED_VALUE,
    _refusal_lines,
    _watch_lines,
    _written_literals,
    check_quote_writer,
    critic_completer,
    critic_evidence,
    critic_files,
    critic_hour,
    CRITIC_LIST_FILES,
    CRITIC_LOG_DAYS,
    CRITIC_MODEL,
    CRITIC_MODELS,
    critic_model,
    CRITIC_OWN,
    critic_on,
    critic_scope,
    _FILE_NAME,
    _with_writers,
    same_names,
    CRITIC_PER_SOURCE,
    CRITIC_PURPOSE,
    CRITIC_REFUSAL_DAYS,
    critic_state_path,
    CRITIC_TIMEOUT_S,
    CRITIC_WATCH_LINES,
    CRITIC_WRITTEN_MIN_CHARS,
    CRITIC_WRITTEN_MIN_WORDS,
    CRITIC_WRITTEN_SOURCES,
    quote_writers,
)
from tools.gagos_daily_parts.report import (  # noqa: E402
    D15_PLAYBOOK_ON,
    D15_STOP_DAYS,
    D15_STOP_N,
    MEASURES,
    MISSION_STATES,
    REFLECTOR,
    _FRONTEND_TEST,
    _SKIP_MARK,
    cmd_d15,
    cmd_reflect,
    cmd_report,
    cmd_score,
    colony_lines,
    completion_measures,
    d15_analysis,
    d15_at_stop,
    d15_counts,
    mission_section,
    organ_counts,
    reflect,
    reflection_evidence,
    report,
    score_lines,
    skipping_test_files,
    task_section,
)
from tools.gagos_daily_parts.day import (  # noqa: E402
    BATCH_PROPOSALS,
    CLERK_SCHEMA,
    REVIEW_LIMIT,
    _goals_and_missions,
    _judge_and_deliver,
    _pr_state,
    _slot,
    clerk_summarise,
    cmd_clerk,
    cmd_daily,
    cmd_lessons,
    cmd_task,
    cmd_withheld,
    file_reach,
    in_flight,
    unsettled_prs,
)
from tools.gagos_daily_parts.agents import (  # noqa: E402
    AGENT_ATTEMPTS,
    AGENT_FIRST_TESTS,
    AGENT_HOUR_S,
    AGENT_LANE_S,
    FIRST_TEST_PURPOSE,
    FIRST_TEST_TIMEOUT_S,
    AGENT_MB,
    AGENT_MODEL,
    AGENT_MODELS,
    CODEX_AGENT_MODEL,
    AGENT_SUFFIX,
    AGENTS_MAX,
    agent_admitted,
    agent_in_seat,
    agent_leave_seat,
    agent_seats_held,
    agent_take_seat,
    agent_wait_for_seat,
    agent_changes,
    agent_copy,
    agent_file_names,
    agent_first_test,
    agent_first_tests,
    agent_may_attempt,
    agent_request_id,
    agent_session,
    first_test_goal,
    _COPIES,
    _COPIES_LOCK,
    _HELD,
    _PEAK,
    _SEATS,
    _SEATS_CHANGED,
    _seat,
    _SPENT,
)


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
    kl = ksub.add_parser(
        "let",
        help="your word: a council goal the clerk escalated may run as a mission, "
        "in a slot of your envelope",
    )
    kl.add_argument("task_id")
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
    # Whatever it writes into the signed record, it writes under the operator's key: a
    # line under any other breaks the record.
    audit_seal.have_key()
    return int(args.func(args))
