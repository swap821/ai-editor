"""GAGOS's brains on the operator's own plans, for the counter (2026-11-03).

The operator chose, for the counter where he talks to GAGOS: "connect codex
models to counter also and C" -- Claude through Claude Code on his Pro plan
(option C) and the GPT models through Codex on his OpenAI plan. No API key: the
two command-line tools he is signed in to are the transport.

One client, :class:`PlanCliClient`, behind one router provider (``plan``). A
``claude-*`` model goes to ``claude -p``, a ``gpt-*`` model to ``codex exec``,
each sealed as GAGOS's workshop already runs them: no tools of their own, no
session kept, none of his MCP servers or plugins, in an empty directory. What
leaves the machine passes the same :class:`PrivacyFilter` every cloud client
applies, and every call is recorded through :func:`model_calls.observe`.

The agent's tools are offered as text and answered through each tool's
structured output (``--json-schema`` / ``--output-schema``): the model fills
``content`` and, to act, ``tool_calls`` with each call's arguments as a JSON
string. Nothing the model asks for runs here; the agent loop and its gates
decide, as for every provider. A call whose arguments cannot be read reaches
the loop marked ``unreadable``, and is answered ``[NOT RUN]``.

Not streamed: :meth:`PlanCliClient.stream_chat` yields the whole answer once.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from functools import partial
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Sequence

from aios import config
from aios.application.models.privacy_audit import PrivacyAuditTracker
from aios.core import model_calls
from aios.core.llm import LLMError
from aios.core.privacy_filter import PrivacyFilter, scrub_exception

logger = logging.getLogger(__name__)

#: Codex features that let a session act, all switched off: it judges or
#: answers the text it is given, nothing more (Codex's review of #566: a
#: read-only sandbox still ran shell commands and his MCP servers).
CODEX_ACTING_FEATURES = (
    "shell_tool",
    "unified_exec",
    "unified_exec_tty",
    "apps",
    "plugins",
    "remote_plugin",
    "browser_use",
    "browser_use_external",
    "in_app_browser",
    "skill_search",
    "tool_suggest",
)

#: Claude Code, asked so it cannot act: one answer as JSON, no tools, nothing
#: remembered, no MCP servers. The counter's plan client and the workshop's
#: reviewer launch it with exactly these (2026-11-04: each wrote its own copy).
CLAUDE_SEALED: tuple[str, ...] = (
    "-p",
    "--output-format",
    "json",
    "--tools",
    "",
    "--no-session-persistence",
    "--strict-mcp-config",
)

#: What the name of a Claude model carries when it answers from the internet. Such a
#: model is only ever chosen outright: :meth:`PlanCliClient.models`, which the router
#: ranks, does not list it.
WEB = "+web"
#: Claude Code as GAGOS's reader of the web (2026-12-27; ``web_reader.py``), every
#: event of the session on record; ``--safe-mode`` leaves out the operator's plugins,
#: hooks and instructions. Its caller adds ``--tools``: the search, which runs at
#: Anthropic, or none.
CLAUDE_READER: tuple[str, ...] = (
    "-p",
    "--output-format",
    "stream-json",
    "--verbose",
    "--safe-mode",
    "--no-session-persistence",
    "--strict-mcp-config",
)
#: For one session of it. A search takes about 14, an answer 6 to 8.
_WEB_SECONDS = 90.0

#: Codex, asked so it cannot act: a read-only sandbox, nothing kept, none of the
#: operator's config or rules, every feature that acts turned off. Shared the
#: same way as :data:`CLAUDE_SEALED`.
CODEX_SEALED: tuple[str, ...] = (
    "exec",
    "-s",
    "read-only",
    "--skip-git-repo-check",
    "--ephemeral",
    "--ignore-user-config",
    "--ignore-rules",
    *(arg for feature in CODEX_ACTING_FEATURES for arg in ("--disable", feature)),
)

#: Claude Code as one of GAGOS's mission workers (2026-11-15, the operator: "624
#: utilize also as per GAGOS"): file tools inside its own directory, a masked
#: copy of GAGOS's code, and no other tool but GAGOS's own MCP server (its
#: sandboxed ``run_tests``); no shell, no web, nothing remembered, none of the
#: operator's MCP servers. The one other way GAGOS launches Claude Code, kept
#: here beside :data:`CLAUDE_SEALED` so both stay one derivation each.
CLAUDE_AGENT: tuple[str, ...] = (
    "-p",
    "--output-format",
    "json",
    "--tools",
    "Read,Grep,Glob,Edit,Write",
    "--permission-mode",
    "acceptEdits",
    "--no-session-persistence",
    "--strict-mcp-config",
)
#: The one MCP tool an agent may call: GAGOS's sandboxed test run.
AGENT_RUN_TESTS = "mcp__gagos__run_tests"

#: Features beyond :data:`CODEX_ACTING_FEATURES` that act, all off for a Codex
#: agent. ``code_mode_host`` stays on: in codex-cli 0.166 every tool, MCP's
#: included, runs through it (2026-12-07: with it off, ``run_tests`` answered
#: "code-mode host is disabled").
CODEX_AGENT_EXTRA_OFF = (
    "multi_agent",
    "image_generation",
    "goals",
    "view_image",
    "computer_use",
    "hooks",
    "sleep_tool",
    "memories",
    "workspace_dependencies",
)
#: Codex as one of GAGOS's mission workers (2026-12-08, the operator: "work on
#: codex models as agent just like claude code"): workspace-write with the
#: temporary folders excluded (writable by default), the Windows sandbox that
#: ``--ignore-user-config`` would otherwise drop, no web, no sub-agents, GAGOS's
#: MCP tools approved, nothing kept. Its own file tool and its sub-agents are
#: taken away by :func:`codex_agent_catalog`; GAGOS's MCP server
#: (``--files``) gives it file tools confined to its copy instead.
CODEX_AGENT: tuple[str, ...] = (
    "exec",
    "-s",
    "workspace-write",
    "--skip-git-repo-check",
    "--ephemeral",
    "--ignore-user-config",
    "--ignore-rules",
    *(
        arg
        for feature in (*CODEX_ACTING_FEATURES, *CODEX_AGENT_EXTRA_OFF)
        for arg in ("--disable", feature)
    ),
    "-c",
    'web_search="disabled"',
    "-c",
    'windows.sandbox="unelevated"',
    "-c",
    "sandbox_workspace_write.exclude_tmpdir_env_var=true",
    "-c",
    "sandbox_workspace_write.exclude_slash_tmp=true",
    "-c",
    "agents.max_depth=0",
    "-c",
    'mcp_servers.gagos.default_tools_approval_mode="approve"',
)
#: What each model's catalog entry must say for a Codex agent: no
#: ``apply_patch`` (it checks a patch against a file outside the workspace
#: before refusing to write it, and tells the model what it found) and no
#: sub-agents (``spawn_agent`` stayed offered with ``multi_agent`` disabled
#: and ``agents.max_depth=0``: measured 2026-12-08, codex-cli 0.166.0).
CODEX_AGENT_CATALOG = {"apply_patch_tool_type": None, "multi_agent_version": None}
#: What a Codex agent's session may never hold, judged from its own events: a
#: shell command, a native file change, a web search, a sub-agent, an image.
CODEX_AGENT_BREAKS = frozenset(
    {
        "command_execution",
        "file_change",
        "web_search",
        "collab_tool_call",
        "image_generation",
    }
)

#: The answer every tool-offering call is held to: what to say, and the tools
#: to call with their arguments as a JSON object in a string (a free-form
#: object is not allowed by strict structured output).
TURN_SCHEMA = {
    "type": "object",
    "properties": {
        "content": {"type": "string"},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "arguments_json": {"type": "string"},
                },
                "required": ["name", "arguments_json"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["content", "tool_calls"],
    "additionalProperties": False,
}


def without_our_keys() -> dict[str, str]:
    """What a plan tool is started with. It signs in with the operator's own login and
    needs none of GAGOS's keys; until 2026-12-27 it inherited every one."""
    from aios.operations.keystore import LOCAL_ONLY, NAMES

    ours = {*NAMES, *LOCAL_ONLY}
    return {name: value for name, value in os.environ.items() if name not in ours}


