"""Inside the operator's envelope the Memory queen advises; it does not defer
(2026-12-08).

The 11:50 hour of 12-08 sent gt-0303a7fa7b, a fix to
``aios/core/model_availability.py``, to the council, and the Memory queen
deferred it: "3 relevant prior failure(s) to weigh", three real lessons about
that module. Inside the envelope no one weighs a deferral: the slot was spent
(``SLOT_SPENT``), the goal was never tried again, and no hour named it. Asked
whether the lessons should go to the worker or the goal wait for his word, the
operator said: "three lessons to workers".

Pinned here:

* a GAGOS mission holding an envelope slot, with relevant lessons, is advised
  (``allow_with_approval``, YELLOW, the lessons as its constraints) and is not
  a blocking verdict; a real council deliberation leaves it awaiting approval;
* a strong match still denies; outside the envelope a deferral stays one;
* the worker's writers are told the lessons, through the privacy filter, at
  most three, each bounded; a deferral or a denial gives none;
* the queen recognises exactly what GAGOS's origination sends.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from aios import config
from aios.council.queen_verdict import has_blocking_verdict
from aios.council.queens import memory as memory_queen
from aios.council.queens.memory import MemoryQueen, within_envelope
from aios.council.reasoning import MemoryRetrieval
from aios.runtime.contracts import MissionContract
from tests.test_gagos_agent_workers import GOAL, REL, project  # noqa: F401
from tools import gagos_daily as tool
from tools.gagos_daily_parts import missions as mission_part

CODE = "aios/core/model_availability.py"
LESSONS = [
    "prior failure [AssertionError]: aios.core.model_availability.is_unavailable "
    "deletes the (provider, model) entry when it has expired",
    "prior failure [KeyError]: an expired entry cannot be deleted twice",
    "prior failure [NegativeControlFailure]: a never-marked pair is available",
]
SLOT = {
    "envelope_id": "envelope-11cfa4ebc2564aac",
    "slot": 3,
    "of": 10,
    "slot_digest": "d" * 64,
}


class Retriever:
    def __init__(self, cautions, block=False) -> None:
        self.result = MemoryRetrieval(hints=[], cautions=list(cautions), block=block)

    def retrieve(self, query, principal=None):
        return self.result


def _contract(*, created_by="gagos", slot=SLOT) -> MissionContract:
    return MissionContract(
        mission_id="mission-0123456789ab",
        goal="Make the usage-limit pattern match Claude Code's 5-hour message.",
        worker_type="hybrid_plan_worker",
        created_by=created_by,
        workspace_root=".",
        allowed_files=[CODE],
        metadata={"envelope": dict(slot)} if slot is not None else {},
    )


@pytest.fixture(autouse=True)
def _reasoning_on(monkeypatch):
    monkeypatch.setattr(config, "COUNCIL_REASONING", True)


def test_inside_the_envelope_lessons_advise_and_do_not_block() -> None:
    verdict = MemoryQueen(Retriever(LESSONS)).review(_contract())
    assert verdict.verdict == "allow_with_approval", verdict.reason
    assert verdict.risk == "YELLOW"
    assert verdict.metadata["advisory"] is True
    assert verdict.metadata["cautions"] == LESSONS
    assert verdict.constraints[: len(LESSONS)] == LESSONS
    assert "given to the worker" in verdict.reason
    assert not has_blocking_verdict([verdict])


def test_a_strong_match_says_no_and_that_is_a_warning() -> None:
    """It stopped the mission by itself until 2026-12-29."""
    verdict = MemoryQueen(Retriever(LESSONS, block=True)).review(_contract())
    assert verdict.verdict == "deny" and verdict.warns
    assert not has_blocking_verdict([verdict])


@pytest.mark.parametrize(
    "contract",
    [
        _contract(slot=None),  # no slot: not inside the envelope
        _contract(created_by="operator:e2f262a7"),  # his route, a slot or not
        _contract(slot={**SLOT, "slot_digest": ""}),  # a slot that names nothing
        _contract(slot={**SLOT, "envelope_id": ""}),
    ],
)
def test_outside_the_envelope_a_deferral_stays_one(contract) -> None:
    verdict = MemoryQueen(Retriever(LESSONS)).review(contract)
    assert verdict.verdict == "defer" and verdict.warns
    assert not has_blocking_verdict([verdict])


def test_no_lesson_no_advice() -> None:
    verdict = MemoryQueen(Retriever([])).review(_contract())
    assert verdict.verdict == "allow"
    assert "advisory" not in verdict.metadata


def test_the_queen_knows_what_gagos_origination_sends(tmp_path) -> None:
    """The names the queen reads are the ones the origination writes."""
    from aios.operations import council_origination as co
    from tests.test_gagos_council_origination import (
        Council,
        _envelope,
        _originate,
    )

    assert memory_queen.ENVELOPE_ORIGINATOR == co.GAGOS_ORIGINATOR
    council = Council()
    out = _originate(tmp_path, _envelope(tmp_path), council)
    assert out["state"] == "awaiting_approval"
    (request,) = council.asked
    assert memory_queen.ENVELOPE_KEY in request.metadata
    assert within_envelope(request)


def test_a_real_deliberation_with_lessons_awaits_approval(tmp_path) -> None:
    """The whole council, with the queen advising: the mission is recorded
    awaiting approval, and the contract the worker will run carries the
    lessons in its council verdicts."""
    from aios.core.autonomy import UNGOVERNED_FIXTURE
    from aios.council import CouncilOrchestrator
    from aios.operations import council_origination as co
    from aios.runtime.run_ledger import RunLedgerStore
    from tests.test_gagos_council_origination import Council, _envelope, _originate

    council = Council()
    _originate(tmp_path, _envelope(tmp_path), council)
    (request,) = council.asked
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    run = CouncilOrchestrator(
        runtime_root=runtime,
        memory=MemoryQueen(Retriever(LESSONS)),
        emergency_stop=UNGOVERNED_FIXTURE,
    ).deliberate(request)
    assert run.report.status == "awaiting_approval", run.report
    ledger = RunLedgerStore(runtime).read(request.mission_id)
    assert tool.memory_lessons(ledger.contract.metadata) == LESSONS
    assert co.GAGOS_ORIGINATOR == ledger.contract.created_by


def _verdicts(verdict: str, cautions, *, advisory=True) -> dict:
    meta = {"cautions": list(cautions)}
    if advisory:
        meta["advisory"] = True
    return {
        "council_verdicts": [
            {"queen": "planner", "verdict": "allow_with_approval", "metadata": {}},
            {"queen": "memory", "verdict": verdict, "metadata": meta},
        ]
    }


def test_the_lessons_the_worker_is_given() -> None:
    assert tool.memory_lessons(_verdicts("allow_with_approval", LESSONS)) == LESSONS
    many = [f"lesson {i}" for i in range(7)]
    assert len(tool.memory_lessons(_verdicts("allow_with_approval", many))) == 3
    long = ["x" * 5000]
    (one,) = tool.memory_lessons(_verdicts("allow_with_approval", long))
    assert len(one) == mission_part.MAX_LESSON_CHARS == 600
    # Her no reaches a worker only when the operator wants the job all the same.
    assert tool.memory_lessons(_verdicts("defer", LESSONS)) == LESSONS
    assert tool.memory_lessons(_verdicts("deny", LESSONS, advisory=False)) == LESSONS
    assert tool.memory_lessons(_verdicts("allow", [])) == []
    assert tool.memory_lessons({}) == [] and tool.memory_lessons(None) == []


def test_the_writer_is_told_the_lessons_through_the_privacy_filter(
    project,  # noqa: F811
    monkeypatch,
) -> None:
    root, head, led = project
    tid = led.add_task(REL, GOAL, said_by="operator")
    work = tool.MissionWork(led, root, head, led.task(tid), region="r")
    redacted = []

    def redact(text):
        redacted.append(text)
        return f"<{text}>"

    monkeypatch.setattr(tool, "egress_redact", redact)
    contract = SimpleNamespace(
        mission_id="mission-0123456789ab",
        metadata=_verdicts("allow_with_approval", LESSONS[:2]),
    )
    context = work._context(contract)
    told = [n for n in context["notes"] if "earlier failure" in n]
    assert told == [
        "A lesson from an earlier failure on this code, which the council's "
        f"memory holds; weigh it: <{lesson}>"
        for lesson in LESSONS[:2]
    ]
    assert all(lesson in redacted for lesson in LESSONS[:2])
    # The notes are what every writer and agent is shown (facts carry them).
    assert set(told) <= set(context["facts"])
    # Without the advice, nothing is said.
    quiet = work._context(SimpleNamespace(mission_id="m", metadata={}))
    assert not [n for n in quiet["notes"] if "earlier failure" in n]
