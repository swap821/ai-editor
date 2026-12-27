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

from aios.application.observability.how_it_went import Request
from aios.domain.capabilities.envelope import EnvelopeTerms
from aios.maintenance import daily_work as dw
from aios.operations import self_critic as sc
from tools import gagos_daily as tool
from tools.gagos_daily_parts import critic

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
    assert asked["request_id"].endswith(":own")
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


LOST = Request(
    NOW,
    "job",
    "failed",
    "Local inference error: Ollama chat failed: timed out",
    None,
    240.3,
    (("understood", 47.0), ("planned", 75.0), ("last step", 120.0)),
)


def _asks(monkeypatch, *requests: Request) -> None:
    monkeypatch.setattr(critic, "read_requests", lambda *a: requests)
    writes = {"Local inference error: Ollama chat failed: timed out": ["a/llm.py"]}
    monkeypatch.setattr(critic, "quote_writers", lambda root, q: writes.get(q, []))


def test_what_went_wrong_for_the_operator_is_asked_first_and_alone(
    world, monkeypatch
) -> None:
    """Among 40 other lines the real critic saw it and chose a lint warning."""
    _asks(monkeypatch, LOST)
    seen: list = []
    quote = "(understood after 47 s, planned after 75 s"
    answers = [[_goal(quote=quote, cite="E1")], [_goal(files=["Panel.jsx"], cite="E3")]]

    def complete(prompt, system, request_id):
        seen.append((prompt, system, request_id))
        return json.dumps({"goals": answers[len(seen) - 1]})

    assert len(_hour(world, complete)) == 2
    (first, its_rules, one), (second, usual_rules, other) = seen
    assert one != other, "the gateway takes each request once"
    assert (
        "E1 [operator's requests] a job of my operator failed after 240 s "
        "(understood after 47 s, planned after 75 s, last step after 120 s): "
        "Local inference error: Ollama chat failed: timed out; written in llm.py"
    ) in first
    assert "[self-model]" not in first and "[hour log]" not in first
    assert "operator's requests]" not in second and "E2 [self-model]" in second
    assert (its_rules, usual_rules) == (sc.THEIRS_SYSTEM, sc.CRITIC_SYSTEM)


def test_with_its_day_full_of_theirs_its_own_trouble_waits(world, monkeypatch) -> None:
    _asks(monkeypatch, LOST)
    quote = "(understood after 47 s, planned after 75 s"
    goals = [_goal(quote=quote, cite="E1"), _goal(["Panel.jsx"], quote, "E1")]
    seen: list = []
    assert len(_hour(world, _critic(goals, seen))) == sc.GOALS_PER_DAY
    assert len(seen) == 1


def test_a_long_wait_of_theirs_counts_and_a_quick_answer_does_not(monkeypatch) -> None:
    slow = Request(NOW, "question", "answered", "", 14.2, 30.0)
    quick = Request(NOW, "question", "answered", "", 1.2, 3.0)
    _asks(monkeypatch, slow, quick)
    lines = [critic._with_writers(Path(), r) for r in critic.long_waits((slow, quick))]
    assert lines == ["a question of my operator waited 14 s for its first word"]


def test_a_name_that_is_two_files_is_told_as_two() -> None:
    files = [
        "aios/core/self_model.py",
        "aios/operations/self_model.py",
        "aios/x/one.py",
    ]
    said = "my self_model.py and one.py stand still; voice.test.ts too"
    assert critic.same_names(files, [sc.Evidence("E1", "self-model", said)]) == [
        "- self_model.py is 2 files; name the one you mean: core/self_model.py, "
        "operations/self_model.py"
    ]


