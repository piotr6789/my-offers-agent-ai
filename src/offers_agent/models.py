"""Core domain model shared by every source and pipeline step."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class OfferStatus(StrEnum):
    NEW = "new"
    SHOWN = "shown"
    SAVED = "saved"
    SKIPPED = "skipped"
    APPLIED = "applied"
    REPLY = "reply"
    INTERVIEW = "interview"
    REJECTED = "rejected"


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"
    UNKNOWN = "unknown"


@dataclass
class Offer:
    """A job offer normalized from any source.

    One Offer may be published on many sites; each publication is a sighting
    (source + external_id + url) stored separately in the database.
    """

    source: str
    external_id: str
    url: str
    title: str
    company: str
    description: str = ""
    location: str = ""
    work_mode: WorkMode = WorkMode.UNKNOWN
    is_foreign: bool = False
    contract_types: list[str] = field(default_factory=list)
    rate_min: float | None = None
    rate_max: float | None = None
    rate_currency: str | None = None
    rate_unit: str | None = None  # "hour" | "day" | "month"
    published_at: datetime | None = None
    # Only the alert e-mail header is known (title, company, place, maybe salary): the
    # offer page cannot be fetched (anti-bot or robots.txt), so there is no description.
    header_only: bool = False
