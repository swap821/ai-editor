"""GAGOS speaks first: the brief it gives the operator when he opens the face.

2026-11-24, the operator: "remember GAGOS ~ jarvis, it should honestly behave
like one". Pinned here: the brief is facts read from GAGOS's own stores (what
it did since he last looked, what waits on him, what broke), composed without a
model; it reads and never writes; a signed-in operator reads it without a fresh
re-authentication, and nobody else reads it at all.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from aios.api.main import app
from aios.api.routes import gagos_tasks
from aios.application.observability.brief import (
    MAX_LINES,
    Facts,
    organs_waiting_on_operator,
    compose,
    ledger_facts,
    watch_runs,
)
from aios.maintenance.daily_work import DailyLedger

NOW = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(hours=12)
PR = "https://github.com/swap821/ai-editor/pull/{}"
LIVE = {"live": True}


def _facts(**kw) -> Facts:
    base = dict(
        since=SINCE,
        now=NOW,
        mission_envelope=LIVE,
        skill_envelope=LIVE,
        hours=(
            {
                "day": "2026-11-24T08",
                "status": "ran",
                "reason": None,
                "updated_at": (NOW - timedelta(minutes=10)).isoformat(),
            },
        ),
    )
    return Facts(**{**base, **kw})


def test_nothing_to_say_is_a_quiet_brief() -> None:
    told = compose(_facts())
    assert told.quiet
    assert (told.did, told.waiting, told.broke) == ((), (), ())


def test_what_it_did_since_he_last_looked() -> None:
    told = compose(
        _facts(
            deliveries=(
                {
                    "pr_url": PR.format(741),
                    "created_at": (NOW - timedelta(hours=2)).isoformat(),
                },
                {
                    "pr_url": PR.format(741),
                    "created_at": (NOW - timedelta(hours=2)).isoformat(),
                },
                {
                    "pr_url": PR.format(700),
                    "created_at": (NOW - timedelta(days=3)).isoformat(),
                },
            ),
            merged=frozenset({PR.format(700), PR.format(741)}),
            proposal_statuses=(
                "delivered",
                "delivered",
                "rejected",
                "refused",
                "refused",
            ),
            goals_taken=1,
        )
    )
    assert told.did == (
        "Delivered 1 pull request: #741.",
        "Its changes: 2 accepted, 1 rejected by its reviewer, 2 refused before review.",
        "Took 1 goal.",
    ), "only what happened since he last looked"
    assert told.waiting == ()


def test_what_waits_on_him() -> None:
    told = compose(
        _facts(
            deliveries=(
                {"pr_url": PR.format(752), "created_at": SINCE.isoformat()},
                {"pr_url": PR.format(749), "created_at": SINCE.isoformat()},
                {"pr_url": PR.format(700), "created_at": SINCE.isoformat()},
            ),
            merged=frozenset({PR.format(700)}),
            mission_envelope={"live": False, "reason": "the envelope has expired"},
            skill_envelope={
                "live": False,
                "reason": "the operator has not signed an envelope",
            },
            organ_waits=(
                (
                    44,
                    "Golden Mission and Endurance Evaluation",
                    "Operator attestation of the cohort at master 09022036: [5, 5, 5]",
                ),
            ),
        )
    )
    assert told.waiting == (
        "GAGOS's pull request #749 is not yet seen merged.",
        "GAGOS's pull request #752 is not yet seen merged.",
        "No mission envelope is live (the envelope has expired), so GAGOS starts no council missions.",
        "No skill envelope is live (the operator has not signed an envelope), so GAGOS activates no skills.",
        "Organ 44 (Golden Mission and Endurance Evaluation) waits on you: "
        "Operator attestation of the cohort at master 09022036.",
    )


def test_what_broke() -> None:
    hours = (
        {
            "day": "2026-11-24T05",
            "status": "blocked",
            "reason": "C:\\gdw has uncommitted changes",
            "updated_at": (NOW - timedelta(hours=4)).isoformat(),
        },
        {
            "day": "2026-11-24T04",
            "status": "ran",
            "reason": "propose exited 1",
            "updated_at": (NOW - timedelta(hours=5)).isoformat(),
        },
        {
            "day": "2026-11-23T10",
            "status": "blocked",
            "reason": "before he last looked",
            "updated_at": (NOW - timedelta(days=1)).isoformat(),
        },
    )
    told = compose(_facts(stop_engaged=True, hours=hours))
    assert told.broke == (
        "The emergency stop is engaged; GAGOS does nothing until you clear it.",
        "Hour 2026-11-24T05 was blocked: C:\\gdw has uncommitted changes.",
        "Hour 2026-11-24T04 failed: propose exited 1.",
        "GAGOS's hourly job has been silent for 4 hours (last at 2026-11-24 05:00 UTC).",
    )


def _last_hour(ago: timedelta) -> dict:
    ended = (NOW - ago).isoformat()
    ran = {"day": "x", "status": "ran", "reason": None, "updated_at": ended}
    return {"hours": (ran,)}


def _every_half_hour(back: timedelta) -> tuple[datetime, ...]:
    steps = int(back / timedelta(minutes=30))
    return tuple(NOW - back + timedelta(minutes=30) * n for n in range(steps + 1))


def test_a_laptop_that_slept_is_not_a_job_gone_silent() -> None:
    """The first morning message said "silent for 39 hours": the laptop had slept,
    which is the operator's choice (2026-12-27)."""
    slept = _last_hour(timedelta(hours=39, minutes=20))
    before = NOW - timedelta(hours=39, minutes=26)
    assert compose(_facts(**slept, watch_runs=(before, NOW))).broke == ()


