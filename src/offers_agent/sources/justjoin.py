"""justjoin.it — discovery via the public active-jobs sitemap, data via JSON-LD."""

from offers_agent.models import Offer
from offers_agent.sources.base import Source
from offers_agent.sources.jsonld import extract_job_posting, to_offer
from offers_agent.sources.sitemap import is_index, parse_locs

SITEMAP = "https://justjoin.it/sitemaps/active-jobs.xml"


class JustJoin(Source):
    name = "justjoin"

    def discover(self) -> list[str]:
        xml = self.client.get_text(SITEMAP)
        if not is_index(xml):
            return parse_locs(xml)
        urls: list[str] = []
        for part in parse_locs(xml):
            urls.extend(parse_locs(self.client.get_text(part)))
        return [u for u in urls if "/job-offer/" in u]

    def fetch(self, url: str) -> Offer | None:
        posting = extract_job_posting(self.client.get_text(url))
        if posting is None:
            return None
        external_id = url.rstrip("/").rsplit("/", 1)[-1]
        return to_offer(self.name, external_id, url, posting)
