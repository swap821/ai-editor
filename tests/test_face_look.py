"""The look at the face can be trusted (2026-12-28).

It plays recorded answers, so it is only worth something while GAGOS really answers
like that. And a check that finds nothing must be able to find something.
"""

from __future__ import annotations

import json
import math
import re
import socket
import urllib.error
import urllib.request
from typing import Any

import pytest

from tools.face_look import reaction, robot, stage, states
from tools.face_look.answers import (
    A_JOB,
    ALL_KINDS,
    LOGIN,
    SESSION,
    SIGNED_OUT,
    STOP,
    Player,
    book,
    learned,
)

RECORDED = book()
#: Not asked of the backend: they need a key, a browser's proof, a model or a file.
BY_HAND = {
    f"out POST {LOGIN}",
    "out POST /api/v1/intent/preview",
    "in POST /api/v1/chat",
    "in POST /api/v1/chat/warm",
    "in POST /api/v1/files/read",
}


def _client(who: str):
    from fastapi.testclient import TestClient

    from aios.api.main import app

    client = TestClient(app, client=("127.0.0.1", 50000))
    if who != "in":
        client.cookies.clear()
        client.post(SESSION)  # as the face does before anybody signed in
    return client


def _shape(value: Any) -> Any:
    """The names and kinds of an answer, without what changes from day to day."""
    if isinstance(value, dict):
        return {name: _shape(inner) for name, inner in value.items()}
    if isinstance(value, list):
        return "a list"
    if isinstance(value, int | float) and not isinstance(value, bool):
        return "a number"  # an average is 0 until there is something to count
    return "nothing" if value is None else type(value).__name__


def _differs(told: Any, really: Any, where: str = "") -> list[str]:
    if isinstance(told, dict) and isinstance(really, dict):
        if not told:  # counted by name, and nothing had been counted yet
            return []
        found = [f"{where}.{name} is only in one" for name in told.keys() ^ really]
        for name in told.keys() & really:
            found += _differs(told[name], really[name], f"{where}.{name}")
        return found
    if told == really or "nothing" in (told, really):
        return []
    return [f"{where}: {told} here, {really} there"]


@pytest.fixture
def events(tmp_path):
    """The journal of what happens; the suite runs without one."""
    from aios.api.main import app, get_cortex_bus
    from aios.runtime.cortex_bus import CortexBus

    bus = CortexBus(tmp_path / "events.db")
    app.dependency_overrides[get_cortex_bus] = lambda: bus
    yield
    app.dependency_overrides.pop(get_cortex_bus)


@pytest.mark.parametrize("key", [k for k in RECORDED if k not in BY_HAND])
def test_gagos_still_answers_like_that(key: str, events) -> None:
    who, method, path = key.split(" ", 2)
    really = _client(who).request(method, path)
    assert really.status_code == RECORDED[key]["status"]
    told = RECORDED[key]["json"]
    assert _differs(_shape(told), _shape(really.json())) == []


def test_signed_out_gagos_refuses_as_the_player_does() -> None:
    really = _client("out").get("/api/gagos/jobs")
    assert really.status_code == SIGNED_OUT["status"]
    assert really.headers["X-AIOS-Rejection-Code"] == SIGNED_OUT["code"]
    assert really.json() == SIGNED_OUT["json"]


def test_the_examples_say_what_gagos_says() -> None:
    """Found by a reviewer: a picture for the operator held a sentence GAGOS never says."""
    from datetime import date

    from aios.application.observability.thirty_days import BEGIN
    from aios.operations import operator_jobs

    done = {"status": "ready", "pr_url": "https://github.com/owner/repo/pull/7"}
    says = {
        **operator_jobs._SAYS,
        "waiting": operator_jobs.begins(BEGIN, date(2026, 12, 28)),
        "ready": operator_jobs._of_its_change(done).text,
    }
    for job in ALL_KINDS["jobs"] + [A_JOB]:
        assert job["text"] == says[job["station"]]


def test_a_difference_is_noticed() -> None:
    told = _shape({"jobs": [], "since": None, "ok": True})
    assert _differs(told, _shape({"jobs": [1], "since": "today", "ok": False})) == []
    assert _differs(told, _shape({"jobs": {}, "since": None, "ok": True}))
    assert _differs(told, _shape({"jobs": [], "ok": True}))


