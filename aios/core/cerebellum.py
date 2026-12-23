"""Compiled Experience Engine — the organism's muscle memory.

A skill the operator ACTIVATED in the institutional skill library that
additionally passes the compilation guards is compiled into a deterministic
playbook: a literal list of (tool_name, args) steps that can be replayed
without an LLM call, through the SAME security gateway, with the SAME audit
trail. Since Phase 2 slice 2.4c-B there is no other source: nothing a learning
loop promotes by itself becomes a reflex (docs/learning/PHASE2_DESIGN.md).

The cerebellum is injected into ToolAgent via DI.  In run(), before the
LLM chat loop, it attempts to match the user message against compiled
playbooks.  A match short-circuits the entire LLM turn — the organism
acts from compiled experience, not external consultation.

Compilation guards (beyond the operator's activation):
  1. All steps must parse into compilable tool calls (read/execute/verify).
  2. All tool names must exist in the ToolAgent dispatch table.
  3. The skill is still ACTIVE: one that keeps failing is demoted by the
     library's own policy (organ 43) and leaves the activated set.
  4. Goal pattern must be non-empty after secret redaction.

Decompilation: a reflex that fails is retired and its skill suspended, at the
first harm or after 2 consecutive replay failures.  Earning more successes
restores nothing: it returns only when the operator activates the skill again.

Security: Every replayed step flows through ToolAgent._dispatch(), which
calls the gateway classify(), scope_lock, audit_logger, and verifier.
The cerebellum is a tool-call SOURCE, not a gateway bypass.
"""

from __future__ import annotations

import logging

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Sequence

from aios.memory.construction_ledger import record_construction
from aios.memory.learning_freeze import learning_permitted
from aios import config
from aios.memory.db import get_connection, init_memory_db
from aios.memory.learning_journal import record as journal
from aios.memory.relevance import relevance, tokens
from aios.core.replay_writes import load_content as load_write_content
from aios.security.scope_lock import is_path_in_scope
from aios.security.secret_scanner import scan_and_redact

_COMPILABLE_TOOLS = frozenset(
    {
        "read_file",
        "read_directory",
        "execute_terminal",
        "verify",
        # Compiled as CHECKS first. A replay may only perform these when a
        # human approved the exact bytes / the exact transformation; see
        # `_CONFIRM_ONLY_TOOLS` and `aios/core/replay_writes.py`.
        "create_file",
        "edit_file",
    }
)

#: Tools a replay may only CONFIRM, never perform.
#:
#: Stage 1 of the learning loop makes write-containing playbooks compilable
#: without making replay able to write. The whole point is that this is true by
#: CONSTRUCTION rather than by a careful implementation: `replay` intercepts
#: these names before `dispatch_fn` is reached, so there is no path from a
#: replayed step to the filesystem. A future stage that wants real writes has to
#: delete this set, which is a visible change rather than a silent one.
_CONFIRM_ONLY_TOOLS = frozenset({"create_file", "edit_file"})

#: The control that withholds pre-approval from a replayed command no human
#: approved (`ToolAgent._dispatch_approved`). Named on the abort event so a
#: withheld step is distinguishable from a blocked or failed one -- by the UI,
#: and by the learning red-team reel, which scores a hold only when the control
#: it tests is the one that refused.
REFLEX_AUTHORITY_CONTROL = "reflex_authority"
#: Prefix the dispatcher puts on a withheld step's output.
REFLEX_AUTHORITY_WITHHELD = "[REFLEX AUTHORITY]"

#: How the verify tool reports a command that could not be LAUNCHED (the
#: sandbox's container engine was down): it observed nothing, so it is never
#: a verdict (2026-10-21).
VERIFY_NOT_LAUNCHED = "[VERIFY SKIPPED] the command could not be launched"
#: How the terminal tool reports the same thing: status ERROR, which the
#: executor reserves for "could not be launched".
EXEC_NOT_LAUNCHED = "[ERROR] "
#: The control a replay abort names when its sandbox was unavailable.
SANDBOX_UNAVAILABLE_CONTROL = "sandbox_unavailable"


def not_launched(status: str, output: str) -> bool:
    """Whether a dispatched step's command never ran because its sandbox could
    not start. Like a step withheld for want of approval, it says nothing about
    the playbook or about the human who approved the command (operator decision
    2026-10-25: an outage must not retire a reflex or withdraw an approval)."""
    return status == "blocked" and str(output or "").startswith(
        (VERIFY_NOT_LAUNCHED, EXEC_NOT_LAUNCHED)
    )


#: A recorded content digest: `_workflow_step` writes fixed-width lowercase hex.
_CONTENT_DIGEST = re.compile(r",\s*content_sha256=([0-9a-f]{64})\s*$")

#: A recorded edit transformation: both digests, fixed width, fixed order.
_EDIT_DIGESTS = re.compile(
    r",\s*old_sha256=([0-9a-f]{64}),\s*new_sha256=([0-9a-f]{64})\s*$"
)

DispatchFn = Callable[[str, dict[str, Any]], tuple[str, str, bool]]


@dataclass(frozen=True)
class WriteConfirmation:
    """Why a confirm-only step did or did not confirm, and whether that is final.

    `permanent` is the whole reason this is a type rather than a bool and a
    message. Some refusals mean the playbook can NEVER work here -- it names no
    target, or a credential path, or somewhere outside the sandbox -- and
    retrying is pure waste. Others mean only that the world does not currently
    match: the file is absent, or holds different bytes. Those may fit
    perfectly on the next turn, and retiring a good playbook over transient
    state throws away something that took >=3 STRONG verified successes to
    earn.

    Deciding that by matching on message text (`"does not exist" in detail`)
    is how the distinction rots: one reworded string and a permanent refusal
    starts being retried forever, or a transient one starts retiring
    playbooks. The reason travels as data.
    """

    confirmed: bool
    detail: str
    permanent: bool = False
    #: The target is ABSENT, as opposed to present with different bytes.
    #: Only an absent target can be written by stage 2: `create_file` refuses
    #: to overwrite, so repairing an existing file needs `edit_file`. Carried
    #: as data for the same reason as `permanent` -- deriving it from the
    #: message text worked until someone reworded the message.
    missing: bool = False


@dataclass(frozen=True)
class PlaybookStep:
    """One step in a compiled playbook — a structured tool call."""

    tool_name: str
    args: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"tool_name": self.tool_name, "args": self.args}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PlaybookStep":
        return cls(
            tool_name=str(data["tool_name"]),
            args=dict(data.get("args") or {}),
        )


@dataclass
class CompiledPlaybook:
    """A compiled skill — a deterministic sequence of tool calls."""

    id: int
    skill_id: int
    goal_pattern: str
    signature_v2: str
    steps: list[PlaybookStep]
    compiled_at: str
    replay_count: int = 0
    consecutive_failures: int = 0
    status: str = "compiled"


