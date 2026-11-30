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

    def get_text(self, url: str) -> str:
        wait = self._delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self._http.get(url)
        finally:
            self._last = time.monotonic()
        resp.raise_for_status()
        return resp.text

    def close(self) -> None:
        self._http.close()
