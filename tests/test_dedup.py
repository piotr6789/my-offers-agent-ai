from datetime import UTC, datetime, timedelta

import pytest

from offers_agent import db, dedup
from offers_agent.models import Offer
from offers_agent.notify.format import format_offer
from offers_agent.pipeline import poll_source, refresh_messages
from tests.test_pipeline import FakeSource


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Mindbox Sp. z o.o.", "mindbox"),
        ("Sollers Consulting Sp. z.o.o", "sollers consulting"),
        ("Accenture Polska", "accenture"),
        ("ŁÓDŹ Soft S.A.", "lodz soft"),
        ("Acme GmbH", "acme"),
    ],
)
def test_company_key(raw, expected):
    assert dedup.company_key(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Senior .NET Developer (k/m)", "senior dotnet developer"),
        ("Senior C# Developer - 100% remote", "senior csharp developer"),
        ("React Developer (She/He/They)", "react developer"),
        ("Programista Python (Zdalnie)", "programista python"),
    ],
)
def test_title_key(raw, expected):
    assert dedup.title_key(raw) == expected


def sim(a, b):
    return dedup.similarity(dedup.title_key(a), dedup.title_key(b))


def test_similarity_ignores_word_order_and_synonyms():
    assert sim("Senior .NET Developer", "Developer .NET Senior") == 1.0
    assert sim("Senior .NET Developer", "Senior .NET Engineer") == 1.0
    assert sim("Programista Python", "Python Developer") == 1.0
    assert sim("Full Stack Developer", "Fullstack Developer") == 1.0


def test_similarity_partial_overlap_is_possible_duplicate_range():
    score = sim("Senior .NET Developer", "Senior .NET Developer - Azure")
    assert dedup.POSSIBLE_THRESHOLD <= score < dedup.DUPLICATE_THRESHOLD


def test_similarity_rejects_different_roles_and_levels():
    assert sim("Senior Java Developer", "Senior JavaScript Developer") < dedup.POSSIBLE_THRESHOLD
    assert sim("Mid .NET Developer", "Senior .NET Developer") == 0.0
    assert sim("Regular .NET Developer", "Mid .NET Developer") == 1.0


def offer(source, ext, title="Senior .NET Developer", company="Acme Sp. z o.o.", desc="C#"):
    return Offer(
        source=source, external_id=ext, url=f"https://{source}/{ext}", title=title,
        company=company, description=desc,
    )


def store(conn, o, seen_days_ago=0):
    offer_id, _ = db.add_offer(
        conn, o, company_key=dedup.company_key(o.company), title_key=dedup.title_key(o.title)
    )
    seen = (datetime.now(UTC) - timedelta(days=seen_days_ago)).isoformat(timespec="seconds")
    conn.execute("UPDATE sightings SET seen_at = ? WHERE offer_id = ?", (seen, offer_id))
    conn.commit()
    return offer_id


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def test_same_company_and_title_is_duplicate(conn):
    original = store(conn, offer("justjoin", "1"))
    match = dedup.find_match(conn, offer("nofluffjobs", "a", title="Senior .NET Developer (k/m)", company="ACME"))
    assert (match.kind, match.offer_id) == ("duplicate", original)


def test_old_match_is_repost(conn):
    store(conn, offer("justjoin", "1"), seen_days_ago=45)
    assert dedup.find_match(conn, offer("justjoin", "2")).kind == "repost"


def test_somewhat_similar_title_is_possible_duplicate(conn):
    store(conn, offer("justjoin", "1", title="Senior .NET Developer"))
    match = dedup.find_match(conn, offer("solidjobs", "9", title="Senior .NET Developer - Azure"))
    assert match.kind == "possible"


def test_different_company_or_role_is_not_a_match(conn):
    store(conn, offer("justjoin", "1"))
    assert dedup.find_match(conn, offer("x", "2", company="Other")) is None
    assert dedup.find_match(conn, offer("x", "3", title="Junior Java Developer")) is None


def test_pipeline_attaches_cross_source_duplicate(conn):
    poll_source(conn, FakeSource(["https://old"]))
    poll_source(conn, FakeSource(["u1"], offers={"u1": offer("justjoin", "1")}))
    original_id = conn.execute("SELECT id FROM offers").fetchone()[0]
    db.mark_notified(conn, original_id, message_id=55)

    dup = FakeSource(["u1", "u2"], offers={"u2": offer("nofluffjobs", "a", company="ACME")})
    stats = poll_source(conn, dup)

    assert stats.duplicates == 1 and stats.stored == 0
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 1
    assert db.offer_extras(conn, original_id)["also_seen"] == [("nofluffjobs", "https://nofluffjobs/a")]

    edited = []
    assert refresh_messages(conn, lambda i, m, o: edited.append((i, m))) == 1
    assert edited == [(original_id, 55)]
    assert refresh_messages(conn, lambda i, m, o: edited.append((i, m))) == 0


def test_pipeline_stores_possible_duplicate_and_repost_with_hints(conn):
    old = store(conn, offer("justjoin", "1"), seen_days_ago=60)
    db.set_status(conn, old, "skipped", reason="rate")
    poll_source(conn, FakeSource(["https://old"]))

    src = FakeSource(
        ["r", "p"],
        offers={
            "r": offer("justjoin", "2"),
            "p": offer("solidjobs", "3", title="Senior .NET Developer - Azure"),
        },
    )
    poll_source(conn, src)

    repost_id = db.find_offer_id(conn, "justjoin", "2")
    possible_id = db.find_offer_id(conn, "solidjobs", "3")
    repost_text = format_offer(offer("justjoin", "2"), db.offer_extras(conn, repost_id))
    possible_text = format_offer(offer("solidjobs", "3"), db.offer_extras(conn, possible_id))

    assert "🔁 Repost" in repost_text and "pominięta (💰 Za niska stawka)" in repost_text
    assert "⚠️ Możliwy duplikat" in possible_text


def test_backfill_keys_for_old_rows(conn):
    db.add_offer(conn, offer("justjoin", "1"))  # stored without keys
    poll_source(conn, FakeSource(["https://old"]))
    row = conn.execute("SELECT company_key, title_key FROM offers").fetchone()
    assert tuple(row) == ("acme", "senior dotnet developer")
