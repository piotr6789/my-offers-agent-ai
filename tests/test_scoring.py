from datetime import UTC, datetime

import anthropic
import httpx
import pytest

from offers_agent import db, quiet
from offers_agent.models import Offer
from offers_agent.pipeline import MAX_SCORE_ATTEMPTS, poll_source, score_pending
from offers_agent.rates import hourly_pln
from offers_agent.scoring import Assessment, apply_rules, offer_prompt
from tests.conftest import TEST_CRITERIA as C
from tests.test_pipeline import FakeSource

RATES = {"EUR": 4.5, "USD": 4.0}


def assessment(**overrides) -> Assessment:
    data = dict(
        b2b_possible="yes", workload="part_time", flexible_hours=False, work_mode="remote",
        office_city=None, office_days_per_month=None, seniority="senior",
        b2b_rate_min=None, b2b_rate_max=None, rate_currency=None, rate_unit="unknown",
        english_level="b2", other_required_language=None, stack_fit="match",
        pure_devops_or_infra=False, fit_score=90, summary_pl="Pasuje.",
        worth_showing_anyway=False, exception_reason_pl=None,
        hours_per_week=None, workload_evidence=None, main_stack="dotnet",
        has_frontend_framework=False, uses_azure=False, python_centric=False,
    )
    data.update(overrides)
    return Assessment(**data)


def offer(**overrides) -> Offer:
    data = dict(source="s", external_id="1", url="https://x/1", title="Dev", company="Acme")
    data.update(overrides)
    return Offer(**data)


def verdict(**overrides):
    offer_overrides = overrides.pop("offer", {})
    return apply_rules(assessment(**overrides), offer(**offer_overrides), RATES)


# --- rejections -------------------------------------------------------------

LOW_FT_RATE = {"b2b_rate_max": 40, "rate_currency": "PLN", "rate_unit": "hour"}
FT_STACK_REASON = "pełny etat: technologia spoza listy docelowych"
FT_RATE_REASON = f"pełny etat: stawka poniżej {C.min_hourly_full_time:g} PLN/h"
PT_RATE_REASON = f"stawka poniżej {C.min_hourly_part_time:g} PLN/h"
PYTHON_REASON = "technologia wymaga jednoznacznego niepełnego etatu"

@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"b2b_possible": "no"}, "brak umowy B2B"),
        ({"workload": "full_time", **LOW_FT_RATE}, FT_RATE_REASON),
        ({"workload": "unspecified", **LOW_FT_RATE}, FT_RATE_REASON),
        ({"workload": "full_time", "main_stack": "python"}, PYTHON_REASON),
        ({"workload": "unspecified", "main_stack": "data"}, FT_STACK_REASON),
        ({"workload": "full_time", "main_stack": "data"}, FT_STACK_REASON),
        ({"b2b_rate_max": 20, "rate_currency": "PLN", "rate_unit": "hour"}, PT_RATE_REASON),
        ({"seniority": "junior"}, "junior bez podanej stawki"),
        ({"work_mode": "onsite"}, "praca stacjonarna"),
        ({"work_mode": "hybrid", "office_city": "Warszawa"}, "hybryda poza dozwolonym miastem"),
        (
            {"work_mode": "hybrid", "office_city": "Springfield", "office_days_per_month": 5},
            "hybryda częściej niż 3 dni w miesiącu",
        ),
        ({"other_required_language": "German"}, "wymagany język: German"),
        ({"pure_devops_or_infra": True}, "czysty DevOps / infrastruktura"),
        ({"stack_fit": "none"}, "technologie spoza profilu"),
    ],
)
def test_rejections(overrides, reason):
    assert verdict(**overrides).reject_reason == reason


def test_model_can_veto_a_rule_with_high_fit():
    v = verdict(
        workload="full_time", main_stack="data", fit_score=82, worth_showing_anyway=True,
        exception_reason_pl="Firma pisze o elastycznym modelu współpracy.",
    )
    assert v.reject_reason is None
    assert f"⚠️ Wyjątek: {FT_STACK_REASON}" in v.labels
    assert "Mimo to warto: Firma pisze o elastycznym modelu współpracy." in v.summary
    assert v.score == 82


def test_unstated_workload_is_treated_as_full_time():
    low = verdict(workload="unspecified", **LOW_FT_RATE)
    assert low.reject_reason == FT_RATE_REASON
    ok = verdict(workload="unspecified", fit_score=80, b2b_rate_max=60,
                 rate_currency="PLN", rate_unit="hour")
    assert ok.reject_reason is None and ok.score == 80  # no part-time bonus


