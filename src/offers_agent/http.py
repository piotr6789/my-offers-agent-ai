"""Shared HTTP client: honest user agent, timeouts, polite delay between requests."""

import time

import httpx

USER_AGENT = "offers-agent/0.1 (personal job-search assistant; low-rate)"


class PoliteClient:
    """httpx wrapper that waits `delay` seconds between consecutive requests."""

    def __init__(self, delay: float = 1.0, timeout: float = 30.0) -> None:
        self._delay = delay
        self._last = 0.0
        self._http = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "pl,en;q=0.8"},
        )

    def _get(self, url: str, headers: dict | None = None) -> httpx.Response:
        wait = self._delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self._http.get(url, headers=headers)
        finally:
            self._last = time.monotonic()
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
