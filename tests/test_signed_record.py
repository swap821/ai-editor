"""GAGOS signs each of its hours; the watch looks once a day whether the record holds; the
operator draws the line with one command (plan step 17, 2026-12-27)."""

from __future__ import annotations

import argparse
import ast
import json
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aios.core import plan_cli
from aios.maintenance.daily_work import DailyLedger
from aios.operations import audit_seal, keystore
from aios.security import audit_logger
from aios.security.audit_logger import log_action
from tools import daily_backend, follow_master, gagos_daily, operator_recover
from tools import health_watch as hw
from tools.gagos_daily_parts import record, review

T0 = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)


def _at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat()


@pytest.fixture(autouse=True)
def _own_process(monkeypatch):
    """The logger remembers its key for each file, once in a process."""
    monkeypatch.setattr(audit_logger, "_signing_cache", {})
    monkeypatch.setattr(audit_logger, "_initialized", set())
    monkeypatch.delenv("AIOS_AUDIT_PUBLIC_KEY", raising=False)
    monkeypatch.setenv(audit_seal.RECORD_KEY, secrets.token_hex(32))


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    """A record with the line drawn."""
    path = tmp_path / "aios_audit.db"
    log_action("executor", "long ago", "GREEN", db_path=path)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE tamper_audit_trail SET signature = NULL")
    audit_seal.seal(T0, db_path=path)
    return path


@pytest.fixture()
def ledger(tmp_path: Path) -> Path:
    path = DailyLedger(tmp_path / "ledger.db").path
    _add(path, "INSERT INTO days VALUES ('T07', 'ran', NULL, ?)", _at(-90))
    _add(path, "INSERT INTO days VALUES ('T08', 'ran', NULL, ?)", _at(5))
    _add(path, "INSERT INTO reviews VALUES ('gd-1', 'codex', 'm', 'no', '', ?)", _at(9))
    return path


def _add(ledger: Path, sql: str, *values) -> None:
    with closing(sqlite3.connect(ledger)) as conn, conn:
        conn.execute(sql, values)


def _lines(db: Path) -> list[dict]:
    with closing(sqlite3.connect(db)) as conn:
        return [
            json.loads(said)
            for (said,) in conn.execute(
                "SELECT action_payload FROM tamper_audit_trail WHERE actor = 'gagos'"
            )
        ]


# -- the hour ---------------------------------------------------------------------------


def test_each_line_begins_where_the_last_one_ended(db, ledger) -> None:
    """An hour that failed before its line is in the next one."""
    first = record.record_hour(ledger, "c1", now=T0 + timedelta(hours=1), db_path=db)
    _add(ledger, "INSERT INTO merged_prs VALUES ('u/pull/7', ?)", _at(100))
    second = record.record_hour(ledger, "c2", now=T0 + timedelta(hours=4), db_path=db)
    assert (first, second) == (2, 3)
    assert _lines(db) == [
        {
            "since": _at(0),
            "until": _at(60),
            "code": "c1",
            "hours": [["T08", "ran"]],
            "reviews": [["gd-1 codex", "no"]],
        },
        {
            "since": _at(60),
            "until": _at(240),
            "code": "c2",
            "merges": [["u/pull/7", "merged"]],
        },
    ]
    assert audit_seal.standing(db_path=db).state == audit_seal.WHOLE


def test_a_line_the_secret_filter_cut_does_not_end_the_lines(db, ledger) -> None:
    log_action("gagos", '{"since": [REDACTED', "GREEN", db_path=db)
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    assert record.record_hour(ledger, "c", now=later, db_path=db) == 3


def test_every_kind_of_its_work_is_read_from_the_real_ledger(ledger) -> None:
    """A renamed table or column of the ledger would end the lines."""
    assert record.work_between(ledger, _at(0), _at(60)).keys() == {"hours", "reviews"}


def test_nothing_is_signed_before_the_line_or_into_a_changed_record(
    db, ledger, tmp_path, monkeypatch, capsys
) -> None:
    never = tmp_path / "never.db"
    assert record.record_hour(ledger, "c", db_path=never) is None
    assert not never.exists()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE tamper_audit_trail SET timestamp = 'x'")
    assert record.record_hour(ledger, "c", db_path=db) is None
    monkeypatch.delenv(audit_seal.RECORD_KEY)
    assert record.record_hour(ledger, "c", db_path=db) is None
    said = capsys.readouterr().out.splitlines()
    assert said == [
        "  record: not signed -- the operator has not drawn the line yet",
        "  record: NOT SIGNED -- entry 1 does not hold",
        "  record: not signed -- the operator has not drawn the line yet",
    ]


def test_the_hour_has_the_key_before_it_does_anything(monkeypatch) -> None:
    monkeypatch.delenv(audit_seal.RECORD_KEY)
    kept = keystore.MemoryKeystore({audit_seal.RECORD_KEY: "ab" * 32})
    monkeypatch.setattr(keystore, "default_keystore", lambda: kept)
    had = []
    monkeypatch.setattr(
        gagos_daily,
        "cmd_lessons",
        lambda args: had.append(audit_seal.RECORD_KEY in os.environ) or 0,
    )
    assert gagos_daily.main(["lessons"]) == 0
    assert had == [True]


# -- the watch --------------------------------------------------------------------------


def _asked(seen: dict, day: int, *stands: str) -> tuple[list, dict]:
    now = datetime(2026, 12, day, 6, tzinfo=timezone.utc)
    _, findings, seen = hw.check_record(seen, read=lambda: stands, now=now)
    return findings, seen


def test_the_watch_is_silent_until_the_line_is_drawn_and_while_it_holds() -> None:
    findings, seen = _asked({}, 27, "open", "never signed")
    assert findings == []
    assert _asked(seen, 28, "whole", "")[0] == []