def test_only_the_hours_awake_count_as_silence() -> None:
    hour = _last_hour(timedelta(hours=39))
    runs = _every_half_hour(timedelta(hours=5))
    assert compose(_facts(**hour, watch_runs=runs)).broke == (
        "GAGOS's hourly job has been silent for 5 hours in which the laptop was "
        "awake (last at 2026-11-22 18:00 UTC).",
    )
    awake = _every_half_hour(timedelta(hours=39))
    assert compose(_facts(**hour, watch_runs=awake)).broke == (
        "GAGOS's hourly job has been silent for 39 hours (last at 2026-11-22 18:00 UTC).",
    )


def test_when_the_watch_is_silent_too_it_is_said_as_what_it_is() -> None:
    """Asleep, or both dead: from here that cannot be told apart."""
    hour = _last_hour(timedelta(hours=39))
    runs = (NOW - timedelta(hours=39, minutes=10),)
    assert compose(_facts(**hour, watch_runs=runs)).broke == (
        "Neither GAGOS's hourly job nor its watch has run since 2026-11-22 18:00 UTC. "
        "After a sleep both start again by themselves within the hour.",
    )


def test_when_the_watch_ran_is_read_from_the_end_of_its_log(tmp_path) -> None:
    log = tmp_path / "health_watch.jsonl"
    assert watch_runs(log) is None, "no watch here: every hour counts"
    long_ago = [NOW - timedelta(days=99)] * 3000
    times = [*long_ago, NOW - timedelta(hours=2), NOW - timedelta(hours=1)]
    log.write_text(
        "\n".join(json.dumps({"ts": t.isoformat(), "findings": []}) for t in times)
        + '\n{"ts": "cut o',
        encoding="utf-8",
    )
    runs = watch_runs(log)
    assert runs[-2:] == (NOW - timedelta(hours=2), NOW - timedelta(hours=1))
    assert len(runs) < 3000, "a year of runs is not read for every brief"


def test_a_job_that_never_ran_says_so() -> None:
    assert compose(_facts(hours=())).broke == (
        "GAGOS's hourly job has no recorded hour.",
    )


def test_a_long_list_is_counted_never_dropped() -> None:
    deliveries = tuple(
        {"pr_url": PR.format(n), "created_at": SINCE.isoformat()}
        for n in range(700, 710)
    )
    told = compose(_facts(deliveries=deliveries))
    waiting = told.as_dict()["waiting"]
    assert len(waiting) == MAX_LINES
    assert waiting[-1] == f"and {10 - (MAX_LINES - 1)} more"
    assert len(told.as_dict(whole=True)["waiting"]) == 10, "the doorbell sees all"


def test_the_brief_and_the_self_model_name_the_same_organs() -> None:
    """One rule decides whose an organ that is not green is (2026-11-24: the
    brief and GAGOS's self-model each had their own, and named different
    organs). The brief's waiting organs are exactly the self-model's."""
    from aios.operations import self_model

    organs = [
        {
            "organ_id": 44,
            "name": "Golden",
            "status": "yellow",
            "known_blockers": ["Operator attestation of the cohort at 09022036"],
        },
        {
            "organ_id": 55,
            "name": "Reel",
            "status": "yellow",
            "known_blockers": ["STALE ATTESTATION (recorded 3619eea9)"],
        },
        {
            "organ_id": 46,
            "name": "Learning",
            "status": "yellow",
            "known_blockers": ["Outside-machine residual: a human red-team"],
        },
        {"organ_id": 9, "name": "Caps", "status": "green", "known_blockers": []},
    ]
    in_brief = {organ_id for organ_id, _, _ in organs_waiting_on_operator(organs)}
    in_model = {
        int(g.key.split(":")[1])
        for g in self_model.organ_gaps(organs)
        if g.owner == self_model.OPERATOR
    }
    assert in_brief == in_model == {44, 55}