def claude_executable() -> Optional[str]:
    """The real Claude Code binary, never an npm .cmd shim: cmd.exe would mangle
    a JSON schema argument."""
    found = shutil.which("claude")
    if found and found.lower().endswith((".cmd", ".bat")):
        native = (
            Path(found).parent
            / "node_modules"
            / "@anthropic-ai"
            / "claude-code"
            / "bin"
            / "claude.exe"
        )
        return str(native) if native.is_file() else None
    return found


def codex_executable() -> Optional[str]:
    """The real Codex binary; a .cmd or .bat shim is refused, as for Claude Code:
    cmd.exe would re-read its arguments."""
    found = shutil.which("codex")
    if found and found.lower().endswith((".cmd", ".bat")):
        return None
    return found


def family(model: str) -> str:
    """Which tool serves *model*: ``claude`` or ``codex``."""
    if model.startswith("claude-"):
        return "claude"
    if model.startswith("gpt-"):
        return "codex"
    raise LLMError(f"no plan serves the model '{model}'")


def _transcript(
    messages: Sequence[dict[str, Any]], tools: Optional[Sequence[dict[str, Any]]]
) -> tuple[str, str]:
    """``(system, prompt)``: the conversation as one prompt, the agent's tools
    described when offered."""
    system: list[str] = []
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role")
        content = str(msg.get("content") or "")
        if role == "system":
            if content.strip():
                system.append(content)
        elif role == "user":
            lines += ["### The operator", content, ""]
        elif role == "assistant":
            lines += ["### You (earlier)", content]
            for call in msg.get("tool_calls") or []:
                fn = call.get("function", {}) if isinstance(call, dict) else {}
                args = fn.get("arguments")
                if not isinstance(args, str):
                    args = json.dumps(args or {}, sort_keys=True)
                lines.append(f"[you called the tool {fn.get('name', '')} with {args}]")
            lines.append("")
        elif role == "tool":
            lines += ["### A tool's result", content, ""]
    if tools:
        lines += [
            "### Tools you may call",
            "To call a tool, list it in tool_calls with its arguments as one JSON "
            "object in arguments_json; leave tool_calls empty when you answer. "
            "Nothing runs until the system's own gates allow it.",
        ]
        for tool in tools:
            fn = tool.get("function", {}) if isinstance(tool, dict) else {}
            lines.append(
                f"- {fn.get('name', '')}: {fn.get('description', '')} "
                f"Parameters: {json.dumps(fn.get('parameters') or {}, sort_keys=True)}"
            )
        lines.append("")
    lines.append("### Your reply")
    return "\n\n".join(system), "\n".join(lines)


