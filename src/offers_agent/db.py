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
    message_id     INTEGER,
    company_key    TEXT NOT NULL DEFAULT '',
    title_key      TEXT NOT NULL DEFAULT '',
    possible_duplicate_of INTEGER REFERENCES offers(id),
    repost_of      INTEGER REFERENCES offers(id),
    needs_refresh  INTEGER NOT NULL DEFAULT 0,
    scored_at      TEXT,
    score_attempts INTEGER NOT NULL DEFAULT 0,
    assessment     TEXT,
    raw_score      INTEGER,
    score          INTEGER,
    hourly_min     REAL,
    hourly_max     REAL,
    labels         TEXT NOT NULL DEFAULT '[]',
    summary        TEXT NOT NULL DEFAULT ''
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
    ("offers", "company_key", "TEXT NOT NULL DEFAULT ''"),
    ("offers", "title_key", "TEXT NOT NULL DEFAULT ''"),
    ("offers", "possible_duplicate_of", "INTEGER REFERENCES offers(id)"),
    ("offers", "repost_of", "INTEGER REFERENCES offers(id)"),
    ("offers", "needs_refresh", "INTEGER NOT NULL DEFAULT 0"),
    ("offers", "scored_at", "TEXT"),
    ("offers", "score_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("offers", "assessment", "TEXT"),
    ("offers", "raw_score", "INTEGER"),
    ("offers", "score", "INTEGER"),
    ("offers", "hourly_min", "REAL"),
    ("offers", "hourly_max", "REAL"),
    ("offers", "labels", "TEXT NOT NULL DEFAULT '[]'"),
    ("offers", "summary", "TEXT NOT NULL DEFAULT ''"),
    ("offers", "header_only", "INTEGER NOT NULL DEFAULT 0"),
    ("offers", "gem_at", "TEXT"),
    ("source_state", "consecutive_failures", "INTEGER NOT NULL DEFAULT 0"),
    ("source_state", "last_new_at", "TEXT"),
    ("source_state", "failing_since", "TEXT"),
]


# Without these, the per-cycle queries scan the whole `offers` table (~50 MB with the
# descriptions). On Docker Desktop's Windows bind mount that read runs at a few MB/s:
# one dedup lookup took minutes and the first cycle after a start took over an hour.
INDEXES = [
    "CREATE INDEX IF NOT EXISTS offers_company_key ON offers (company_key)",
    "CREATE INDEX IF NOT EXISTS sightings_offer_id ON sightings (offer_id)",
    # Partial indexes: tiny, they hold only the few rows the poller is waiting on.
    "CREATE INDEX IF NOT EXISTS offers_open ON offers (id)"
    " WHERE filter_reason IS NULL AND notified_at IS NULL",
    "CREATE INDEX IF NOT EXISTS offers_missing_keys ON offers (id)"
    " WHERE company_key = '' OR title_key = ''",
    "CREATE INDEX IF NOT EXISTS offers_needs_refresh ON offers (id) WHERE needs_refresh = 1",
    "CREATE INDEX IF NOT EXISTS offers_scored_at ON offers (scored_at)",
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
    for statement in INDEXES:
        conn.execute(statement)
    conn.commit()
    return conn


def find_offer_id(conn: sqlite3.Connection, source: str, external_id: str) -> int | None:
    row = conn.execute(
        "SELECT offer_id FROM sightings WHERE source = ? AND external_id = ?",
        (source, external_id),
    ).fetchone()
    return row["offer_id"] if row else None


def add_offer(
    conn: sqlite3.Connection,
    offer: Offer,
    *,
    company_key: str = "",
    title_key: str = "",
    possible_duplicate_of: int | None = None,
    repost_of: int | None = None,
) -> tuple[int, bool]:
    """Store an offer and its first sighting.

    Returns (offer_id, created). If this exact source/external_id was stored
    before, nothing is inserted and created is False. Cross-source matching
    happens in `dedup` before this is called; its result comes in as keys/refs.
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
                                status, company_key, title_key, possible_duplicate_of,
                                repost_of, header_only)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                company_key,
                title_key,
                possible_duplicate_of,
                repost_of,
                int(offer.header_only),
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
    conn: sqlite3.Connection,
    source: str,
    *,
    error: str | None = None,
    baselined: bool = False,
    new: int = 0,
) -> None:
    """Remember a poll outcome for health checks.

    An error counts up consecutive failures and remembers when they started, a clean
    poll resets both; `new` > 0 (or a baseline) moves the "last new URL seen" clock used
    to detect a silently broken source.
    """
    now = _now()
    with conn:
        conn.execute(
            """
            INSERT INTO source_state (source, baselined_at, last_poll_at, last_error,
                                      consecutive_failures, last_new_at, failing_since)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source) DO UPDATE SET
                baselined_at = COALESCE(source_state.baselined_at, excluded.baselined_at),
                last_poll_at = excluded.last_poll_at,
                last_error   = excluded.last_error,
                consecutive_failures = CASE WHEN excluded.last_error IS NULL THEN 0
                                       ELSE source_state.consecutive_failures + 1 END,
                failing_since = CASE WHEN excluded.last_error IS NULL THEN NULL
                                ELSE COALESCE(source_state.failing_since,
                                              excluded.failing_since) END,
                last_new_at  = COALESCE(excluded.last_new_at, source_state.last_new_at)
            """,
            (
                source,
                now if baselined else None,
                now,
                error,
                1 if error else 0,
                now if baselined or new > 0 else None,
                now if error else None,
            ),
        )


def source_states(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM source_state ORDER BY source").fetchall()


def activity_since(conn: sqlite3.Connection, since: datetime) -> dict:
    """Counts for the health report: per-source new URLs/offers and overall outcomes."""
    ts = since.isoformat(timespec="seconds")
    per_source: dict[str, dict[str, int]] = {}
    for row in conn.execute(
        "SELECT source, COUNT(*) AS n FROM seen_urls WHERE first_seen_at >= ? GROUP BY source",
        (ts,),
    ):
        per_source.setdefault(row["source"], {})["urls"] = row["n"]
    for row in conn.execute(
        "SELECT source, COUNT(*) AS n FROM sightings WHERE seen_at >= ? GROUP BY source", (ts,)
    ):
        per_source.setdefault(row["source"], {})["offers"] = row["n"]
    totals = conn.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM offers WHERE first_seen_at >= :ts) AS stored,
          (SELECT COUNT(*) FROM sightings WHERE seen_at >= :ts)
            - (SELECT COUNT(*) FROM offers WHERE first_seen_at >= :ts) AS duplicates,
          (SELECT COUNT(*) FROM offers WHERE first_seen_at >= :ts
             AND filter_reason IS NOT NULL AND filter_reason NOT LIKE 'llm:%') AS prefiltered,
          (SELECT COUNT(*) FROM offers WHERE scored_at >= :ts
             AND filter_reason LIKE 'llm:%') AS rule_rejected,
          (SELECT COUNT(*) FROM offers WHERE notified_at >= :ts) AS delivered,
          (SELECT COUNT(*) FROM offers
             WHERE filter_reason IS NULL AND notified_at IS NULL) AS waiting
        """,
        {"ts": ts},
    ).fetchone()
    return {"sources": per_source, **dict(totals)}


