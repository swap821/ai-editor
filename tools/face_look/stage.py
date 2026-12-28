"""What every look at the face needs: the built face on a small server, GAGOS's
recorded answers behind it, and a Chrome of its own that is told one thing at a time."""

from __future__ import annotations

import base64
import contextlib
import functools
import json
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tools import gagos_journeys as journeys
from tools.face_look.answers import FACE, FACE_PORT, Player

ANSWERS_PORT = 8010
ANSWERS = f"http://127.0.0.1:{ANSWERS_PORT}"
FIELD = '[aria-label="Talk to GAGOS"]'
MENU = ".lm-rest-menu__button"
#: A standstill the page notes down itself. 150 ms are nine pictures at 60 a second.
STILL_MS = 150

#: A real window beyond the screen's edge draws as the operator's does.
BEYOND_THE_EDGE = (
    "--window-position=-3000,0",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion",
    "--disable-extensions",
    "--mute-audio",
)

FORGET = "try { localStorage.clear(); sessionStorage.clear(); } catch {}"
RECORDER = """(() => { if (window.__use) return;
  const u = window.__use = { still: [], errors: [], lost: 0 };
  try { localStorage.setItem('gagos-onboarded', '1');
    localStorage.setItem('gagos-onboarding-hint-dismissed', '1'); } catch {}
  let last = performance.now();
  (function tick(now) { const gap = now - last; if (gap > %d) u.still.push(Math.round(gap));
    last = now; requestAnimationFrame(tick); })(last);
  addEventListener('error', e => u.errors.push('error: ' + (e.message || e.target?.src || e.type)), true);
  addEventListener('unhandledrejection', e => u.errors.push('rejected: ' + (e.reason?.message || e.reason)));
  document.addEventListener('webglcontextlost', () => { u.lost += 1; }, true); })()""" % (
    STILL_MS
)


class _Files(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
    }

    def log_message(self, *args: object) -> None:
        pass

    def handle(self) -> None:
        with contextlib.suppress(ConnectionError):  # Chrome closed first
            super().handle()


@contextlib.contextmanager
def served(face: Path) -> Iterator[None]:
    """*face*, a finished build, on ``FACE``."""
    if not (face / "index.html").is_file():
        raise SystemExit(f"no built face in {face}")
    files = functools.partial(_Files, directory=str(face))
    server = ThreadingHTTPServer(("127.0.0.1", FACE_PORT), files)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()


@contextlib.contextmanager
def answering(name: str = "plain", *, signed_in: bool = False) -> Iterator[Player]:
    player = Player(ANSWERS_PORT, name, signed_in=signed_in)
    try:
        yield player
    finally:
        if not player.gone.is_set():
            player.leave()


