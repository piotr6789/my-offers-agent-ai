"""Common interface every job source implements."""

from abc import ABC, abstractmethod

from offers_agent.http import PoliteClient
from offers_agent.models import Offer


class Source(ABC):
    name: str

    def __init__(self, client: PoliteClient) -> None:
        self.client = client

    @abstractmethod
    def discover(self) -> list[str]:
        """Return URLs of offers currently listed by the source (cheap: no offer pages)."""

    @abstractmethod
    def fetch(self, url: str) -> Offer | None:
        """Download one offer page and normalize it; None if it has no usable data."""
