"""The rarer states of the resting face, each loaded fresh and measured at some window
sizes: what lies over a control, what leaves the window, and a picture to look at.

On 2026-12-28 it found ten faults in a bottom line whose tests were all green: the
waiting permission pushed the stop out of a small window, a note broke letter by
letter, offers lay over the open menu. Look here before calling a face finished.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from tools.face_look.answers import Player
from tools.face_look.stage import MENU, Page, answering, chrome, served

SIZES = ((1536, 730), (1024, 600), (768, 560))
A_WISH = "Please add a dark mode to the settings page"
ACCOUNT = ".gagos-status > .gagos-pill--bond"
DETAILS = ".lm-stop > button[aria-controls]"

MEASURE = r"""(() => {
  const names = {room:'.lm-surface:not([hidden])', doors:'.lm-doors', stop:'.lm-stop__engage', stopDetailsButton:'.lm-stop > .lm-stop__details, .lm-stop > button[aria-controls]', field:'.gagos-bar', route:'.gagos-draft-route', jobs:'.gagos-jobs',
    more:'.lm-rest-menu__button', words:'.gagos-chat__context', signin:'.gagos-status > .gagos-pill--bond', work:'.lm-expert-mobile-surfaces > summary', mode:'.gagos-experience-mode',
    menu:'.lm-rest-menu__panel', line:'.lm-connection', approval:'.approval-panel', stopDetail:'.lm-stop__detail', account:'.gagos-account-panel', signInPanel:'.bond-panel', toast:'.gagos-verify-toast', noGraphics:'.lm-renderer-fallback-notice'};
  const shown = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return e.checkVisibility() && r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && Number(s.opacity) > .05 && !s.clipPath.startsWith('inset(50') ? r : null; };
  const seen = {}, bad = [], covered = [], behind = '.lm-rest-menu__panel', inMenu = new Set();
  for (const [n, s] of Object.entries(names)) { const e = document.querySelector(s), r = e && shown(e); if (r) seen[n] = [r.left, r.top, r.right, r.bottom].map(Math.round); if (r && e.parentElement.closest(behind)) inMenu.add(n); }
  const keys = Object.keys(seen);
  for (const n of keys) { const r = seen[n]; if (r[0] < 0 || r[1] < 0 || r[2] > innerWidth || r[3] > innerHeight) bad.push(n + ' leaves the window ' + r); }
  for (let i = 0; i < keys.length; i++) for (let j = i + 1; j < keys.length; j++) { const a = seen[keys[i]], b = seen[keys[j]]; if (inMenu.has(keys[i]) || inMenu.has(keys[j])) continue; if (a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]) bad.push(keys[i] + ' x ' + keys[j]); }
  for (const e of document.querySelectorAll('button, a[href], input, textarea, select, summary')) {
    if (e.closest('[inert]') || !shown(e)) continue;
    let clip = e.parentElement, out = false; const r = e.getBoundingClientRect();
    while (clip && clip !== document.body) { const s = getComputedStyle(clip); if (s.clipPath.startsWith('inset(50')) out = true; if (/auto|scroll|hidden|clip/.test(s.overflowY + s.overflowX)) { const c = clip.getBoundingClientRect(); if (r.bottom <= c.top + 2 || r.top >= c.bottom - 2 || r.right <= c.left + 2 || r.left >= c.right - 2) out = true; } clip = clip.parentElement; }
    if (out) continue;
    const name = (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.className || e.tagName).trim().replace(/\s+/g, ' ').slice(0, 46), over = new Set();
    for (const [x, y] of [[r.left + r.width / 2, r.top + r.height / 2], [r.left + 5, r.top + 5], [r.right - 5, r.top + 5], [r.left + 5, r.bottom - 5], [r.right - 5, r.bottom - 5]]) {
      if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) { over.add('outside the window'); continue; }
      const top = document.elementFromPoint(x, y), middle = x === r.left + r.width / 2;
      if (top?.tagName === 'CANVAS' && !middle) continue; // the sky beside a round corner
      const panel = top && Object.entries({menu: behind, stopDetail: '.lm-stop__detail', account: '.gagos-account-panel', signInPanel: '.bond-panel'}).find(([, s]) => top.closest(s));
      if (top && !(e.contains(top) || top.contains(e))) over.add(panel ? panel[0] : (top.className?.baseVal ?? top.className ?? top.tagName).toString().slice(0, 40) || top.tagName);
    }
    if (over.size) covered.push(name + ' < ' + [...over].join(' | '));
  }
  return JSON.stringify({seen, bad, covered});
})()"""

#: In Expert every room waits behind the button Workspaces, in groups that fold.
OPEN = """(async (title) => {
  const find = () => [...document.querySelectorAll('.lm-navigation button')].find((b) => b.innerText.trim() === title && b.checkVisibility());
  for (let i = 0; !find() && i < 9; i++) {
    document.querySelector('.lm-navigation details:not([open]) > summary')?.click();
    await new Promise((r) => setTimeout(r, 200));
  }
  const room = find(); room?.click(); return Boolean(room); })(%s)"""

#: What the face says about its connection; nothing while all is well.
NOTICE = """(() => { const line = document.querySelector('.lm-connection:not(.lm-connection--ready)');
  return line ? (line.querySelector('strong, summary, span')?.innerText || line.innerText).trim().split('\\n')[0] : ''; })()"""
SIGNED_OUT = "Not signed in"

#: A voice that needs no loudspeaker and never finishes its sentence.
SPEAKS = """try { localStorage.setItem('gagos-voice-muted', '0'); } catch {}
window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: { getVoices: () => [{ localService: true, lang: 'en-IN', name: 'test' }], cancel() {}, speak(u) { setTimeout(() => u.onstart?.({}), 60); }, addEventListener() {}, removeEventListener() {} } });"""


def _menu(page: Page) -> None:
    page.press(MENU)


def _view(page: Page, choice: str) -> None:
    page.press(MENU, 0.2)
    page.press(f'[data-experience-choice="{choice}"]', 0.9)
    page.press(MENU, 0.2)


def _expert(page: Page) -> None:
    _view(page, "expert")


def _write(page: Page) -> None:
    page.write(A_WISH)
    page.listen(1.6)


def _ask(page: Page) -> None:
    page.write("What is on today?", and_send=True)
    page.listen(1.6)


def _account(page: Page) -> None:
    if not page.press(ACCOUNT, 1):
        _menu(page)
        page.press(".lm-rest-menu .gagos-pill--bond", 1)


def _details(page: Page) -> None:
    if not page.press(DETAILS, 0.8):
        _menu(page)
        page.press(".lm-stop__details", 0.8)


def _room(title: str) -> Callable[[Page], None]:
    """A room as a person in Expert opens it. A button nobody can see is no way in."""

    def step(page: Page) -> None:
        if not page.js(OPEN % json.dumps(title)):
            raise SystemExit(f"nobody can find the room {title!r}")
        page.listen(1.4)

    return step


def _door(name: str) -> Callable[[Page], None]:
    """A room as a person opens it at the right of the resting page."""

    def step(page: Page) -> None:
        found = "[...document.querySelectorAll('.lm-door')].find((d) => d.checkVisibility() && d.innerText.startsWith(%s))"
        if not page.js(f"Boolean({found % json.dumps(name)})"):
            raise SystemExit(f"nobody can find the door to {name!r}")
        page.js(f"{found % json.dumps(name)}.click();1")
        page.listen(1.4)

    return step


def _work(page: Page) -> None:
    """Work is open, and the person is in Guided. This room has no door there: on a
    fresh page the only way in is through Expert, and back."""
    _expert(page)
    _room("Missions")(page)
    _view(page, "beginner")
    page.listen(0.6)


def _hide_words(page: Page) -> None:
    page.press(".gagos-transcript-toggle", 1)


def _asked(page: Page) -> None:
    """A permission waits. Only a development build can be asked for one
    (``window.__injectApproval``)."""
    if not page.js("typeof window.__injectApproval === 'function'"):
        raise SystemExit("a waiting permission needs a development build of the face")
    page.js("window.__injectApproval();1")
    page.listen(1.6)


def _decision(page: Page) -> None:
    """A permission waits, and the person is back at the conversation."""
    _asked(page)
    page.js(
        "[...document.querySelectorAll('.lm-navigation button, .lm-surface__header button')]"
        ".find(b => /Conversation/.test(b.innerText + b.ariaLabel))?.click();1"
    )
    page.listen(1.4)


def _only_the_being(page: Page) -> None:
    _menu(page)
    page.press(".gagos-focus-toggle", 1.4)


@dataclass(frozen=True)
class State:
    steps: tuple[Callable[[Page], None], ...] = ()
    answers: str = "plain"
    signed_in: bool = True
    before: str = ""
    away: bool = False
    room: bool = False
    #: What the person opened over the rest; that is its place.
    panel: str = "menu"


def _both(name: str, *steps: Callable[[Page], None], **more) -> dict[str, State]:
    """The state in Guided and, as ``<name>-expert``, in Expert."""
    return {
        name: State(steps, **more),
        f"{name}-expert": State((_expert, *steps), **more),
    }


STATES: dict[str, State] = {
    **_both("rest"),
    **_both("typed", _write),
    **_both("menu", _menu),
    **_both("only", _only_the_being),
    **_both("account", _account),
    **_both("decision", _decision),
    **_both("signed-out", signed_in=False),
    **_both("stopped", answers="stopped"),
    **_both("stopped-details", _details, answers="stopped"),
    "details": State((_details,)),
    "answered": State((_ask,)),
    "speaking": State((_ask,), before=SPEAKS),
    "jobs": State(answers="jobs"),
    "jobs-typed": State((_write,), answers="jobs"),
    "typed-menu": State((_write, _menu)),
    "menu-decision": State((_decision, _menu)),
    "stopped-decision": State((_decision,), answers="stopped"),
    "lost": State(away=True),
    "lost-out": State(signed_in=False, away=True),
    "lost-decision": State((_decision,), away=True),
    # The doors at the right, and the room Jobs behind the first of them.
    **_both("door-jobs", answers="asks"),
    "door-jobs-only": State((_only_the_being,), answers="asks"),
    "work-jobs": State((_door("Jobs"),), answers="asks", room=True),
    "work-idle": State((_door("Jobs"),), room=True),
    "work-idle-out": State((_door("Jobs"),), signed_in=False, room=True),
    "work-jobs-answered": State((_ask, _door("Jobs")), answers="asks", room=True),
    "work-files": State((_door("Files"),), room=True),
    # Work beside the conversation, and in the narrowest of the sizes in its place.
    "work": State((_work,), room=True),
    "work-expert": State((_expert, _room("Missions")), room=True),
    "work-wide": State((_expert, _room("Project files")), room=True),
    "work-rooms": State(
        (_expert, _room("Project files"), _room("Missions")), room=True
    ),
    "work-answered": State((_ask, _work), room=True),
    "work-hidden": State((_ask, _hide_words, _work), room=True),
    "work-only": State((_work, _only_the_being), room=True),
    "work-typed": State((_work, _write), room=True),
    "work-menu": State((_work, _menu), room=True),
    "work-decision": State((_work, _asked), room=True),
    "work-stopped": State((_work,), answers="stopped", room=True),
    "work-stopped-details": State(
        (_work, _details), answers="stopped", room=True, panel="stopDetail"
    ),
    "work-account": State((_work, _account), room=True, panel="account"),
    "work-out": State((_work,), signed_in=False, room=True),
    "work-signing-in": State(
        (_work, _account), signed_in=False, room=True, panel="signInPanel"
    ),
    "work-lost": State((_work,), away=True, room=True),
}


def show(page: Page, state: State, gagos: Player) -> None:
    """Bring the face into *state*, as a person would get there."""
    page.go(state.before, fresh=True)
    page.until("document.querySelector('.lm-app')?.dataset.intakeAnchored === 'true'")
    page.listen(1.5)
    for step in state.steps:
        step(page)
    if state.away:
        said = json.dumps(page.js(NOTICE))
        gagos.leave()
        page.until(f"{NOTICE} !== {said}", 20)


def run(
    face: Path,
    out: Path,
    names: Iterable[str] = (),
    sizes: Iterable[tuple[int, int]] = SIZES,
) -> int:
    """Print what is wrong in each state and keep its pictures; the number of faults."""
    faults, sizes = 0, tuple(sizes)
    with served(face), chrome() as page:
        for name in names or STATES:
            state = STATES[name]
            page.size(*sizes[0])
            with answering(state.answers, signed_in=state.signed_in) as gagos:
                show(page, state, gagos)
                for width, height in sizes:
                    page.size(width, height, 1.25 if width > 1500 else 1)
                    page.listen(1.1)
                    wrong = _wrong(page, state)
                    faults += len(wrong)
                    print(
                        f"{name} {width}x{height}:", *(wrong or ["fine"]), sep="\n    "
                    )
                    page.picture(out / f"{name}-{width}.png")
    return faults


def _wrong(page: Page, state: State) -> list[str]:
    got = json.loads(page.js(MEASURE))
    wrong = [b for b in got["bad"] if not b.endswith(f" x {state.panel}")]
    wrong += [c for c in got["covered"] if not c.endswith(f" < {state.panel}")]
    if state.panel == "stopDetail" and "room x stopDetail" in got["bad"]:
        wrong.append("the stop details lie over the work")
    if state.room != ("room" in got["seen"]):
        wrong.append("no room is open" if state.room else "a room is open")
    said = page.js(NOTICE)
    if state.away:
        right = said not in ("", SIGNED_OUT)
    else:
        right = said == ("" if state.signed_in else SIGNED_OUT)
    if not right:
        there = "gone" if state.away else "there"
        wrong.append(f"GAGOS is {there}, and the face says {said!r}")
    return wrong
