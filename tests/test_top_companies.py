import pytest

from offers_agent import db
from offers_agent.models import Offer
from offers_agent.pipeline import poll_source, reconsider_top_companies, score_pending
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
def test_full_time_is_fine_at_a_top_company(workload):
    v = apply_rules(assessment(workload=workload), offer(), {})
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


def test_other_companies_keep_the_workload_rule():
    v = apply_rules(assessment(workload="full_time"), offer(company="Acme"), {})
    assert v.reject_reason == "pełny etat / brak informacji o wymiarze"


def test_recently_rejected_offers_from_top_companies_are_released(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["old"]))
    offers = {
        "a": Offer(source="fake", external_id="a", url="a", title="Fullstack Developer", company="ElevenLabs"),
        "b": Offer(source="fake", external_id="b", url="b", title="Backend Developer", company="Acme"),
    }
    poll_source(conn, FakeSource(["old", "a", "b"], offers=offers))
    # Scored while ElevenLabs was not on the list: both rejected for full time.
    import offers_agent.scoring as scoring
    monkeypatch.setattr(scoring, "top_company", lambda name: None)
    score_pending(conn, lambda o: assessment(workload="full_time"), {})
    assert db.pending_notifications(conn) == []
    monkeypatch.undo()

    assert reconsider_top_companies(conn, {}) == 1
    pending = db.pending_notifications(conn)
    assert [o.company for _, o in pending] == ["ElevenLabs"]
    assert f"{TOP_COMPANY_LABEL}: ElevenLabs" in db.offer_extras(conn, pending[0][0])["labels"]
    assert reconsider_top_companies(conn, {}) == 0  # already released
