"""Render an offer as a Telegram HTML message."""

from html import escape

from offers_agent.bot import SKIP_REASONS
from offers_agent.filters import matched_stack
from offers_agent.models import Offer, WorkMode

SOURCE_LABELS = {
    "justjoin": "Just Join IT",
    "nofluffjobs": "No Fluff Jobs",
    "solidjobs": "Solid.jobs",
    "linkedin": "LinkedIn",
    "pracuj": "Pracuj.pl",
    "bulldogjob": "Bulldogjob",
    "theprotocol": "theprotocol.it",
    "indeed": "Indeed",
    "useme": "Useme",
}
UNIT_LABELS = {"hour": "h", "day": "dzień", "month": "mies.", "year": "rok"}
CONTRACT_LABELS = {
    "b2b": "B2B",
    "full_time": "pełny etat",
    "part_time": "niepełny etat",
    "temporary": "tymczasowa",
    "internship": "staż",
    "freelance": "zlecenie",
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


def _score_line(extras: dict) -> str:
    score, raw = extras.get("score"), extras.get("raw_score")
    if score is None:
        return "❔ Bez oceny"
    line = f"⭐ <b>{score}/100</b>"
    if raw is not None and raw != score:
        line += f" (model: {raw}, kary: −{raw - score})"
    return line


def _hourly(extras: dict) -> str:
    low, high = extras.get("hourly_min"), extras.get("hourly_max")
    if low is None and high is None:
        return ""
    if low is None or high is None or round(low) == round(high):
        return f"  ≈ {round(low if low is not None else high)} PLN/h B2B"
    return f"  ≈ {round(low)}–{round(high)} PLN/h B2B"


def format_offer(offer: Offer, extras: dict | None = None) -> str:
    extras = extras or {}
    labels = list(extras.get("labels") or [])
    if offer.is_foreign and "🌍 Zagraniczna" not in labels:
        labels.insert(0, "🌍 Zagraniczna")
    location = f"📍 {escape(offer.location or '?')}"
    if offer.work_mode == WorkMode.REMOTE:
        location += "  🏠 Zdalnie"
    contracts = ", ".join(CONTRACT_LABELS.get(c, c) for c in offer.contract_types) or "?"
    stack = matched_stack(offer)
    lines = [
        _score_line(extras),
        f"<b>{escape(offer.title)}</b>",
        escape(offer.company or "Zleceniodawca nieujawniony"),
        location,
        f"📄 {escape(contracts)}   💰 {escape(_salary(offer))}{_hourly(extras)}",
    ]
    if stack:
        lines.append(f"🧩 {escape(', '.join(stack))}")
    if labels:
        lines.append("🏷 " + " · ".join(escape(label) for label in labels))
    if extras.get("summary"):
        lines.append(f"💬 <i>{escape(extras['summary'])}</i>")
    lines.append(f"🔗 {_link(offer.url, SOURCE_LABELS.get(offer.source, offer.source))}")
    return "\n".join(lines + _extras_lines(extras))
