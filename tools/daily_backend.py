"""The operator's daily backend, started the same way every time.

Why (2026-10-29, "make the daily animal boring"). Until today his daily
backend's settings lived in an agent's scratch script. Started any other way it
ran under another scope identity, so every reflex he had earned stopped
matching; or without the live learning key, so an activation could not be
signed; or with his user-wide ``AIOS_ROUTER_CLOUD_TASKS=reasoning,coding``,
so a coding turn on ``auto`` went to the cloud first. Each failure is silent.
This is the one way to start it, with every setting he chose:

=============================  ====================================  ==========
setting                        value                                 decided
=============================  ====================================  ==========
AIOS_SCOPE_ROOTS               training_ground;lab;work (that order)  2026-10-28
AIOS_TASK_SCOPE                work/things                           2026-12-27
AIOS_CONTAINER_IMAGE           aios-verify:<sha12 of requirements + Dockerfile.verify>  2026-12-08
AIOS_EXECUTOR_TIMEOUT_S        120                                   2026-10-28
AIOS_REPLAY_APPROVED_COMMANDS  1                                     2026-10-19
AIOS_ROUTER_CLOUD_TASKS        reasoning,coding, or --cloud-tasks    2026-11-03
AIOS_PLAN_CLAUDE_MODELS        claude-sonnet-5-5,claude-haiku-5-5    2026-11-03
AIOS_PLAN_CODEX_MODELS         gpt-6.1-sol,gpt-6.1-terra,gpt-6-luna  2026-11-03
AIOS_PLAN_JOB_MODEL            claude-opus-5-5                       2026-12-27
AIOS_PROFILE                   production                            2026-11-09
=============================  ====================================  ==========

On 2026-11-03 the operator connected his own plans to the counter: "connect
codex models to counter also and C" (Claude through Claude Code, the GPT models
through Codex; :mod:`aios.core.plan_cli`). Cloud tasks became his own
user-wide choice, ``reasoning,coding``; general and fast turns stay local.
Opus is left out: it would spend the plan he shares with his own sessions
fastest. Since 2026-12-27 it chooses which files a job of his touches, one to
three short questions a job, and nothing else (his yes: a wrong file wastes the
whole job). ``--cloud-tasks ""`` keeps every turn local.

What the operator asks for that is not GAGOS itself is made in ``work/things``
(2026-12-27, his plan of 12-24); ``up`` makes the folder. Until then it was
written into ``work/ai-editor``, a copy of GAGOS from October. A change of GAGOS
itself goes through "Make it a job" to a pull request.

The face (2026-11-03, D14: "plz honestly do all"). The face on :5173 did not
start by itself after a reboot. ``up`` now also makes sure it answers: if
``http://localhost:5173`` is silent it starts it from ``frontend/`` (no window,
detached, output to ``data/services/frontend.log``) and records the pid in the
state file; if something already answers, it is left alone and is not recorded
as ours, so ``down`` never stops a server he started by hand. Without
``frontend/node_modules`` it starts nothing and says to run ``npm ci``. The
watchdog that already runs ``up`` every 15 minutes (``\\GAGOS\\backend``)
thereby brings the face back after every reboot, with no change to his scheduled
tasks.

It is a finished program (2026-12-27). Until then it was Vite's workshop, which
exchanged pieces of the page while it was open, each time a merge changed the
face, five times on that day. Now ``up`` builds the face when its files changed,
beside the one that is served, and puts it in place whole (``data/services/face``);
an open page keeps its own program until it loads itself anew
(``frontend/src/workbench/hooks/useNewerFace.js``). What cannot be built leaves the
face from before; the workshop is served only where there is none.

After the operator's merge (2026-12-23) ``up`` first brings this checkout to
master, when :mod:`tools.follow_master` finds a good moment, and starts the new
code; a merge that does not start is undone and what ran before starts again.

(``docs/operations/WORK_SCOPE.md`` and ``docs/operations/DAILY_BACKEND.md``.)

Commands, from the repository root::

    .venv\\Scripts\\python.exe tools\\daily_backend.py up       # start, then check
    .venv\\Scripts\\python.exe tools\\daily_backend.py check    # would each reflex serve?
    .venv\\Scripts\\python.exe tools\\daily_backend.py status
    .venv\\Scripts\\python.exe tools\\daily_backend.py down
    .venv\\Scripts\\python.exe tools\\daily_backend.py seal     # the operator's act

``check`` is read-only and calls no model: it asks ``Cerebellum.readiness``,
under the scope binding the backend uses, whether each learned reflex would
serve its own request now, and why not. Its exit code is 0 only when at least
one reflex is ready.

Keys: the ones the daily backend needs are read from Windows Credential
Manager in memory and handed to the child processes only. No value is printed
or written; the state file names which were loaded.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

# Found through the line above, and loaded now: after an update the files hold the
# new code, while this process still runs the old one.
from tools import face_check, follow_master, health_watch  # noqa: E402

SERVICES = REPO / "data" / "services"
STATE = SERVICES / "daily.json"
BACKEND_PORT = 8000
EXECUTOR_PORT = 8081
FACE_PORT = 5173
FRONTEND = REPO / "frontend"
#: The finished face that is served: `vite build` of ``frontend/``.
FACE_DIR = SERVICES / "face"
#: An open page asks for parts of its own program later: they stay this long.
KEEP_PARTS_S = 3 * 24 * 3600
#: The keys the daily backend needs, and no others. Loading every stored key
#: also sets ``AIOS_API_TOKEN``, which turns on token-only auth and refused the
#: operator's own local tools (2026-10-19).
KEYS = (
    "AIOS_VERIFICATION_AUTHORITY_KEY",
    "AIOS_EXECUTOR_TOKEN",
    "AIOS_PROMOTION_AUTHORITY_KEY",
    "AIOS_CHECKPOINT_AUTHORITY_KEY",
    "AIOS_LEARNING_KEY_LIVE",
    # The audit chain's signing seed: without it each start signs with a
    # throwaway key and the chain cannot verify (2026-10-29). Loaded when stored.
    "AIOS_AUDIT_PRIVATE_KEY",
)
_DETACHED = (0x00000008 | 0x00000200) if os.name == "nt" else 0
#: The face runs under cmd.exe (npm is a .cmd): CREATE_NO_WINDOW | NEW_PROCESS_GROUP.
#: DETACHED_PROCESS would let cmd.exe open a console window of its own.
_FACE_FLAGS = (0x08000000 | 0x00000200) if os.name == "nt" else 0


def staged_root() -> Path:
    """Where the backend stages maintenance work, so the executor accepts it.

    The backend's own ``config.DATA_DIR`` (the scope lock pins this staging
    root): until 2026-11-04 the executor was pointed at this checkout's
    ``data`` directory whatever ``AIOS_DATA_DIR`` said, and every staged job
    would have been refused had it been set.
    """
    from aios import config

    return config.DATA_DIR / "staged_maintenance"


def verify_image(repo: Path = REPO) -> str:
    """The sandbox image for *repo*'s requirements and ``Dockerfile.verify``:
    the sandbox's own formula, not a copy of it (2026-11-04)."""
    from aios.maintenance.sandbox_tests import VERIFY_DOCKERFILE
    from aios.maintenance.sandbox_tests import verify_image as image_for

    recipe = repo / VERIFY_DOCKERFILE
    return image_for(
        (repo / "requirements.txt").read_bytes(),
        recipe.read_bytes() if recipe.is_file() else b"",
    )


