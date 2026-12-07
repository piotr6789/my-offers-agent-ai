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


# --- the saved list -------------------------------------------------------------------

def add_saved(conn, number, message_id):
    offer_id, _ = db.add_offer(
        conn,
        Offer(source="s", external_id=str(number), url=f"https://x/{number}",
              title=f"Dev {number}", company="Acme"),
    )
    db.mark_notified(conn, offer_id, message_id=message_id)
    db.set_status(conn, offer_id, OfferStatus.SAVED)
    return offer_id


def test_saved_list_has_actions_for_every_offer(conn):
    bot.handle_callback(conn, "v:1")

    text, buttons = bot.reply_for(conn, "/zapisane")

    assert "<b>1.</b>" in text and 'href="https://x/1"' in text
    assert callbacks(buttons) == ["l:a:1:0", "l:s:1:0", "l:d:1:0", "l:f:1:0"]


def test_apply_from_the_list_and_undo(conn):
    bot.handle_callback(conn, "v:1")

    reply = bot.handle_list_callback(conn, "l:a:1:0")

    assert status(conn) == "applied" and reply.changed == 1
    assert "Brak." in reply.text
    assert callbacks(reply.buttons) == ["l:u:1:0"]
    bot.handle_list_callback(conn, "l:u:1:0")
    assert status(conn) == "saved"


def test_skip_from_the_list_asks_for_a_reason(conn):
    bot.handle_callback(conn, "v:1")

    reply = bot.handle_list_callback(conn, "l:s:1:0")
    assert "l:r:1:0:tech" in callbacks(reply.buttons) and status(conn) == "saved"

    bot.handle_list_callback(conn, "l:r:1:0:tech")
    assert status(conn) == "skipped"
    assert db.status_history(conn, 1)[-1]["reason"] == "tech"


def test_remove_from_the_list_returns_to_undecided_and_can_be_undone(conn):
    bot.handle_callback(conn, "v:1")

    bot.handle_list_callback(conn, "l:d:1:0")
    assert status(conn) == "shown"
    assert bot.effective_statuses(conn, 1)[-1][0] == "shown"

    bot.handle_list_callback(conn, "l:u:1:0")
    assert status(conn) == "saved"


def test_old_list_does_not_change_a_decided_offer(conn):
    bot.handle_callback(conn, "v:1")
    bot.handle_callback(conn, "a:1")

    reply = bot.handle_list_callback(conn, "l:d:1:0")

    assert status(conn) == "applied" and reply.changed is None


def test_long_list_is_paged(conn):
    for n in range(2, 12):
        add_saved(conn, n, message_id=100 + n)

    text, buttons = bot.saved_view(conn)
    assert "<b>8.</b>" in text and "<b>9.</b>" not in text
    assert buttons[-1][1][0] == "1/2"

    text, _ = bot.saved_view(conn, page=1)
    assert "<b>9.</b>" in text and "<b>8.</b>" not in text


class ListTelegram(FakeTelegram):
    def edit_text(self, message_id, text, buttons=None):
        self.calls.append(("text", message_id))

    def send_message(self, text, silent=False, buttons=None, reply_to=None):
        self.calls.append(("send", reply_to))
        return 1


def tap(data, message_id):
    return {"callback_query": {"id": "c", "data": data,
                               "message": {"message_id": message_id, "chat": {"id": 42}}}}


def test_list_action_updates_the_list_and_the_offer_message(conn):
    bot.handle_callback(conn, "v:1")
    tg = ListTelegram()

    bot.handle_update(conn, tg, tap("l:a:1:0", message_id=500))

    assert tg.calls == [("answer", "✅ Aplikowałem"), ("text", 500), ("edit", 10)]


def test_locate_replies_to_the_offer_message(conn):
    bot.handle_callback(conn, "v:1")
    tg = ListTelegram()

    bot.handle_update(conn, tg, tap("l:f:1:0", message_id=500))

    assert tg.calls == [("answer", ""), ("send", 10)]