def test_a_gagos_that_has_worked_answers_alike(tmp_path) -> None:
    """Its results are counted by name, and the recording is of an empty one. On
    Linux other tests had left finished jobs behind, and this looked like a change."""
    from aios.api.main import app, get_development_tracker
    from aios.memory.development import DevelopmentTracker

    worked = DevelopmentTracker(tmp_path / "development.db")
    worked.record("a job that went well", "verified_success", tool_calls=1)
    worked.record("a job that waits", "paused", tool_calls=2)
    app.dependency_overrides[get_development_tracker] = lambda: worked
    try:
        really = _client("in").get("/api/v1/development/metrics").json()
    finally:
        app.dependency_overrides.pop(get_development_tracker)
    assert really["outcomes"] == {"verified_success": 1, "paused": 1}
    told = RECORDED["in GET /api/v1/development/metrics"]["json"]
    assert _differs(_shape(told), _shape(really)) == []
    assert _differs(_shape(really), _shape(told))  # recorded names must stay


def test_what_it_has_learned_looks_like_what_gagos_has_learned(tmp_path) -> None:
    """An empty GAGOS hid for months what the operator saw around its head: one line
    or red cube for everything it had learned."""
    from aios.application.memory.institutional_skills import (
        InstitutionalSkillAdapter,
        SkillTrailIndex,
    )
    from aios.domain.learning.repository import SkillRepository

    db = tmp_path / "learned.db"
    library = InstitutionalSkillAdapter(SkillRepository(db), SkillTrailIndex(db))
    for success in (True, False):
        library.record_attempt(
            "a job", ["read_file"], success=success, principal="operator:of-the-test"
        )
    really = library.trail_map()
    told = RECORDED["in GET /api/v1/development/trails"]["json"]
    assert told["trails"] == learned() and len(learned()) == 90
    assert _differs(_shape(told["trails"][0]), _shape(really["trails"][0])) == []
    assert _differs(_shape(told), _shape(really)) == []
    assert told["summary"]["verified"] + told["summary"]["candidate"] == 90


def test_nobody_real_is_in_the_answers() -> None:
    """The repository is public. The first recording held three session tokens."""
    text = json.dumps(RECORDED)
    assert not re.search(r"operator:[0-9a-f]{8}", text)
    assert not re.search(r"[A-Za-z]:\\\\|/Users/|/home/|@", text)
    # A signature of nothing but zeros is what an empty record really has.
    long = {word for word in re.findall(r"[\w-]{32,}", text) if set(word) != {"0"}}
    assert long == set()


# ---------------------------------------------------------------- the player


@pytest.fixture
def gagos():
    player = Player(0)
    yield player
    if not player.gone.is_set():
        player.leave()


def _ask(gagos: Player, method: str, path: str) -> tuple[int, Any]:
    url = f"http://127.0.0.1:{gagos.server_address[1]}{path}"
    request = urllib.request.Request(url, method=method, data=b"{}")
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as refused:
        return refused.code, json.loads(refused.read())


def test_signing_in_and_out_changes_the_answers(gagos: Player) -> None:
    assert _ask(gagos, "GET", "/api/gagos/jobs") == (401, SIGNED_OUT["json"])
    assert _ask(gagos, "POST", LOGIN)[0] == 200
    assert _ask(gagos, "GET", "/api/gagos/jobs") == (
        200,
        {"jobs": [], "questions": []},
    )
    assert _ask(gagos, "GET", STOP)[1]["engaged"] is False
    _ask(gagos, "DELETE", SESSION)
    assert _ask(gagos, "GET", "/api/gagos/jobs")[0] == 401


def test_the_face_may_ask_here_what_it_may_ask_gagos(gagos: Player) -> None:
    """Neither more, or a look would miss what GAGOS refuses, nor anything a request
    says about itself (CodeQL, #1011)."""
    from aios.api import http_middleware as real

    request = urllib.request.Request(
        f"http://127.0.0.1:{gagos.server_address[1]}/health",
        method="OPTIONS",
        headers={
            "Origin": "http://somewhere.else",
            "Access-Control-Request-Headers": "x-anything",
        },
    )
    with urllib.request.urlopen(request, timeout=5) as answer:
        said = answer.headers
    assert said["Access-Control-Allow-Origin"] == stage.FACE
    assert said["Access-Control-Allow-Headers"].split(", ") == real._CORS_HEADERS
    assert said["Access-Control-Allow-Methods"].split(", ") == real._CORS_METHODS


def test_a_question_nobody_recorded_is_remembered(gagos: Player) -> None:
    gagos.signed_in = True
    assert _ask(gagos, "GET", "/api/v1/something-new?a=1")[0] == 404
    assert gagos.missing == {"in GET /api/v1/something-new?a=1"}