#: The operator's plans at the counter (2026-11-03): see the table above.
CLOUD_TASKS = "reasoning,coding"
PLAN_CLAUDE = ("claude-sonnet-5-5", "claude-haiku-5-5")
PLAN_CODEX = ("gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna")
PLAN_JOB = "claude-opus-5-5"


def daily_settings(
    repo: Path = REPO, *, cloud_tasks: str = CLOUD_TASKS
) -> dict[str, str]:
    """The daily backend's launch settings. No secret is among them.

    ``AIOS_ROUTER_CLOUD_TASKS`` is always set, so a value inherited from the
    user's environment never decides where a turn goes: the launch decides
    (``--cloud-tasks``; his choice since 2026-11-03 is the default).
    """
    return {
        # training_ground FIRST: commands run from the parent of the first root.
        "AIOS_SCOPE_ROOTS": os.pathsep.join(
            str(repo / name) for name in ("training_ground", "lab", "work")
        ),
        "AIOS_TASK_SCOPE": os.path.join("work", "things"),
        "AIOS_CONTAINER_IMAGE": verify_image(repo),
        "AIOS_EXECUTOR_TIMEOUT_S": "120",
        "AIOS_REPLAY_APPROVED_COMMANDS": "1",
        "AIOS_ROUTER_CLOUD_TASKS": cloud_tasks,
        "AIOS_PLAN_CLAUDE_MODELS": ",".join(PLAN_CLAUDE),
        "AIOS_PLAN_CODEX_MODELS": ",".join(PLAN_CODEX),
        "AIOS_PLAN_JOB_MODEL": PLAN_JOB,
        # The operator, 2026-11-09: his counter runs as production, so every
        # command crosses the private executor with isolation proof. Unset,
        # GAGOS is development (aios/config.py DEFAULT_PROFILE).
        "AIOS_PROFILE": "production",
    }


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _health(port: int, timeout: float = 3.0) -> Optional[int]:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/health", timeout=timeout
        ) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:  # noqa: BLE001 - down is down
        return None


