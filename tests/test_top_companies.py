import pytest

from offers_agent import db
from offers_agent.models import Offer
from offers_agent.pipeline import poll_source, reconsider_rejected, score_pending
from offers_agent.scoring import TOP_COMPANY_LABEL, apply_rules
from offers_agent.top_companies import top_company
from tests.test_pipeline import FakeSource
from tests.test_scoring import assessment


@pytest.mark.parametrize(
    "company, expected",
    [
        ("ElevenLabs", "ElevenLabs"),
        ("Eleven Labs Sp. z o.o.", "ElevenLabs"),
        ("Revolut Ltd", "Revolut"),
        ("Revolut Technologies Europe", "Revolut"),
        ("Wise", "Wise"),
        ("Wise Solutions Sp. z o.o.", None),  # ordinary word: exact match only
        ("Bolt", "Bolt"),
        ("Bolt Digital", None),
        ("JetBrains s.r.o.", "JetBrains"),
        ("Docplanner Tech", None),  # removed from the list by the owner
        ("Link Group", None),
        ("", None),
    ],
)
def test_top_company_matching(company, expected):
    assert top_company(company) == expected


def offer(company="Revolut", **overrides):
    data = dict(source="s", external_id="1", url="u", title="Senior .NET Developer", company=company)
    data.update(overrides)
    return Offer(**data)


@pytest.mark.parametrize("workload", ["full_time", "unspecified"])
def test_top_company_keeps_the_part_time_bar_for_full_time(workload):
    # Python alone at 100 PLN/h: below the full-time bar elsewhere, fine at a top company.
    v = apply_rules(
        assessment(workload=workload, main_stack="python", b2b_rate_max=100,
                   rate_currency="PLN", rate_unit="hour"),
        offer(), {},
    )
    assert v.reject_reason is None
    assert f"{TOP_COMPANY_LABEL}: Revolut" in v.labels


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"b2b_possible": "no"}, "brak umowy B2B"),
        ({"stack_fit": "none"}, "technologie spoza profilu"),
        ({"work_mode": "onsite", "office_city": "Warszawa"}, "praca stacjonarna"),
        ({"work_mode": "hybrid", "office_city": "Kraków"}, "hybryda poza Poznaniem"),
    ],
)
def test_other_criteria_still_apply_to_top_companies(overrides, reason):
    v = apply_rules(assessment(workload="full_time", **overrides), offer(), {})
    assert v.reject_reason == reason


def test_other_companies_get_the_full_time_bar():
    v = apply_rules(assessment(workload="full_time", main_stack="python"), offer(company="Acme"), {})
    assert v.reject_reason == "pełny etat: technologia poza celami (.NET, frontend, fullstack, AI)"


def test_recently_rejected_offers_from_top_companies_are_released(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["old"]))
    offers = {
        "a": Offer(source="fake", external_id="a", url="a", title="Fullstack Developer", company="ElevenLabs"),
        "b": Offer(source="fake", external_id="b", url="b", title="Backend Developer", company="Acme"),
    }
    poll_source(conn, FakeSource(["old", "a", "b"], offers=offers))
    # Scored while ElevenLabs was not on the list: both rejected (Python-only full time).
    import offers_agent.scoring as scoring
    monkeypatch.setattr(scoring, "top_company", lambda name: None)
    score_pending(conn, lambda o: assessment(workload="full_time", main_stack="python"), {})
    assert db.pending_notifications(conn) == []
    monkeypatch.undo()

    assert reconsider_rejected(conn, {}) == 1
    pending = db.pending_notifications(conn)
    assert [o.company for _, o in pending] == ["ElevenLabs"]
    assert f"{TOP_COMPANY_LABEL}: ElevenLabs" in db.offer_extras(conn, pending[0][0])["labels"]
    assert reconsider_rejected(conn, {}) == 0  # already released