@pytest.mark.parametrize(
    "evidence, expected",
    [
        ("A full-time contract with possibility to choose the form of employment (UoP/B2B)", True),
        (None, True),  # "negotiable" without any quote -> treated as full time -> full-time rate bar
        ("open to part-time candidates", False),
        ("możliwa praca w mniejszym wymiarze godzin", False),
        ("Elastyczny wymiar pracy", False),
    ],
)
def test_negotiable_workload_needs_a_fragment_about_fewer_hours(evidence, expected):
    v = verdict(workload="full_time_negotiable", workload_evidence=evidence, **LOW_FT_RATE)
    assert (v.reject_reason is not None) is expected


def test_veto_does_not_depend_on_fit_score():
    v = verdict(
        workload="full_time", main_stack="data", fit_score=40, worth_showing_anyway=True,
        exception_reason_pl="Stack do uzgodnienia.",
    )
    assert v.reject_reason is None and v.score == 40


@pytest.mark.parametrize("reason", [None, "  "])
def test_veto_needs_a_concrete_reason(reason):
    v = verdict(workload="full_time", main_stack="data", fit_score=95, worth_showing_anyway=True,
                exception_reason_pl=reason)
    assert v.reject_reason == FT_STACK_REASON
    assert v.raw_score == 95  # kept for the weekly review


def test_vetoed_onsite_offer_is_labelled_and_penalized():
    v = verdict(
        work_mode="onsite", office_city="Kraków", fit_score=80, worth_showing_anyway=True,
        exception_reason_pl="Biuro tylko na start projektu.",
    )
    assert v.reject_reason is None
    assert "🏢 Stacjonarnie: Kraków" in v.labels
    assert v.score == 80 - C.hybrid_penalty + C.part_time_bonus


@pytest.mark.parametrize(
    "workload, hours, expected_reject",
    [
        ("unspecified", 20, False),  # "0,5 FTE" read as 20 h → part time despite label
        ("full_time", 30, False),
        ("part_time", 32, False),  # 0.8 FTE is below full time
        ("part_time", 36, False),  # 0.9 FTE
        ("part_time", 40, True),  # 1 FTE
        ("full_time_negotiable", 40, False),
        ("part_time", None, False),
    ],
)
def test_hours_decide_the_workload(workload, hours, expected_reject):
    v = verdict(workload=workload, hours_per_week=hours, workload_evidence="open to part-time",
                **LOW_FT_RATE)
    assert (v.reject_reason is not None) is expected_reject


def test_part_time_label_shows_hours_and_evidence():
    v = verdict(workload="part_time", hours_per_week=20, workload_evidence="0,5 FTE")
    assert f"⏱ Niepełny etat (~20 h/tydz.), +{C.part_time_bonus} pkt" in v.labels
    assert v.summary.endswith("Wymiar: „0,5 FTE”.")


def test_all_broken_rules_are_listed():
    v = verdict(workload="unspecified", main_stack="data", work_mode="hybrid",
                office_city="Wrocław", office_days_per_month=16)
    assert v.reject_reason == (
        f"{FT_STACK_REASON}; hybryda poza dozwolonym miastem; hybryda częściej niż 3 dni w miesiącu"
    )


def test_unknowns_never_reject():
    v = verdict(b2b_possible="unknown", work_mode="unknown", seniority="unknown")
    assert v.reject_reason is None
    assert "⚠️ Niepewne: B2B" in v.labels and "⚠️ Niepewne: tryb pracy" in v.labels


def test_full_time_negotiable_and_open_stack_pass():
    v = verdict(workload="full_time_negotiable", stack_fit="open", workload_evidence="open to part-time")
    assert v.reject_reason is None
    assert "⏱ Pełny etat, możliwy niepełny" in v.labels


def test_rate_range_reaching_minimum_passes_and_is_normalized():
    v = verdict(b2b_rate_min=10000, b2b_rate_max=20000, rate_currency="PLN", rate_unit="month")
    assert v.reject_reason is None
    assert round(v.hourly_min) == 60 and round(v.hourly_max) == 119


def test_foreign_currency_is_converted():
    # 25 EUR/h * 4.5 = 112.5 PLN/h
    v = verdict(b2b_rate_max=25, rate_currency="EUR", rate_unit="hour")
    assert v.hourly_max == pytest.approx(112.5)
    low = verdict(b2b_rate_max=5, rate_currency="EUR", rate_unit="hour")  # 22.5 PLN/h
    assert low.reject_reason == PT_RATE_REASON


# --- full time vs. part time ----------------------------------------------------

def test_part_time_gets_a_bonus_full_time_does_not():
    part = verdict(workload="part_time", fit_score=60)
    full = verdict(workload="full_time", fit_score=60)
    assert (part.score, full.score) == (60 + C.part_time_bonus, 60)


