"""solid.jobs — discovery via the offers sitemap, data via JSON-LD."""

import re

from offers_agent.models import Offer
from offers_agent.sources.base import Source
from offers_agent.sources.jsonld import extract_job_posting, to_offer
from offers_agent.sources.sitemap import parse_locs

SITEMAP = "https://solid.jobs/sitemap-offers.xml"
_OFFER_ID = re.compile(r"/offer/(\d+)/")


class SolidJobs(Source):
    name = "solidjobs"

    def discover(self) -> list[str]:
        return [u for u in parse_locs(self.client.get_text(SITEMAP)) if _OFFER_ID.search(u)]

    def fetch(self, url: str) -> Offer | None:
        posting = extract_job_posting(self.client.get_text(url))
        if posting is None:
            return None
        return to_offer(self.name, _OFFER_ID.search(url).group(1), url, posting)
