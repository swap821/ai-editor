"""What the face costs the graphics card at rest: with it and without it, right after
one another, because everything else on the laptop uses the same card."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from tools.face_look.stage import answering, chrome, served

ASKED = {
    "percent": "utilization.gpu",
    "watts": "power.draw",
    "degrees": "temperature.gpu",
}


def card() -> list[float]:
    """The card right now, in the order of ``ASKED``. Zeros without one."""
    try:
        said = subprocess.run(
            [
                "nvidia-smi",
                f"--query-gpu={','.join(ASKED.values())}",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        ).stdout
        return [float(value) for value in said.split(",")]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return [0.0] * len(ASKED)


def middle(samples: list[list[float]]) -> list[float]:
    return [sorted(column)[len(column) // 2] for column in zip(*samples, strict=True)]


def _over(seconds: int, wait: Callable[[float], object]) -> list[float]:
    samples = []
    for _ in range(seconds):
        wait(1)
        samples.append(card())
    return middle(samples)


def run(face: Path, seconds: int = 40) -> None:
    without = _over(seconds, time.sleep)
    with (
        served(face),
        answering(signed_in=True),
        chrome((1536, 816)) as page,
    ):
        page.go(fresh=True)
        page.listen(12)  # the being arrives
        there = _over(seconds, page.listen)
    for name, closed, opened in zip(ASKED, without, there, strict=True):
        print(f"{name}: {closed:g} without the face, {opened:g} with it")
