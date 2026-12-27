"""The one door to a page on the internet: hostile pages first (plan step 14, 2026-12-27).

A real server on this machine stands in for the internet; a scripted name service says
where each name leads. What is pinned: no page and no name leads the door to an address
at home, and none keeps it waiting, fills the memory or makes it say who asks."""

from __future__ import annotations

import datetime as dt
import gzip
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from aios.core import web_page
from aios.core.web_page import PageRefused, PageUnreadable, links_in, read_page

PUBLIC = "93.184.216.34"
HTML = {"Content-Type": "text/html; charset=utf-8"}


class Web:
    """The internet as the door sees it: names, addresses, pages, and what was asked."""

    def __init__(self) -> None:
        self.names: dict[str, list[str]] = {}
        self.pages: dict[str, tuple[int, dict, bytes]] = {}
        self.drips: set[str] = set()
        self.asked: list[tuple[str, dict]] = []
        self.looked_up: list[str] = []
        self.went_to: list[tuple[str, int]] = []
        web = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                web.asked.append((self.path, dict(self.headers)))
                status, headers, body = web.pages.get(self.path, (404, HTML, b"gone"))
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                if self.path in web.drips:
                    try:
                        for _ in range(200):
                            self.wfile.write(b"x")
                            self.wfile.flush()
                            time.sleep(0.05)
                    except OSError:
                        return
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        serve = self.server.serve_forever
        threading.Thread(target=serve, args=(0.01,), daemon=True).start()

    def resolve(self, host: str) -> list[str]:
        self.looked_up.append(host)
        if host not in self.names:
            raise socket.gaierror(host)
        return self.names[host]

    def connect(self, to: tuple[str, int], timeout: float) -> socket.socket:
        self.went_to.append(to)
        return socket.create_connection(self.server.server_address, timeout)

    def read(self, url: str, **kw):
        return read_page(url, resolve=self.resolve, connect=self.connect, **kw)


@pytest.fixture()
def web():
    web = Web()
    web.names["good.example"] = [PUBLIC]
    yield web
    web.server.shutdown()
    web.server.server_close()


def test_a_page_comes_back_as_the_text_a_person_sees(web) -> None:
    web.pages["/a%20b?q=%C3%BC"] = (
        200,
        HTML,
        "<html><title> The\n garden </title><nav>Menu</nav><script>steal()</script>"
        "<main><h1>Hours</h1><p>Open till 6 \u00fchr.</p></main><footer>x</footer>".encode(),
    )
    page = web.read("http://good.example/a b?q=\u00fc#top")
    assert (page.title, page.text) == ("The garden", "Hours\nOpen till 6 \u00fchr.")
    web.pages["/t"] = (200, {"Content-Type": "text/plain"}, b"plain words")
    assert web.read("http://good.example/t").text == "plain words"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.3.4",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        # At home every device has a public one of these, so none is opened.
        "2606:2800:220:1:248:1893:25c8:1946",
    ],
)
def test_no_name_leads_the_door_to_an_address_at_home(web, address) -> None:
    web.names |= {"trap.example": [address], "both.example": [PUBLIC, address]}
    for host in ("trap.example", "both.example"):
        with pytest.raises(PageRefused, match="not on the internet"):
            web.read(f"http://{host}/")
    assert web.went_to == []


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://127.0.0.1:8000/health",
        "http://192.168.1.1/admin",
        "http://[::1]/",
        "http://localhost/",
        "file:///C:/Windows/win.ini",
        "ftp://good.example/",
        "http://kumar:key@good.example/",
        "http://good.example:8000/",
        "https://good.example:80/",
        "http://good.example:99999/",
        "http:///nothing",
        "http://a..b/",
    ],
)
def test_no_such_address_is_opened_with_the_real_name_service(url) -> None:
    def nobody(*_):
        raise AssertionError("the door went out")

    with pytest.raises(PageRefused):
        read_page(url, connect=nobody)


@pytest.mark.parametrize(
    "onward", ["http://home.example/", "http://127.0.0.1/", "file:///etc/passwd"]
)
def test_a_page_cannot_send_the_door_home(web, onward) -> None:
    web.names |= {"home.example": ["192.168.1.1"], "127.0.0.1": ["127.0.0.1"]}
    web.pages["/"] = (302, {"Location": onward}, b"")
    with pytest.raises(PageRefused) as why:
        web.read("http://good.example/")
    assert not isinstance(why.value, PageUnreadable), "it is a trap, not a poor page"
    assert web.went_to == [(PUBLIC, 80)]


