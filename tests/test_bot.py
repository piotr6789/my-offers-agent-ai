import pytest

from offers_agent import bot, db
from offers_agent.models import Offer, OfferStatus


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    offer_id, _ = db.add_offer(
        c,
        Offer(source="s", external_id="1", url="https://x/1", title="Dev <C#>", company="Acme"),
    )
    db.mark_notified(c, offer_id, message_id=10)
    return c


def status(conn, offer_id=1) -> str:
    return db.get_offer_row(conn, offer_id)["status"]


def callbacks(buttons):
    return [data for row in buttons for _, data in row]


def test_new_offer_keyboard_has_decisions():
    assert callbacks(bot.keyboard_for(1, OfferStatus.SHOWN)) == ["a:1", "s:1", "v:1"]


def test_apply_sets_status_and_offers_next_steps(conn):
    toast, buttons = bot.handle_callback(conn, "a:1")

    assert status(conn) == "applied"
    assert toast == "✅ Aplikowałem"
    assert callbacks(buttons) == ["p:1", "i:1", "x:1", "u:1"]


def test_skip_asks_for_reason_then_records_it(conn):
    _, buttons = bot.handle_callback(conn, "s:1")
    assert "r:1:rate" in callbacks(buttons)
    assert status(conn) == "shown"  # nothing changes until a reason is picked

    _, buttons = bot.handle_callback(conn, "r:1:rate")
    assert status(conn) == "skipped"
    assert db.status_history(conn, 1)[-1]["reason"] == "rate"
    assert buttons[0][0][0] == "⏭ Pominięta: 💰 Za niska stawka · ↩ Cofnij"


def test_back_from_reasons_restores_keyboard(conn):
    bot.handle_callback(conn, "s:1")
    _, buttons = bot.handle_callback(conn, "b:1")
    assert callbacks(buttons) == ["a:1", "s:1", "v:1"]


def test_undo_walks_back_through_history(conn):
    bot.handle_callback(conn, "v:1")
    bot.handle_callback(conn, "a:1")
    bot.handle_callback(conn, "i:1")

    bot.handle_callback(conn, "u:1")
    assert status(conn) == "applied"
    bot.handle_callback(conn, "u:1")
    assert status(conn) == "saved"
    bot.handle_callback(conn, "u:1")
    assert status(conn) == "shown"
    # Nothing left to undo: stays shown.
    bot.handle_callback(conn, "u:1")
    assert status(conn) == "shown"


def test_unknown_offer(conn):
    assert bot.handle_callback(conn, "a:999") == ("Nie znam tej oferty", [])


def test_commands(conn):
    bot.handle_callback(conn, "v:1")

    saved = bot.handle_command(conn, "/zapisane")
    assert "Dev &lt;C#&gt;" in saved and 'href="https://x/1"' in saved
    assert "Brak." in bot.handle_command(conn, "/aplikowane")
    assert "⭐ Zapisana: 1" in bot.handle_command(conn, "/statystyki")
    assert "/zapisane" in bot.handle_command(conn, "hello")


class FakeTelegram:
    chat_id = "42"

    def __init__(self):
        self.calls = []

    def answer_callback(self, callback_id, text=""):
        self.calls.append(("answer", text))

    def edit_buttons(self, message_id, buttons):
        self.calls.append(("edit", message_id))

    def send_message(self, text, silent=False, buttons=None):
        self.calls.append(("send", text))
        return 1


def test_updates_from_other_chats_are_ignored(conn):
    tg = FakeTelegram()
    foreign = {"callback_query": {"id": "c", "data": "a:1", "message": {"message_id": 10, "chat": {"id": 7}}}}

    bot.handle_update(conn, tg, foreign)
    bot.handle_update(conn, tg, {"message": {"chat": {"id": 7}, "text": "/zapisane"}})

    assert tg.calls == []
    assert status(conn) == "shown"


def test_owner_callback_answers_and_edits(conn):
    tg = FakeTelegram()
    update = {"callback_query": {"id": "c", "data": "a:1", "message": {"message_id": 10, "chat": {"id": 42}}}}

    bot.handle_update(conn, tg, update)

    assert tg.calls == [("answer", "✅ Aplikowałem"), ("edit", 10)]
    assert status(conn) == "applied"