#: Why an offered tool's call is not run: the agent loop answers it with this
#: as a ``[NOT RUN]`` result, so the model can call it again.
UNREADABLE_ARGUMENTS = "its arguments_json is not one JSON object"


def _turn(answer: Any, tools: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The agent's message from a structured answer. A call to a tool not
    offered is dropped.

    A call to an offered tool whose arguments are not a JSON object is kept,
    marked ``unreadable``, so the agent loop answers it with ``[NOT RUN]``
    instead of ending the turn on the reply's text. Before 2026-11-23 it was
    dropped silently: organ 44's cohort saw a plan brain announce a test file
    no call ever created. Raw newlines inside a JSON string, the usual shape of
    a file body written unescaped, are read as the newlines they are."""
    if not isinstance(answer, dict):
        raise LLMError("the plan model gave no structured answer")
    offered = {
        str((t.get("function") or {}).get("name", ""))
        for t in tools
        if isinstance(t, dict)
    }
    calls: list[dict[str, Any]] = []
    for i, call in enumerate(answer.get("tool_calls") or []):
        if not isinstance(call, dict) or call.get("name") not in offered:
            continue
        try:
            args = json.loads(call.get("arguments_json") or "{}", strict=False)
        except (ValueError, TypeError):
            args = None
        entry: dict[str, Any] = {
            "id": f"plan_{i}",
            "function": {
                "name": call["name"],
                "arguments": args if isinstance(args, dict) else {},
            },
        }
        if not isinstance(args, dict):
            entry["unreadable"] = UNREADABLE_ARGUMENTS
        calls.append(entry)
    result: dict[str, Any] = {
        "role": "assistant",
        "content": str(answer.get("content") or ""),
    }
    if calls:
        result["tool_calls"] = calls
    if not result["content"] and not calls:
        raise LLMError("the plan model's answer was empty")
    return result


class PlanCliClient:
    """A chat client (``complete``/``chat``/``stream_chat``) over the operator's
    plans: Claude through Claude Code, GPT through Codex."""

    def __init__(
        self,
        *,
        claude_models: Sequence[str] = (),
        codex_models: Sequence[str] = (),
        timeout_s: float = 300,
        codex_effort: str = "medium",
        privacy_audit_tracker: Optional[PrivacyAuditTracker] = None,
        run: Callable[..., Any] = subprocess.run,
        claude: Optional[str] = None,
        codex: Optional[str] = None,
        identifiers_shown: bool = False,
    ) -> None:
        """*identifiers_shown*: GAGOS's workshop sending its own tracked code
        (the operator's decision of 2026-11-11; see :class:`PrivacyFilter`).
        The counter, which carries his words, keeps the full filter, except
        that the result of its file tools (a read, a listing, a write's diff) on
        a path inside GAGOS's scope roots reaches his plans with keys, credentials, paths and high-entropy runs still masked
        (his decision of 2026-11-22; ``scope_files_shown``). Every other
        provider's client keeps the whole-file redaction."""
        self.claude = claude if claude is not None else claude_executable()
        self.codex = codex if codex is not None else codex_executable()
        # A plan whose tool is not installed offers nothing.
        self.claude_models = tuple(claude_models) if self.claude else ()
        self.codex_models = tuple(codex_models) if self.codex else ()
        self.timeout_s = timeout_s
        self.codex_effort = codex_effort
        self._run = run
        self._privacy_filter = PrivacyFilter(
            identifiers_shown=identifiers_shown, scope_files_shown=True
        )
        self._code_filter = PrivacyFilter(
            identifiers_shown=True, scope_files_shown=True
        )
        self._privacy_audit_tracker = privacy_audit_tracker
        # The configured default, offered or not: a missing tool is said by
        # name when the model is asked for, not as an empty model (CI, 11-03).
        self.model = (tuple(claude_models) + tuple(codex_models) + ("",))[0]

    def models(self) -> tuple[str, ...]:
        return self.claude_models + self.codex_models

    def serves(self, model: str) -> bool:
        """Whether *model* can be chosen outright: one of :meth:`models`, or a Claude
        model as the reader of the web."""
        name = model.removesuffix(WEB)
        return name in (self.models() if name == model else self.claude_models)

    def web_session(
        self, rules: str, prompt: str, form: dict[str, Any], tool: str, *, model: str
    ) -> Any:
        """One sealed session of *model* for the reader of the web (``web_reader.py``),
        with the search in its hands or nothing. What it is told passes the filter
        here, whoever calls."""
        safe = self._filtered_for_egress(
            [{"role": "system", "content": rules}, {"role": "user", "content": prompt}]
        )
        told, asked = (str(message["content"]) for message in safe)
        model_calls.observe("plan", model, "web")
        argv = [self.claude, *CLAUDE_READER, "--model", model, "--tools", tool]
        argv += ["--allowedTools", tool] if tool else []
        argv += ["--system-prompt", told, "--json-schema", json.dumps(form)]
        with tempfile.TemporaryDirectory(prefix="gagos-web-") as tmp:
            return self._call(argv, asked, tmp, seconds=_WEB_SECONDS)

    def in_form(
        self, rules: str, prompt: str, form: dict[str, Any], *, model: str
    ) -> dict[str, Any]:
        """One answer of a Claude *model*, without any tool, about GAGOS's own code: the
        *form*, filled in. The names in its code are shown, as to its workshop
        (2026-11-11); everything else is filtered as always."""
        safe = self._filtered_for_egress(
            [{"role": "system", "content": rules}, {"role": "user", "content": prompt}],
            self._code_filter,
        )
        told, asked = (str(message["content"]) for message in safe)
        if not self.claude:
            raise LLMError("the Claude Code CLI is not installed here")
        if model not in self.claude_models and model != config.PLAN_JOB_MODEL:
            raise LLMError(f"the plan model '{model}' is not offered here")
        model_calls.observe("plan", model, "form")
        with tempfile.TemporaryDirectory(prefix="gagos-plan-") as tmp:
            answer = self._claude_says(model, told, asked, form, tmp)
        if not isinstance(answer, dict):
            raise LLMError("the plan model did not fill in the form")
        return answer

    def _look_up(self, model: str, messages: list[dict[str, Any]]) -> str:
        """The newest question of the operator, answered from the internet. Nothing
        else of the conversation goes along."""
        from aios.core.web_reader import look_up

        asked = [m for m in messages if m.get("role") == "user"]
        question = str(asked[-1]["content"]) if asked else ""
        return look_up(question, ask=partial(self.web_session, model=model))

    # egress
    def _filtered_for_egress(
        self, messages: list[dict[str, Any]], by: Optional[PrivacyFilter] = None
    ) -> list[dict[str, Any]]:
        safe, audit = (by or self._privacy_filter).filter(messages)
        if any(v for k, v in audit.items() if k.startswith("redacted_") and v):
            logger.info("Plan privacy filter applied", extra=audit)
        if self._privacy_audit_tracker is not None:
            self._privacy_audit_tracker.record("plan", audit)
        return safe

    def _claude_says(
        self, model: str, system: str, prompt: str, schema: Optional[dict], tmp: str
    ) -> Any:
        argv = [self.claude, *CLAUDE_SEALED, "--model", model]
        if system:
            argv += ["--system-prompt", system]
        if schema:
            argv += ["--json-schema", json.dumps(schema)]
        proc = self._call(argv, prompt, tmp)
        try:
            data = json.loads(proc.stdout or "")
        except ValueError:
            data = {}
        if proc.returncode != 0 or data.get("is_error"):
            # Scrubbed whole, then shortened: a cut could split a secret.
            said = scrub_exception(str(data.get("result") or proc.stderr or ""))
            raise LLMError(f"Claude Code exited {proc.returncode}: {said[-300:]}")
        return data.get("structured_output") if schema else data.get("result")

    def _ask(self, model: str, system: str, prompt: str, schema: Optional[dict]) -> Any:
        if model not in self.models():
            if model.startswith("claude-") and not self.claude:
                raise LLMError("the Claude Code CLI is not installed here")
            if model.startswith("gpt-") and not self.codex:
                raise LLMError("the Codex CLI is not installed here")
            raise LLMError(f"the plan model '{model}' is not offered here")
        model_calls.observe("plan", model, "chat")
        with tempfile.TemporaryDirectory(prefix="gagos-plan-") as tmp:
            if family(model) == "claude":
                return self._claude_says(model, system, prompt, schema, tmp)
            out = Path(tmp, "answer.txt")
            argv = [
                self.codex,
                *CODEX_SEALED,
                "-o",
                str(out),
                "-m",
                model,
                "-c",
                f"model_reasoning_effort={self.codex_effort}",
            ]
            if schema:
                path = Path(tmp, "schema.json")
                path.write_text(json.dumps(schema), encoding="utf-8")
                argv += ["--output-schema", str(path)]
            text = f"{system}\n\n{prompt}" if system else prompt
            proc = self._call([*argv, "-"], text, tmp)
            answer = out.read_text(encoding="utf-8") if out.is_file() else ""
            if proc.returncode != 0 or not answer.strip():
                errors = [
                    line
                    for line in ((proc.stdout or "") + (proc.stderr or "")).splitlines()
                    if "ERROR" in line and "rmcp" not in line
                ]
                said = errors[-1] if errors else f"no answer (exit {proc.returncode})"
                raise LLMError(f"Codex: {scrub_exception(said)[:300]}")
            if not schema:
                return answer
            try:
                return json.loads(answer)
            except ValueError as exc:
                raise LLMError("Codex's answer is not the JSON asked for") from exc

    def _call(
        self, argv: list, text: str, cwd: str, *, seconds: Optional[float] = None
    ) -> Any:
        seconds = seconds or self.timeout_s
        try:
            return self._run(
                argv,
                input=text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd,
                timeout=seconds,
                env=without_our_keys(),
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"the plan model timed out after {seconds:.0f}s") from exc
        except OSError as exc:
            raise LLMError(
                f"the plan tool could not run: {scrub_exception(exc)}"
            ) from exc

    # the chat-client contract
    def complete(self, prompt: str, *, system: Optional[str] = None) -> str:
        """One prompt, sent as written (after the privacy filter): the
        workshop's writers use this, with their own answer format."""
        outbound = [{"role": "system", "content": system}] if system else []
        outbound.append({"role": "user", "content": prompt})
        safe = self._filtered_for_egress(outbound)
        sys_text = "\n\n".join(
            str(m["content"]) for m in safe if m["role"] == "system" and m["content"]
        )
        body = next(str(m["content"]) for m in safe if m["role"] == "user")
        answer = str(self._ask(self.model, sys_text, body, None) or "")
        if not answer.strip():
            raise LLMError("the plan model's answer was empty")
        return answer

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
    ) -> dict[str, Any]:
        del max_tokens  # the tools hold their own output bounds
        chosen = model or self.model
        if chosen.endswith(WEB):
            if tools or not self.serves(chosen):
                raise LLMError(f"the plan model '{chosen}' only answers questions")
            name = chosen.removesuffix(WEB)
            return {"role": "assistant", "content": self._look_up(name, messages)}
        safe = self._filtered_for_egress(messages)
        sys_text, body = _transcript(safe, tools)
        if tools:
            result = _turn(self._ask(chosen, sys_text, body, TURN_SCHEMA), tools)
        else:
            text = str(self._ask(chosen, sys_text, body, None) or "")
            if not text.strip():
                raise LLMError("the plan model's answer was empty")
            result = {"role": "assistant", "content": text}
        self._privacy_filter.validate_response(result)
        return result

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        model: Optional[str] = None,
    ) -> Iterator[str]:
        """Not streamed: the whole answer, once."""
        yield self.chat(messages, tools=tools, model=model)["content"]


class PlanAgentClient:
    """One of GAGOS's mission workers as a Claude Code agent on the operator's
    plan (2026-11-15; #624's crew, brought in through the mission path). It
    works in *workdir*, a masked copy of GAGOS's code, with file tools and one
    MCP server, GAGOS's ``run_tests`` (*mcp_config*), and answers with its
    summary. The prompt passes the same :class:`PrivacyFilter` as the sealed
    client's, and the session is recorded through :func:`model_calls.observe`
    as one call: the gateway that wraps :meth:`complete` governs it whole.
    What the agent changed is read back from *workdir* by its caller."""

    def __init__(
        self,
        model: str,
        *,
        workdir: Path,
        mcp_config: Path,
        max_turns: int = 80,
        timeout_s: float = 2400,
        run: Callable[..., Any] = subprocess.run,
        claude: Optional[str] = None,
    ) -> None:
        self.model = model
        self.workdir = Path(workdir)
        self.mcp_config = Path(mcp_config)
        self.max_turns = max_turns
        self.timeout_s = timeout_s
        self._run = run
        self.claude = claude if claude is not None else claude_executable()
        # GAGOS's own tracked code to the operator's own plan: identifiers
        # shown, keys, credentials and paths hidden (his decision, 11-11).
        self._privacy_filter = PrivacyFilter(identifiers_shown=True)

    def _filtered_for_egress(
        self, messages: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        safe, audit = self._privacy_filter.filter(messages)
        if any(v for k, v in audit.items() if k.startswith("redacted_") and v):
            logger.info("Plan agent privacy filter applied", extra=audit)
        return safe

    def complete(self, prompt: str, *, system: Optional[str] = None) -> str:
        if not self.claude:
            raise LLMError("the Claude Code CLI is not installed here")
        if family(self.model) != "claude":
            raise LLMError(f"an agent worker runs on Claude Code, not {self.model}")
        outbound = [{"role": "system", "content": system}] if system else []
        outbound.append({"role": "user", "content": prompt})
        safe = self._filtered_for_egress(outbound)
        sys_text = "\n\n".join(
            str(m["content"]) for m in safe if m["role"] == "system" and m["content"]
        )
        body = next(str(m["content"]) for m in safe if m["role"] == "user")
        model_calls.observe("plan", self.model, "agent")
        argv = [
            self.claude,
            *CLAUDE_AGENT,
            "--model",
            self.model,
            "--max-turns",
            str(self.max_turns),
            "--mcp-config",
            str(self.mcp_config),
            "--allowedTools",
            AGENT_RUN_TESTS,
        ]
        if sys_text:
            argv += ["--append-system-prompt", sys_text]
        try:
            # The prompt on stdin: cmd.exe cuts an argument at a line break.
            proc = self._run(
                argv,
                input=body,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(self.workdir),
                timeout=self.timeout_s,
                env=without_our_keys(),
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"the agent ran past {self.timeout_s:.0f}s") from exc
        except OSError as exc:
            raise LLMError(f"the agent could not run: {scrub_exception(exc)}") from exc
        try:
            data = json.loads(proc.stdout or "")
        except ValueError:
            data = {}
        if proc.returncode != 0 or data.get("is_error") or not data:
            said = scrub_exception(str(data.get("result") or proc.stderr or ""))
            raise LLMError(f"the agent exited {proc.returncode}: {said[-300:]}")
        return str(data.get("result") or "")


def codex_home() -> Path:
    """Codex's own folder: ``CODEX_HOME``, or ``~/.codex``."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def codex_agent_catalog(dest: Path, *, home: Optional[Path] = None) -> Path:
    """Codex's model catalog, as its command line last fetched it, with every
    model sealed for an agent (:data:`CODEX_AGENT_CATALOG`), written to *dest*
    for ``-c model_catalog_json``. Refused when there is no catalog to seal: a
    model Codex does not find there would keep its own tools."""
    source = (home or codex_home()) / "models_cache.json"
    try:
        models = json.loads(source.read_text(encoding="utf-8"))["models"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise LLMError(
            "Codex has no model catalog to seal an agent with "
            f"({type(exc).__name__}); run codex once to fetch it"
        ) from None
    sealed = [{**model, **CODEX_AGENT_CATALOG} for model in models]
    dest = Path(dest)
    dest.write_text(json.dumps({"models": sealed}), encoding="utf-8")
    return dest


def codex_agent_breaks(events: Sequence[dict[str, Any]]) -> list[str]:
    """What, in a Codex agent's session events, broke its posture."""
    return sorted(
        {
            str(item.get("type"))
            for event in events
            if event.get("type") in ("item.started", "item.completed")
            for item in [event.get("item") or {}]
            if item.get("type") in CODEX_AGENT_BREAKS
        }
    )


class CodexAgentClient:
    """One of GAGOS's mission workers as a Codex agent on the operator's OpenAI
    plan (2026-12-08), held to :class:`PlanAgentClient`'s posture: it works in
    *workdir*, a masked copy of GAGOS's code, with GAGOS's MCP server as its only
    tools (the file tools confined to the copy, and ``run_tests``); no shell, no
    web, no ``apply_patch``, no sub-agents, nothing kept. The prompt passes the
    same :class:`PrivacyFilter`, and the session is recorded as one call. Its
    own events are judged after it ends: a session that broke the posture is an
    error, and its change is never read back."""

    def __init__(
        self,
        model: str,
        *,
        workdir: Path,
        mcp_config: Path,
        timeout_s: float = 2400,
        effort: str = "high",
        run: Callable[..., Any] = subprocess.run,
        codex: Optional[str] = None,
        home: Optional[Path] = None,
    ) -> None:
        self.model = model
        self.workdir = Path(workdir)
        self.mcp_config = Path(mcp_config)
        self.timeout_s = timeout_s
        self.effort = effort
        self._run = run
        self.codex = codex if codex is not None else codex_executable()
        self.home = home
        self._privacy_filter = PrivacyFilter(identifiers_shown=True)

    def _server(self) -> tuple[str, list[str]]:
        """GAGOS's MCP server, as the agent's config names it, with its file
        tools on."""
        try:
            server = json.loads(self.mcp_config.read_text(encoding="utf-8"))[
                "mcpServers"
            ]["gagos"]
            command, args = str(server["command"]), [str(a) for a in server["args"]]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise LLMError(
                f"the agent's MCP config is unreadable ({type(exc).__name__})"
            ) from None
        return command, args if "--files" in args else [*args, "--files"]

    def argv(self, catalog: Path, sys_text: str) -> list[str]:
        command, args = self._server()
        argv = [
            str(self.codex),
            *CODEX_AGENT,
            "-c",
            f"model_catalog_json={json.dumps(str(catalog))}",
            "-c",
            f"mcp_servers.gagos.command={json.dumps(command)}",
            "-c",
            f"mcp_servers.gagos.args={json.dumps(args)}",
            "-C",
            str(self.workdir),
            "-m",
            self.model,
            "-c",
            f"model_reasoning_effort={json.dumps(self.effort)}",
        ]
        if sys_text:
            argv += ["-c", f"developer_instructions={json.dumps(sys_text)}"]
        return [*argv, "--json", "-"]

    def complete(self, prompt: str, *, system: Optional[str] = None) -> str:
        if not self.codex:
            raise LLMError("the Codex CLI is not installed here")
        if family(self.model) != "codex":
            raise LLMError(f"a Codex agent runs a GPT model, not {self.model}")
        outbound = [{"role": "system", "content": system}] if system else []
        outbound.append({"role": "user", "content": prompt})
        safe, audit = self._privacy_filter.filter(outbound)
        if any(v for k, v in audit.items() if k.startswith("redacted_") and v):
            logger.info("Codex agent privacy filter applied", extra=audit)
        sys_text = "\n\n".join(
            str(m["content"]) for m in safe if m["role"] == "system" and m["content"]
        )
        body = next(str(m["content"]) for m in safe if m["role"] == "user")
        with tempfile.TemporaryDirectory(prefix="gagos-codex-agent-") as tmp:
            catalog = codex_agent_catalog(Path(tmp) / "catalog.json", home=self.home)
            model_calls.observe("plan", self.model, "agent")
            try:
                proc = self._run(
                    self.argv(catalog, sys_text),
                    input=body,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=str(self.workdir),
                    timeout=self.timeout_s,
                    env=without_our_keys(),
                )
            except subprocess.TimeoutExpired as exc:
                raise LLMError(f"the agent ran past {self.timeout_s:.0f}s") from exc
            except OSError as exc:
                raise LLMError(
                    f"the agent could not run: {scrub_exception(exc)}"
                ) from exc
        events: list[dict[str, Any]] = []
        for line in (proc.stdout or "").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.append(event)
        broke = codex_agent_breaks(events)
        if broke:
            raise LLMError(f"the Codex agent broke its posture: {', '.join(broke)}")
        failed = [e for e in events if e.get("type") in ("turn.failed", "error")]
        said = [
            str((e.get("item") or {}).get("text") or "")
            for e in events
            if e.get("type") == "item.completed"
            and (e.get("item") or {}).get("type") == "agent_message"
        ]
        if proc.returncode != 0 or failed or not said:
            why = failed[-1] if failed else {}
            detail = str(
                (why.get("error") or {}).get("message")
                if isinstance(why.get("error"), dict)
                else why.get("message") or (proc.stderr or "")[-300:]
            )
            raise LLMError(
                f"the agent exited {proc.returncode}: {scrub_exception(detail)[-300:]}"
            )
        return said[-1]