def _face_health(timeout: float = 3.0) -> Optional[int]:
    """The dev server answers ``/`` (any HTTP status counts as answering)."""
    try:
        with urllib.request.urlopen(
            f"http://localhost:{FACE_PORT}", timeout=timeout
        ) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:  # noqa: BLE001 - down is down
        return None


def _vite(*args: str) -> list[str]:
    vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
    return [shutil.which("node") or "node", str(vite), *args]


def _face_command(finished: bool) -> list[str]:
    # --strictPort: never drift to :5174 and leave :5173 silent.
    where = ["--port", str(FACE_PORT), "--strictPort"]
    if finished:
        return _vite("preview", "--outDir", str(FACE_DIR), *where)
    run = ["npm", "run", "dev", "--", *where]
    return ["cmd.exe", "/c", *run] if os.name == "nt" else run


def _face_env() -> dict[str, str]:
    """The build writes the backend's address into the program, and the server
    allows the page to call that address and no other."""
    return {**os.environ, "VITE_API_BASE": f"http://localhost:{BACKEND_PORT}"}


def _build_face(into: Path) -> bool:
    """``vite build`` of the code that is here: 5 seconds, and up to 1.3 GB of memory
    for them (measured on his laptop, 2026-12-27)."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            _vite("build", "--outDir", str(into), "--emptyOutDir"),
            cwd=str(FRONTEND),
            env=_face_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
            creationflags=_FACE_FLAGS,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"the face could not be built: {type(exc).__name__}: {exc}")
        return False
    if done.returncode:
        print("the face could not be built:", (done.stderr or done.stdout)[-800:])
        return False
    return (into / "index.html").is_file()


def _face_is_current() -> bool:
    """Whether the finished face is the one of the code that is here."""
    tree = _git("rev-parse", "HEAD:frontend")
    with contextlib.suppress(OSError):
        built_from = (FACE_DIR / "built-from").read_text(encoding="utf-8")
        return (FACE_DIR / "index.html").is_file() and built_from == tree != ""
    return False


def _finished_face() -> bool:
    """Whether there is a finished face to serve, after building the one of the code
    that is here if its files changed.

    It is built beside the one that is served and copied over it part by part, the
    page that names the parts last: whoever loads the face meanwhile gets the old one
    or the new one, whole."""
    if _face_is_current():
        return True
    page, tree = FACE_DIR / "index.html", _git("rev-parse", "HEAD:frontend")
    fresh = SERVICES / "face-new"
    shutil.rmtree(fresh, ignore_errors=True)
    if not _build_face(fresh):
        return page.is_file()
    parts = FACE_DIR / "assets"
    try:
        but_the_page = shutil.ignore_patterns("index.html")
        shutil.copytree(fresh, FACE_DIR, dirs_exist_ok=True, ignore=but_the_page)
        os.replace(fresh / "index.html", page)
        (FACE_DIR / "built-from").write_text(tree, encoding="utf-8")
        for part in parts.iterdir():
            old = time.time() - part.stat().st_mtime > KEEP_PARTS_S
            if old and not (fresh / "assets" / part.name).exists():
                part.unlink()
    except OSError as exc:
        print(f"the new face could not be put in place: {type(exc).__name__}: {exc}")
    shutil.rmtree(fresh, ignore_errors=True)
    return page.is_file()


def _wait_face(answers: bool, seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if (_face_health() is not None) is answers:
            return True
        time.sleep(1)
    return False


def _write_state(state: dict[str, Any]) -> None:
    SERVICES.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _ensure_face(wait_s: float = 60) -> str:
    """Make sure the face answers, and is the finished one of the code that is here.
    Starts it when :5173 is silent, or in place of the workshop this tool started."""
    installed = (FRONTEND / "node_modules").is_dir()
    finished = installed and _finished_face()
    status = _face_health()
    if status is not None:
        state = _read_state()
        face = state.get("face")
        ours = bool(face) and _face_is_ours(face)
        if face and not ours:
            # Not the one this tool started: its record is stale.
            del state["face"]
            _write_state(state)
        if not ours or not finished or face.get("finished"):
            return f"already answers on :{FACE_PORT} (HTTP {status}); left alone"
        if in_use := follow_master.why_not_now(time.time()):
            return f"the workshop on :{FACE_PORT}, for now: {in_use}"
        _kill_tree(face["pid"])
        _wait_face(answers=False, seconds=20)
    if not installed:
        return (
            f"not started: {FRONTEND / 'node_modules'} is missing; "
            f"run npm ci in {FRONTEND}"
        )
    if finished:
        pid = _start_face(finished=True)
        if _wait_face(answers=True, seconds=wait_s):
            return f"started on :{FACE_PORT} (pid {pid})"
        # A face in the workshop is better than none.
        _kill_tree(pid)
    pid = _start_face(finished=False)
    if _wait_face(answers=True, seconds=wait_s):
        return f"started on :{FACE_PORT} (pid {pid}), in the workshop"
    return (
        f"started (pid {pid}) but :{FACE_PORT} did not answer; "
        f"see {SERVICES / 'frontend.log'}"
    )


def _start_face(finished: bool) -> int:
    SERVICES.mkdir(parents=True, exist_ok=True)
    with (SERVICES / "frontend.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            _face_command(finished),
            cwd=str(FRONTEND),
            env=_face_env(),
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=_FACE_FLAGS,
        )
    state = _read_state()
    state["face"] = {
        "pid": process.pid,
        # Its identity: a pid with this creation time is this process and no
        # other, even after the pid is reused.
        "created": _process_created(process.pid),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "port": FACE_PORT,
        "finished": finished,
    }
    _write_state(state)
    return process.pid


def _process_created(pid: int) -> Optional[str]:
    """When the process *pid* was created (UTC, to the 100 ns Windows keeps),
    or None when no such process runs."""
    if os.name != "nt":  # pragma: no cover - the operator's laptop is Windows
        return None
    try:
        out = _run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                f"Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}' | "
                "ForEach-Object { $_.CreationDate.ToUniversalTime().ToString('o') }",
            ],
            timeout=60,
        ).stdout.strip()
    except Exception:  # noqa: BLE001 - unknown is not ours
        return None
    return out or None


def _face_is_ours(face: dict[str, Any]) -> bool:
    """Whether the recorded face process is still the one this tool started:
    the same pid created at the same instant. A recorded pid outlives a reboot
    and can be another program's by then (both reviewers of D14, 2026-11-03);
    a reused pid never has the same creation time. Measured that day: Windows'
    own socket listings (netstat, Get-NetTCPConnection) missed live listeners on
    this laptop, so the port's owner is not what decides."""
    pid, created = face.get("pid"), face.get("created")
    return bool(pid and created) and _process_created(int(pid)) == created


