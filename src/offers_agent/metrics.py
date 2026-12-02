"""Prometheus exporter: the agent's state as metrics, for the central monitoring hub.

Everything is read from the SQLite database at scrape time (read-only connection), so the
exporter is a separate tiny process: it needs no hooks in the poller or the bot, survives
their restarts and shows exactly what the database holds. Prometheus scrapes it from the
shared `monitoring` Docker network (see docs/ARCHITECTURE.md, "Monitoring").

Only counts, states and timestamps are exposed - never titles, companies or URLs.
"""

import logging
import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from prometheus_client import REGISTRY, start_http_server
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

from offers_agent.health import ALERT_PREFIX, CYCLE_FAILS_KEY, INTERVAL_KEY, LAST_CYCLE_KEY

log = logging.getLogger(__name__)

PREFIX = "offers_agent"


def _epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def _number(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


class AgentCollector(Collector):
    """Builds the metric families from one read-only look at the database per scrape."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        # mode=ro: this process can never write, and a missing file is an error, not a new DB.
        conn = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def collect(self) -> Iterator[Metric]:
        up = GaugeMetricFamily(f"{PREFIX}_metrics_up", "1 when the database could be read")
        try:
            conn = self._connect()
            try:
                families = list(self._families(conn))
            finally:
                conn.close()
            up.add_metric([], 1)
        except (sqlite3.Error, OSError):
            log.exception("could not read %s for metrics", self.db_path)
            families = []
            up.add_metric([], 0)
        yield from families
        yield up

    def _families(self, conn: sqlite3.Connection) -> Iterator[Metric]:
        kv = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM kv")}

        # --- poller ---------------------------------------------------------------------
        last_cycle = GaugeMetricFamily(
            f"{PREFIX}_last_cycle_timestamp_seconds", "End of the last finished poll cycle"
        )
        if (ts := _epoch(kv.get(LAST_CYCLE_KEY))) is not None:
            last_cycle.add_metric([], ts)
        yield last_cycle

        interval = GaugeMetricFamily(
            f"{PREFIX}_poll_interval_minutes", "Configured minutes between poll cycles"
        )
        if (minutes := _number(kv.get(INTERVAL_KEY))) is not None:
            interval.add_metric([], minutes)
        yield interval

        failures = GaugeMetricFamily(
            f"{PREFIX}_cycle_failures", "Poll cycles in a row that ended with an error"
        )
        failures.add_metric([], _number(kv.get(CYCLE_FAILS_KEY)) or 0)
        yield failures

        open_alerts = GaugeMetricFamily(
            f"{PREFIX}_open_alerts", "Health alerts sent to Telegram and not resolved yet"
        )
        open_alerts.add_metric([], sum(1 for key in kv if key.startswith(ALERT_PREFIX)))
        yield open_alerts

        # --- sources --------------------------------------------------------------------
        fails = GaugeMetricFamily(
            f"{PREFIX}_source_consecutive_failures", "Failed polls in a row", labels=["source"]
        )
        polled = GaugeMetricFamily(
            f"{PREFIX}_source_last_poll_timestamp_seconds", "Last poll of the source",
            labels=["source"],
        )
        found = GaugeMetricFamily(
            f"{PREFIX}_source_last_new_timestamp_seconds", "Last time the source listed a new URL",
            labels=["source"],
        )
        for row in conn.execute("SELECT * FROM source_state ORDER BY source"):
            fails.add_metric([row["source"]], row["consecutive_failures"] or 0)
            if (ts := _epoch(row["last_poll_at"])) is not None:
                polled.add_metric([row["source"]], ts)
            if (ts := _epoch(row["last_new_at"])) is not None:
                found.add_metric([row["source"]], ts)
        yield from (fails, polled, found)

        sightings = CounterMetricFamily(
            f"{PREFIX}_sightings", "Offers seen on a source, duplicates included", labels=["source"]
        )
        for row in conn.execute("SELECT source, COUNT(*) AS n FROM sightings GROUP BY source"):
            sightings.add_metric([row["source"]], row["n"])
        yield sightings

        # --- offers and the owner's decisions -------------------------------------------
        by_status = GaugeMetricFamily(
            f"{PREFIX}_offers", "Delivered offers by their current status", labels=["status"]
        )
        for row in conn.execute(
            "SELECT status, COUNT(*) AS n FROM offers WHERE notified_at IS NOT NULL GROUP BY status"
        ):
            by_status.add_metric([row["status"]], row["n"])
        yield by_status

        total = conn.execute(
            """
            SELECT COUNT(*) AS stored,
                   COALESCE(SUM(notified_at IS NOT NULL), 0) AS delivered,
                   COALESCE(SUM(filter_reason IS NOT NULL), 0) AS filtered,
                   COALESCE(SUM(filter_reason IS NULL AND notified_at IS NULL), 0) AS waiting
            FROM offers
            """
        ).fetchone()
        for name, doc, value in (
            ("offers_stored", "Offers stored (after deduplication)", total["stored"]),
            ("offers_delivered", "Offers delivered to Telegram", total["delivered"]),
            ("offers_filtered", "Offers dropped by the pre-filter or the rules", total["filtered"]),
        ):
            family = CounterMetricFamily(f"{PREFIX}_{name}", doc)
            family.add_metric([], value)
            yield family
        waiting = GaugeMetricFamily(
            f"{PREFIX}_offers_waiting", "Offers waiting for scoring or delivery"
        )
        waiting.add_metric([], total["waiting"])
        yield waiting

        decisions = CounterMetricFamily(
            f"{PREFIX}_decisions", "Status changes reported by the owner", labels=["status"]
        )
        for row in conn.execute("SELECT status, COUNT(*) AS n FROM status_events GROUP BY status"):
            decisions.add_metric([row["status"]], row["n"])
        yield decisions

        # --- Claude usage (kv keys written by health.record_llm_usage) -----------------
        today = datetime.now(UTC)
        cost = GaugeMetricFamily(
            f"{PREFIX}_llm_cost_usd", "Claude API spend (UTC calendar)", labels=["period"]
        )
        cost.add_metric(["today"], _number(kv.get(f"llm_cost_{today.date().isoformat()}")) or 0)
        cost.add_metric(["month"], _number(kv.get(f"llm_cost_{today:%Y-%m}")) or 0)
        yield cost
        calls = GaugeMetricFamily(f"{PREFIX}_llm_calls_today", "Claude calls today (UTC)")
        calls.add_metric([], _number(kv.get(f"llm_calls_{today.date().isoformat()}")) or 0)
        yield calls


def serve(db_path: Path, port: int) -> None:
    """Register the collector and block, serving /metrics on `port`."""
    REGISTRY.register(AgentCollector(db_path))
    start_http_server(port)
    log.info("metrics on :%d (database %s, read-only)", port, db_path)
    threading.Event().wait()
