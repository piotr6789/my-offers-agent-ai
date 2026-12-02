"""The Prometheus exporter reads the SQLite state read-only and exposes counts, not content."""

from datetime import UTC, datetime

from prometheus_client.core import CollectorRegistry
from prometheus_client.exposition import generate_latest

from offers_agent import db, health
from offers_agent.metrics import AgentCollector
from offers_agent.models import OfferStatus
from tests.test_pipeline import make_offer


def scrape(path) -> tuple[str, dict[tuple[str, frozenset], float]]:
    registry = CollectorRegistry()
    registry.register(AgentCollector(path))
    text = generate_latest(registry).decode()
    samples = {}
    for family in registry.collect():
        for sample in family.samples:
            samples[(sample.name, frozenset(sample.labels.items()))] = sample.value
    return text, samples


def value(samples, name, **labels):
    return samples[(name, frozenset(labels.items()))]


def seeded(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    offer_id, _ = db.add_offer(conn, make_offer("https://example.com/1", "Secret Title"))
    db.add_offer(conn, make_offer("https://example.com/2"))
    db.mark_notified(conn, offer_id, 1)
    db.set_status(conn, offer_id, OfferStatus.SKIPPED, "too far")
    db.record_poll(conn, "fake", new=1)
    db.record_poll(conn, "broken", error="boom")
    db.record_poll(conn, "broken", error="boom")
    db.kv_set(conn, health.LAST_CYCLE_KEY, "2026-12-02T08:00:00+00:00")
    db.kv_set(conn, health.INTERVAL_KEY, "15")
    db.kv_set(conn, health.CYCLE_FAILS_KEY, "2")
    db.kv_set(conn, "alert:source_fail:broken", "2026-12-02T07:00:00+00:00")
    now = datetime.now(UTC)
    db.kv_set(conn, f"llm_cost_{now.date().isoformat()}", "0.25")
    db.kv_set(conn, f"llm_cost_{now:%Y-%m}", "1.5")
    db.kv_set(conn, f"llm_calls_{now.date().isoformat()}", "7")
    conn.close()
    return tmp_path / "t.db"


def test_exposes_agent_state(tmp_path):
    text, samples = scrape(seeded(tmp_path))

    assert value(samples, "offers_agent_metrics_up") == 1
    assert value(samples, "offers_agent_last_cycle_timestamp_seconds") == 1796198400
    assert value(samples, "offers_agent_poll_interval_minutes") == 15
    assert value(samples, "offers_agent_cycle_failures") == 2
    assert value(samples, "offers_agent_open_alerts") == 1
    assert value(samples, "offers_agent_source_consecutive_failures", source="broken") == 2
    assert value(samples, "offers_agent_source_consecutive_failures", source="fake") == 0
    assert ("offers_agent_source_last_new_timestamp_seconds", frozenset({("source", "fake")})) in samples
    assert value(samples, "offers_agent_sightings_total", source="fake") == 2
    assert value(samples, "offers_agent_offers", status="skipped") == 1
    assert value(samples, "offers_agent_offers_stored_total") == 2
    assert value(samples, "offers_agent_offers_delivered_total") == 1
    assert value(samples, "offers_agent_offers_waiting") == 1
    assert value(samples, "offers_agent_decisions_total", status="skipped") == 1
    assert value(samples, "offers_agent_llm_cost_usd", period="today") == 0.25
    assert value(samples, "offers_agent_llm_cost_usd", period="month") == 1.5
    assert value(samples, "offers_agent_llm_calls_today") == 7
    # counts only: neither offer content nor decision reasons leave the database
    assert "Secret Title" not in text and "too far" not in text and "example.com" not in text


def test_empty_database_still_scrapes(tmp_path):
    db.connect(tmp_path / "t.db").close()
    _, samples = scrape(tmp_path / "t.db")

    assert value(samples, "offers_agent_metrics_up") == 1
    assert value(samples, "offers_agent_offers_stored_total") == 0
    assert not any(name == "offers_agent_last_cycle_timestamp_seconds" for name, _ in samples)


def test_missing_database_reports_down_and_is_not_created(tmp_path):
    path = tmp_path / "absent.db"
    _, samples = scrape(path)

    assert value(samples, "offers_agent_metrics_up") == 0
    assert not path.exists()


def test_exporter_cannot_write(tmp_path):
    import sqlite3

    import pytest

    collector = AgentCollector(seeded(tmp_path))
    conn = collector._connect()
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM offers")
    finally:
        conn.close()
