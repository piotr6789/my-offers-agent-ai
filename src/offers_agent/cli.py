"""Command line entry point: `offers-agent <command>`."""

import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from html import escape

import httpx

from offers_agent import bot, db, feedback, gems, health, quiet
from offers_agent.config import ConfigError, load_settings
from offers_agent.http import PoliteClient
from offers_agent.models import OfferStatus
from offers_agent.notify.format import format_offer
from offers_agent.notify.telegram import TelegramClient, TelegramError
from offers_agent.pipeline import (
    backfill_keys,
    deliver_pending,
    poll_source,
    reconsider_rejected,
    refresh_messages,
    score_pending,
)
from offers_agent.rates import exchange_rates
from offers_agent.scoring import Scorer
from offers_agent.sources import ALL_SOURCES, EMAIL_SOURCES, build_sources, source_names

log = logging.getLogger("offers_agent")


def cmd_init_db(args: argparse.Namespace) -> int:
    settings = load_settings()
    db.connect(settings.db_path).close()
    print(f"Database ready: {settings.db_path}")
    return 0


def cmd_check_telegram(args: argparse.Namespace) -> int:
    settings = load_settings()
    settings.require("telegram_bot_token", "telegram_chat_id")
    client = TelegramClient(settings.telegram_bot_token, settings.telegram_chat_id)
    try:
        me = client.get_me()
        client.send_message(
            f"✅ Połączenie działa. Bot: @{me['username']}",
            silent=args.silent,
        )
    finally:
        client.close()
    print(f"Test message sent via @{me['username']}")
    return 0


def make_scorer(settings):
    """Claude scorer when an API key is configured, otherwise None (offers go unscored)."""
    if not settings.anthropic_api_key:
        log.warning("ANTHROPIC_API_KEY not set: offers are delivered without LLM scoring")
        return None
    if not settings.profile_path.exists():
        raise ConfigError(f"Candidate profile not found: {settings.profile_path}")
    return Scorer(settings.anthropic_api_key, settings.profile_path, settings.anthropic_model)


REVIEW_KEY = "weekly_review_sent_at"
REVIEW_EVERY = timedelta(days=7)
REVIEW_MIN_FIT = 70


def _weekly_review(conn, telegram: TelegramClient) -> None:
    """Once a week: rejected offers the model rated highly, to check the rules."""
    if quiet.is_quiet():
        return
    now = datetime.now(UTC)
    last = db.kv_get(conn, REVIEW_KEY)
    if last is None:
        # Start counting from the first run instead of reviewing everything at once.
        db.kv_set(conn, REVIEW_KEY, now.isoformat())
        return
    since = datetime.fromisoformat(last)
    if now - since < REVIEW_EVERY:
        return
    rows = db.rejected_with_high_fit(conn, since, REVIEW_MIN_FIT)
    lines = [f"🧐 <b>Przegląd tygodnia: odrzucone przez reguły, a model ocenił na {REVIEW_MIN_FIT}+</b>"]
    if rows:
        lines += [
            f'• {r["raw_score"]} — <a href="{escape(r["url"], quote=True)}">{escape(r["title"])}</a>'
            f' ({escape(r["company"])}) — {escape(r["filter_reason"].removeprefix("llm: "))}'
            for r in rows
        ]
        lines.append("Jeśli któraś powinna była przyjść, daj znać — poprawimy reguły.")
    else:
        lines.append("Brak — reguły niczego wartościowego nie wycięły.")
    telegram.send_message("\n".join(lines), silent=True)
    report, buttons = feedback.build_report(conn, now)
    telegram.send_message(report, silent=True, buttons=buttons)
    db.kv_set(conn, REVIEW_KEY, now.isoformat())


DIGEST_KEY = "morning_digest_window_end"


def _morning_digest(conn, telegram: TelegramClient) -> None:
    """After quiet hours, ring once for the 80+ offers that arrived silently at night."""
    if quiet.is_quiet():
        return
    start, end = quiet.last_quiet_window()
    if db.kv_get(conn, DIGEST_KEY) == end.isoformat():
        return
    top = db.top_offers_notified_between(conn, start, end, quiet.SOUND_THRESHOLD)
    if top:
        lines = [f"🔔 <b>W nocy przyszło {len(top)} ofert 80+</b>"]
        lines += [
            f'• {r["score"]} — <a href="{escape(r["url"], quote=True)}">{escape(r["title"])}</a>'
            f' ({escape(r["company"])})'
            for r in top
        ]
        telegram.send_message("\n".join(lines), silent=False)
    db.kv_set(conn, DIGEST_KEY, end.isoformat())


def _poll_one(conn, source, rates) -> None:
    try:
        stats = poll_source(conn, source, rates)
    except Exception as exc:
        # One broken source (network or a changed page layout) must not stop the
        # others; repeated failures raise a health alert.
        log.error(
            "%s: poll failed: %s", source.name, exc,
            exc_info=not isinstance(exc, httpx.HTTPError),
        )
        db.record_poll(conn, source.name, error=f"{type(exc).__name__}: {exc}")
        return
    log.info("%s", stats)