def is_header_only(conn: sqlite3.Connection, offer_id: int) -> bool:
    row = conn.execute("SELECT header_only FROM offers WHERE id = ?", (offer_id,)).fetchone()
    return bool(row and row["header_only"])


def set_filter_reason(conn: sqlite3.Connection, offer_id: int, reason: str) -> None:
    with conn:
        conn.execute("UPDATE offers SET filter_reason = ? WHERE id = ?", (reason, offer_id))


def pending_notifications(conn: sqlite3.Connection) -> list[tuple[int, Offer]]:
    """Scored offers that passed filters but were not delivered yet, in discovery order."""
    rows = conn.execute(
        """
        SELECT o.*, s.source, s.external_id
        FROM offers o
        JOIN sightings s ON s.id = (SELECT MIN(id) FROM sightings WHERE offer_id = o.id)
        WHERE o.filter_reason IS NULL AND o.notified_at IS NULL AND o.scored_at IS NOT NULL
        ORDER BY o.id
        """
    ).fetchall()
    return [(row["id"], _row_to_offer(row)) for row in rows]


def pending_scoring(conn: sqlite3.Connection) -> list[tuple[int, int, Offer]]:
    """Unfiltered offers waiting for the LLM: (id, attempts so far, offer)."""
    rows = conn.execute(
        """
        SELECT o.*, s.source, s.external_id
        FROM offers o
        JOIN sightings s ON s.id = (SELECT MIN(id) FROM sightings WHERE offer_id = o.id)
        WHERE o.filter_reason IS NULL AND o.scored_at IS NULL AND o.notified_at IS NULL
        ORDER BY o.id
        """
    ).fetchall()
    return [(row["id"], row["score_attempts"], _row_to_offer(row)) for row in rows]


