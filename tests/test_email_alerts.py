"""E-mail alert parsers and sources. Fixtures mimic the real alert layouts (checked on
real e-mails on 2026-12-01) but contain no personal data."""

from email.message import EmailMessage

import httpx
import pytest

from offers_agent import db
from offers_agent.models import Offer, WorkMode
from offers_agent.pipeline import poll_source
from offers_agent.scoring import HEADER_ONLY_LABEL, apply_rules, offer_prompt
from offers_agent.sources.email_alerts import (
    BulldogJobAlerts,
    LinkedInAlerts,
    PracujAlerts,
    parse_bulldogjob,
    parse_indeed,
    parse_linkedin,
    parse_pracuj,
    parse_theprotocol,
    parse_useme,
)
from tests.test_scoring import assessment


def mail(html: str, sender="alerts@example.com") -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["Subject"] = "alert"
    msg.set_content("plain version")
    msg.add_alternative(html, subtype="html")
    return msg


LINKEDIN_HTML = """
<html><head><style>.x{color:red}</style></head><body>
<p>Twój alert o ofertach pracy został utworzony:</p>
<a href="https://www.linkedin.com/comm/feed/"><img alt="LinkedIn"></a>
<table>
 <tr><td><a href="https://www.linkedin.com/comm/jobs/view/111?trk=a&amp;x=1"><img alt="Acme"></a></td>
     <td><a href="https://www.linkedin.com/comm/jobs/view/111?trk=b">Senior .NET Developer - Remote</a>
         <p>Acme · Kraków, Woj. Małopolskie, Polska</p>
         <img alt="ikona radaru"><p>Aktywnie rekrutuje</p></td></tr>
 <tr><td><a href="https://www.linkedin.com/comm/jobs/view/222?trk=c">Fullstack Developer</a>
         <p>Beta Soft · Polska</p><p>5 kontaktów</p></td></tr>
 <tr><td><a href="https://www.linkedin.com/comm/jobs/view/111?again">Senior .NET Developer - Remote</a></td></tr>
</table>
<a href="https://www.linkedin.com/comm/jobs/search-results/">Zobacz wszystkie oferty pracy</a>
</body></html>
"""

PRACUJ_HTML = """
<html><body>
<a href="https://www.pracuj.pl/praca/dev-warszawa,oferta,1001?sendid=1"><img alt="logo firmy"></a>
<div><a href="https://www.pracuj.pl/praca/dev-warszawa,oferta,1001?sendid=1" class="anchor">
  <span class="exclamation_mark_icon">!</span> Software Developer (Angular, .NET) </a></div>
<div><a href="https://www.pracuj.pl/praca/dev-warszawa,oferta,1001?sendid=1" class="anchor salary_color">180-200 zł netto (+ VAT) / godz.</a></div>
<div><a href="https://www.pracuj.pl/praca/dev-warszawa,oferta,1001?sendid=1" class="anchor employer_color">Team Sp. z o.o.</a>
  <span class="city_text salary_color workplace">Warszawa</span></div>
<!-- next offer -->
<div><a href="https://www.pracuj.pl/praca/fs-katowice,oferta,1002?sendid=1" class="anchor">Fullstack Developer</a></div>
<div><a href="https://www.pracuj.pl/praca/fs-katowice,oferta,1002?sendid=1" class="anchor salary_color">11&#160;000-16&#160;500 zł brutto / mies.</a></div>
<div><a href="https://www.pracuj.pl/praca/fs-katowice,oferta,1002?sendid=1" class="anchor employer_color">Shiji</a>
  <span class="city_text workplace">Katowice</span></div>
<div><a href="https://www.pracuj.pl/praca/ai-krakow,oferta,1003?sendid=1" class="anchor">Senior AI Engineer</a></div>
<div><a href="https://www.pracuj.pl/praca/ai-krakow,oferta,1003?sendid=1" class="anchor employer_color">ALTEN</a>
  <span class="city_text workplace">Kraków</span></div>
<a href="http://it.pracuj.pl/praca?its=backend">Więcej ofert</a>
</body></html>
"""