def _poll_in_worker(db_path, source, rates) -> None:
    """Poll one source on its own database connection (SQLite handles are per thread)."""
    conn = db.connect(db_path)
    try:
        _poll_one(conn, source, rates)
    finally:
        conn.close()


def is_due(conn, source, now: datetime | None = None) -> bool:
    """False for a once-a-day source that already ran today or whose hour has not come."""
    if source.daily_at is None:
        return True
    local = (now or datetime.now(UTC)).astimezone(quiet.WARSAW)
    key = f"daily_poll:{source.name}"
    return local.time() >= source.daily_at and db.kv_get(conn, key) != local.date().isoformat()


def _mark_daily_attempt(conn, source, now: datetime | None = None) -> None:
    if source.daily_at is not None:
        local = (now or datetime.now(UTC)).astimezone(quiet.WARSAW)
        # Recorded even when the poll fails: a blocked site is not hammered every cycle.
        db.kv_set(conn, f"daily_poll:{source.name}", local.date().isoformat())


def poll_sources(conn, sources, rates, db_path, now: datetime | None = None) -> None:
    """Poll all sources; independent sites run in parallel threads.

    Fetching is limited by the polite per-host delay, so a slow catch-up on one site
    (e.g. after downtime) must not make the others wait. Each site still gets at most
    one request per delay. E-mail sources share one mailbox and the caller's
    connection, so they run afterwards in the calling thread.
    """
    due = [s for s in sources if is_due(conn, s, now)]
    for source in due:
        _mark_daily_attempt(conn, source, now)
    sources = due
    parallel = [s for s in sources if s.thread_safe]
    serial = [s for s in sources if not s.thread_safe]
    if len(parallel) > 1:
        # Idempotent bookkeeping done once here instead of in every worker.
        backfill_keys(conn)
        with ThreadPoolExecutor(max_workers=len(parallel), thread_name_prefix="poll") as pool:
            for future in [pool.submit(_poll_in_worker, db_path, s, rates) for s in parallel]:
                future.result()
    else:
        serial = sources
    for source in serial:
        _poll_one(conn, source, rates)


def _run_cycle(conn, sources, telegram: TelegramClient | None, scorer, settings) -> None:
    rates = exchange_rates(conn)
    poll_sources(conn, sources, rates, settings.db_path)
    if telegram is None:
        return
    max_calls = settings.max_llm_calls_per_day
    score_stats = score_pending(conn, scorer.assess if scorer else None, rates, max_calls)
    log.info("%s", score_stats)
    released = reconsider_rejected(conn, rates)
    if released:
        log.info("released %d earlier rejected offer(s) after re-checking the rules", released)

    def send(offer_id: int, offer) -> int:
        extras = db.offer_extras(conn, offer_id)
        return telegram.send_message(
            format_offer(offer, extras),
            silent=not quiet.should_ring(extras.get("score")),
            buttons=bot.keyboard_for(offer_id, OfferStatus.SHOWN),
        )

    def edit(offer_id: int, message_id: int, offer) -> None:
        status, reason = bot.effective_statuses(conn, offer_id)[-1]
        telegram.edit_text(
            message_id,
            format_offer(offer, db.offer_extras(conn, offer_id)),
            buttons=bot.keyboard_for(offer_id, status, reason),
        )

    try:
        sent = deliver_pending(conn, send)
        refreshed = refresh_messages(conn, edit)
        _morning_digest(conn, telegram)
        _weekly_review(conn, telegram)
    except TelegramError as exc:
        # Undelivered offers stay pending and are retried next cycle.
        log.error("Telegram delivery failed: %s", exc)
        return
    log.info("delivered %d offer(s), refreshed %d message(s)", sent, refreshed)
    _health_checks(conn, sources, telegram, score_stats if scorer else None, settings)


def _send_gems(conn, telegram: TelegramClient, picked) -> None:
    """Each gem as its own silent offer message with the usual status buttons."""
    for gem in picked:
        offer = db._row_to_offer(db.offer_with_sighting(conn, gem.offer_id))
        extras = db.offer_extras(conn, gem.offer_id)
        extras["score"] = extras.get("raw_score")  # rejected offers have no final score
        text = gems.header(gem) + "\n" + format_offer(offer, extras)
        message_id = telegram.send_message(
            text, silent=True, buttons=bot.keyboard_for(gem.offer_id, OfferStatus.SHOWN)
        )
        db.mark_notified(conn, gem.offer_id, message_id)
        db.mark_gem(conn, gem.offer_id)


def _notifier(telegram: TelegramClient):
    def notify(text: str, silent: bool) -> None:
        telegram.send_message(text, silent=silent)

    return notify


def _health_checks(conn, sources, telegram: TelegramClient, score_stats, settings) -> None:
    """Alerts and the daily report; a failure here must not affect offer delivery."""
    notify = _notifier(telegram)
    names = [source.name for source in sources]
    try:
        health.check_sources(conn, notify, names)
        if score_stats is not None:
            health.check_llm(
                conn,
                notify,
                score_stats,
                settings.llm_monthly_budget_usd,
                settings.max_llm_calls_per_day,
            )
        if health.report_due(conn):
            picked = gems.select_gems(conn)
            health.daily_report(
                conn,
                notify,
                health.ReportContext(names, settings.llm_monthly_budget_usd),
                extra_lines=gems.report_lines(picked),
            )
            _send_gems(conn, telegram, picked)
    except TelegramError as exc:
        log.error("health notification failed: %s", exc)