def test_the_critic_reads_what_the_operator_approved_and_repeats_none_of_it(
    world, monkeypatch, capsys
) -> None:
    own = "The README is the operator's vision. Never change it unless asked."
    monkeypatch.setattr(tool, "operator_sentences", lambda: (own,))
    seen: list = []
    told = {**_goal(), "goal": f"Guard this: {own}"}
    assert _hour(world, _critic([told], seen)) == []
    assert own in seen[0]["prompt"]
    assert "goal 1: it repeats the operator's own words" in capsys.readouterr().out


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


# -- A goal names a file that writes the words it quotes (2026-12-20) --------
#
# Three of the critic's goals named the nearest file it may change for trouble
# another file writes: proposing.py for tasks.py's SEARCH rule, proposing.py for
# the sandbox's new-tests rule, goal_jobs.py for tasks.py's writer brief. Each
# failed or was rejected; the fix was in a file GAGOS may not change.

SANDBOX_WRITER = "tools/hour_sandbox.py"
WORKBENCH_WRITER = "frontend/src/workbench/brief_words.py"


def _commit(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "writers")


def test_a_goal_on_a_file_that_does_not_write_its_quote_is_refused(
    world, capsys
) -> None:
    _commit(world.root, {SANDBOX_WRITER: 'WHY = "the sandbox refused it"\n'})
    assert _hour(world, _critic([_goal(files=("Panel.jsx",))])) == []
    assert world.led.tasks() == []
    out = capsys.readouterr().out
    assert (
        "goal 1: the words it quotes are written by hour_sandbox.py, which it "
        "does not name; GAGOS may not change it, so that fix is its operator's"
    ) in out


def test_an_editable_writer_is_named_without_the_operator(world, capsys) -> None:
    _commit(world.root, {WORKBENCH_WRITER: 'WHY = "the sandbox refused it"\n'})
    assert _hour(world, _critic([_goal(files=("Panel.jsx",))])) == []
    out = capsys.readouterr().out
    assert (
        "goal 1: the words it quotes are written by brief_words.py, which it "
        "does not name)"
    ) in out
    assert "its operator's" not in out


def test_two_fenced_writers_are_named_as_them(world, capsys) -> None:
    _commit(
        world.root,
        {
            "tools/hour_a.py": 'WHY = "the sandbox refused it"\n',
            "tools/hour_b.py": 'WHY = "the sandbox refused it"\n',
        },
    )
    assert _hour(world, _critic([_goal(files=("Panel.jsx",))])) == []
    assert (
        "written by hour_a.py, hour_b.py, which it does not name; GAGOS may not "
        "change them, so that fix is its operator's"
    ) in capsys.readouterr().out


def test_writers_past_three_are_counted(world, capsys) -> None:
    _commit(
        world.root,
        {f"tools/hour_{c}.py": 'WHY = "the sandbox refused it"\n' for c in "abcd"},
    )
    assert _hour(world, _critic([_goal(files=("Panel.jsx",))])) == []
    assert (
        "written by hour_a.py, hour_b.py, hour_c.py and 1 more, which it does not name"
        in capsys.readouterr().out
    )


def test_a_goal_naming_the_writer_of_its_quote_is_set(world) -> None:
    _commit(world.root, {WORKBENCH_WRITER: 'WHY = "the sandbox refused it"\n'})
    taken = _hour(world, _critic([_goal(files=("brief_words.py",))]))
    assert len(taken) == 1
    (task,) = world.led.tasks()
    assert task["files"] == [WORKBENCH_WRITER]


def test_a_goal_on_a_file_its_quoted_line_names_is_set(world) -> None:
    """The hour-log line names spineFlashBridge.test.ts: a goal on
    spineFlashBridge.ts is about the file the trouble was in."""
    _commit(world.root, {SANDBOX_WRITER: 'WHY = "the sandbox refused it"\n'})
    assert len(_hour(world, _critic([_goal()]))) == 1


def test_a_self_model_quote_is_not_held_to_its_writer(world) -> None:
    _commit(world.root, {SANDBOX_WRITER: 'GAP = "my proposals\' own new tests fail"\n'})
    goal = _goal(
        files=("Panel.jsx",), quote="my proposals' own new tests fail", cite="E1"
    )
    assert len(_hour(world, _critic([goal]))) == 1