def test_a_record_that_does_not_hold_rings_once_a_day() -> None:
    _, seen = _asked({}, 27, "whole", "")
    (rung,), seen = _asked(seen, 28, "changed", "entry 9 does not hold")
    assert rung.title == "GAGOS's signed record does not hold"
    assert rung.detail.startswith("Entry 9 does not hold. ")
    assert _asked(seen, 28, "changed", "entry 9 does not hold")[0] == []
    (rung,), seen = _asked(seen, 29, "open", "")
    assert rung.detail.startswith("The line you drew is gone. ")
    assert len(_asked(seen, 30, "open", "")[0]) == 1


def test_a_ring_that_did_not_show_is_made_again(tmp_path) -> None:
    def cycle(shows: bool) -> list[str]:
        report = hw.run_once(
            data_dir=tmp_path,
            notify=lambda title, body: shows,
            ollama_check=lambda: ({}, []),
            ci_runs=lambda: [],
            recent_runs=lambda: [],
            open_pulls=lambda: [],
            brief=lambda: {},
            sandbox=lambda seen: ({}, [], seen),
            attestation=lambda seen: ({}, [], seen),
            record=lambda seen: hw.check_record(seen, read=lambda: ("changed", "x")),
        )
        return [finding.kind for finding in report.findings]

    assert [cycle(False), cycle(True), cycle(True)] == [["record"], ["record"], []]
    line = (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(line)["record"] == {"read": True, "state": "changed"}


# -- the operator's command ----------------------------------------------------------------


@pytest.fixture()
def terminal(monkeypatch):
    """What the command does, in its order; the operator types what ``says`` holds."""
    did: list[str] = []
    store = keystore.MemoryKeystore()
    says = ["seal"]

    def stopped() -> None:
        did.append(f"stopped, key kept: {bool(store.get(audit_seal.RECORD_KEY))}")

    monkeypatch.setattr(keystore, "default_keystore", lambda: store)
    monkeypatch.setattr(follow_master, "why_not_now", lambda now: "")
    monkeypatch.setattr(daily_backend, "_stop_ours", stopped)
    monkeypatch.setattr(daily_backend, "_health", lambda port: None)
    monkeypatch.setattr(daily_backend, "_up_again", lambda args: did.append("up") or 0)
    monkeypatch.setattr(
        audit_seal, "seal", lambda now: did.append("sealed") or Path("old.db")
    )
    open_ = audit_seal.Standing(audit_seal.OPEN, 4, "nobody kept the keys")
    monkeypatch.setattr(audit_seal, "standing", lambda: open_)
    monkeypatch.delenv(audit_seal.RECORD_KEY)
    monkeypatch.setattr("builtins.input", lambda asked: says[0])
    monkeypatch.setattr(operator_recover, "_interactive", lambda: True)
    return did, says, store


ARGS = argparse.Namespace(cloud_tasks="", maintenance_root=None)


def test_the_operator_draws_the_line_with_one_command(terminal, capsys) -> None:
    did, _, store = terminal
    assert daily_backend.seal(ARGS) == 0
    assert did == ["stopped, key kept: True", "sealed", "up"]
    said = capsys.readouterr().out
    assert "cannot be proven: nobody kept the keys." in said
    assert said.splitlines()[-1].startswith("Done. ")
    assert store.get(audit_seal.RECORD_KEY) not in said, "nobody sees the key"


def test_without_their_word_nothing_is_changed(terminal, monkeypatch, capsys) -> None:
    did, says, store = terminal
    says[0] = "yes"
    assert daily_backend.seal(ARGS) == 1
    says[0] = "seal"
    monkeypatch.setattr(
        follow_master, "why_not_now", lambda now: "a permission is open"
    )
    assert daily_backend.seal(ARGS) == 1
    monkeypatch.setattr(operator_recover, "_interactive", lambda: False)
    assert daily_backend.seal(ARGS) == 2
    assert (did, store.get(audit_seal.RECORD_KEY)) == ([], None)
    assert "run it in a terminal of your own" in capsys.readouterr().out


def test_a_record_that_holds_is_left_alone(terminal, monkeypatch, capsys) -> None:
    did, _, _ = terminal
    whole = audit_seal.Standing(audit_seal.WHOLE, 31)
    monkeypatch.setattr(audit_seal, "standing", lambda: whole)
    assert daily_backend.seal(ARGS) == 0
    assert did == [] and "all 31 entries" in capsys.readouterr().out


def test_a_line_that_could_not_be_drawn_leaves_a_running_backend(
    terminal, monkeypatch, capsys
) -> None:
    def refused(now):
        raise audit_seal.SealRefused("another program has the record open")

    did, _, _ = terminal
    monkeypatch.setattr(audit_seal, "seal", refused)
    assert daily_backend.seal(ARGS) == 1
    assert did[-1] == "up"
    assert "Not done: another program" in capsys.readouterr().out


# -- its keys stay home ---------------------------------------------------------------------


def test_a_plan_tool_is_started_without_gagoss_keys(monkeypatch) -> None:
    for name in (*keystore.NAMES, *keystore.LOCAL_ONLY):
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "the operator's own login")
    handed = plan_cli.without_our_keys()
    assert "secret" not in handed.values()
    assert "CLAUDE_CODE_OAUTH_TOKEN" in handed and "PATH" in handed


@pytest.mark.parametrize(("module", "starts"), [(plan_cli, 3), (review, 2)])
def test_every_start_of_a_plan_tool_leaves_them_out(module, starts) -> None:
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) in ("self._run", "subprocess.run")
    ]
    handed = [ast.unparse(k.value) for c in calls for k in c.keywords if k.arg == "env"]
    assert (
        handed == ["without_our_keys()"] * starts == ["without_our_keys()"] * len(calls)
    )
