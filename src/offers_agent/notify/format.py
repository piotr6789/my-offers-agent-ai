"""Render an offer as a Telegram HTML message."""

from html import escape

from offers_agent.bot import SKIP_REASONS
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


STATUS_WORDS = {
    "new": "bez decyzji",
    "shown": "bez decyzji",
    "saved": "zapisana",
    "skipped": "pominięta",
    "applied": "aplikowałeś",
    "reply": "odpowiedź",
    "interview": "rozmowa",
    "rejected": "odrzucenie",
}


def _link(url: str, text: str) -> str:
    return f'<a href="{escape(url, quote=True)}">{escape(text)}</a>'


def _extras_lines(extras: dict) -> list[str]:
    lines = []
    if extras.get("also_seen"):
        links = [_link(url, SOURCE_LABELS.get(src, src)) for src, url in extras["also_seen"]]
        lines.append("👀 Także na: " + ", ".join(links))
    if extras.get("possible_duplicate"):
        title, company, url = extras["possible_duplicate"]
        lines.append(f"⚠️ Możliwy duplikat: {_link(url, f'{title} — {company}')}")
    if extras.get("repost"):
        first_seen, status, reason = extras["repost"]
        line = f"🔁 Repost — widziana {first_seen[:10]}, status: {STATUS_WORDS.get(status, status)}"
        if reason in SKIP_REASONS:
            line += f" ({SKIP_REASONS[reason]})"
        lines.append(line)
    return lines


def format_offer(offer: Offer, extras: dict | None = None) -> str:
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
        f"🔗 {_link(offer.url, SOURCE_LABELS.get(offer.source, offer.source))}",
    ]
    return "\n".join(lines + _extras_lines(extras or {}))