class Page:
    """One tab. What the page complains about meanwhile is kept in ``problems``."""

    def __init__(self, window: tuple[int, int] | None = None) -> None:
        """Unseen, or with *window* a real one beyond the screen's edge."""
        from websockets.sync.client import connect

        self.profile = Path(tempfile.mkdtemp(prefix="face-look-"))
        blank = f"{FACE}/nothing-yet"
        argv = journeys.launch_argv(blank, self.profile, headless=window is None)
        if window:
            argv[-1:-1] = [*BEYOND_THE_EDGE, "--window-size={},{}".format(*window)]
        self.process = subprocess.Popen(
            argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        port, socket = journeys.devtools_port(self.profile), ""
        for _ in range(40):
            with contextlib.suppress(journeys.JourneyRefused):
                socket = journeys.page_socket(port, blank)
                break
            time.sleep(0.25)
        if not socket:
            raise SystemExit("Chrome opened no page")
        self.wire = connect(socket, max_size=None)
        self.counter, self.problems = 0, list[str]()
        for domain in ("Page", "Runtime", "Log", "Network", "Performance", "Inspector"):
            self.send(f"{domain}.enable")
        self.before = ""

    # ---- the wire

    def _heard(self, message: dict[str, Any]) -> None:
        kind, p = message.get("method"), message.get("params", {})
        if kind == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            what = d.get("exception", {}).get("description") or d.get("text", "")
            self.problems.append(f"exception: {what[:240]}")
        elif kind == "Runtime.consoleAPICalled" and p["type"] in ("error", "assert"):
            said = (
                str(a.get("value") or a.get("description") or "") for a in p["args"]
            )
            self.problems.append(f"console: {' '.join(said)[:240]}")
        elif kind == "Network.responseReceived":
            status, url = p["response"]["status"], p["response"]["url"]
            if status >= 400 and status not in (401, 428):
                where = url.replace(ANSWERS, "")[:120]
                self.problems.append(f"answer {status}: {where}")
        elif kind == "Log.entryAdded" and p["entry"]["level"] == "error":
            if "status of" not in p["entry"]["text"]:  # said above as an answer
                self.problems.append(f"log: {p['entry']['text'][:240]}")
        elif kind == "Page.javascriptDialogOpening":
            # The whole page stands still until somebody answers: a careful no.
            self.counter += 1
            no = {"method": "Page.handleJavaScriptDialog", "params": {"accept": False}}
            self.wire.send(json.dumps({"id": self.counter, **no}))
            self.problems.append(f"the browser's own window: {p['message'][:120]}")
        elif kind == "Inspector.targetCrashed":
            self.problems.append("THE PAGE CRASHED")

    def send(self, method: str, wait: float = 40, **params: Any) -> dict[str, Any]:
        self.counter += 1
        mine = self.counter
        self.wire.send(json.dumps({"id": mine, "method": method, "params": params}))
        until = time.monotonic() + wait
        while True:
            left = max(0.1, until - time.monotonic())
            message = json.loads(self.wire.recv(timeout=left))
            if message.get("id") == mine:
                return message.get("result", {"error": message.get("error")})
            self._heard(message)

    def listen(self, seconds: float) -> None:
        """Let the page live, and hear what it complains about."""
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > 0:
            try:
                self._heard(json.loads(self.wire.recv(timeout=max(0.01, left))))
            except TimeoutError:
                return

    def js(self, expression: str, wait: float = 40) -> Any:
        got = self.send(
            "Runtime.evaluate",
            wait=wait,
            expression=expression,
            returnByValue=True,
            awaitPromise=True,
        )
        return got.get("result", {}).get("value")

    # ---- what a person does

    def size(self, width: int, height: int, scale: float = 1) -> None:
        self.send(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=scale,
            mobile=width < 500,
        )

    def go(self, before: str = "", *, fresh: bool = False) -> None:
        """Load the face; *before* runs ahead of everything of its own, and *fresh*
        forgets what an earlier visit left behind."""
        if self.before:
            self.send(
                "Page.removeScriptToEvaluateOnNewDocument", identifier=self.before
            )
        source = f"{FORGET if fresh else ''}\n;{RECORDER}\n;{before}"
        self.before = self.send("Page.addScriptToEvaluateOnNewDocument", source=source)[
            "identifier"
        ]
        self.send("Page.navigate", url=FACE)

    def until(self, expression: str, seconds: float = 10) -> bool:
        for _ in range(int(seconds / 0.25)):
            if self.js(expression):
                return True
            self.listen(0.25)
        return False

    def click(self, x: float, y: float) -> None:
        self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for kind in ("mousePressed", "mouseReleased"):
            self.send(
                "Input.dispatchMouseEvent",
                type=kind,
                x=x,
                y=y,
                button="left",
                clickCount=1,
            )

    def press(self, selector: str, wait: float = 0.5) -> bool:
        """The first element of *selector*, pressed where it is."""
        there = self.js(
            f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
            " e?.click(); return Boolean(e); })()"
        )
        self.listen(wait)
        return bool(there)

    def key(self, name: str, code: int) -> None:
        for kind in ("keyDown", "keyUp"):
            self.send(
                "Input.dispatchKeyEvent",
                type=kind,
                key=name,
                code=name,
                windowsVirtualKeyCode=code,
            )

    def write(self, text: str, *, and_send: bool = False) -> None:
        self.js(f"document.querySelector({json.dumps(FIELD)})?.focus();1")
        self.send("Input.insertText", text=text)
        self.listen(0.3)
        if and_send:
            self.key("Enter", 13)

    def picture(self, file: Path, clip: dict[str, float] | None = None) -> str:
        got = self.send(
            "Page.captureScreenshot", format="png", **({"clip": clip} if clip else {})
        )
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(base64.b64decode(got["data"]))
        return got["data"]

    def close(self) -> None:
        with contextlib.suppress(Exception):  # it may already be gone
            self.send("Browser.close", wait=5)
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        shutil.rmtree(self.profile, ignore_errors=True)


@contextlib.contextmanager
def chrome(window: tuple[int, int] | None = None) -> Iterator[Page]:
    page = Page(window)
    try:
        yield page
    finally:
        page.close()
