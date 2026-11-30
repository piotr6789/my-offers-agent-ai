"""SQLite storage: offers, their sightings on sources and status history."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from offers_agent.models import Offer, OfferStatus, WorkMode

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
    id             INTEGER PRIMARY KEY,
    title          TEXT NOT NULL,
    company        TEXT NOT NULL,
    url            TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    location       TEXT NOT NULL DEFAULT '',
    work_mode      TEXT NOT NULL DEFAULT 'unknown',
    is_foreign     INTEGER NOT NULL DEFAULT 0,
    contract_types TEXT NOT NULL DEFAULT '[]',
    rate_min       REAL,
    rate_max       REAL,
    rate_currency  TEXT,
    rate_unit      TEXT,
    published_at   TEXT,
    first_seen_at  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'new',
    filter_reason  TEXT,
    notified_at    TEXT,
    message_id     INTEGER
);

-- Every offer URL a source has listed, including the silent first-run baseline.
CREATE TABLE IF NOT EXISTS seen_urls (
    source        TEXT NOT NULL,
    url           TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    PRIMARY KEY (source, url)
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_state (
    source       TEXT PRIMARY KEY,
    baselined_at TEXT,
    last_poll_at TEXT,
    last_error   TEXT
);

CREATE TABLE IF NOT EXISTS sightings (
    id          INTEGER PRIMARY KEY,
    offer_id    INTEGER NOT NULL REFERENCES offers(id),
    source      TEXT NOT NULL,
    external_id TEXT NOT NULL,
    url         TEXT NOT NULL,
    seen_at     TEXT NOT NULL,
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS status_events (
    id         INTEGER PRIMARY KEY,
    offer_id   INTEGER NOT NULL REFERENCES offers(id),
    status     TEXT NOT NULL,
    reason     TEXT,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# Columns added after the first schema version: (table, column, definition).
MIGRATIONS = [
    ("offers", "filter_reason", "TEXT"),
    ("offers", "notified_at", "TEXT"),
    ("offers", "message_id", "INTEGER"),
]


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # The poller and the bot are separate processes sharing this file.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    for table, column, definition in MIGRATIONS:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    conn.commit()
    return conn


def find_offer_id(conn: sqlite3.Connection, source: str, external_id: str) -> int | None:
    row = conn.execute(
        "SELECT offer_id FROM sightings WHERE source = ? AND external_id = ?",
        (source, external_id),
    ).fetchone()
    return row["offer_id"] if row else None


def add_offer(conn: sqlite3.Connection, offer: Offer) -> tuple[int, bool]:
    """Store an offer and its first sighting.

    Returns (offer_id, created). If this exact source/external_id was stored
    before, nothing is inserted and created is False. Cross-source duplicate
    detection belongs to the dedup stage, not here.
    """
    existing = find_offer_id(conn, offer.source, offer.external_id)
    if existing is not None:
        return existing, False

    now = _now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO offers (title, company, url, description, location, work_mode,
                                is_foreign, contract_types, rate_min, rate_max,
                                rate_currency, rate_unit, published_at, first_seen_at,
                                status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                offer.title,
                offer.company,
                offer.url,
                offer.description,
                offer.location,
                offer.work_mode,
                int(offer.is_foreign),
                json.dumps(offer.contract_types),
                offer.rate_min,
                offer.rate_max,
                offer.rate_currency,
                offer.rate_unit,
                offer.published_at.isoformat() if offer.published_at else None,
                now,
                OfferStatus.NEW,
            ),
        )
        offer_id = cur.lastrowid
        conn.execute(
            "INSERT INTO sightings (offer_id, source, external_id, url, seen_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (offer_id, offer.source, offer.external_id, offer.url, now),
        )
        conn.execute(
            "INSERT INTO status_events (offer_id, status, created_at) VALUES (?, ?, ?)",
            (offer_id, OfferStatus.NEW, now),
        )
    return offer_id, True


def seen_urls(conn: sqlite3.Connection, source: str) -> set[str]:
    rows = conn.execute("SELECT url FROM seen_urls WHERE source = ?", (source,))
    return {row["url"] for row in rows}


def mark_seen(conn: sqlite3.Connection, source: str, urls: list[str]) -> None:
    now = _now()
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO seen_urls (source, url, first_seen_at) VALUES (?, ?, ?)",
            [(source, url, now) for url in urls],
        )


def is_baselined(conn: sqlite3.Connection, source: str) -> bool:
    row = conn.execute(
        "SELECT baselined_at FROM source_state WHERE source = ?", (source,)
    ).fetchone()
    return bool(row and row["baselined_at"])


def record_poll(
    conn: sqlite3.Connection, source: str, *, error: str | None = None, baselined: bool = False
) -> None:
    now = _now()
    with conn:
        conn.execute(
            """
            INSERT INTO source_state (source, baselined_at, last_poll_at, last_error)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (source) DO UPDATE SET
                baselined_at = COALESCE(source_state.baselined_at, excluded.baselined_at),
                last_poll_at = excluded.last_poll_at,
                last_error   = excluded.last_error
            """,
            (source, now if baselined else None, now, error),
        )


def set_filter_reason(conn: sqlite3.Connection, offer_id: int, reason: str) -> None:
    with conn:
        conn.execute("UPDATE offers SET filter_reason = ? WHERE id = ?", (reason, offer_id))


def pending_notifications(conn: sqlite3.Connection) -> list[tuple[int, Offer]]:
    """Offers that passed filters but were not delivered yet, in discovery order."""
    rows = conn.execute(
        """
        SELECT o.*, s.source, s.external_id
        FROM offers o
        JOIN sightings s ON s.id = (SELECT MIN(id) FROM sightings WHERE offer_id = o.id)
        WHERE o.filter_reason IS NULL AND o.notified_at IS NULL
        ORDER BY o.id
        """
    ).fetchall()
    return [(row["id"], _row_to_offer(row)) for row in rows]


def mark_notified(conn: sqlite3.Connection, offer_id: int, message_id: int) -> None:
    with conn:
        conn.execute(
            "UPDATE offers SET notified_at = ?, message_id = ? WHERE id = ?",
            (_now(), message_id, offer_id),
        )
    set_status(conn, offer_id, OfferStatus.SHOWN)


def get_offer_row(conn: sqlite3.Connection, offer_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()


def status_history(conn: sqlite3.Connection, offer_id: int) -> list[sqlite3.Row]:
    """Status events of an offer, oldest first."""
    return conn.execute(
        "SELECT status, reason FROM status_events WHERE offer_id = ? ORDER BY id", (offer_id,)
    ).fetchall()


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM offers WHERE notified_at IS NOT NULL GROUP BY status"
    )
    return {row["status"]: row["n"] for row in rows}


def offers_with_status(
    conn: sqlite3.Connection, status: OfferStatus, limit: int = 30
) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, title, company, url FROM offers WHERE status = ? ORDER BY id DESC LIMIT ?",
        (status, limit),
    ).fetchall()


def kv_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO kv (key, value) VALUES (?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def _row_to_offer(row: sqlite3.Row) -> Offer:
    return Offer(
        source=row["source"],
        external_id=row["external_id"],
        url=row["url"],
        title=row["title"],
        company=row["company"],
        description=row["description"],
        location=row["location"],
        work_mode=WorkMode(row["work_mode"]),
        is_foreign=bool(row["is_foreign"]),
        contract_types=json.loads(row["contract_types"]),
        rate_min=row["rate_min"],
        rate_max=row["rate_max"],
        rate_currency=row["rate_currency"],
        rate_unit=row["rate_unit"],
        published_at=datetime.fromisoformat(row["published_at"]) if row["published_at"] else None,
    )


def set_status(
    conn: sqlite3.Connection, offer_id: int, status: OfferStatus, reason: str | None = None
) -> None:
    with conn:
        conn.execute("UPDATE offers SET status = ? WHERE id = ?", (status, offer_id))
        conn.execute(
            "INSERT INTO status_events (offer_id, status, reason, created_at)"
            " VALUES (?, ?, ?, ?)",
            (offer_id, status, reason, _now()),
        )
