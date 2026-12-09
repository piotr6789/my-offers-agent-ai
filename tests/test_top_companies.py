import pytest

from offers_agent import criteria, db
from offers_agent.models import Offer
from offers_agent.pipeline import poll_source, reconsider_rejected, score_pending
from offers_agent.scoring import TOP_COMPANY_LABEL, apply_rules
from offers_agent.top_companies import top_company
from tests.test_pipeline import FakeSource
from tests.test_scoring import assessment


@pytest.mark.parametrize(
    "company, expected",
    [
        ("Acme Labs", "Acme Labs"),
        ("Acmelabs Sp. z o.o.", "Acme Labs"),
        ("Acme Labs Europe Ltd", "Acme Labs"),
        ("Globex", "Globex"),
        ("Globex Technologies", "Globex"),
        ("HQ", "Globex"),  # "=hq": exact match only
        ("HQ Solutions Sp. z o.o.", None),  # ordinary word: exact match only
        ("Acme", None),
        ("Link Group", None),
        ("", None),
    ],
)
def test_top_company_matching(company, expected):
    assert top_company(company) == expected


def test_without_a_list_no_company_matches():
    criteria.set_current(criteria.Criteria())
    assert top_company("Acme Labs") is None


def offer(company="Acme Labs", **overrides):
    data = dict(source="s", external_id="1", url="u", title="Senior .NET Developer", company=company)
    data.update(overrides)
    return Offer(**data)


@pytest.mark.parametrize("workload", ["full_time", "unspecified"])
def test_top_company_keeps_the_part_time_bar_for_full_time(workload):
    # A non-target stack at 40 PLN/h: below the full-time bar elsewhere, fine at a top company.
    v = apply_rules(
        assessment(workload=workload, main_stack="data", b2b_rate_max=40,
                   rate_currency="PLN", rate_unit="hour"),
        offer(), {},
    )
    assert v.reject_reason is None
    assert f"{TOP_COMPANY_LABEL}: Acme Labs" in v.labels


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"b2b_possible": "no"}, "brak umowy B2B"),
        ({"stack_fit": "none"}, "technologie spoza profilu"),
        ({"work_mode": "onsite", "office_city": "Warszawa"}, "praca stacjonarna"),
        ({"work_mode": "hybrid", "office_city": "Kraków"}, "hybryda poza dozwolonym miastem"),
    ],
)
def test_other_criteria_still_apply_to_top_companies(overrides, reason):
    v = apply_rules(assessment(workload="full_time", **overrides), offer(), {})
    assert v.reject_reason == reason


def test_other_companies_get_the_full_time_bar():
    v = apply_rules(assessment(workload="full_time", main_stack="data"), offer(company="Acme"), {})
    assert v.reject_reason == "pełny etat: technologia spoza listy docelowych"


def test_recently_rejected_offers_from_top_companies_are_released(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["old"]))
    offers = {
        "a": Offer(source="fake", external_id="a", url="a", title="Fullstack Developer", company="Acme Labs"),
        "b": Offer(source="fake", external_id="b", url="b", title="Backend Developer", company="Acme"),
    }
    poll_source(conn, FakeSource(["old", "a", "b"], offers=offers))
    # Scored while Acme Labs was not on the list: both rejected (non-target stack, full time).
    import offers_agent.scoring as scoring
    monkeypatch.setattr(scoring, "top_company", lambda name: None)
    score_pending(conn, lambda o: assessment(workload="full_time", main_stack="data"), {})
    assert db.pending_notifications(conn) == []
    monkeypatch.undo()

    assert reconsider_rejected(conn, {}) == 1
    pending = db.pending_notifications(conn)
    assert [o.company for _, o in pending] == ["Acme Labs"]
    assert f"{TOP_COMPANY_LABEL}: Acme Labs" in db.offer_extras(conn, pending[0][0])["labels"]
    assert reconsider_rejected(conn, {}) == 0  # already released


def test_waiting_offers_are_withdrawn_when_a_stricter_rule_rejects_them(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    poll_source(conn, FakeSource(["old"]))
    offers = {"p": Offer(source="fake", external_id="p", url="p", title="Python Developer", company="Acme")}
    poll_source(conn, FakeSource(["old", "p"], offers=offers))
    # Scored under an older rule set: passed, not delivered yet.
    score_pending(conn, lambda o: assessment(workload="part_time"), {})
    assert len(db.pending_notifications(conn)) == 1
    conn.execute("UPDATE offers SET assessment = json_set(assessment, '$.main_stack', 'python', "
                 "'$.workload', 'full_time')")

    assert reconsider_rejected(conn, {}) == 0
    assert db.pending_notifications(conn) == []
    row = conn.execute("SELECT filter_reason FROM offers").fetchone()
    assert row[0].startswith("llm: technologia wymaga")