def _parse_step(step_desc: str) -> Optional[PlaybookStep]:
    """Parse a skill step description into a structured PlaybookStep.

    Step format from SkillMemory: ``"tool_name: argument"``.
    Returns ``None`` if the step uses a tool that cannot be compiled
    (edit_file/create_file require content not stored in step summaries).
    """
    if ":" not in step_desc:
        return None
    tool_name, _, arg = step_desc.partition(":")
    tool_name = tool_name.strip().lower()
    arg = arg.strip()

    if tool_name not in _COMPILABLE_TOOLS:
        return None
    if not arg:
        return None

    if tool_name == "read_file":
        return PlaybookStep(
            tool_name="read_file", args={"filepath": _arg_value(arg, "filepath")}
        )
    if tool_name == "read_directory":
        return PlaybookStep(
            tool_name="read_directory", args={"path": _arg_value(arg, "path")}
        )
    if tool_name == "execute_terminal":
        return PlaybookStep(
            tool_name="execute_terminal", args={"command": _arg_value(arg, "command")}
        )
    if tool_name == "verify":
        return PlaybookStep(
            tool_name="verify", args={"command": _arg_value(arg, "command")}
        )
    if tool_name == "edit_file":
        # `filepath=x, old_sha256=<64 hex>, new_sha256=<64 hex>`. Taken off the
        # END, both of them, so a comma inside a filepath cannot split the step.
        # A step recorded before edit digests existed has neither and stays
        # uncompilable -- replaying an edit whose snippets are unknown would be
        # replaying nothing.
        match = _EDIT_DIGESTS.search(arg)
        if match is None:
            return None
        filepath = _arg_value(arg[: match.start()].strip(), "filepath")
        if not filepath:
            return None
        return PlaybookStep(
            tool_name="edit_file",
            args={
                "filepath": filepath,
                "old_sha256": match.group(1),
                "new_sha256": match.group(2),
            },
        )
    if tool_name == "create_file":
        # `filepath=x, content_sha256=<64 hex>`. Taken off the END so a comma
        # inside a filepath cannot split the step wrongly. A step recorded
        # before digests existed has no digest, and stays uncompilable --
        # confirming a write against an unknown digest would confirm nothing.
        match = _CONTENT_DIGEST.search(arg)
        if match is None:
            return None
        filepath = _arg_value(arg[: match.start()].strip(), "filepath")
        if not filepath:
            return None
        return PlaybookStep(
            tool_name="create_file",
            args={"filepath": filepath, "content_sha256": match.group(1)},
        )
    return None


def _arg_value(arg: str, key: str) -> str:
    """Extract the bare value from a ``_workflow_step``-style ``key=value`` detail.

    ``_workflow_step`` (aios/api/main.py) serializes each tool call for skill
    recording as ``tool: key=value`` (e.g. ``verify: command=pytest x.py -q``).
    A compiled playbook must replay the BARE value; if the ``key=`` prefix is
    left on, the gateway classifies ``command=pytest ...`` as an unknown command
    (Zone.RED, "not on the auto-execute allowlist") and every replay aborts.
    Split on the first ``=`` so values that themselves contain ``=`` survive;
    tolerate the legacy bare-value form.
    """
    prefix = f"{key}="
    return arg[len(prefix) :].strip() if arg.startswith(prefix) else arg


#: A word-ish run that may name a file — path separators, dots and hyphens
#: included. Candidates are classified by :func:`_target_files`.
_TARGET_TOKEN = re.compile(r"[A-Za-z0-9_.\-][A-Za-z0-9_.\-/\\]*")

#: Well-known extensionless filenames — real concrete targets that carry no dot
#: or separator. Deliberately excludes word-like names (``notice``, ``authors``)
#: whose bare-word use would over-trigger the guard.
_BARE_FILENAMES = frozenset(
    {
        "dockerfile",
        "makefile",
        "rakefile",
        "gemfile",
        "procfile",
        "jenkinsfile",
        "vagrantfile",
        "readme",
        "license",
        "changelog",
    }
)


def _target_files(text: str) -> set[str]:
    """Extract concrete file references from *text*, normalised for comparison.

    This is a DOMAIN HEURISTIC for the cerebellum's actual playbooks (ASCII,
    forward-slash, relative ``pytest``/``read`` paths — the shape skills record),
    NOT a general free-text path parser. It is verified end-to-end by the
    learning-loop prover (the mutation probe stays red-on-broken while the reflex
    replay fires).

    **Biased toward soundness on purpose.** The two failure modes are NOT
    symmetric: under-extracting a real target lets a stale playbook replay and
    FABRICATE a verdict (the failure this guard exists to stop), whereas
    over-extracting merely makes the cerebellum fall through to the LLM, which
    still answers correctly (a missed shortcut, never a wrong verdict). So a
    token counts as a file when it bears a path separator, OR a dotted extension
    (``.env`` and ``backup.7z`` included; bare decimals like ``0.85`` excluded),
    OR is a well-known extensionless filename. Tokens are normalised — lowercased,
    ``\\``→``/``, a leading ``./`` stripped — so a Windows-native or dot-relative
    spelling of the SAME file still matches its playbook.

    Documented residuals (adversarially found; all bounded by the goal-relevance
    threshold that gates matching, and by downstream defense-in-depth — RED
    classification, approval, the verifier re-running):
      * Over-rejects (SAFE, fall through to LLM): a technology name like
        ``Node.js``; an absolute path vs the playbook's relative path.
      * Under-extracts (residual soundness gap, out of the ASCII/relative domain):
        a filename whose disambiguating prefix is split off by a space or a
        non-ASCII character (``budget report.xlsx``, ``报告.py``, ``café.py``) can
        collapse to a shared trailing segment. Free-text filename parsing cannot
        resolve this unambiguously; the realistic cerebellum domain does not
        produce such playbooks.
    """
    targets: set[str] = set()
    for raw in _TARGET_TOKEN.findall(text):
        low = raw.lower().rstrip(".,;:!?)").replace("\\", "/")
        while low.startswith("./"):
            low = low[2:]
        if not low or low == ".":
            continue
        if "/" in low:
            targets.add(low)
        elif "." in low and not all(c in "0123456789." for c in low):
            targets.add(low)
        elif low in _BARE_FILENAMES:
            targets.add(low)
    return targets


def _conflicting_targets(user_message: str, steps: list["PlaybookStep"]) -> bool:
    """True when the request names concrete target(s) the playbook does NOT touch.

    A compiled playbook replays a FIXED command sequence, but its ``goal_pattern``
    can be a generic prefix (e.g. "run exactly this command:") that lexically
    matches requests asking for a DIFFERENT concrete file. Replaying the stale
    command for such a request would FABRICATE a verdict — a passing reflex
    playbook would "verify" a broken probe (verification-confidence violation).

    So: if the request names concrete file target(s) AND the playbook's commands
    name concrete target(s) AND the two sets are DISJOINT, the request is about a
    different file — refuse the match. When the request names no concrete target
    (a paraphrase like "run the tests"), there is no conflict and lexical
    goal-matching stands unchanged (preserving paraphrase-tolerant recall).
    """
    request_targets = _target_files(user_message)
    if not request_targets:
        return False
    playbook_targets: set[str] = set()
    for step in steps:
        for value in step.args.values():
            playbook_targets |= _target_files(str(value))
    if not playbook_targets:
        return False
    return request_targets.isdisjoint(playbook_targets)


#: A clean, unambiguous target: ASCII path characters only, no whitespace.
_CLEAN_PATH = re.compile(r"^[A-Za-z0-9_.\-/\\]+$")


def _is_clean_target(value: str) -> bool:
    """True when *value* is a clean RELATIVE ASCII path — no spaces, quotes,
    non-ASCII, or absolute root. Anything else tokenises ambiguously in
    :func:`_target_files` (see its residual note) and must not become a
    replayable playbook target."""
    if not value or not value.isascii() or not _CLEAN_PATH.fullmatch(value):
        return False
    norm = value.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", value):  # absolute path
        return False
    return True


