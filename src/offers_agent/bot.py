"""Telegram bot: status buttons under each offer and a few owner commands.

Only updates from the owner's chat are handled. Every status change is an
explicit tap by the owner and can be undone.
"""

import logging
import sqlite3
import time
from html import escape

from offers_agent import db, health
from offers_agent.config import load_settings
from offers_agent.models import OfferStatus
from offers_agent.notify.telegram import TelegramClient, TelegramError
from offers_agent.sources import source_names

log = logging.getLogger(__name__)

Buttons = list[list[tuple[str, str]]]

SKIP_REASONS = {
    "rate": "💰 Za niska stawka",
    "fulltime": "⏰ Pełny etat / nie B2B",
    "tech": "🧩 Technologia",
    "company": "🏢 Firma",
    "mode": "📍 Tryb / lokalizacja",
    "level": "🎚 Poziom",
    "other": "❓ Inny",
}

# Callback action code -> status it sets.
TRANSITIONS = {
    "a": OfferStatus.APPLIED,
    "v": OfferStatus.SAVED,
    "p": OfferStatus.REPLY,
    "i": OfferStatus.INTERVIEW,
    "x": OfferStatus.REJECTED,
}

STATUS_LABELS = {
    OfferStatus.SAVED: "⭐ Zapisana",
    OfferStatus.SKIPPED: "⏭ Pominięta",
    OfferStatus.APPLIED: "✅ Aplikowałem",
    OfferStatus.REPLY: "📩 Odpowiedź",
    OfferStatus.INTERVIEW: "🗣 Rozmowa",
    OfferStatus.REJECTED: "❌ Odrzucenie",
}

UNDO_REASON = "undo"


def keyboard_for(offer_id: int, status: str, reason: str | None = None) -> Buttons:
    """Buttons matching the offer's current status."""
    def btn(label: str, action: str) -> tuple[str, str]:
        return label, f"{action}:{offer_id}"

    def undo_row(label: str) -> list[tuple[str, str]]:
        return [btn(f"{label} · ↩ Cofnij", "u")]

    decide = [btn("✅ Aplikowałem", "a"), btn("⏭ Pomiń", "s")]

    match OfferStatus(status):
        case OfferStatus.NEW | OfferStatus.SHOWN:
            return [decide + [btn("⭐ Zapisz", "v")]]
        case OfferStatus.SAVED:
            return [decide, undo_row(STATUS_LABELS[OfferStatus.SAVED])]
        case OfferStatus.SKIPPED:
            label = STATUS_LABELS[OfferStatus.SKIPPED]
            if reason in SKIP_REASONS:
                label += f": {SKIP_REASONS[reason]}"
            return [undo_row(label)]
        case OfferStatus.APPLIED:
            return [
                [btn("📩 Odpowiedź", "p"), btn("🗣 Rozmowa", "i"), btn("❌ Odrzucenie", "x")],
                undo_row(STATUS_LABELS[OfferStatus.APPLIED]),
            ]
        case OfferStatus.REPLY:
            return [
                [btn("🗣 Rozmowa", "i"), btn("❌ Odrzucenie", "x")],
                undo_row(STATUS_LABELS[OfferStatus.REPLY]),
            ]
        case OfferStatus.INTERVIEW:
            return [[btn("❌ Odrzucenie", "x")], undo_row(STATUS_LABELS[OfferStatus.INTERVIEW])]
        case OfferStatus.REJECTED:
            return [undo_row(STATUS_LABELS[OfferStatus.REJECTED])]


def skip_reasons_keyboard(offer_id: int) -> Buttons:
    items = [(label, f"r:{offer_id}:{code}") for code, label in SKIP_REASONS.items()]
    rows = [items[i : i + 2] for i in range(0, len(items), 2)]
    return rows + [[("↩ Wróć", f"b:{offer_id}")]]


def effective_statuses(conn: sqlite3.Connection, offer_id: int) -> list[tuple[str, str | None]]:
    """Status stack with undone steps removed: [(status, reason), ...]."""
    stack: list[tuple[str, str | None]] = []
    for event in db.status_history(conn, offer_id):
        if event["reason"] == UNDO_REASON:
            if len(stack) > 1:
                stack.pop()
        else:
            stack.append((event["status"], event["reason"]))
    return stack