def save_score(
    conn: sqlite3.Connection,
    offer_id: int,
    *,
    assessment: str | None,
    reject_reason: str | None,
    raw_score: int | None,
    score: int | None,
    hourly_min: float | None,
    hourly_max: float | None,
    labels: list[str],
    summary: str,
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE offers SET scored_at = ?, assessment = ?, filter_reason = ?, raw_score = ?,
                score = ?, hourly_min = ?, hourly_max = ?, labels = ?, summary = ?
            WHERE id = ?
            """,
            (
                _now(), assessment, reject_reason, raw_score, score, hourly_min, hourly_max,
                json.dumps(labels, ensure_ascii=False), summary, offer_id,
            ),
        )


def bump_score_attempts(conn: sqlite3.Connection, offer_id: int) -> None:
    with conn:
        conn.execute(
            "UPDATE offers SET score_attempts = score_attempts + 1 WHERE id = ?", (offer_id,)
        )


def score_info(conn: sqlite3.Connection, offer_id: int) -> dict:
    row = get_offer_row(conn, offer_id)
    return {
        "score": row["score"],
        "raw_score": row["raw_score"],
        "hourly_min": row["hourly_min"],
        "hourly_max": row["hourly_max"],
        "labels": json.loads(row["labels"] or "[]"),
        "summary": row["summary"] or "",
    }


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
        "SELECT id, title, company, url, score FROM offers WHERE status = ?"
        " ORDER BY id DESC LIMIT ?",
        (status, limit),
    ).fetchall()


def top_offers_notified_between(
    conn: sqlite3.Connection, start: datetime, end: datetime, min_score: int
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT id, title, company, url, score FROM offers
        WHERE notified_at >= ? AND notified_at < ? AND score >= ?
        ORDER BY id
        """,
        (start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"), min_score),
    ).fetchall()


def rejected_with_high_fit(
    conn: sqlite3.Connection, since: datetime, min_fit: int, limit: int = 30
) -> list[sqlite3.Row]:
    """LLM-rejected offers the model itself rated highly — for the weekly rule review."""
    return conn.execute(
        """
        SELECT id, title, company, url, raw_score, filter_reason FROM offers
        WHERE filter_reason LIKE 'llm:%' AND raw_score >= ? AND scored_at >= ?
        ORDER BY raw_score DESC, id LIMIT ?
        """,
        (min_fit, since.isoformat(timespec="seconds"), limit),
    ).fetchall()


def gem_candidates(
    conn: sqlite3.Connection, since: datetime, min_hourly: float
) -> list[sqlite3.Row]:
    """Offers rejected by the owner's rules since `since`, with a known B2B rate of at
    least `min_hourly` PLN/h, never sent before — raw material for the daily "gems"."""
    return conn.execute(
        """
        SELECT * FROM offers
        WHERE filter_reason LIKE 'llm:%' AND scored_at >= ? AND hourly_max >= ?
          AND gem_at IS NULL AND notified_at IS NULL
        ORDER BY id
        """,
        (since.isoformat(timespec="seconds"), min_hourly),
    ).fetchall()


def rule_rejected_since(conn: sqlite3.Connection, since: datetime) -> list[sqlite3.Row]:
    """Assessed offers never sent, since `since`: rejected by the owner's rules (after the
    LLM) or still waiting for delivery - both can change when the rules change."""
    return conn.execute(
        """
        SELECT id, company, assessment, filter_reason FROM offers
        WHERE (filter_reason LIKE 'llm:%' OR filter_reason IS NULL)
          AND scored_at >= ? AND notified_at IS NULL AND assessment IS NOT NULL
        ORDER BY id
        """,
        (since.isoformat(timespec="seconds"),),
    ).fetchall()


def offer_with_sighting(conn: sqlite3.Connection, offer_id: int) -> sqlite3.Row:
    """Offer row joined with its first sighting (source, external_id) for _row_to_offer."""
    return conn.execute(
        """
        SELECT o.*, s.source, s.external_id
        FROM offers o
        JOIN sightings s ON s.id = (SELECT MIN(id) FROM sightings WHERE offer_id = o.id)
        WHERE o.id = ?
        """,
        (offer_id,),
    ).fetchone()


def mark_gem(conn: sqlite3.Connection, offer_id: int) -> None:
    with conn:
        conn.execute("UPDATE offers SET gem_at = ? WHERE id = ?", (_now(), offer_id))


def kv_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def kv_delete(conn: sqlite3.Connection, key: str) -> None:
    with conn:
        conn.execute("DELETE FROM kv WHERE key = ?", (key,))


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
        header_only=bool(row["header_only"]) if "header_only" in row.keys() else False,
    )


def add_sighting(conn: sqlite3.Connection, offer_id: int, offer: Offer) -> None:
    """Attach another publication of an already known offer and flag its message
    for a refresh ("also seen on ...")."""
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO sightings (offer_id, source, external_id, url, seen_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (offer_id, offer.source, offer.external_id, offer.url, _now()),
        )
        conn.execute("UPDATE offers SET needs_refresh = 1 WHERE id = ?", (offer_id,))