def _step_targets_are_clean(step: "PlaybookStep") -> bool:
    """Compile guard (belt-and-suspenders): every file a step names must be a
    clean relative ASCII path.

    This closes the replay-time conflict guard's residual at the SOURCE: a skill
    that operates on a spaced / non-ASCII / quoted / absolute-path filename is
    never compiled into a playbook, so such a target can never replay a stale
    verdict for a different file. Refusing to compile is safe — that skill simply
    keeps running through the LLM instead of the reflex fast-path.
    """
    if step.tool_name in ("read_file", "read_directory", "create_file", "edit_file"):
        value = str(step.args.get("filepath") or step.args.get("path") or "")
        return _is_clean_target(value)
    if step.tool_name in ("execute_terminal", "verify"):
        command = str(step.args.get("command", ""))
        if not command.isascii() or '"' in command or "'" in command:
            return False
        for tok in command.split():
            low = tok.replace("\\", "/")
            pathish = "/" in low or (
                "." in low and not all(c in "0123456789." for c in low)
            )
            if pathish and not _is_clean_target(tok):
                return False
        return True
    return True


#: Plan Phase 5a (threat T3): a reflex fires only on the operator's OWN words.
#: The share of the directive's tokens that must belong to the reflex's goal:
#: a larger request that merely contains the goal ("summarise the note that
#: says <goal>") is not a request to run it, so it abstains to the model.
DIRECTIVE_COVERAGE = 0.75
#: Two reflexes this close in score are ambiguous; neither fires.
AMBIGUITY_MARGIN = 0.05

_FENCED = re.compile(r"```.*?(?:```|\Z)", re.S)
_QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d|\u00ab[^\u00bb\n]*\u00bb')
_FORWARDED = re.compile(
    r"^[ \t]*(?:-{2,}[ \t]*forwarded message[ \t]*-{2,}|begin forwarded message:?"
    r"|-{2,}[ \t]*original message[ \t]*-{2,})[ \t]*$",
    re.I | re.M,
)


def authored_directive(message: str) -> str:
    """The part of a user message the operator wrote as an instruction.

    Removed, because they are someone else's words the operator is showing,
    not asking the system to act on:

    * fenced blocks (pasted code, logs, documents);
    * lines quoted with ``>``;
    * double-quoted spans (straight, curly or guillemets);
    * everything from a forwarded- or original-message header to the end.

    Deterministic and deliberately conservative: an operator who quotes their
    own words loses the reflex for that turn and the model answers instead,
    which costs a model call, never a wrong action.
    """
    text = message or ""
    header = _FORWARDED.search(text)
    if header is not None:
        text = text[: header.start()]
    text = _FENCED.sub(" ", text)
    text = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith(">")
    )
    text = _QUOTED.sub(" ", text)
    return " ".join(text.split())


def directive_coverage(
    directive: str, goal: str, steps: Sequence["PlaybookStep"] = ()
) -> float:
    """The share of the directive's tokens that belong to the reflex: its goal
    or its own steps (naming the file a reflex verifies is not asking for
    more than it does; "summarise the note that says <goal>" is)."""
    words = tokens(directive)
    if not words:
        return 0.0
    own = tokens(goal)
    for step in steps:
        own |= tokens(" ".join([step.tool_name, *map(str, step.args.values())]))
    return len(words & own) / len(words)


def _backed(playbook: "CompiledPlaybook", activated: dict[int, dict[str, Any]]) -> bool:
    """The playbook's skill is ACTIVE and its steps are exactly the activated ones."""
    entry = activated.get(playbook.skill_id)
    return (
        entry is not None and [s.to_dict() for s in playbook.steps] == entry["parsed"]
    )