SLEEP_STEP_SECONDS = 30


def sleep_until(deadline: float, step: float = SLEEP_STEP_SECONDS) -> None:
    """Wait until a wall-clock deadline (time.time()) in short steps.

    A single long time.sleep() is measured on a clock that stops while the PC sleeps or
    hibernates, so after waking up the agent would keep waiting for the rest of the
    interval. Checking the wall clock every `step` seconds resumes it right away.
    """
    while (remaining := deadline - time.time()) > 0:
        time.sleep(min(remaining, step))


def cmd_poll(args: argparse.Namespace) -> int:
    settings = load_settings()
    telegram = None
    if not args.no_notify:
        settings.require("telegram_bot_token", "telegram_chat_id")
        telegram = TelegramClient(settings.telegram_bot_token, settings.telegram_chat_id)
    # --no-notify stores offers only: no Telegram and no (paid) LLM scoring.
    scorer = make_scorer(settings) if telegram else None
    names = args.source or source_names(settings)
    client = PoliteClient(delay=args.delay)
    conn = db.connect(settings.db_path)
    if args.loop:
        health.poller_started(conn)
    sources = build_sources(names, settings, client, conn)
    if not settings.email_alerts_enabled:
        log.warning("GMAIL_ADDRESS / GMAIL_APP_PASSWORD not set: e-mail alerts are skipped")
    if scorer is not None:
        scorer.on_usage = lambda model, usage: health.record_llm_usage(conn, model, usage)
    notify = _notifier(telegram) if telegram else None

    def cycle() -> None:
        _run_cycle(conn, sources, telegram, scorer, settings)

    try:
        while True:
            if not args.loop:
                cycle()
                return 0
            error = None
            try:
                cycle()
            except Exception as exc:
                # A 24/7 loop must survive unexpected errors; next cycle starts fresh.
                log.exception("cycle failed")
                error = f"{type(exc).__name__}: {exc}"
            try:
                health.cycle_finished(conn, notify, args.interval, error)
            except Exception:
                log.exception("health bookkeeping failed")
            log.info("next cycle in %d min", args.interval)
            sleep_until(time.time() + args.interval * 60)
    finally:
        conn.close()
        client.close()
        if telegram:
            telegram.close()


def cmd_bot(args: argparse.Namespace) -> int:
    settings = load_settings()
    settings.require("telegram_bot_token", "telegram_chat_id")
    telegram = TelegramClient(settings.telegram_bot_token, settings.telegram_chat_id)
    conn = db.connect(settings.db_path)
    try:
        bot.run(conn, telegram)
    finally:
        conn.close()
        telegram.close()
    return 0


def cmd_metrics(args: argparse.Namespace) -> int:
    """Serve Prometheus metrics read from the database (for the monitoring hub)."""
    from offers_agent import metrics

    metrics.serve(load_settings().db_path, args.port)
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    """Exit 0 when the poller finished a cycle recently (Docker healthcheck), else 1."""
    settings = load_settings()
    conn = db.connect(settings.db_path)
    try:
        if args.report:
            names = source_names(settings)
            print(health.build_report(
                conn, health.ReportContext(names, settings.llm_monthly_budget_usd)
            ))
        stalled = health.poller_stalled(conn)
    finally:
        conn.close()
    if stalled is not None:
        print(f"poller silent for {int(stalled.total_seconds() // 60)} min", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(prog="offers-agent")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="create the SQLite database").set_defaults(func=cmd_init_db)

    tg = sub.add_parser("check-telegram", help="send a test message to the owner")
    tg.add_argument("--silent", action="store_true", help="send without sound")
    tg.set_defaults(func=cmd_check_telegram)

    poll = sub.add_parser("poll", help="fetch new offers and deliver them to Telegram")
    poll.add_argument(
        "--source", action="append", choices=sorted([*ALL_SOURCES, *EMAIL_SOURCES]), help="limit to a source"
    )
    poll.add_argument("--no-notify", action="store_true", help="store only, send nothing")
    poll.add_argument("--loop", action="store_true", help="repeat forever")
    poll.add_argument("--interval", type=int, default=15, help="minutes between cycles")
    poll.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    poll.set_defaults(func=cmd_poll)

    sub.add_parser("bot", help="handle Telegram buttons and commands").set_defaults(func=cmd_bot)

    mt = sub.add_parser("metrics", help="serve Prometheus metrics read from the database")
    mt.add_argument("--port", type=int, default=9101, help="port of /metrics")
    mt.set_defaults(func=cmd_metrics)

    hc = sub.add_parser("health", help="exit 1 if the poller stopped finishing cycles")
    hc.add_argument("--report", action="store_true", help="also print the status report")
    hc.set_defaults(func=cmd_health)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, TelegramError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
