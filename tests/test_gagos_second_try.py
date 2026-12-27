"""A mission's goal is written once more when the first change did not hold
(2026-12-27, plan step 20).

Of 34 missions in December, 8 ended for good at a failing test or a reviewer's no.
So did 15 small goals, and on 12 of their files a later goal succeeded, written by
Claude after it had read why the first failed. Pinned here:

- the worker takes the first change out of its stage and has the second written,
  tested and reviewed exactly as the first was; there is no third;
- the writer sees its own change, why it did not hold, and what the tests it broke
  say; the ledger keeps the first change as history, no part of the task any more;
- it is asked only where asking helps: never when the tests could not run, no model
  answered, or the writer said why it made no edit.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from aios.maintenance import sandbox_tests as sb
from aios.operations import council_origination as co
from aios.runtime import gagos_writer as gw
from aios.runtime.gagos_writer import WriterRefused
from tests import test_gagos_colony as colony
from tests import test_gagos_mission_hour as hour_tests
from tests import test_gagos_mission_run as run_tests
from tests.test_gagos_daily import AFTER
from tools import gagos_daily as tool
from tools.gagos_daily_parts.missions import MissionWork

led, workshop = hour_tests.led, hour_tests.workshop
repo, world = run_tests.repo, run_tests.world
TEST, BASE, NEW = run_tests.TEST, run_tests.BASE, run_tests.NEW
BETTER = "it('starts', () => {});\nit('is bounded', () => {});\n"
CONTRACT = SimpleNamespace(mission_id="mission-0123456789ab", metadata={})
#: The full filter takes a name like this for a secret; the operator's plans are
#: shown it, as they are shown GAGOS's files (2026-12-27, the first real second try).
LONG = "test_a_long_list_shows_three_lines_and_counts_the_rest"
PASSED = run_tests._passed()
BROKE = sb.SandboxVerdict(
    sb.BROKE,
    "1 new test(s) it adds fail: a.test.ts",
    broken=("a.test.ts",),
    said=f"a.test.ts:3: in {LONG}\nE   assert 1 == 2",
)


# -- the worker --------------------------------------------------------------------


def _mission(world, *, write, verdicts, reviews=(), again=None):
    """The council's real execution of a mission, its writer and judges as given."""
    envelope, runtime, mission_id, (root, base) = world
    verdicts, reviews = list(verdicts), list(reviews)
    return co.run_gagos_mission(
        mission_id,
        envelope=envelope,
        runtime_root=runtime,
        repo_root=root,
        base_commit=base,
        write=write,
        verify=lambda edits: verdicts.pop(0),
        review=lambda edits, verdict: reviews.pop(0),
        again=again,
    )


@pytest.mark.parametrize(
    ("verdicts", "reviews", "why"),
    [
        ([BROKE, PASSED], [(True, "good")], "the sandbox: broke: 1 new test"),
        (
            [PASSED, PASSED],
            [(False, "claude: it tests the wrong thing"), (True, "good")],
            "the reviewer rejects: claude: it tests the wrong thing",
        ),
    ],
)
def test_the_second_change_is_judged_as_the_first_and_is_the_one_promoted(
    world, verdicts, reviews, why
) -> None:
    told = []

    def again(contract, reason):
        told.append(reason)
        return {TEST: BETTER}

    out = _mission(
        world,
        write=lambda contract: {TEST: NEW},
        verdicts=verdicts,
        reviews=reviews,
        again=again,
    )
    assert out == {"state": "completed", "reason": "", "files": {TEST: BETTER}}
    assert len(told) == 1 and told[0].startswith(why)


def test_a_second_change_that_does_not_hold_is_the_last(world) -> None:
    asked = []

    def again(contract, reason):
        asked.append(reason)
        return {TEST: BETTER}

    out = _mission(
        world,
        write=lambda contract: {TEST: NEW},
        verdicts=[PASSED, BROKE],
        reviews=[(False, "claude: no")],
        again=again,
    )
    assert out["state"] == "failed" and len(asked) == 1
    # Why it failed comes first: the operator is told by how the reason begins.
    assert out["reason"] == (
        "the sandbox: broke: 1 new test(s) it adds fail: a.test.ts; "
        "the first try: the reviewer rejects: claude: no"
    )


