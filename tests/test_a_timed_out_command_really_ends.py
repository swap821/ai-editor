"""A sandboxed command whose time is up is ended, not only reported so.

Only its docker client was killed: the container ran on, and a few of them fill
the operator's 16 GB laptop (audit F0644, 2026-12-23).
"""

from __future__ import annotations

import subprocess

import pytest

from aios.core.executor import DockerRunner


class Docker:
    """Records each docker command; `run` never ends in time."""

    def __init__(self, *, kill_fails: bool = False) -> None:
        self.asked: list[list[str]] = []
        self.kill_fails = kill_fails

    def __call__(self, argv, **kwargs):
        self.asked.append(argv)
        if argv[1] == "run" or self.kill_fails:
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.mark.parametrize("kill_fails", [False, True])
def test_the_container_of_a_timed_out_command_is_ended(tmp_path, kill_fails) -> None:
    docker = Docker(kill_fails=kill_fails)
    runner = DockerRunner(process_runner=docker)
    with pytest.raises(subprocess.TimeoutExpired):
        runner("pytest -q", cwd=str(tmp_path), env={}, timeout_s=1)
    run, kill = docker.asked
    name = run[run.index("--name") + 1]
    assert name.startswith("aios-exec-") and kill[1:] == ["kill", name]


def test_every_run_has_a_name_of_its_own(tmp_path) -> None:
    docker = Docker()
    for _ in range(2):
        with pytest.raises(subprocess.TimeoutExpired):
            DockerRunner(process_runner=docker)(
                "pytest", cwd=str(tmp_path), env={}, timeout_s=1
            )
    names = [a[a.index("--name") + 1] for a in docker.asked if a[1] == "run"]
    assert len(set(names)) == 2
