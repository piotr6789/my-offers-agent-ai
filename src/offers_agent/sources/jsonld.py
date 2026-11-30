"""Extract schema.org JobPosting JSON-LD from an offer page and map it to Offer."""

import html
import json
import re
from datetime import datetime

from offers_agent.models import Offer, WorkMode

_LD_SCRIPT = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)
_TAG = re.compile(r"<[^>]+>")
_BLOCK_END = re.compile(r"</(p|li|div|h\d)>|<br\s*/?>", re.I)

POLAND = {"pl", "pol", "poland", "polska"}

# schema.org employmentType -> our contract/time labels.
EMPLOYMENT_TYPES = {
    "CONTRACTOR": "b2b",
    "FULL_TIME": "full_time",
    "PART_TIME": "part_time",
    "TEMPORARY": "temporary",
    "INTERN": "internship",
    "PER_DIEM": "per_diem",
    "OTHER": "other",
}


def _iter_objects(node):
    if isinstance(node, list):
        for item in node:
            yield from _iter_objects(item)
    elif isinstance(node, dict):
        yield node
        if "@graph" in node:
            yield from _iter_objects(node["@graph"])


def extract_job_posting(page: str) -> dict | None:
    for raw in _LD_SCRIPT.findall(page):
        try:
            data = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        for obj in _iter_objects(data):
            if obj.get("@type") == "JobPosting":
                return obj
    return None


def html_to_text(value: str) -> str:
    text = _BLOCK_END.sub("\n", value or "")
    text = html.unescape(_TAG.sub(" ", text))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _salary(posting: dict) -> tuple[float | None, float | None, str | None, str | None]:
    for salary in _as_list(posting.get("baseSalary")):
        value = salary.get("value") or {}
        low = value.get("minValue", value.get("value"))
        high = value.get("maxValue", value.get("value"))
        if low is None and high is None:
            continue
        unit = (value.get("unitText") or "").lower() or None
        return (
            float(low) if low is not None else None,
            float(high) if high is not None else None,
            salary.get("currency"),
            unit,
        )
    return None, None, None, None


def _locations(posting: dict) -> tuple[str, list[str]]:
    cities, countries = [], []
    for place in _as_list(posting.get("jobLocation")):
        address = place.get("address") or {}
        if address.get("addressLocality"):
            cities.append(address["addressLocality"])
        if address.get("addressCountry"):
            country = address["addressCountry"]
            countries.append(country.get("name", "") if isinstance(country, dict) else country)
    return ", ".join(dict.fromkeys(cities)), countries


def _published(posting: dict) -> datetime | None:
    raw = posting.get("datePosted")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def to_offer(source: str, external_id: str, url: str, posting: dict) -> Offer:
    org = posting.get("hiringOrganization") or {}
    location, countries = _locations(posting)
    is_foreign = bool(countries) and not any(c.lower() in POLAND for c in countries)
    remote = str(posting.get("jobLocationType", "")).upper() == "TELECOMMUTE"
    rate_min, rate_max, currency, unit = _salary(posting)
    contract_types = [
        EMPLOYMENT_TYPES.get(str(t).upper(), str(t).lower())
        for t in _as_list(posting.get("employmentType"))
    ]
    skills = [
        s.get("value") if isinstance(s, dict) else str(s)
        for s in _as_list(posting.get("skills"))
    ]
    description = html_to_text(posting.get("description", ""))
    if skills:
        description = "Skills: " + ", ".join(filter(None, skills)) + "\n\n" + description
    return Offer(
        source=source,
        external_id=external_id,
        url=url,
        title=html.unescape(posting.get("title", "")).strip(),
        company=html.unescape(org.get("name", "")).strip() if isinstance(org, dict) else "",
        description=description,
        location=location,
        work_mode=WorkMode.REMOTE if remote else WorkMode.UNKNOWN,
        is_foreign=is_foreign,
        contract_types=contract_types,
        rate_min=rate_min,
        rate_max=rate_max,
        rate_currency=currency,
        rate_unit=unit,
        published_at=_published(posting),
    )
