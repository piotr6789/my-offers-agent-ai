import json

from offers_agent.models import WorkMode
from offers_agent.sources.jsonld import extract_job_posting, html_to_text, to_offer


def page(*objects) -> str:
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(o)}</script>' for o in objects
    )
    return f"<html><head>{scripts}</head><body></body></html>"


JUSTJOIN_LIKE = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    "title": "Senior .NET Developer",
    "description": "<p>We use C# &amp; Azure.</p><ul><li>Remote</li></ul>",
    "datePosted": "2026-11-25T16:25:06.005982Z",
    "employmentType": ["FULL_TIME"],
    "baseSalary": {
        "@type": "MonetaryAmount",
        "currency": "PLN",
        "value": {"unitText": "MONTH", "minValue": 7040, "maxValue": 10710},
    },
    "hiringOrganization": {"@type": "Organization", "name": "Acme Sp. z o.o."},
    "jobLocation": {"address": {"addressCountry": "PL", "addressLocality": "Warszawa"}},
}

NOFLUFF_LIKE = {
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "Organization", "name": "No Fluff Jobs"},
        {
            "@type": "JobPosting",
            "title": "Python Developer",
            "description": "<div>Hybrid</div>",
            "employmentType": "CONTRACTOR",
            "hiringOrganization": {"name": "Mindbox"},
            "jobLocation": {"address": {"addressLocality": "Kraków", "addressCountry": "POL"}},
            "baseSalary": {"currency": "PLN", "value": {"value": 1350, "unitText": "Day"}},
            "skills": [{"value": "Python", "type": "main"}, {"value": "GCP"}],
        },
    ],
}


def test_extracts_plain_job_posting():
    posting = extract_job_posting(page({"@type": "BreadcrumbList"}, JUSTJOIN_LIKE))
    assert posting["title"] == "Senior .NET Developer"


def test_extracts_job_posting_from_graph():
    assert extract_job_posting(page(NOFLUFF_LIKE))["title"] == "Python Developer"


def test_returns_none_without_job_posting():
    assert extract_job_posting("<html><script type='application/ld+json'>{bad</script>") is None


def test_maps_justjoin_like_posting():
    offer = to_offer("justjoin", "abc", "https://x/abc", JUSTJOIN_LIKE)

    assert offer.company == "Acme Sp. z o.o."
    assert offer.location == "Warszawa"
    assert not offer.is_foreign
    assert offer.contract_types == ["full_time"]
    assert (offer.rate_min, offer.rate_max, offer.rate_currency, offer.rate_unit) == (
        7040,
        10710,
        "PLN",
        "month",
    )
    assert "C# & Azure." in offer.description
    assert offer.published_at.year == 2026


def test_maps_single_value_salary_contractor_and_skills():
    posting = extract_job_posting(page(NOFLUFF_LIKE))
    offer = to_offer("nofluffjobs", "py", "https://x/py", posting)

    assert offer.contract_types == ["b2b"]
    assert (offer.rate_min, offer.rate_max, offer.rate_unit) == (1350, 1350, "day")
    assert offer.description.startswith("Skills: Python, GCP")
    assert not offer.is_foreign  # "POL" is Poland


def test_foreign_location_and_remote_flag():
    posting = dict(
        JUSTJOIN_LIKE,
        jobLocationType="TELECOMMUTE",
        jobLocation={"address": {"addressCountry": "DE", "addressLocality": "Berlin"}},
    )
    offer = to_offer("solidjobs", "1", "https://x/1", posting)

    assert offer.is_foreign
    assert offer.work_mode == WorkMode.REMOTE


def test_html_to_text_keeps_line_breaks():
    assert html_to_text("<p>a</p><p>b&nbsp;c</p>") == "a\nb c"
