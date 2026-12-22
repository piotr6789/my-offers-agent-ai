import threading
import time

from offers_agent import cli, db, http
from offers_agent.http import PoliteClient




def _make_sources():
    from offers_agent.sources.base import Source

    class Slow(Source):
        def __init__(self, name, thread_safe=True):
            super().__init__(client=None)
            self.name = name
            self.thread_safe = thread_safe
            self.threads = set()

        def discover(self):
            self.threads.add(threading.current_thread().name)
            time.sleep(0.3)
            return ["u1"]

        def fetch(self, url):
            return None

    return Slow


def test_independent_sources_poll_in_parallel(tmp_path):
    Slow = _make_sources()
    path = tmp_path / "t.db"
    conn = db.connect(path)
    sources = [Slow("a"), Slow("b"), Slow("c")]

    started = time.monotonic()
    cli.poll_sources(conn, sources, {}, path)
    elapsed = time.monotonic() - started

    assert elapsed < 0.8  # three 0.3 s sources would take 0.9 s one after another
    assert {s.name for s in sources} == {r["source"] for r in db.source_states(conn)}


def test_non_thread_safe_sources_run_in_the_calling_thread(tmp_path):
    Slow = _make_sources()
    path = tmp_path / "t.db"
    conn = db.connect(path)
    mail = Slow("mail", thread_safe=False)

    cli.poll_sources(conn, [Slow("a"), Slow("b"), mail], {}, path)

    assert mail.threads == {threading.current_thread().name}


def test_one_failing_source_does_not_stop_the_others(tmp_path):
    Slow = _make_sources()
    path = tmp_path / "t.db"
    conn = db.connect(path)

    class Broken(Slow):
        def discover(self):
            raise RuntimeError("layout changed")

    cli.poll_sources(conn, [Broken("bad"), Slow("good")], {}, path)

    states = {r["source"]: r for r in db.source_states(conn)}
    assert states["bad"]["last_error"].startswith("RuntimeError")
    assert states["good"]["baselined_at"]


def test_delay_is_kept_per_host(monkeypatch):
    sleeps = []
    clock = [100.0]
    monkeypatch.setattr(http.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(http.time, "sleep", lambda s: sleeps.append(round(s, 2)))
    client = PoliteClient(delay=1.0)

    class Resp:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

    monkeypatch.setattr(client._http, "get", lambda url, headers=None: Resp())

    client.get_text("https://a.example/1")  # first request: no wait
    client.get_text("https://b.example/1")  # other host: no wait
    client.get_text("https://a.example/2")  # same host again: waits the full delay
    assert sleeps == [1.0]


def test_daily_source_runs_once_after_its_hour(tmp_path):
    from datetime import UTC, datetime, time

    from offers_agent.sources.base import Source

    class Daily(Source):
        name = "daily"
        daily_at = time(20, 0)
        calls = 0

        def discover(self):
            Daily.calls += 1
            return ["u1"]

        def fetch(self, url):
            return None

    path = tmp_path / "t.db"
    conn = db.connect(path)
    source = Daily(client=None)
    # Warsaw is UTC+1 in December: 18:59 UTC = 19:59, 19:00 UTC = 20:00.
    before = datetime(2026, 12, 22, 18, 59, tzinfo=UTC)
    evening = datetime(2026, 12, 22, 19, 0, tzinfo=UTC)
    later = datetime(2026, 12, 22, 21, 30, tzinfo=UTC)
    next_day = datetime(2026, 12, 23, 19, 5, tzinfo=UTC)

    for now in (before, evening, later, next_day):
        cli.poll_sources(conn, [source], {}, path, now=now)

    assert Daily.calls == 2  # 22nd at 20:00 and 23rd at 20:05; not before, not twice


def test_eldorado_is_a_daily_evening_source():
    from datetime import time

    from offers_agent.sources.czyjesteldorado import CzyJestEldorado

    assert CzyJestEldorado.daily_at == time(20, 0)
