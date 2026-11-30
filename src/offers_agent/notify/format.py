"""Render an offer as a Telegram HTML message."""

from html import escape

from offers_agent.filters import matched_stack
from offers_agent.models import Offer, WorkMode

SOURCE_LABELS = {
    "justjoin": "Just Join IT",
    "nofluffjobs": "No Fluff Jobs",
    "solidjobs": "Solid.jobs",
}
UNIT_LABELS = {"hour": "h", "day": "dzień", "month": "mies.", "year": "rok"}
CONTRACT_LABELS = {
    "b2b": "B2B",
    "full_time": "pełny etat",
    "part_time": "niepełny etat",
    "temporary": "tymczasowa",
    "internship": "staż",
}


def _salary(offer: Offer) -> str:
    if offer.rate_min is None and offer.rate_max is None:
        return "brak widełek"
    low, high = offer.rate_min, offer.rate_max
    if low is None:
        amount = f"do {high:,.0f}"
    elif high is None or low == high:
        amount = f"{low:,.0f}"
    else:
        amount = f"{low:,.0f}–{high:,.0f}"
    unit = UNIT_LABELS.get(offer.rate_unit or "", offer.rate_unit or "")
    return f"{amount.replace(',', ' ')} {offer.rate_currency or ''}/{unit}".strip()


def format_offer(offer: Offer) -> str:
    labels = []
    if offer.is_foreign:
        labels.append("🌍 Zagraniczna")
    if offer.work_mode == WorkMode.REMOTE:
        labels.append("🏠 Zdalnie")
    contracts = ", ".join(CONTRACT_LABELS.get(c, c) for c in offer.contract_types) or "?"
    lines = [
        f"<b>{escape(offer.title)}</b>",
        escape(offer.company),
        f"📍 {escape(offer.location or '?')}" + (f"  {' '.join(labels)}" if labels else ""),
        f"📄 {escape(contracts)}   💰 {escape(_salary(offer))}",
        f"🧩 {escape(', '.join(matched_stack(offer)))}",
        f'🔗 <a href="{escape(offer.url, quote=True)}">'
        f"{escape(SOURCE_LABELS.get(offer.source, offer.source))}</a>",
    ]
    return "\n".join(lines)
