"""``tools/daily_backend.py``: the operator's daily backend, started one way.

Pinned here: the settings it launches with are the ones he chose, and an
``AIOS_ROUTER_CLOUD_TASKS`` inherited from his user-wide environment never
decides where a turn goes (2026-10-29: his ``reasoning,coding`` sent the daily
backend's coding turns to Bedrock first). Whether a reflex would serve is
``Cerebellum.readiness``, pinned in ``tests/test_reflex_readiness.py``.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from tools import daily_backend

REPO = Path(daily_backend.__file__).resolve().parents[1]


def test_the_settings_are_the_ones_the_operator_chose() -> None:
    settings = daily_backend.daily_settings()
    roots = settings["AIOS_SCOPE_ROOTS"].split(os.pathsep)
    # training_ground FIRST: commands run from the parent of the first root.
    assert roots == [str(REPO / n) for n in ("training_ground", "lab", "work")]
    # 2026-12-27: a folder of its own, no more a copy of GAGOS from October.
    assert settings["AIOS_TASK_SCOPE"] == os.path.join("work", "things")
    assert settings["AIOS_EXECUTOR_TIMEOUT_S"] == "120"
    assert settings["AIOS_REPLAY_APPROVED_COMMANDS"] == "1"
    # 2026-11-03: his own plans at the counter, for his own user-wide classes.
    assert settings["AIOS_ROUTER_CLOUD_TASKS"] == "reasoning,coding"
    assert settings["AIOS_PLAN_CLAUDE_MODELS"] == "claude-sonnet-5-5,claude-haiku-5-5"
    assert settings["AIOS_PLAN_CODEX_MODELS"] == "gpt-6.1-sol,gpt-6.1-terra,gpt-6-luna"
    # 2026-12-27: Opus chooses the files of a job. The chat does not offer it.
    assert settings["AIOS_PLAN_JOB_MODEL"] == "claude-opus-5-5"
    assert "opus" not in settings["AIOS_PLAN_CLAUDE_MODELS"]
    assert daily_backend.daily_settings(cloud_tasks="")["AIOS_ROUTER_CLOUD_TASKS"] == ""
    # 2026-11-09: his counter runs as production (the private executor).
    assert settings["AIOS_PROFILE"] == "production"


def test_the_sandbox_image_names_the_requirements_it_holds() -> None:
    """Dockerfile.verify's convention: the tag is the first 12 of the sha256 of
    requirements.txt followed by Dockerfile.verify, so a change to either
    names an image not yet built (the recipe since 2026-12-08: ruff)."""
    digest = hashlib.sha256(
        (REPO / "requirements.txt").read_bytes()
        + (REPO / "Dockerfile.verify").read_bytes()
    ).hexdigest()
    assert daily_backend.verify_image() == f"aios-verify:{digest[:12]}"
    assert (
        daily_backend.daily_settings()["AIOS_CONTAINER_IMAGE"]
        == daily_backend.verify_image()
    )


def test_no_secret_is_a_setting() -> None:
    settings = daily_backend.daily_settings()
    assert not set(settings) & set(daily_backend.KEYS)


def _cloud_tasks_seen(env: dict[str, str]) -> list[str]:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json; from aios.security import limits; "
            "print(json.dumps(list(limits.ROUTER_CLOUD_TASKS)))",
        ],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize(
    ("chosen", "expected"),
    [("", []), ("reasoning", ["reasoning"])],
)
def test_an_inherited_cloud_opt_in_never_decides(chosen: str, expected: list) -> None:
    """The operator's user-wide value reaches every process he starts. The
    daily backend always sets its own, so only the launch choice counts."""
    inherited = {**os.environ, "AIOS_ROUTER_CLOUD_TASKS": "reasoning,coding"}
    assert _cloud_tasks_seen(inherited) == ["reasoning", "coding"]
    env = {**inherited, **daily_backend.daily_settings(cloud_tasks=chosen)}
    assert _cloud_tasks_seen(env) == expected


def test_down_stops_nothing_it_did_not_start(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(daily_backend, "STATE", tmp_path / "daily.json")
    assert daily_backend.main(["down"]) == 1
    assert "stopping nothing" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# The face (2026-11-03, D14): `up` makes sure :5173 answers. No real server, no
# real process: Popen, the health probes and taskkill are replaced.
# --------------------------------------------------------------------------- #
class _FakePopen:
    launched: list[dict] = []

    def __init__(self, command, **kwargs) -> None:
        self.pid = 4242
        _FakePopen.launched.append({"command": command, **kwargs})


@pytest.fixture(autouse=True)
def no_real_update(monkeypatch):
    """The reflex to his merge has tests of its own; here it must never fetch."""
    monkeypatch.setattr(
        daily_backend.follow_master, "next_step", lambda *a, **k: (None, "a test")
    )


@pytest.fixture()
def face(tmp_path, monkeypatch):
    frontend = tmp_path / "frontend"
    (frontend / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(daily_backend, "FRONTEND", frontend)
    monkeypatch.setattr(daily_backend, "SERVICES", tmp_path / "services")
    monkeypatch.setattr(daily_backend, "STATE", tmp_path / "services" / "daily.json")
    monkeypatch.setattr(daily_backend, "FACE_DIR", tmp_path / "services" / "face")
    # Nothing can be built here unless a test says so (``_buildable``).
    monkeypatch.setattr(daily_backend, "_build_face", lambda into: False)
    monkeypatch.setattr(daily_backend, "_git", lambda *a, **k: "")
    monkeypatch.setattr(daily_backend.follow_master, "why_not_now", lambda now: "")
    monkeypatch.setattr(daily_backend.subprocess, "Popen", _FakePopen)
    monkeypatch.setattr(daily_backend.time, "sleep", lambda _s: None)
    _FakePopen.launched = []
    killed: list[int] = []
    monkeypatch.setattr(daily_backend, "_kill_tree", killed.append)
    created = {4242: "2026-11-03T13:01:04.8287920Z"}
    monkeypatch.setattr(daily_backend, "_process_created", created.get)
    return SimpleNamespace(
        frontend=frontend, killed=killed, tmp=tmp_path, created=created
    )


def test_up_starts_the_face_when_5173_is_down_and_records_the_pid(
    face, monkeypatch
) -> None:
    answers = iter([None, None, 200])  # silent, then silent, then up
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: next(answers))
    message = daily_backend._ensure_face()
    assert "started on :5173 (pid 4242)" in message
    (launch,) = _FakePopen.launched
    assert launch["cwd"] == str(face.frontend)
    assert launch["command"][-5:] == ["dev", "--", "--port", "5173", "--strictPort"]
    assert launch["stdin"] == subprocess.DEVNULL
    # No window, and it outlives the starter (a process group of its own).
    if os.name == "nt":
        assert launch["creationflags"] & 0x08000000 and launch["creationflags"] & 0x200
    assert (face.tmp / "services" / "frontend.log").exists()
    state = json.loads(daily_backend.STATE.read_text(encoding="utf-8"))
    assert state["face"]["pid"] == 4242 and state["face"]["port"] == 5173
    assert state["face"]["created"] == face.created[4242], "its identity is kept"


def test_up_leaves_an_answering_face_alone_and_does_not_record_it(
    face, monkeypatch
) -> None:
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    message = daily_backend._ensure_face()
    assert "already answers" in message and "left alone" in message
    assert _FakePopen.launched == []
    assert not daily_backend.STATE.exists()


def test_up_refuses_the_face_without_node_modules(face, monkeypatch) -> None:
    (face.frontend / "node_modules").rmdir()
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: None)
    message = daily_backend._ensure_face()
    assert "npm ci" in message and "not started" in message
    assert _FakePopen.launched == []
    assert not daily_backend.STATE.exists()


def test_up_ensures_the_face_even_when_the_backend_already_answers(
    face, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: None)
    monkeypatch.setattr(daily_backend, "_health", lambda *a, **k: 200)
    monkeypatch.setattr(daily_backend, "check", lambda args: 0)
    # Answers after the start, so the wait ends.
    seen = {"started": False}
    original = _FakePopen.__init__

    def started(self, command, **kwargs):
        seen["started"] = True
        original(self, command, **kwargs)

    monkeypatch.setattr(_FakePopen, "__init__", started)
    monkeypatch.setattr(
        daily_backend,
        "_face_health",
        lambda *a, **k: 200 if seen["started"] else None,
    )
    assert daily_backend.main(["up"]) == 0
    out = capsys.readouterr().out
    assert "face: started on :5173" in out and "already answers on :8000" in out
    assert len(_FakePopen.launched) == 1


def test_down_stops_only_a_face_it_started(face, monkeypatch, capsys) -> None:
    monkeypatch.setattr(daily_backend, "_health", lambda *a, **k: None)
    # A face started by hand: nothing is recorded, so nothing is stopped.
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    assert daily_backend.main(["down"]) == 1
    assert face.killed == []

    # Its own: recorded with the creation time the same pid still has, so the
    # whole tree is stopped.
    daily_backend._write_state(
        {"face": {"pid": 4242, "created": face.created[4242], "port": 5173}}
    )
    answers = iter([200, None])  # while checking, after the kill
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: next(answers))
    assert daily_backend.main(["down"]) == 0
    assert face.killed == [4242]
    assert "stopped face (pid 4242)" in capsys.readouterr().out
    assert not daily_backend.STATE.exists()


def test_down_never_kills_a_recorded_pid_another_program_now_holds(
    face, monkeypatch, capsys
) -> None:
    """Both reviewers of D14: after a reboot the recorded pid can be another
    program's while something else answers on :5173. Answering is not enough."""
    daily_backend._write_state(
        {"face": {"pid": 4242, "created": "2026-11-01T08:00:00.0000000Z", "port": 5173}}
    )
    monkeypatch.setattr(daily_backend, "_health", lambda *a, **k: None)
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    assert daily_backend.main(["down"]) == 0
    assert face.killed == []
    assert "not the one this tool started" in capsys.readouterr().out