BULLDOG_HTML = """
<html><body><p>Here are a few job postings you might like!</p>
<p><a href="https://email.bulldogjob.com/CL0/https:%2F%2Fbulldogjob.com%2Fcompanies%2Fjobs%2F268036-senior-python-web-developer-krakow-teamquest%3Futm_medium=email/1/0102-abc/xyz=452"><strong>Senior Python Web Developer</strong></a>
<span>
- TeamQuest
</span><span>
- 15k - 25k PLN
</span><span>
- Kraków
</span></p>
<p><a href="https://email.bulldogjob.com/CL0/https:%2F%2Fbulldogjob.com%2Fcompanies%2Fjobs%2F261072-senior-java-developer/1/0102/abc"><strong>Senior Java Developer</strong></a><span>
- Luxoft
</span><span>
- Remote
</span></p>
<a href="https://email.bulldogjob.com/CL0/https:%2F%2Fbulldogjob.com%2Faccount%2Fjobs%2Fabc/1/x">Browse more</a>
</body></html>
"""

PROTOCOL_HTML = """
<html><body>
<div class="primary_color">Nowe oferty dla obserwowanego wyszukiwania</div>
<a href="https://theprotocol.it/szczegoly/praca/data-architect-warszawa,oferta,01000000-aaaa-0001?utm_source=jobalert" class="primary_blue_color">Data Architect</a>
<a href="https://theprotocol.it/szczegoly/praca/data-architect-warszawa,oferta,01000000-aaaa-0001?utm_source=jobalert" class="primary_color">Acme Sp. z o.o. Sp. k. - Warszawa, Śródmieście</a>
<a href="https://theprotocol.it/szczegoly/praca/ai-builder-warszawa,oferta,01000000-aaaa-0002?utm_source=jobalert" class="primary_blue_color">AI Product Builder</a>
<a href="https://theprotocol.it/szczegoly/praca/ai-builder-warszawa,oferta,01000000-aaaa-0002?utm_source=jobalert" class="salary_color">maks. 180 zł / godz.</a>
<a href="https://theprotocol.it/szczegoly/praca/ai-builder-warszawa,oferta,01000000-aaaa-0002?utm_source=jobalert" class="primary_color">Beta Resources sp. z o.o. - Warszawa</a>
<div class="primary_color">Inne oferty wybrane dla Ciebie</div>
<a href="https://theprotocol.it/szczegoly/praca/admin-poznan,oferta,01000000-aaaa-0003?sug=ja_offer_bd_1" class="primary_blue_color">Administrator IT</a>
<a href="https://theprotocol.it/szczegoly/praca/admin-poznan,oferta,01000000-aaaa-0003?sug=ja_offer_bd_1" class="salary_color">120 - 160 zł / godz.</a>
<a href="https://theprotocol.it/szczegoly/praca/admin-poznan,oferta,01000000-aaaa-0003?sug=ja_offer_bd_1" class="primary_color">B2B.NET S.A. - Poznań</a>
<a href="https://theprotocol.it/praca?utm_source=jobalert">Więcej ofert</a>
<a href="https://theprotocol.it/account/saved-searches">przejdź do konta</a>
</body></html>
"""

INDEED_HTML = """
<html><body>
<a href="https://cts.indeed.com/v3/abc">Szukaj ofert pracy</a>
<h2>2 nowe oferty pracy: programista</h2>
<table>
 <tr><td><a href="https://pl.indeed.com/rc/clk/dl?jk=61abe450c34bc928&amp;from=ja&amp;qd=xyz" class="strong-text-link">Senior IT Architect</a>
     <div>SCALO</div><div>Warszawa, mazowieckie</div><div>150-160 PLN za godzinę</div><div>Dodano przed chwilą</div></td></tr>
 <tr><td><a href="https://pl.indeed.com/rc/clk/dl?jk=0123456789abcdef&amp;from=ja&amp;qd=xyz" class="strong-text-link">Junior Developer</a>
     <div>Gamma</div><div>Poznań, wielkopolskie</div><div>2 dni temu</div></td></tr>
</table>
<a href="https://pl.indeed.com/jobs?q=programista&amp;from=ja">Przeglądaj wszystkie oferty</a>
</body></html>
"""

