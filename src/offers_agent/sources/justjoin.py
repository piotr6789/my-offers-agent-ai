"""justjoin.it — discovery via the newest-offers listing and the active-jobs sitemap,
data via JSON-LD.

The sitemap is regenerated only once a day (~04:00 UTC), so on its own it would
delay offers by up to 24 h. The public listing sorted by publication date embeds
the 50 newest offers and is polled every cycle; the sitemap is still read (only
when its ETag changes) for complete coverage.
"""

import re

from offers_agent.models import Offer
from offers_agent.sources.base import Source
from offers_agent.sources.jsonld import extract_job_posting, to_offer
from offers_agent.sources.sitemap import is_index, parse_locs

BASE = "https://justjoin.it"
SITEMAP = f"{BASE}/sitemaps/active-jobs.xml"
NEWEST = f"{BASE}/job-offers/all-locations?orderBy=DESC&sortBy=published"
_OFFER_SLUG = re.compile(r"job-offer/([a-z0-9-]{20,})")


class JustJoin(Source):
    name = "justjoin"

    def __init__(self, client) -> None:
        super().__init__(client)
        self._sitemap_etags: dict[str, str | None] = {}
        self._sitemap_urls: dict[str, list[str]] = {}

    def _sitemap_part(self, url: str) -> list[str]:
        """Locs of one sitemap part (~2.5 MB), re-downloaded only when its ETag changed."""
        text, etag = self.client.get_if_changed(url, self._sitemap_etags.get(url))
        if text is not None:
            self._sitemap_etags[url] = etag
            self._sitemap_urls[url] = parse_locs(text)
        return self._sitemap_urls.get(url, [])

    def _sitemap(self) -> list[str]:
        # The tiny index always lists the same part URLs, so its ETag never changes;
        # fetch it unconditionally and check each part for changes instead.
        index = self.client.get_text(SITEMAP)
        if not is_index(index):
            return parse_locs(index)
        return [loc for part in parse_locs(index) for loc in self._sitemap_part(part)]

    def discover(self) -> list[str]:
        newest = [f"{BASE}/job-offer/{s}" for s in _OFFER_SLUG.findall(self.client.get_text(NEWEST))]
        listed = newest + [u for u in self._sitemap() if "/job-offer/" in u]
        return list(dict.fromkeys(listed))

    def fetch(self, url: str) -> Offer | None:
        posting = extract_job_posting(self.client.get_text(url))
        if posting is None:
            return None
        external_id = url.rstrip("/").rsplit("/", 1)[-1]
        return to_offer(self.name, external_id, url, posting)