def test_up_drops_a_stale_face_record_when_another_server_answers(
    face, monkeypatch
) -> None:
    daily_backend._write_state(
        {"face": {"pid": 4242, "created": "2026-11-01T08:00:00.0000000Z"}, "pids": {}}
    )
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    assert "left alone" in daily_backend._ensure_face()
    assert "face" not in json.loads(daily_backend.STATE.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# The finished face (2026-12-27): the workshop server exchanged pieces of an open
# page after each merge, five times on that day. No real build: `_build_face` is
# replaced by one that writes the files a build writes.
# --------------------------------------------------------------------------- #
OURS = {"pid": 4242, "created": "2026-11-03T13:01:04.8287920Z", "port": 5173}


def _buildable(monkeypatch, tree: str, program: str) -> list[Path]:
    """The code that is here builds, and its page names *program*."""
    built: list[Path] = []

    def build(into: Path) -> bool:
        built.append(into)
        (into / "assets").mkdir(parents=True)
        (into / "assets" / program).write_text("// the program", encoding="utf-8")
        (into / "index.html").write_text(program, encoding="utf-8")
        return True

    monkeypatch.setattr(daily_backend, "_build_face", build)
    monkeypatch.setattr(daily_backend, "_git", lambda *a, **k: tree)
    return built


def _page() -> str:
    return (daily_backend.FACE_DIR / "index.html").read_text(encoding="utf-8")


def test_up_serves_the_face_as_a_finished_program(face, monkeypatch) -> None:
    _buildable(monkeypatch, "tree-1", "index-1.js")
    answers = iter([None, 200])
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: next(answers))
    assert "started on :5173 (pid 4242)" in daily_backend._ensure_face()
    (launch,) = _FakePopen.launched
    assert "preview" in launch["command"] and "dev" not in launch["command"]
    assert str(daily_backend.FACE_DIR) in launch["command"]
    assert launch["command"][-3:] == ["--port", "5173", "--strictPort"]
    # ``gagos_journeys.served_tree`` finds the checkout by this path.
    assert str(face.frontend / "node_modules" / "vite") in launch["command"][1]
    assert launch["env"]["VITE_API_BASE"] == "http://localhost:8000"
    state = json.loads(daily_backend.STATE.read_text(encoding="utf-8"))
    assert state["face"]["finished"] is True


