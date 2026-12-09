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


def test_prefilter_passes_dev_roles_even_without_stack_keywords():
    # "Java or other backend tech" and AI roles must reach the LLM.
    assert reject_reason(offer(title="Backend Engineer", description="Java or other")) is None
    assert reject_reason(offer(title="AI Developer", description="any language")) is None


def test_prefilter_rejects_non_dev_titles():
    assert reject_reason(offer(title="QA Tester")) == "rola poza programowaniem (tytuł)"
    assert reject_reason(offer(title="Senior Project Manager")) is not None
    assert reject_reason(offer(title="Business Analyst")) is not None


def test_prefilter_lets_mixed_dev_titles_through_to_the_llm():
    assert reject_reason(offer(title="QA Automation Engineer (.NET)")) is None
    assert reject_reason(offer(title="Fullstack Developer / Business Analyst")) is None
    assert reject_reason(offer(title="DevOps Engineer")) is None  # LLM decides "pure DevOps"


def test_prefilter_rejects_junior_without_salary_only():
    assert reject_reason(offer(title="Junior .NET Developer")) == "junior bez podanej stawki"
    paid = offer(title="Junior .NET Developer", rate_min=100, rate_currency="PLN", rate_unit="hour")
    assert reject_reason(paid) is None


def test_prefilter_rejects_low_b2b_only_rate():
    low = offer(contract_types=["b2b"], rate_min=3000, rate_max=4800, rate_currency="PLN", rate_unit="month")
    assert reject_reason(low) == "stawka poniżej 30 PLN/h"  # 4800/168 ≈ 28.6 PLN/h
    ok = offer(contract_types=["b2b"], rate_max=8000, rate_currency="PLN", rate_unit="month")
    assert reject_reason(ok) is None
    # Mixed contracts: the salary may be UoP, so the LLM decides.
    mixed = offer(contract_types=["full_time", "b2b"], rate_max=3000, rate_currency="PLN", rate_unit="month")
    assert reject_reason(mixed) is None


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
    text = format_offer(offer())
    assert "brak widełek" in text
    assert "❔ Bez oceny" in text


def test_format_with_score_labels_and_summary():
    extras = {
        "score": 70, "raw_score": 85, "hourly_min": 120.0, "hourly_max": 150.4,
        "labels": ["🏢 Hybryda Springfield", "⏱ Niepełny etat"], "summary": "Pasuje <bardzo>",
    }
    text = format_offer(offer(), extras)
    assert "⭐ <b>70/100</b> (model: 85, kary: −15)" in text
    assert "≈ 120–150 PLN/h B2B" in text
    assert "🏷 🏢 Hybryda Springfield · ⏱ Niepełny etat" in text
    assert "💬 <i>Pasuje &lt;bardzo&gt;</i>" in text


def test_format_with_only_upper_salary_bound():
    text = format_offer(offer(rate_max=20000, rate_currency="PLN", rate_unit="month"))
    assert "do 20 000 PLN/mies." in text