def offers_by_company_key(
    conn: sqlite3.Connection, company_key: str, since: datetime
) -> list[sqlite3.Row]:
    """Offers of one company with their latest sighting time, newer than `since`."""
    return conn.execute(
        """
        SELECT o.id, o.title_key, MAX(s.seen_at) AS last_seen_at
        FROM offers o JOIN sightings s ON s.offer_id = o.id
        WHERE o.company_key = ?
        GROUP BY o.id
        HAVING last_seen_at >= ?
        ORDER BY o.id
        """,
        (company_key, since.isoformat(timespec="seconds")),
    ).fetchall()


def offers_missing_keys(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, company, title FROM offers WHERE company_key = '' OR title_key = ''"
    ).fetchall()


def set_keys(conn: sqlite3.Connection, offer_id: int, company_key: str, title_key: str) -> None:
    with conn:
        conn.execute(
            "UPDATE offers SET company_key = ?, title_key = ? WHERE id = ?",
            (company_key, title_key, offer_id),
        )


def offers_to_refresh(conn: sqlite3.Connection) -> list[tuple[int, int, Offer]]:
    """Delivered offers whose message should be re-rendered: (id, message_id, offer)."""
    rows = conn.execute(
        """
        SELECT o.*, s.source, s.external_id
        FROM offers o
        JOIN sightings s ON s.id = (SELECT MIN(id) FROM sightings WHERE offer_id = o.id)
        WHERE o.needs_refresh = 1 AND o.message_id IS NOT NULL
        ORDER BY o.id
        """
    ).fetchall()
    return [(row["id"], row["message_id"], _row_to_offer(row)) for row in rows]


def clear_refresh(conn: sqlite3.Connection, offer_id: int) -> None:
    with conn:
        conn.execute("UPDATE offers SET needs_refresh = 0 WHERE id = ?", (offer_id,))


def offer_extras(conn: sqlite3.Connection, offer_id: int) -> dict:
    """Context shown under an offer: other sightings, possible duplicate, repost."""
    offer = get_offer_row(conn, offer_id)
    sightings = conn.execute(
        "SELECT source, url FROM sightings WHERE offer_id = ? ORDER BY id", (offer_id,)
    ).fetchall()
    extras: dict = {"also_seen": [(r["source"], r["url"]) for r in sightings[1:]]}
    if offer["possible_duplicate_of"]:
        ref = get_offer_row(conn, offer["possible_duplicate_of"])
        extras["possible_duplicate"] = (ref["title"], ref["company"], ref["url"])
    if offer["repost_of"]:
        ref = get_offer_row(conn, offer["repost_of"])
        last = status_history(conn, ref["id"])[-1]
        extras["repost"] = (ref["first_seen_at"], ref["status"], last["reason"])
    extras.update(score_info(conn, offer_id))
    return extras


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


# --- feedback loop -----------------------------------------------------------------

SCORE_ADJUST_PREFIX = "score_adjust:"


def score_adjustments(conn: sqlite3.Connection) -> dict[str, int]:
    """Score corrections the owner switched on: main stack -> points."""
    rows = conn.execute(
        "SELECT key, value FROM kv WHERE substr(key, 1, ?) = ?",
        (len(SCORE_ADJUST_PREFIX), SCORE_ADJUST_PREFIX),
    )
    return {r["key"].removeprefix(SCORE_ADJUST_PREFIX): int(r["value"]) for r in rows}


def delivered_since(conn: sqlite3.Connection, since: datetime) -> list[sqlite3.Row]:
    """Offers sent to the owner since `since`, with their first source and skip reason."""
    return conn.execute(
        """
        SELECT o.status, o.score, o.assessment, o.labels, o.header_only, s.source,
               (SELECT reason FROM status_events e
                WHERE e.offer_id = o.id AND e.status = 'skipped'
                ORDER BY e.id DESC LIMIT 1) AS skip_reason
        FROM offers o
        JOIN sightings s ON s.id = (SELECT MIN(id) FROM sightings WHERE offer_id = o.id)
        WHERE o.notified_at >= ?
        ORDER BY o.id
        """,
        (since.isoformat(timespec="seconds"),),
    ).fetchall()


def found_per_source_since(conn: sqlite3.Connection, since: datetime) -> dict[str, int]:
    rows = conn.execute(
        "SELECT source, COUNT(*) AS n FROM sightings WHERE seen_at >= ? GROUP BY source",
        (since.isoformat(timespec="seconds"),),
    )
    return {row["source"]: row["n"] for row in rows}