def test_the_workshop_server_gives_way_to_the_finished_face(face, monkeypatch) -> None:
    _buildable(monkeypatch, "tree-1", "index-1.js")
    daily_backend._write_state({"face": dict(OURS)})
    # Answers until it is stopped, and again once the new one runs.
    monkeypatch.setattr(
        daily_backend,
        "_face_health",
        lambda *a, **k: 200 if _FakePopen.launched or not face.killed else None,
    )
    assert "started on :5173" in daily_backend._ensure_face()
    assert face.killed == [4242]
    (launch,) = _FakePopen.launched
    assert "preview" in launch["command"]


def test_the_workshop_stays_while_somebody_uses_gagos(face, monkeypatch) -> None:
    _buildable(monkeypatch, "tree-1", "index-1.js")
    daily_backend._write_state({"face": dict(OURS)})
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    monkeypatch.setattr(
        daily_backend.follow_master, "why_not_now", lambda now: "in use"
    )
    assert "for now: in use" in daily_backend._ensure_face()
    assert face.killed == [] and _FakePopen.launched == []


def test_a_finished_face_that_does_not_answer_gives_way_to_the_workshop(
    face, monkeypatch
) -> None:
    _buildable(monkeypatch, "tree-1", "index-1.js")
    monkeypatch.setattr(
        daily_backend,
        "_face_health",
        lambda *a, **k: 200 if len(_FakePopen.launched) == 2 else None,
    )
    assert "in the workshop" in daily_backend._ensure_face(wait_s=0.05)
    assert face.killed == [4242]
    first, second = _FakePopen.launched
    assert "preview" in first["command"] and "dev" in second["command"]
    state = json.loads(daily_backend.STATE.read_text(encoding="utf-8"))
    assert state["face"]["finished"] is False