def test_a_gagos_that_left_is_really_gone(gagos: Player) -> None:
    """The open stream ends and nobody listens; on 2026-12-28 four states were
    measured with a GAGOS that had already left, and nobody noticed."""
    gagos.signed_in = True
    port = gagos.server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=5) as stream:
        stream.sendall(b"GET /api/v1/mirror/stream HTTP/1.1\r\nHost: x\r\n\r\n")
        heard = b""
        while b"\n\n" not in heard.partition(b"\r\n\r\n")[2]:
            heard += stream.recv(4096)
        assert b"event: sync_complete" in heard
        gagos.leave()
        rest = b"."
        while rest:
            rest = stream.recv(4096)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2).close()


# ---------------------------------------------------------------- what is wrong


class _Page:
    """Answers the two questions a state asks."""

    def __init__(
        self,
        said: str = "",
        bad: tuple[str, ...] = (),
        seen: tuple[str, ...] = (),
        covered: tuple[str, ...] = (),
    ) -> None:
        self.said, self.bad, self.covered = said, list(bad), list(covered)
        self.seen = dict.fromkeys(seen, [0, 0, 9, 9])

    def js(self, expression: str) -> Any:
        if expression == states.NOTICE:
            return self.said
        return json.dumps({"seen": self.seen, "bad": self.bad, "covered": self.covered})


@pytest.mark.parametrize(
    ("state", "said", "fine"),
    [
        (states.State(), "", True),
        (states.State(), "Showing the last known picture", False),
        (states.State(signed_in=False), "Not signed in", True),
        (states.State(signed_in=False), "", False),
        (states.State(away=True), "GAGOS is offline", True),
        (states.State(away=True), "", False),
        (states.State(signed_in=False, away=True), "Not signed in", False),
    ],
)
def test_the_face_must_say_the_truth_about_its_connection(state, said, fine) -> None:
    assert (states._wrong(_Page(said), state) == []) is fine


def test_the_open_menu_may_lie_over_what_it_opened_from() -> None:
    page = _Page(
        bad=("field x menu", "field x line"),
        covered=("Pin < menu", "Close < menu | gagos-bar"),
    )
    wrong = ["field x line", "Close < menu | gagos-bar"]
    assert states._wrong(page, states.State()) == wrong


def test_the_stop_details_may_lie_over_the_words_but_never_over_the_work() -> None:
    state = states.STATES["work-stopped-details"]
    page = _Page(
        bad=("words x stopDetail", "field x menu"),
        seen=("room",),
        covered=("Send < stopDetail", "Pin < menu"),
    )
    assert states._wrong(page, state) == ["field x menu", "Pin < menu"]
    page = _Page(bad=("room x stopDetail",), seen=("room",))
    assert states._wrong(page, state) == ["the stop details lie over the work"]


def test_a_room_that_did_not_open_is_not_fine() -> None:
    """On 2026-12-28 six pictures of open work showed no work, and it said "fine"."""
    work = states.State(room=True)
    assert states._wrong(_Page(), work) == ["no room is open"]
    assert states._wrong(_Page(seen=("room",)), work) == []
    assert states._wrong(_Page(seen=("room",)), states.State()) == ["a room is open"]
    assert all(s.room is n.startswith("work") for n, s in states.STATES.items())


@pytest.mark.parametrize("name", states.STATES)
def test_every_state_has_its_answers(name: str) -> None:
    told = book(states.STATES[name].answers)
    assert told[f"in GET {STOP}"]["json"]["engaged"] is ("stopped" in name)
    assert bool(told["in GET /api/gagos/jobs"]["json"]["jobs"]) is ("jobs" in name)


def _control(name: str, **more: Any) -> dict[str, Any]:
    plain = {"tag": "button", "seen": True, "free": True, "off": False}
    return {**plain, "name": name, **more}


@pytest.mark.parametrize(
    ("control", "pressed"),
    [
        (_control("Send"), True),
        (_control("Emergency stop"), False),
        (_control("Guided"), False),
        (_control(""), False),
        (_control("Send", off=True), False),
        (_control("Send", free=False), False),
        (_control("Send", seen=False), False),
        (_control("Talk to GAGOS", tag="textarea"), False),
    ],
)
def test_the_robot_presses_only_what_a_person_would(control, pressed) -> None:
    assert robot.may_press(control) is pressed


