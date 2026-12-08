"""A batch's first tests written by agents (2026-12-07, step 2 of the colony
order). The first live agent wrote a test the one-shot writers had failed six
times (it ran the tests and the type check before it answered); the same run
found that the egress law had told agents their files as "[PATH REDACTED]".
Pinned, with a stand-in agent and no model:

* an agent is told each file by a name the egress law leaves as it is, and
  never one another file of its copy shares;
* the masked copy is built once per base and scopes, then copied;
* a first test an agent writes is the finding's proposal, named apart
  (``+agent``), through the same static checks, its file claimed while the
  agent works and released after;
* a file outside its own refuses it; a session that fails spends nothing and
  leaves the finding to the one-shot writers;
* agents work only when switched on and when the memory for one is free, at
  most AGENT_FIRST_TESTS a batch;
* a test the one-shot writers spent their attempts on is the agents' to try,
  once per base of its module, the most attempted first; one awaiting a
  decision or accepted is no one's.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from aios.maintenance import crew_workspace as cw
from aios.maintenance import daily_work as dw
from tests.test_gagos_daily import _result
from tools import gagos_daily as tool

MODULE = "frontend/src/superbrain/lib/tubeMath.ts"
TEST = "frontend/src/superbrain/lib/tubeMath.test.ts"
MODULE_TEXT = "export function double(n: number): number {\n  return n * 2;\n}\n"
TEST_TEXT = (
    "import { describe, expect, it } from 'vitest';\n"
    "import { double } from './tubeMath';\n\n"
    "describe('double', () => {\n"
    "  it('doubles', () => {\n"
    "    expect(double(2)).toBe(4);\n"
    "  });\n"
    "});\n"
)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture()
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "frontend/src/superbrain/lib").mkdir(parents=True)
    _git(root, "init", "-q", "-b", "master")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "core.autocrlf", "false")
    (root / MODULE).write_bytes(MODULE_TEXT.encode())
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setenv("AIOS_GAGOS_AGENT_WORKERS", "1")
    monkeypatch.setattr(
        tool, "check_texts", lambda root, texts, **kw: {k: _result() for k in texts}
    )
    return root, _git(root, "rev-parse", "HEAD"), led


def _finding() -> dw.Finding:
    return dw.Finding(TEST, dw.MISSING_TEST, ())


def _agent(edits, seen=None, fail=None):
    """A stand-in agent writing *edits* into its copy, as its file tools would."""

    def agent(model, *, workdir, mcp_config):
        def complete(prompt, system, request_id):
            if seen is not None:
                seen.update(model=model, prompt=prompt, request_id=request_id)
            if fail:
                raise fail
            for rel, text in edits.items():
                path = Path(workdir) / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return "Added the test; run_tests: PASSED"

        return complete

    return agent


def test_a_file_is_named_as_the_egress_law_leaves_it() -> None:
    present = [
        "frontend/src/superbrain/lib/tubeMath.ts",
        "frontend/src/livingMirror/being/tubeMath.ts",
        "frontend/src/a/lib/shared.ts",
        "frontend/src/b/lib/shared.ts",
    ]
    names = tool.agent_file_names(
        present, [TEST, "frontend/src/superbrain/lib/tubeMath.ts"]
    )
    assert names == {TEST: "tubeMath.test.ts", MODULE: "lib/tubeMath.ts"}
    for shown in names.values():
        assert tool.plan_egress_redact(shown) == shown
        assert tool.egress_redact(shown) == shown
    # The whole path is what the law redacts: the reason for the names.
    assert "PATH REDACTED" in tool.plan_egress_redact(MODULE)
    # Two files share even folder/name: no name, never a guess.
    assert tool.agent_file_names(present, ["frontend/src/a/lib/shared.ts"]) is None


def test_the_masked_copy_is_built_once_per_base(project, tmp_path, monkeypatch) -> None:
    root, head, _led = project
    built = []
    real = cw.build

    def build(*args, **kwargs):
        built.append(args[1])
        return real(*args, **kwargs)

    monkeypatch.setattr(cw, "build", build)
    one = tool.agent_copy(root, head, ["frontend/src/"], tmp_path / "one")
    two = tool.agent_copy(root, head, ["frontend/src/"], tmp_path / "two")
    assert built == [head]
    assert one.root != two.root and one.shown == two.shown
    (one.root / MODULE).write_text("changed", encoding="utf-8")
    assert (two.root / MODULE).read_text(encoding="utf-8") == MODULE_TEXT
    assert tool.agent_request_id("s", TEST) != tool.agent_request_id("s", TEST)


def test_an_agents_first_test_is_the_findings_proposal(project) -> None:
    root, head, led = project
    seen: dict = {}
    pid = tool.agent_first_test(
        led, root, head, _finding(), MODULE_TEXT, agent=_agent({TEST: TEST_TEXT}, seen)
    )
    (p,) = led.proposals()
    assert p["proposal_id"] == pid
    assert (p["rel"], p["rule"], p["status"]) == (TEST, dw.MISSING_TEST, "proposed")
    assert (
        p["model"] == "claude-sonnet-5-5+agent" and seen["model"] == "claude-sonnet-5-5"
    )
    assert p["new_text"] == TEST_TEXT and p["base_text"] == MODULE_TEXT
    # Credited apart from the same model one-shot, as an address no one reads.
    assert tool.model_name(p["model"]) != tool.model_name(tool.AGENT_MODEL)
    assert tool.credit_email(p["model"]) == "claude-sonnet-5-5-agent@models.invalid"
    # Told by names the law leaves as they are; its file claimed, then released.
    assert "tubeMath.test.ts" in seen["prompt"] and TEST not in seen["prompt"]
    assert "PATH REDACTED" not in tool.plan_egress_redact(seen["prompt"])
    assert "run_tests" in seen["prompt"]
    assert not led.claimed_files()
    # The project is as it was: the agent worked in its copy.
    assert not (root / TEST).exists()


def test_a_file_outside_its_own_refuses_the_agents_test(project) -> None:
    root, head, led = project
    agent = _agent({TEST: TEST_TEXT, MODULE: "export const x = 1;\n"})
    tool.agent_first_test(led, root, head, _finding(), MODULE_TEXT, agent=agent)
    (p,) = led.proposals()
    assert p["status"] == "refused" and "outside its own" in p["refusal"]


def test_a_failed_session_spends_nothing(project) -> None:
    root, head, led = project
    agent = _agent({}, fail=RuntimeError("usage limit"))
    assert (
        tool.agent_first_test(led, root, head, _finding(), MODULE_TEXT, agent=agent)
        is None
    )
    assert led.proposals() == [] and not led.claimed_files()
    assert led.may_attempt(TEST, dw.MISSING_TEST, dw.digest(MODULE_TEXT))


def test_agents_take_first_tests_only_when_on_and_with_memory(
    project, monkeypatch
) -> None:
    root, head, led = project
    work = [_finding(), dw.Finding(MODULE, "no-unused-vars", ())]
    agent = _agent({TEST: TEST_TEXT})
    enough = (tool.AGENT_MB + tool.SPARE_MB) * 1.0

    def take(**kw):
        return tool.agent_first_tests(
            led, root, head, work, lambda f: MODULE_TEXT, agent=agent, **kw
        )

    assert take(free_mb=lambda: enough - 1) == set()
    monkeypatch.setenv("AIOS_GAGOS_AGENT_WORKERS", "0")
    assert take(free_mb=lambda: enough) == set()
    assert led.proposals() == []
    monkeypatch.setenv("AIOS_GAGOS_AGENT_WORKERS", "1")
    # Only the first test: the lint finding stays with the one-shot writers.
    assert take(free_mb=lambda: enough) == {TEST}


def test_at_most_agent_first_tests_a_batch(project, monkeypatch) -> None:
    root, head, led = project
    asked = []
    monkeypatch.setattr(
        tool,
        "agent_first_test",
        lambda led, root, head, f, text, agent=None, runs=None: (
            asked.append(f.rel) or "p"
        ),
    )
    work = [
        dw.Finding(f"frontend/src/m{i}.test.ts", dw.MISSING_TEST, ()) for i in range(5)
    ]
    taken = tool.agent_first_tests(
        led, root, head, work, lambda f: "", free_mb=lambda: 10**6
    )
    assert len(taken) == len(asked) == tool.AGENT_FIRST_TESTS


def test_claude_code_and_codex_agents_take_the_batch_in_turn(
    project, monkeypatch
) -> None:
    """2026-12-08, the operator: "codex models as agent just like claude code
    and both should work simultaneously"."""
    root, head, led = project
    seen: list = []
    monkeypatch.setattr(
        tool,
        "agent_first_test",
        lambda led, root, head, f, text, agent=None, runs=None: (
            seen.append(runs) or "p"
        ),
    )
    work = [
        dw.Finding(f"frontend/src/m{i}.test.ts", dw.MISSING_TEST, ()) for i in range(3)
    ]
    tool.agent_first_tests(led, root, head, work, lambda f: "", free_mb=lambda: 10**6)
    assert sorted(seen) == sorted(
        [tool.AGENT_MODEL, tool.CODEX_AGENT_MODEL, tool.AGENT_MODEL]
    )
    assert tool.AGENT_MODELS == ("claude-sonnet-5-5", "gpt-6.2-sol")


