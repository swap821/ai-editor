"""A tireless user of the face: every control in both views, the mouse everywhere, a
GAGOS that goes away and comes back, a picture that is lost, and minutes of nothing.
It writes down every standstill, every error and everything that stays broken.

On 2026-12-27 it found in one evening what 3,000 green tests had not: nothing had
ever used the face. It plays with recorded answers, so it changes nothing anywhere.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from tools.face_look.answers import Player
from tools.face_look.card import card, middle
from tools.face_look.stage import FIELD, MENU, Page, answering, chrome, served

PARTS = ("load", "out", "in", "crawl", "sizes", "gone", "gl", "idle")
#: Left alone on the way through, so that the way goes on.
NOT_PRESSED = (
    "emergency stop",
    "stop",
    "release",
    "rotate",
    "clear stop",
    "inspect emergency",
)
VIEWS = ("Guided", "Expert / Mirror")
SIZES = ((1280, 640), (1920, 950), (1024, 700), (390, 844))

OPEN_MENU = "the open menu"
CONTROL = "button, [role=button], a[href], input, textarea, select, summary, [role=tab]"
CONTROLS = r"""JSON.stringify([...document.querySelectorAll('CONTROL')].map((e, i) => {
  const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  if (!e.checkVisibility() || r.width < 4 || r.height < 4 || s.visibility === 'hidden' || Number(s.opacity) < 0.05 || e.closest('[inert]')) return null;
  const x = r.x + r.width / 2, y = r.y + r.height / 2;
  const seen = x >= 0 && y >= 0 && x < innerWidth && y < innerHeight;
  const top = seen ? document.elementFromPoint(x, y) : null;
  const mine = top && (e.contains(top) || top.contains(e));
  const name = (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.title || [...(e.labels ?? [])].map((l) => l.innerText).join(' ') || e.name || '').trim().replace(/\s+/g, ' ').slice(0, 70);
  return { i, tag: e.tagName.toLowerCase(), name, room: Boolean(e.closest('.lm-surface')), x: Math.round(x), y: Math.round(y), w: Math.round(r.width), h: Math.round(r.height), seen,
    off: Boolean(e.disabled || e.getAttribute('aria-disabled') === 'true'), free: Boolean(mine || top?.closest('label')?.contains(e)),
    by: !top || mine ? '' : top.closest('.lm-rest-menu__panel') ? 'the open menu' : (top.className?.baseVal ?? top.className ?? top.tagName).toString().slice(0, 60) };
}).filter(Boolean))""".replace("CONTROL", CONTROL)
#: Scroll to a control that a list or a room hides below its edge, as a person does.
REACH = """((e) => { e?.scrollIntoView({ block: 'nearest' }); const r = e?.getBoundingClientRect(); if (!r) return '{}';
  const x = r.x + r.width / 2, y = r.y + r.height / 2, top = document.elementFromPoint(x, y);
  return JSON.stringify({ x: Math.round(x), y: Math.round(y), seen: Boolean(top), free: Boolean(top && (e.contains(top) || top.contains(e))) }); })(document.querySelectorAll('CONTROL')[%d])""".replace(
    "CONTROL", CONTROL
)
WHERE = """(() => { const d = [...document.querySelectorAll('[role=dialog],[role=alertdialog]')].filter(e => e.getClientRects().length).pop();
  const m = document.querySelector('[data-experience-mode]')?.getAttribute('data-experience-mode') ?? '?';
  const w = document.querySelector('.lm-surface:not([hidden])')?.dataset.workspaceId ?? 'Conversation';
  return [m, w, d ? (d.getAttribute('aria-label') || d.querySelector('h1,h2,h3,header')?.innerText || 'a dialog').trim().slice(0, 40) : ''].join(' / '); })()"""
#: In Expert the rooms wait in a list that folds, in groups that fold.
UNFOLD = """(() => { const folded = [...document.querySelectorAll('.lm-navigation details:not([open]) > summary')].find((s) => s.checkVisibility());
  folded?.click(); return Boolean(folded); })()"""
LOSE_THE_PICTURE = """(() => { const g = document.querySelector('canvas')?.getContext('webgl2');
  const e = g?.getExtension('WEBGL_lose_context'); e?.loseContext(); return e ? 'lost' : 'no picture to lose'; })()"""


def may_press(control: dict) -> bool:
    """Seen, free, with a name, and nothing that would end the way through."""
    return bool(
        control["seen"]
        and control["free"]
        and not control["off"]
        and control["name"]
        and control["tag"] not in ("input", "textarea", "select")
        and control["name"] not in VIEWS
        and not control["name"].lower().startswith(NOT_PRESSED)
    )


class Robot:
    def __init__(self, page: Page, out: Path) -> None:
        self.page, self.out, self.began = page, out, time.monotonic()
        self.found: dict[str, list[str]] = defaultdict(list)
        self.pressed: list[str] = []

    def say(self, *words: object) -> None:
        print(f"{time.monotonic() - self.began:6.1f} s ", *words, flush=True)

    def controls(self) -> list[dict]:
        return json.loads(self.page.js(CONTROLS) or "[]")

    def during(self, what: str, act: Callable[[], object], settle: float = 0.9) -> None:
        """Do *act*, let the page settle, and keep what went wrong under *what*."""
        page, broke, began = self.page, "", time.monotonic()
        page.problems.clear()
        page.js(
            "window.__use && (__use.still.length = 0, __use.errors.length = 0, __use.lost = 0)"
        )
        read = "JSON.stringify(window.__use ?? {errors: ['the recorder is gone']})"
        got: dict = {}
        try:
            act()
            page.listen(settle)
            got = json.loads(page.js(read, wait=90) or "{}")
        except TimeoutError:
            broke = f"the page stood still for {time.monotonic() - began:.0f} s"
        worst = max(got.get("still") or [0])
        wrong = [broke] if broke else []
        wrong += [f"stood still {worst} ms"] if worst >= 250 else []
        wrong += dict.fromkeys([*got.get("errors", []), *page.problems])
        wrong += ["the picture was lost"] if got.get("lost") else []
        if wrong:
            self.found[what] += wrong
            self.say(f"!! {what}:", " | ".join(w[:200] for w in wrong[:5]))

    def load(self, name: str) -> None:
        there = f"Boolean(document.querySelector({json.dumps(FIELD)}))"
        began = time.monotonic()

        def go() -> None:
            self.page.go()
            self.page.until(there, 40)

        self.during(f"load, {name}", go, settle=0)
        field = time.monotonic() - began
        self.during(f"the being arrives, {name}", lambda: self.page.listen(9), 0)
        self.say(f"load, {name}: the input field after {field:.1f} s")

    def sweep(self, name: str) -> None:
        width, height = json.loads(
            self.page.js("JSON.stringify([innerWidth, innerHeight])")
        )

        def go() -> None:
            for row in range(6):
                for column in range(12):
                    self.page.send(
                        "Input.dispatchMouseEvent",
                        type="mouseMoved",
                        x=round(width * (0.02 + 0.96 * column / 11)),
                        y=round(height * (0.03 + 0.94 * row / 5)),
                    )

        self.during(f"mouse everywhere, {name}", go)

    def layout(self, name: str) -> None:
        """Controls nobody can press: covered, outside, or too small to hit."""
        notes, nameless = self.found[f"layout, {name}"], 0
        for c in self.controls():
            if not c["name"]:
                nameless += 1
            elif c["off"]:
                continue
            elif not c["seen"]:
                notes.append(f"outside the window: {c['name']!r}")
            elif c["by"] == OPEN_MENU:
                continue  # it may lie over what it opened from
            elif not c["free"]:
                notes.append(f"covered by {c['by']!r}: {c['name']!r}")
            elif min(c["w"], c["h"]) < 24:
                notes.append(f"only {c['w']}x{c['h']} big: {c['name']!r}")
        if nameless:
            notes.append(f"{nameless} control(s) without a name")
        file = "".join(ch if ch.isalnum() else "_" for ch in f"layout {name}")
        self.page.picture(self.out / f"{file}.png")

    def menu(self, wanted: bool) -> bool:
        """The resting face keeps its other controls behind one button."""
        there = (
            f"document.querySelector({json.dumps(MENU)})?.getAttribute('aria-expanded')"
        )
        if self.page.js(there) != ("false" if wanted else "true"):
            return False
        return self.page.press(MENU, 0.4)

    def press(self, *names: str) -> bool:
        if names[0] in VIEWS:
            self.menu(True)
        for c in self.controls():
            if c["seen"] and not c["off"] and c["name"] in names:
                self.page.click(c["x"], c["y"])
                return True
        return False

    def crawl(self, name: str, most: int, seconds: float) -> None:
        """Every control once in each place it stands in. What stands beside an open
        room is one place for all rooms; each room is a place of its own."""
        done, beyond, folds, looks = set(), set(), 0, 0
        first, until = len(self.pressed), time.monotonic() + seconds
        while len(self.pressed) - first < most and time.monotonic() < until:
            where = self.page.js(WHERE) or "?"
            dialog = where.split(" / ")[-1].strip(" /")
            view, room = [*where.split(" / "), "", ""][:2]
            beside = f"{room == 'Conversation'} / {dialog}"
            named = [
                (key, c)
                for c in self.controls()
                for key in [(view, room if c.get("room") else beside, c["name"])]
                if key not in done and may_press(c | {"seen": True, "free": True})
            ]
            # What is in the room before the ways out of it, and closing it last.
            named.sort(
                key=lambda n: (n[1]["name"].startswith("Close"), not n[1].get("room"))
            )
            fresh = [(key, c) for key, c in named if may_press(c)]
            if not fresh and dialog and self._leave(where, name):
                continue
            if not fresh and folds < most and self.page.js(UNFOLD):
                folds += 1
                self.page.listen(0.3)
                continue
            for key, c in [] if fresh else named:
                c |= json.loads(self.page.js(REACH % c["i"]) or "{}")
                if may_press(c):
                    fresh = [(key, c)]
                    break
                beyond.add(key)
            if not fresh:
                # What waits in the menu is a control like any other. The menu lies
                # over a part of the room, so it comes last, and is closed again.
                if not dialog and looks < 2 and (self.menu(True) or self.menu(False)):
                    looks += 1
                    continue
                break
            looks = 0
            key, c = fresh[0]
            done.add(key)
            self.pressed.append(f"{where}: {c['name']}")
            self.during(
                f"press {c['name']!r} in {where}",
                lambda c=c: self.page.click(c["x"], c["y"]),
                settle=0.7,
            )
            if not self.page.js(
                f"Boolean(document.querySelector({json.dumps(FIELD)}))"
            ):
                self.found[f"broken after a press, {name}"].append(
                    f"the input field is gone after {c['name']!r} in {where}"
                )
                self.page.picture(self.out / f"gone-after-{len(self.pressed)}.png")
                self.load("after a loss")
        pressed = self.pressed[first:]
        rooms = {p.split(" / ")[1] for p in pressed if p.count(" / ") > 1}
        rooms -= {"Conversation"}
        self.say(f"{name}: {len(pressed)} controls pressed, in {len(rooms)} rooms")
        if beyond - done:
            out = sorted({key[2] for key in beyond - done})
            self.found[f"out of reach, {name}"].extend(out)

    def _leave(self, where: str, name: str) -> bool:
        """Out of a dialog, with Escape as a person would."""
        self.page.key("Escape", 27)
        self.page.listen(0.5)
        if self.page.js(WHERE) != where:
            return True
        self.found[f"dialogs, {name}"].append(f"Escape does not close: {where}")
        self.press("Close", "Keep working", "Dismiss", "Cancel", "✕")
        self.page.listen(0.5)
        return self.page.js(WHERE) != where

    def sign_in(self, gagos: Player) -> None:
        self.load("before signing in")
        self.press("Sign in to GAGOS")
        self.page.listen(1.2)

        def go() -> None:
            self.page.js(
                "document.querySelector('.bond-panel input[type=password]')?.focus()"
            )
            self.page.send("Input.insertText", text="any key, nobody checks it")
            self.press("Sign in")
            if not self.page.until("!document.querySelector('.bond-panel')"):
                self.found["sign-in"].append("the window is still open after 10 s")

        self.during("sign in", go, settle=4)
        if not gagos.signed_in:
            raise SystemExit(
                "the robot is not signed in; nothing after this would count"
            )
        self.layout("signed in, Guided")
        self.sweep("signed in, Guided")

    def view(self, name: str) -> None:
        self.press(name)
        self.page.listen(2)

    def rest(self) -> None:
        self.load("before the rest")
        samples: list[list[float]] = []

        def nothing() -> None:
            for _ in range(18):
                self.page.listen(10)
                samples.append(card())

        self.during("three minutes of rest", nothing)
        self.say("the graphics card: percent, watts, degrees", middle(samples))
        self.say(
            "pictures a second at rest:",
            self.page.js(
                "new Promise(r => { let n = 0; const t = performance.now(); (function f() { n++;"
                " performance.now() - t < 3000 ? requestAnimationFrame(f) : r(Math.round(n / 3)); })(); })"
            ),
        )

    def report(self) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "pressed.txt").write_text("\n".join(self.pressed), "utf-8")
        found = {what: wrong for what, wrong in self.found.items() if wrong}
        (self.out / "found.json").write_text(
            json.dumps(found, ensure_ascii=False, indent=1), "utf-8"
        )
        print(f"\n{len(self.pressed)} controls pressed. What was found:")
        for what, wrong in found.items():
            print(f"- {what}")
            for w in dict.fromkeys(wrong):
                times = f"  ({wrong.count(w)}x)" if wrong.count(w) > 1 else ""
                print(f"    {w[:230]}{times}")


def run(face: Path, out: Path, parts: tuple[str, ...]) -> None:
    with served(face), chrome((1536, 816)) as page, answering() as gagos:
        robot, asked = Robot(page, out), [gagos]
        try:
            robot.load("signed out")
            if "load" in parts:
                robot.load("signed out, again")
            if "out" in parts:
                robot.layout("signed out")
                robot.sweep("signed out")
                robot.crawl("signed out", 40, 120)
            if {"in", "crawl"} & set(parts):
                robot.sign_in(gagos)
            if "crawl" in parts:
                robot.crawl("signed in, Guided", 70, 200)
                robot.view(VIEWS[1])
                robot.layout("signed in, Expert")
                robot.sweep("signed in, Expert")
                robot.crawl("signed in, Expert", 300, 480)
                robot.load("after all of that")
            if "sizes" in parts:
                for width, height in SIZES:
                    page.size(width, height)
                    for name in VIEWS:
                        robot.view(name)
                        robot.layout(f"{width}x{height}, {name}")
                page.send("Emulation.clearDeviceMetricsOverride")
            if "gone" in parts:
                robot.during("GAGOS is away for 15 s", lambda: _away(page, gagos))
                with answering(signed_in=True) as back:
                    asked.append(back)
                    if not page.until(_CONNECTED, 60):
                        robot.found["GAGOS is back"].append("not noticed in 60 s")
                    robot.say("GAGOS is back, and the face knows it")
                    _late(robot, parts)
            else:
                _late(robot, parts)
        finally:
            robot.report()
            missing = sorted(set().union(*(player.missing for player in asked)))
            if missing:
                print("never recorded:", *missing, sep="\n    ")


_CONNECTED = """(() => { const words = (document.querySelector('.lm-connection')?.innerText ?? '').toLowerCase();
  return !/offline|last known|unavailable|reconnect/.test(words); })()"""


def _away(page: Page, gagos) -> None:
    gagos.leave()
    page.listen(15)
    page.problems[:] = [p for p in page.problems if "CONNECTION_REFUSED" not in p]


def _late(robot: Robot, parts: tuple[str, ...]) -> None:
    if "gl" in parts:
        robot.during(
            "the picture is lost",
            lambda: robot.say("graphics:", robot.page.js(LOSE_THE_PICTURE)),
            settle=12,
        )
        robot.page.picture(robot.out / "after-the-lost-picture.png")
    if "idle" in parts:
        robot.rest()
