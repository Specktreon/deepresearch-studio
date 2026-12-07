"""URL safety (SSRF protection) and content sanitization helpers."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

from app.core.errors import UnsafeURLError

_ALLOWED_SCHEMES = {"http", "https"}
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata"}
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".corp", ".intranet")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _ip_is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("100.64.0.0/10"))
    )


def validate_public_url(url: str, *, resolve: bool = True) -> str:
    """Return a normalized URL if it is safe to fetch from the server, else raise UnsafeURLError.

    Rejects non-http(s) schemes, credentials in URLs, private/loopback/link-local hosts and
    hostnames that resolve to non-public addresses.
    """
    if not url or len(url) > 2048:
        raise UnsafeURLError("URL is empty or too long")
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise UnsafeURLError(f"Scheme not allowed: {parts.scheme!r}")
    if parts.username or parts.password:
        raise UnsafeURLError("Credentials in URL are not allowed")
    host = (parts.hostname or "").strip(".").lower()
    if not host:
        raise UnsafeURLError("URL has no host")
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise UnsafeURLError(f"Host not allowed: {host}")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("Invalid port") from exc
    if port is not None and port not in (80, 443, 8080, 8443):
        raise UnsafeURLError(f"Port not allowed: {port}")

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_is_public(literal):
            raise UnsafeURLError("Private or reserved IP addresses are not allowed")
    elif resolve:
        try:
            infos = socket.getaddrinfo(host, port or 443, proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise UnsafeURLError(f"Host does not resolve: {host}") from exc
        for info in infos:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
            if not _ip_is_public(ip):
                raise UnsafeURLError(f"Host resolves to a non-public address: {host}")

    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, ""))


def normalize_url(url: str) -> str:
    """Canonical form used for duplicate detection (no fragment, no tracking params, no trailing slash)."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if parts.port and parts.port not in (80, 443):
        host = f"{host}:{parts.port}"
    query = "&".join(
        p for p in parts.query.split("&") if p and not p.lower().startswith(("utm_", "ref=", "fbclid=", "gclid="))
    )
    path = parts.path.rstrip("/") or ""
    # arXiv: treat abs/pdf and version suffixes as the same paper.
    if host == "arxiv.org":
        m = re.match(r"^/(?:abs|pdf)/([^/]+?)(?:v\d+)?(?:\.pdf)?$", path)
        if m:
            path = f"/abs/{m.group(1)}"
    return urlunsplit(("https", host, path, query, ""))


def domain_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def sanitize_text(text: str | None, max_chars: int | None = None) -> str:
    if not text:
        return ""
    cleaned = _CONTROL_CHARS.sub("", text).replace("\r\n", "\n")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    if max_chars is not None and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned.strip()