class _Tab(robot.Page):
    """A page with some controls; what is clicked is kept."""

    def __init__(self, *names: str) -> None:
        self.names, self.clicked, self.problems = names, list[str](), list[str]()

    def js(self, expression: str, wait: float = 40) -> Any:
        if expression == robot.CONTROLS:
            return json.dumps([_control(n, x=i, y=0) for i, n in enumerate(self.names)])
        return "{}" if "__use" in expression else None

    def click(self, x: float, y: float) -> None:
        self.clicked.append(self.names[int(x)])

    def go(self, before: str = "", *, fresh: bool = False) -> None: ...

    def listen(self, seconds: float) -> None: ...

    def send(self, method: str, wait: float = 40, **params: Any) -> dict[str, Any]:
        return {}

    def until(self, expression: str, seconds: float = 10) -> bool:
        return True


def test_what_the_open_menu_lies_over_is_no_finding(tmp_path) -> None:
    """The robot opens the menu to look at what is in it. At 1024 x 700 it then called
    the microphone covered (2026-12-28)."""
    tester = robot.Robot(_Tab(), tmp_path)
    tester.controls = lambda: [
        _control("Hold to speak", free=False, by=robot.OPEN_MENU, w=44, h=44),
        _control("Send", free=False, by="gagos-input", w=44, h=44),
    ]
    tester.page.picture = lambda file, clip=None: ""
    tester.layout("1024x700")
    assert tester.found["layout, 1024x700"] == ["covered by 'gagos-input': 'Send'"]


def test_the_robot_presses_the_control_it_means(tmp_path) -> None:
    """On 2026-12-28 "Sign in" was found in "Sign in to GAGOS", which closed the window
    again: 141 controls pressed, no error, and nobody had been signed in."""
    tab = _Tab("Sign in to GAGOS", "Sign in")
    assert robot.Robot(tab, tmp_path).press("Sign in")
    assert tab.clicked == ["Sign in"]


class _Rooms(_Tab):
    """A face whose rooms wait in a list that folds after each choice. The last of
    them stands further down than the list is long."""

    rooms = ("Files", "Skills", "Terminal")

    def __init__(self, lost: str = "") -> None:
        """*lost* is a room that no scrolling brings into sight."""
        super().__init__()
        self.room, self.open, self.scrolled, self.lost = "", False, False, lost

    def js(self, expression: str, wait: float = 40) -> Any:
        if expression == robot.WHERE:
            return f"expert / {self.room or 'Conversation'} / "
        if expression == robot.UNFOLD:
            was, self.open = self.open, True
            return not was
        if expression.startswith(robot.REACH.partition("%")[0]):
            name = self.names[int(expression.rpartition("[")[2].partition("]")[0])]
            self.scrolled = name != self.lost
            return json.dumps({"seen": True, "free": self.scrolled})
        if expression == robot.CONTROLS:
            seen = [_control("Send"), _control("Workspaces")]
            if self.open:
                seen += [
                    _control(n, free=n not in ("Terminal", self.lost) or self.scrolled)
                    for n in self.rooms
                ]
            if self.room:
                seen += [_control(n, room=True) for n in ("Close workspace", "Refresh")]
            self.names = tuple(c["name"] for c in seen)
            return json.dumps(
                [c | {"i": i, "x": i, "y": 0} for i, c in enumerate(seen)]
            )
        return True if "querySelector(" in expression else super().js(expression)

    def press(self, selector: str, wait: float = 0.5) -> bool:
        return False

    def click(self, x: float, y: float) -> None:
        super().click(x, y)
        if self.clicked[-1] == "Workspaces":
            self.open = not self.open
        elif self.clicked[-1] in self.rooms:
            self.room, self.open, self.scrolled = self.clicked[-1], False, False
        elif self.clicked[-1] == "Close workspace":
            self.room = ""


def test_the_robot_goes_into_every_room(tmp_path) -> None:
    """On 2026-12-28 it folded the list of rooms with its second press, saw one room of
    seventeen, and reported "80 controls pressed". Then it saw nine, and pressed nothing
    in them: the list came first, and its last rooms stand below its edge."""
    tester = robot.Robot(_Rooms(), tmp_path)
    tester.crawl("signed in, Expert", 60, 60)
    inside = [p for p in tester.pressed if p.endswith(": Refresh")]
    assert inside == [f"expert / {room} / : Refresh" for room in _Rooms.rooms]
    # What stands beside every room is pressed once with a room open, not in each.
    assert len([p for p in tester.pressed if p.endswith(": Send")]) == 2


