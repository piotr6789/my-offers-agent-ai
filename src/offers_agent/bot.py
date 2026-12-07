"""Telegram bot: status buttons under each offer and a few owner commands.

Only updates from the owner's chat are handled. Every status change is an
explicit tap by the owner and can be undone.
"""

import logging
import math
import sqlite3
import time
from dataclasses import dataclass
from html import escape

from offers_agent import db, feedback, health
from offers_agent.config import load_settings
from offers_agent.models import SKIP_REASONS, OfferStatus
from offers_agent.notify.telegram import TelegramClient, TelegramError
from offers_agent.sources import source_names

log = logging.getLogger(__name__)

Buttons = list[list[tuple[str, str]]]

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


# --- the saved list: act on offers without scrolling back to their messages ----------
# Callback data: "l:<op>:<offer id>:<page>[:<skip reason>]".

SAVED_PAGE_SIZE = 8


@dataclass
class ListReply:
    toast: str
    text: str
    buttons: Buttons
    changed: int | None = None  # offer whose status changed
    locate: int | None = None  # offer whose original message the owner wants to find


def _offer_link(row: sqlite3.Row) -> str:
    company = f' — {escape(row["company"])}' if row["company"] else ""
    return f'<a href="{escape(row["url"], quote=True)}">{escape(row["title"])}</a>{company}'


def saved_view(
    conn: sqlite3.Connection, page: int = 0, undo_id: int | None = None
) -> tuple[str, Buttons]:
    """One page of saved offers, each with its own row of action buttons."""
    rows = db.offers_with_status(conn, OfferStatus.SAVED, limit=500)
    pages = max(1, math.ceil(len(rows) / SAVED_PAGE_SIZE))
    page = min(max(page, 0), pages - 1)
    start = page * SAVED_PAGE_SIZE
    lines = [f"<b>⭐ Zapisane</b> ({len(rows)})"]
    buttons: Buttons = []
    if rows:
        lines.append("✅ aplikowałem · ⏭ pomiń · 🗑 usuń z listy · 🔎 znajdź w czacie\n")
    else:
        lines.append("Brak.")
    for number, row in enumerate(rows[start : start + SAVED_PAGE_SIZE], start + 1):
        score = f' · {row["score"]}/100' if row["score"] is not None else ""
        lines.append(f"<b>{number}.</b> {_offer_link(row)}{score}")
        buttons.append(
            [
                (f"{number} {icon}", f"l:{op}:{row['id']}:{page}")
                for icon, op in (("✅", "a"), ("⏭", "s"), ("🗑", "d"), ("🔎", "f"))
            ]
        )
    if pages > 1:
        buttons.append(
            [
                ("◀", f"l:p:0:{(page - 1) % pages}"),
                (f"{page + 1}/{pages}", f"l:p:0:{page}"),
                ("▶", f"l:p:0:{(page + 1) % pages}"),
            ]
        )
    if undo_id is not None:
        buttons.append([("↩ Cofnij ostatnią zmianę", f"l:u:{undo_id}:{page}")])
    return "\n".join(lines), buttons


def handle_list_callback(conn: sqlite3.Connection, data: str) -> ListReply:
    _, op, offer_id_str, page_str, *rest = data.split(":")
    offer_id, page = int(offer_id_str), int(page_str)

    def view(toast: str = "", changed: int | None = None) -> ListReply:
        return ListReply(toast, *saved_view(conn, page, undo_id=changed), changed=changed)

    row = db.get_offer_row(conn, offer_id)
    if op == "p" or row is None:
        return view()
    stack = effective_statuses(conn, offer_id)
    status = stack[-1][0]

    if op == "f":
        reply = view()
        reply.locate = offer_id
        return reply
    if op == "u":
        if status in (OfferStatus.NEW, OfferStatus.SHOWN):  # removed from the list
            db.set_status(conn, offer_id, OfferStatus.SAVED)
        elif len(stack) > 1 and stack[-2][0] == OfferStatus.SAVED:
            db.set_status(conn, offer_id, OfferStatus.SAVED, reason=UNDO_REASON)
        else:
            return view("Nie ma czego cofnąć")
        reply = view("Cofnięto")
        reply.changed = offer_id
        return reply

    # The list may be old: act only on an offer that is still saved.
    if status != OfferStatus.SAVED:
        return view("Tej oferty nie ma już w zapisanych")
    if op == "a":
        db.set_status(conn, offer_id, OfferStatus.APPLIED)
        return view(STATUS_LABELS[OfferStatus.APPLIED], changed=offer_id)
    if op == "d":
        db.set_status(conn, offer_id, OfferStatus(stack[-2][0]), reason=UNDO_REASON)
        return view("Usunięta z zapisanych", changed=offer_id)
    if op == "r" and rest and rest[0] in SKIP_REASONS:
        db.set_status(conn, offer_id, OfferStatus.SKIPPED, reason=rest[0])
        return view("Pominięta", changed=offer_id)
    if op == "s":
        reasons = [(label, f"l:r:{offer_id}:{page}:{code}") for code, label in SKIP_REASONS.items()]
        keyboard = [reasons[i : i + 2] for i in range(0, len(reasons), 2)]
        keyboard.append([("↩ Wróć do listy", f"l:p:0:{page}")])
        return ListReply("", f"<b>Dlaczego pomijasz?</b>\n{_offer_link(row)}", keyboard)
    return view()