def test_a_line_names_a_file_only_whole_and_outside_its_quoted_values() -> None:
    from tools.gagos_daily_parts.critic import _names_in

    assert _names_in("2 refusal(s), e.g. day.py: x", "aios/core/day.py")
    assert _names_in("tsc found errors in spineFlashBridge.test.ts", BRIDGE)
    assert not _names_in("2 refusal(s), e.g. today.py: x", "aios/core/day.py")
    assert not _names_in(
        "where: `@pytest.mark.parametrize(required_approvals)`",
        "aios/core/approvals.py",
    )
    assert not _names_in(
        "its line 4 is not a line of the file: 'spineFlashBridge'", BRIDGE
    )


def test_values_a_refusal_quotes_are_not_words_a_file_writes(tmp_path) -> None:
    from tools.gagos_daily_parts import critic

    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-q", "-b", "master")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(
        root,
        {
            "tasks_words.py": 'MISS = "is not a line of the file"\n',
            "target_code.py": 'ERR = "bad input value here"\n',
            "only_docs.py": '"""is not a line of the file"""\n',
            "tests/test_words.py": 'X = "is not a line of the file"\n',
        },
    )
    quote = "its line 4 is not a line of the file: 'raise ValueError(\"bad input value here\")'"
    assert critic.quote_writers(root, quote) == ["tasks_words.py"]


def test_messages_built_from_pieces_find_their_writer(tmp_path) -> None:
    from tools.gagos_daily_parts import critic

    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-q", "-b", "master")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(
        root,
        {
            "edits_words.py": (
                "def why(n, found):\n"
                '    return f"edit {n}\'s SEARCH " + (\n'
                '        "is not in the file" if not found else f"matches {found} places"\n'
                "    )\n"
            )
        },
    )
    quote = "edit 1's SEARCH is not in the file (it begins 'organ_reason,')"
    assert critic.quote_writers(root, quote) == ["edits_words.py"]


def test_a_check_that_cannot_run_lets_the_goal_through_and_says_so(
    world, capsys, monkeypatch
) -> None:
    from tools.gagos_daily_parts import critic

    def broken(root, quote):
        raise OSError("disk gone")

    monkeypatch.setattr(critic, "quote_writers", broken)
    assert len(_hour(world, _critic([_goal(files=("Panel.jsx",))]))) == 1
    assert (
        "could not read who writes the words a goal quotes (OSError: disk gone)"
        in capsys.readouterr().out
    )


def test_mixed_writers_mark_the_ones_gagos_may_not_change(world, capsys) -> None:
    _commit(
        world.root,
        {
            SANDBOX_WRITER: 'WHY = "the sandbox refused it"' + chr(10),
            WORKBENCH_WRITER: 'WHY = "the sandbox refused it"' + chr(10),
        },
    )
    assert _hour(world, _critic([_goal(files=("Panel.jsx",))])) == []
    out = capsys.readouterr().out
    assert (
        "written by brief_words.py, hour_sandbox.py (not GAGOS's), which it "
        "does not name)"
    ) in out


def test_a_writer_gagos_may_change_is_never_hidden_past_three(world, capsys) -> None:
    line = 'WHY = "the sandbox refused it"' + chr(10)
    _commit(
        world.root,
        {
            "aios/hour_a.py": line,
            "aios/hour_b.py": line,
            "aios/hour_c.py": line,
            WORKBENCH_WRITER: line,
        },
    )
    assert _hour(world, _critic([_goal(files=("Panel.jsx",))])) == []
    assert (
        "written by brief_words.py, hour_a.py (not GAGOS's), hour_b.py "
        "(not GAGOS's) and 1 more, which it does not name)"
    ) in capsys.readouterr().out
