"""SQLite persistence with forward-only, versioned migrations."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from .errors import DuplicateCodeError
from .models import Link

MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE links (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        code        TEXT    NOT NULL UNIQUE,
        target_url  TEXT    NOT NULL,
        created_at  TEXT    NOT NULL,
        click_count INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE clicks (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        link_id     INTEGER NOT NULL REFERENCES links(id) ON DELETE CASCADE,
        clicked_at  TEXT    NOT NULL,
        referrer    TEXT,
        user_agent  TEXT,
        ip_hash     TEXT
    );
    CREATE INDEX idx_clicks_link_time ON clicks(link_id, clicked_at);
    """,
    # 2: optional link expiry (additive and nullable: online, backward compatible)
    """
    ALTER TABLE links ADD COLUMN expires_at TEXT;
    """,
    # 3: legacy links remain unowned and cannot appear in scoped listings.
    """
    ALTER TABLE links ADD COLUMN owner_id TEXT COLLATE BINARY;
    CREATE INDEX idx_links_owner_created_code
        ON links(owner_id, created_at DESC, code COLLATE BINARY ASC);
    """,
]


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _require_owner_id(owner_id: str) -> None:
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise PermissionError("An authorized owner scope is required")


@dataclass(frozen=True)
class LinkListItem:
    code: str
    target_url: str
    created_at: datetime


class LinkRepository:
    """Thread-safe repository. One connection guarded by a lock keeps it simple;
    swap for a pooled Postgres repository behind the same interface to scale."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self.migrate()

    # -- schema -------------------------------------------------------------
    def schema_version(self) -> int:
        return self._conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self) -> None:
        with self._lock:
            current = self.schema_version()
            for version, script in enumerate(MIGRATIONS, start=1):
                if version <= current:
                    continue
                self._conn.executescript("BEGIN;" + script + f"PRAGMA user_version = {version};COMMIT;")

    # -- links --------------------------------------------------------------
    def _row_to_link(self, row: sqlite3.Row) -> Link:
        expiry_ts = row["expires_at"]
        return Link(
            id=row["id"],
            code=row["code"],
            target_url=row["target_url"],
            created_at=_parse_ts(row["created_at"]),
            click_count=row["click_count"],
            expires_at=_parse_ts(expiry_ts) if expiry_ts is not None else None,
        )

    def insert_link(self, code: str, target_url: str, created_at: datetime,
                    expires_at: Optional[datetime] = None, *, owner_id: Optional[str] = None) -> Link:
        """Set owner_id only from a trusted, authenticated principal."""
        if owner_id is not None:
            _require_owner_id(owner_id)
            # Scoped rows use fixed-width UTC timestamps so text comparisons
            # preserve chronological order and microsecond precision.
            created_at = _as_utc(created_at)
            expires_at = _as_utc(expires_at) if expires_at is not None else None
            created_ts = created_at.isoformat(timespec="microseconds")
            expiry_ts = expires_at.isoformat(timespec="microseconds") if expires_at is not None else None
        else:
            created_ts = created_at.isoformat()
            expiry_ts = expires_at.isoformat() if expires_at is not None else None
        try:
            with self._lock, self._conn:
                cur = self._conn.execute(
                    "INSERT INTO links (code, target_url, created_at, expires_at, owner_id) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (code, target_url, created_ts, expiry_ts, owner_id),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateCodeError(code) from exc
        return Link(id=cur.lastrowid, code=code, target_url=target_url, created_at=created_at,
                    expires_at=expires_at)

    def list_links(self, *, owner_id: str, limit: int = 20, offset: int = 0) -> list[LinkListItem]:
        """List live links for an owner scope established by the authorization layer.

        The caller must supply the authenticated owner's ID, never a request-supplied ID.
        """
        _require_owner_id(owner_id)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        if type(offset) is not int or not 0 <= offset <= 2147483647:
            raise ValueError("offset must be an integer between 0 and 2147483647")

        # The owner equality constrains the first index key; the remaining keys
        # supply the requested order without a separate sort (BINARY puts A before a).
        # Expiry is a residual filter: expired rows do not count toward the page.
        with self._lock:
            now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            rows = self._conn.execute(
                "SELECT code, target_url, created_at FROM links "
                "WHERE owner_id = ? AND (expires_at IS NULL OR expires_at > ?) "
                "ORDER BY created_at DESC, code COLLATE BINARY ASC LIMIT ? OFFSET ?",
                (owner_id, now, limit, offset),
            ).fetchall()
        return [
            LinkListItem(code=row["code"], target_url=row["target_url"], created_at=_parse_ts(row["created_at"]))
            for row in rows
        ]

    def get_by_code(self, code: str) -> Optional[Link]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM links WHERE code = ?", (code,)).fetchone()
        return self._row_to_link(row) if row else None

    def delete(self, code: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM links WHERE code = ?", (code,))
        return cur.rowcount > 0

    # -- analytics ----------------------------------------------------------
    def record_click(self, link_id: int, referrer: Optional[str], user_agent: Optional[str],
                     ip_hash: Optional[str], clicked_at: Optional[datetime] = None) -> None:
        ts = (clicked_at or datetime.now(timezone.utc)).isoformat()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO clicks (link_id, clicked_at, referrer, user_agent, ip_hash) VALUES (?, ?, ?, ?, ?)",
                (link_id, ts, referrer, user_agent, ip_hash),
            )
            self._conn.execute("UPDATE links SET click_count = click_count + 1 WHERE id = ?", (link_id,))

    def click_stats(self, link_id: int, top_n: int = 5) -> dict:
        with self._lock:
            by_day = self._conn.execute(
                "SELECT substr(clicked_at, 1, 10) AS day, COUNT(*) AS n FROM clicks "
                "WHERE link_id = ? GROUP BY day ORDER BY day",
                (link_id,),
            ).fetchall()
            referrers = self._conn.execute(
                "SELECT COALESCE(referrer, '(direct)') AS ref, COUNT(*) AS n FROM clicks "
                "WHERE link_id = ? GROUP BY ref ORDER BY n DESC, ref LIMIT ?",
                (link_id, top_n),
            ).fetchall()
            uniques = self._conn.execute(
                "SELECT COUNT(DISTINCT ip_hash) FROM clicks WHERE link_id = ?", (link_id,)
            ).fetchone()[0]
        return {
            "clicks_by_day": {r["day"]: r["n"] for r in by_day},
            "top_referrers": [{"referrer": r["ref"], "clicks": r["n"]} for r in referrers],
            "unique_visitors": uniques,
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