def test_part_time_bonus_is_capped_at_100():
    assert verdict(workload="part_time", fit_score=100 - C.part_time_bonus + 1).score == 100


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"main_stack": "dotnet"}, None),
        ({"main_stack": "jvm"}, None),
        ({"main_stack": "python", "has_frontend_framework": True}, None),  # fullstack
        ({"main_stack": "python"}, PYTHON_REASON),
        ({"main_stack": "python", "uses_azure": True}, PYTHON_REASON),  # Python + Azure
        ({"main_stack": "ai_llm", "python_centric": True}, PYTHON_REASON),  # Python + AI
        ({"main_stack": "data"}, FT_STACK_REASON),
        ({"main_stack": "frontend"}, FT_STACK_REASON),
        ({"main_stack": "other", "uses_azure": True}, FT_STACK_REASON),
    ],
)
def test_full_time_accepts_only_target_stacks(overrides, reason):
    assert verdict(workload="full_time", **overrides).reject_reason == reason


@pytest.mark.parametrize("stack", ["python", "jvm", "data", "other"])
def test_part_time_accepts_any_stack_related_to_the_profile(stack):
    v = verdict(workload="part_time", hours_per_week=20, main_stack=stack)
    assert v.reject_reason is None


CLEARLY_PART_TIME = {"workload": "part_time", "hours_per_week": 20, "workload_evidence": "0,5 FTE"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"main_stack": "python"},
        {"main_stack": "ai_llm", "python_centric": True},
        {"main_stack": "other", "python_centric": True},
    ],
)
def test_python_roles_need_a_clearly_stated_part_time(overrides):
    for workload in ("full_time", "unspecified", "full_time_negotiable"):
        assert verdict(workload=workload, **overrides).reject_reason == PYTHON_REASON
    # "part_time" without any hours or quote is not clear enough
    assert verdict(workload="part_time", **overrides).reject_reason == PYTHON_REASON
    assert verdict(**CLEARLY_PART_TIME, **overrides).reject_reason is None
    board = verdict(workload="part_time", offer={"contract_types": ["b2b", "part_time"]}, **overrides)
    assert board.reject_reason is None


def test_python_with_a_frontend_framework_or_dotnet_is_not_a_python_role():
    assert verdict(workload="full_time", main_stack="python", has_frontend_framework=True).reject_reason is None
    assert verdict(workload="full_time", main_stack="dotnet", python_centric=False).reject_reason is None


def test_python_role_applies_to_top_companies_and_header_only_offers_too():
    top = verdict(workload="full_time", main_stack="python", offer={"company": "Revolut"})
    assert top.reject_reason == PYTHON_REASON
    header = verdict(workload="unspecified", main_stack="python", offer={"header_only": True})
    assert header.reject_reason == PYTHON_REASON


def test_full_time_rate_bar_is_higher_than_part_time():
    rate = {"b2b_rate_max": 40, "rate_currency": "PLN", "rate_unit": "hour"}
    assert verdict(workload="part_time", **rate).reject_reason is None
    assert verdict(workload="full_time", **rate).reject_reason == FT_RATE_REASON
    assert verdict(workload="full_time", **{**rate, "b2b_rate_max": 45}).reject_reason is None


def test_azure_next_to_a_target_stack_adds_points():
    v = verdict(workload="full_time", fit_score=70, uses_azure=True)
    assert v.score == 70 + C.azure_bonus and "☁️ Azure" in v.labels
    python_only = verdict(main_stack="python", fit_score=50, uses_azure=True, **CLEARLY_PART_TIME)
    assert python_only.score == 50 + C.part_time_bonus and "☁️ Azure" not in python_only.labels


def test_header_only_offers_skip_the_full_time_rules():
    v = verdict(workload="unspecified", main_stack="data", offer={"header_only": True})
    assert v.reject_reason is None


# --- penalties and labels -----------------------------------------------------

def test_poznan_hybrid_with_rare_visits_gets_penalty():
    v = verdict(workload="full_time", work_mode="hybrid", office_city="Springfield",
                office_days_per_month=2, fit_score=90)
    assert (v.reject_reason, v.raw_score, v.score) == (None, 90, 90 - C.hybrid_penalty)
    assert "🏢 Hybryda Springfield" in v.labels


def test_poznan_hybrid_with_unknown_frequency_is_uncertain():
    v = verdict(work_mode="hybrid", office_city="Springfield", office_days_per_month=None)
    assert v.reject_reason is None
    assert "⚠️ Niepewne: częstotliwość biura" in v.labels


def test_penalties_add_up_with_floor_zero():
    v = verdict(
        workload="full_time", work_mode="hybrid", office_city="Springfield", office_days_per_month=1,
        english_level="c1", fit_score=25, offer={"is_foreign": True},
    )
    assert v.score == 0  # 25 minus three penalties of 10, floor 0
    assert {"🌍 Zagraniczna", "🇬🇧 Angielski C1+"} <= set(v.labels)