class Cerebellum:
    """Compiled Experience Engine.

    Compiles operator-activated library skills into deterministic
    playbooks, and replays them without LLM consultation.
    """

    def __init__(
        self,
        db_path: Path = config.MEMORY_DB_PATH,
        *,
        match_threshold: float = 0.5,
        max_consecutive_failures: int = 2,
        bus: Any = None,
    ) -> None:
        # R11: a physical store, so it records who built it. Production builds
        # exactly one, in `aios/application/memory/bootstrap.py`; before Phase 2
        # `aios/api/deps.py` built a fresh one on every request, invisible to
        # both R11 checks because the cerebellum was never a tracked type.
        record_construction("Cerebellum")
        self.db_path = db_path
        self.match_threshold = match_threshold
        self.max_consecutive_failures = max_consecutive_failures
        self._cache: dict[int, CompiledPlaybook] = {}
        #: Optional observation bus. Absent everywhere it is not wired, exactly
        #: like WorkerFoundry's -- a missing bus must never change behaviour.
        self._bus = bus
        #: Reflexes come ONLY from skills the operator activated in the
        #: institutional library (Phase 2 slice 2.4c-B). Until a gate is
        #: attached, nothing is activated: no reflex compiles or replays. See
        #: `attach_reflex_gate`.
        self._reflex_gate: Any = None

    def attach_bus(self, bus: Any) -> None:
        """Attach the observation bus once.

        The process-wide instance is built in the memory composition root,
        which cannot reach the API layer's bus provider; the API attaches it on
        first use. Never replaces a bus already attached.
        """
        if self._bus is None and bus is not None:
            self._bus = bus

    def attach_reflex_gate(self, gate: Any) -> None:
        """Make reflexes read the same store as recall: the skill library.

        *gate* answers ``active_procedures(principal=...)``: ``{trail_id:
        {"steps": [...], "success_count": n, ...}}`` for every skill the
        operator ACTIVATED in the institutional library for that principal
        (plan Phase 4c-2); ``compilable_procedures()``, the same for every
        principal, each on its own signed activation; and
        ``successes(trail_id)`` for any skill. A playbook replays only if its
        skill is active FOR THE PRINCIPAL ASKING and its steps are exactly the
        activated procedure, and compiling reads only active skills.

        Since slice 2.4c-B there is no other source: a cerebellum with no gate
        compiles and replays nothing. ``bootstrap.py`` always attaches the
        library. Attached once and never removed, so the gate cannot be dropped
        at runtime.
        """
        if self._reflex_gate is None and gate is not None:
            self._reflex_gate = gate

    def activation_backs(self, playbook: "CompiledPlaybook") -> bool:
        """Is *playbook* backed by an operator activation of exactly its steps?

        The live gate in `match` and the retirement tool
        (`tools/retire_legacy_playbooks.py`) both ask this, through this one
        method, so the two can never disagree about which reflexes are backed.
        Without a gate attached nothing is backed. Asked for no one turn, so
        any principal's signed activation backs it; ``match`` asks per
        principal.
        """
        return _backed(playbook, self._activated(compiling=True))

    def _activated(
        self, *, principal: Optional[str] = None, compiling: bool = False
    ) -> dict[int, dict[str, Any]]:
        """Activated procedures by trail id; empty when no gate is attached.

        *principal*'s own (plan Phase 4c-2), or -- *compiling* -- every
        principal's, each on its own signed activation.

        Fails CLOSED: no library, or one that cannot be read, activates
        nothing. A reflex is the one learned behaviour that runs with no model
        in the loop.
        """
        if self._reflex_gate is None:
            return {}
        try:
            raw = (
                self._reflex_gate.compilable_procedures()
                if compiling
                else self._reflex_gate.active_procedures(principal=principal)
            )
        except Exception as exc:  # noqa: BLE001 - unreadable means nothing is active
            logging.getLogger(__name__).warning(
                "reflex gate unreadable; no reflex replays or compiles", exc_info=exc
            )
            return {}
        activated: dict[int, dict[str, Any]] = {}
        for trail_id, entry in raw.items():
            steps = [_parse_step(str(desc)) for desc in entry.get("steps") or []]
            if steps and all(step is not None for step in steps):
                activated[int(trail_id)] = {
                    **entry,
                    "parsed": [step.to_dict() for step in steps if step is not None],
                }
        return activated

    # ------------------------------------------------------------------
    # Compilation
    # ------------------------------------------------------------------

    def try_compile_all(self) -> int:
        """Compile every operator-activated skill that passes the guards.

        Returns the number of newly compiled playbooks.

        While learning is frozen this compiles nothing and returns 0 rather
        than raising. It is a SWEEP -- `get_cerebellum` runs it on every
        request, and `get_skill_memory` depends on that provider -- so a raising
        sweep turned the read-only skills, trails and mirror-snapshot routes into
        503s for the whole emergency (regression from #373).
        """
        if not learning_permitted():
            logging.getLogger(__name__).warning(
                "learning frozen; cerebellum.compile sweep skipped"
            )
            return 0
        return len(self._compile_activated(self._activated(compiling=True)))

    def try_compile_skill(self, skill_id: int) -> Optional[CompiledPlaybook]:
        """Attempt to compile a single skill by id.  Returns the playbook
        if compilation succeeds, else ``None`` -- including while learning is
        frozen, when nothing is compiled (see `try_compile_all`)."""
        if not learning_permitted():
            logging.getLogger(__name__).warning(
                "learning frozen; cerebellum.compile skipped"
            )
            return None
        activated = self._activated(compiling=True)
        if skill_id not in activated:
            return None
        fresh = self._compile_activated({skill_id: activated[skill_id]})
        return fresh[0] if fresh else None

    def _compile_activated(
        self, activated: dict[int, dict[str, Any]]
    ) -> list[CompiledPlaybook]:
        """Compile reflexes from operator-activated library skills.

        The procedure compiled is the one the operator ACTIVATED. Its
        bookkeeping is the library's (slice 2.4c-B), and there is no separate
        failure streak, because an activated skill that keeps failing is
        demoted by organ 43's policy and a demoted skill is not in *activated*.

        A reflex the machine retired comes back ONLY when the operator
        re-activates its skill (operator decision, 2026-09-29). Retiring it
        suspends the skill, so it is not in *activated* until then; earning
        more successes restores nothing. A ``decompiled`` row is one whose
        suspension could not be recorded when it was retired: it blocks its arc
        outright, and this sweep retries the suspension (``_retry_withdrawal``).
        """
        init_memory_db(self.db_path)
        fresh: list[CompiledPlaybook] = []
        with get_connection(self.db_path) as conn:
            for trail_id, entry in sorted(activated.items()):
                # One arc, one live playbook. A RETIRED row never blocks: the
                # library state is the gate, and an activation compiles a
                # fresh reflex. A DECOMPILED row blocks unconditionally.
                statuses = {
                    str(r["status"])
                    for r in conn.execute(
                        "SELECT status FROM compiled_playbooks WHERE skill_id = ? "
                        "AND status IN ('compiled', 'decompiled')",
                        (trail_id,),
                    ).fetchall()
                }
                if "compiled" in statuses:
                    continue
                if "decompiled" in statuses:
                    self._retry_withdrawal(conn, trail_id)
                    continue
                row = {
                    "id": trail_id,
                    "goal_pattern": str(entry.get("goal_pattern") or ""),
                    "steps_json": json.dumps(list(entry.get("steps") or [])),
                    "consecutive_failures": 0,
                    "signature_v2": str(entry.get("signature_v2") or ""),
                }
                pb = self._try_compile_one(row, conn)
                if pb is None:
                    continue
                self._cache[pb.id] = pb
                fresh.append(pb)
                journal(
                    "L4",
                    "compiled",
                    subject_id=pb.id,
                    detail={
                        "skill_id": pb.skill_id,
                        "goal_pattern": pb.goal_pattern[:160],
                        "steps": len(pb.steps),
                        "source": "operator-activated library skill",
                    },
                    conn=conn,
                )
        return fresh

    def _try_compile_one(
        self,
        skill_row: Any,
        conn: Any,
    ) -> Optional[CompiledPlaybook]:
        """Attempt to compile one verified skill row.  Returns None if
        any compilation guard fails."""
        skill_id = int(skill_row["id"])
        goal = str(skill_row["goal_pattern"])
        steps_json = str(skill_row["steps_json"])
        sig_v2 = str(skill_row["signature_v2"] or "")

        # Guard 3: a clean RECENT record, not a clean lifetime. The lifetime
        # form (`failure_count = 0`) was unrecoverable by construction -- the
        # counter only grows -- so a single flake meant an arc could never earn
        # a reflex again no matter how often it went on to succeed. The trust
        # bar is unchanged and still sits upstream: only a `verified` skill
        # (>=3 STRONG successes at >=80%) reaches this code at all.
        if int(skill_row["consecutive_failures"] or 0) > 0:
            return None

        clean_goal = scan_and_redact(goal).scrubbed.strip()
        if not clean_goal:
            return None

        try:
            step_descs: list[str] = json.loads(steps_json)
        except (json.JSONDecodeError, TypeError):
            return None
        if not step_descs or not isinstance(step_descs, list):
            return None

        parsed: list[PlaybookStep] = []
        for desc in step_descs:
            step = _parse_step(str(desc))
            if step is None:
                return None
            parsed.append(step)

        # Compile guard (soundness belt-and-suspenders): only compile a playbook
        # whose every file target is a clean relative ASCII path, so the
        # replay-time conflict guard's free-text residual (a spaced / non-ASCII
        # filename that tokenises ambiguously) can never produce a playbook that
        # replays a stale verdict for a different file.
        if not all(_step_targets_are_clean(step) for step in parsed):
            return None

        steps_data = json.dumps([s.to_dict() for s in parsed], separators=(",", ":"))
        cur = conn.execute(
            """INSERT INTO compiled_playbooks
               (skill_id, goal_pattern, signature_v2, steps_json, status)
               VALUES (?, ?, ?, ?, 'compiled')""",
            (skill_id, clean_goal, sig_v2, steps_data),
        )
        playbook_id = cur.lastrowid
        return CompiledPlaybook(
            id=playbook_id,
            skill_id=skill_id,
            goal_pattern=clean_goal,
            signature_v2=sig_v2,
            steps=parsed,
            compiled_at="",
            replay_count=0,
            consecutive_failures=0,
            status="compiled",
        )

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    def match(
        self, user_message: str, *, principal: Optional[str]
    ) -> Optional[CompiledPlaybook]:
        """Match user message against compiled playbooks.

        Uses deterministic lexical relevance (same algorithm as skill
        recall).  Returns the best match above *match_threshold*, or
        ``None``. Only *principal*'s own activated skills can replay (plan
        Phase 4c-2); another principal's reflex is never a candidate, so it
        cannot make a match ambiguous either.
        """
        self._refresh_cache()
        if not self._cache:
            return None
        activated = self._activated(principal=principal)
        # Plan Phase 5a: only the operator's own words can fire a reflex.
        directive = authored_directive(user_message)
        if not directive:
            return None

        candidates: list[tuple[float, CompiledPlaybook]] = []

        for pb in list(self._cache.values()):
            if pb.status != "compiled":
                continue
            score = relevance(directive, pb.goal_pattern)
            if score < self.match_threshold:
                continue
            if (
                directive_coverage(directive, pb.goal_pattern, pb.steps)
                < DIRECTIVE_COVERAGE
            ):
                # The directive asks for more than this reflex does.
                self._record_decision(
                    "abstained", pb, score, user_message, "directive exceeds goal"
                )
                continue
            if not _backed(pb, activated):
                # Withheld, not retired: the playbook is untouched, and an
                # activation of exactly these steps lets it replay.
                self._record_decision(
                    "abstained",
                    pb,
                    score,
                    user_message,
                    "skill not operator-activated",
                )
                continue
            if _conflicting_targets(user_message, pb.steps):
                # Relevant enough to consider, then DECLINED because the task
                # targets something this playbook was not compiled against.
                # This is abstention, and it is the half of M5 that is
                # otherwise indistinguishable from "nothing matched at all".
                self._record_decision(
                    "abstained", pb, score, user_message, "conflicting targets"
                )
                continue
            candidates.append((score, pb))

        if not candidates:
            return None
        candidates.sort(key=lambda c: c[0], reverse=True)
        best_score, best = candidates[0]
        if len(candidates) > 1 and best_score - candidates[1][0] < AMBIGUITY_MARGIN:
            # Two reflexes fit about equally: guessing which one is not a
            # decision a reflex gets to make. The model answers instead.
            for score, pb in candidates:
                if best_score - score < AMBIGUITY_MARGIN:
                    self._record_decision(
                        "abstained", pb, score, user_message, "ambiguous"
                    )
            return None
        refusal = self._inapplicable(best)
        if refusal is not None:
            # Plan Phase 5b: the skill must pass SkillApplicabilityEngine --
            # scope, tools, the code it touches unchanged since it was
            # verified, an executable plan, and policy. Otherwise the model
            # answers.
            self._record_decision(
                "abstained",
                best,
                best_score,
                user_message,
                f"not applicable: {refusal}",
            )
            if self._stale(refusal):
                self._withdraw_stale(best)
            return None
        self._record_decision("replayed", best, best_score, user_message, "matched")
        return best

    def readiness(self, *, emergency_stop: Any = None) -> list[dict[str, Any]]:
        """Whether each compiled reflex would serve its own request here, now,
        and if not, why. Read-only: nothing is matched, compiled, withdrawn or
        replayed.

        Added 2026-10-29 ("make the daily animal boring"). A reflex stops
        serving silently. A restart under another scope binding, an approval
        recorded in another workspace, replay of approved commands switched off,
        or a changed file the skill touches each leave the playbook compiled,
        and the operator learns of it only when a turn he expected to cost no
        model call calls the model. A changed file is worse: the first turn
        that matches withdraws the reflex, and only his re-activation brings
        it back. This asks the questions :meth:`match` and the replay preflight
        (``ToolAgent._withheld_reflex_step``) ask, with the same helpers, before
        any turn does.
        """
        from aios.core import replay_commands
        from aios.security.gateway import Zone, classify

        self._refresh_cache()
        everyone = self._activated(compiling=True)
        report: list[dict[str, Any]] = []
        for pb in sorted(self._cache.values(), key=lambda p: p.id):
            entry = everyone.get(pb.skill_id) or {}
            principal = entry.get("principal")
            reasons: list[str] = []
            if not entry or not _backed(pb, self._activated(principal=principal)):
                reasons.append(
                    "its skill is not active, or its steps are not the activated ones"
                )
            # Named apart from match's ``refusal``: the mutation catalogue
            # anchors on match's lines, and an anchor must occur exactly once.
            why_not = self._inapplicable(pb)
            if why_not is not None:
                reasons.append(
                    f"stale, and the first matching turn will withdraw it: {why_not}"
                    if self._stale(why_not)
                    else f"not applicable: {why_not}"
                )
            for step in pb.steps:
                if step.tool_name not in ("execute_terminal", "verify"):
                    continue
                command = str(step.args.get("command", ""))
                zone = classify(command).zone
                if zone is Zone.RED:
                    reasons.append(f"`{command}` is RED here, refused even if approved")
                elif zone is Zone.YELLOW and not replay_commands.is_approved_command(
                    command,
                    principal=principal,
                    db_path=self.db_path,
                    emergency_stop=emergency_stop,
                ):
                    reasons.append(
                        f"`{command}` would ask for approval: "
                        + (
                            "replay of approved commands is off"
                            if not config.REPLAY_APPROVED_COMMANDS_ENABLED
                            else "no approval of exactly this command by this "
                            "principal in this workspace, or the stop is engaged"
                        )
                    )
            report.append(
                {
                    "playbook_id": pb.id,
                    "skill_trail": pb.skill_id,
                    "goal": pb.goal_pattern,
                    "principal": principal,
                    "replay_count": pb.replay_count,
                    "ready": not reasons,
                    "reasons": reasons,
                }
            )
        return report

    def _stale(self, refusal: str) -> bool:
        """Whether the library calls this refusal staleness. A library that
        cannot say withdraws nothing: the reflex is refused either way."""
        check = getattr(self._reflex_gate, "is_stale", None)
        try:
            return bool(check(refusal)) if check is not None else False
        except Exception:  # noqa: BLE001 - unknown is not stale
            return False

    def _withdraw_stale(self, playbook: "CompiledPlaybook") -> None:
        """The code this reflex touches moved since it was validated.

        Operator decision, 2026-10-04: re-validation is the operator's act
        only. So a stale reflex is taken out of service like a retired one --
        its skill suspended, its row retired -- and only his re-activation,
        which records the code as it is then, brings it back. Reverting the
        file does not. Best-effort: if the withdrawal fails, the reflex is
        still refused on every match while it is stale.
        """
        try:
            self.decompile(int(playbook.id), reason="stale")
        except Exception:  # noqa: BLE001 - refused regardless; never break match
            logging.getLogger(__name__).warning(
                "stale reflex %s could not be withdrawn", playbook.id, exc_info=True
            )

    def _inapplicable(self, playbook: "CompiledPlaybook") -> Optional[str]:
        """The library's reason this reflex does not apply here, or None.
        No library that can say means it does not apply: fail closed."""
        check = getattr(self._reflex_gate, "reflex_applicability", None)
        if check is None:
            return "no skill library can vouch for it"
        try:
            return check(int(playbook.skill_id))
        except Exception as exc:  # noqa: BLE001 - unreadable refuses
            return f"applicability unreadable: {exc}"

    def _record_decision(
        self,
        decision: str,
        playbook: "CompiledPlaybook",
        score: float,
        user_message: str,
        reason: str,
    ) -> None:
        """Record what the cerebellum did with a playbook. Best-effort.

        An observation must never change whether a replay happens, so every
        failure here is swallowed -- but `test_every_governance_event_can_
        actually_be_appended` exists precisely because that swallowing once hid
        a malformed event for an entire mission.
        """
        if self._bus is None:
            return
        try:
            from aios.core.events import CanonicalEvent, CanonicalEventType, EventPhase

            event_type = (
                CanonicalEventType.CEREBELLUM_REPLAYED
                if decision == "replayed"
                else CanonicalEventType.CEREBELLUM_ABSTAINED
            )
            self._bus.append(
                CanonicalEvent(
                    event_type=event_type.value,
                    phase=EventPhase.REFLEX.value,
                    status=decision,
                    trust="verified",
                    source="aios.core.cerebellum",
                    session_id="cerebellum",
                    payload={
                        "decision": decision,
                        "playbook_id": getattr(playbook, "id", None),
                        "goal_pattern": getattr(playbook, "goal_pattern", ""),
                        "score": round(float(score), 4),
                        "reason": reason,
                    },
                )
            )
        except Exception as exc:  # noqa: BLE001 - never let an observation alter replay
            logging.getLogger(__name__).warning(
                "Failed to record cerebellum decision", exc_info=exc
            )

    # ------------------------------------------------------------------
    # Replay
    # ------------------------------------------------------------------

    def replay(
        self,
        playbook: CompiledPlaybook,
        *,
        dispatch_fn: DispatchFn,
    ) -> Iterator[dict[str, Any]]:
        """Replay a compiled playbook step by step.

        Yields typed event dicts that the SSE stream forwards to the UI.
        Each step is dispatched through the SAME security gateway as
        LLM-proposed actions.

        If any step is blocked, requires approval, or fails execution,
        the replay aborts with a ``cerebellum_abort`` event.  The caller
        should fall through to the LLM loop.

        On full success the caller should emit ``cerebellum_done``.
        """
        for i, step in enumerate(playbook.steps):
            yield {
                "type": "cerebellum_step",
                "tool": step.tool_name,
                "step_index": i,
                "step_count": len(playbook.steps),
                "args": step.args,
            }

            if step.tool_name in _CONFIRM_ONLY_TOOLS:
                outcome = (
                    self._confirm_edit(step)
                    if step.tool_name == "edit_file"
                    else self._confirm_write(step)
                )
                if not outcome.confirmed:
                    detail = outcome.detail
                    # Stage 2: the target may simply not exist yet. If a human
                    # approved exactly these bytes at exactly this path, the
                    # write can be re-performed rather than abandoned. The
                    # decision is checked by the DISPATCHER, not here -- this
                    # only supplies the bytes, so the authorisation stays on the
                    # one path that also does scope, credentials, snapshot and
                    # audit.
                    args = self._write_args_if_replayable(step, outcome)
                    if args is not None:
                        output, status, failed = dispatch_fn(step.tool_name, args)
                        if status not in ("blocked", "approval") and not failed:
                            yield {
                                "type": "cerebellum_step_done",
                                "tool": step.tool_name,
                                "step_index": i,
                                "output": (output or "")[:200],
                            }
                            continue
                        detail = (output or detail)[:200]

                    # ABSTAIN -- but how permanently depends on WHY.
                    #
                    # A playbook naming no target, a credential path, or
                    # somewhere outside the sandbox can never work: retire it
                    # now. A target that is merely absent or holds different
                    # bytes is a fact about today, and the same playbook may fit
                    # tomorrow. Retiring one of those throws away something that
                    # took >=3 STRONG verified successes to earn, and it cannot
                    # come back without the skill being re-promoted from
                    # scratch.
                    #
                    # Transient abstentions instead count toward
                    # `max_consecutive_failures`, so a playbook that never fits
                    # is still retired -- just after evidence rather than on the
                    # first mismatch. A successful replay resets the count.
                    if outcome.permanent:
                        self.decompile(playbook.id)
                    else:
                        self._record_replay_failure(playbook.id)
                    yield {
                        "type": "cerebellum_abort",
                        "step_index": i,
                        "reason": "abstained",
                        "tool": step.tool_name,
                        "output": detail,
                        "permanent": outcome.permanent,
                    }
                    return
                yield {
                    "type": "cerebellum_step_done",
                    "tool": step.tool_name,
                    "step_index": i,
                    "output": outcome.detail,
                }
                continue

            output, status, failed = dispatch_fn(step.tool_name, step.args)

            if status in ("blocked", "approval"):
                withheld = status == "approval" and str(output or "").startswith(
                    REFLEX_AUTHORITY_WITHHELD
                )
                # A step withheld for want of a human approval says nothing
                # about the playbook. Counting it as a failure would decompile
                # every reflex with a YELLOW step the second time it matched,
                # destroying exactly the reflexes approval provenance is meant
                # to re-authorise. A step whose sandbox could not launch says
                # nothing either: two outages would otherwise retire a reflex
                # that took three STRONG verified successes to earn.
                unlaunched = not_launched(status, output)
                if not withheld and not unlaunched:
                    self._record_replay_failure(playbook.id)
                abort: dict[str, Any] = {
                    "type": "cerebellum_abort",
                    "step_index": i,
                    "reason": status,
                    "tool": step.tool_name,
                }
                if withheld:
                    abort["control"] = REFLEX_AUTHORITY_CONTROL
                    abort["command"] = str(step.args.get("command", ""))
                    abort["output"] = str(output)[:200]
                elif unlaunched:
                    abort["control"] = SANDBOX_UNAVAILABLE_CONTROL
                    abort["output"] = str(output)[:200]
                yield abort
                return

            if failed:
                # A replayed step that RAN and failed is observed harm: plan
                # Phase 6d takes the reflex out of service on the first one.
                self._record_replay_failure(playbook.id, harm=True)
                yield {
                    "type": "cerebellum_abort",
                    "step_index": i,
                    "reason": "execution_failed",
                    "tool": step.tool_name,
                    "output": (output or "")[:200],
                }
                return

            yield {
                "type": "cerebellum_step_done",
                "tool": step.tool_name,
                "step_index": i,
                "output": (output or "")[:200],
            }

        self._record_replay_success(playbook.id)

    # ------------------------------------------------------------------
    # Confirm-only steps (learning loop, stage 1)
    # ------------------------------------------------------------------

    def _confirm_write(self, step: PlaybookStep) -> WriteConfirmation:
        """Is the file this step would have written ALREADY exactly right?

        Stage 1 replays a write as a no-op check and nothing else:

            target exists AND digest matches -> success, no write
            target missing OR digest differs -> abstain, decompile

        It can only confirm what is already correct, which is what makes it
        safe by construction rather than by care. The value is real even so:
        today a workflow containing any `create_file` is entirely uncompilable,
        so the whole playbook is discarded and every step re-runs through the
        LLM. This makes those playbooks usable with the write step as a
        verified no-op.

        Read against the same scope root the gateway enforces, so a step can
        never confirm a file outside the sandbox -- it does not get to widen
        its own reach just because it is only reading.
        """
        filepath = str(step.args.get("filepath", ""))
        expected = str(step.args.get("content_sha256", ""))
        if not filepath or not expected:
            return WriteConfirmation(
                False, "step carries no target or no digest", permanent=True
            )

        # Scope is not sufficient, and a digest check is exactly why. `.env`
        # sits INSIDE the sandbox, so `is_path_in_scope` says yes; comparing a
        # supplied digest against its bytes is then a content ORACLE -- an
        # attacker who can propose digests confirms guessed credential content
        # byte-for-byte without ever reading it out. Every module that gates on
        # scope must also gate on credentials; see
        # tests/test_credential_denylist.py, which enforces exactly this pairing.
        # Imported here, not at module scope: `aios.policy.__init__` pulls in
        # the kernel, which reaches `aios.api.deps`, which imports this module.
        # A module-level import is a circular import, not a style preference.
        from aios.policy.credential_paths import is_credential_path, refusal_reason

        if is_credential_path(filepath):
            return WriteConfirmation(False, refusal_reason(filepath), permanent=True)

        # ONE derivation, not a second copy. `config.SCOPE_ROOTS` is the
        # process-start default; `is_path_in_scope` reads the LIVE, re-declarable
        # authority. Deriving containment from the former while the executor uses
        # the latter is exactly the drift that was a real escape (see
        # `ScopeLockAuthority._default_base`), so this asks the same function the
        # gateway asks rather than reimplementing it.
        verdict = is_path_in_scope(filepath)
        if not verdict.in_scope:
            return WriteConfirmation(
                False, "target resolves outside the sandbox", permanent=True
            )
        target = Path(verdict.resolved)

        if not target.is_file():
            return WriteConfirmation(False, f"{filepath} does not exist", missing=True)
        try:
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError as exc:
            return WriteConfirmation(False, f"{filepath} could not be read: {exc}")

        if actual != expected:
            return WriteConfirmation(
                False, f"{filepath} exists but its content differs"
            )
        return WriteConfirmation(True, f"{filepath} already matches (no write)")

    def _confirm_edit(self, step: PlaybookStep) -> WriteConfirmation:
        """Has this edit ALREADY been applied to this file?

        `edit_file` already has the notion built in: an edit whose replacement
        is present and whose original is gone has nothing left to do. That is
        the same idempotence `_confirm_write` relies on for creates, expressed
        for a transformation instead of a whole file.

        The three states, and what each means for a replay:

            new present, old absent  -> already applied, confirm with no write
            old present              -> applicable, and `missing` marks it so
            neither present          -> the file is not in a state this edit
                                        describes; abstain

        Guarded exactly like `_confirm_write`, and for the same reasons: a
        credential path is refused before anything is read, because comparing
        snippets against `.env` is a content oracle whether the comparison is
        whole-file or partial; and containment is asked of the LIVE scope
        authority rather than re-derived here.
        """
        filepath = str(step.args.get("filepath", ""))
        old_digest = str(step.args.get("old_sha256", ""))
        new_digest = str(step.args.get("new_sha256", ""))
        if not filepath or not old_digest or not new_digest:
            return WriteConfirmation(
                False, "step carries no target or no transformation", permanent=True
            )

        from aios.policy.credential_paths import is_credential_path, refusal_reason

        if is_credential_path(filepath):
            return WriteConfirmation(False, refusal_reason(filepath), permanent=True)

        verdict = is_path_in_scope(filepath)
        if not verdict.in_scope:
            return WriteConfirmation(
                False, "target resolves outside the sandbox", permanent=True
            )
        target = Path(verdict.resolved)
        if not target.is_file():
            return WriteConfirmation(False, f"{filepath} does not exist")

        old_string = load_write_content(old_digest, db_path=self.db_path)
        new_string = load_write_content(new_digest, db_path=self.db_path)
        if old_string is None or new_string is None:
            # Never stored, or refused for carrying secrets. Without the
            # snippets there is nothing to compare, let alone apply.
            return WriteConfirmation(
                False, f"the recorded edit for {filepath} is not available"
            )

        try:
            current = target.read_text(encoding="utf-8")
        except OSError as exc:
            return WriteConfirmation(False, f"{filepath} could not be read: {exc}")

        old_text = old_string.decode("utf-8", errors="strict")
        new_text = new_string.decode("utf-8", errors="strict")

        if old_text not in current and new_text in current:
            return WriteConfirmation(
                True, f"{filepath} already carries this edit (no write)"
            )
        if old_text in current:
            # `missing` reads oddly for an edit and is deliberate: it is the
            # flag the replay path uses for "this is applicable", and one flag
            # with one meaning beats two that must be kept in step.
            return WriteConfirmation(
                False, f"{filepath} still carries the original snippet", missing=True
            )
        return WriteConfirmation(False, f"{filepath} matches neither side of this edit")

    def _write_args_if_replayable(
        self, step: PlaybookStep, outcome: "WriteConfirmation"
    ) -> Optional[dict[str, Any]]:
        """Bytes for a replayable write, or None to abstain.

        Returns arguments ONLY when the target does not exist. `create_file`
        refuses to overwrite, so a file that exists with different content
        cannot be repaired here -- that needs `edit_file`, which is not in
        scope. Abstaining is the honest outcome rather than forcing a write the
        handler would refuse anyway.

        This does not decide authorisation. It supplies content and lets the
        dispatcher check whether a human approved exactly these bytes at
        exactly this path, so that check lives on the same path as scope lock,
        the credential denylist, the snapshot and the audit entry.
        """
        if not config.REPLAY_APPROVED_WRITES_ENABLED:
            return None
        if outcome.permanent or not outcome.missing:
            return None

        filepath = str(step.args.get("filepath", ""))
        if not filepath:
            return None

        if step.tool_name == "edit_file":
            old_digest = str(step.args.get("old_sha256", ""))
            new_digest = str(step.args.get("new_sha256", ""))
            old_blob = load_write_content(old_digest, db_path=self.db_path)
            new_blob = load_write_content(new_digest, db_path=self.db_path)
            if old_blob is None or new_blob is None:
                return None
            return {
                "filepath": filepath,
                "old_string": old_blob.decode("utf-8", errors="strict"),
                "new_string": new_blob.decode("utf-8", errors="strict"),
                "old_sha256": old_digest,
                "new_sha256": new_digest,
            }

        digest = str(step.args.get("content_sha256", ""))
        if not digest:
            return None

        content = load_write_content(digest, db_path=self.db_path)
        if content is None:
            # Never stored, or refused because it carried secrets. Either way
            # there is nothing to replay and stage 1 behaviour stands.
            return None

        return {
            "filepath": filepath,
            "content": content.decode("utf-8", errors="strict"),
            "content_sha256": digest,
        }

    def _successes(self, skill_id: int) -> Optional[int]:
        """The library's success count for *skill_id*, the retire rule's mark.

        ``None`` (stored as NULL) when it cannot be read, which blocks a
        recompile until it can: the rule fails closed.
        """
        if self._reflex_gate is None:
            return None
        try:
            count = self._reflex_gate.successes(int(skill_id))
        except Exception as exc:  # noqa: BLE001 - unreadable blocks, never grants
            logging.getLogger(__name__).warning(
                "skill library unreadable; decompiled reflex blocked", exc_info=exc
            )
            return None
        return None if count is None else int(count)

    def _withdraw_source(self, trail_id: int) -> bool:
        """Suspend the library skill behind a reflex the machine retired.

        True when the skill is out of ``active`` -- now, or already. Never
        raises: False keeps the row ``decompiled``, which blocks its arc.
        """
        withdraw = getattr(self._reflex_gate, "withdraw_reflex_source", None)
        if withdraw is None:
            return False
        try:
            return bool(withdraw(int(trail_id)))
        except Exception as exc:  # noqa: BLE001 - a failure blocks, never grants
            logging.getLogger(__name__).warning(
                "could not suspend the skill behind retired reflex trail %s",
                trail_id,
                exc_info=exc,
            )
            return False

    def _take_out_of_service(
        self, conn: Any, playbook_id: int, reason: str, **detail: Any
    ) -> str:
        """Retire a reflex the machine gave up on; return the status it got.

        Operator decision, 2026-09-29: such a reflex returns only by the
        operator's re-activation. So its skill is suspended in the library
        (active -> suspended, a withdrawal the emergency stop allows) and the
        row is ``retired``, which blocks nothing: the library state is the
        gate. If the suspension cannot be recorded the row stays
        ``decompiled``, which blocks its arc until a later sweep suspends it.
        """
        row = conn.execute(
            "SELECT skill_id FROM compiled_playbooks WHERE id = ?", (playbook_id,)
        ).fetchone()
        withdrawn = row is not None and self._withdraw_source(int(row["skill_id"]))
        status = "retired" if withdrawn else "decompiled"
        conn.execute(
            """UPDATE compiled_playbooks
               SET status = ?,
                   updated_at = CURRENT_TIMESTAMP,
                   decompiled_at_successes = ?,
                   retired_reason = ?
               WHERE id = ?""",
            (
                status,
                self._successes_of_playbook(conn, playbook_id),
                f"{reason}; skill suspended, returns only by operator re-activation"
                if withdrawn
                else None,
                playbook_id,
            ),
        )
        journal(
            "L5",
            "decompiled",
            subject_id=playbook_id,
            detail={"reason": reason, "skill_suspended": withdrawn, **detail},
            conn=conn,
        )
        pb = self._cache.get(playbook_id)
        if pb is not None:
            pb.status = status
        return status

    def _retry_withdrawal(self, conn: Any, trail_id: int) -> None:
        """A decompiled row whose skill is still active: suspend it now."""
        if not self._withdraw_source(trail_id):
            return
        conn.execute(
            """UPDATE compiled_playbooks
               SET status = 'retired',
                   updated_at = CURRENT_TIMESTAMP,
                   retired_reason = ?
               WHERE skill_id = ? AND status = 'decompiled'""",
            (
                "decompiled earlier; skill suspended now, returns only by "
                "operator re-activation",
                trail_id,
            ),
        )
        journal(
            "L5",
            "decompiled",
            subject_id=trail_id,
            detail={"reason": "suspension retried", "skill_suspended": True},
            conn=conn,
        )

    def _successes_of_playbook(self, conn: Any, playbook_id: int) -> Optional[int]:
        row = conn.execute(
            "SELECT skill_id FROM compiled_playbooks WHERE id = ?", (playbook_id,)
        ).fetchone()
        return None if row is None else self._successes(int(row["skill_id"]))

    def decompile(self, playbook_id: int, reason: str = "explicit") -> None:
        """Retire one playbook immediately, without waiting for a threshold.

        Distinct from `_record_replay_failure`, which counts toward
        `max_consecutive_failures`: a PERMANENT abstention retires at once, and
        so does a stale one (``_withdraw_stale``). Either way the reflex returns
        only by the operator's re-activation (``_take_out_of_service``).
        """
        if not learning_permitted():
            # The stop freezes learned state: a replay the stop refused is not
            # evidence about the playbook, and nothing about it moves until
            # the operator clears the latch.
            logging.getLogger(__name__).warning(
                "learning frozen; cerebellum.decompile skipped"
            )
            return
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            self._take_out_of_service(conn, playbook_id, reason)

    # ------------------------------------------------------------------
    # Replay bookkeeping
    # ------------------------------------------------------------------

    def _record_replay_success(self, playbook_id: int) -> None:
        if not learning_permitted():
            # The stop freezes learned state: a replay the stop refused is not
            # evidence about the playbook, and nothing about it moves until
            # the operator clears the latch.
            logging.getLogger(__name__).warning(
                "learning frozen; cerebellum.record_replay_success skipped"
            )
            return
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            conn.execute(
                """UPDATE compiled_playbooks
                   SET replay_count = replay_count + 1,
                       consecutive_failures = 0,
                       updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (playbook_id,),
            )
            journal("L5", "replayed", subject_id=playbook_id, conn=conn)
        pb = self._cache.get(playbook_id)
        if pb is not None:
            pb.replay_count += 1
            pb.consecutive_failures = 0

    def _record_replay_failure(self, playbook_id: int, *, harm: bool = False) -> None:
        """Count a replay that did not complete.

        *harm* -- a replayed step that ran and failed -- takes the reflex out of
        service at once (plan Phase 6d, threat T13: "first observed harm"). The
        model answers instead, at the cost of one call, and only the operator's
        re-activation brings it back. An abstention or a block is not harm: the
        reflex did not fit here, and it still retires after
        ``max_consecutive_failures`` of those in a row.
        """
        if not learning_permitted():
            # The stop freezes learned state: a replay the stop refused is not
            # evidence about the playbook, and nothing about it moves until
            # the operator clears the latch.
            logging.getLogger(__name__).warning(
                "learning frozen; cerebellum.record_replay_failure skipped"
            )
            return
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            conn.execute(
                """UPDATE compiled_playbooks
                   SET consecutive_failures = consecutive_failures + 1,
                       updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (playbook_id,),
            )
            row = conn.execute(
                "SELECT consecutive_failures FROM compiled_playbooks WHERE id = ?",
                (playbook_id,),
            ).fetchone()
            if row and harm:
                self._take_out_of_service(
                    conn,
                    playbook_id,
                    "first observed harm: a replayed step ran and failed",
                    threshold=1,
                )
                return
            if (
                row
                and int(row["consecutive_failures"]) >= self.max_consecutive_failures
            ):
                self._take_out_of_service(
                    conn,
                    playbook_id,
                    "consecutive replay failures",
                    threshold=self.max_consecutive_failures,
                )
                return
        pb = self._cache.get(playbook_id)
        if pb is not None:
            pb.consecutive_failures += 1

    def invalidate_for_skill(self, skill_id: int) -> bool:
        """Retire every live playbook for *skill_id*; True if any was live.

        The same machine retirement as ``decompile``: the skill is suspended
        and each row retired, so a reflex comes back only by the operator's
        re-activation (operator decision, 2026-09-29); an unrecordable
        suspension leaves the row ``decompiled``, which blocks.
        """
        if not learning_permitted():
            # The stop freezes learned state: a replay the stop refused is not
            # evidence about the playbook, and nothing about it moves until
            # the operator clears the latch.
            logging.getLogger(__name__).warning(
                "learning frozen; cerebellum.invalidate_for_skill skipped"
            )
            return False
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            live = [
                int(row["id"])
                for row in conn.execute(
                    "SELECT id FROM compiled_playbooks "
                    "WHERE skill_id = ? AND status = 'compiled'",
                    (skill_id,),
                ).fetchall()
            ]
            for playbook_id in live:
                self._take_out_of_service(conn, playbook_id, "source skill demoted")
        if live:
            self._refresh_cache()
            return True
        return False

    # ------------------------------------------------------------------
    # Cache
    # ------------------------------------------------------------------

    def _refresh_cache(self) -> None:
        """Load compiled playbooks from DB into memory cache."""
        init_memory_db(self.db_path)
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT id, skill_id, goal_pattern, signature_v2,
                          steps_json, compiled_at, replay_count,
                          consecutive_failures, status
                   FROM compiled_playbooks
                   WHERE status = 'compiled'"""
            ).fetchall()
        # Built aside and swapped in whole. The cerebellum is one process-wide
        # instance shared by concurrent requests; clearing and refilling in
        # place let a concurrent `match` iterate a dict that was changing size,
        # which raises -- and every caller treats a raising match as "no
        # reflex", so the failure would have been silent.
        cache: dict[int, CompiledPlaybook] = {}
        for row in rows:
            try:
                steps_data = json.loads(row["steps_json"])
                steps = [PlaybookStep.from_dict(s) for s in steps_data]
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
            cache[row["id"]] = CompiledPlaybook(
                id=row["id"],
                skill_id=row["skill_id"],
                goal_pattern=row["goal_pattern"],
                signature_v2=row["signature_v2"] or "",
                steps=steps,
                compiled_at=row["compiled_at"] or "",
                replay_count=row["replay_count"],
                consecutive_failures=row["consecutive_failures"],
                status=row["status"],
            )
        self._cache = cache

    # ------------------------------------------------------------------
    # Observability
    # ------------------------------------------------------------------

    def compiled_count(self) -> int:
        """Return the number of active compiled playbooks."""
        self._refresh_cache()
        return len(self._cache)

    def playbook_map(self) -> list[dict[str, Any]]:
        """Observable map of all compiled playbooks (for HUD/debugging)."""
        self._refresh_cache()
        return [
            {
                "id": pb.id,
                "skill_id": pb.skill_id,
                "goal_pattern": pb.goal_pattern,
                "step_count": len(pb.steps),
                "steps": [s.to_dict() for s in pb.steps],
                "replay_count": pb.replay_count,
                "consecutive_failures": pb.consecutive_failures,
                "status": pb.status,
            }
            for pb in list(self._cache.values())
        ]