INDEED_ACTIVATED_HTML = """
<html><body><p>Twoje powiadomienie jest aktywne</p>
<a href="https://engage.indeed.com/f/a/opaque-token~~/AAR9hBA~/xyz">Lead Power Platform Developer</a>
<div>Commoditech</div><div>- Warszawa, mazowieckie</div>
</body></html>
"""


# --- parsers -------------------------------------------------------------------------------

def test_parse_linkedin():
    offers = parse_linkedin(mail(LINKEDIN_HTML))
    assert [(o.external_id, o.title, o.company, o.location) for o in offers] == [
        ("111", "Senior .NET Developer - Remote", "Acme", "Kraków, Woj. Małopolskie, Polska"),
        ("222", "Fullstack Developer", "Beta Soft", "Polska"),
    ]
    first = offers[0]
    assert first.url == "https://www.linkedin.com/jobs/view/111/"
    assert first.header_only and first.source == "linkedin"
    assert first.work_mode == WorkMode.REMOTE


def test_parse_pracuj():
    offers = parse_pracuj(mail(PRACUJ_HTML))
    assert [(o.external_id, o.title, o.company, o.location) for o in offers] == [
        ("1001", "Software Developer (Angular, .NET)", "Team Sp. z o.o.", "Warszawa"),
        ("1002", "Fullstack Developer", "Shiji", "Katowice"),
        ("1003", "Senior AI Engineer", "ALTEN", "Kraków"),
    ]
    b2b, employment, no_salary = offers
    assert b2b.url == "https://www.pracuj.pl/praca/dev-warszawa,oferta,1001"
    assert (b2b.rate_min, b2b.rate_max, b2b.rate_unit, b2b.contract_types) == (
        180, 200, "hour", ["b2b"]
    )
    assert (employment.rate_min, employment.rate_max, employment.rate_unit) == (11000, 16500, "month")
    assert employment.contract_types == []  # "brutto" = employment contract
    assert no_salary.rate_min is None and all(o.header_only for o in offers)


def test_parse_bulldogjob():
    offers = parse_bulldogjob(mail(BULLDOG_HTML))
    assert [(o.external_id, o.title, o.company, o.location) for o in offers] == [
        ("268036", "Senior Python Web Developer", "TeamQuest", "Kraków"),
        ("261072", "Senior Java Developer", "Luxoft", "Remote"),
    ]
    assert offers[0].url == (
        "https://bulldogjob.com/companies/jobs/268036-senior-python-web-developer-krakow-teamquest"
    )


def test_parse_theprotocol():
    offers = parse_theprotocol(mail(PROTOCOL_HTML))
    assert [(o.external_id, o.title, o.company, o.location) for o in offers] == [
        ("01000000-aaaa-0001", "Data Architect", "Acme Sp. z o.o. Sp. k.", "Warszawa, Śródmieście"),
        ("01000000-aaaa-0002", "AI Product Builder", "Beta Resources sp. z o.o.", "Warszawa"),
        ("01000000-aaaa-0003", "Administrator IT", "B2B.NET S.A.", "Poznań"),
    ]
    plain, capped, ranged = offers
    assert plain.url == "https://theprotocol.it/szczegoly/praca/data-architect-warszawa,oferta,01000000-aaaa-0001"
    assert plain.rate_min is None and plain.rate_max is None and plain.header_only
    # "maks." shows only the top of the range: no minimum may be invented
    assert (capped.rate_min, capped.rate_max, capped.rate_unit) == (None, 180, "hour")
    assert (ranged.rate_min, ranged.rate_max, ranged.rate_unit) == (120, 160, "hour")


