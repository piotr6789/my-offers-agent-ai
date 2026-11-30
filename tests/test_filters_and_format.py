from offers_agent.filters import matched_stack, reject_reason
from offers_agent.models import Offer, WorkMode
from offers_agent.notify.format import format_offer


def offer(**overrides) -> Offer:
    data = dict(
        source="justjoin",
        external_id="x",
        url="https://justjoin.it/job-offer/x",
        title="Fullstack Developer",
        company="Acme & Co",
        description="Stack: C#, ASP.NET Core, Angular",
    )
    data.update(overrides)
    return Offer(**data)


def test_matches_stack_technologies():
    assert matched_stack(offer()) == [".NET", "C#", "Angular"]


def test_does_not_confuse_java_with_javascript():
    o = offer(title="Java Developer", description="Spring Boot, Kafka")
    assert matched_stack(o) == []
    assert reject_reason(o) == "no stack technology mentioned"


def test_offer_with_stack_passes():
    assert reject_reason(offer()) is None


def test_format_escapes_html_and_shows_labels():
    text = format_offer(
        offer(
            is_foreign=True,
            work_mode=WorkMode.REMOTE,
            contract_types=["b2b"],
            rate_min=150,
            rate_max=180,
            rate_currency="PLN",
            rate_unit="hour",
            location="Berlin",
        )
    )
    assert "Acme &amp; Co" in text
    assert "🌍 Zagraniczna" in text
    assert "🏠 Zdalnie" in text
    assert "B2B" in text
    assert "150–180 PLN/h" in text
    assert 'href="https://justjoin.it/job-offer/x"' in text


def test_format_without_salary():
    assert "brak widełek" in format_offer(offer())


def test_format_with_only_upper_salary_bound():
    text = format_offer(offer(rate_max=20000, rate_currency="PLN", rate_unit="month"))
    assert "do 20 000 PLN/mies." in text
