import json

from offers_agent.sources.czyjesteldorado import SITEMAP, CzyJestEldorado

BASE = "https://czyjesteldorado.pl"
INDEX = (
    "<sitemapindex>"
    f"<sitemap><loc>{BASE}/sitemap/static.xml</loc></sitemap>"
    f"<sitemap><loc>{BASE}/sitemap/jobs/1.xml</loc></sitemap>"
    f"<sitemap><loc>{BASE}/sitemap/jobs/2.xml</loc></sitemap>"
    f"<sitemap><loc>{BASE}/sitemap/companies/1.xml</loc></sitemap>"
    "</sitemapindex>"
)


def urlset(*slugs):
    return "<urlset>" + "".join(f"<url><loc>{BASE}/praca/{s}</loc></url>" for s in slugs) + "</urlset>"


class FakeClient:
    def __init__(self):
        self.pages = {
            SITEMAP: INDEX,
            f"{BASE}/sitemap/jobs/1.xml": urlset("100-old-dev-acme"),
            f"{BASE}/sitemap/jobs/2.xml": urlset("200-new-dev-acme"),
        }
        self.requests = []

    def get_text(self, url):
        self.requests.append(url)
        return self.pages[url]


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_discovers_only_job_sitemap_parts():
    client = FakeClient()
    urls = CzyJestEldorado(client).discover()
    assert urls == [f"{BASE}/praca/100-old-dev-acme", f"{BASE}/praca/200-new-dev-acme"]
    assert f"{BASE}/sitemap/static.xml" not in client.requests


def test_old_parts_are_refreshed_rarely_the_newest_every_cycle():
    client, clock = FakeClient(), Clock()
    source = CzyJestEldorado(client, clock=clock)
    source.discover()
    client.pages[f"{BASE}/sitemap/jobs/2.xml"] = urlset("200-new-dev-acme", "201-fresher-dev-acme")
    client.pages[f"{BASE}/sitemap/jobs/1.xml"] = urlset("100-old-dev-acme", "101-backfilled-acme")
    client.requests.clear()

    clock.now = 900
    urls = source.discover()
    assert f"{BASE}/praca/201-fresher-dev-acme" in urls
    assert f"{BASE}/praca/101-backfilled-acme" not in urls
    assert f"{BASE}/sitemap/jobs/1.xml" not in client.requests

    clock.now = 7 * 3600
    assert f"{BASE}/praca/101-backfilled-acme" in source.discover()


def test_fetch_reads_json_ld():
    posting = {
        "@type": "JobPosting", "title": "Senior .NET Developer", "description": "<p>C# role</p>",
        "datePosted": "2026-12-09", "employmentType": "CONTRACTOR",
        "hiringOrganization": {"@type": "Organization", "name": "Acme"},
        "jobLocation": [{"address": {"addressLocality": "Kraków", "addressCountry": "PL"}}],
        "jobLocationType": "TELECOMMUTE",
        "baseSalary": {"currency": "PLN", "value": {"unitText": "HOUR", "minValue": 130, "maxValue": 150}},
    }
    url = f"{BASE}/praca/300-senior-net-developer-acme"
    client = FakeClient()
    client.pages[url] = (
        f'<html><script type="application/ld+json">{json.dumps(posting)}</script></html>'
    )
    offer = CzyJestEldorado(client).fetch(url)
    assert (offer.source, offer.external_id) == ("czyjesteldorado", "300")
    assert offer.contract_types == ["b2b"] and offer.work_mode.value == "remote"
    assert (offer.rate_min, offer.rate_max, offer.rate_unit) == (130, 150, "hour")


def test_page_without_job_posting_is_skipped():
    client = FakeClient()
    url = f"{BASE}/praca/400-x"
    client.pages[url] = "<html></html>"
    assert CzyJestEldorado(client).fetch(url) is None