def _kill_tree(pid: int) -> None:
    if os.name == "nt":
        # /T: cmd.exe -> npm -> node; the whole tree goes.
        _run(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=30)
    else:  # pragma: no cover - the operator's laptop is Windows
        try:
            os.kill(int(pid), 15)
        except OSError:
            pass


#: How long a backend this tool started, still running, may take to answer
#: before it is taken for hung (a paged-out backend on a full laptop is slow).
SLOW_BACKEND_WAIT_S = 120


def _running_ours(state: dict[str, Any], name: str) -> Optional[int]:
    """The pid of the service *name* this tool started, when that very process
    still runs: recorded with its creation time, and the same pid still has it.
    A record without one (written before 2026-11-12) is never taken for ours:
    after a reboot its pid can be any program's."""
    pid = (state.get("pids") or {}).get(name)
    created = (state.get("created") or {}).get(name)
    if not pid or not created:
        return None
    return int(pid) if _process_created(int(pid)) == created else None


def _stop_ours() -> None:
    """Stop the backend and the executor this tool started, and nothing else."""
    state = _read_state()
    left = [(name, _running_ours(state, name)) for name in ("backend", "executor")]
    for name, pid in left:
        if pid is not None:
            _kill_tree(pid)
            print(f"stopped {name} (pid {pid})")
    if any(pid is not None for _, pid in left):
        time.sleep(2)


def _wait_health(port: int, seconds: float) -> Optional[int]:
    deadline = time.time() + seconds
    while time.time() < deadline:
        status = _health(port)
        if status is not None:
            return status
        time.sleep(2)
    return None


def _run(command: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        command, capture_output=True, text=True, timeout=timeout, check=False
    )


def _git(*args: str, cwd: Path = REPO) -> str:
    try:
        return _run(["git", "-C", str(cwd), *args]).stdout.strip()
    except Exception:  # noqa: BLE001 - informational only
        return ""


def _read_state() -> dict[str, Any]:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _stored_keys() -> dict[str, str]:
    """The daily keys from the operator's keystore, in memory. Empty when there
    is no keystore (the backend then runs without them, as it would anyway)."""
    sys.path.insert(0, str(REPO))
    try:
        from aios.operations.keystore import (
            KeystoreUnavailable,
            default_keystore,
            production_environment,
        )
    except Exception:  # noqa: BLE001
        return {}
    try:
        stored = production_environment(default_keystore())
    except KeystoreUnavailable:
        return {}
    return {name: value for name, value in stored.items() if name in KEYS}


