from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from offers_agent import bot, cli, db, health, quiet
from offers_agent.pipeline import ScoreStats, poll_source, score_pending
from tests.test_pipeline import FakeSource, make_offer

RATES = {"EUR": 4.5}


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


@pytest.fixture(autouse=True)
def daytime(monkeypatch):
    monkeypatch.setattr(quiet, "is_quiet", lambda now=None: False)


class Inbox:
    def __init__(self):
        self.messages = []

    def __call__(self, text, silent):
        self.messages.append((text, silent))

    @property
    def texts(self):
        return [text for text, _ in self.messages]


def state(conn, name="fake"):
    return {row["source"]: row for row in db.source_states(conn)}[name]


# --- sources ------------------------------------------------------------------------

def test_empty_listing_counts_as_failure_and_clean_poll_resets(conn):
    poll_source(conn, FakeSource(["u1"]))
    poll_source(conn, FakeSource([]))
    poll_source(conn, FakeSource([]))
    assert state(conn)["consecutive_failures"] == 2
    assert state(conn)["last_error"] == "listing returned no offers"

    poll_source(conn, FakeSource(["u1"]))
    assert state(conn)["consecutive_failures"] == 0


def test_all_fetches_failing_is_an_error(conn):
    poll_source(conn, FakeSource(["u1"]))
    poll_source(conn, FakeSource(["u1", "u2"], failing={"u2"}))
    assert state(conn)["last_error"] == "all 1 offer fetches failed"


def test_source_failure_alert_is_sent_once_and_resolved(conn):
    poll_source(conn, FakeSource(["u1"]))
    inbox = Inbox()
    for _ in range(health.SOURCE_FAIL_THRESHOLD + 2):
        poll_source(conn, FakeSource([]))
        health.check_sources(conn, inbox, ["fake"])
    assert len(inbox.messages) == 1
    text, silent = inbox.messages[0]
    assert "fake" in text and "listing returned no offers" in text and not silent

    poll_source(conn, FakeSource(["u1"]))
    health.check_sources(conn, inbox, ["fake"])
    assert inbox.messages[-1] == ("✅ <b>fake</b> znów działa.", True)
    assert health.open_alerts(conn) == []


def test_flaky_source_is_reported_only_after_failing_for_the_grace_period(conn, monkeypatch):
    grace = timedelta(hours=6)
    monkeypatch.setitem(health.FAIL_GRACE, "fake", grace)
    poll_source(conn, FakeSource(["u1"]))
    inbox = Inbox()
    for _ in range(health.SOURCE_FAIL_THRESHOLD + 2):
        poll_source(conn, FakeSource([]))
    started = datetime.fromisoformat(state(conn)["failing_since"])

    health.check_sources(conn, inbox, ["fake"], now=started + grace - timedelta(minutes=1))
    assert inbox.messages == []

    health.check_sources(conn, inbox, ["fake"], now=started + grace)
    assert len(inbox.messages) == 1 and "nieudanych pobrań" in inbox.texts[0]

    # The open alert is not "resolved" by anything but a successful poll.
    health.check_sources(conn, inbox, ["fake"], now=started)
    assert len(inbox.messages) == 1

    poll_source(conn, FakeSource(["u1"]))
    health.check_sources(conn, inbox, ["fake"])
    assert "znów działa" in inbox.texts[-1]
    assert state(conn)["failing_since"] is None


def test_alert_is_silent_during_quiet_hours(conn, monkeypatch):
    monkeypatch.setattr(quiet, "is_quiet", lambda now=None: True)
    inbox = Inbox()
    health.set_alert(conn, inbox, "x", True, "problem")
    assert inbox.messages == [("problem", True)]


def test_stale_source_alert(conn):
    poll_source(conn, FakeSource(["u1"]))
    inbox = Inbox()
    later = datetime.now(UTC) + health.DEFAULT_STALE_AFTER + timedelta(hours=1)
    health.check_sources(conn, inbox, ["fake"], now=later)
    assert "brak nowych ofert od 73 h" in inbox.texts[0]

    # A new URL restarts the clock.
    poll_source(conn, FakeSource(["u1", "u2"], offers={"u2": make_offer("u2")}))
    health.check_sources(conn, inbox, ["fake"])
    assert "znów pojawiają się nowe oferty" in inbox.texts[-1]


def test_unbaselined_source_is_not_checked(conn):
    inbox = Inbox()
    health.check_sources(conn, inbox, ["justjoin"])
    assert inbox.messages == []


