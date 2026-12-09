"""nofluffjobs.com — discovery via public category listings, data via JSON-LD.

The listing's `page=N` parameter returns the first N*20 offers (capped at 100),
so one request per category covers the newest offers.
"""

import re

from offers_agent.models import Offer
from offers_agent.sources.base import Source
from offers_agent.sources.jsonld import extract_job_posting, to_offer

BASE = "https://nofluffjobs.com"
CATEGORIES = ("backend", "frontend", "fullstack", "artificial-intelligence")
PAGES = 5
_JOB_LINK = re.compile(r'href="(/pl/job/[^"?#]+)"')


class NoFluffJobs(Source):
    name = "nofluffjobs"

    def discover(self) -> list[str]:
        urls: dict[str, None] = {}
        for category in CATEGORIES:
            listing = self.client.get_text(f"{BASE}/pl/{category}?page={PAGES}")
            for path in _JOB_LINK.findall(listing):
                urls[BASE + path] = None
        return list(urls)

    def fetch(self, url: str) -> Offer | None:
        posting = extract_job_posting(self.client.get_text(url))
        if posting is None:
            return None
        external_id = url.rstrip("/").rsplit("/", 1)[-1]
        return to_offer(self.name, external_id, url, posting)
