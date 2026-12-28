"""How soon the being's body answers a key and Send.

It never stands still, so not every change is an answer. One counts when it is larger
than anything the being did by itself in the same span of time before the key, and the
same is measured without any key: that must find nothing.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from tools.face_look.being import CLIP, SIZE, SLOWLY
from tools.face_look.stage import Page, answering, chrome, served

#: The being in coarse light values, so that the twinkle of single dots averages out.
COLUMNS, ROWS = 8, 12
#: Head, spine and roots are looked at one by one: a nerve is small beside a brain.
PARTS = 3
#: So much more than by itself, in so many pictures one after another.
MORE, IN_A_ROW = 1.3, 3
SETTLES_S, WATCHED_S = 2.5, 0.9

Frame = tuple[float, Sequence[float]]

WATCH = f"""(({{ x, y, width, height }}) => {{
  const scene = document.querySelector('.scene-layer canvas'), k = scene.width / scene.clientWidth;
  const small = Object.assign(document.createElement('canvas'), {{ width: {COLUMNS}, height: {ROWS} }});
  const ink = small.getContext('2d', {{ willReadFrequently: false }});
  ink.imageSmoothingQuality = 'high';
  const seen = window.__seen = {{ frames: [], at: null }};
  addEventListener('keydown', (e) => {{ seen.at ??= e.timeStamp; }}, {{ capture: true, once: true }});
  requestAnimationFrame(function look(now) {{
    if (window.__seen !== seen) return;
    ink.clearRect(0, 0, {COLUMNS}, {ROWS});
    ink.drawImage(scene, x * k, y * k, width * k, height * k, 0, 0, {COLUMNS}, {ROWS});
    const p = ink.getImageData(0, 0, {COLUMNS}, {ROWS}).data, light = [];
    for (let i = 0; i < p.length; i += 4) light.push(p[i] + p[i + 1] + p[i + 2]);
    if (light.some(Boolean)) seen.frames.push([now, light]); // nothing drawn this time
    requestAnimationFrame(look);
  }});
  return 1; }})"""


def _apart(one: Frame, other: Frame) -> list[float]:
    """How far two pictures are apart, for each part of the being."""
    cells = [abs(a - b) for a, b in zip(one[1], other[1], strict=True)]
    size = len(cells) // PARTS
    return [sum(cells[i * size : (i + 1) * size]) / size for i in range(PARTS)]


def first_change(frames: Sequence[Frame], at: float) -> float | None:
    """Milliseconds from *at* to the first picture that is an answer, or None."""
    before = [f for f in frames if f[0] <= at]
    began, row = 0.0, 0
    for later, frame in enumerate((f for f in frames if f[0] > at), start=1):
        pairs = [_apart(a, b) for a, b in zip(before, before[later:])]
        if len(pairs) < 2 * IN_A_ROW:
            return None  # nothing left to compare with
        by_itself = [max(part) for part in zip(*pairs, strict=True)]
        now = _apart(before[-1], frame)
        if not any(n > MORE * most for n, most in zip(now, by_itself, strict=True)):
            row = 0
            continue
        began, row = (frame[0], 1) if not row else (began, row + 1)
        if row == IN_A_ROW:
            return began - at
    return None


def lighter(frames: Sequence[Frame], at: float, after: float = 500) -> list[float]:
    """How much lighter each part is *after* so many milliseconds, in percent of the
    second before. Darker is less than nothing."""
    dark = (0.0, [0.0] * (COLUMNS * ROWS))
    before = [_apart(dark, f) for f in frames if at - 1000 < f[0] <= at]
    usual = [sum(part) / len(part) for part in zip(*before, strict=True)]
    now = _apart(dark, next(f for f in frames if f[0] >= at + after))
    return [100 * (n / u - 1) for n, u in zip(now, usual, strict=True)]


Answer = tuple[float | None, list[float]]


def _watched(page: Page, key: tuple[str, int] | None) -> Answer:
    page.js(f"{WATCH}({json.dumps(CLIP)})")
    page.listen(SETTLES_S)
    if key:
        page.key(*key)
    else:
        page.js("window.__seen.at = performance.now();1")
    page.listen(WATCHED_S)
    seen = page.js(
        "(() => { const s = window.__seen; window.__seen = null; return s; })()"
    )
    if seen["at"] is None or len(seen["frames"]) < 60:
        raise SystemExit(f"nothing to measure: {len(seen['frames'])} pictures")
    return first_change(seen["frames"], seen["at"]), lighter(seen["frames"], seen["at"])


def _ready(page: Page) -> None:
    page.go(SLOWLY, fresh=True)
    page.until("document.querySelector('.lm-app')?.dataset.intakeAnchored === 'true'")
    page.listen(3)


def run(face: Path, times: int = 3) -> None:
    found: dict[str, list[Answer]] = {"nothing": [], "a key": [], "Send": []}
    with served(face), chrome() as page:
        page.size(*SIZE)
        with answering(signed_in=True):
            _ready(page)
            page.write("a")
            for _ in range(times):
                found["nothing"].append(_watched(page, None))
                found["a key"].append(_watched(page, ("b", 66)))
            for _ in range(times):
                _ready(page)
                page.write("What is on today?")
                found["Send"].append(_watched(page, ("Enter", 13)))
    for what, answers in found.items():
        print(f"after {what}:")
        for soon, light in answers:
            when = "no answer" if soon is None else f"after {soon:.0f} ms"
            head, spine, roots = light
            print(
                f"    {when}; half a second later the head is {head:+.0f}% lighter,"
                f" the spine {spine:+.0f}%, the roots {roots:+.0f}%"
            )