def test_the_agents_start_no_session_after_their_time(project, monkeypatch) -> None:
    root, head, led = project
    asked = []
    monkeypatch.setattr(
        tool,
        "agent_first_test",
        lambda led, root, head, f, text, agent=None, runs=None: (
            asked.append(f.rel) or "p"
        ),
    )
    work = [
        dw.Finding(f"frontend/src/m{i}.test.ts", dw.MISSING_TEST, ()) for i in range(2)
    ]
    ticks = iter([0.0, 1.0, tool.AGENT_LANE_S + 1.0])
    taken = tool.agent_first_tests(
        led,
        root,
        head,
        work,
        lambda f: "",
        free_mb=lambda: 10**6,
        clock=lambda: next(ticks),
    )
    assert asked == ["frontend/src/m0.test.ts"] and taken == set(asked)


def test_a_first_test_session_is_bounded_and_named(project, monkeypatch) -> None:
    root, head, led = project
    made = {}

    def completer(model, **kw):
        made.update(kw, model=model)
        return lambda prompt, system, request_id: "nothing"

    monkeypatch.setattr(tool, "agent_completer", completer)
    tool.agent_first_test(led, root, head, _finding(), MODULE_TEXT)
    assert made["timeout_s"] == tool.FIRST_TEST_TIMEOUT_S < tool.AGENT_TIMEOUT_S
    assert made["purpose"] == tool.FIRST_TEST_PURPOSE
    # It changed nothing: refused, said, and the file released.
    (p,) = led.proposals()
    assert p["refusal"] == "the agent changed nothing" and not led.claimed_files()