def _sync_offer_message(
    conn: sqlite3.Connection, tg: TelegramClient, offer_id: int, edited: int
) -> None:
    """After a change made elsewhere, update the buttons under the offer's own message."""
    row = db.get_offer_row(conn, offer_id)
    if row is None or row["message_id"] in (None, edited):
        return
    status, reason = effective_statuses(conn, offer_id)[-1]
    try:
        tg.edit_buttons(row["message_id"], keyboard_for(offer_id, status, reason))
    except TelegramError as exc:  # e.g. the owner deleted that message
        log.warning("could not update the message of offer %d: %s", offer_id, exc)


def _locate_offer(conn: sqlite3.Connection, tg: TelegramClient, offer_id: int) -> None:
    """Reply to the offer's message: tapping the quote scrolls the chat to it."""
    row = db.get_offer_row(conn, offer_id)
    status, reason = effective_statuses(conn, offer_id)[-1]
    tg.send_message(
        f"🔎 {_offer_link(row)}\n<i>Stuknij cytat powyżej, aby przejść do oferty.</i>",
        silent=True,
        buttons=keyboard_for(offer_id, status, reason),
        reply_to=row["message_id"],
    )


HELP = (
    "<b>Komendy</b>\n"
    "/zapisane — zapisane oferty z przyciskami akcji\n"
    "/aplikowane — oferty, na które aplikowałeś\n"
    "/statystyki — podsumowanie statusów\n"
    "/raport — ranking źródeł, Twoje decyzje i propozycje korekt\n"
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


def _command_name(text: str) -> str:
    return text.strip().split()[0].split("@")[0].lower() if text.strip() else ""


def reply_for(conn: sqlite3.Connection, text: str) -> tuple[str, Buttons | None]:
    """Answer to a typed command: message text and its buttons, if any."""
    if _command_name(text) == "/zapisane":
        return saved_view(conn)
    if _command_name(text) == "/raport":
        return feedback.build_report(conn)
    return handle_command(conn, text), None


def handle_command(conn: sqlite3.Connection, text: str) -> str:
    command = _command_name(text)
    if command == "/zapisane":
        return saved_view(conn)[0]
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
        data = callback.get("data", "")
        if data.startswith("fb:"):
            tg.answer_callback(callback["id"], feedback.handle_callback(conn, data))
            text, buttons = feedback.build_report(conn)
            tg.edit_text(message["message_id"], text, buttons=buttons)
            return
        if data.startswith("l:"):
            reply = handle_list_callback(conn, data)
            tg.answer_callback(callback["id"], reply.toast)
            if reply.locate is not None:
                _locate_offer(conn, tg, reply.locate)
                return
            tg.edit_text(message["message_id"], reply.text, buttons=reply.buttons)
            if reply.changed is not None:
                _sync_offer_message(conn, tg, reply.changed, message["message_id"])
            return
        toast, buttons = handle_callback(conn, data)
        tg.answer_callback(callback["id"], toast)
        if buttons:
            tg.edit_buttons(message["message_id"], buttons)
            # The tap may come from a copy of the buttons (🔎 reply), not the offer itself.
            _sync_offer_message(conn, tg, int(data.split(":")[1]), message["message_id"])
    elif message := update.get("message"):
        if str(message.get("chat", {}).get("id")) != tg.chat_id:
            log.warning("ignoring message from foreign chat")
            return
        text, buttons = reply_for(conn, message.get("text", ""))
        tg.send_message(text, silent=True, buttons=buttons)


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
