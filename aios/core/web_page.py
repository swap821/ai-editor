"""GAGOS's one door to a page on the internet. It reads, and can do nothing else.

The operator, 2026-12-24: internet access is the most important missing piece. GAGOS
reads freely; acting there needs their yes each time. A page can hold anything, also an
address that leads back into the house. So:

* only public IPv4 addresses, and only the two ports of the web. The name is looked up
  once and the connection goes to exactly that address: a name that changes its answer
  in between gains nothing. IPv6 stays out, because at home every device has a public one;
* every redirect passes the same check;
* no cookie, no login, no proxy, no file, no program of the page: one GET, limited in
  size and in time;
* what comes back is text, for a reader that has no tools (``web_reader.py``).
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit

_HOPS = 5
_SECONDS = 20.0
#: Of a page: read, unpacked, and handed on. A longer one is cut, and says so.
_BYTES = 1_500_000
_CHARS = 30_000
_PORTS = {"http": 80, "https": 443}
_HTML = ("text/html", "application/xhtml+xml")
_TEXT = ("text/plain", "text/markdown", "application/json")
_LINK = re.compile(r"https?://[^\s<>\"'`]+", re.I)
_NOT_THE_PAGE = (
    "script style noscript template svg iframe form nav header footer aside"
).split()
#: No name of the operator or of GAGOS goes along (their rule).
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; personal-reader/1.0)",
    "Accept": "text/html,text/plain,application/json;q=0.9,*/*;q=0.1",
    "Accept-Encoding": "gzip",
    "Accept-Language": "en",
    "Connection": "close",
}


class PageRefused(Exception):
    """An address that is not opened, and why, in words for the operator."""


class PageUnreadable(PageRefused):
    """A page on the internet that gave nothing to read."""


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    text: str


def links_in(text: str) -> list[str]:
    """The addresses written in *text*, each once, in their order."""
    found = []
    for link in _LINK.findall(text):
        link = link.rstrip(".,;:!?]}*_")
        while link.endswith(")") and link.count(")") > link.count("("):
            link = link[:-1].rstrip(".,;:!?]}*_")
        found.append(link)
    return list(dict.fromkeys(found))


def _addresses(host: str) -> list[str]:
    found = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    return [str(entry[4][0]) for entry in found]


def _public_address(host: str, resolve: Callable[[str], list[str]]) -> str:
    try:
        found = resolve(host)
    except (OSError, UnicodeError):
        found = []
    if not found:
        raise PageUnreadable(f"{host} is not known on the internet")
    for address in map(ipaddress.ip_address, found):
        # One that is not public is enough: a name of the house, or a trap.
        if address.version != 4 or not address.is_global or address.is_multicast:
            raise PageRefused(f"{host} leads to an address that is not on the internet")
    return found[0]


class _ToOneAddress(http.client.HTTPConnection):
    """A connection to the address that was checked, whatever the name says now."""

    def __init__(
        self, host: str, address: str, scheme: str, connect: Callable, seconds: float
    ) -> None:
        super().__init__(host, _PORTS[scheme], timeout=seconds)
        self.default_port = _PORTS[scheme]
        self._to, self._open = (address, _PORTS[scheme]), connect
        self._tls = ssl.create_default_context() if scheme == "https" else None
        #: Kept here too: once the answer begins, the base class lets go of ``sock``.
        self._line: socket.socket | None = None
        self._over = False

    def connect(self) -> None:
        self.sock = self._line = self._open(self._to, self.timeout)
        if self._tls is not None:
            self.sock = self._line = self._tls.wrap_socket(
                self.sock, server_hostname=self.host, do_handshake_on_connect=False
            )
            self.sock.do_handshake()
        if self._over:
            raise TimeoutError

    def hang_up(self) -> None:
        """Ends whatever still waits: a server may send one byte every ten seconds,
        and each of them would start the socket's own patience anew."""
        self._over = True
        if self._line is not None:
            try:
                socket.socket.shutdown(self._line, socket.SHUT_RDWR)
            except OSError:
                pass


