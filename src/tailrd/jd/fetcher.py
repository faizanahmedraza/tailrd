"""Guarded download of a job page: public hosts only, size and time limits."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from tailrd.errors import BadLinkError, JdFetchError, PageStatusError
from tailrd.jd.html_text import HIDDEN_NOTE, extract_jobposting, has_hidden_text, html_to_text

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
MIN_TEXT_CHARS = 200
_TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
_LOCAL_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".corp", ".intranet")
_PASTE = "Paste the job text instead."

Resolver = Callable[[str, int], list[str]]


USER_AGENT = "Mozilla/5.0 (compatible; Tailrd/0.1; local job text reader)"


@dataclass(frozen=True)
class FetchedPage:
    text: str
    final_url: str


@dataclass(frozen=True)
class DownloadedPage:
    """The raw page after redirects, before it is turned into job text."""

    body: str
    final_url: str
    content_type: str

    def to_text(self) -> str:
        """Readable text, with the page's JobPosting data first when it has some."""
        structured = extract_jobposting(self.body) if self.content_type != "text/plain" else ""
        text = html_to_text(self.body) if self.content_type != "text/plain" else self.body.strip()
        return f"{structured}\n\n{text}".strip() if structured else text


def system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def _is_public(ip_text: str) -> bool:
    ip = ipaddress.ip_address(ip_text.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_url(url: str, resolver: Resolver, *, via_proxy: bool = False) -> None:
    """Raise JdFetchError unless the URL is http(s) and points at a public host."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BadLinkError(f"Only http and https links are supported. {_PASTE}")
    host = parts.hostname
    if not host or parts.username or parts.password:
        raise BadLinkError(f"That link is not valid. {_PASTE}")
    port = parts.port or (443 if parts.scheme == "https" else 80)

    try:
        ips = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            ips = resolver(host, port)
        except OSError as exc:
            if via_proxy and "." in host and not host.lower().endswith(_LOCAL_SUFFIXES):
                return  # only the proxy can resolve external names on this network
            raise BadLinkError(f"The address '{host}' could not be found. {_PASTE}") from exc
    if not ips or not all(_is_public(ip) for ip in ips):
        raise BadLinkError(
            f"For safety, Tailrd only opens public websites, not local or private addresses. {_PASTE}"
        )


def _read_limited(resp: httpx.Response, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise JdFetchError(f"That page is too large. {_PASTE}")
        chunks.append(chunk)
    return b"".join(chunks)


def build_page_client(proxy: str = "", timeout: float = 10.0) -> httpx.Client:
    """HTTP client for job pages. Redirects are followed by hand so every hop is checked."""
    return httpx.Client(
        timeout=timeout,
        proxy=proxy or None,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )


def download_page(
    url: str,
    *,
    client: httpx.Client | None = None,
    resolver: Resolver = system_resolver,
    proxy: str = "",
    timeout: float = 10.0,
    max_bytes: int = MAX_BYTES,
) -> DownloadedPage:
    """The page body after at most MAX_REDIRECTS checked redirects."""
    own = client is None
    http = client or build_page_client(proxy, timeout)
    try:
        current = url.strip()
        for _hop in range(MAX_REDIRECTS + 1):
            check_url(current, resolver, via_proxy=bool(proxy))
            try:
                with http.stream("GET", current) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise JdFetchError(f"The page redirected nowhere. {_PASTE}")
                        current = urljoin(current, location)
                        continue
                    if resp.status_code >= 400:
                        raise PageStatusError(
                            f"The page answered with an error (HTTP {resp.status_code}). {_PASTE}",
                            resp.status_code,
                        )
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if ctype and ctype not in _TEXT_TYPES:
                        raise JdFetchError(f"That link is not a web page ({ctype}). {_PASTE}")
                    body = _read_limited(resp, max_bytes)
                    encoding = resp.encoding or "utf-8"
            except httpx.TimeoutException as exc:
                raise JdFetchError(
                    "The website did not answer in time. Some career sites only open in a normal "
                    f"browser and ignore programs like Tailrd. {_PASTE}"
                ) from exc
            except httpx.HTTPError as exc:
                raise JdFetchError(f"The page could not be opened. {_PASTE}") from exc
            return DownloadedPage(body.decode(encoding, errors="replace"), current, ctype)
        raise JdFetchError(f"The link redirects too many times. {_PASTE}")
    finally:
        if own:
            http.close()


def fetch_page(
    url: str,
    *,
    client: httpx.Client | None = None,
    resolver: Resolver = system_resolver,
    proxy: str = "",
    timeout: float = 10.0,
    max_bytes: int = MAX_BYTES,
) -> FetchedPage:
    page = download_page(
        url, client=client, resolver=resolver, proxy=proxy, timeout=timeout, max_bytes=max_bytes
    )
    text = page.to_text()
    if len(text) < MIN_TEXT_CHARS:
        raise JdFetchError(
            "Not enough text could be read from that page. It may need a login or load "
            f"its content with JavaScript. {_PASTE}"
        )
    if page.content_type != "text/plain" and has_hidden_text(page.body):
        text = f"{text}\n\n{HIDDEN_NOTE}"  # extract_jd turns it into a warning
    return FetchedPage(text, page.final_url)