def test_a_blocker_no_signature_can_discharge_is_not_his() -> None:
    """2026-11-29: organ 55's one blocker says an operator signature cannot
    discharge it, and names attestation to say so; the brief told him it
    waited on him."""
    from aios.operations import self_model

    reel = {
        "organ_id": 55,
        "name": "Reel",
        "status": "yellow",
        "known_blockers": [
            "Outside-machine — NOT dischargeable by an operator signature. An "
            "attestation is a human saying 'I observed this'; it cannot make a "
            "second machine exist."
        ],
    }
    assert organs_waiting_on_operator([reel]) == ()
    assert [g.owner for g in self_model.organ_gaps([reel])] == [self_model.OUTSIDE]


def test_the_ledger_is_read_read_only(tmp_path) -> None:
    led = DailyLedger(tmp_path / "ledger.db")
    led.record_delivery(
        "gd-1", branch="gagos/daily", outcome="delivered", pr_url=PR.format(751)
    )
    led.record_merged(PR.format(700))
    led.record_day("2026-11-24T08", "ran")
    before = (tmp_path / "ledger.db").read_bytes()
    found = ledger_facts(
        tmp_path / "ledger.db", datetime.now(timezone.utc) - timedelta(hours=1)
    )
    assert [d["pr_url"] for d in found["deliveries"]] == [PR.format(751)]
    assert found["merged"] == frozenset({PR.format(700)})
    assert found["hours"][0]["day"] == "2026-11-24T08"
    assert (tmp_path / "ledger.db").read_bytes() == before, "the brief never writes"
    assert ledger_facts(tmp_path / "missing.db", NOW) == {}


# -- the route -------------------------------------------------------------------


class _Envelope:
    def __init__(self, status) -> None:
        self._status = status

    def status(self):
        return self._status


@pytest.fixture()
def brief_env(tmp_path, monkeypatch):
    # Last night's backup.
    monkeypatch.setattr(gagos_tasks.config, "BACKUP_DIR", tmp_path)
    (tmp_path / "gagos-20261124T033000Z.tar.gz").write_bytes(b"")
    led = DailyLedger(tmp_path / "ledger.db")
    led.record_delivery(
        "gd-1", branch="gagos/daily", outcome="delivered", pr_url=PR.format(752)
    )
    led.record_day("2026-11-24T08", "ran")
    organs = tmp_path / "organs.json"
    organs.write_text(
        json.dumps(
            [
                {
                    "organ_id": 44,
                    "name": "Golden",
                    "status": "yellow",
                    "condition_verdicts": {"C10": "WAITING - operator attestation"},
                    "known_blockers": [
                        "Operator attestation of the cohort at 09022036"
                    ],
                },
            ]
        ),
        encoding="utf-8",
    )
    overrides = {
        gagos_tasks.get_gagos_task_ledger: lambda: led,
        gagos_tasks.get_gagos_envelope_authority: lambda: _Envelope(
            {"live": False, "reason": "the envelope has expired"}
        ),
        gagos_tasks.get_gagos_skill_envelope_authority: lambda: _Envelope(
            {"live": True}
        ),
        gagos_tasks.get_organ_ledger_path: lambda: organs,
        gagos_tasks._stop_engaged: lambda: False,
    }
    app.dependency_overrides.update(overrides)
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            yield client
    finally:
        for key in overrides:
            app.dependency_overrides.pop(key, None)


def test_the_operator_reads_his_brief(brief_env) -> None:
    response = brief_env.get("/api/gagos/brief")
    assert response.status_code == 200, response.text
    told = response.json()["brief"]
    assert told["did"] == ["Delivered 1 pull request: #752."]
    assert told["waiting"][0] == "GAGOS's pull request #752 is not yet seen merged."
    assert (
        "No mission envelope is live (the envelope has expired)" in told["waiting"][1]
    )
    assert told["waiting"][2].startswith("Organ 44 (Golden) waits on you: ")
    assert told["broke"] == [] and told["quiet"] is False