def test_it_follows_a_page_that_moved_and_not_for_ever(web) -> None:
    web.pages["/old"] = (301, {"Location": "new"}, b"")
    web.pages["/new"] = (200, HTML, b"<p>here</p>")
    page = web.read("http://good.example/old")
    assert (page.url, page.text) == ("http://good.example/new", "here")
    web.pages["/round"] = (302, {"Location": "/round"}, b"")
    with pytest.raises(PageUnreadable, match="leads on"):
        web.read("http://good.example/round")


def test_the_name_is_asked_once_and_that_address_is_used(web) -> None:
    """A name that answers differently the second time gains nothing."""
    answers = iter([[PUBLIC], ["127.0.0.1"]])
    web.pages["/"] = (200, HTML, b"<p>hi</p>")
    web.resolve = lambda host: next(answers)
    assert web.read("http://good.example/").text == "hi"
    assert web.went_to == [(PUBLIC, 80)]


def test_nobody_learns_who_asks(web) -> None:
    web.pages["/"] = (200, {**HTML, "Set-Cookie": "id=1"}, b"<p>hi</p>")
    web.read("http://good.example/")
    web.read("http://good.example/")
    for _, headers in web.asked:
        assert not {"Cookie", "Authorization", "Referer"} & set(headers)
        assert headers["Host"] == "good.example"
        assert not {"gagos", "kumar", "ai-editor"} & set(str(headers).lower().split())
        assert "gagos" not in str(headers).lower()


@pytest.mark.parametrize("path", ["/drip", "/drip-head"])
def test_a_page_cannot_keep_it_waiting(web, path) -> None:
    """One byte every moment starts a socket's own patience anew each time."""
    web.pages["/drip"] = (200, HTML, b"")
    web.drips.add("/drip")
    if path == "/drip-head":
        slow = socket.create_server(("127.0.0.1", 0))

        def serve() -> None:
            line, _ = slow.accept()
            try:
                for _ in range(200):
                    line.sendall(b"H")
                    time.sleep(0.05)
            except OSError:
                pass

        threading.Thread(target=serve, daemon=True).start()
        web.connect = lambda to, timeout: socket.create_connection(
            slow.getsockname(), timeout
        )
    started = time.monotonic()
    try:
        page = web.read(f"http://good.example{path}", seconds=0.5)
        assert len(page.text) < 100, "what had come until then"
    except PageUnreadable:
        pass
    assert time.monotonic() - started < 5


def test_a_page_cannot_fill_the_memory(web, monkeypatch) -> None:
    monkeypatch.setattr(web_page, "_BYTES", 5_000)
    monkeypatch.setattr(web_page, "_CHARS", 1_000)
    web.pages["/long"] = (200, HTML, b"<p>" + b"word " * 100_000)
    page = web.read("http://good.example/long")
    assert len(page.text) < 1_100 and page.text.endswith("[the page goes on]")
    packed = {**HTML, "Content-Encoding": "gzip"}
    web.pages["/bomb"] = (200, packed, gzip.compress(b"a" * 50_000_000))
    assert len(web.read("http://good.example/bomb").text) < 1_100
    web.pages["/deep"] = (200, HTML, b"<div>" * 900 + b"deep")
    assert web.read("http://good.example/deep").text == "deep"


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ((404, HTML, b"gone"), "answered 404"),
        ((200, {"Content-Type": "image/png"}, b"\x89PNG"), "a file"),
        ((200, HTML, b"<script>only()</script>"), "no text"),
        ((200, {**HTML, "Content-Encoding": "br"}, b"??"), "packed"),
        ((200, {**HTML, "Content-Encoding": "gzip"}, b"not gzip"), "did not send"),
    ],
)
def test_what_cannot_be_read_says_why(web, answer, why) -> None:
    web.pages["/"] = answer
    with pytest.raises(PageUnreadable, match=why):
        web.read("http://good.example/")
    with pytest.raises(PageUnreadable, match="not known"):
        web.read("http://nobody.example/")


def test_a_site_has_to_prove_who_it_is(web, tmp_path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "good.example")])
    now = dt.datetime.now(dt.timezone.utc)
    made_up = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("good.example")]), False
        )
        .sign(key, hashes.SHA256())
    )
    pem = tmp_path / "made_up.pem"
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + made_up.public_bytes(serialization.Encoding.PEM)
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(pem)
    web.server.socket = context.wrap_socket(web.server.socket, server_side=True)
    with pytest.raises(PageUnreadable, match="cannot prove"):
        web.read("https://good.example/")
    assert web.went_to == [(PUBLIC, 443)] and web.asked == []


def test_addresses_are_found_as_people_write_them() -> None:
    assert links_in(
        "See https://a.example/b_(c), (https://a.example/d) and http://e.example. "
        "Again https://a.example/d! But not www.f.example or C:\\file."
    ) == ["https://a.example/b_(c)", "https://a.example/d", "http://e.example"]