# --- poll loop and watchdog ---------------------------------------------------------------

def test_repeated_cycle_crashes_alert(conn):
    inbox = Inbox()
    for _ in range(health.CYCLE_FAIL_THRESHOLD):
        health.cycle_finished(conn, inbox, 15, error="RuntimeError: boom")
    assert len(inbox.messages) == 1 and "boom" in inbox.texts[0]
    health.cycle_finished(conn, inbox, 15)
    assert "znów przechodzą" in inbox.texts[-1]


def run_bot(dog, conn, inbox, start, minutes):
    """Tick the watchdog every minute like the bot's long-poll loop does."""
    for m in range(minutes + 1):
        dog.tick(conn, inbox, now=start + timedelta(minutes=m))


def test_watchdog_alerts_when_poller_stops_and_resolves(conn):
    inbox = Inbox()
    start = datetime.now(UTC)
    dog = health.Watchdog(now=start)
    run_bot(dog, conn, inbox, start, 60)  # poller never ran: nothing to report
    assert inbox.messages == []

    health.cycle_finished(conn, None, 15)
    t0 = datetime.now(UTC)
    run_bot(dog, conn, inbox, t0, 44)
    assert inbox.messages == []
    run_bot(dog, conn, inbox, t0 + timedelta(minutes=45), 30)
    assert len(inbox.messages) == 1 and "Agent nie skończył cyklu od 4" in inbox.texts[0]

    health.cycle_finished(conn, None, 15)
    dog.tick(conn, inbox, now=datetime.now(UTC) + timedelta(minutes=1))
    assert inbox.texts[-1] == "✅ Agent znów działa."


def test_watchdog_grace_after_start_and_wake_up(conn):
    inbox = Inbox()
    health.cycle_finished(conn, None, 15)
    old = (datetime.now(UTC) - timedelta(hours=10)).isoformat()
    db.kv_set(conn, health.LAST_CYCLE_KEY, old)  # e.g. the PC was off overnight
    start = datetime.now(UTC)
    dog = health.Watchdog(now=start)

    run_bot(dog, conn, inbox, start, 40)  # bot just started: poller gets time
    assert inbox.messages == []

    # The machine sleeps for 3 hours, then wakes up: grace period starts again.
    wake = start + timedelta(minutes=40, hours=3)
    run_bot(dog, conn, inbox, wake, 40)
    assert inbox.messages == []
    caught_up = wake + timedelta(minutes=30)  # poller finishes a cycle in time
    db.kv_set(conn, health.LAST_CYCLE_KEY, caught_up.isoformat())
    run_bot(dog, conn, inbox, wake + timedelta(minutes=41), 30)
    assert inbox.messages == []


def test_watchdog_alerts_after_grace_if_poller_never_recovers(conn):
    inbox = Inbox()
    health.cycle_finished(conn, None, 15)
    db.kv_set(conn, health.LAST_CYCLE_KEY, (datetime.now(UTC) - timedelta(hours=10)).isoformat())
    start = datetime.now(UTC)
    dog = health.Watchdog(now=start)
    run_bot(dog, conn, inbox, start, 46)
    assert len(inbox.messages) == 1


def test_watchdog_limit_follows_interval(conn):
    health.cycle_finished(conn, None, 30)
    assert health.watchdog_limit(conn) == timedelta(minutes=90)