def test_no_assessment_is_delivered_unscored():
    v = apply_rules(None, offer(is_foreign=True), RATES)
    assert v.reject_reason is None and v.score is None
    assert v.labels == ["🌍 Zagraniczna", "❔ Bez oceny"]


def test_hourly_pln_units_and_unknown_currency():
    assert hourly_pln(1600, "PLN", "day", {}) == 200
    assert hourly_pln(100, "XYZ", "hour", {}) is None
    assert hourly_pln(100, "PLN", "unknown", {}) is None


def test_offer_prompt_contains_description_and_metadata():
    text = offer_prompt(offer(description="We use C#", contract_types=["b2b"]))
    assert "We use C#" in text and "b2b" in text


# --- quiet hours ----------------------------------------------------------------

def at_warsaw(hour, minute=0):
    return datetime(2026, 12, 1, hour, minute, tzinfo=quiet.WARSAW).astimezone(UTC)


@pytest.mark.parametrize(
    "hour, minute, expected",
    [(23, 0, True), (2, 0, True), (8, 29, True), (8, 30, False), (15, 0, False), (22, 59, False)],
)
def test_quiet_hours(hour, minute, expected):
    assert quiet.is_quiet(at_warsaw(hour, minute)) is expected


def test_sound_only_for_80_plus_outside_quiet_hours():
    assert quiet.should_ring(80, at_warsaw(12))
    assert not quiet.should_ring(79, at_warsaw(12))
    assert not quiet.should_ring(95, at_warsaw(23, 30))
    assert not quiet.should_ring(None, at_warsaw(12))


def test_last_quiet_window():
    start, end = quiet.last_quiet_window(at_warsaw(10))
    assert start.astimezone(quiet.WARSAW).isoformat().startswith("2026-11-30T23:00")
    assert end.astimezone(quiet.WARSAW).isoformat().startswith("2026-12-01T08:30")


# --- pipeline integration -------------------------------------------------------

@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    poll_source(c, FakeSource(["https://old"]))
    poll_source(
        c,
        FakeSource(
            ["a", "b"],
            offers={
                "a": offer(external_id="a", url="https://x/a", title="Python Developer"),
                "b": offer(external_id="b", url="https://x/b", title="Angular Developer"),
            },
        ),
    )
    return c


def test_score_pending_saves_verdicts(conn):
    results = {
        "Python Developer": assessment(workload="full_time", fit_score=88),
        "Angular Developer": assessment(b2b_possible="no"),
    }

    stats = score_pending(conn, lambda o: results[o.title], RATES)

    assert (stats.scored, stats.rejected) == (1, 1)
    pending = db.pending_notifications(conn)
    assert [o.title for _, o in pending] == ["Python Developer"]
    assert db.score_info(conn, pending[0][0])["score"] == 88
    rejected = conn.execute("SELECT filter_reason FROM offers WHERE title = 'Angular Developer'").fetchone()
    assert rejected[0] == "llm: brak umowy B2B"


def api_error():
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.APIConnectionError(request=request)


def test_api_errors_retry_then_deliver_unscored(conn):
    def failing(_offer):
        raise api_error()

    for _ in range(MAX_SCORE_ATTEMPTS - 1):
        stats = score_pending(conn, failing, RATES)
        assert stats.deferred == 2 and db.pending_notifications(conn) == []

    stats = score_pending(conn, failing, RATES)
    assert stats.unscored == 2
    assert len(db.pending_notifications(conn)) == 2


def test_daily_call_cap_defers_offers(conn):
    stats = score_pending(conn, lambda o: assessment(), RATES, max_calls_per_day=1)
    assert (stats.scored, stats.deferred) == (1, 1)


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def send_message(self, text, silent=False, buttons=None):
        self.sent.append((text, silent))
        return 1


def test_weekly_review_lists_high_fit_rejections(conn, monkeypatch):
    from offers_agent import cli

    results = {
        "Python Developer": assessment(b2b_possible="no", fit_score=85),
        "Angular Developer": assessment(b2b_possible="no", fit_score=40),
    }
    monkeypatch.setattr(quiet, "is_quiet", lambda now=None: False)
    tg = FakeTelegram()

    cli._weekly_review(conn, tg)  # first run only starts the clock
    assert tg.sent == []
    week_ago = datetime(2026, 1, 1, tzinfo=UTC).isoformat()
    db.kv_set(conn, cli.REVIEW_KEY, week_ago)
    score_pending(conn, lambda o: results[o.title], RATES)

    cli._weekly_review(conn, tg)

    (text, silent), (report, report_silent) = tg.sent
    assert "Raport tygodniowy" in report and report_silent
    assert silent and "Python Developer" in text and "Angular Developer" not in text
    assert "brak umowy B2B" in text
    cli._weekly_review(conn, tg)  # not again within a week
    assert len(tg.sent) == 2  # nothing more until next week
