"""GAGOS's self-critic in its hour (2026-12-07, step 3 of the colony order),
with a stand-in model. Pinned:

* it reads GAGOS's own evidence (self-model, hour logs, ledger refusals, the
  doorbell), redacted as its route sends it, and is asked once a UTC day;
* a goal quoting a line it cites, over files inside the operator's live
  envelope, is set for the council alone, saying who set it and why;
* a goal that does not hold is said and not set; at most two a day;
* without a live envelope, or under the egress law's no, it is not asked;
  a call that fails is asked again the next hour; off with
  ``AIOS_GAGOS_SELF_CRITIC=0``.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from aios.domain.capabilities.envelope import EnvelopeTerms
from aios.maintenance import daily_work as dw
from aios.operations import self_critic as sc
from tools import gagos_daily as tool

NOW = datetime(2026, 12, 7, 14, 50, tzinfo=timezone.utc)
BRIDGE = "frontend/src/workbench/spineFlashBridge.ts"
PANEL = "frontend/src/workbench/Panel.jsx"
OUTSIDE = "frontend/src/elsewhere/Other.ts"
TROUBLE = "p-1a2b3c4d refused: the sandbox refused it: tsc found errors in spineFlashBridge.test.ts"
QUOTE = "the sandbox refused it: tsc found errors"


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


class _Envelope:
    def __init__(self, live=True):
        self.live = live

    def status(self):
        if not self.live:
            return {"live": False, "reason": "no envelope has been signed"}
        terms = EnvelopeTerms.build(
            folders=["frontend/src/workbench/"],
            kinds=["code", "tests"],
            max_missions=2,
            hours=8,
        )
        return {"live": True, "terms": terms.as_payload()}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    root = tmp_path / "project"
    for rel in (BRIDGE, PANEL, OUTSIDE):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("export const x = 1;\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "master")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    data = tmp_path / "data"
    logs = data / "gagos_daily" / "logs"
    logs.mkdir(parents=True)
    (logs / "2026-12-07.log").write_text(
        "2026-12-07T13:50:25+00:00 GAGOS's day at master 16e54827\n"
        f"2026-12-07T13:52:24+00:00   {TROUBLE}\n"
        "2026-12-07T13:52:25+00:00   a stack trace in C:\\Users\\someone\\secret\\x.py failed\n",
        encoding="utf-8",
    )
    (data / "health_watch").mkdir()
    (data / "health_watch" / "health_watch.jsonl").write_text(
        json.dumps({"ci": {"failed": 2, "new": 1}, "brief": {}, "sandbox": {}}) + "\n",
        encoding="utf-8",
    )
    led = dw.DailyLedger(tmp_path / "l.db")
    monkeypatch.setenv("AIOS_GAGOS_SELF_CRITIC", "1")
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (True, "allowed"))
    gaps = [SimpleNamespace(what="my proposals' own new tests fail (6 in 7 days)")]
    model = SimpleNamespace(owned=lambda owner: gaps)
    return SimpleNamespace(
        root=root, data=data, led=led, model=model, state=tmp_path / "critic.json"
    )


def _critic(goals, seen=None, fail=None):
    def complete(prompt, system, request_id):
        if seen is not None:
            seen.append({"prompt": prompt, "system": system, "request_id": request_id})
        if fail:
            raise fail
        return json.dumps({"goals": goals})

    return complete


def _hour(w, complete, envelope=None, **kw):
    return tool.critic_hour(
        w.led,
        w.root,
        envelope=envelope or _Envelope(),
        complete=complete,
        now=NOW,
        state=w.state,
        data=w.data,
        model=w.model,
        **kw,
    )


def _evidence_id(prompt: str, text: str) -> str:
    (line,) = [ln for ln in prompt.splitlines() if text in ln]
    return line.split(" ", 1)[0]


def _goal(files=("spineFlashBridge.ts",), quote=QUOTE, cite=None):
    return {
        "goal": "Make the first-test writer read the type checker's errors first.",
        "evidence": [cite or "E2"],
        "quote": quote,
        "files": list(files),
    }


def test_a_goal_quoting_its_evidence_is_set_for_the_council(world, capsys) -> None:
    seen: list = []
    taken = _hour(world, _critic([_goal()], seen))
    assert len(taken) == 1
    (asked,) = seen
    # Its own evidence, numbered, redacted as its route sends it.
    assert _evidence_id(asked["prompt"], QUOTE) == "E2"
    assert "E1 [self-model] my proposals' own new tests fail" in asked["prompt"]
    assert "[CI watch] CI on master: 2 failed run(s), 1 new" in asked["prompt"]
    assert "someone" not in asked["prompt"] and "secret" not in asked["prompt"]
    # What it may change, by names the egress law leaves whole; nothing else.
    assert "- Panel.jsx\n- spineFlashBridge.ts" in asked["prompt"]
    assert "Other.ts" not in asked["prompt"]
    assert asked["system"] == sc.CRITIC_SYSTEM
    assert asked["request_id"].startswith("gagos:self-critic:2026-12-07:")
    (task,) = world.led.tasks()
    assert task["task_id"] == taken[0] and task["files"] == [BRIDGE]
    critic = tool.critic_model("2026-12-07")
    assert task["said_by"] == f"{sc.SAID_BY} ({critic}), citing E2"
    assert f'"{QUOTE}"' in task["text"]
    # The council's alone: the hour's one-shot writers never take it.
    assert taken[0] in world.led.held_for_council()
    # Its tally counts the goal it just set (the first live hour said "0 set").
    assert (
        "1 goal(s) set, 0 not taken; its goals so far: 1 set, 0 delivered, 0 merged"
        in capsys.readouterr().out
    )
    # Asked once a day.
    again: list = []
    assert _hour(world, _critic([_goal()], again)) == [] and again == []


def test_a_goal_that_does_not_hold_is_said_and_not_set(world, capsys) -> None:
    goals = [
        _goal(quote="the sandbox refused it because tsc found errors"),
        _goal(files=["elsewhere/Other.ts"]),
    ]
    assert _hour(world, _critic(goals)) == []
    out = capsys.readouterr().out
    assert "goal 1: its quote is in none of the lines it cites" in out
    assert "goal 2: it names Other.ts, not one file GAGOS may change" in out
    assert world.led.tasks() == []
    # It answered: today is spent, refused or not.
    assert json.loads(world.state.read_text(encoding="utf-8"))["day"] == "2026-12-07"


def test_at_most_two_goals_a_day(world, capsys) -> None:
    goals = [
        _goal(files=["spineFlashBridge.ts"]),
        _goal(files=["Panel.jsx"]),
        _goal(files=["Panel.jsx", "spineFlashBridge.ts"]),
    ]
    assert len(_hour(world, _critic(goals))) == sc.GOALS_PER_DAY
    assert f"goal 3: more than its day's {sc.GOALS_PER_DAY}" in capsys.readouterr().out


def test_a_file_with_open_work_is_not_given_a_second_goal(world, capsys) -> None:
    world.led.add_task(BRIDGE, "the operator's own goal on it", said_by="the operator")
    assert _hour(world, _critic([_goal()])) == []
    assert "spineFlashBridge.ts already has open or unmerged work" in (
        capsys.readouterr().out
    )


def test_unmerged_work_in_flight_holds_its_file(world, capsys) -> None:
    assert _hour(world, _critic([_goal()]), busy={BRIDGE}) == []
    assert "spineFlashBridge.ts already has open or unmerged work" in (
        capsys.readouterr().out
    )


def test_a_file_whose_goal_was_taken_and_refused_is_free_again(world) -> None:
    """The first live hour (2026-12-07) counted every taken goal as open work:
    79 files, most refused or merged long ago, closed to the critic for good."""
    tid = world.led.add_task(BRIDGE, "an old goal on it", said_by="the operator")
    world.led.take_task(tid, "gd-refused")
    assert world.led.task(tid)["status"] == "taken"
    assert len(_hour(world, _critic([_goal()]))) == 1


def test_without_a_live_envelope_it_is_not_asked(world, capsys) -> None:
    seen: list = []
    assert _hour(world, _critic([_goal()], seen), envelope=_Envelope(live=False)) == []
    assert seen == [] and "no live mission envelope" in capsys.readouterr().out


def test_under_the_egress_laws_no_it_is_not_asked(world, monkeypatch) -> None:
    monkeypatch.setattr(tool, "cloud_coding_allowed", lambda: (False, "local only"))
    seen: list = []
    assert _hour(world, _critic([_goal()], seen)) == [] and seen == []


def test_a_failed_call_is_asked_again_next_hour(world, capsys) -> None:
    assert _hour(world, _critic([], fail=RuntimeError("usage limit"))) == []
    assert "gave no answer (RuntimeError: usage limit)" in capsys.readouterr().out
    assert not world.state.exists()
    assert len(_hour(world, _critic([_goal()]))) == 1


def test_off_it_does_nothing(world, monkeypatch) -> None:
    monkeypatch.setenv("AIOS_GAGOS_SELF_CRITIC", "0")
    seen: list = []
    assert _hour(world, _critic([_goal()], seen)) == [] and seen == []


def test_it_is_told_its_scope_file_by_file_or_by_folder(tmp_path, monkeypatch) -> None:
    status = {
        "terms": {"folders": ["tools/gagos_daily_parts/", "frontend/src/superbrain/"]}
    }
    part = tmp_path / "tools" / "gagos_daily_parts" / "critic.py"
    part.parent.mkdir(parents=True)
    part.write_text(
        '"""GAGOS\'s self-critic in its hour. More words.\n\nAnd more."""\n',
        encoding="utf-8",
    )
    files = [
        "tools/gagos_daily_parts/critic.py",
        "tools/gagos_daily_parts/day.py",
        "frontend/src/superbrain/a.ts",
        "frontend/src/superbrain/b.ts",
        "frontend/src/superbrain/lib/day.py",
    ]
    monkeypatch.setattr(tool, "CRITIC_LIST_FILES", 2)
    assert tool.critic_scope(tmp_path, files, status) == [
        "- critic.py: GAGOS's self-critic in its hour",
        "- gagos_daily_parts/day.py",
        "- any of the 3 files under src/superbrain/",
    ]