# --------------------------------------------------------------------------- #
# Preconditions
# --------------------------------------------------------------------------- #
def _ensure_ollama() -> str:
    sys.path.insert(0, str(REPO))
    from tools.health_watch import (
        ollama_available,
        ollama_launch_command,
        start_ollama,
    )

    if ollama_available()[0]:
        return "up"
    command = ollama_launch_command()
    if command is None:
        return "not installed"
    start_ollama(command)
    deadline = time.time() + 60
    while time.time() < deadline:
        if ollama_available()[0]:
            return "started"
        time.sleep(2)
    return "did not come up"


def _docker_answers() -> bool:
    try:
        return _run(["docker", "info"], timeout=20).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _ensure_docker() -> bool:
    if _docker_answers():
        return True
    try:
        _run(["docker", "desktop", "start"], timeout=180)
    except Exception:  # noqa: BLE001
        pass
    deadline = time.time() + 180
    while time.time() < deadline:
        if _docker_answers():
            return True
        time.sleep(5)
    return False


def _image_present(tag: str) -> bool:
    try:
        return _run(["docker", "image", "inspect", tag], timeout=30).returncode == 0
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def executor_command() -> list[str]:
    """The executor's launch: uvicorn on the loop that keeps listening when a
    client drops before its accept (aios/runtime/windows_loop.py), the same
    loop the backend serves on (2026-11-24)."""
    from aios.runtime.windows_loop import LOOP_FACTORY

    return [
        sys.executable,
        "-m",
        "uvicorn",
        "aios.executor_service:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(EXECUTOR_PORT),
        "--loop",
        LOOP_FACTORY,
    ]


#: The scheduled starter ends ``up`` after 15 minutes. Two starts, the new code's
#: and the old one's again, take up to 11: an update begins in the first 3.
UPDATE_BEGINS_WITHIN_S = 180
#: Set for the ``up`` that an update runs: it only starts, it does not update.
STARTING = "GAGOS_UPDATE_STARTING"


def _up_again(args: argparse.Namespace) -> int:
    """``up`` in a new process: after an update this one still runs old code."""
    command = [sys.executable, str(Path(__file__).resolve()), "up"]
    command += ["--cloud-tasks", args.cloud_tasks]
    if args.maintenance_root:
        command += ["--maintenance-root", args.maintenance_root]
    env = {**os.environ, STARTING: "1"}
    return subprocess.run(command, cwd=str(REPO), env=env, check=False).returncode  # noqa: S603


def _tell(text: str) -> None:
    print("told the operator:", text, health_watch.windows_toast("GAGOS", text))


def _follow_master(args: argparse.Namespace, began: float) -> Optional[int]:
    """The reflex to the operator's merge. None when there was nothing to do now."""
    if os.environ.get(STARTING):
        return None
    state = _read_state()
    cut_off = state.get("updating")
    if cut_off:
        # A power cut or a kill ended the last update in the middle.
        step = follow_master.Step(**cut_off)
        if follow_master.runs_here(REPO, step):
            return _finish_update(args, step)
        _update_ended()
    step, why = follow_master.next_step(REPO, refused=state.get("refused_master"))
    if step is None:
        print("master:", why)
        if why.startswith(follow_master.FOR_A_PERSON) and state.get("told") != why:
            _write_state({**_read_state(), "told": why})
            _tell(f"Your merge is not live yet: {why}. Claude Code can do it.")
        return None
    # Stopped is only what can be started again.
    if _health(BACKEND_PORT) is not None and _running_ours(state, "backend") is None:
        print("master: this tool did not start the backend that answers; not touched")
        return None
    if not _docker_answers():
        print("master: Docker is not reachable; later")
        return None
    # Asking GitHub took a while; whoever began something since is not cut off.
    why = follow_master.why_not_now(time.time())
    if not why and time.monotonic() - began > UPDATE_BEGINS_WITHIN_S:
        why = "too little of this quarter-hour is left"
    if why:
        print("master:", why)
        return None
    _write_state({**state, "updating": asdict(step)})
    what = "; ".join(step.titles[:3])
    if not follow_master.take(REPO, step):
        # Nothing was stopped for it, and it is not tried every quarter-hour.
        _update_ended(refused_master=step.after)
        _tell(f"Your merge is not live: git refused it ({what}). Claude Code can look.")
        return None
    return _finish_update(args, step)