def test_parse_indeed():
    offers = parse_indeed(mail(INDEED_HTML))
    assert [(o.external_id, o.title, o.company, o.location) for o in offers] == [
        ("61abe450c34bc928", "Senior IT Architect", "SCALO", "Warszawa, mazowieckie"),
        ("0123456789abcdef", "Junior Developer", "Gamma", "Poznań, wielkopolskie"),
    ]
    first, second = offers
    assert first.url == "https://pl.indeed.com/viewjob?jk=61abe450c34bc928"
    assert (first.rate_min, first.rate_max, first.rate_unit) == (150, 160, "hour")
    assert second.rate_min is None and all(o.header_only for o in offers)


def test_indeed_activation_email_has_no_offers():
    # sample offers there sit behind opaque tracking links without an offer id
    assert parse_indeed(mail(INDEED_ACTIVATED_HTML)) == []


def test_non_alert_email_gives_no_offers():
    welcome = mail("<p>Witamy w serwisie!</p><a href='https://example.com'>Zaloguj</a>")
    assert (
        parse_linkedin(welcome) == parse_pracuj(welcome) == parse_bulldogjob(welcome)
        == parse_theprotocol(welcome) == parse_indeed(welcome) == []
    )


# --- sources --------------------------------------------------------------------------------

class FakeMailbox:
    def __init__(self, messages):
        self.messages = messages  # list of (uid, EmailMessage)
        self.calls = []

    def fetch_new(self, senders, after_uid, uidvalidity):
        self.calls.append((senders, after_uid, uidvalidity))
        return "7", [(uid, m.as_bytes()) for uid, m in self.messages if uid > after_uid]


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def test_alerts_are_delivered_from_the_first_poll_and_position_is_saved(conn):
    mailbox = FakeMailbox([(5, mail(LINKEDIN_HTML))])
    source = LinkedInAlerts(None, mailbox, conn)

    stats = poll_source(conn, source)

    assert (stats.baselined, stats.stored) == (0, 2)  # no silent baseline for alerts
    assert db.kv_get(conn, "email_position:linkedin") == "7:5"
    assert db.is_baselined(conn, "linkedin")

    mailbox.messages.append((9, mail(PRACUJ_HTML)))  # not a LinkedIn layout: 0 offers
    stats = poll_source(conn, source)
    assert mailbox.calls[-1] == (("linkedin.com",), 5, "7")
    assert stats.stored == 0
    assert db.kv_get(conn, "email_position:linkedin") == "7:9"


def test_empty_inbox_is_not_a_source_error(conn):
    poll_source(conn, PracujAlerts(None, FakeMailbox([]), conn))
    state = db.source_states(conn)[0]
    assert state["last_error"] is None and state["consecutive_failures"] == 0


def test_mailbox_failure_is_reported_and_position_kept(conn):
    class Broken:
        def fetch_new(self, *args):
            raise OSError("imap login failed")

    db.kv_set(conn, "email_position:pracuj", "7:3")
    with pytest.raises(OSError):
        poll_source(conn, PracujAlerts(None, Broken(), conn))
    assert db.kv_get(conn, "email_position:pracuj") == "7:3"


class FakeClient:
    def __init__(self, page=None, error=None):
        self.page, self.error = page, error

    def get_text(self, url):
        if self.error:
            raise self.error
        return self.page


JOB_PAGE = """<script type="application/ld+json">{"@type": "JobPosting",
 "title": "Senior Python Web Developer", "description": "<p>Part-time, 20 h/week, B2B</p>",
 "hiringOrganization": {"name": "TeamQuest"}, "employmentType": ["CONTRACTOR"]}</script>"""


def bulldog_offer(conn, client):
    source = BulldogJobAlerts(client, FakeMailbox([(1, mail(BULLDOG_HTML))]), conn)
    url = source.discover()[0]
    return source.fetch(url)


