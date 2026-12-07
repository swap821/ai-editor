"""The swarm's width (2026-12-07, step 4 of the colony order; the operator:
"plan and also build it now"). Pinned:

* free memory decides how many agents run at once, up to AGENTS_MAX, at the
  moment each takes its seat; seats taken together count the memory their
  sessions have not yet taken, so they never overcommit the laptop;
* an hour's first tests run as many at once as the memory seats, and the
  rest wait for a seat to be left;
* a session that took no seat still waits under the ceiling.
"""

from __future__ import annotations

import threading
import time

import pytest

from aios.maintenance import daily_work as dw
from tools import gagos_daily as tool

ONE = tool.AGENT_MB + tool.SPARE_MB


@pytest.fixture(autouse=True)
def _seats():
    # The process's own counters, shared with the agents' part: reset in place.
    saved = tool._SPENT[0], tool._PEAK[0]
    tool._SPENT[0], tool._PEAK[0] = 0.0, 0
    tool._SEATS.clear()
    yield
    tool._SEATS.clear()
    tool._SPENT[0], tool._PEAK[0] = saved


def test_memory_decides_the_width_up_to_the_ceiling() -> None:
    # Memory for one agent only: a second seat is refused while the first
    # has not yet taken its memory.
    first = tool.agent_take_seat(free_mb=ONE + 100)
    assert first is not None
    assert tool.agent_take_seat(free_mb=ONE + 100) is None
    tool.agent_leave_seat(first)
    # Memory for three: three seats, and never a fourth.
    room = ONE + 2 * tool.AGENT_MB
    seats = [tool.agent_take_seat(free_mb=room) for _ in range(tool.AGENTS_MAX)]
    assert None not in seats
    assert tool.agent_take_seat(free_mb=10**9) is None
    assert tool._PEAK[0] == tool.AGENTS_MAX


def test_a_seat_that_took_its_memory_is_not_counted_twice() -> None:
    # A session past AGENT_RAMP_S already shows in the free memory itself.
    tool._SEATS.append(time.monotonic() - tool.AGENT_RAMP_S - 1)
    assert tool.agent_take_seat(free_mb=ONE) is not None


def test_spent_agent_time_takes_no_seat() -> None:
    tool._SPENT[0] = float(tool.AGENT_HOUR_S)
    assert tool.agent_take_seat(free_mb=10**9) is None


def _first_tests(tmp_path, monkeypatch, run, free):
    monkeypatch.setenv("AIOS_GAGOS_AGENT_WORKERS", "1")
    monkeypatch.setattr(tool, "agent_first_test", run)
    led = dw.DailyLedger(tmp_path / "l.db")
    work = [
        dw.Finding(f"frontend/src/m{i}.test.ts", dw.MISSING_TEST, ())
        for i in range(tool.AGENT_FIRST_TESTS)
    ]
    return tool.agent_first_tests(
        led, tmp_path, "head", work, lambda f: "", free_mb=lambda: free
    )


def test_first_tests_run_as_many_at_once_as_the_memory_seats(
    tmp_path, monkeypatch, capsys
) -> None:
    # Each waits for all the others: only a batch run at once finishes.
    together = threading.Barrier(tool.AGENT_FIRST_TESTS, timeout=10)

    def run(led, root, head, f, text, agent=None):
        together.wait()
        return "p"

    room = ONE + (tool.AGENT_FIRST_TESTS - 1) * tool.AGENT_MB
    taken = _first_tests(tmp_path, monkeypatch, run, room)
    assert len(taken) == tool.AGENT_FIRST_TESTS
    out = capsys.readouterr().out
    assert f"at most {tool.AGENT_FIRST_TESTS} at once" in out
    assert tool._SEATS == []


def test_with_memory_for_one_the_rest_wait_their_turn(
    tmp_path, monkeypatch, capsys
) -> None:
    running, most = [0], [0]
    lock = threading.Lock()

    def run(led, root, head, f, text, agent=None):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return "p"

    taken = _first_tests(tmp_path, monkeypatch, run, ONE + 100)
    assert len(taken) == tool.AGENT_FIRST_TESTS and most == [1]
    assert "at most 1 at once" in capsys.readouterr().out


def test_without_memory_for_one_no_agent_starts(tmp_path, monkeypatch, capsys) -> None:
    def run(*a, **kw):
        raise AssertionError("no agent may start")

    assert _first_tests(tmp_path, monkeypatch, run, ONE - 1) == set()
    assert "not enough free memory for one" in capsys.readouterr().out


def test_a_session_with_no_seat_waits_under_the_ceiling() -> None:
    held = [tool.agent_take_seat(free_mb=10**9) for _ in range(tool.AGENTS_MAX)]
    ran = threading.Event()
    worker = threading.Thread(
        target=lambda: tool.agent_session(lambda *a: ran.set() or "done", "p")
    )
    worker.start()
    assert not ran.wait(0.2)  # every seat is held: it waits
    tool.agent_leave_seat(held[0])
    worker.join(5)
    assert ran.is_set() and len(tool._SEATS) == tool.AGENTS_MAX - 1
