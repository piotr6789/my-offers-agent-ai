import json
from datetime import UTC, datetime, timedelta

import pytest

from offers_agent import bot, db, feedback
from offers_agent.models import Offer, OfferStatus
from offers_agent.notify.format import format_offer
from offers_agent.scoring import apply_rules
from tests.test_scoring import assessment


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def add(conn, status, stack="dotnet", source="linkedin", reason=None, header_only=False):
    number = conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] + 1
    offer_id, _ = db.add_offer(
        conn,
        Offer(source=source, external_id=str(number), url=f"https://x/{number}",
              title=f"Dev {number}", company="Acme", header_only=header_only),
    )
    db.save_score(
        conn, offer_id, assessment=json.dumps({"main_stack": stack}), reject_reason=None,
        raw_score=50, score=50, hourly_min=None, hourly_max=None, labels=[], summary="",
    )
    db.mark_notified(conn, offer_id, message_id=number)
    if status != OfferStatus.SHOWN:
        db.set_status(conn, offer_id, status, reason=reason)


def history(conn):
    """JVM is never wanted, Python mostly, .NET about average."""
    for _ in range(5):
        add(conn, OfferStatus.SKIPPED, "jvm", "pracuj", reason="tech")
    for _ in range(5):
        add(conn, OfferStatus.APPLIED, "python")
    for status in [OfferStatus.APPLIED] * 2 + [OfferStatus.SKIPPED] * 8:
        add(conn, status, "dotnet", reason="fulltime", header_only=True)


def test_report_ranks_sources_and_summarizes_decisions(conn):
    history(conn)

    text, _ = feedback.build_report(conn)

    assert "Wysłane: 20 · ✅ 7 · ⭐ 0 · ⏭ 13 · bez decyzji 0" in text
    assert "1. LinkedIn: ✅7 ⭐0 / 15 / 15" in text
    assert "2. Pracuj.pl: ✅0 ⭐0 / 5 / 5" in text
    assert "🧩 Technologia: 5" in text
    assert "8 z 8 pominięć" in text
    assert "40–59: 7/20 (35%)" in text


def test_suggestions_follow_the_decisions(conn):
    history(conn)

    assert [(s, p) for s, p, *_ in feedback.suggestions(conn)] == [("jvm", -10), ("python", 10)]


def test_few_decisions_suggest_nothing(conn):
    for _ in range(feedback.MIN_DECISIONS - 1):
        add(conn, OfferStatus.SKIPPED, "jvm")
    add(conn, OfferStatus.APPLIED, "dotnet")

    assert feedback.suggestions(conn) == []


def test_owner_switches_a_correction_on_and_off(conn):
    history(conn)

    feedback.handle_callback(conn, "fb:on:python:10")
    assert db.score_adjustments(conn) == {"python": 10}
    text, buttons = feedback.build_report(conn)
    assert "Włączone korekty</b>: Python +10" in text
    assert [("↩ Wyłącz: Python +10", "fb:off:python")] in buttons

    feedback.handle_callback(conn, "fb:off:python")
    assert db.score_adjustments(conn) == {}


def test_dismissed_suggestion_returns_after_four_weeks(conn):
    history(conn)
    feedback.handle_callback(conn, "fb:no:jvm")

    assert "jvm" not in [s for s, *_ in feedback.suggestions(conn)]
    later = datetime.now(UTC) + feedback.DISMISSED_FOR + timedelta(days=1)
    assert "jvm" in [s for s, *_ in feedback.suggestions(conn, later)]


def test_arbitrary_points_are_not_accepted(conn):
    feedback.handle_callback(conn, "fb:on:python:99")
    assert db.score_adjustments(conn) == {}


def test_correction_changes_the_score_but_not_the_verdict():
    offer = Offer(source="s", external_id="1", url="u", title="Dev", company="Acme")
    a = assessment(main_stack="python", fit_score=50, hours_per_week=20)

    plain = apply_rules(a, offer, {})
    raised = apply_rules(a, offer, {}, {"python": 10})
    lowered = apply_rules(a, offer, {}, {"python": -10})

    assert (raised.score, lowered.score) == (plain.score + 10, plain.score - 10)
    assert plain.reject_reason == raised.reject_reason == lowered.reject_reason
    assert "📊 Korekta z Twoich decyzji: +10 (Python)" in raised.labels
    shown = format_offer(offer, {"score": raised.score, "raw_score": raised.raw_score})
    assert "bonus: +20" in shown  # part-time bonus 10 + correction 10


def test_report_command_and_button(conn):
    history(conn)

    class Telegram:
        chat_id = "42"
        calls = []

        def answer_callback(self, callback_id, text=""):
            self.calls.append("answer")

        def edit_text(self, message_id, text, buttons=None):
            self.calls.append("edit")

    assert "Raport tygodniowy" in bot.reply_for(conn, "/raport")[0]
    bot.handle_update(conn, Telegram(), {"callback_query": {
        "id": "c", "data": "fb:on:jvm:-10", "message": {"message_id": 1, "chat": {"id": 42}}}})
    assert Telegram.calls == ["answer", "edit"]
    assert db.score_adjustments(conn) == {"jvm": -10}