def test_a_new_face_takes_the_place_of_the_old_without_a_restart(
    face, monkeypatch
) -> None:
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    daily_backend._write_state({"face": {**OURS, "finished": True}})
    first = _buildable(monkeypatch, "tree-1", "index-1.js")
    assert "left alone" in daily_backend._ensure_face()
    assert "left alone" in daily_backend._ensure_face()
    assert len(first) == 1, "built again only when the face's files changed"

    _buildable(monkeypatch, "tree-2", "index-2.js")
    assert "left alone" in daily_backend._ensure_face()
    assert _page() == "index-2.js"
    # A page that is still open asks for the parts of its own program later.
    assert (daily_backend.FACE_DIR / "assets" / "index-1.js").is_file()
    assert face.killed == [] and _FakePopen.launched == []


def test_a_face_that_cannot_be_built_leaves_the_one_from_before(
    face, monkeypatch
) -> None:
    _buildable(monkeypatch, "tree-1", "index-1.js")
    assert daily_backend._finished_face() is True
    monkeypatch.setattr(daily_backend, "_git", lambda *a, **k: "tree-2")

    def breaks_off(into: Path) -> bool:
        into.mkdir(parents=True)
        (into / "index.html").write_text("half a page", encoding="utf-8")
        return False

    monkeypatch.setattr(daily_backend, "_build_face", breaks_off)
    assert daily_backend._finished_face() is True
    assert _page() == "index-1.js"


def test_a_merge_whose_face_is_not_built_yet_is_not_called_live_without_a_word(
    face, monkeypatch
) -> None:
    monkeypatch.setattr(daily_backend.face_check, "look", lambda: "")
    _buildable(monkeypatch, "tree-1", "index-1.js")
    daily_backend._finished_face()
    assert daily_backend._and_the_face() == ""
    monkeypatch.setattr(daily_backend, "_git", lambda *a, **k: "tree-2")
    assert "could not be built yet" in daily_backend._and_the_face()


def test_parts_no_open_page_can_ask_for_go_after_three_days(face, monkeypatch) -> None:
    parts = daily_backend.FACE_DIR / "assets"
    parts.mkdir(parents=True)
    for name, days in (("yesterday.js", 1), ("last-week.js", 7)):
        (parts / name).write_text("", encoding="utf-8")
        long_ago = daily_backend.time.time() - days * 24 * 3600
        os.utime(parts / name, (long_ago, long_ago))
    _buildable(monkeypatch, "tree-1", "index-1.js")
    assert daily_backend._finished_face() is True
    assert {p.name for p in parts.iterdir()} == {"index-1.js", "yesterday.js"}


def test_a_face_started_by_hand_is_not_replaced(face, monkeypatch) -> None:
    _buildable(monkeypatch, "tree-1", "index-1.js")
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    assert "left alone" in daily_backend._ensure_face()
    assert face.killed == [] and _FakePopen.launched == []