def _parts(url: str) -> tuple[str, str, str]:
    """``(scheme, host, path)`` of an address that may be opened."""
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").rstrip("."), parts.port
        host = host.encode("idna").decode("ascii")
    except ValueError:  # UnicodeError is one
        raise PageRefused("that is not a web address") from None
    if parts.scheme not in _PORTS or not host:
        raise PageRefused("only addresses that begin with http or https are read")
    if parts.username is not None or parts.password is not None:
        raise PageRefused("an address with a login in it is not opened")
    if port not in (None, _PORTS[parts.scheme]):
        raise PageRefused("only the usual ports of the web are opened")
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~")
    if parts.query:
        path += "?" + quote(parts.query, safe="/%:@!$&'()*+,;=~?")
    return parts.scheme, host, path


def _body(answer: http.client.HTTPResponse) -> bytes:
    raw = answer.read(_BYTES)
    packed = (answer.headers.get("Content-Encoding") or "identity").strip().lower()
    if packed == "gzip":
        # At most so much comes out, however much a small file claims to hold.
        return zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(raw, _BYTES)
    if packed != "identity":
        raise PageUnreadable("the page is packed in a way that is not read here")
    return raw


def _as_text(kind: str, charset: str | None, body: bytes) -> tuple[str, str]:
    """``(title, text)`` of what a reader of the page would see."""
    if kind not in _HTML:
        try:
            return "", body.decode(charset or "utf-8", errors="replace")
        except LookupError:
            return "", body.decode("utf-8", errors="replace")
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(body, "html.parser", from_encoding=charset)
    title = " ".join(soup.title.get_text().split()) if soup.title else ""
    for tag in soup(_NOT_THE_PAGE):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup
    return title, main.get_text(separator="\n", strip=True)


def _open(url: str, connection: _ToOneAddress, path: str) -> str | Page:
    """The page, or the address it sends on to."""
    connection.request("GET", path, headers=_HEADERS)
    with connection.getresponse() as answer:
        return _found(url, connection.host, answer)


def _found(url: str, host: str, answer: http.client.HTTPResponse) -> str | Page:
    if answer.status in (301, 302, 303, 307, 308):
        return urljoin(url, answer.headers.get("Location") or "")
    if answer.status != 200:
        raise PageUnreadable(f"{host} answered {answer.status}")
    kind = answer.headers.get_content_type()
    if kind not in _HTML + _TEXT:
        raise PageUnreadable(f"it is not a page to read but a file ({kind[:60]})")
    title, text = _as_text(kind, answer.headers.get_content_charset(), _body(answer))
    if not text.strip():
        raise PageUnreadable("the page shows no text unless its program runs")
    if len(text) > _CHARS:
        text = text[:_CHARS] + "\n[the page goes on]"
    return Page(url, title[:200], text)


def read_page(
    url: str,
    *,
    resolve: Callable[[str], list[str]] = _addresses,
    connect: Callable[[tuple[str, int], float], socket.socket] = (
        socket.create_connection
    ),
    seconds: float = _SECONDS,
) -> Page:
    """The text of the page at *url*. Raises :class:`PageRefused` with the reason."""
    for _ in range(_HOPS):
        scheme, host, path = _parts(url)
        address = _public_address(host, resolve)
        connection = _ToOneAddress(host, address, scheme, connect, seconds)
        too_long = threading.Timer(seconds, connection.hang_up)
        too_long.daemon = True
        too_long.start()
        try:
            found = _open(url, connection, path)
        except PageRefused:
            raise
        except ssl.SSLCertVerificationError:
            raise PageUnreadable(f"{host} cannot prove that it is {host}") from None
        except Exception:  # noqa: BLE001 - whatever a page is, the door says page or reason
            raise PageUnreadable(f"{host} did not send a page to read") from None
        finally:
            too_long.cancel()
            connection.close()
        if isinstance(found, Page):
            return found
        url = found
    raise PageUnreadable("the address only leads on to other addresses")


__all__ = ["Page", "PageRefused", "PageUnreadable", "links_in", "read_page"]
