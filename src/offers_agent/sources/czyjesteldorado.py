"""czyjesteldorado.pl — an aggregator of IT offers from job boards, employer career pages
and ATS systems (about half of its offers appear on no job board). Discovery via the
job sitemaps, data via JSON-LD.

robots.txt allows everything except /api/ and /redirect/ (the outbound apply links,
never requested here). The sitemap index lists `sitemap/jobs/N.xml` parts of about
5000 offers with ascending ids, so only the last part gets new offers; the older parts
are re-read every few hours to notice offers that expired or were backfilled.
"""

import re
import time
from collections.abc import Callable
from datetime import time as day_time

from offers_agent.models import Offer
from offers_agent.sources.base import Source
from offers_agent.sources.jsonld import extract_job_posting, to_offer
from offers_agent.sources.sitemap import parse_locs

BASE = "https://czyjesteldorado.pl"
SITEMAP = f"{BASE}/sitemap.xml"
_JOBS_PART = re.compile(r"/sitemap/jobs/(\d+)\.xml$")
_OFFER_ID = re.compile(r"/praca/(\d+)-")
OLD_PART_REFRESH_SECONDS = 6 * 3600


class CzyJestEldorado(Source):
    name = "czyjesteldorado"
    # Once a day in the evening: the site is behind Cloudflare, which blocked more
    # frequent polling.
    daily_at = day_time(20, 0)

    def __init__(self, client, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(client)
        self._clock = clock
        self._parts: dict[str, tuple[float, list[str]]] = {}

    def _part(self, url: str, newest: bool) -> list[str]:
        cached = self._parts.get(url)
        if cached and not newest and self._clock() - cached[0] < OLD_PART_REFRESH_SECONDS:
            return cached[1]
        urls = [u for u in parse_locs(self.client.get_text(url)) if _OFFER_ID.search(u)]
        self._parts[url] = (self._clock(), urls)
        return urls

    def discover(self) -> list[str]:
        parts = sorted(
            (u for u in parse_locs(self.client.get_text(SITEMAP)) if _JOBS_PART.search(u)),
            key=lambda u: int(_JOBS_PART.search(u).group(1)),
        )
        listed: list[str] = []
        for i, part in enumerate(parts):
            listed += self._part(part, newest=i == len(parts) - 1)
        return list(dict.fromkeys(listed))

    def fetch(self, url: str) -> Offer | None:
        posting = extract_job_posting(self.client.get_text(url))
        if posting is None:
            return None
        return to_offer(self.name, _OFFER_ID.search(url).group(1), url, posting)
