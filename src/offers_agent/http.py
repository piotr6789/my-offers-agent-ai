"""Shared HTTP client: honest user agent, timeouts, polite delay between requests."""

import threading
import time
from urllib.parse import urlsplit

import httpx

USER_AGENT = "offers-agent/0.1 (personal job-search assistant; low-rate)"


class PoliteClient:
    """httpx wrapper that keeps `delay` seconds between consecutive requests to one host.

    The spacing is per host and counted from the start of the previous request, so
    each site still sees at most one request per `delay`, while sources on different
    sites can be polled in parallel threads without waiting for each other.
    """

    def __init__(self, delay: float = 1.0, timeout: float = 30.0) -> None:
        self._delay = delay
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()
        self._http = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "pl,en;q=0.8"},
        )

    def _get(self, url: str, headers: dict | None = None) -> httpx.Response:
        host = urlsplit(url).netloc
        with self._lock:
            # Reserve the next free slot for this host, then sleep outside the lock.
            now = time.monotonic()
            start = max(now, self._next_slot.get(host, 0.0))
            self._next_slot[host] = start + self._delay
        if start > now:
            time.sleep(start - now)
        resp = self._http.get(url, headers=headers)
        if resp.status_code != 304:
            resp.raise_for_status()
        return resp

    def get_text(self, url: str) -> str:
        return self._get(url).text

    def get_if_changed(self, url: str, etag: str | None) -> tuple[str | None, str | None]:
        """Conditional GET: (text, etag), or (None, etag) when unchanged since `etag`."""
        resp = self._get(url, headers={"If-None-Match": etag} if etag else None)
        if resp.status_code == 304:
            return None, etag
        return resp.text, resp.headers.get("ETag")

    def close(self) -> None:
        self._http.close()
