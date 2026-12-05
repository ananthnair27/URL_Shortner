"""Business logic. No HTTP and no SQL here: easy to unit test."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Callable, Optional, TypeVar

from .codes import generate_code, is_valid_alias
from .config import Settings
from .errors import (AliasConflict, DuplicateCodeError, LinkExpired, NotFound, ShortenerError,
                     ValidationError)
from .models import Link
from .storage import LinkRepository
from .validation import validate_target_url

MAX_CODE_ATTEMPTS = 5
_EXPIRATION_OMITTED = object()
_EXPIRATION_FORMAT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?P<fraction>\.[0-9]{1,3})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)

_Caller = TypeVar("_Caller")
_OwnerKey = TypeVar("_OwnerKey")
_VisibilityScope = TypeVar("_VisibilityScope")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def is_expired(expires_at: Optional[datetime], now: datetime) -> bool:
    """Return whether the expiration instant has been reached."""
    return expires_at is not None and now >= expires_at


class LinkService:
    def __init__(self, repo: LinkRepository, settings: Settings,
                 clock: Callable[[], datetime] = _utcnow) -> None:
        self.repo = repo
        self.settings = settings
        self.clock = clock

    def create_link(self, target_url: object, custom_alias: Optional[str] = None,
                    expires_at: object = _EXPIRATION_OMITTED) -> Link:
        url = validate_target_url(target_url, self.settings.max_url_length)
        expiration = None if expires_at is _EXPIRATION_OMITTED else self._parse_expiration(expires_at)
        now = self.clock()
        if is_expired(expiration, now):
            raise ValidationError("expires_at must be strictly later than the current time")
        if custom_alias is not None:
            if not isinstance(custom_alias, str) or not is_valid_alias(custom_alias):
                raise ValidationError("alias must be 3-32 chars of [A-Za-z0-9_-] and not reserved")
            try:
                return self.repo.insert_link(custom_alias, url, now, expiration)
            except DuplicateCodeError:
                raise AliasConflict(f"alias '{custom_alias}' is already taken") from None
        for _ in range(MAX_CODE_ATTEMPTS):
            try:
                return self.repo.insert_link(generate_code(self.settings.code_length), url, now, expiration)
            except DuplicateCodeError:
                continue  # random collision: try a new code
        raise ShortenerError("could not allocate a unique code")

    @staticmethod
    def _parse_expiration(value: object) -> datetime:
        message = ("expires_at must be an RFC 3339 date-time string with seconds, "
                   "Z or a numeric UTC offset, and at most three fractional-second digits")
        if not isinstance(value, str):
            raise ValidationError(message)
        match = _EXPIRATION_FORMAT.fullmatch(value)
        if match is None:
            raise ValidationError(message)
        timestamp_format = "%Y-%m-%dT%H:%M:%S"
        if match.group("fraction") is not None:
            timestamp_format += ".%f"
        try:
            return datetime.strptime(value, timestamp_format + "%z").astimezone(timezone.utc)
        except (ValueError, OverflowError):
            raise ValidationError(message) from None

    @staticmethod
    def resolve_list_scope(
        caller: Optional[_Caller],
        *,
        collection_policy: Optional[Callable[[Optional[_Caller]], Optional[_VisibilityScope]]],
        verified_owner_key: Callable[[_Caller], Optional[_OwnerKey]],
        owner_scope: Callable[[_OwnerKey], Optional[_VisibilityScope]],
        authentication_error: Callable[[], ShortenerError],
        authorization_error: Callable[[], ShortenerError],
    ) -> _VisibilityScope:
        """Resolve visibility before querying the link collection.

        The authentication layer supplies the authenticated caller, or None.
        The server-configured policy returns a storage scope or None to deny;
        only an absent policy permits the ownership fallback. The ownership
        resolver returns a verified storage owner key or None, and the scope
        factory must restrict visibility to that exact owner key. The error
        factories supply the service's standard authentication and denial errors.
        """
        if collection_policy is not None:
            scope = collection_policy(caller)
            if scope is not None:
                return scope
        elif caller is not None:
            owner_key = verified_owner_key(caller)
            if owner_key is not None:
                scope = owner_scope(owner_key)
                if scope is not None:
                    return scope

        if caller is None:
            raise authentication_error()
        raise authorization_error()

    def get_link(self, code: str) -> Link:
        link = self.repo.get_by_code(code)
        if link is None:
            raise NotFound(f"no link with code '{code}'")
        return link

    def get_link_details(self, code: str, base_url: str) -> dict:
        """Return metadata even after the link expires."""
        link = self.get_link(code)
        now = self.clock()
        expires_at = link.expires_at
        details = link.to_dict(base_url)
        details["expires_at"] = (
            expires_at.astimezone(timezone.utc).isoformat().removesuffix("+00:00") + "Z"
            if expires_at is not None else None
        )
        details["expired"] = is_expired(expires_at, now)
        return details

    def resolve(self, code: str, referrer: Optional[str] = None, user_agent: Optional[str] = None,
                client_ip: Optional[str] = None) -> str:
        """Return the target URL and record a click (raw IP is never stored)."""
        return self.resolve_redirect(code, referrer, user_agent, client_ip).target_url

    def resolve_redirect(self, code: str, referrer: Optional[str] = None,
                         user_agent: Optional[str] = None, client_ip: Optional[str] = None) -> Link:
        """Return the resolved link after recording a click for an unexpired redirect."""
        link = self.get_link(code)
        now = self.clock()
        if is_expired(link.expires_at, now):
            raise LinkExpired(f"link '{code}' has expired")
        self.repo.record_click(link.id, _trim(referrer), _trim(user_agent), self._hash_ip(client_ip),
                               now)
        return link

    def get_stats(self, code: str) -> dict:
        link = self.get_link(code)
        stats = self.repo.click_stats(link.id)
        stats["code"] = link.code
        stats["total_clicks"] = link.click_count
        return stats

    def delete_link(self, code: str) -> None:
        if not self.repo.delete(code):
            raise NotFound(f"no link with code '{code}'")

    def _hash_ip(self, ip: Optional[str]) -> Optional[str]:
        if not ip:
            return None
        return hashlib.sha256((self.settings.ip_hash_salt + ip).encode()).hexdigest()[:16]


def _trim(value: Optional[str], limit: int = 512) -> Optional[str]:
    return value[:limit] if value else None