def handle_callback(conn: sqlite3.Connection, data: str) -> tuple[str, Buttons]:
    """Apply a button tap; returns (toast text, new keyboard)."""
    action, offer_id_str, *rest = data.split(":")
    offer_id = int(offer_id_str)
    if db.get_offer_row(conn, offer_id) is None:
        return "Nie znam tej oferty", []

    if action == "s":
        return "Dlaczego pomijasz?", skip_reasons_keyboard(offer_id)
    if action == "r" and rest and rest[0] in SKIP_REASONS:
        db.set_status(conn, offer_id, OfferStatus.SKIPPED, reason=rest[0])
        return "Pominięta", keyboard_for(offer_id, OfferStatus.SKIPPED, rest[0])
    if action in TRANSITIONS:
        status = TRANSITIONS[action]
        db.set_status(conn, offer_id, status)
        return STATUS_LABELS[status], keyboard_for(offer_id, status)
    if action == "u":
        stack = effective_statuses(conn, offer_id)
        if len(stack) > 1 and stack[-1][0] not in (OfferStatus.NEW, OfferStatus.SHOWN):
            previous, reason = stack[-2]
            db.set_status(conn, offer_id, OfferStatus(previous), reason=UNDO_REASON)
            return "Cofnięto", keyboard_for(offer_id, previous, reason)
    # "b" (back from reasons) and anything unexpected: show the current state.
    status, reason = effective_statuses(conn, offer_id)[-1]
    return "", keyboard_for(offer_id, status, reason)


HELP = (
    "<b>Komendy</b>\n"
    "/zapisane — zapisane oferty\n"
    "/aplikowane — oferty, na które aplikowałeś\n"
    "/statystyki — podsumowanie statusów\n"
    "/status — stan agenta: źródła, błędy, koszt Claude'a\n"
    "/pomoc — ta lista"
)


def _offer_list(conn: sqlite3.Connection, status: OfferStatus, title: str) -> str:
    rows = db.offers_with_status(conn, status)
    if not rows:
        return f"<b>{title}</b>\nBrak."
    lines = [
        f'• <a href="{escape(r["url"], quote=True)}">{escape(r["title"])}</a> — '
        f'{escape(r["company"])}'
        for r in rows
    ]
    return f"<b>{title}</b> ({len(rows)})\n" + "\n".join(lines)


def handle_command(conn: sqlite3.Connection, text: str) -> str:
    command = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""
    if command == "/zapisane":
        return _offer_list(conn, OfferStatus.SAVED, "⭐ Zapisane")
    if command == "/aplikowane":
        return _offer_list(conn, OfferStatus.APPLIED, "✅ Aplikowane")
    if command == "/statystyki":
        grouped: dict[str, int] = {}
        for status, n in db.status_counts(conn).items():
            label = STATUS_LABELS.get(OfferStatus(status), "👀 Bez decyzji")
            grouped[label] = grouped.get(label, 0) + n
        lines = [f"<b>📊 Wysłane oferty: {sum(grouped.values())}</b>"]
        lines += [f"{label}: {n}" for label, n in sorted(grouped.items(), key=lambda kv: -kv[1])]
        return "\n".join(lines)
    if command == "/status":
        settings = load_settings()
        ctx = health.ReportContext(source_names(settings), settings.llm_monthly_budget_usd)
        return health.build_report(conn, ctx)
    return HELP


def handle_update(conn: sqlite3.Connection, tg: TelegramClient, update: dict) -> None:
    if callback := update.get("callback_query"):
        message = callback.get("message") or {}
        if str(message.get("chat", {}).get("id")) != tg.chat_id:
            log.warning("ignoring callback from foreign chat")
            return
        toast, buttons = handle_callback(conn, callback.get("data", ""))
        tg.answer_callback(callback["id"], toast)
        if buttons:
            tg.edit_buttons(message["message_id"], buttons)
    elif message := update.get("message"):
        if str(message.get("chat", {}).get("id")) != tg.chat_id:
            log.warning("ignoring message from foreign chat")
            return
        tg.send_message(handle_command(conn, message.get("text", "")), silent=True)


OFFSET_KEY = "telegram_update_offset"


def run(conn: sqlite3.Connection, tg: TelegramClient) -> None:
    """Long-poll Telegram forever, handling owner taps and commands."""
    stored = db.kv_get(conn, OFFSET_KEY)
    offset = int(stored) if stored else None
    log.info("bot started")

    def notify(text: str, silent: bool) -> None:
        tg.send_message(text, silent=silent)

    # The poller cannot report its own death; the bot checks its heartbeat.
    watchdog = health.Watchdog()
    while True:
        try:
            watchdog.tick(conn, notify)
        except Exception:
            log.exception("watchdog failed")
        try:
            updates = tg.get_updates(offset)
        except TelegramError as exc:
            log.error("getUpdates failed: %s", exc)
            time.sleep(5)
            continue
        for update in updates:
            try:
                handle_update(conn, tg, update)
            except Exception:
                log.exception("failed to handle update %s", update.get("update_id"))
            offset = update["update_id"] + 1
            db.kv_set(conn, OFFSET_KEY, str(offset))
