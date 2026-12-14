"""A mission's writer is asked once more when its edit quotes text its file
does not have (2026-12-14, the operator's yes).

Four missions failed on their writer's first answer because an edit's SEARCH
was not in the file (three on 12-13), and each mission ended there. Pinned
here:

- the writer is asked once more, told the refusal and shown the file's lines
  nearest what it quoted (as it was shown the file, masked);
- the second answer is the change; the first stays recorded, refused, and is
  set aside as an earlier attempt's;
- it is asked once more only: a second miss fails the mission as before;
- any other refusal is not asked again;
- the check itself stays exact.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from aios.maintenance.daily_work import (
    ProposalRefused,
    StaticVerdict,
    apply_edits,
    missed_search,
    nearest_lines,
    parse_edits,
)
from aios.runtime.gagos_writer import WriterRefused
from tests import test_gagos_mission_hour as hour_tests
from tools import gagos_daily as tool
from tools.gagos_daily_parts.missions import MissionWork

led, workshop = hour_tests.led, hour_tests.workshop
BASE, NEW = hour_tests.BASE, hour_tests.NEW
CONTRACT = SimpleNamespace(mission_id="mission-0123456789ab", metadata={})


def _edit(search: str, replace: str) -> str:
    return f"<<<<<<< SEARCH\n{search}=======\n{replace}>>>>>>> REPLACE\n"


#: BASE is ``it('starts', () => {});``; the writer misquotes its spacing.
MISS = _edit("it('starts', () => { });\n", NEW)
GOOD = _edit(BASE, NEW)


# -- which SEARCH missed, and the lines nearest it ---------------------------------


def test_the_first_search_not_in_its_file_is_found_with_the_text_it_applies_to():
    text = "a\nb\nc\n"
    raw = _edit("a\n", "A\n") + _edit("x\n", "X\n") + _edit("y\n", "Y\n")
    assert missed_search(raw, [text], labelled=False) == ("A\nb\nc\n", "x\n")


def test_no_search_is_missed_when_each_is_found():
    assert missed_search(_edit("b\n", "B\n"), ["a\nb\n"], labelled=False) is None


@pytest.mark.parametrize(
    "raw",
    [
        # Found twice before any miss: refused for that, not asked again.
        _edit("a\n", "A\n") + _edit("x\n", "X\n"),
        # Not an edit that parses.
        "<<<<<<< SEARCH\nx\n",
    ],
)
def test_an_answer_that_fails_another_way_first_has_no_missed_search(raw):
    assert missed_search(raw, ["a\na\n"], labelled=False) is None


def test_a_labelled_answers_missed_search_is_its_files():
    raw = "File 1\n" + _edit("a\n", "A\n") + "File 2\n" + _edit("x\n", "X\n")
    assert missed_search(raw, ["a\nb\n", "c\nd\n"], labelled=True) == (
        "c\nd\n",
        "x\n",
    )


def test_a_label_of_a_file_the_task_does_not_have_is_no_missed_search():
    raw = "File 3\n" + _edit("x\n", "X\n")
    assert missed_search(raw, ["a\n", "b\n"], labelled=True) is None


def test_the_nearest_lines_surround_the_line_most_like_the_first_one_missing():
    text = "\n".join(f"line {k}" for k in range(1, 21)) + "\n"
    # Its first line is in the file; its second is a misquote of line 12.
    near = nearest_lines(text, "line 1\nline  12\n", around=2)
    assert near == "line 10\nline 11\nline 12\nline 13\nline 14"


def test_a_blank_search_has_no_nearest_lines():
    assert nearest_lines("a\nb\n", "\n  \n") == ""


def test_the_check_itself_stays_exact():
    with pytest.raises(ProposalRefused, match="SEARCH is not in the file"):
        apply_edits(BASE, [("it('starts', () => { });\n", NEW)])


# -- the mission's writer ----------------------------------------------------------


@pytest.fixture()
def writer(led, workshop, tmp_path, monkeypatch):
    """A mission over one file whose writer answers in the order a test sets,
    its answers read as the workshop reads them (``parse_edits``: a SEARCH
    not in the file is refused) with no linter."""
    monkeypatch.setattr(tool, "load_direction", lambda path: SimpleNamespace(notes=()))

    def record_one_file(led_, root, lint, job, *, model, raw, took, started):
        f, common = job[0], dict(job[6], model=model)
        try:
            new = parse_edits(raw, original=job[2])
        except ProposalRefused as exc:
            took(
                led_.record_proposal(
                    f, **common, new_text=None, verdict=None, refusal=str(exc)
                )
            )
            return
        took(
            led_.record_proposal(
                f, **common, new_text=new, verdict=StaticVerdict(True, "", 1)
            )
        )

    monkeypatch.setattr(tool, "record_one_file", record_one_file)
    prompts: list[str] = []
    answers: list[str] = []

    def complete(prompt, system, rid):
        prompts.append(prompt)
        return answers.pop(0)

    tid = hour_tests._originated(led)
    work = MissionWork(
        led,
        tmp_path,
        "head",
        led.task(tid),
        region="r",
        complete=complete,
        reviewer=lambda prompt: ("accept", "fine", "claude-opus"),
    )
    return SimpleNamespace(work=work, prompts=prompts, answers=answers)


def test_a_writer_whose_search_missed_is_asked_once_more_and_its_answer_is_the_change(
    led, writer, capsys
):
    writer.answers[:] = [MISS, GOOD]
    assert writer.work.write(CONTRACT) == {hour_tests.TEST: NEW}
    first, again = writer.prompts
    assert first == "the prompt"
    assert again.startswith("the prompt\n\nYour last answer could not be applied: ")
    assert "an edit's SEARCH is not in the file (it begins" in again
    # Where the quote stops matching, as apply_edits says it.
    assert "its line 1 is not a line of the file" in again
    # The file's line it misquoted, as it was shown it.
    assert "it('starts', () => {});" in again
    # The miss is said in the hour's log; the answer recorded is the second.
    assert "the writer: an edit's SEARCH is not in the file" in capsys.readouterr().out
    (proposed,) = led.proposals()
    assert proposed["status"] == "proposed" and proposed["new_text"] == NEW


def test_it_is_asked_once_more_only(writer):
    writer.answers[:] = [MISS, MISS, GOOD]
    with pytest.raises(WriterRefused, match="SEARCH is not in the file"):
        writer.work.write(CONTRACT)
    assert len(writer.prompts) == 2


def test_another_refusal_is_not_asked_again(writer):
    writer.answers[:] = ["no edit at all", GOOD]
    with pytest.raises(WriterRefused, match="the answer has no edit"):
        writer.work.write(CONTRACT)
    assert len(writer.prompts) == 1


def test_an_answer_that_applies_is_asked_once(writer):
    writer.answers[:] = [GOOD]
    assert writer.work.write(CONTRACT) == {hour_tests.TEST: NEW}
    assert writer.prompts == ["the prompt"]


# -- a colony's part ---------------------------------------------------------------


def test_a_colony_part_whose_search_missed_is_asked_again_on_its_own(
    tmp_path, monkeypatch
):
    """gt-e7d37492c9, 12-14 09:50: a colony of two parts, one part's writer
    misquoted its file. Each part is asked again on its own; the other part
    is asked once, and the colony's change is both parts'."""
    from tests import test_gagos_colony as colony
    from tests.test_gagos_daily import AFTER

    good = "<<<<<<< SEARCH\n  const unused = 1;\n=======\n>>>>>>> REPLACE\n"
    miss = "<<<<<<< SEARCH\n  const unused = 2;\n=======\n>>>>>>> REPLACE\n"
    asked: dict[str, int] = {}

    def complete(prompt, system, request_id):
        if system == colony.swarm.COLONY_DECOMPOSER_SYSTEM:
            return colony.SPLIT
        name = colony._name(prompt)
        asked[name] = asked.get(name, 0) + 1
        again = "Your last answer could not be applied" in prompt
        edit = miss if name == "Other.jsx" and not again else good
        return f"File 1: {name}\n{edit}"

    led, tid, work, _memory = colony._mission(tmp_path, monkeypatch, complete=complete)
    assert work.write(colony.CONTRACT) == {colony.REL: AFTER, colony.OTHER: AFTER}
    assert asked == {"Panel.jsx": 1, "Other.jsx": 2}
    members = led.group_members(tid)
    assert len(members) == 2 and all(r["status"] == "proposed" for r in members)