def test_bulldogjob_reads_the_full_offer_page(conn):
    offer = bulldog_offer(conn, FakeClient(page=JOB_PAGE))
    assert not offer.header_only
    assert "20 h/week" in offer.description and offer.contract_types == ["b2b"]
    assert offer.source == "bulldogjob" and offer.external_id == "268036"


@pytest.mark.parametrize(
    "client", [FakeClient(page="<html>no json-ld</html>"), FakeClient(error=httpx.ConnectError("x"))]
)
def test_bulldogjob_falls_back_to_the_email_header(conn, client):
    offer = bulldog_offer(conn, client)
    assert offer.header_only and offer.title == "Senior Python Web Developer"


# --- rules and dedup for header-only offers ---------------------------------------------------

def header_offer(**overrides):
    data = dict(source="pracuj", external_id="1", url="https://x/1", title="Senior .NET Developer",
                company="Acme", header_only=True)
    data.update(overrides)
    return Offer(**data)


def test_header_only_offer_is_not_rejected_for_what_the_header_cannot_say():
    a = assessment(workload="unspecified", b2b_possible="unknown", work_mode="hybrid",
                   office_city="Warszawa", office_days_per_month=8)
    v = apply_rules(a, header_offer(), {})
    assert v.reject_reason is None
    assert HEADER_ONLY_LABEL in v.labels
    assert not any(label.startswith("🏢") for label in v.labels)


def test_header_only_offer_still_rejected_on_readable_rules():
    v = apply_rules(assessment(stack_fit="none"), header_offer(), {})
    assert v.reject_reason == "technologie spoza profilu"
    v = apply_rules(
        assessment(b2b_rate_max=60, rate_currency="PLN", rate_unit="hour"), header_offer(), {}
    )
    assert v.reject_reason == "stawka poniżej 80 PLN/h"


def test_prompt_tells_the_model_there_is_no_description():
    assert "only the job-alert e-mail header" in offer_prompt(header_offer())


def test_full_offer_matching_a_header_only_one_is_stored_separately(conn):
    from tests.test_pipeline import FakeSource

    header = header_offer(external_id="h1", url="https://pracuj/h1")
    full = Offer(source="fake", external_id="f1", url="f1", title="Senior .NET Developer",
                 company="Acme", description="Part-time B2B")
    poll_source(conn, FakeSource(["old"]))
    poll_source(conn, FakeSource(["old", "h1"], offers={"h1": header}))
    poll_source(conn, FakeSource(["old", "h1", "f1"], offers={"f1": full}))

    rows = conn.execute("SELECT id, header_only, possible_duplicate_of FROM offers ORDER BY id").fetchall()
    assert [(r["header_only"], r["possible_duplicate_of"]) for r in rows] == [(1, None), (0, rows[0]["id"])]


def test_useme_gigs_come_from_the_plain_text_part():
    msg = EmailMessage()
    msg["From"] = "useme <alerts@example.com>"
    msg.set_content(
        "W obserwowanych kategoriach pojawiły się nowe zlecenia:\n"
        "Kategoria: [Programowanie](https://useme.com/pl/jobs/category/programowanie-i-it,35/)\n"
        "  * [Sklep w Pythonie - integracja [API]](https://useme.com/pl/jobs/111/)\n"
        "  * [Aplikacja w React](https://useme.com/pl/jobs/222/)\n"
        "Ustawienia: [link](https://useme.com/pl/notifications/settings/)\n"
    )
    msg.add_alternative('<a href="https://tracker.example/lnk/1">Aplikacja</a>', subtype="html")

    offers = parse_useme(msg)

    assert [(o.external_id, o.title) for o in offers] == [
        ("111", "Sklep w Pythonie - integracja [API]"),
        ("222", "Aplikacja w React"),
    ]
    assert offers[0].url == "https://useme.com/pl/jobs/111/"
    assert offers[0].header_only and offers[0].company == ""
    assert offers[0].contract_types == ["freelance"]
