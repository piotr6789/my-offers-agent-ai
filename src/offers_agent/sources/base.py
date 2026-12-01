"""Common interface every job source implements."""

from abc import ABC, abstractmethod

from offers_agent.http import PoliteClient
from offers_agent.models import Offer


class Source(ABC):
    name: str
    # First poll only records what is listed (no flood of old offers). E-mail alerts
    # turn this off: every alert is a notification of new offers already.
    baseline_on_first_run: bool = True
    # A board listing nothing means a broken parser; an empty inbox is normal.
    empty_listing_is_error: bool = True

    def __init__(self, client: PoliteClient) -> None:
        self.client = client

    @abstractmethod
    def discover(self) -> list[str]:
        """Return URLs of offers currently listed by the source (cheap: no offer pages)."""

    @abstractmethod
    def fetch(self, url: str) -> Offer | None:
        """Download one offer page and normalize it; None if it has no usable data."""

    def poll_finished(self) -> None:
        """Called after a poll stored its results (e.g. to save a read position)."""