class _Wire:
    """Chrome's end of the line: a click opens a question, and until somebody has said
    yes or no nothing else is answered."""

    def __init__(self) -> None:
        self.sent, self.waiting = list[dict[str, Any]](), list[dict[str, Any]]()

    def send(self, text: str) -> None:
        self.sent.append(json.loads(text))
        if self.sent[-1]["method"] == "Page.handleJavaScriptDialog":
            self.waiting += [{"id": m["id"], "result": {}} for m in self.sent[::-1]]
        else:
            asks = {"type": "confirm", "message": "Clear it?"}
            self.waiting.append(
                {"method": "Page.javascriptDialogOpening", "params": asks}
            )

    def recv(self, timeout: float | None = None) -> str:
        if not self.waiting:
            raise TimeoutError
        return json.dumps(self.waiting.pop(0))


def test_the_browsers_own_question_gets_a_no() -> None:
    """On 2026-12-28 "Clear Sandbox" opened one. The page stood still until somebody
    answered, the robot waited for the page, and its whole run was lost."""
    page = robot.Page.__new__(robot.Page)
    page.wire, page.counter, page.problems = _Wire(), 0, []
    page.click(1, 1)
    assert page.wire.sent[1]["params"] == {"accept": False}
    assert page.problems[0] == "the browser's own window: Clear it?"


def test_the_robot_says_what_it_could_not_reach(tmp_path) -> None:
    """On 2026-12-28 eight open rooms pushed every name out of the list. The robot
    stopped there, after twelve rooms of seventeen, and called it a day."""
    tester = robot.Robot(_Rooms(lost="Skills"), tmp_path)
    tester.crawl("signed in, Expert", 60, 60)
    assert tester.found["out of reach, signed in, Expert"] == ["Skills"]


def test_the_robot_opens_the_menu_last_and_closes_it_again(tmp_path) -> None:
    """The menu lies over a part of every room. Opened first, it hid "Pin" and "Close"
    in most of them (2026-12-28)."""
    page, menu = _Rooms(), list[str]()
    tester = robot.Robot(page, tmp_path)

    def turn(wanted: bool) -> bool:
        if wanted == (bool(menu) and menu[-1] == "open"):
            return False
        menu.append("open" if wanted else "closed")
        page.clicked.append(f"menu {menu[-1]}")
        return True

    tester.menu = turn
    tester.crawl("signed in, Expert", 60, 60)
    assert page.clicked.index("menu open") > page.clicked.index("Close workspace")
    assert menu[-1] == "closed"


def test_a_robot_nobody_signed_in_stops(tmp_path, gagos: Player) -> None:
    with pytest.raises(SystemExit, match="not signed in"):
        robot.Robot(_Tab("Sign in to GAGOS"), tmp_path).sign_in(gagos)


# ---------------------------------------------------------------- the reaction

KEY_AT = 2500.0


def _film(head=lambda ms: 0.0, roots=lambda ms: 0.0) -> list[reaction.Frame]:
    """Three and a half seconds of a being that breathes and twinkles by itself; the
    key comes at 2500, and what it causes begins with 0 there."""
    film = []
    for n in range(210):
        now = n * 1000 / 60
        breath = 100 + 6 * math.sin(now / 500) + (n * 7919 % 13) / 4
        since = now - KEY_AT
        light = [breath + head(since)] * 32 + [breath] * 32
        light += [breath / 4 + (n * 104729 % 17) + roots(since)] * 32
        film.append((now, light))
    return film


def test_a_being_left_alone_gives_no_answer() -> None:
    assert reaction.first_change(_film(), KEY_AT) is None


@pytest.mark.parametrize("delay", [0, 90, 400])
def test_an_answer_is_found_when_it_begins(delay: int) -> None:
    film = _film(head=lambda ms: 40.0 if ms > delay else 0.0)
    assert reaction.first_change(film, KEY_AT) == pytest.approx(delay, abs=34)
    assert reaction.lighter(film, KEY_AT)[0] == pytest.approx(40, abs=10)


def test_a_change_in_the_small_roots_is_an_answer_too() -> None:
    film = _film(roots=lambda ms: 60.0 if ms > 100 else 0.0)
    assert reaction.first_change(film, KEY_AT) == pytest.approx(100, abs=34)


def test_a_single_flash_is_not_an_answer() -> None:
    film = _film(head=lambda ms: 40.0 if 100 < ms < 130 else 0.0)
    assert reaction.first_change(film, KEY_AT) is None
