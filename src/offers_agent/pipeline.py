"""One polling cycle: discover → fetch new offers → store → filter → deliver."""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from offers_agent import db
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
    filtered: int = 0
    failed: int = 0


def poll_source(conn: sqlite3.Connection, source: Source) -> PollStats:
    stats = PollStats(source.name)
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
        if offer is None:
            continue
        offer_id, created = db.add_offer(conn, offer)
        if not created:
            continue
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
        sent += 1
    return sent