def test_health_command_exit_code(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    health.cycle_finished(conn, None, 15)
    assert cli.main(["health"]) == 0
    old = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    db.kv_set(conn, health.LAST_CYCLE_KEY, old)
    assert cli.main(["health"]) == 1


# --- LLM ------------------------------------------------------------------------------------

def response(status):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return httpx.Response(status, request=request)


def no_credits():
    return anthropic.BadRequestError(
        "Your credit balance is too low to access the Anthropic API.",
        response=response(400),
        body=None,
    )


@pytest.fixture
def pending(conn):
    poll_source(conn, FakeSource(["https://old"]))
    poll_source(
        conn,
        FakeSource(["a", "b"], offers={"a": make_offer("a"), "b": make_offer("b")}),
    )
    return conn


@pytest.mark.parametrize(
    "error",
    [no_credits(), anthropic.AuthenticationError("bad key", response=response(401), body=None)],
)
def test_blocking_api_error_stops_scoring_without_burning_attempts(pending, error):
    calls = []

    def failing(offer):
        calls.append(offer)
        raise error

    for _ in range(5):
        stats = score_pending(pending, failing, RATES)
        assert stats.blocking_error and stats.deferred == 1
    assert len(calls) == 5  # one call per cycle, the rest waits
    attempts = pending.execute("SELECT MAX(score_attempts) FROM offers").fetchone()[0]
    assert attempts == 0
    assert db.pending_notifications(pending) == []  # nothing goes out unscored


def test_llm_blocked_alert_and_recovery(conn):
    inbox = Inbox()
    blocked = ScoreStats(deferred=2, api_errors=1, blocking_error="credit balance is too low")
    health.check_llm(conn, inbox, blocked, 10, 500)
    health.check_llm(conn, inbox, blocked, 10, 500)
    health.check_llm(conn, inbox, ScoreStats(), 10, 500)  # nothing scored: state kept
    assert len(inbox.messages) == 1 and "kredyty" in inbox.texts[0]

    health.check_llm(conn, inbox, ScoreStats(scored=1), 10, 500)
    assert inbox.texts[-1] == "✅ Claude API znów ocenia oferty."


def test_transient_llm_errors_alert_after_threshold(conn):
    inbox = Inbox()
    for _ in range(health.LLM_FAIL_THRESHOLD):
        health.check_llm(conn, inbox, ScoreStats(deferred=1, api_errors=1), 10, 500)
    assert len(inbox.messages) == 1 and "błędy od 3 cykli" in inbox.texts[0]


def test_daily_cap_alert_once_per_day(conn):
    inbox = Inbox()
    day = datetime(2026, 12, 1, 12, tzinfo=UTC)
    for _ in range(3):
        health.check_llm(conn, inbox, ScoreStats(capped=4, scored=1), 10, 500, now=day)
    health.check_llm(conn, inbox, ScoreStats(capped=4), 10, 500, now=day + timedelta(days=1))
    assert len(inbox.messages) == 2 and "limit 500" in inbox.texts[0]


def usage(input_tokens=0, output_tokens=0, cache_write=0, cache_read=0):
    return SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_creation_input_tokens=cache_write,
        cache_read_input_tokens=cache_read,
    )


def test_usage_cost_for_haiku():
    cost = health._usage_cost(
        "claude-haiku-5-5", usage(1_000_000, 1_000_000, 1_000_000, 1_000_000)
    )
    assert cost == pytest.approx(0.10 + 0.50 + 0.125 + 0.01)
    assert health._usage_cost("some-other-model", usage(10)) is None


def test_budget_warning_at_80_percent(conn):
    inbox = Inbox()
    health.record_llm_usage(conn, "claude-haiku-5-5", usage(output_tokens=7_000_000))  # $3.50
    health.check_llm(conn, inbox, ScoreStats(scored=1), 5, 500)
    assert inbox.messages == []
    health.record_llm_usage(conn, "claude-haiku-5-5", usage(output_tokens=1_000_000))  # $4.00
    health.check_llm(conn, inbox, ScoreStats(scored=1), 5, 500)
    health.check_llm(conn, inbox, ScoreStats(scored=1), 5, 500)
    assert len(inbox.messages) == 1 and "$4.00" in inbox.texts[0] and "80%" in inbox.texts[0]
    assert health.llm_costs(conn)[0] == pytest.approx(4.0)


# --- report ----------------------------------------------------------------------------------

def test_report_lists_sources_offers_costs_and_alerts(pending):
    health.cycle_finished(pending, None, 15)
    health.record_llm_usage(pending, "claude-haiku-5-5", usage(output_tokens=10_000))
    health.set_alert(pending, Inbox(), "source_fail:fake", True, "x")

    text = health.build_report(pending, health.ReportContext(["fake", "justjoin"], 10))

    assert "✅ fake: 3 / 2" in text  # 3 new URLs (incl. baseline), 2 offers
    assert "⏳ jeszcze nie pobrane justjoin" in text
    assert "Nowe: 1, duplikaty: 1" in text and "czekają: 1" in text  # same title+company
    assert "$0.005" in text and "budżet $10.00" in text
    assert "source_fail:fake" in text


def test_daily_report_once_a_day_after_nine(conn):
    inbox = Inbox()
    ctx = health.ReportContext(["fake"], 10)

    def warsaw(day, hour):
        return datetime(2026, 12, day, hour, tzinfo=quiet.WARSAW).astimezone(UTC)

    health.daily_report(conn, inbox, ctx, now=warsaw(1, 8))
    assert inbox.messages == []
    health.daily_report(conn, inbox, ctx, now=warsaw(1, 9))
    health.daily_report(conn, inbox, ctx, now=warsaw(1, 15))
    health.daily_report(conn, inbox, ctx, now=warsaw(2, 10))
    assert len(inbox.messages) == 2 and all(silent for _, silent in inbox.messages)


