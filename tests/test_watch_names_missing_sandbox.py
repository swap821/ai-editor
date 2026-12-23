"""The doorbell names a sandbox image master needs and Docker lacks (2026-12-06).

On 2026-12-04 a lockfile fix (15ac60d2) changed the name of the frontend
sandbox image, and nobody built the new one. On 12-06 GAGOS's first mission
through its mission path ran: its colony's three changes passed the static
checks, and the sandbox could not judge them ("aios-verify-web:c69b912a623e is
not built"). Only the hour's log said so. The health watch now asks Docker for
each image master's sandbox needs and rings, once a day while one is missing,
with the command that builds it.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aios.maintenance import sandbox_tests as sb
from tests.test_health_watch import hw

DAY = datetime(2026, 12, 6, 17, 0, tzinfo=timezone.utc)
FILES = {
    "requirements.txt": b"fastapi==1\r\n",
    "Dockerfile.verify": b"FROM python:3.12-slim\r\n",
    "frontend/package-lock.json": b'{"lockfileVersion": 3}\r\n',
    "tools/verify_web_run.sh": b"#!/bin/sh\n",
}
WEB = sb.web_image(
    FILES["frontend/package-lock.json"], FILES["tools/verify_web_run.sh"]
)
PY = sb.verify_image(FILES["requirements.txt"], FILES["Dockerfile.verify"])


def _images():
    return hw.master_sandbox_images(read=FILES.__getitem__)


def test_the_images_are_named_by_the_sandboxs_own_formula() -> None:
    [(py, py_image, py_hint), (web, web_image, web_hint)] = _images()
    assert (py, py_image, web, web_image) == ("Python", PY, "frontend", WEB)
    assert py_hint == sb.build_hint(
        FILES["requirements.txt"], FILES["Dockerfile.verify"]
    )
    # The recipe is in the name: the image without ruff was never rebuilt
    # while the name was the requirements' alone (2026-12-08).
    assert PY != sb.verify_image(FILES["requirements.txt"])
    assert web_hint.startswith("docker build -f Dockerfile.verify-web ")
    assert web_hint.endswith(f"-t {WEB} .")


def test_line_endings_name_another_image_so_master_is_read_as_checked_out(
    monkeypatch,
) -> None:
    lf = FILES["frontend/package-lock.json"].replace(b"\r\n", b"\n")
    assert sb.web_image(lf) != sb.web_image(FILES["frontend/package-lock.json"])
    asked: list[list[str]] = []

    def run(argv, **kw):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=b"x", stderr=b"")

    monkeypatch.setattr(hw.subprocess, "run", run)
    assert hw._master_file("requirements.txt") == b"x"
    assert asked[0][-3:] == ["cat-file", "--filters", "origin/master:requirements.txt"]


def _check(seen: dict, have: dict, now: datetime = DAY):
    return hw.check_sandbox(seen, images=_images, present=have.get, now=now)


def test_a_missing_image_rings_with_how_to_build_it_once_a_day() -> None:
    have = {PY: True, WEB: False}
    state, [rung], seen = _check({}, have)
    assert state == {"read": True, "images": {PY: True, WEB: False}}
    assert rung.title == "GAGOS's sandbox cannot run"
    assert (
        f"The frontend sandbox image {WEB} that master needs is not built"
        in rung.detail
    )
    assert rung.detail.endswith(
        sb.web_build_hint(
            *[
                FILES[k]
                for k in ("frontend/package-lock.json", "tools/verify_web_run.sh")
            ]
        )
    )
    assert _check(seen, have, DAY + timedelta(hours=6))[1] == [], "once the same day"
    assert len(_check(seen, have, DAY + timedelta(days=1))[1]) == 1, (
        "again the next day"
    )


def test_a_built_image_is_quiet_and_a_new_loss_rings_again_the_same_day() -> None:
    _, _, seen = _check({}, {PY: True, WEB: False})
    state, rung, seen = _check(seen, {PY: True, WEB: True})
    assert rung == [] and seen == {"rang": []}
    assert state["images"] == {PY: True, WEB: True}
    assert len(_check(seen, {PY: True, WEB: False})[1]) == 1


def test_docker_not_answering_rings_once_and_names_no_image() -> None:
    state, [rung], seen = _check({}, {PY: None, WEB: False})
    assert state["docker"] is False
    assert rung.detail.startswith("Docker is not answering")
    assert WEB not in rung.detail
    assert _check(seen, {PY: None})[1] == []


def test_master_that_cannot_be_read_is_logged_not_rung() -> None:
    def broken():
        raise subprocess.CalledProcessError(128, ["git"])

    state, rung, seen = hw.check_sandbox({"rang": ["x"]}, images=broken, now=DAY)
    assert state["read"] is False and "CalledProcessError" in state["error"]
    assert rung == [] and seen == {"rang": ["x"]}


def test_docker_is_asked_without_a_window_and_no_such_image_is_missing(
    monkeypatch,
) -> None:
    said = {"code": 1, "err": b"Error: No such image: aios-verify-web:x"}

    def run(argv, **kw):
        return subprocess.CompletedProcess(
            argv, said["code"], stdout=b"", stderr=said["err"]
        )

    monkeypatch.setattr(hw.subprocess, "run", run)
    assert hw.docker_image_present("aios-verify-web:x") is False
    said["err"] = b"error during connect: open //./pipe/docker_engine"
    assert hw.docker_image_present("aios-verify-web:x") is None
    said["code"] = 0
    assert hw.docker_image_present("aios-verify-web:x") is True


def test_a_cycle_rings_it_logs_it_and_remembers_it(tmp_path: Path) -> None:
    shown: list[tuple[str, str]] = []

    def cycle():
        return hw.run_once(
            data_dir=tmp_path,
            notify=lambda t, b: shown.append((t, b)) or True,
            ollama_check=lambda: ({"available": True}, []),
            ci_runs=lambda: [],
            recent_runs=lambda: [],
            open_pulls=lambda: [],
            brief=lambda: {},
            sandbox=lambda seen: _check(seen, {PY: True, WEB: False}),
            attestation=lambda seen: ({}, [], seen),
        )

    cycle()
    cycle()
    assert [t for t, _ in shown] == ["GAGOS's sandbox cannot run"]
    first = json.loads(
        (tmp_path / "health_watch.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert first["sandbox"]["images"] == {PY: True, WEB: False}