def test_a_model_that_cannot_be_reached_is_not_asked_again(world) -> None:
    from aios.core.llm import LLMError

    def write(contract):
        raise LLMError("You've hit your 5-hour limit")

    out = _mission(
        world, write=write, verdicts=[], again=lambda *a: pytest.fail("asked again")
    )
    assert out["state"] == "failed" and out["reason"].startswith("LLMError:")


def test_the_first_change_is_taken_out_of_the_stage(tmp_path) -> None:
    """What the first change made or changed, and the second leaves alone, is as it
    was before: promotion takes the whole stage."""
    folder = Path(TEST).parent.as_posix()
    kept, made = f"{folder}/kept.test.ts", f"{folder}/made.test.ts"
    (tmp_path / folder).mkdir(parents=True)
    (tmp_path / TEST).write_bytes(BASE.encode())
    (tmp_path / kept).write_bytes(b"as it was\r\n")
    contract = run_tests._contract(tmp_path, files=(TEST, kept, made))
    lease = {"workspace_path": str(tmp_path), "mission_id": contract.mission_id}
    contract = contract.model_copy(update={"metadata": {"staged_workspace": lease}})
    verdicts = [BROKE, PASSED]
    seen = []

    def again(contract, why):
        seen.append(why)
        return {TEST: BETTER}

    backend = gw.GagosWriterBackend(
        write=lambda c: {TEST: NEW, kept: "changed\n", made: "new\n"},
        verify=lambda edits: verdicts.pop(0),
        review=lambda edits, verdict: (True, "good"),
        again=again,
    )

    async def go():
        return await backend.reap(await backend.spawn(contract))

    result = asyncio.run(go())
    assert result.status == "completed" and result.files_touched == [TEST]
    assert (tmp_path / TEST).read_text(encoding="utf-8") == BETTER
    assert (tmp_path / kept).read_bytes() == b"as it was\r\n"
    assert not (tmp_path / made).exists()
    # The run's record is the second change's; the first is kept beside it.
    (entry,) = result.evidence["verification"]
    assert entry["returncode"] == 0
    first = result.evidence["first_try"]
    assert first["why"] == seen[0] and first["sandbox"]["outcome"] == sb.BROKE


# -- the writer --------------------------------------------------------------------


@pytest.fixture()
def writer(led, workshop, tmp_path, monkeypatch):
    """A mission over one file: its writer's answers, the sandbox's verdicts and the
    reviewers' word in the order a test sets."""
    prompts: list[str] = []
    set_by_test = SimpleNamespace(answers=[], verdicts=[], word="reject")
    monkeypatch.setattr(tool, "load_direction", lambda path: SimpleNamespace(notes=()))
    monkeypatch.setattr(
        tool,
        "run_change_tests",
        lambda trees, *, base_commit, changes: set_by_test.verdicts.pop(0),
    )

    def complete(prompt, system, rid):
        prompts.append(prompt)
        return set_by_test.answers.pop(0)

    tid = hour_tests._originated(led)
    set_by_test.work = MissionWork(
        led,
        tmp_path,
        "head",
        led.task(tid),
        region="r",
        complete=complete,
        reviewer=lambda prompt: (set_by_test.word, "wrong thing", "opus"),
    )
    set_by_test.tid, set_by_test.prompts = tid, prompts
    return set_by_test


def test_the_writer_sees_its_change_the_reason_and_what_the_tests_say(
    led, writer
) -> None:
    writer.answers[:], writer.verdicts[:] = [NEW, BETTER], [BROKE]
    work = writer.work
    assert work.verify(work.write(CONTRACT)).outcome == sb.BROKE
    assert work.again(CONTRACT, "the sandbox: broke: a.test.ts") == {TEST: BETTER}
    first, second = writer.prompts
    assert second.startswith(
        f"{first}\n\nThis goal was tried once already, with this change:\n\n--- a/"
    )
    assert "+it('stays bounded', () => {});" in second
    assert "It did not hold: the sandbox: broke: a.test.ts\n\n" in second
    assert f"What the failing tests say:\n\n{BROKE.said}\n\nAnswer the" in second
    # The first is history; the task is the second's, for its review and delivery.
    old, new = led.proposals()
    assert old["status"] == "refused" and "(set aside" in old["refusal"]
    assert new["status"] == "proposed" and new["new_text"] == BETTER
    assert led.task(writer.tid)["proposal_id"] == new["proposal_id"]
    assert [r["proposal_id"] for r in work._rows()] == [new["proposal_id"]]


