"""Asking an address that somebody else chose, such as the website of a company.

Such an address could point back into our own network. So every address behind the name must
be public, and the connection goes to exactly the address that was checked: a name that
answers something else a moment later changes nothing. Only HTTPS on its usual port."""

import http.client
import ipaddress
import socket
import ssl
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from app.sources.http import secure

PORT = 443
# IPv6 addresses with an IPv4 address inside; what stands inside could be private.
_WRAPPED = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16")]
_WRAPPED += [ipaddress.ip_network(n) for n in ("::/96", "fec0::/10", "2001::/32")]


class NotAllowed(Exception):
    """The address may not be asked at all."""


class NoAnswer(Exception):
    """It did not answer, or not safely. The text says why, without details of ours."""


def is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False
    if ip.version == 6:
        return ip.ipv4_mapped is None and not any(ip in n for n in _WRAPPED)
    return True


def _resolve(host: str) -> list[str]:
    found = socket.getaddrinfo(host, PORT, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(row[4][0]) for row in found))


def _dial(address: str, host: str, timeout: float) -> socket.socket:
    line = socket.create_connection((address, PORT), timeout=timeout)
    try:
        return secure().wrap_socket(line, server_hostname=host)
    except BaseException:
        line.close()
        raise


class _Connection(http.client.HTTPConnection):
    default_port = PORT

    def __init__(self, host: str, line: socket.socket) -> None:
        super().__init__(host, PORT)
        self.sock = line


@dataclass(frozen=True)
class Answer:
    status: int
    body: bytes
    location: str = ""


@dataclass
class Outside:
    """Tests give their own `resolve` and `dial`."""

    resolve: Callable[[str], list[str]] = field(default=_resolve)
    dial: Callable[[str, str, float], socket.socket] = field(default=_dial)

    def check(self, url: str) -> tuple[str, str, list[str]]:
        """Host, path and the public addresses behind it. Raises NotAllowed."""
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise NotAllowed("This is not a web address.") from None
        host = parts.hostname
        if parts.scheme != "https" or not host:
            raise NotAllowed("Only addresses that start with https:// are allowed.")
        if port not in (None, PORT) or parts.username is not None or parts.password is not None:
            raise NotAllowed("The address must not hold a port, a name or a password.")
        try:
            found = self.resolve(host)
        except (OSError, UnicodeError):
            raise NoAnswer("There is no website at this address.") from None
        if not found or not all(is_public(a) for a in found):
            raise NotAllowed("This address does not lead to the public internet.")
        path = parts.path or "/"
        return host, path + (f"?{parts.query}" if parts.query else ""), found

    def ask(
        self,
        url: str,
        *,
        method: str = "GET",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        redirects: int = 0,
        most_bytes: int = 64 * 1024,
        seconds: float = 15,
    ) -> Answer:
        """A redirect is followed at most `redirects` times, and each target is checked
        like the first address. Never raises anything but NotAllowed and NoAnswer."""
        while True:
            answer = self._once(url, method, body, headers or {}, most_bytes, seconds)
            if answer.status not in (301, 302, 303, 307, 308) or redirects == 0:
                return answer
            redirects -= 1
            url = urljoin(url, answer.location)

    def _once(self, url, method, body, headers, most_bytes, seconds) -> Answer:
        host, path, addresses = self.check(url)
        line = None
        for address in addresses[:4]:
            try:
                line = self.dial(address, host, min(8, seconds))
                break
            except ssl.SSLError:
                raise NoAnswer("Its HTTPS certificate is not valid.") from None
            except OSError:
                continue
        if line is None:
            raise NoAnswer("The website does not answer.")
        connection = _Connection(host, line)

        def stop() -> None:
            try:
                line.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        # A server that sends one letter at a time is cut off as a whole.
        watch = threading.Timer(seconds, stop)
        watch.daemon = True
        watch.start()
        try:
            ways = {"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"} | headers
            connection.request(method, path, body=body, headers=ways)
            answer = connection.getresponse()
            data = answer.read(most_bytes + 1)
            if len(data) > most_bytes:
                raise NoAnswer("The answer is too large.")
            return Answer(answer.status, data, answer.headers.get("Location") or "")
        except (OSError, ValueError, http.client.HTTPException):
            raise NoAnswer("The website does not answer.") from None
        finally:
            watch.cancel()
            connection.close()
