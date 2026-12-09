"""One polling cycle: discover → fetch new → dedup → store → pre-filter → score → deliver."""

import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anthropic
import httpx

from offers_agent import db, dedup
from offers_agent.filters import reject_reason
from offers_agent.models import Offer
from offers_agent.scoring import Assessment, apply_rules, verdict_json
from offers_agent.sources import Source
from offers_agent.top_companies import top_company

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


def poll_source(
    conn: sqlite3.Connection, source: Source, rates: dict[str, float] | None = None
) -> PollStats:
    stats = PollStats(source.name)
    backfill_keys(conn)
    urls = list(dict.fromkeys(source.discover()))  # sitemaps may repeat URLs
    stats.listed = len(urls)
    if not urls and source.empty_listing_is_error:
        # A board never has zero offers: the page layout or sitemap probably changed.
        db.record_poll(conn, source.name, error="listing returned no offers")
        return stats

    if not db.is_baselined(conn, source.name) and source.baseline_on_first_run:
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
        if (
            match and match.kind == "duplicate"
            and not offer.header_only and db.is_header_only(conn, match.offer_id)
        ):
            # The known copy came from an alert header only; this one has a description,
            # so it is stored and scored on its own, linked as a possible duplicate.
            match = dedup.Match("possible", match.offer_id, match.score)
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
        reason = reject_reason(offer, rates)
        if reason:
            db.set_filter_reason(conn, offer_id, reason)
            stats.filtered += 1

    error = None
    if new_urls and stats.fetched == 0:
        error = f"all {stats.failed} offer fetches failed"
    # Sources without a baseline (e-mail alerts) start their health clock here.
    first_poll = not db.is_baselined(conn, source.name)
    db.record_poll(conn, source.name, error=error, new=stats.fetched, baselined=first_poll)
    source.poll_finished()
    return stats


MAX_SCORE_ATTEMPTS = 3
DAILY_CALLS_KEY = "llm_calls_{date}"


@dataclass
class ScoreStats:
    scored: int = 0
    rejected: int = 0
    unscored: int = 0
    deferred: int = 0
    api_errors: int = 0
    capped: int = 0
    # Set when the API refuses every call (no credits, bad key): scoring stops for the
    # cycle and offers keep waiting instead of going out unscored.
    blocking_error: str | None = None

    @property
    def assessed(self) -> int:
        return self.scored + self.rejected


def is_blocking(exc: anthropic.APIError) -> bool:
    """Errors that no retry fixes: invalid key, no permission, empty credit balance."""
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return True
    return "credit balance" in str(exc).lower()


def score_pending(
    conn: sqlite3.Connection,
    assess: Callable[[Offer], Assessment | None] | None,
    rates: dict[str, float],
    max_calls_per_day: int = 1000,
) -> ScoreStats:
    """Run the LLM on offers waiting for scoring and store the verdicts.

    `assess=None` (no API key) delivers offers unscored. API failures leave the
    offer pending; after MAX_SCORE_ATTEMPTS it is delivered unscored so the owner
    never loses an offer because of the model.
    """
    stats = ScoreStats()
    calls_key = DAILY_CALLS_KEY.format(date=datetime.now(UTC).date().isoformat())
    calls = int(db.kv_get(conn, calls_key) or 0)
    adjustments = db.score_adjustments(conn)
    for offer_id, attempts, offer in db.pending_scoring(conn):
        assessment = None
        if assess is not None:
            if calls >= max_calls_per_day:
                stats.deferred += 1
                stats.capped += 1
                continue
            try:
                calls += 1
                db.kv_set(conn, calls_key, str(calls))
                assessment = assess(offer)
            except anthropic.APIError as exc:
                log.warning("scoring failed for offer %d: %s", offer_id, exc)
                stats.api_errors += 1
                if is_blocking(exc):
                    stats.blocking_error = str(exc)
                    stats.deferred += 1
                    break
                db.bump_score_attempts(conn, offer_id)
                if attempts + 1 < MAX_SCORE_ATTEMPTS:
                    stats.deferred += 1
                    continue
        verdict = apply_rules(assessment, offer, rates, adjustments)
        db.save_score(
            conn,
            offer_id,
            assessment=verdict_json(assessment),
            reject_reason=f"llm: {verdict.reject_reason}" if verdict.reject_reason else None,
            raw_score=verdict.raw_score,
            score=verdict.score,
            hourly_min=verdict.hourly_min,
            hourly_max=verdict.hourly_max,
            labels=verdict.labels,
            summary=verdict.summary,
        )
        if assessment is None:
            stats.unscored += 1
        elif verdict.reject_reason:
            stats.rejected += 1
        else:
            stats.scored += 1
    return stats


RECONSIDER_LOOKBACK = timedelta(days=7)


def reconsider_rejected(
    conn: sqlite3.Connection, rates: dict[str, float], now: datetime | None = None
) -> int:
    """Re-apply the rules to recently assessed offers that were not sent yet.

    The stored assessment is reused (no LLM call), so offers rejected before the rules
    changed (e.g. full time became acceptable) or before a company joined the top list
    are delivered if they now pass, and offers still waiting for delivery are withdrawn
    if a stricter rule now rejects them. Returns how many offers were released.
    """
    since = (now or datetime.now(UTC)) - RECONSIDER_LOOKBACK
    released = withdrawn = 0
    for row in db.rule_rejected_since(conn, since):
        data = json.loads(row["assessment"])
        # Assessments made before these fields existed.
        data.setdefault("main_stack", "other")
        data.setdefault("has_frontend_framework", False)
        data.setdefault("uses_azure", False)
        data.setdefault("python_centric", False)
        assessment = Assessment.model_validate(data)
        offer = db._row_to_offer(db.offer_with_sighting(conn, row["id"]))
        verdict = apply_rules(assessment, offer, rates, db.score_adjustments(conn))
        was_rejected = row["filter_reason"] is not None
        if bool(verdict.reject_reason) == was_rejected:
            continue  # nothing changed
        db.save_score(
            conn,
            row["id"],
            assessment=row["assessment"],
            reject_reason=f"llm: {verdict.reject_reason}" if verdict.reject_reason else None,
            raw_score=verdict.raw_score,
            score=verdict.score,
            hourly_min=verdict.hourly_min,
            hourly_max=verdict.hourly_max,
            labels=verdict.labels,
            summary=verdict.summary,
        )
        if verdict.reject_reason:
            withdrawn += 1
        else:
            released += 1
    if withdrawn:
        log.info("withdrew %d waiting offer(s) that the current rules reject", withdrawn)
    return released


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
