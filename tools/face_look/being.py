"""The being itself in the moments the operator meets it: a close picture, a silent
clip without any words, and how much of it moves.

The clips are the test of its body language: mixed and without a sound, does the
operator name the moment? On 2026-12-28 rest, writing, thinking and speaking looked
the same. ``MOMENTS`` grows with every gesture the being learns.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tools.face_look.stage import FIELD, Page, answering, chrome, served
from tools.face_look.states import SPEAKS

#: Where the being stands in a window of 1536x730.
SIZE, CLIP = (1536, 730), {"x": 790, "y": 0, "width": 430, "height": 650, "scale": 1.5}
#: The answer waits this long, so that the thinking can be seen.
THINKS_MS = 6000
SLOWLY = f"""{SPEAKS}
const ask = window.fetch; window.fetch = async (...a) => {{
  if (String(a[0]?.url ?? a[0]).endsWith('/api/v1/chat')) await new Promise(r => setTimeout(r, {THINKS_MS}));
  return ask(...a); }};"""

#: The share of the being's bright points that changed visibly between two pictures.
CHANGED = """(async (a, b) => { const px = async s => { const i = new Image(); i.src = 'data:image/png;base64,' + s; await i.decode();
    const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const x = c.getContext('2d'); x.drawImage(i, 0, 0);
    return x.getImageData(0, 0, c.width, c.height).data; };
  const p = await px(a), q = await px(b); let lit = 0, moved = 0;
  for (let i = 0; i < p.length; i += 4) { const l = (p[i] + p[i+1] + p[i+2]) / 3, m = (q[i] + q[i+1] + q[i+2]) / 3;
    if (l > 40 || m > 40) { lit++; if (Math.abs(l - m) > 30) moved++; } }
  return Math.round(100 * moved / Math.max(lit, 1)); })"""

#: The scene without the page around it: no word gives the moment away.
FILM = """(async (ms) => { const canvas = document.querySelector('.scene-layer canvas');
  const film = new MediaRecorder(canvas.captureStream(30), { mimeType: 'video/webm;codecs=vp9', videoBitsPerSecond: 8e6 }), parts = [];
  film.ondataavailable = (e) => parts.push(e.data); film.start();
  await new Promise((r) => setTimeout(r, ms)); await new Promise((r) => { film.onstop = r; film.stop(); });
  const bytes = new Uint8Array(await new Blob(parts).arrayBuffer()); let text = '';
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(text); })"""


def _rest(page: Page) -> None:
    page.listen(3)


def _writes(page: Page) -> None:
    page.js(f"document.querySelector({json.dumps(FIELD)})?.focus();1")
    for word in ("What ", "is ", "on ", "my ", "day ", "today?"):
        page.send("Input.insertText", text=word)
        page.listen(0.25)


def _thinks(page: Page) -> None:
    _writes(page)
    page.key("Enter", 13)
    page.listen(1.2)


def _speaks(page: Page) -> None:
    _thinks(page)
    page.listen(THINKS_MS / 1000)


@dataclass(frozen=True)
class Moment:
    reach: Callable[[Page], None]


MOMENTS = {
    "rests": Moment(_rest),
    "listens": Moment(_writes),
    "thinks": Moment(_thinks),
    "speaks": Moment(_speaks),
}


def run(face: Path, out: Path, clip_ms: int = 2000) -> None:
    pictures: dict[str, str] = {}
    out.mkdir(parents=True, exist_ok=True)
    with served(face), chrome() as page:
        page.size(*SIZE)
        for name, moment in MOMENTS.items():
            with answering(signed_in=True):
                page.go(SLOWLY, fresh=True)
                page.until(
                    "document.querySelector('.lm-app')?.dataset.intakeAnchored === 'true'"
                )
                page.listen(3)
                moment.reach(page)
                first = page.picture(out / f"being-{name}.png", CLIP)
                film = page.js(f"{FILM}({clip_ms})")
                (out / f"being-{name}.webm").write_bytes(base64.b64decode(film or ""))
                second = page.picture(out / f"being-{name}-later.png", CLIP)
                pictures[name] = first
                moved = page.js(f"{CHANGED}({json.dumps(first)}, {json.dumps(second)})")
                print(
                    f"it {name}: {moved}% of its light changes in {clip_ms / 1000:g} s"
                )
        for name, picture in pictures.items():
            if name != "rests":
                differs = page.js(
                    f"{CHANGED}({json.dumps(pictures['rests'])}, {json.dumps(picture)})"
                )
                print(f"it {name} and it rests: {differs}% of its light differs")