def _and_the_face() -> str:
    """What to add when the being is not there after an update, or "". A merge once
    left the operator a black screen for 19 days, and every check was green."""
    if not _face_is_current():
        return ". But its new face could not be built yet; I try again in 15 minutes"
    try:
        wrong = face_check.look()
    except Exception as exc:  # noqa: BLE001 - said in the log; the watch looks daily
        print("the face could not be looked at:", type(exc).__name__, exc)
        return ""
    return f". But look at the face: {wrong}" if wrong else ""


def _update_ended(**more: Any) -> None:
    state = {**_read_state(), **more}
    for done in ("updating", "told"):
        state.pop(done, None)
    _write_state(state)


def _finish_update(args: argparse.Namespace, step: follow_master.Step) -> int:
    """Start the new code that is here now, and tell the operator that it answers;
    or undo it once."""
    what = "; ".join(step.titles[:3])
    _stop_ours()
    code = _up_again(args)
    if _health(BACKEND_PORT) == 200:
        _update_ended()
        _tell(f"Your merge is live: {what}{_and_the_face()}")
        return code
    _stop_ours()
    follow_master.back(REPO, step)
    _update_ended(refused_master=step.after)
    code = _up_again(args)
    now = "What ran before runs again" if _health(BACKEND_PORT) == 200 else "It is down"
    _tell(f"Your merge did not start: {what}. {now}.")
    return code


def up(args: argparse.Namespace) -> int:
    # The face does not depend on the backend, so it is made sure of first: a
    # refusal below (Docker, image) must not leave him without a face.
    began = time.monotonic()
    print("face:", _ensure_face())
    followed = _follow_master(args, began)
    if followed is not None:
        return followed
    if _health(BACKEND_PORT) is not None:
        print(f"a backend already answers on :{BACKEND_PORT}; not starting another.")
        status(args)
        return check(args)

    # 2026-11-12: the watchdog read a 3-second silence as "down" and started a
    # second backend beside a slow one, never stopping it; five were running,
    # each ~1.85 GB committed, on a 16 GB laptop. A backend this tool started
    # that still runs is waited for; one that stays silent is stopped, its
    # whole tree, before anything new starts. Never two.
    previous = _read_state()
    backend = _running_ours(previous, "backend")
    if backend is not None:
        if _wait_health(BACKEND_PORT, SLOW_BACKEND_WAIT_S) is not None:
            print(
                f"the backend this tool started (pid {backend}) answered after a wait; "
                "not starting another."
            )
            status(args)
            return check(args)
        print(
            f"the backend this tool started (pid {backend}) runs but has not answered "
            f"for {SLOW_BACKEND_WAIT_S}s: stopping it before starting a new one"
        )
    # Also an executor whose backend died: it holds the port, and a second one
    # would only take its place in the record.
    _stop_ours()

    settings = daily_settings(cloud_tasks=args.cloud_tasks)
    things = REPO / settings["AIOS_TASK_SCOPE"]
    try:
        things.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # Only work outside GAGOS needs it, and is refused until it is there.
        print(f"the folder for things could not be made: {type(exc).__name__}: {exc}")
    print("ollama:", _ensure_ollama())
    if not _ensure_docker():
        print("refused: Docker is not reachable, and the sandbox needs it")
        return 2
    image = settings["AIOS_CONTAINER_IMAGE"]
    if not _image_present(image):
        from aios.maintenance.sandbox_tests import VERIFY_DOCKERFILE, build_hint

        recipe = REPO / VERIFY_DOCKERFILE
        hint = build_hint(
            (REPO / "requirements.txt").read_bytes(),
            recipe.read_bytes() if recipe.is_file() else b"",
        )
        print(
            f"refused: the sandbox image {image} is not built. Build it with:\n  {hint}"
        )
        return 2

    keys = _stored_keys()
    token = keys.get("AIOS_EXECUTOR_TOKEN") or secrets.token_hex(32)
    base = {**os.environ, **keys, "AIOS_EXECUTOR_TOKEN": token}
    SERVICES.mkdir(parents=True, exist_ok=True)

    def spawn(name: str, command: list[str], env: dict[str, str]) -> int:
        log = (SERVICES / f"{name}.log").open("w", encoding="utf-8")
        process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            command,
            cwd=str(REPO),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=_DETACHED,
        )
        return process.pid

    executor_env = {
        **base,
        "AIOS_EXECUTOR_WORKSPACE_ROOT": str(staged_root()),
        "AIOS_EXECUTOR_HOST": "127.0.0.1",
        "AIOS_EXECUTOR_PORT": str(EXECUTOR_PORT),
    }
    backend_env = {
        **base,
        **settings,
        "AIOS_EXECUTOR_URL": f"http://127.0.0.1:{EXECUTOR_PORT}",
    }
    if args.maintenance_root:
        backend_env["AIOS_MAINTENANCE_PROJECT_ROOT"] = args.maintenance_root

    pids = {
        "executor": spawn("executor", executor_command(), executor_env),
        "backend": spawn("backend", [sys.executable, "-m", "aios"], backend_env),
    }
    state = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "pids": pids,
        # Which processes these pids are: the next `up` stops only these.
        "created": {name: _process_created(pid) for name, pid in pids.items()},
        "code": _git("rev-parse", "HEAD"),
        "settings": settings,
        "maintenance_root": args.maintenance_root,
        "keys_loaded": sorted(keys),
        "executor_health": _wait_health(EXECUTOR_PORT, 90),
        "backend_health": _wait_health(BACKEND_PORT, 240),
    }
    # The state file is rewritten here; the face's record (if ours) must survive,
    # and so must what the reflex to a merge has to remember.
    old = _read_state()
    kept = ("face", "refused_master", "updating", "told")
    state.update({key: old[key] for key in kept if old.get(key)})
    _write_state(state)
    print(json.dumps({k: v for k, v in state.items() if k != "settings"}, indent=2))
    missing = sorted(set(KEYS) - set(keys))
    if missing:
        print("not in the keystore, so not loaded:", ", ".join(missing))
    if state["backend_health"] != 200:
        print(f"the backend did not answer healthy; see {SERVICES / 'backend.log'}")
        return 1
    return check(args)


