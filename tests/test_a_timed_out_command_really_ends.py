"""A sandboxed command whose time is up is ended, not only reported so.

Only its docker client was killed: the container ran on, and a few of them fill
the operator's 16 GB laptop (audit F0644, 2026-12-23).
"""

from __future__ import annotations

import subprocess

import pytest

from aios.core import executor
from aios.core.executor import DockerRunner


class Docker:
    """A docker whose `run` never ends in time; its container is there from the
    *appears*-th removal on, and *stuck* means it does not go."""

    def __init__(self, *, appears: int = 1, stuck: bool = False, hangs=False) -> None:
        self.asked: list[list[str]] = []
        self.appears, self.stuck, self.hangs = appears, stuck, hangs
        self.name = ""
        self.removals = 0
        self.alive = False

    def __call__(self, argv, **kwargs):
        self.asked.append(argv)
        out = ""
        if argv[1] == "run":
            self.name = argv[argv.index("--name") + 1]
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if self.hangs:
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if argv[1] == "rm":
            assert argv[1:] == ["rm", "--force", self.name]
            self.removals += 1
            self.alive = self.removals < self.appears or self.stuck
        elif argv[1] == "ps":
            assert argv[-1] == f"name=^/{self.name}$"
            out = "4f1c\n" if self.alive else ""
        # Docker 29: 0 even when there was nothing to remove.
        return subprocess.CompletedProcess(argv, 0, out, "")


@pytest.fixture()
def warned(monkeypatch):
    said: list[dict] = []
    monkeypatch.setattr(executor.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        executor.logger, "warning", lambda _text, **more: said.append(more)
    )
    return said


def _time_out(tmp_path, docker) -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        DockerRunner(process_runner=docker)(
            "pytest -q", cwd=str(tmp_path), env={}, timeout_s=1
        )


@pytest.mark.parametrize("appears", [1, 2])
def test_the_container_is_gone_afterwards(tmp_path, warned, appears) -> None:
    """Also one that was still being made when the time was up."""
    docker = Docker(appears=appears)
    _time_out(tmp_path, docker)
    assert docker.name.startswith("aios-exec-") and not docker.alive
    assert warned == []


@pytest.mark.parametrize("trouble", [{"stuck": True}, {"hangs": True}])
def test_one_that_does_not_go_is_said(tmp_path, warned, trouble) -> None:
    docker = Docker(**trouble)
    _time_out(tmp_path, docker)
    assert [more["container"] for more in warned] == [docker.name]


def test_every_run_has_a_name_of_its_own(tmp_path, warned) -> None:
    names = set()
    for _ in range(2):
        docker = Docker()
        _time_out(tmp_path, docker)
        names.add(docker.name)
    assert len(names) == 2