def _refused(led, rel, text, model="claude-sonnet-5-5"):
    led.record_proposal(
        dw.Finding(rel, dw.MISSING_TEST, ()),
        base_text=text,
        base_commit="c",
        model=model,
        new_text=None,
        verdict=None,
        refusal="the sandbox refused it: tsc found errors",
    )


def test_a_test_the_writers_could_not_write_is_the_agents_once(project) -> None:
    root, head, led = project
    for _ in range(dw.MAX_ATTEMPTS):
        _refused(led, TEST, MODULE_TEXT)
    # Closed to the one-shot writers; open to an agent.
    assert not led.may_attempt(TEST, dw.MISSING_TEST, dw.digest(MODULE_TEXT))
    outside = _agent({TEST: TEST_TEXT, MODULE: "export const x = 1;\n"})

    def take(agent, text=MODULE_TEXT):
        return tool.agent_first_tests(
            led,
            root,
            head,
            [_finding()],
            lambda f: text,
            agent=agent,
            free_mb=lambda: 10**6,
        )

    assert take(outside) == {TEST}
    assert led.proposals()[-1]["model"] == "claude-sonnet-5-5+agent"
    # Its one attempt on this base is spent, refused or not.
    assert take(_agent({TEST: TEST_TEXT})) == set()
    # A changed module is new work, for the agents as for the writers.
    assert take(_agent({TEST: TEST_TEXT}), text=MODULE_TEXT + "// changed\n") == {TEST}


def test_a_test_awaiting_a_decision_is_no_agents(project) -> None:
    root, head, led = project
    tool.agent_first_test(
        led, root, head, _finding(), MODULE_TEXT, agent=_agent({TEST: TEST_TEXT})
    )
    assert [p["status"] for p in led.proposals()] == ["proposed"]
    rows = led.proposals()
    assert not tool.agent_may_attempt(rows)
    assert not tool.agent_may_attempt([{**rows[0], "status": "delivered"}])
    # A failed call answers nothing: no attempt spent.
    failed = {**rows[0], "status": "refused", "refusal": "model call failed: limit"}
    assert tool.agent_may_attempt([failed])


def test_the_most_attempted_test_goes_to_an_agent_first(project, monkeypatch) -> None:
    root, head, led = project
    easy, hard = "frontend/src/m/easy.test.ts", "frontend/src/m/hard.test.ts"
    for _ in range(4):
        _refused(led, hard, "")
    _refused(led, easy, "")
    asked = []
    monkeypatch.setattr(tool, "AGENT_FIRST_TESTS", 1)
    monkeypatch.setattr(
        tool,
        "agent_first_test",
        lambda led, root, head, f, text, agent=None, runs=None: (
            asked.append(f.rel) or "p"
        ),
    )
    work = [dw.Finding(rel, dw.MISSING_TEST, ()) for rel in (easy, hard)]
    tool.agent_first_tests(led, root, head, work, lambda f: "", free_mb=lambda: 10**6)
    assert asked == [hard]
