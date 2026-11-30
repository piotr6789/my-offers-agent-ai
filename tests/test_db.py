from offers_agent import db
from offers_agent.models import Offer, OfferStatus


def make_offer(**overrides) -> Offer:
    data = dict(
        source="justjoinit",
        external_id="abc-123",
        url="https://example.com/offers/abc-123",
        title="Python Developer",
        company="Acme",
        contract_types=["b2b"],
    )
    data.update(overrides)
    return Offer(**data)


def test_add_offer_creates_offer_sighting_and_status(tmp_path):
    conn = db.connect(tmp_path / "t.db")

    offer_id, created = db.add_offer(conn, make_offer(is_foreign=True))

    assert created
    row = conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()
    assert row["title"] == "Python Developer"
    assert row["status"] == OfferStatus.NEW
    assert row["is_foreign"] == 1
    assert conn.execute("SELECT COUNT(*) FROM sightings").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM status_events").fetchone()[0] == 1


def test_same_source_offer_is_not_stored_twice(tmp_path):
    conn = db.connect(tmp_path / "t.db")

    first_id, _ = db.add_offer(conn, make_offer())
    second_id, created = db.add_offer(conn, make_offer(title="Changed title"))

    assert not created
    assert second_id == first_id
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 1


def test_set_status_updates_offer_and_keeps_history(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    offer_id, _ = db.add_offer(conn, make_offer())

    db.set_status(conn, offer_id, OfferStatus.SKIPPED, reason="rate too low")

    assert conn.execute("SELECT status FROM offers").fetchone()[0] == "skipped"
    events = conn.execute(
        "SELECT status, reason FROM status_events ORDER BY id"
    ).fetchall()
    assert [tuple(e) for e in events] == [("new", None), ("skipped", "rate too low")]