def test_status_command(conn):
    assert "Stan agenta" in bot.handle_command(conn, "/status")
    assert "/status" in bot.handle_command(conn, "/pomoc")


def test_sleep_until_follows_the_wall_clock(monkeypatch):
    """After the machine wakes up, the wall clock has jumped: stop waiting at once."""
    clock = {"now": 1000.0}
    naps = []

    def fake_sleep(seconds):
        naps.append(seconds)
        clock["now"] += seconds
        if len(naps) == 2:
            clock["now"] += 3 * 3600  # the PC slept for 3 hours during this nap

    monkeypatch.setattr(cli.time, "time", lambda: clock["now"])
    monkeypatch.setattr(cli.time, "sleep", fake_sleep)

    cli.sleep_until(1000.0 + 15 * 60)

    assert naps == [30, 30]


def test_stale_alert_repeats_every_72h_until_resolved(conn):
    poll_source(conn, FakeSource(["u1"]))
    inbox = Inbox()
    start = datetime.now(UTC)
    for hours in (73, 100, 144, 146, 219):
        health.check_sources(conn, inbox, ["fake"], now=start + timedelta(hours=hours))
    # Opened at 73 h, repeated at 146 h (73 h later) and at 219 h.
    assert [t.split(" h.")[0][-3:].strip() for t in inbox.texts] == ["73", "146", "219"]

    poll_source(conn, FakeSource(["u1", "u2"]))
    health.check_sources(conn, inbox, ["fake"])
    assert health.open_alerts(conn) == []
    assert db.kv_get(conn, "alert_reminded:source_stale:fake") is None


def test_stale_reminder_waits_for_the_end_of_quiet_hours(conn, monkeypatch):
    poll_source(conn, FakeSource(["u1"]))
    inbox = Inbox()
    start = datetime.now(UTC)
    health.check_sources(conn, inbox, ["fake"], now=start + timedelta(hours=73))
    monkeypatch.setattr(quiet, "is_quiet", lambda now=None: True)
    health.check_sources(conn, inbox, ["fake"], now=start + timedelta(hours=150))
    assert len(inbox.messages) == 1


@pytest.mark.parametrize(
    "recorded, expected",
    [
        (["email_last_mail", "email_last_parsed"], "tylko oferty, które już znam"),
        (["email_last_mail"], "sprawdź parser"),
        ([], "Nie przyszedł żaden mail"),
    ],
)
def test_stale_email_source_says_what_to_check(conn, recorded, expected):
    db.record_poll(conn, "indeed", baselined=True)
    later = datetime.now(UTC) + timedelta(hours=80)
    for kind in recorded:
        db.kv_set(conn, f"{kind}:indeed", (later - timedelta(hours=5)).isoformat())
    inbox = Inbox()
    health.check_sources(conn, inbox, ["indeed"], now=later)
    assert expected in inbox.texts[0]


def test_poller_is_healthy_right_after_start_despite_old_last_cycle(conn):
    health.cycle_finished(conn, None, 15)
    old = datetime.now(UTC) - timedelta(hours=10)  # the PC was off overnight
    db.kv_set(conn, health.LAST_CYCLE_KEY, old.isoformat())
    assert health.poller_stalled(conn) is not None  # without a start record: "stalled"

    health.poller_started(conn)

    assert health.poller_stalled(conn) is None  # first cycle is catching up, not stuck


def test_first_cycle_hanging_after_start_is_still_detected(conn):
    health.cycle_finished(conn, None, 15)
    started = datetime.now(UTC)
    health.poller_started(conn, now=started)
    db.kv_set(conn, health.LAST_CYCLE_KEY, (started - timedelta(hours=10)).isoformat())

    assert health.poller_stalled(conn, now=started + timedelta(minutes=40)) is None
    assert health.poller_stalled(conn, now=started + timedelta(minutes=46)) is not None


def test_finished_cycle_after_start_resets_silence(conn):
    started = datetime.now(UTC) - timedelta(hours=2)
    health.poller_started(conn, now=started)
    health.cycle_finished(conn, None, 15)  # a cycle finished just now
    assert health.poller_stalled(conn) is None