def test_its_own_files_are_never_its_goal(tmp_path) -> None:
    root = tmp_path / "project"
    for rel in sorted(tool.CRITIC_OWN) + ["tools/gagos_daily_parts/day.py"]:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text('"""x."""\n', encoding="utf-8")
    _git(root, "init", "-q", "-b", "master")
    _git(root, "add", "-A")
    _git(
        root,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-qm",
        "b",
    )
    terms = EnvelopeTerms.build(
        folders=["tools/gagos_daily_parts/", "aios/operations/"],
        kinds=["code", "tests"],
        max_missions=2,
        hours=8,
    )
    status = {"live": True, "terms": terms.as_payload()}
    assert tool.critic_files(root, status) == ["tools/gagos_daily_parts/day.py"]


def test_the_hour_asks_the_critic_before_the_clerk() -> None:
    from tests.gagos_pipeline_source import pipeline_source

    day = pipeline_source()
    at = day.index("_g.critic_hour(")
    assert day.index("_g.self_goals_hour(") < at < day.index("_g.goals_hour(led, root)")


def test_the_critic_is_the_top_of_each_plan_in_turn() -> None:
    """2026-12-08, the operator: "reviews/critic should be top models of both
    claude and codex (opus 5.5 and gpt 6.2 sol/astra)"."""
    assert set(tool.CRITIC_MODELS) == {"gpt-6.2-astra", "claude-opus-5-5"}
    days = [tool.critic_model(f"2026-12-{d:02d}") for d in range(8, 12)]
    assert days[0] != days[1] and days[0] == days[2] and days[1] == days[3]
    # Never a writer or an agent: the critic sets goals they then work.
    assert not set(tool.CRITIC_MODELS) & set(tool.WORKFORCE)


def test_watch_findings_read_as_their_titles(tmp_path) -> None:
    """A finding in the watch's log is kind/title/detail; the critic's
    evidence once quoted it as a raw dict (2026-12-20 review)."""
    from tools.gagos_daily_parts import critic

    log = tmp_path / "health_watch.jsonl"
    finding = {
        "kind": "attestation",
        "title": "the spine reads TAMPERED",
        "detail": "d",
    }
    log.write_text(
        json.dumps({"ci": {}, "brief": {}, "sandbox": {}, "findings": [finding]})
        + "\n",
        encoding="utf-8",
    )
    assert critic._watch_lines(log) == ["the spine reads TAMPERED"]
