"""One polling cycle: discover → fetch new offers → store → filter → deliver."""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from offers_agent import db, dedup
from offers_agent.filters import reject_reason
from offers_agent.models import Offer
from offers_agent.sources import Source

log = logging.getLogger(__name__)

# Upper bound of offer pages fetched per source and cycle; the rest stays unseen
# and is picked up next cycle, which keeps request bursts small after downtime.
MAX_NEW_PER_CYCLE = 300


@dataclass
class PollStats:
    source: str
    listed: int = 0
    baselined: int = 0
    fetched: int = 0
    stored: int = 0
    duplicates: int = 0
    filtered: int = 0
    failed: int = 0


def backfill_keys(conn: sqlite3.Connection) -> None:
    """Compute dedup keys for offers stored before deduplication existed."""
    for row in db.offers_missing_keys(conn):
        db.set_keys(conn, row["id"], dedup.company_key(row["company"]), dedup.title_key(row["title"]))


def poll_source(conn: sqlite3.Connection, source: Source) -> PollStats:
    stats = PollStats(source.name)
    backfill_keys(conn)
    urls = list(dict.fromkeys(source.discover()))  # sitemaps may repeat URLs
    stats.listed = len(urls)

    if not db.is_baselined(conn, source.name):
        # First run: remember everything currently listed without delivering it.
        db.mark_seen(conn, source.name, urls)
        db.record_poll(conn, source.name, baselined=True)
        stats.baselined = len(urls)
        return stats

    seen = db.seen_urls(conn, source.name)
    new_urls = [u for u in urls if u not in seen][:MAX_NEW_PER_CYCLE]
    for url in new_urls:
        try:
            offer = source.fetch(url)
        except httpx.HTTPError as exc:
            # Leave it unseen so the next cycle retries.
            log.warning("%s: fetch failed for %s: %s", source.name, url, exc)
            stats.failed += 1
            continue
        stats.fetched += 1
        db.mark_seen(conn, source.name, [url])
        if offer is None or db.find_offer_id(conn, offer.source, offer.external_id):
            continue
        match = dedup.find_match(conn, offer)
        if match and match.kind == "duplicate":
            db.add_sighting(conn, match.offer_id, offer)
            stats.duplicates += 1
            continue
        offer_id, _ = db.add_offer(
            conn,
            offer,
            company_key=dedup.company_key(offer.company),
            title_key=dedup.title_key(offer.title),
            possible_duplicate_of=match.offer_id if match and match.kind == "possible" else None,
            repost_of=match.offer_id if match and match.kind == "repost" else None,
        )
        stats.stored += 1
        reason = reject_reason(offer)
        if reason:
            db.set_filter_reason(conn, offer_id, reason)
            stats.filtered += 1

    db.record_poll(conn, source.name)
    return stats


def deliver_pending(conn: sqlite3.Connection, send: Callable[[int, Offer], int]) -> int:
    """Send undelivered offers in discovery order; returns how many were sent.

    `send(offer_id, offer)` delivers one offer and returns its Telegram message id.
    """
    sent = 0
    for offer_id, offer in db.pending_notifications(conn):
        message_id = send(offer_id, offer)
        db.mark_notified(conn, offer_id, message_id)
        db.clear_refresh(conn, offer_id)
        sent += 1
    return sent


def refresh_messages(
    conn: sqlite3.Connection, edit: Callable[[int, int, Offer], None]
) -> int:
    """Re-render delivered messages whose offer gained new sightings.

    `edit(offer_id, message_id, offer)` replaces the message text in Telegram.
    """
    refreshed = 0
    for offer_id, message_id, offer in db.offers_to_refresh(conn):
        edit(offer_id, message_id, offer)
        db.clear_refresh(conn, offer_id)
        refreshed += 1
    return refreshed
