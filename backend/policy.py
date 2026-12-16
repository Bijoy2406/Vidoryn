"""Shared request policy. Only public messages cross the API boundary."""

import ipaddress
import os
import re
import time
from collections import OrderedDict, deque
from urllib.parse import urlsplit, urlunsplit


def limit(name, default):
    value = int(os.getenv(name, default))
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


ORIGINS = {
    s.strip()
    for s in os.getenv("CORS_ORIGIN", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if s.strip()
}
MAX_DOWNLOADS = limit("MAX_CONCURRENT_DOWNLOADS", 2)
MAX_DURATION = limit("MAX_VIDEO_DURATION_SECONDS", 14400)
MAX_SIZE = limit("MAX_DOWNLOAD_SIZE", 1073741824)
MAX_DISK = limit("MAX_TEMP_BYTES", 3221225472)
JOB_TIMEOUT = limit("JOB_TIMEOUT_SECONDS", 900)
INFO_TIMEOUT = limit("INFO_TIMEOUT_SECONDS", 60)
WINDOW = limit("RATE_LIMIT_WINDOW_MS", 900000) / 1000
MAX_REQUESTS = limit("RATE_LIMIT_MAX", 25)

MESSAGES = {
    "invalid_url": "Enter a public HTTP or HTTPS media link.",
    "invalid_request": "Check the link and selection, then try again.",
    "unsupported_platform": "No extractor recognized this link. Try a direct media link.",
    "unsupported_media": "Choose one public, recorded video or audio track without DRM.",
    "private_or_unavailable": "This item is private or no longer available.",
    "authentication_required": "This site requires sign-in or verification. Choose a public link.",
    "age_restricted": "Age-restricted media cannot be downloaded.",
    "region_restricted": "This media is unavailable in the server’s region.",
    "rate_limited": "Too many requests. Wait a while and try again.",
    "network_error": "The source could not be reached. Try again later.",
    "extraction_error": "Couldn’t read media details from this link.",
    "format_unavailable": "This selection has expired or changed. Fetch formats again.",
    "ffmpeg_error": "Couldn’t process this media. Try another format.",
    "file_delivery_error": "The file could not be delivered. Try downloading again.",
    "timeout": "The operation timed out. Try a shorter item.",
    "cancelled": "Download cancelled.",
    "limit_exceeded": "This item exceeds the server’s duration, file size or storage limit.",
    "busy": "The server is at capacity. Try again shortly.",
}


class Failure(Exception):
    def __init__(self, code):
        self.code = code if code in MESSAGES else "extraction_error"
        super().__init__(self.code)

    def public(self):
        return {"code": self.code, "message": MESSAGES[self.code]}


def public_ip(address):
    ip = ipaddress.ip_address(address)
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_private
        or (
            ip.version == 6
            and (
                ip.ipv4_mapped
                or ip.sixtofour
                or ip.teredo
                or ip.is_site_local
                or ip in ipaddress.ip_network("64:ff9b::/96")
            )
        )
        or str(ip) == "168.63.129.16"
    ):
        raise Failure("invalid_url")
    return str(ip)


def hostname(host):
    host = host.removesuffix(".").encode("idna").decode("ascii").lower()
    if "%" in host:
        raise Failure("invalid_url")
    try:
        return public_ip(host)
    except ValueError:
        pass
    if (
        len(host) > 253
        or "." not in host
        or host.endswith((".localhost", ".local", ".internal", ".home.arpa"))
        or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host)
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")
        )
    ):
        raise Failure("invalid_url")
    return host


def normalize(url):
    try:
        url = url.strip()
        if len(url) > 8192 or re.search(r"[\x00-\x20\x7f\\]", url):
            raise Failure("invalid_url")
        p = urlsplit(url)
        if (
            p.scheme not in ("http", "https")
            or not p.hostname
            or p.username is not None
            or p.port not in (None, 80, 443)
            or p.netloc.endswith(":")
        ):
            raise Failure("invalid_url")
        host = hostname(p.hostname)
        netloc = f"[{host}]" if ":" in host else host
        if p.port and p.port != (443 if p.scheme == "https" else 80):
            netloc += f":{p.port}"
        return urlunsplit((p.scheme, netloc, p.path or "/", p.query, ""))
    except (ValueError, UnicodeError):
        raise Failure("invalid_url") from None


_clients = OrderedDict()


def admit(client):
    now = time.monotonic()
    times = _clients.pop(client, deque())
    while times and times[0] <= now - WINDOW:
        times.popleft()
    _clients[client] = times
    if len(_clients) > 10000:
        _clients.popitem(last=False)
    if len(times) >= MAX_REQUESTS:
        raise Failure("rate_limited")
    times.append(now)
