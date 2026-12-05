from datetime import datetime, timezone
from typing import Iterable, List, Tuple, TypedDict


class LinkListItem(TypedDict):
    code: str
    targetUrl: str
    createdAt: str


class LinkListResponse(TypedDict):
    items: List[LinkListItem]


def _format_created_at(created_at: datetime) -> str:
    if created_at.utcoffset() is None:
        # Naive timestamps from storage represent UTC.
        utc = created_at.replace(tzinfo=timezone.utc)
    else:
        utc = created_at.astimezone(timezone.utc)
    return utc.isoformat()[:-6] + "Z"


def serialize_link_list(
    rows: Iterable[Tuple[str, str, datetime]],
) -> LinkListResponse:
    """Serialize an ordered page of (code, stored URL, creation time) rows."""
    return {
        "items": [
            {
                "code": code,
                "targetUrl": target_url,
                "createdAt": _format_created_at(created_at),
            }
            for code, target_url, created_at in rows
        ]
    }
