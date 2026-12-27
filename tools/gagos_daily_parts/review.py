"""review and test: each proposal reviewed, and its tests run in the sandbox."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from aios.core.model_availability import needs_sign_in
from aios.domain.reviews import queen_review
from aios.maintenance.daily_work import (
    BEHAVIOUR_RULES,
    UNTESTED_BEHAVIOUR,
    MISSING_TEST,
    OP_CREATE,
    OP_DELETE,
    UNSHOWABLE,
    REVIEW_SCHEMA,
    TASK_RULE,
    DailyLedger,
    Finding,
    MaskingFailed,
    first_test_review_prompt,
    mask_aligned,
    mask_like,
    parse_review,
    review_prompt,
    task_files_review_prompt,
    task_review_prompt,
    unified_diff,
)
from aios.core.plan_cli import CLAUDE_SEALED, CODEX_SEALED, without_our_keys
from aios.maintenance.sandbox_tests import PASSED, UNAVAILABLE, SandboxVerdict
from tools import gagos_daily as _g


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
    codex = _g._codex_executable()
    if codex is None:
        raise ReviewUnavailable(
            "the Codex CLI is not installed (a .cmd shim is refused)"
        )
    settings = _g.codex_settings()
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
                env=without_our_keys(),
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
    claude = _g._claude_executable()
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
                env=without_our_keys(),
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
#: Each reviewer's model: the top of each plan (2026-12-08, the operator:
#: "reviews/critic should be top models of both claude and codex (opus 5.5 and
#: gpt 6.2 sol/astra)"). Named, never left to a CLI's configured default.
REVIEWER_MODELS = {"claude": "claude-opus-5-5", "codex": "gpt-6.2-astra"}


def _mask_floor(mapping: dict[str, str], floor: int) -> int:
    """The prefix width the next file's mask starts at, after one that used
    *mapping*: each file of a task masks under a prefix of its own."""
    return next(iter(mapping))[:-4].count("Q") + 1 if mapping else floor


def _group_evidence(p: dict, facts: list) -> tuple[str, bool, bool]:
    """The review prompt of a task over several files: the task and every
    changed file's masked original and diff, each file under a mask of its own
    and masked like a single file's (what the writer added too). Returns
    ``(prompt, some span hidden, some added span hidden)``."""
    led = _g.ledger()
    task = led.task(p["group_id"])
    if task is None:
        raise MaskingFailed(f"{UNSHOWABLE}: the task of this proposal is unknown")
    members = led.current_members(p["group_id"])
    shown: dict[int, tuple[str, str, str]] = {}
    shared: dict[str, str] = {}
    floor, hidden, hid_added = 1, False, False
    # A file the task creates may use its other files' placeholders
    # (task_jobs.reusable_masks): masked last, under theirs, so a reviewer sees
    # it import from the placeholder its neighbour imports from.
    order = sorted(range(len(members)), key=lambda i: members[i].get("op") == OP_CREATE)
    for i in order:
        m = members[i]
        masked_base, mapping = _g.mask_lines(
            m["base_text"], _g.plan_mask_redact, min_width=floor
        )
        floor = _mask_floor(mapping, floor)
        if m.get("op") == OP_CREATE:
            masked_new = mask_like(m["new_text"], shared)
        else:
            masked_new = mask_aligned(
                m["new_text"], m["base_text"], masked_base, mapping
            )
        shared.update(mapping)
        masked_new, added = _g.mask_lines(
            masked_new, _g.plan_mask_redact, min_width=floor
        )
        floor = _mask_floor(added, floor)
        diff = unified_diff(Path(m["rel"]).name, masked_base, masked_new)
        said = {
            OP_CREATE: "This change creates the file.\n",
            OP_DELETE: "This change deletes the file.\n",
        }.get(m.get("op"), "")
        shown[i] = (m["rel"], masked_base, said + diff)
        hidden, hid_added = hidden or bool(mapping), hid_added or bool(added)
    parts = [shown[i] for i in range(len(members))]
    prompt = task_files_review_prompt(
        _g.egress_redact(task["text"]), parts, facts=facts
    )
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
        for m in _g.ledger().current_members(p["group_id"]):
            facts += [f for f in json.loads(m.get("facts") or "[]") if f not in facts]
        prompt, mapping, added = _group_evidence(p, facts)
        return _review_notes(prompt, p, mapping, added)
    # Both reviewers are the operator's plans (Claude Code, Codex): the
    # change is shown as his plans' route filters GAGOS's code.
    masked_base, mapping = _g.mask_lines(p["base_text"], _g.plan_mask_redact)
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
    masked_new, added = _g.mask_lines(
        masked_new, _g.plan_mask_redact, min_width=_mask_floor(mapping, 1)
    )
    if finding.rule == MISSING_TEST:
        prompt = first_test_review_prompt(finding, masked_base, masked_new, facts=facts)
    elif finding.rule == TASK_RULE:
        # The reviewer is shown the operator's task, scrubbed, in place of a
        # rule and its warnings.
        task = _g.ledger().task_of_proposal(p["proposal_id"])
        if task is None:
            raise MaskingFailed(f"{UNSHOWABLE}: the task of this proposal is unknown")
        diff = unified_diff(Path(finding.rel).name, masked_base, masked_new)
        prompt = task_review_prompt(
            finding.rel, _g.egress_redact(task["text"]), masked_base, diff, facts=facts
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
        prompt += "\n\n" + _g.egress_redact(
            SandboxVerdict.from_json(p["sandbox"]).for_reviewer()
        )
    if p.get("prescreen"):
        word = json.loads(p["prescreen"])
        prompt += "\n\n" + _g.egress_redact(
            "The council's Critique queen, a deterministic check of whether the "
            "tests' pass was earned (advisory; it decides nothing), says "
            f"{word.get('verdict')}: {word.get('reason')}"
        )
    altered = _g.plan_would_be_altered(prompt, "")
    if altered:
        raise MaskingFailed(f"{UNSHOWABLE}: {altered}")
    return prompt


def whole_tasks(led: DailyLedger, rows: list[dict]) -> list[list[dict]]:
    """*rows* as the units the work goes by: a proposal of a task over several
    files stands for its whole task as it now stands (the newest proposal for
    each of its files, in order; ``current_members``), once; any other is a
    unit of its own. A group is tested and reviewed once, never by member."""
    units: list[list[dict]] = []
    seen: set[str] = set()
    for p in rows:
        gid = p.get("group_id")
        if not gid:
            units.append([p])
        elif gid not in seen:
            seen.add(gid)
            units.append(led.current_members(gid))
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
    led = _g.ledger()
    again = set(getattr(args, "again", None) or ())
    # A task over several files is reviewed again whole.
    every = {p["proposal_id"]: p for p in led.proposals()}
    for pid in sorted(again):
        gid = (every.get(pid) or {}).get("group_id")
        if gid:
            again |= {m["proposal_id"] for m in led.current_members(gid)}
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
    allowed, why = _g.cloud_coding_allowed()
    if not allowed:
        print(f"reviews wait: the '{_g.TASK}' task may not go to the cloud ({why})")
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
            prompt = _g.review_evidence(p, finding)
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
            _g.note_plan_call(args.reviewer, exc)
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
        _g.note_plan_call(args.reviewer, None)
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
    led = _g.ledger()
    again = set(getattr(args, "again", None) or ())
    pending = (
        [p for p in led.proposals(status="proposed") if p["proposal_id"] in again]
        if again
        else led.awaiting_tests()
    )
    if not pending:
        print("no proposal awaits its tests")
        return 0
    with _g.BaseTrees(root) as trees:
        for unit in whole_tasks(led, pending):
            # Those still awaiting review: a member already out of the work
            # leaves the group's tests with nothing to judge.
            unit = [m for m in unit if m["status"] == "proposed"]
            if not unit:
                continue
            p = unit[0]
            verdict = _g.run_change_tests(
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
