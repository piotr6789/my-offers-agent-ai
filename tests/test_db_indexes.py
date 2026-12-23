"""Per-cycle queries must not scan the whole offers table (slow on a Docker bind mount)."""

from datetime import UTC, datetime, timedelta

from offers_agent import db


def _plan(conn, sql, params=()):
    return " | ".join(row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params))


def _no_full_scan(plan):
    return not any(
        part.strip().startswith("SCAN") and "INDEX" not in part and "offers" in part.split()[1]
        for part in plan.split(" | ")
    )


def test_cycle_queries_use_indexes(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
    queries = {
        "missing_keys": ("SELECT id, company, title FROM offers"
                         " WHERE company_key = '' OR title_key = ''", ()),
        "by_company_key": (
            "SELECT o.id, o.title_key, MAX(s.seen_at) AS last_seen_at FROM offers o"
            " JOIN sightings s ON s.offer_id = o.id WHERE o.company_key = ? GROUP BY o.id", ("a",)),
        "pending_notifications": (
            "SELECT o.* FROM offers o JOIN sightings s ON s.id = "
            "(SELECT MIN(id) FROM sightings WHERE offer_id = o.id) WHERE o.filter_reason IS NULL"
            " AND o.notified_at IS NULL AND o.scored_at IS NOT NULL ORDER BY o.id", ()),
        "pending_scoring": (
            "SELECT o.* FROM offers o JOIN sightings s ON s.id = "
            "(SELECT MIN(id) FROM sightings WHERE offer_id = o.id) WHERE o.filter_reason IS NULL"
            " AND o.scored_at IS NULL AND o.notified_at IS NULL ORDER BY o.id", ()),
        "to_refresh": (
            "SELECT o.* FROM offers o JOIN sightings s ON s.id = "
            "(SELECT MIN(id) FROM sightings WHERE offer_id = o.id)"
            " WHERE o.needs_refresh = 1 AND o.message_id IS NOT NULL ORDER BY o.id", ()),
        "rule_rejected": (
            "SELECT id FROM offers WHERE (filter_reason LIKE 'llm:%' OR filter_reason IS NULL)"
            " AND scored_at >= ? AND notified_at IS NULL AND assessment IS NOT NULL", (since,)),
    }
    for name, (sql, params) in queries.items():
        plan = _plan(conn, sql, params)
        assert _no_full_scan(plan), f"{name} scans offers: {plan}"
        if name == "by_company_key":
            assert "sightings" in plan and "SCAN sightings" not in plan, plan


def test_indexes_are_created_on_an_existing_database(tmp_path):
    path = tmp_path / "t.db"
    db.connect(path).close()
    conn = db.connect(path)  # reconnect: IF NOT EXISTS must be idempotent
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"sightings_offer_id", "offers_open", "offers_missing_keys"} <= names