def check(args: argparse.Namespace) -> int:
    """Run the readiness report in a child process that has the daily settings,
    so configuration is read exactly as the backend reads it at import."""
    settings = daily_settings(cloud_tasks=args.cloud_tasks)
    env = {**os.environ, **_stored_keys(), **settings}
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(Path(__file__).resolve()), "_report"],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode not in (0, 1):
        print(result.stdout[-2000:], result.stderr[-4000:])
        return 2
    report = json.loads(result.stdout.strip().splitlines()[-1])
    image = settings["AIOS_CONTAINER_IMAGE"]
    report["sandbox_image"] = image
    report["sandbox_image_present"] = _image_present(image)
    _print_report(report)
    return 0 if report["ready"] and report["sandbox_image_present"] else 1


def _report() -> int:
    """(child) The readiness report as one JSON line. Reads; writes nothing."""
    sys.path.insert(0, str(REPO))
    from contextlib import nullcontext

    from aios import config
    from aios.api import deps
    from aios.application.memory import reflex_contract
    from aios.application.turns.task_scope import resolve_task_scope
    from aios.core.autonomy import workspace_id
    from aios.core.cerebellum import Cerebellum
    from aios.security import scope_lock

    scope = resolve_task_scope(None)
    adapter = deps.get_memory_authority().adapters.get("cerebellum")
    cerebellum = getattr(adapter, "store", None)
    if not isinstance(cerebellum, Cerebellum):
        raise RuntimeError("the memory authority has no cerebellum")
    binding = scope_lock.scope_context(scope.roots) if scope else nullcontext()
    with binding:
        rows = cerebellum.readiness(emergency_stop=deps.get_emergency_stop())
        identity = reflex_contract.scope_identity()
        workspace = workspace_id()
    report = {
        "task_scope": [str(r) for r in scope.roots] if scope else None,
        "scope_identity": identity,
        "workspace": workspace,
        "auto_routing": (
            "local only"
            if not config.ROUTER_CLOUD_TASKS
            else "cloud-eligible for " + ",".join(config.ROUTER_CLOUD_TASKS)
        ),
        "bedrock_offered": deps.get_bedrock_client() is not None,
        "reflexes": rows,
        "ready": sum(1 for row in rows if row["ready"]),
    }
    print(json.dumps(report))
    return 0 if report["ready"] else 1


def _print_report(report: dict[str, Any]) -> None:
    print(f"scope: {report['scope_identity']}  (task scope {report['task_scope']})")
    print(
        f"auto routing: {report['auto_routing']}; Bedrock offered: {report['bedrock_offered']}"
    )
    print(
        f"sandbox image: {report['sandbox_image']} "
        + ("present" if report["sandbox_image_present"] else "MISSING")
    )
    for row in report["reflexes"]:
        mark = "READY" if row["ready"] else "NOT READY"
        print(
            f"  [{mark}] playbook {row['playbook_id']} (replayed {row['replay_count']}x): {row['goal'][:100]}"
        )
        for reason in row["reasons"]:
            print(f"      - {reason}")
    print(f"{report['ready']} of {len(report['reflexes'])} reflex(es) ready")


