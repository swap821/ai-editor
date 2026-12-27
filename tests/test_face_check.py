"""GAGOS looks at its own face (2026-12-27).

For 19 days the operator's GAGOS showed a black screen while the server answered and
about 3,000 tests were green: nothing looked.
"""

from __future__ import annotations

import asyncio
import struct
import zlib
from datetime import datetime, timedelta, timezone

import pytest

from tools import face_check, health_watch as hw

NOW = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)
NIGHT, BODY = (3, 5, 9), (120, 60, 200)


def _png(color_at, *, width=60, height=40, how=0, alpha=False) -> bytes:
    """A picture as Chrome writes it, each row packed with filter *how*."""
    step = 4 if alpha else 3
    raw, above = b"", bytes(width * step)
    for y in range(height):
        row = b"".join(
            bytes(color_at(x / width, y / height)) + (b"\xff" if alpha else b"")
            for x in range(width)
        )
        packed = bytearray()
        for i, value in enumerate(row):
            left = row[i - step] if i >= step else 0
            corner = above[i - step] if i >= step else 0
            near = left + above[i] - corner
            nearest = min(
                (left, above[i], corner), key=lambda v: abs(near - v)
            )  # the first of equals, as PNG has it
            guess = (0, left, above[i], (left + above[i]) // 2, nearest)[how]
            packed.append((value - guess) & 255)
        raw += bytes([how]) + bytes(packed)
        above = row

    def chunk(name: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + name
            + data
            + struct.pack(">I", zlib.crc32(name + data))
        )

    head = struct.pack(">IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _being(x: float, y: float):
    return BODY if 0.55 < x < 0.8 and 0.1 < y < 0.6 else NIGHT


@pytest.mark.parametrize("alpha", [False, True])
@pytest.mark.parametrize("how", range(5))
def test_it_reads_every_way_a_picture_is_packed(how, alpha) -> None:
    share = face_check.painted_share(_png(_being, how=how, alpha=alpha))
    assert share == pytest.approx(63 / 204)


def test_a_black_screen_with_its_controls_at_the_bottom_is_not_the_being() -> None:
    def controls(x: float, y: float):
        return (123, 245, 251) if y > 0.8 or x < 0.3 else NIGHT

    share = face_check.painted_share(_png(controls, how=4))
    assert share == 0.0 < face_check.ENOUGH


# --- the mouse -------------------------------------------------------------------


class _Page:
    """A page that needs *seconds* for each move of the mouse."""

    def __init__(self, *seconds: float) -> None:
        self.seconds, self.moves = list(seconds), []

    async def evaluate(self, _script: str) -> str:
        return "[1000, 800]"

    async def send(self, method: str, **where) -> dict:
        assert method == "Input.dispatchMouseEvent"
        self.moves.append((where["x"], where["y"]))
        await asyncio.sleep(self.seconds[len(self.moves) - 1])
        return {}


@pytest.mark.parametrize(
    ("seconds", "still"),
    [((0, 0, 0), False), ((0, 9, 0), True), ((9, 0, 0), True)],
)
def test_it_notices_a_page_the_mouse_stands_still(monkeypatch, seconds, still) -> None:
    """2026-12-27: the being was drawn, every check was green, and one move of the mouse
    stood the page still for 61 seconds. The operator found it."""
    monkeypatch.setattr(face_check, "MOUSE_S", 0.05)
    page = _Page(*seconds)
    assert asyncio.run(face_check._stands_still(page)) is still
    # The mouse moves where the being stands.
    share = [(x / 1000, y / 800) for x, y in page.moves]
    assert all(0.4 < x < 0.95 and 0.05 < y < 0.65 for x, y in share)


# --- the daily look --------------------------------------------------------------


def test_it_looks_once_a_day_and_rings_when_the_being_is_gone() -> None:
    looks: list[int] = []

    def look() -> str:
        looks.append(1)
        return "the being is not drawn"

    state, rang, seen = hw.check_face({}, look=look, now=NOW)
    assert state["looked"] and rang[0].title == "Something is wrong with GAGOS's face"
    assert rang[0].detail == "When you open GAGOS, the being is not drawn."
    later = NOW + timedelta(hours=5)
    assert hw.check_face(seen, look=look, now=later)[1:] == ([], seen)
    assert len(looks) == 1
    tomorrow = hw.check_face(seen, look=lambda: "", now=NOW + timedelta(days=1))
    assert tomorrow[1] == [] and tomorrow[2]["wrong"] == ""


def _once(tmp_path, notify, **more) -> hw.RunReport:
    quiet = ({"ok": True}, [])
    return hw.run_once(
        data_dir=tmp_path,
        notify=notify,
        ollama_check=lambda: quiet,
        ci_runs=lambda: [],
        recent_runs=lambda: [],
        open_pulls=lambda: [],
        brief=lambda: {"broke": [], "waiting": []},
        sandbox=lambda seen: ({}, [], seen),
        attestation=lambda seen: ({}, [], seen),
        now=NOW,
        **more,
    )


def test_a_ring_that_did_not_show_rings_again(tmp_path) -> None:
    def face(seen: dict):
        return hw.check_face(seen, look=lambda: "it is black", now=NOW)

    rang: list[str] = []
    _once(tmp_path, lambda title, _: rang.append(title) and False, face=face)
    _once(tmp_path, lambda title, _: not rang.append(title), face=face)
    _once(tmp_path, lambda title, _: not rang.append(title), face=face)
    assert rang.count("Something is wrong with GAGOS's face") == 2


def test_a_look_that_cannot_be_made_is_said_and_made_again(tmp_path) -> None:
    looks: list[int] = []

    def face(_seen: dict):
        looks.append(1)
        raise OSError("Chrome is not installed")

    rang: list[str] = []
    for _ in range(2):
        report = _once(tmp_path, lambda title, _: not rang.append(title), face=face)
        assert "Chrome is not installed" in report.crashed["face"]
    assert len(looks) == 2 and rang == ["GAGOS's health watch: its face check failed"]


def test_only_the_operators_own_run_opens_a_browser(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(face_check, "look", lambda: pytest.fail("a browser opened"))
    assert _once(tmp_path, lambda *_: True).face == {"looked": False}
    asked: dict = {}
    monkeypatch.setattr(
        hw, "run_once", lambda **more: asked.update(more) or hw.RunReport(ts="t")
    )
    assert hw.main(["--once", "--quiet"]) == 0
    assert asked["face"] is hw.check_face