def test_the_build_asks_the_backend_the_workshop_asked(face, monkeypatch) -> None:
    """A finished program asks the address it came from unless it is told one."""
    asked: list[dict] = []

    def run(command, **kwargs):
        asked.append({"command": command, **kwargs})
        (tmp := face.tmp / "new").mkdir()
        (tmp / "index.html").write_text("", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.undo()
    monkeypatch.setattr(daily_backend, "FRONTEND", face.frontend)
    monkeypatch.setattr(daily_backend.subprocess, "run", run)
    assert daily_backend._build_face(face.tmp / "new") is True
    (call,) = asked
    assert call["env"]["VITE_API_BASE"] == "http://localhost:8000"
    assert "build" in call["command"] and call["cwd"] == str(face.frontend)


def test_a_process_is_known_by_its_pid_and_creation_time(monkeypatch) -> None:
    """Windows' socket listings missed live listeners on his laptop (2026-11-03),
    so identity is the pid's creation time, read from Win32_Process."""
    asked: list = []

    def run(command, timeout=60):
        asked.append(command)
        out = (
            "2026-11-03T13:01:04.8287920Z\n" if "ProcessId=30324" in command[-1] else ""
        )
        return subprocess.CompletedProcess(command, 0, out, "")

    monkeypatch.setattr(daily_backend, "_run", run)
    if os.name == "nt":
        assert daily_backend._process_created(30324) == "2026-11-03T13:01:04.8287920Z"
        assert daily_backend._process_created(999999) is None
        assert asked[0][0] == "powershell" and "Win32_Process" in asked[0][-1]
    assert not daily_backend._face_is_ours({"pid": 30324}), (
        "an old record is never ours"
    )


def test_down_does_not_kill_a_recorded_pid_when_the_face_is_silent(
    face, monkeypatch
) -> None:
    """After a reboot the recorded pid can be another process's."""
    daily_backend._write_state({"face": {"pid": 4242, "port": 5173}})
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: None)
    assert daily_backend.main(["down"]) == 0
    assert face.killed == []


def test_status_reports_the_face_health_and_pid(face, monkeypatch, capsys) -> None:
    monkeypatch.setattr(daily_backend, "_health", lambda *a, **k: None)
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    daily_backend.main(["status"])
    assert (
        "face :5173 health: 200 (not started by this tool)" in capsys.readouterr().out
    )
    daily_backend._write_state({"face": {"pid": 4242, "port": 5173}})
    daily_backend.main(["status"])
    assert (
        "face :5173 health: 200 (started by this tool, pid 4242)"
        in capsys.readouterr().out
    )


# --------------------------------------------------------------------------- #
# Never two backends (2026-11-12): the watchdog read a 3-second silence as
# "down" and started a second backend beside a slow one, never stopping it;
# five ran at once, ~1.85 GB committed each. A backend this tool started that
# still runs is waited for; one that stays silent is stopped before anything
# new starts; a record that cannot prove the pid is ours is never killed.
# --------------------------------------------------------------------------- #
@pytest.fixture()
def backend_up(face, monkeypatch):
    (face.tmp / "repo").mkdir()
    monkeypatch.setattr(daily_backend, "REPO", face.tmp / "repo")
    monkeypatch.setattr(daily_backend, "_face_health", lambda *a, **k: 200)
    monkeypatch.setattr(daily_backend, "_health", lambda *a, **k: None)
    monkeypatch.setattr(daily_backend, "_ensure_ollama", lambda: "answers")
    monkeypatch.setattr(daily_backend, "_ensure_docker", lambda: True)
    monkeypatch.setattr(daily_backend, "_image_present", lambda tag: True)
    monkeypatch.setattr(daily_backend, "_stored_keys", lambda: {})
    monkeypatch.setattr(daily_backend, "staged_root", lambda: face.tmp / "staged")
    monkeypatch.setattr(daily_backend, "_git", lambda *a, **k: "")
    monkeypatch.setattr(daily_backend, "status", lambda args: 0)
    monkeypatch.setattr(daily_backend, "check", lambda args: 0)
    events: list[tuple] = []
    monkeypatch.setattr(
        daily_backend, "_kill_tree", lambda pid: events.append(("kill", pid))
    )
    original = _FakePopen.__init__

    def spawned(self, command, **kwargs):
        events.append(("spawn", command[-1]))
        original(self, command, **kwargs)

    monkeypatch.setattr(_FakePopen, "__init__", spawned)
    face.created.update(
        {5151: "2026-11-12T11:05:35.0000000Z", 5150: "2026-11-12T11:05:34.0000000Z"}
    )
    face.events = events
    return face