def status(args: argparse.Namespace) -> int:
    state = _read_state()
    print(f"backend :{BACKEND_PORT} health: {_health(BACKEND_PORT)}")
    print(f"executor :{EXECUTOR_PORT} health: {_health(EXECUTOR_PORT)}")
    face = state.get("face") or {}
    print(
        f"face :{FACE_PORT} health: {_face_health()} "
        + (
            f"(started by this tool, pid {face['pid']})"
            if face.get("pid")
            else "(not started by this tool)"
        )
    )
    if state:
        print(json.dumps(state, indent=2))
    else:
        print("no state file: this tool has not started a daily backend here")
    return 0


def down(args: argparse.Namespace) -> int:
    state = _read_state()
    pids = (state.get("pids") or {}) if state else {}
    face = (state.get("face") or {}) if state else {}
    if not pids and not face.get("pid"):
        print("no state file: nothing this tool started is recorded; stopping nothing")
        return 1
    for name, pid in pids.items():
        if _running_ours(state, name) is None:
            print(f"{name} (pid {pid}) is not ours any more; not stopped")
            continue
        # /T: the venv launcher re-execs the real interpreter as a child.
        _kill_tree(pid)
        print(f"stopped {name} (pid {pid})")
    ours = False
    if face.get("pid"):
        # A recorded pid outlives a reboot and can be another process's by now:
        # it is stopped only when the server on the port descends from it.
        if _face_health() is None:
            print(f"face (pid {face['pid']}) is not answering; nothing to stop")
        elif not _face_is_ours(face):
            print(
                f"the face answering on :{FACE_PORT} is not the one this tool "
                f"started (pid {face['pid']}); not stopped"
            )
        else:
            ours = True
            _kill_tree(face["pid"])
            print(f"stopped face (pid {face['pid']})")
    time.sleep(2)
    still = [
        p for p in (BACKEND_PORT, EXECUTOR_PORT) if pids and _health(p) is not None
    ]
    if ours and _face_health() is not None:
        still.append(FACE_PORT)
    if still:
        print("still answering on", still)
        return 1
    STATE.unlink(missing_ok=True)
    return 0


#: What the operator reads before they say yes.
SEAL_SAYS = """\
GAGOS's signed record cannot be proven: {wrong}.
This closes it as it is and begins one that can be proven:

  1. A key is made inside Windows' own key store. Nobody sees it.
  2. The old record is kept, every entry, in a file of its own.
  3. The new one's first line says what was closed and what was wrong with it.
  4. The backend starts again, with the key.
"""


def seal(args: argparse.Namespace) -> int:
    """The operator draws the line under the old signed record, in their own terminal
    (:mod:`aios.operations.audit_seal`)."""
    from aios.operations import audit_seal, keystore
    from tools import operator_recover

    if not operator_recover._interactive():
        print("refused: this is the operator's act; run it in a terminal of your own")
        return 2
    store = keystore.default_keystore()
    audit_seal.have_key(store)
    stands = audit_seal.standing()
    if stands.state == audit_seal.WHOLE:
        print(
            f"The record holds, all {stands.entries} entries. There is nothing to do."
        )
        return 0
    if why := follow_master.why_not_now(time.time()):
        print(f"not now: {why}. Nothing was changed; try again in a few minutes.")
        return 1
    print(SEAL_SAYS.format(wrong=stands.wrong))
    if input("Type seal to do it: ").strip().lower() != "seal":
        print("Nothing was changed.")
        return 1
    if not store.get(audit_seal.RECORD_KEY):
        keystore.generate(store, audit_seal.RECORD_KEY)
    audit_seal.have_key(store)
    # What runs now would go on signing with a key of its own.
    _stop_ours()
    if _health(BACKEND_PORT) is not None:
        print("refused: a backend answers that this tool did not start; stop it first")
        return 1
    try:
        closed = audit_seal.seal(datetime.now())
        said = f"Done. From here on the record can be proven. The old one: {closed}"
        code = 0
    except audit_seal.SealRefused as exc:
        said, code = f"Not done: {exc}. Everything is as before.", 1
    finally:
        _up_again(args)
    print(said)
    return code


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument(
        "command", choices=("up", "check", "status", "down", "seal", "_report")
    )
    parser.add_argument(
        "--cloud-tasks",
        default=CLOUD_TASKS,
        help=f'task classes auto may send to the cloud; default "{CLOUD_TASKS}", "" for none',
    )
    parser.add_argument(
        "--maintenance-root",
        default=None,
        help="a clean worktree for self-repair (AIOS_MAINTENANCE_PROJECT_ROOT)",
    )
    args = parser.parse_args(argv)
    if args.command == "_report":
        return _report()
    commands = {
        "up": up,
        "check": check,
        "status": status,
        "down": down,
        "seal": seal,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
