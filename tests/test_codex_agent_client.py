"""Codex as one of GAGOS's mission workers (2026-12-08, the operator: "work on
codex models as agent just like claude code and both should work
simultaneously"). Pinned, with no model:

* its model catalog is rewritten so no model keeps ``apply_patch`` or
  sub-agents, and with no catalog to seal it does not run;
* it is launched only with the agent seal, GAGOS's MCP server with its file
  tools on, in its copy, the prompt through the privacy filter, one call
  recorded by the one gateway;
* its session is judged from its own events: a shell command, a native file
  change, a web search or a sub-agent is an error, never a result;
* the workshop asks it for a GPT model, Claude Code for a Claude one.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from aios.core import plan_cli
from aios.core.llm import LLMError
from tools import gagos_daily as tool


@pytest.fixture()
def home(tmp_path):
    home = tmp_path / "codex-home"
    home.mkdir()
    models = [
        {
            "slug": "gpt-6.2-sol",
            "apply_patch_tool_type": "freeform",
            "multi_agent_version": "v2",
        },
        {
            "slug": "gpt-6.2-astra",
            "apply_patch_tool_type": "freeform",
            "multi_agent_version": "v2",
        },
    ]
    (home / "models_cache.json").write_text(
        json.dumps({"models": models}), encoding="utf-8"
    )
    return home


@pytest.fixture()
def config(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "gagos": {"command": "py", "args": ["crew.py", "--state", "s.json"]}
                }
            }
        ),
        encoding="utf-8",
    )
    return path


def _events(*items, failed=None) -> str:
    lines = [{"type": "thread.started"}]
    lines += [{"type": "item.completed", "item": item} for item in items]
    if failed:
        lines.append({"type": "turn.failed", "error": {"message": failed}})
    return "\n".join(json.dumps(line) for line in lines)


def _client(tmp_path, home, config, stdout, calls, code=0):
    def run(argv, **kw):
        calls.append((argv, kw))
        named = next(a for a in argv if a.startswith("model_catalog_json="))
        catalog = Path(json.loads(named.split("=", 1)[1]))
        calls.append(json.loads(catalog.read_text(encoding="utf-8")))
        return SimpleNamespace(returncode=code, stdout=stdout, stderr="")

    return plan_cli.CodexAgentClient(
        "gpt-6.2-sol",
        workdir=tmp_path,
        mcp_config=config,
        run=run,
        codex="codex.exe",
        home=home,
    )


def test_the_catalog_takes_its_own_file_tool_and_sub_agents_away(
    home, tmp_path
) -> None:
    sealed = json.loads(
        plan_cli.codex_agent_catalog(tmp_path / "c.json", home=home).read_text()
    )
    assert [m["slug"] for m in sealed["models"]] == ["gpt-6.2-sol", "gpt-6.2-astra"]
    for model in sealed["models"]:
        assert model["apply_patch_tool_type"] is None
        assert model["multi_agent_version"] is None
    with pytest.raises(LLMError, match="no model catalog"):
        plan_cli.codex_agent_catalog(tmp_path / "c.json", home=tmp_path / "none")


def test_it_is_launched_sealed_to_gagos_tools(
    tmp_path, home, config, monkeypatch
) -> None:
    observed: list = []
    monkeypatch.setattr(plan_cli.model_calls, "observe", lambda *a: observed.append(a))
    calls: list = []
    said = {"type": "agent_message", "text": "changed it; run_tests: PASSED"}
    client = _client(tmp_path, home, config, _events(said), calls)
    key = "AKIAIOSFODNN7EXAMPLE"
    assert client.complete(f"change it; the key is {key}", system="the rules") == (
        "changed it; run_tests: PASSED"
    )
    (argv, kw), catalog = calls
    assert argv[1 : 1 + len(plan_cli.CODEX_AGENT)] == list(plan_cli.CODEX_AGENT)
    seal = " ".join(argv)
    for feature in ("shell_tool", "unified_exec", "multi_agent", "apps", "plugins"):
        assert f"--disable {feature}" in seal
    assert 'web_search="disabled"' in seal and "agents.max_depth=0" in seal
    assert "danger" not in seal and "--disable code_mode_host" not in seal
    assert "mcp_servers.gagos.command=" in seal
    args = json.loads(
        next(a for a in argv if a.startswith("mcp_servers.gagos.args=")).split("=", 1)[
            1
        ]
    )
    assert args == ["crew.py", "--state", "s.json", "--files"]
    assert argv[argv.index("-C") + 1] == str(tmp_path) and kw["cwd"] == str(tmp_path)
    assert argv[argv.index("-m") + 1] == "gpt-6.2-sol"
    assert any(
        a.startswith("developer_instructions=") and "the rules" in a for a in argv
    )
    assert argv[-2:] == ["--json", "-"]
    assert key not in kw["input"], "the prompt passes the privacy filter"
    assert all(m["apply_patch_tool_type"] is None for m in catalog["models"])
    assert observed == [("plan", "gpt-6.2-sol", "agent")]


@pytest.mark.parametrize(
    "item",
    [
        {"type": "command_execution", "command": "echo hi"},
        {"type": "file_change", "changes": [{"path": "x"}]},
        {"type": "web_search", "query": "q"},
        {"type": "collab_tool_call", "tool": "spawn_agent"},
    ],
)
def test_a_session_that_broke_its_posture_is_an_error(
    tmp_path, home, config, item
) -> None:
    said = {"type": "agent_message", "text": "done"}
    client = _client(tmp_path, home, config, _events(item, said), [])
    with pytest.raises(LLMError, match="broke its posture"):
        client.complete("change it")


def test_a_failed_session_says_why_scrubbed(tmp_path, home, config) -> None:
    client = _client(
        tmp_path, home, config, _events(failed="usage limit reached"), [], code=1
    )
    with pytest.raises(LLMError, match="usage limit reached"):
        client.complete("change it")
    silent = _client(tmp_path, home, config, _events(), [])
    with pytest.raises(LLMError, match="exited 0"):
        silent.complete("change it")


def test_it_runs_only_gpt_models(tmp_path, home, config) -> None:
    client = plan_cli.CodexAgentClient(
        "claude-sonnet-5-5",
        workdir=tmp_path,
        mcp_config=config,
        codex="codex.exe",
        home=home,
    )
    with pytest.raises(LLMError, match="GPT model"):
        client.complete("change it")


def test_the_workshop_asks_codex_for_a_gpt_model(tmp_path, monkeypatch) -> None:
    made: list = []
    monkeypatch.setattr(
        tool, "_governed", lambda client, purpose: made.append(client) or client
    )
    tool.agent_completer(
        "gpt-6.2-sol", workdir=tmp_path, mcp_config=tmp_path / "m.json"
    )
    tool.agent_completer(
        "claude-sonnet-5-5", workdir=tmp_path, mcp_config=tmp_path / "m.json"
    )
    assert [type(c).__name__ for c in made] == ["CodexAgentClient", "PlanAgentClient"]