def _recorded(created: bool = True) -> dict:
    state = {"pids": {"executor": 5150, "backend": 5151}}
    if created:
        state["created"] = {
            "executor": "2026-11-12T11:05:34.0000000Z",
            "backend": "2026-11-12T11:05:35.0000000Z",
        }
    return state


def test_a_slow_backend_it_started_is_waited_for_never_doubled(
    backend_up, monkeypatch, capsys
) -> None:
    daily_backend._write_state(_recorded())
    monkeypatch.setattr(daily_backend, "_wait_health", lambda port, s: 200)
    assert daily_backend.main(["up"]) == 0
    assert backend_up.events == []
    assert "answered after a wait; not starting another" in capsys.readouterr().out


def test_the_start_makes_the_folder_where_things_are_made(
    backend_up, monkeypatch
) -> None:
    """2026-12-27: what he asks for that is not GAGOS itself was written into a copy of
    GAGOS from October, and without that copy nothing started at all."""
    monkeypatch.setattr(daily_backend, "_wait_health", lambda port, s: 200)
    things = backend_up.tmp / "repo" / "work" / "things"
    assert daily_backend.main(["up"]) == 0 and things.is_dir()
    (things / "his.txt").write_text("kept", encoding="utf-8")
    assert daily_backend.main(["up"]) == 0
    assert (things / "his.txt").read_text(encoding="utf-8") == "kept"


def test_gagos_starts_without_that_folder_too(backend_up, monkeypatch, capsys) -> None:
    (backend_up.tmp / "repo" / "work").write_text("a file, no folder", encoding="utf-8")
    monkeypatch.setattr(daily_backend, "_wait_health", lambda port, s: 200)
    assert daily_backend.main(["up"]) == 0
    assert "the folder for things could not be made: " in capsys.readouterr().out
    assert [kind for kind, _ in backend_up.events].count("spawn") == 2


def test_a_hung_backend_is_stopped_before_a_new_one_starts(
    backend_up, monkeypatch, capsys
) -> None:
    daily_backend._write_state(_recorded())
    waits = iter([None, 200, 200])  # the slow wait, then the new executor and backend
    monkeypatch.setattr(daily_backend, "_wait_health", lambda port, s: next(waits))
    daily_backend.main(["up"])
    kinds = [kind for kind, _ in backend_up.events]
    assert backend_up.events[:2] == [("kill", 5151), ("kill", 5150)]
    assert kinds.count("spawn") == 2 and kinds.index("spawn") > 1
    assert "has not answered for 120s: stopping it" in capsys.readouterr().out
    # The new record says which processes the next `up` may stop.
    assert set(daily_backend._read_state()["created"]) == {"executor", "backend"}


@pytest.mark.parametrize("record", ["no creation time", "pid now another program's"])
def test_a_pid_it_cannot_prove_is_ours_is_never_killed(
    backend_up, monkeypatch, record
) -> None:
    state = _recorded(created=record != "no creation time")
    if record == "pid now another program's":
        backend_up.created[5151] = "2026-11-12T17:10:02.0000000Z"  # after a reboot
    daily_backend._write_state(state)
    monkeypatch.setattr(daily_backend, "_wait_health", lambda port, s: 200)
    daily_backend.main(["up"])
    killed = [pid for kind, pid in backend_up.events if kind == "kill"]
    # The executor beside a foreign pid is provably its own, and is stopped.
    assert killed == ([] if record == "no creation time" else [5150])


def test_the_executor_serves_on_the_loop_that_keeps_listening() -> None:
    """2026-11-24: one dropped client closed a Windows proactor's listener
    (aios/runtime/windows_loop.py); the executor serves on the same resilient
    loop the backend does, named once."""
    from aios.runtime.windows_loop import LOOP_FACTORY

    command = daily_backend.executor_command()
    assert "aios.executor_service:app" in command
    assert command[command.index("--loop") + 1] == LOOP_FACTORY


def test_an_executor_left_alone_is_stopped_before_a_new_one_starts(
    backend_up, monkeypatch
) -> None:
    """The backend had died, its executor had not. A second one started, could
    not take the port, and took the first one's place in the record (F1725)."""
    daily_backend._write_state(_recorded())
    del backend_up.created[5151]  # the backend is gone
    monkeypatch.setattr(daily_backend, "_wait_health", lambda port, s: 200)
    daily_backend.main(["up"])
    assert backend_up.events[0] == ("kill", 5150)
    assert [kind for kind, _ in backend_up.events].count("spawn") == 2
