import httpx

from offers_agent import db
from offers_agent.models import Offer
from offers_agent.pipeline import deliver_pending, poll_source, score_pending
from offers_agent.sources.base import Source


class FakeSource(Source):
    name = "fake"

    def __init__(self, listed, offers=None, failing=()):
        super().__init__(client=None)
        self.listed = listed
        self.offers = offers or {}
        self.failing = set(failing)
        self.fetched = []

    def discover(self):
        return list(self.listed)

    def fetch(self, url):
        self.fetched.append(url)
        if url in self.failing:
            raise httpx.ConnectError("boom")
        return self.offers.get(url)


def make_offer(url, title="Python Developer", description="Python"):
    return Offer(
        source="fake", external_id=url, url=url, title=title, company="Acme",
        description=description,
    )


def test_first_poll_only_baselines(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    source = FakeSource(["u1", "u2", "u1"])

    stats = poll_source(conn, source)

    assert stats.baselined == 2
    assert source.fetched == []
    assert db.seen_urls(conn, "fake") == {"u1", "u2"}


def test_later_poll_fetches_only_new_and_filters(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["u1"]))
    source = FakeSource(
        ["u1", "u2", "u3"],
        offers={
            "u2": make_offer("u2"),
            "u3": make_offer("u3", title="QA Tester", description="Selenium"),
        },
    )

    stats = poll_source(conn, source)

    assert source.fetched == ["u2", "u3"]
    assert (stats.stored, stats.filtered) == (2, 1)
    assert [o.url for _, _, o in db.pending_scoring(conn)] == ["u2"]
    assert db.pending_notifications(conn) == []  # nothing is delivered before scoring


def test_failed_fetch_is_retried_next_cycle(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["https://old"]))

    stats = poll_source(conn, FakeSource(["u1"], failing={"u1"}))
    assert stats.failed == 1

    retry = FakeSource(["u1"], offers={"u1": make_offer("u1")})
    poll_source(conn, retry)
    assert retry.fetched == ["u1"]


def test_deliver_pending_sends_in_order_once(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["https://old"]))
    poll_source(
        conn,
        FakeSource(
            ["a", "b"],
            # Different titles: identical ones would be merged as duplicates.
            offers={"a": make_offer("a"), "b": make_offer("b", title="Angular Developer")},
        ),
    )
    score_pending(conn, None, {})  # no API key: offers are delivered unscored
    sent = []

    assert deliver_pending(conn, lambda _id, o: sent.append(o.url) or len(sent)) == 2
    assert deliver_pending(conn, lambda _id, o: sent.append(o.url) or len(sent)) == 0
    assert sent == ["a", "b"]
    statuses = [r[0] for r in conn.execute("SELECT status FROM offers ORDER BY id")]
    assert statuses == ["shown", "shown"]
