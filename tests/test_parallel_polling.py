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
