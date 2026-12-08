"""Bounded, credential-free availability checks for untrusted public URLs."""

import http.client
import ipaddress
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from django.conf import settings

_DNS_SLOTS = threading.BoundedSemaphore(4)
_TLS = ssl.create_default_context()
_REDIRECTS = {301, 302, 303, 307, 308}
_SPECIAL_NETWORKS = tuple(map(ipaddress.ip_network, ("2001::/23", "2002::/16", "192.0.0.0/24", "192.88.99.0/24")))
_PUBLIC_IPV6 = ipaddress.ip_network("2000::/3")


class UnsafeDestination(ValueError):
    pass


def display_url(value):
    """Retain the destination without credentials, query parameters or fragments."""
    try:
        parts = urlsplit(value)
        return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))[:300]
    except ValueError:
        return "Invalid URL"


def _destination(url):
    if len(url) > 2048 or re.search(r"[\\\x00-\x20\x7f]", url):
        raise UnsafeDestination
    parts = urlsplit(url)
    port = {"http": 80, "https": 443}.get(parts.scheme)
    if not port or not parts.hostname or "@" in parts.netloc or parts.port not in (None, port):
        raise UnsafeDestination
    host = parts.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    if "%" in host:
        raise UnsafeDestination
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host):
            raise UnsafeDestination from None
        if host.endswith((".localhost", ".local", ".internal", ".test", ".invalid", ".example", ".onion", ".home.arpa")):
            raise UnsafeDestination from None
    app_hosts = [*settings.ALLOWED_HOSTS, urlsplit(getattr(settings, "PREVIEW_ORIGIN", "")).hostname or ""]
    if any(
        host == allowed.lower().strip(".[]")
        or (allowed.startswith(".") and host.endswith(allowed.lower()))
        for allowed in app_hosts if allowed and allowed != "*"
    ):
        raise UnsafeDestination
    authority = f"[{host}]" if ":" in host else host
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/%?:@!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme, authority, path, query, "")), host, port


def _public(address):
    return (
        address.is_global and not (address.is_multicast or address.is_reserved or address.is_link_local
                                   or address.is_loopback or address.is_unspecified)
        and (address.version == 4 or address in _PUBLIC_IPV6)
        and not any(address in network for network in _SPECIAL_NETWORKS)
    )


def _resolve(host, port, deadline):
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    if not _DNS_SLOTS.acquire(blocking=False):
        raise TimeoutError
    answer = queue.Queue(maxsize=1)

    def lookup():
        try:
            answer.put(socket.getaddrinfo(host + ".", port, type=socket.SOCK_STREAM))
        except OSError as error:
            answer.put(error)
        finally:
            _DNS_SLOTS.release()

    try:
        threading.Thread(target=lookup, daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise TimeoutError from None
    try:
        result = answer.get(timeout=_remaining(deadline))
    except queue.Empty:
        raise TimeoutError from None
    if isinstance(result, OSError):
        raise result
    return list(dict.fromkeys(ipaddress.ip_address(row[4][0]) for row in result))


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _request(url, host, port, address, method, deadline):
    parts = urlsplit(url)
    family = socket.AF_INET if address.version == 4 else socket.AF_INET6
    # Connect directly to the vetted address, without DNS or ambient proxy settings.
    with socket.socket(family, socket.SOCK_STREAM) as raw:
        raw.settimeout(_remaining(deadline))
        raw.connect((str(address), port))
        sock = _TLS.wrap_socket(raw, server_hostname=host, do_handshake_on_connect=False) if parts.scheme == "https" else raw
        with sock:
            def expire():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            timer = threading.Timer(_remaining(deadline), expire)
            timer.daemon = True
            timer.start()
            connection = http.client.HTTPConnection(host, port)
            connection.sock = sock
            try:
                if parts.scheme == "https":
                    sock.do_handshake()
                headers = {"Host": parts.netloc, "Connection": "close", "User-Agent": "ChangeDesk-LinkCheck/1.0"}
                if method == "GET":
                    headers["Range"] = "bytes=0-0"
                connection.request(method, urlunsplit(("", "", parts.path, parts.query, "")), headers=headers)
                with connection.getresponse() as response:
                    return response.status, response.getheader("Location")
            finally:
                timer.cancel()
                connection.close()


class ExternalLinkChecker:
    """One checker per validation operation, with shared time and request budgets."""

    def __init__(self, *, timeout=15, request_timeout=3, max_requests=40, max_redirects=3):
        self.deadline = time.monotonic() + timeout
        self.request_timeout = request_timeout
        self.remaining_requests = max_requests
        self.max_redirects = max_redirects
        self.cache = {}

    def check(self, url):
        try:
            destination = _destination(url)
        except (ValueError, UnicodeError):
            return "blocked", "Unsafe external destination"
        key = destination[0]
        if key not in self.cache:
            result = self._check(destination)
            if len(self.cache) < 256:
                self.cache[key] = result
            return result
        return self.cache[key]

    def _check(self, destination):
        visited = set()
        try:
            for redirect in range(self.max_redirects + 1):
                url, host, port = destination
                if url in visited:
                    return "unverified", "External redirect loop"
                visited.add(url)
                deadline = self._deadline()
                addresses = _resolve(host, port, deadline)
                if not addresses or not all(_public(address) for address in addresses):
                    return "blocked", "External destination resolved to a non-public address"
                status, location = self._request(url, host, port, addresses[0], "HEAD", deadline)
                if status in {403, 404, 405, 410, 501}:
                    status, location = self._request(url, host, port, addresses[0], "GET", self._deadline())
                if status in _REDIRECTS:
                    if not location or redirect == self.max_redirects:
                        return "unverified", "External redirect could not be followed within limits"
                    if re.search(r"[\\\x00-\x20\x7f]", location):
                        raise UnsafeDestination
                    destination = _destination(urljoin(url, location))
                    continue
                if 200 <= status < 300:
                    return "passed", "External destination responded successfully"
                if status in {404, 410}:
                    return "broken", f"External destination returned HTTP {status}"
                return "unverified", f"External availability unverified (HTTP {status})"
        except ssl.SSLCertVerificationError:
            return "unverified", "External TLS certificate could not be verified"
        except (ValueError, UnicodeError):
            return "blocked", "Unsafe external destination"
        except TimeoutError:
            return "unverified", "External check timed out or reached its budget"
        except (OSError, http.client.HTTPException):
            return "unverified", "External connection or response could not be verified"

    def _deadline(self):
        if self.remaining_requests <= 0:
            raise TimeoutError
        _remaining(self.deadline)
        return min(self.deadline, time.monotonic() + self.request_timeout)

    def _request(self, url, host, port, address, method, deadline):
        _remaining(deadline)
        self.remaining_requests -= 1
        return _request(url, host, port, address, method, deadline)