def test_sentences_about_him_wait_as_one_question(brief_env, monkeypatch) -> None:
    def asked(memory) -> list:
        # The tests share one memory, and others leave sentences in it.
        monkeypatch.setattr(gagos_tasks, "get_memory_authority", memory)
        return brief_env.get("/api/gagos/brief").json()["brief"]["questions"]

    def holding(*waiting):
        class _Memory:
            def facts_pending_proposals(self, *, principal):
                assert principal, "only his own"
                return list(waiting)

        return _Memory

    assert asked(holding()) == []
    (question,) = asked(holding({"id": 1}, {"id": 2}))
    assert question["kind"] == "sentences"
    assert question["text"] == (
        "May I remember this about you? 2 sentences wait for your yes."
    )

    def locked():
        raise OSError("the memory is locked")

    assert asked(locked) == []


def test_a_signed_in_operator_needs_no_fresh_re_authentication(brief_env) -> None:
    """The brief only reads: a plain sign-in is enough, unlike every route that
    changes something."""
    from aios.api.deps import get_identity_service
    from tests import conftest

    identity = get_identity_service()
    plain = identity.authenticate_credential(conftest._TEST_OPERATOR_CREDENTIAL)
    brief_env.cookies.set("session_id", plain.session_cookie)
    assert brief_env.get("/api/gagos/brief").status_code == 200
    assert brief_env.get("/api/gagos/tasks").status_code == 403, (
        "changes stay privileged"
    )


def test_nobody_else_reads_it(brief_env) -> None:
    brief_env.cookies.clear()
    assert brief_env.get("/api/gagos/brief").status_code in (401, 403)


def test_since_is_a_time_and_never_reaches_too_far_back(brief_env) -> None:
    assert (
        brief_env.get("/api/gagos/brief", params={"since": "yesterday"}).status_code
        == 422
    )
    told = brief_env.get(
        "/api/gagos/brief", params={"since": "2020-01-01T00:00:00+00:00"}
    ).json()["brief"]
    since = datetime.fromisoformat(told["since"])
    assert datetime.now(timezone.utc) - since <= timedelta(days=30, minutes=1)


# -- a stalled change is said (2026-11-28) ----------------------------------------------
#
# 2026-11-24 to 11-28 one change waited four days for its reviewer, the
# operator's plan at its usage limit, while every hour ran and the brief said
# nothing.


def _stalled(hours: float, *, later: float = 0):
    """The brief *later* hours on, for one change made *hours* before 18:00."""
    from datetime import datetime, timedelta, timezone

    from aios.application.observability import brief as b

    base = datetime(2026, 11, 28, 18, 0, tzinfo=timezone.utc)
    now = base + timedelta(hours=later)
    made = base - timedelta(hours=hours)
    facts = b.Facts(
        since=now - timedelta(hours=24),
        now=now,
        mission_envelope={"live": True},
        unjudged=(
            {
                "rel": "frontend/src/workbench/GagosChrome.jsx",
                "created_at": made.isoformat(),
            },
        ),
        hours=(
            {
                "day": "2026-11-28T17",
                "status": "ran",
                "reason": "",
                "updated_at": now.isoformat(),
            },
        ),
    )
    return b.compose(facts)


def test_a_change_unjudged_for_hours_is_said_as_broken() -> None:
    assert _stalled(80).broke == (
        "GAGOS's changes have waited more than 6 hours to be judged "
        "(the oldest, GagosChrome.jsx, since 2026-11-25 10:00 UTC).",
    )


def test_a_fresh_change_is_not_a_stall() -> None:
    assert _stalled(2).broke == ()


def test_the_stall_line_stays_the_same_while_the_stall_lasts() -> None:
    """The doorbell rings once per line: the line must not change each hour."""
    assert _stalled(80).broke == _stalled(80, later=3).broke


def test_the_ledger_hands_the_brief_its_unjudged_changes(tmp_path) -> None:
    from datetime import datetime, timezone

    from aios.application.observability import brief as b

    led = DailyLedger(tmp_path / "ledger.db")
    with led._db() as db:
        db.execute(
            "INSERT INTO proposals (proposal_id, day, created_at, rel, rule, warnings, "
            "base_digest, base_commit, base_text, model, status) "
            "VALUES ('gd-1', '2026-11-24', '2026-11-24T13:52:19+00:00', 'a/B.jsx', 'gagos/task', '[]', 'd', 'c', 't', 'm', 'proposed')"
        )
    found = b.ledger_facts(
        tmp_path / "ledger.db", datetime(2026, 11, 20, tzinfo=timezone.utc)
    )
    assert [u["rel"] for u in found["unjudged"]] == ["a/B.jsx"]
