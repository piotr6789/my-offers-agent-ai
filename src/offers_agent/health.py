"""Health monitoring: failure alerts, LLM cost tracking, daily report, watchdog.

Alerts are stateful: an alert is sent once when a problem starts (with sound outside
quiet hours) and a short "resolved" message follows when it clears, so a broken source
does not spam a message every cycle. Open alerts live in the `kv` table as
`alert:<key>` → opened-at timestamp.

The poller (`offers-agent poll --loop`) runs the checks after every cycle. The bot
process runs the watchdog, because a dead or stuck poller cannot report itself.
"""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape

from offers_agent import db, quiet
from offers_agent.sources.email_alerts import EMAIL_SOURCES

log = logging.getLogger(__name__)

# notify(text, silent) sends a Telegram message.
Notify = Callable[[str, bool], object]

ALERT_PREFIX = "alert:"

# A source is reported after this many failed polls in a row (~45 min at 15 min).
SOURCE_FAIL_THRESHOLD = 3
# Sources that go down for a while and come back on their own (offers still arrive) are
# reported only after failing without a single successful poll for this long.
FAIL_GRACE = {
    "czyjesteldorado": timedelta(hours=6),
}
# No new offer URL for this long probably means the site changed silently.
STALE_AFTER = {
    "justjoin": timedelta(hours=12),
    "nofluffjobs": timedelta(hours=24),
}
DEFAULT_STALE_AFTER = timedelta(hours=72)
# While a source stays without new offers, the owner is reminded this often.
STALE_REPEAT = timedelta(hours=72)

CYCLE_FAIL_THRESHOLD = 3
LLM_FAIL_THRESHOLD = 3
BUDGET_WARN_SHARE = 0.8

LAST_CYCLE_KEY = "last_cycle_at"
STARTED_KEY = "poller_started_at"
INTERVAL_KEY = "poll_interval_min"
CYCLE_FAILS_KEY = "cycle_failures"
LLM_FAILS_KEY = "llm_failing_cycles"
REPORT_KEY = "daily_report_date"
REPORT_HOUR = 9  # Warsaw time, after the quiet hours and the morning digest

# USD per million tokens: input, output. Cache writes cost 1.25x input, reads 0.1x.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
}


# --- generic alert state ---------------------------------------------------------

def _now() -> datetime:
    return datetime.now(UTC)


