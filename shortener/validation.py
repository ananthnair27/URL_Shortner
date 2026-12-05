"""Input validation for link creation."""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .errors import UnsafeUrl, ValidationError

ALLOWED_SCHEMES = frozenset({"http", "https"})
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet")
_NUMERIC_HOST = re.compile(r"^(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+))*$")


def is_unsafe_host(host: str) -> bool:
    """True for hosts that point (or may point) inside the network."""
    host = host.strip("[]").rstrip(".").lower()
    if host == "localhost" or host.endswith(BLOCKED_SUFFIXES):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # decimal / hex encoded IPv4 such as 2130706433 or 0x7f000001
        return bool(_NUMERIC_HOST.match(host))
    return not ip.is_global or ip.is_multicast


def validate_target_url(url: object, max_length: int = 2048) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValidationError("'url' must be a non-empty string")
    url = url.strip()
    if len(url) > max_length:
        raise ValidationError(f"'url' exceeds {max_length} characters")
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise ValidationError("'url' contains whitespace or control characters")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise ValidationError("only http and https URLs are allowed")
    if not parts.hostname:
        raise ValidationError("'url' must include a host")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrl("credentials in URLs are not allowed")
    if is_unsafe_host(parts.hostname):
        raise UnsafeUrl("target host is internal or not publicly routable")
    return url


_EXPIRES_AT_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T"
    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:\.[0-9]{1,3})?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def validate_expires_at(value: object, *, now: datetime | None = None) -> datetime:
    """Validate a supplied expiration and return it as an aware UTC datetime.

    Call only when the field is present. If supplied, now must be timezone-aware.
    """
    message = (
        "'expires_at' must be an RFC 3339 timestamp with seconds, Z or a numeric "
        "UTC offset, and at most three fractional digits; leap seconds are not supported"
    )
    if not isinstance(value, str) or _EXPIRES_AT_PATTERN.fullmatch(value) is None:
        raise ValidationError(message)

    try:
        timestamp = value[:-1] + "+00:00" if value.endswith("Z") else value
        expires_at = datetime.fromisoformat(timestamp).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValidationError(message) from exc

    if now is None:
        now = datetime.now(timezone.utc)
    if expires_at <= now:
        raise ValidationError("'expires_at' must be in the future")
    return expires_at
