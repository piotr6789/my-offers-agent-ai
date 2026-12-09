from datetime import UTC, datetime, timedelta

import pytest

from offers_agent import cli, db, gems, health, quiet
from offers_agent.models import Offer
from offers_agent.pipeline import poll_source, score_pending
from tests.test_pipeline import FakeSource
from tests.test_scoring import assessment

# title -> assessment overrides; every offer is hybrid outside the allowed city, so all are rejected by rules.
CASES = {
    "NET 110 fit 70": dict(main_stack="dotnet", b2b_rate_max=110, fit_score=70),
    "Python 160": dict(main_stack="python", b2b_rate_max=160, fit_score=90),
    "JVM 93 fit 90": dict(main_stack="jvm", b2b_rate_max=93, fit_score=90),
    "JVM 93 fit 60": dict(main_stack="jvm", b2b_rate_max=93, fit_score=60),
    "JVM 150 fit 50": dict(main_stack="jvm", b2b_rate_max=150, fit_score=50),
    "NET no B2B": dict(main_stack="dotnet", b2b_rate_max=180, b2b_possible="no"),
    "NET 80": dict(main_stack="dotnet", b2b_rate_max=80, fit_score=95),
    "NET entry level": dict(main_stack="dotnet", b2b_rate_max=150, seniority="junior"),
    "NET German": dict(main_stack="dotnet", b2b_rate_max=150, other_required_language="German"),
    "Data 220": dict(main_stack="data", b2b_rate_max=220, fit_score=80),
    "NET no rate": dict(main_stack="dotnet", fit_score=99),
}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    poll_source(c, FakeSource(["old"]))
    offers = {
        title: Offer(source="fake", external_id=title, url=title, title=title, company=f"Co {i}")
        for i, title in enumerate(CASES)
    }
    poll_source(c, FakeSource(["old", *offers], offers=offers))

    def assess(offer):
        overrides = dict(workload="full_time", work_mode="hybrid", office_city="Warszawa",
                         office_days_per_month=1, rate_currency="PLN", rate_unit="hour")
        overrides.update(CASES[offer.title])
        return assessment(**overrides)

    stats = score_pending(c, assess, {})
    assert stats.rejected == len(CASES)
    return c


def test_select_gems_applies_the_owner_rules_and_order(conn):
    picked = gems.select_gems(conn)
    # Upper band first (by fit, then rate), then the softer band only with a high fit.
    assert [g.title for g in picked] == ["NET 110 fit 70", "JVM 150 fit 50", "JVM 93 fit 90"]
    assert [g.stack for g in picked] == [".NET", "JVM", "JVM"]
    assert picked[0].reason == "hybryda poza dozwolonym miastem"


def test_at_most_three_gems(conn):
    extra = Offer(source="fake", external_id="x", url="x", title="NET 300", company="Big")
    poll_source(conn, FakeSource(["old", *CASES, "x"], offers={"x": extra}))
    score_pending(
        conn,
        lambda o: assessment(workload="full_time", main_stack="dotnet", b2b_rate_max=300,
                             work_mode="onsite", rate_currency="PLN", rate_unit="hour",
                             fit_score=60),
        {},
    )
    picked = gems.select_gems(conn)
    assert len(picked) == 3 and "JVM 93 fit 90" not in [g.title for g in picked]


def test_old_assessments_without_main_stack_are_ignored(conn):
    conn.execute("UPDATE offers SET assessment = json_remove(assessment, '$.main_stack')")
    assert gems.select_gems(conn) == []


def test_gems_older_than_lookback_are_ignored(conn):
    later = datetime.now(UTC) + gems.LOOKBACK + timedelta(hours=1)
    assert gems.select_gems(conn, now=later) == []


def test_report_lines():
    assert "dziś brak" in gems.report_lines([])[0]
    gem = gems.Gem(1, "Senior .NET <Dev>", "Acme", 100, 160, 80, ".NET", "pełny etat")
    lines = gems.report_lines([gem])
    assert "Perełki dnia: 1" in lines[0]
    assert lines[1] == "• Senior .NET &lt;Dev&gt; (Acme) — 100–160 PLN/h, .NET"


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def send_message(self, text, silent=False, buttons=None):
        self.sent.append((text, silent, buttons))
        return len(self.sent)


def test_gems_are_sent_with_buttons_once_with_the_daily_report(conn, monkeypatch):
    monkeypatch.setattr(quiet, "is_quiet", lambda now=None: False)
    nine = datetime.now(quiet.WARSAW).replace(hour=9, minute=5).astimezone(UTC)
    monkeypatch.setattr(health, "_now", lambda: nine)
    tg = FakeTelegram()
    settings = type("S", (), {"llm_monthly_budget_usd": 5.0, "max_llm_calls_per_day": 500})()
    sources = [FakeSource([])]

    cli._health_checks(conn, sources, tg, None, settings)

    report, *gem_messages = tg.sent
    assert "Stan agenta" in report[0] and "Perełki dnia: 3" in report[0] and report[1]
    assert len(gem_messages) == 3
    text, silent, buttons = gem_messages[0]
    assert text.startswith("💎 <b>Perełka</b> — .NET, 110 PLN/h B2B")
    assert "⭐ <b>70/100</b>" in text and silent and buttons
    sent_ids = conn.execute("SELECT COUNT(*) FROM offers WHERE gem_at IS NOT NULL "
                            "AND notified_at IS NOT NULL AND status = 'shown'").fetchone()[0]
    assert sent_ids == 3

    # Next day: the same offers are not proposed again.
    db.kv_set(conn, health.REPORT_KEY, "2000-01-01")
    tg.sent.clear()
    cli._health_checks(conn, sources, tg, None, settings)
    assert "dziś brak" in tg.sent[0][0] and len(tg.sent) == 1
