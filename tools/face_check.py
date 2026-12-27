"""Is GAGOS's face really there? (2026-12-27)

From 2026-12-08 to 12-27 the operator's GAGOS showed a black screen. The server
answered, about 3,000 tests were green, and nothing looked. This looks: it opens the
face in a headless browser as a visitor, waits for the input field, and measures how
much is painted where the being stands. Then it moves the mouse over the being: on
2026-12-27 the being was back, and one move of the mouse stood the page still for a
minute.

It signs in nowhere, types nothing, and keeps one picture: the last that was wrong
(``<AIOS_DATA_DIR>/gagos_eye/face-wrong.png``).

    python tools/face_check.py            # look at the operator's face and say
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import struct
import subprocess
import sys
import time
import zlib
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools import gagos_eye as eye  # noqa: E402 - found through the line above
from tools import gagos_journeys as journeys  # noqa: E402

FACE = "http://localhost:5173/"
#: Where the being stands on a wide screen: shares of the picture's width and height.
PLACE_X, PLACE_Y = (0.40, 0.95), (0.05, 0.65)
#: A channel this bright is painted. The night sky behind the being is darker.
PAINTED = 40
#: At least this share of the place is painted when the being is there. Measured on
#: 2026-12-27: 20 to 28 percent with it, 0.0 on the black screen.
ENOUGH = 0.03
#: The being arrives over some seconds, slower where no graphics card draws it.
PATIENCE_S = 45
#: The page answers each move of the mouse within this. Measured on 2026-12-27: a few
#: milliseconds, and 61 seconds when it stood still.
MOUSE_S = 5.0


def _rows(png: bytes) -> Iterator[tuple[int, int, int, int, bytearray]]:
    """The rows of an 8-bit RGB or RGBA picture, as Chrome writes them: width,
    height, bytes a pixel, the row's number, its bytes."""
    width, height, depth, kind, _, _, interlaced = struct.unpack(">IIBBBBB", png[16:29])
    if depth != 8 or kind not in (2, 6) or interlaced:
        raise eye.EyeUnavailable("Chrome wrote a kind of picture this cannot read")
    step = 3 if kind == 2 else 4
    packed, at = [], 8
    while at < len(png):
        size = int.from_bytes(png[at : at + 4], "big")
        if png[at + 4 : at + 8] == b"IDAT":
            packed.append(png[at + 8 : at + 8 + size])
        at += size + 12
    raw = zlib.decompress(b"".join(packed))
    stride = width * step
    above = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        how, row = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for i in range(stride) if how else ():
            left = row[i - step] if i >= step else 0
            up = above[i]
            if how == 1:
                guess = left
            elif how == 2:
                guess = up
            elif how == 3:
                guess = (left + up) // 2
            else:
                corner = above[i - step] if i >= step else 0
                near = left + up - corner
                d_left, d_up = abs(near - left), abs(near - up)
                d_corner = abs(near - corner)
                if d_left <= d_up and d_left <= d_corner:
                    guess = left
                else:
                    guess = up if d_up <= d_corner else corner
            row[i] = (row[i] + guess) & 255
        yield width, height, step, y, row
        above = row


def painted_share(png: bytes) -> float:
    """How much of the being's place is painted, from 0 to 1."""
    seen = painted = 0
    for width, height, step, y, row in _rows(png):
        if y >= height * PLACE_Y[1]:
            break
        if y < height * PLACE_Y[0] or y % 2:
            continue
        first, last = int(width * PLACE_X[0]), int(width * PLACE_X[1])
        for x in range(first, last, 2):
            at = x * step
            seen += 1
            painted += max(row[at : at + 3]) >= PAINTED
    return painted / seen if seen else 0.0


async def _tab(port: int, url: str) -> str:
    """The page's DevTools socket. The tab may open a moment after the browser."""
    for left in range(20, -1, -1):
        try:
            return await asyncio.to_thread(journeys.page_socket, port, url)
        except journeys.JourneyRefused:
            if not left:
                raise
            await asyncio.sleep(0.5)
    raise AssertionError("unreachable")


async def _stands_still(page: journeys.Cdp) -> bool:
    """Whether the page stops answering when the mouse moves over the being."""
    width, height = json.loads(
        await page.evaluate("JSON.stringify([innerWidth, innerHeight])")
    )
    x, y = width * sum(PLACE_X) / 2, height * sum(PLACE_Y) / 2
    for step in range(3):
        move = {"type": "mouseMoved", "x": round(x) + 12 * step, "y": round(y)}
        try:
            await asyncio.wait_for(
                page.send("Input.dispatchMouseEvent", **move), MOUSE_S
            )
        except TimeoutError:
            return True
    return False


async def _wrong(url: str, browser_profile: Path) -> tuple[str, bytes]:
    """("", b"") when the face is there; else what is wrong, and the last picture."""
    import websockets

    port = await asyncio.to_thread(journeys.devtools_port, browser_profile)
    async with websockets.connect(await _tab(port, url), max_size=None) as connection:
        page = journeys.Cdp(connection)
        await page.send("Page.enable")
        deadline = time.monotonic() + PATIENCE_S
        field = f"document.querySelector({json.dumps(journeys.COMPOSER)})"
        there, share, picture = False, 0.0, b""
        while time.monotonic() < deadline:
            await asyncio.sleep(3)
            there = bool(await page.evaluate(f"Boolean({field})"))
            if not there:
                continue
            shot = await page.send("Page.captureScreenshot", format="png")
            picture = base64.b64decode(shot["data"])
            share = await asyncio.to_thread(painted_share, picture)
            if share >= ENOUGH:
                if await _stands_still(page):
                    return "the page stands still when the mouse moves over it", picture
                return "", b""
        if there:
            return (
                "the being is not drawn: its place on the screen is black "
                f"({share:.1%} painted)",
                picture,
            )
        said = str(await page.evaluate("document.body?.innerText ?? ''"))
        shot = await page.send("Page.captureScreenshot", format="png")
        return (
            "the input field never appeared"
            + (f'; the page says "{" ".join(said.split())[:80]}"' if said else ""),
            base64.b64decode(shot["data"]),
        )


def look(url: str = FACE) -> str:
    """What is wrong with the face at *url*, or "" when the being is there. Raises
    :class:`tools.gagos_eye.EyeUnavailable` or ``JourneyRefused`` when it could not
    be looked at."""
    where = eye.profile("face")
    (where / "DevToolsActivePort").unlink(missing_ok=True)
    browser = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        journeys.launch_argv(url, where, headless=True),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        wrong, picture = asyncio.run(_wrong(url, where))
    finally:
        browser.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            browser.wait(timeout=20)
    if picture:
        (where.parent / "face-wrong.png").write_bytes(picture)
    return wrong


def main() -> int:
    wrong = look(sys.argv[1] if len(sys.argv) > 1 else FACE)
    print(wrong or "the face is there, the being in it, and it answers the mouse")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