def open_alerts(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT key FROM kv WHERE key LIKE ?", (ALERT_PREFIX + "%",))
    return [row["key"].removeprefix(ALERT_PREFIX) for row in rows]


def set_alert(
    conn: sqlite3.Connection,
    notify: Notify,
    key: str,
    active: bool,
    text: str,
    resolved_text: str | None = None,
    *,
    repeat_every: timedelta | None = None,
    now: datetime | None = None,
) -> None:
    """Send `text` when the problem starts and `resolved_text` when it ends.

    With `repeat_every`, `text` is sent again while the problem lasts (never during
    quiet hours, so the reminder is not lost in the night).
    """
    now = now or _now()
    stamp = now.isoformat(timespec="seconds")
    stored = ALERT_PREFIX + key
    reminded = "alert_reminded:" + key
    opened_at = db.kv_get(conn, stored)
    if active and opened_at is None:
        notify(text, quiet.is_quiet())
        db.kv_set(conn, stored, stamp)
        log.warning("alert opened: %s", key)
    elif active and repeat_every is not None:
        last_sent = _parse(db.kv_get(conn, reminded) or opened_at)
        if now - last_sent >= repeat_every and not quiet.is_quiet():
            notify(text, False)
            db.kv_set(conn, reminded, stamp)
            log.warning("alert repeated: %s", key)
    elif not active and opened_at is not None:
        if resolved_text:
            notify(resolved_text, True)
        db.kv_delete(conn, stored)
        db.kv_delete(conn, reminded)
        log.info("alert resolved: %s", key)


def notify_once(conn: sqlite3.Connection, notify: Notify, key: str, text: str) -> None:
    """One-shot alert (e.g. once per day/month): the key must carry the period."""
    stored = "once:" + key
    if db.kv_get(conn, stored) is None:
        notify(text, quiet.is_quiet())
        db.kv_set(conn, stored, _now().isoformat(timespec="seconds"))


# --- sources ---------------------------------------------------------------------

def _parse(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts) if ts else None


def check_sources(
    conn: sqlite3.Connection, notify: Notify, names: list[str], now: datetime | None = None
) -> None:
    now = now or _now()
    states = {row["source"]: row for row in db.source_states(conn)}
    for name in names:
        state = states.get(name)
        if state is None or not state["baselined_at"]:
            continue
        failing = state["consecutive_failures"] >= SOURCE_FAIL_THRESHOLD
        grace = FAIL_GRACE.get(name)
        # An already open alert stays open until a poll succeeds.
        if failing and grace and db.kv_get(conn, f"{ALERT_PREFIX}source_fail:{name}") is None:
            since = _parse(state["failing_since"])
            failing = since is not None and now - since >= grace
        set_alert(
            conn,
            notify,
            f"source_fail:{name}",
            failing,
            f"⚠️ <b>{name}</b>: {state['consecutive_failures']} nieudanych pobrań z rzędu.\n"
            f"Błąd: <code>{escape(state['last_error'] or '?')}</code>",
            f"✅ <b>{name}</b> znów działa.",
        )
        last_new = _parse(state["last_new_at"]) or _parse(state["baselined_at"])
        limit = STALE_AFTER.get(name, DEFAULT_STALE_AFTER)
        stale = not failing and last_new is not None and now - last_new > limit
        hours = int((now - last_new).total_seconds() // 3600) if last_new else 0
        set_alert(
            conn,
            notify,
            f"source_stale:{name}",
            stale,
            f"⚠️ <b>{name}</b>: brak nowych ofert od {hours} h. "
            + _stale_cause(conn, name, now, limit),
            f"✅ <b>{name}</b>: znów pojawiają się nowe oferty.",
            repeat_every=STALE_REPEAT,
            now=now,
        )


def _stale_cause(conn: sqlite3.Connection, name: str, now: datetime, limit: timedelta) -> str:
    """What the owner should check. E-mail sources record when their last alert arrived
    and when it last yielded offers (`email_alerts.EmailAlertSource`)."""
    if name not in EMAIL_SOURCES:
        return "Możliwe, że strona zmieniła układ — sprawdź parser."

    def recent(kind: str) -> bool:
        seen = _parse(db.kv_get(conn, f"{kind}:{name}"))
        return seen is not None and now - seen <= limit

    if recent("email_last_parsed"):
        return (
            "Maile przychodzą i parser je czyta, ale są w nich tylko oferty, które już "
            "znam. Warto poszerzyć alert na stronie."
        )
    if recent("email_last_mail"):
        return "Maile przychodzą, ale nie znajduję w nich ofert — sprawdź parser."
    return "Nie przyszedł żaden mail z alertem — sprawdź ustawienia alertu na stronie."


# --- poll loop --------------------------------------------------------------------

def poller_started(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """Record that the poller process just started.

    The first cycle after a start can take minutes (catching up on offers missed while
    the agent was down). Counting silence from the start keeps the healthcheck green
    meanwhile, and still flags a first cycle that hangs for longer than the limit.
    """
    db.kv_set(conn, STARTED_KEY, (now or _now()).isoformat(timespec="seconds"))


def cycle_finished(
    conn: sqlite3.Connection,
    notify: Notify | None,
    interval_min: int,
    error: str | None = None,
) -> None:
    """Record a finished cycle (heartbeat for the watchdog) and alert on repeated crashes."""
    db.kv_set(conn, LAST_CYCLE_KEY, _now().isoformat(timespec="seconds"))
    db.kv_set(conn, INTERVAL_KEY, str(interval_min))
    fails = int(db.kv_get(conn, CYCLE_FAILS_KEY) or 0) + 1 if error else 0
    db.kv_set(conn, CYCLE_FAILS_KEY, str(fails))
    if notify is None:
        return
    set_alert(
        conn,
        notify,
        "cycle",
        fails >= CYCLE_FAIL_THRESHOLD,
        f"❌ Cykl agenta kończy się błędem ({fails}× z rzędu).\n"
        f"<code>{escape((error or '')[:300])}</code>",
        "✅ Cykle agenta znów przechodzą bez błędów.",
    )


def watchdog_limit(conn: sqlite3.Connection) -> timedelta:
    interval = int(db.kv_get(conn, INTERVAL_KEY) or 15)
    # Allow for a long cycle (many new offers to fetch and score) plus one missed cycle.
    return timedelta(minutes=max(3 * interval, 45))


def poller_stalled(conn: sqlite3.Connection, now: datetime | None = None) -> timedelta | None:
    """How long the poller has been silent, if longer than allowed; None when healthy
    or when it has never run (nothing started yet)."""
    beats = [
        t for t in (
            _parse(db.kv_get(conn, LAST_CYCLE_KEY)), _parse(db.kv_get(conn, STARTED_KEY))
        ) if t is not None
    ]
    if not beats:
        return None
    silent = (now or _now()) - max(beats)
    return silent if silent > watchdog_limit(conn) else None


# A gap this long between two bot loop iterations means the machine was asleep or the
# bot itself was stopped.
RESUME_GAP = timedelta(minutes=5)


class Watchdog:
    """Run by the bot process: alert when the poller stopped finishing cycles.

    After the bot starts or the machine wakes up, the poller gets a full
    `watchdog_limit` to finish a cycle before anything is reported, so a reboot or
    sleep does not produce a false "agent is down" alarm.
    """

    def __init__(self, now: datetime | None = None) -> None:
        self.awake_since = now or _now()
        self.last_tick = self.awake_since

    def tick(self, conn: sqlite3.Connection, notify: Notify, now: datetime | None = None) -> None:
        now = now or _now()
        if now - self.last_tick > RESUME_GAP:
            log.info("resumed after %s; watchdog grace period restarts", now - self.last_tick)
            self.awake_since = now
        self.last_tick = now
        in_grace = now - self.awake_since <= watchdog_limit(conn)
        silent = poller_stalled(conn, now)
        if in_grace and silent is not None:
            return  # too early to tell; an already open alert stays open
        minutes = int(silent.total_seconds() // 60) if silent else 0
        set_alert(
            conn,
            notify,
            "watchdog",
            silent is not None,
            f"🛑 Agent nie skończył cyklu od {minutes} min — proces stoi albo się zawiesił.\n"
            "Sprawdź: <code>docker compose ps</code> / <code>docker compose logs agent</code>.",
            "✅ Agent znów działa.",
        )


# --- LLM --------------------------------------------------------------------------

def _usage_cost(model: str, usage) -> float | None:
    price = PRICES.get(model)
    if price is None:
        return None
    price_in, price_out = price
    tokens_in = getattr(usage, "input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    tokens_out = getattr(usage, "output_tokens", 0) or 0
    return (
        tokens_in * price_in
        + cache_write * price_in * 1.25
        + cache_read * price_in * 0.1
        + tokens_out * price_out
    ) / 1_000_000


def _cost_keys(now: datetime) -> tuple[str, str]:
    return f"llm_cost_{now.date().isoformat()}", f"llm_cost_{now:%Y-%m}"


def record_llm_usage(conn: sqlite3.Connection, model: str, usage) -> None:
    cost = _usage_cost(model, usage)
    if cost is None:
        log.warning("no price for model %s: cost not tracked", model)
        return
    for key in _cost_keys(_now()):
        db.kv_set(conn, key, f"{float(db.kv_get(conn, key) or 0) + cost:.6f}")


def llm_costs(conn: sqlite3.Connection, now: datetime | None = None) -> tuple[float, float]:
    """(today, this month) in USD, UTC calendar."""
    day_key, month_key = _cost_keys(now or _now())
    return float(db.kv_get(conn, day_key) or 0), float(db.kv_get(conn, month_key) or 0)


def check_llm(
    conn: sqlite3.Connection,
    notify: Notify,
    stats,
    monthly_budget: float,
    max_calls_per_day: int,
    now: datetime | None = None,
) -> None:
    """Alerts from one scoring run (`pipeline.ScoreStats`)."""
    now = now or _now()
    if stats.blocking_error:
        blocked = True
    elif stats.assessed:
        blocked = False
    else:
        blocked = None  # nothing was scored: keep the current state
    if blocked is not None:
        set_alert(
            conn,
            notify,
            "llm_blocked",
            blocked,
            "❌ <b>Claude API odrzuca wywołania</b> (kredyty albo klucz).\n"
            f"<code>{escape((stats.blocking_error or '')[:300])}</code>\n"
            "Oferty czekają na ocenę i wyjdą po naprawie — doładuj kredyty w Console "
            "albo sprawdź ANTHROPIC_API_KEY.",
            "✅ Claude API znów ocenia oferty.",
        )

    fails = int(db.kv_get(conn, LLM_FAILS_KEY) or 0)
    if stats.assessed:
        fails = 0
    elif stats.api_errors and not stats.blocking_error:
        fails += 1
    db.kv_set(conn, LLM_FAILS_KEY, str(fails))
    set_alert(
        conn,
        notify,
        "llm_errors",
        fails >= LLM_FAIL_THRESHOLD,
        f"⚠️ Claude API zwraca błędy od {fails} cykli. Po 3 próbach oferta wychodzi bez oceny.",
        "✅ Claude API znów odpowiada.",
    )

    if stats.capped:
        notify_once(
            conn,
            notify,
            f"llm_cap:{now.date().isoformat()}",
            f"⚠️ Osiągnięto dzienny limit {max_calls_per_day} wywołań Claude'a. "
            "Pozostałe oferty poczekają do jutra (UTC). Limit: MAX_LLM_CALLS_PER_DAY.",
        )

    _, month = llm_costs(conn, now)
    if monthly_budget > 0 and month >= BUDGET_WARN_SHARE * monthly_budget:
        notify_once(
            conn,
            notify,
            f"llm_budget:{now:%Y-%m}",
            f"💸 Koszt Claude'a w tym miesiącu: ${month:.2f} "
            f"({month / monthly_budget:.0%} budżetu ${monthly_budget:.2f}). "
            "Sprawdź saldo kredytów w Console.",
        )


# --- report -----------------------------------------------------------------------

@dataclass
class ReportContext:
    sources: list[str]
    monthly_budget: float


def build_report(conn: sqlite3.Connection, ctx: ReportContext, now: datetime | None = None) -> str:
    now = now or _now()
    since = now - timedelta(hours=24)
    activity = db.activity_since(conn, since)
    states = {row["source"]: row for row in db.source_states(conn)}
    lines = ["🩺 <b>Stan agenta (ostatnie 24 h)</b>"]

    last_cycle = _parse(db.kv_get(conn, LAST_CYCLE_KEY))
    if last_cycle:
        ago = int((now - last_cycle).total_seconds() // 60)
        lines.append(f"Ostatni cykl: {ago} min temu")
    else:
        lines.append("Ostatni cykl: jeszcze żadnego")

    lines.append("\n<b>Źródła</b> (nowe linki / oferty)")
    for name in ctx.sources:
        counts = activity["sources"].get(name, {})
        state = states.get(name)
        if state is None or not state["baselined_at"]:
            status = "⏳ jeszcze nie pobrane"
        elif state["consecutive_failures"]:
            status = f"⚠️ błąd ×{state['consecutive_failures']}"
        else:
            status = "✅"
        lines.append(f"{status} {name}: {counts.get('urls', 0)} / {counts.get('offers', 0)}")

    lines.append(
        "\n<b>Oferty</b>\n"
        f"Nowe: {activity['stored']}, duplikaty: {activity['duplicates']}\n"
        f"Odrzucone filtrem wstępnym: {activity['prefiltered']}, "
        f"regułami po ocenie: {activity['rule_rejected']}\n"
        f"Wysłane: {activity['delivered']}, czekają: {activity['waiting']}"
    )

    today, month = llm_costs(conn, now)
    calls = db.kv_get(conn, f"llm_calls_{now.date().isoformat()}") or "0"
    budget = f" / budżet ${ctx.monthly_budget:.2f}" if ctx.monthly_budget > 0 else ""
    lines.append(
        f"\n<b>Claude</b>\nDziś: {calls} wywołań, ${today:.3f}\n"
        f"W tym miesiącu: ${month:.2f}{budget}"
    )

    alerts = open_alerts(conn)
    lines.append("\n<b>Aktywne alerty</b>: " + (", ".join(alerts) if alerts else "brak"))
    return "\n".join(lines)


def report_due(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """True once a day, in the first cycle after REPORT_HOUR Warsaw time."""
    now = now or _now()
    local = now.astimezone(quiet.WARSAW)
    if local.hour < REPORT_HOUR or quiet.is_quiet(now):
        return False
    return db.kv_get(conn, REPORT_KEY) != local.date().isoformat()


def daily_report(
    conn: sqlite3.Connection,
    notify: Notify,
    ctx: ReportContext,
    now: datetime | None = None,
    extra_lines: list[str] | None = None,
) -> bool:
    """Silent status message once a day; returns True when it was sent now."""
    now = now or _now()
    if not report_due(conn, now):
        return False
    text = build_report(conn, ctx, now)
    if extra_lines:
        text += "\n\n" + "\n".join(extra_lines)
    notify(text, True)
    db.kv_set(conn, REPORT_KEY, now.astimezone(quiet.WARSAW).date().isoformat())
    return True
