"""SQLite storage: offers, their sightings on sources and status history."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from offers_agent.models import Offer, OfferStatus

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
    status         TEXT NOT NULL DEFAULT 'new'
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


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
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