def test_a_reviewers_no_is_told_and_the_repaired_change_is_reviewed_anew(
    led, writer
) -> None:
    writer.answers[:], writer.verdicts[:] = [NEW, BETTER], [PASSED, PASSED]
    work = writer.work
    edits = work.write(CONTRACT)
    accepted, why = work.review(edits, work.verify(edits))
    assert not accepted
    edits = work.again(CONTRACT, f"the reviewer rejects: {why}")
    assert (
        "It did not hold: the reviewer rejects: claude: wrong thing"
        in (writer.prompts[1])
    )
    assert "What the failing tests say" not in writer.prompts[1]
    writer.word = "accept"
    assert work.review(edits, work.verify(edits))[0]
    assert [p["status"] for p in led.proposals()] == ["refused", "accepted"]


def test_an_answer_a_check_refused_is_written_again(led, writer, monkeypatch) -> None:
    record = tool.record_one_file

    def refuse(led_, root, lint, job, *, model, raw, took, started):
        monkeypatch.setattr(tool, "record_one_file", record)
        refusal = "it names aios.security, which judges GAGOS"
        took(
            led_.record_proposal(
                job[0],
                **job[6],
                model=model,
                new_text=raw,
                verdict=None,
                refusal=refusal,
            )
        )

    monkeypatch.setattr(tool, "record_one_file", refuse)
    writer.answers[:] = [NEW, BETTER]
    with pytest.raises(WriterRefused, match="names aios.security"):
        writer.work.write(CONTRACT)
    assert writer.work.again(CONTRACT, "the writer: it names aios.security") == {
        TEST: BETTER
    }


@pytest.mark.parametrize("outcome", [sb.UNAVAILABLE, sb.UNTESTED])
def test_a_change_that_was_not_judged_by_a_test_is_not_written_again(
    writer, outcome
) -> None:
    writer.answers[:] = [NEW]
    writer.verdicts[:] = [sb.SandboxVerdict(outcome, "no test ran")]
    writer.work.verify(writer.work.write(CONTRACT))
    assert writer.work.again(CONTRACT, "why") is None and len(writer.prompts) == 1


def test_a_writer_that_said_why_it_made_no_edit_is_not_pressed(led, writer) -> None:
    assert writer.work.again(CONTRACT, "nothing was written") is None
    pid = led.record_proposal(
        hour_tests.Finding(TEST, hour_tests.TASK_RULE, ()),
        base_text=BASE,
        base_commit="head",
        model="m",
        new_text=None,
        verdict=None,
        refusal=f"{tool.NO_EDIT}: 'the setting stands in another file'",
    )
    writer.work.proposal_ids.append(pid)
    assert writer.work.again(CONTRACT, "the writer: no edit") is None
    assert not writer.prompts


# -- a colony's change ---------------------------------------------------------------


def test_one_writer_repairs_a_colonys_change_and_the_split_is_not_learned(
    tmp_path, monkeypatch
) -> None:
    prompts = []

    def complete(prompt, system, request_id):
        if system == colony.swarm.COLONY_DECOMPOSER_SYSTEM:
            return colony.SPLIT
        prompts.append(prompt)
        name = colony._name(prompt)
        return (
            f"File 1: {name}\n<<<<<<< SEARCH\n  const unused = 1;\n=======\n"
            ">>>>>>> REPLACE\n"
        )

    led, tid, work, memory = colony._mission(tmp_path, monkeypatch, complete=complete)
    laid = []
    monkeypatch.setattr(
        memory, "record_attempt", lambda *a, **kw: laid.append(kw["success"])
    )
    assert work.write(colony.CONTRACT) == {colony.REL: AFTER, colony.OTHER: AFTER}
    for r in work._rows():
        led.record_sandbox(r["proposal_id"], BROKE.to_json(), refusal=BROKE.refusal)
    work._verified = ({}, BROKE)
    # It repairs the first file and leaves the second alone.
    assert work.again(colony.CONTRACT, "the sandbox: broke") == {colony.REL: AFTER}
    asked = prompts[-1]
    assert "File 1: " in asked and "File 2: " in asked
    assert "Your part of this goal" not in asked and asked.count("--- a/") == 2
    # Tested, reviewed and delivered is the one file; the first try is history.
    (now,) = led.current_members(tid)
    assert now["rel"] == colony.REL and now["status"] == "proposed"
    assert len(led.group_members(tid)) == 3
    assert laid == [False] and work.colony is None
    assert [run["outcome"] for run in led.colony_runs()] == ["failed"]
