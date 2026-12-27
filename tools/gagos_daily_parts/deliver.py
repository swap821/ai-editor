"""deliver: the accepted changes on a daily branch, as one PR."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from aios import config
from aios.maintenance.daily_work import (
    MISSING_TEST,
    OP_CREATE,
    OP_DELETE,
    TASK_RULE,
    DailyLedger,
    digest,
    is_python,
    subject_of,
)
from aios.maintenance.frontend_static import (
    PORT_MANIFEST,
    StaticCheckUnavailable,
    port_manifest_after,
)
from aios.maintenance.sandbox_tests import PASSED, SandboxVerdict
from tools import gagos_daily as _g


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
    "gpt-6.2-astra": "GPT-6.2 astra (OpenAI, via Codex)",
    "claude-opus-5-5": "Claude Opus 5.5 (Anthropic, via Claude Code)",
    "claude-sonnet-5-5": "Claude Sonnet 5.5 (Anthropic, via Claude Code)",
    "claude-sonnet-5-5+agent": (
        "Claude Sonnet 5.5 (Anthropic, a Claude Code agent with file tools)"
    ),
    "claude-haiku-5-5": "Claude Haiku 5.5 (Anthropic, via Claude Code)",
    "gpt-6.2-sol+agent": (
        "GPT-6.2 sol (OpenAI, a Codex agent with GAGOS's confined file tools)"
    ),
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
    "here is authored by GAGOS. Every change here was accepted by both its "
    "reviewers, Claude Code (Claude Opus 5.5) and Codex (GPT-6.2 astra). The "
    "operator merges."
)
#: Accurate about merging (Codex's post-merge review of #566): GitHub would let
#: the App's token merge a PR whose checks pass; that GAGOS never merges is a
#: rule of its code, not a GitHub restriction.
PR_FOOTER_APP = (
    "Opened by GAGOS itself, through its own GitHub App. GAGOS pushes its "
    "branch and opens the PR; it has no code that merges, and only the "
    "operator merges (GitHub itself would allow the App to merge once the "
    "checks pass: that is a rule GAGOS keeps, not a lock). Every change here "
    "was accepted by both its reviewers, Claude Code (Claude Opus 5.5) and "
    "Codex (GPT-6.2 astra)."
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
        said = _g.egress_redact((task or {}).get("text", "").strip())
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
        said = _g.egress_redact((task or {}).get("text", "").strip())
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
    url = _g._git(root, "remote", "get-url", "origin")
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
    owner, repo = _g._owner_repo(root)
    try:
        token = gha.installation_token(creds, owner=owner, repo=repo)
        identity = gha.bot_identity(creds, token=token)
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
    day = _g._today()
    alive = _g.aliveness_lines()
    body = _g.report(
        led, day=day, in_pr=ids, footer=footer, scrub=_g.egress_redact, aliveness=alive
    )
    if len(body) <= _g.PR_BODY_LIMIT:
        return body
    body = _g.report(
        led,
        day=day,
        in_pr=ids,
        footer=footer,
        scrub=_g.egress_redact,
        only=ids,
        aliveness=alive,
    )
    if len(body) <= _g.PR_BODY_LIMIT:
        return body
    cut = (
        "\n\n(cut here at GitHub's limit for a PR body; the full report is "
        f"`reports/{day}.md` in GAGOS's data on the operator's laptop)\n\n"
    )
    keep = _g.PR_BODY_LIMIT - len(cut) - len(footer)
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
    prs = _g._branch_prs(root, branch, app)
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
    footer = pr_footer or (PR_FOOTER_APP if app else PR_FOOTER_NO_APP)
    job = _g.job_of(led, ids[0])
    if job:
        title, body = _g.job_pull(led, job, ids, footer)
    else:
        title = (
            f"GAGOS: daily improvements {_g._today()} "
            f"({len({led.commit_of(i) for i in ids})} change(s), "
            "each accepted by its reviewer)"
        )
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
            _g._git(root, "push", "-q", "origin", refspec)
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
    base = f"gagos/daily-{_g._today()}"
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
        app = _g._github_app(root)
    except PublishFailed as exc:
        return f"GAGOS's committed work is not published yet: {exc}"
    for branch, ids in pending.items():
        try:
            url = publish(led, root, branch, ids, app)
            print(f"published {branch}: {url}")
        except PublishFailed as exc:
            return f"GAGOS's committed work on {branch} is not published yet: {exc}"
    return None


def outside_fence(root: Path, unit: list[dict], allowed=None) -> str | None:
    """Why a unit may not be delivered from behind the fence, or None
    (2026-12-13). Every route that makes a change (a mission's agent, a task, a
    lint fix) refuses a file GAGOS may not change; delivery checks once more,
    on the branch it commits to, so that a hole in any one of them never
    reaches a pull request: each file must be one GAGOS may change, or a new
    file a task may create, and a test's new text may name nothing that
    judges GAGOS. *allowed* caches the editable lists across units."""
    from aios.domain.capabilities.envelope import forbidden
    from aios.maintenance.python_static import fence_refusal

    allowed = {} if allowed is None else allowed
    for p in unit:
        rel = str(p["rel"])
        if forbidden(rel):
            return f"{rel} is behind the fence: GAGOS never changes it"
        python = is_python(rel)
        if python not in allowed:
            allowed[python] = set(
                _g.editable_python_files(root)
                if python
                else _g.editable_frontend_files(root)
            )
        if rel not in allowed[python] and not (
            p.get("op") != OP_DELETE and _g.creatable(root, rel, allowed[python])
        ):
            return f"{rel} is not a file GAGOS may change, nor one it may create"
        if python and p.get("op") != OP_DELETE:
            why = fence_refusal(root, rel, str(p.get("new_text") or ""))
            if why:
                return why
    return None


def cmd_deliver(args: argparse.Namespace) -> int:
    """Apply what reviewers accepted to a daily branch, each change checked
    there and committed. A task over several files is one change: delivered only
    when every file of it is accepted, applied together, checked together, ONE
    commit naming every file; stale, or failed, together. A job of the operator's
    (``args.only``) goes alone, in a pull request of its own, and never with the
    day's."""
    from aios.application.promotion.smoke import (
        SmokeStep,
        frontend_smoke,
        python_smoke,
    )

    root = Path(args.worktree).resolve()
    led = _g.ledger()
    only = getattr(args, "only", None)
    accepted = [
        p
        for p in led.proposals(status="accepted")
        if _g.job_of(led, p["proposal_id"]) == only
    ]
    if not accepted:
        print("nothing accepted by its reviewer awaits delivery")
        return 0
    if _g._git(root, "status", "--porcelain"):
        print(f"refused: {root} has uncommitted changes")
        return 2
    try:
        app = _g._github_app(root) if args.open_pr else None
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
                reasons.append(failure + _g.smoke_excerpt(steps))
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
            # The task as it now stands: an earlier attempt at one of its
            # files never holds back a later one (2026-12-14).
            members = led.current_members(gid)
            if all(m["status"] == "accepted" for m in members):
                units.append(members)
            elif not any(m["status"] == "accepted" for m in members):
                print(
                    f"  {p['proposal_id']}: not delivered, a later attempt at "
                    f"its file of task {gid} stands in its place"
                )
            else:
                print(
                    f"  {', '.join(m['proposal_id'] for m in members)}: waits, a "
                    "task over several files is delivered only when every file "
                    "of it is accepted"
                )

    _g._git(root, "fetch", "-q", "origin", "master")
    _g._git(root, "checkout", "-q", "-B", branch, "origin/master")
    committed: list[str] = []
    # What GAGOS may change, read once on the branch's base: unread, nothing
    # is delivered and nothing accepted is lost (it waits for the next hour).
    fence_lists: dict[bool, set[str]] = {}
    try:
        for python in sorted({is_python(p["rel"]) for unit in units for p in unit}):
            fence_lists[python] = set(
                _g.editable_python_files(root)
                if python
                else _g.editable_frontend_files(root)
            )
    except StaticCheckUnavailable as exc:
        print(
            f"not delivered, still accepted: what GAGOS may change cannot be read ({exc})"
        )
        return 1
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

        outside = outside_fence(root, unit, fence_lists)
        if outside is not None:
            for p in unit:
                led.record_delivery(
                    p["proposal_id"], branch=branch, outcome=f"refused: {outside}"[:400]
                )
            print(f"  {', '.join(p['rel'] for p in unit)}: REFUSED, {outside}")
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
        _g._git(root, "add", "--", *staged)
        first = unit[0]
        _g._git(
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
        sha = _g._git(root, "rev-parse", "HEAD")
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
