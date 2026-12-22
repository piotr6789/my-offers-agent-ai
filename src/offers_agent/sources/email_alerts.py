"""Job-alert e-mails (Gmail over IMAP, read-only) as offer sources.

Boards that block automated access (LinkedIn by robots.txt, pracuj.pl by anti-bot) are
followed through the alert e-mails they send to the dedicated Gmail. Each board is one
`Source`: `discover()` reads alert e-mails that arrived since the last poll, parses the
offers listed in them and returns their canonical URLs; `fetch()` returns the parsed
offer. Such offers carry only the e-mail header (title, company, place, maybe salary)
and are marked `header_only`. Bulldogjob allows fetching its offer pages, so its
`fetch()` downloads the page and reads the full JSON-LD offer, falling back to the
header when that fails.

The mailbox is opened read-only (EXAMINE + BODY.PEEK): nothing is marked as read,
moved or deleted. Progress is the highest processed IMAP UID per board, stored in `kv`
and saved only after a poll finished (`poll_finished`).
"""

import email
import imaplib
import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from html.parser import HTMLParser
from urllib.parse import unquote

import httpx

from offers_agent import db
from offers_agent.http import PoliteClient
from offers_agent.models import Offer, WorkMode
from offers_agent.sources.base import Source
from offers_agent.sources.jsonld import extract_job_posting, to_offer

log = logging.getLogger(__name__)

IMAP_HOST = "imap.gmail.com"
# On the very first poll of a board, read alerts from this many days back.
FIRST_RUN_DAYS = 7


# --- mailbox ------------------------------------------------------------------------

class Mailbox:
    """Read-only access to the alerts mailbox ("All Mail", so read/archived mails count)."""

    def __init__(self, address: str, app_password: str, host: str = IMAP_HOST) -> None:
        self.address = address
        self.password = app_password.replace(" ", "")
        self.host = host

    def fetch_new(
        self, senders: tuple[str, ...], after_uid: int, uidvalidity: str | None
    ) -> tuple[str, list[tuple[int, bytes]]]:
        """Messages from `senders` with UID > after_uid (or from the last FIRST_RUN_DAYS
        when there is no stored position or the mailbox was rebuilt)."""
        imap = imaplib.IMAP4_SSL(self.host)
        try:
            imap.login(self.address, self.password)
            imap.select(self._all_mail_folder(imap), readonly=True)
            current_validity = imap.untagged_responses.get("UIDVALIDITY", [b"0"])[0].decode()
            if uidvalidity != current_validity:
                after_uid = 0
            criteria = ["OR"] * (len(senders) - 1) + [f'FROM "{s}"' for s in senders]
            if after_uid:
                criteria = [f"UID {after_uid + 1}:*", *criteria]
            else:
                since = (datetime.now(UTC) - timedelta(days=FIRST_RUN_DAYS)).strftime("%d-%b-%Y")
                criteria = [f"SINCE {since}", *criteria]
            _, data = imap.uid("SEARCH", None, *criteria)
            uids = sorted(int(u) for u in data[0].split() if int(u) > after_uid)
            messages = []
            for uid in uids:
                _, parts = imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if raw:
                    messages.append((uid, raw))
            return current_validity, messages
        finally:
            try:
                imap.logout()
            except Exception:  # noqa: BLE001 - closing must not hide the real error
                pass

    @staticmethod
    def _all_mail_folder(imap: imaplib.IMAP4_SSL) -> str:
        # The folder name is localized ("[Gmail]/All Mail", "[Gmail]/Wszystkie"...),
        # the \All flag is not.
        _, folders = imap.list()
        for line in folders:
            text = line.decode()
            if "\\All" in text:
                return text.rsplit(' "/" ', 1)[1]
        return "INBOX"


# --- HTML helpers -------------------------------------------------------------------

@dataclass
class Token:
    text: str
    href: str | None
    classes: str = ""


class _Tokenizer(HTMLParser):
    """Flattens an HTML e-mail into text tokens, each with the link it sits in."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[Token] = []
        self._href: str | None = None
        self._classes: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script", "head"):
            self._skip += 1
        if tag == "a":
            self._href = attrs.get("href")
        self._classes.append(attrs.get("class") or "")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head"):
            self._skip = max(0, self._skip - 1)
        if tag == "a":
            self._href = None
        if self._classes:
            self._classes.pop()

    def handle_data(self, data):
        text = " ".join(data.replace("͏", " ").split())
        if text and not self._skip:
            classes = " ".join(c for c in self._classes[-3:] if c)
            self.tokens.append(Token(text, self._href, classes))


def html_tokens(html: str) -> list[Token]:
    parser = _Tokenizer()
    parser.feed(html)
    return parser.tokens


def message_html(msg: EmailMessage) -> str:
    body = msg.get_body(preferencelist=("html",))
    return body.get_content() if body else ""


def parse_message(raw: bytes) -> EmailMessage:
    return email.message_from_bytes(raw, policy=policy.default)


_REMOTE = re.compile(r"\b(remote|zdaln\w*)\b", re.I)


def _header_offer(source: str, external_id: str, url: str, title: str, company: str,
                  location: str = "", **extra) -> Offer:
    mode = WorkMode.REMOTE if _REMOTE.search(f"{title} {location}") else WorkMode.UNKNOWN
    return Offer(
        source=source, external_id=external_id, url=url, title=title.strip(),
        company=company.strip(), location=location.strip(), work_mode=mode,
        header_only=True, **extra,
    )


# --- parsers: one per board -----------------------------------------------------------

_LINKEDIN_JOB = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)")


def parse_linkedin(msg: EmailMessage) -> list[Offer]:
    """Job-alert e-mail: title linked to /jobs/view/<id>, next line "Company · Place"."""
    tokens = html_tokens(message_html(msg))
    offers: dict[str, Offer] = {}
    for i, token in enumerate(tokens):
        match = _LINKEDIN_JOB.search(token.href or "")
        if not match or match.group(1) in offers:
            continue
        nxt = tokens[i + 1].text if i + 1 < len(tokens) else ""
        company, _, location = nxt.partition(" · ")
        job_id = match.group(1)
        offers[job_id] = _header_offer(
            "linkedin", job_id, f"https://www.linkedin.com/jobs/view/{job_id}/",
            token.text, company, location,
        )
    return list(offers.values())


_PRACUJ_JOB = re.compile(r"(https://www\.pracuj\.pl/praca/[^?\"#]*,oferta,(\d+))")
_PRACUJ_SALARY = re.compile(
    r"(?P<min>\d[\d\s]*)(?:\s*[-–]\s*(?P<max>\d[\d\s]*))?\s*zł\s*(?P<kind>netto \(\+ ?VAT\)|brutto|netto)?"
    r"\s*/\s*(?P<unit>godz|mies|dzień|dzien|rok)",
    re.I,
)
_PRACUJ_UNITS = {"godz": "hour", "mies": "month", "dzień": "day", "dzien": "day", "rok": "year"}


def _pracuj_salary(text: str) -> dict | None:
    m = _PRACUJ_SALARY.search(text.replace("\xa0", " "))
    if not m:
        return None
    low = float(re.sub(r"\s", "", m["min"]))
    high = float(re.sub(r"\s", "", m["max"])) if m["max"] else low
    kind = (m["kind"] or "").lower()
    return {
        "rate_min": low,
        "rate_max": high,
        "rate_currency": "PLN",
        "rate_unit": _PRACUJ_UNITS[m["unit"].lower()],
        # "netto (+ VAT)" is how pracuj.pl shows B2B rates; "brutto" is employment.
        "contract_types": ["b2b"] if "vat" in kind else [],
    }


def parse_pracuj(msg: EmailMessage) -> list[Offer]:
    """"Oferty na które czekasz": per offer, links with title / salary / employer, then
    the city as plain text (class "workplace")."""
    order: list[str] = []
    urls: dict[str, str] = {}
    linked: dict[str, list[str]] = {}
    places: dict[str, str] = {}
    current = None
    for token in html_tokens(message_html(msg)):
        match = _PRACUJ_JOB.search(token.href or "")
        if match:
            current = match.group(2)
            if current not in urls:
                order.append(current)
                urls[current] = match.group(1)
                linked[current] = []
            if token.text != "!":  # icon next to the title
                linked[current].append(token.text)
        elif current and token.href is None and "workplace" in token.classes:
            places.setdefault(current, token.text)
    offers = []
    for job_id in order:
        texts = linked[job_id]
        if not texts:
            continue
        salary_text = next((t for t in texts if _pracuj_salary(t)), None)
        rest = [t for t in texts if t != salary_text]
        offers.append(_header_offer(
            "pracuj", job_id, urls[job_id], rest[0], rest[-1] if len(rest) > 1 else "",
            places.get(job_id, ""), **(_pracuj_salary(salary_text) if salary_text else {}),
        ))
    return offers


_BULLDOG_JOB = re.compile(r"bulldogjob\.com/companies/jobs/((\d+)-[a-z0-9-]+)")


def _bulldog_target(href: str) -> str:
    # Tracked links look like https://email.bulldogjob.com/CL0/<url-encoded target>/1/...
    if "/CL0/" in href:
        href = unquote(href.split("/CL0/", 1)[1].split("/", 1)[0])
    return href


def parse_bulldogjob(msg: EmailMessage) -> list[Offer]:
    """"New match": <a><strong>title</strong></a> then "- company", "- salary", "- city"."""
    tokens = html_tokens(message_html(msg))
    offers: dict[str, Offer] = {}
    for i, token in enumerate(tokens):
        match = _BULLDOG_JOB.search(_bulldog_target(token.href or ""))
        if not match or match.group(2) in offers:
            continue
        details = []
        for nxt in tokens[i + 1:i + 5]:
            if nxt.href is not None or not nxt.text.startswith("-"):
                break
            details.append(nxt.text.lstrip("- ").strip())
        details = [d for d in details if not re.search(r"\d+k\b", d)]  # salary w/o unit
        job_id = match.group(2)
        offers[job_id] = _header_offer(
            "bulldogjob", job_id, f"https://bulldogjob.com/companies/jobs/{match.group(1)}",
            token.text, details[0] if details else "", details[-1] if len(details) > 1 else "",
        )
    return list(offers.values())


_PROTOCOL_JOB = re.compile(r"(https://theprotocol\.it/szczegoly/praca/[^?\"#]*,oferta,([0-9a-f-]+))")
_PROTOCOL_SALARY = re.compile(
    r"^(?:(?P<prefix>od|maks\.|do)\s+)?(?P<min>\d[\d\s]*)(?:\s*[-–]\s*(?P<max>\d[\d\s]*))?\s*zł"
    r"\s*/\s*(?P<unit>godz|mies|dzień|dzien|rok)",
    re.I,
)


def _protocol_salary(text: str) -> dict | None:
    """"maks. 180 zł / godz." (only the top is shown), "120 - 160 zł / godz.", "od 100 zł / mies."."""
    m = _PROTOCOL_SALARY.search(text.replace("\xa0", " ").strip())
    if not m:
        return None
    first = float(re.sub(r"\s", "", m["min"]))
    second = float(re.sub(r"\s", "", m["max"])) if m["max"] else None
    prefix = (m["prefix"] or "").lower()
    if prefix in ("maks.", "do"):
        low, high = None, first
    elif prefix == "od":
        low, high = first, None
    else:
        low, high = first, second if second is not None else first
    return {
        "rate_min": low,
        "rate_max": high,
        "rate_currency": "PLN",
        "rate_unit": _PRACUJ_UNITS[m["unit"].lower()],
    }


def parse_theprotocol(msg: EmailMessage) -> list[Offer]:
    """"Nowe oferty dla obserwowanego wyszukiwania": per offer all links point at the same
    URL: title, optional salary (class "salary_color"), then "Company - City, District".
    The "Inne oferty wybrane dla Ciebie" section has the same layout."""
    order: list[str] = []
    urls: dict[str, str] = {}
    linked: dict[str, list[Token]] = {}
    for token in html_tokens(message_html(msg)):
        match = _PROTOCOL_JOB.search(token.href or "")
        if not match:
            continue
        job_id = match.group(2)
        if job_id not in urls:
            order.append(job_id)
            urls[job_id] = match.group(1)
            linked[job_id] = []
        linked[job_id].append(token)
    offers = []
    for job_id in order:
        tokens = linked[job_id]
        title = tokens[0].text
        salary_token = next((t for t in tokens[1:] if _protocol_salary(t.text)), None)
        rest = [t for t in tokens[1:] if t is not salary_token]
        company, _, location = (rest[-1].text if rest else "").rpartition(" - ")
        if not company:  # no " - " separator: the whole text is the company
            company, location = location, ""
        offers.append(_header_offer(
            "theprotocol", job_id, urls[job_id], title, company, location,
            **(_protocol_salary(salary_token.text) if salary_token else {}),
        ))
    return offers


_INDEED_JOB = re.compile(r"indeed\.com/(?:rc/clk(?:/dl)?|viewjob|pagead/clk)\?(?:[^\"#]*&)?jk=([0-9a-f]+)")
_INDEED_SALARY = re.compile(
    r"^(?:(?P<prefix>od|do)\s+)?(?P<min>\d[\d\s]*)(?:\s*[-–]\s*(?P<max>\d[\d\s]*))?\s*(?:PLN|zł)\s*"
    r"(?:za\s+(?P<unit>godzinę|godzine|miesiąc|miesiac|dzień|dzien|rok)|(?P<adv>godzinowo|miesięcznie|"
    r"miesiecznie|dziennie|rocznie))",
    re.I,
)
_INDEED_UNITS = {
    "godzinę": "hour", "godzine": "hour", "godzinowo": "hour",
    "miesiąc": "month", "miesiac": "month", "miesięcznie": "month", "miesiecznie": "month",
    "dzień": "day", "dzien": "day", "dziennie": "day",
    "rok": "year", "rocznie": "year",
}
# Lines under the title that are neither the company nor the place.
_INDEED_NOISE = re.compile(r"temu$|przed chwil|^dodano|^dzisiaj|^wczoraj|aktywnie|łatwa|latwa|^nowa$", re.I)


def _indeed_salary(text: str) -> dict | None:
    """"150-160 PLN za godzinę", "15 000 PLN miesięcznie", "Od 12 000 PLN za miesiąc".
    Indeed shows its own estimate when the employer gives no salary, so it can be a guess."""
    m = _INDEED_SALARY.search(text.replace("\xa0", " ").strip())
    if not m:
        return None
    first = float(re.sub(r"\s", "", m["min"]))
    second = float(re.sub(r"\s", "", m["max"])) if m["max"] else None
    prefix = (m["prefix"] or "").lower()
    if prefix == "do":
        low, high = None, first
    elif prefix == "od":
        low, high = first, None
    else:
        low, high = first, second if second is not None else first
    return {
        "rate_min": low,
        "rate_max": high,
        "rate_currency": "PLN",
        "rate_unit": _INDEED_UNITS[(m["unit"] or m["adv"]).lower()],
    }


def parse_indeed(msg: EmailMessage) -> list[Offer]:
    """Job Alert: title linked to .../rc/clk?jk=<id>, then plain lines: company, place,
    optional salary, "Dodano ...". ("Alert activated" e-mails list sample offers behind
    opaque tracking links without an id - those are skipped.)"""
    tokens = html_tokens(message_html(msg))
    offers: dict[str, Offer] = {}
    for i, token in enumerate(tokens):
        match = _INDEED_JOB.search(token.href or "")
        if not match or match.group(1) in offers:
            continue
        details = []
        for nxt in tokens[i + 1:i + 7]:
            if nxt.href is not None:
                break
            details.append(nxt.text.lstrip("- ").strip())
        salary_text = next((d for d in details if _indeed_salary(d)), None)
        plain = [d for d in details if d and d != salary_text and not _INDEED_NOISE.search(d)]
        job_id = match.group(1)
        offers[job_id] = _header_offer(
            "indeed", job_id, f"https://pl.indeed.com/viewjob?jk={job_id}", token.text,
            plain[0] if plain else "", plain[1] if len(plain) > 1 else "",
            **(_indeed_salary(salary_text) if salary_text else {}),
        )
    return list(offers.values())


# The plain-text part lists gigs as "* [title](https://useme.com/pl/jobs/<id>/)"; the HTML
# part only has click-tracking links, so the text part is the one parsed.
_USEME_JOB = re.compile(r"^\s*\*\s*\[(?P<title>.+?)\]\(https://useme\.com/pl/jobs/(?P<id>\d+)/\)", re.M)


def parse_useme(msg: EmailMessage) -> list[Offer]:
    """"Nowe zlecenia w Twoich kategoriach": freelance gigs, title and link only (the
    client is not named and the gig page is behind an anti-bot wall)."""
    body = msg.get_body(preferencelist=("plain",))
    offers: dict[str, Offer] = {}
    for match in _USEME_JOB.finditer(body.get_content() if body else ""):
        job_id = match["id"]
        offers.setdefault(job_id, _header_offer(
            "useme", job_id, f"https://useme.com/pl/jobs/{job_id}/", match["title"], "",
            contract_types=["freelance"],
        ))
    return list(offers.values())


# --- sources ---------------------------------------------------------------------------

class EmailAlertSource(Source):
    """One board followed through its alert e-mails."""

    senders: tuple[str, ...]
    parse: Callable[[EmailMessage], list[Offer]]
    # Alerts are notifications of new offers already: deliver them from the first poll.
    baseline_on_first_run = False
    # Most polls find no new e-mail; that is normal, not a broken source.
    empty_listing_is_error = False
    # Uses the caller's database connection and one shared IMAP mailbox.
    thread_safe = False

    def __init__(self, client: PoliteClient, mailbox: Mailbox, conn: sqlite3.Connection) -> None:
        super().__init__(client)
        self.mailbox = mailbox
        self.conn = conn
        self._offers: dict[str, Offer] = {}
        self._position: str | None = None

    @property
    def _state_key(self) -> str:
        return f"email_position:{self.name}"

    def discover(self) -> list[str]:
        stored = db.kv_get(self.conn, self._state_key)
        validity, last_uid = (stored.split(":") if stored else (None, "0"))
        validity, messages = self.mailbox.fetch_new(self.senders, int(last_uid), validity)
        self._offers = {}
        max_uid = int(last_uid) if stored and stored.startswith(f"{validity}:") else 0
        for uid, raw in messages:
            try:
                parsed = type(self).parse(parse_message(raw))
            except Exception:  # noqa: BLE001 - one odd e-mail must not stop the others
                log.exception("%s: could not parse e-mail uid %s", self.name, uid)
                parsed = []
            for offer in parsed:
                self._offers.setdefault(offer.url, offer)
            max_uid = max(max_uid, uid)
        self._position = f"{validity}:{max_uid}"
        if messages:
            # For the "no new offers" alert: tell apart silence in the mailbox, a broken
            # parser and a board repeating the same offers.
            now = datetime.now(UTC).isoformat(timespec="seconds")
            db.kv_set(self.conn, f"email_last_mail:{self.name}", now)
            if self._offers:
                db.kv_set(self.conn, f"email_last_parsed:{self.name}", now)
            log.info("%s: %d e-mail(s), %d offer(s)", self.name, len(messages), len(self._offers))
        return list(self._offers)

    def fetch(self, url: str) -> Offer | None:
        return self._offers.get(url)

    def poll_finished(self) -> None:
        if self._position:
            db.kv_set(self.conn, self._state_key, self._position)


class LinkedInAlerts(EmailAlertSource):
    name = "linkedin"
    senders = ("linkedin.com",)
    parse = staticmethod(parse_linkedin)


class PracujAlerts(EmailAlertSource):
    name = "pracuj"
    senders = ("pracuj.pl",)
    parse = staticmethod(parse_pracuj)


class BulldogJobAlerts(EmailAlertSource):
    """Offer pages are allowed by robots.txt and served without a block: full data."""

    name = "bulldogjob"
    senders = ("bulldogjob.com",)
    parse = staticmethod(parse_bulldogjob)

    def fetch(self, url: str) -> Offer | None:
        header = self._offers.get(url)
        if header is None:
            return None
        try:
            posting = extract_job_posting(self.client.get_text(url))
        except httpx.HTTPError as exc:
            log.warning("bulldogjob: page fetch failed (%s), using the e-mail header", exc)
            posting = None
        if posting is None:
            return header
        offer = to_offer(self.name, header.external_id, url, posting)
        offer.company = offer.company or header.company
        return offer


class TheProtocolAlerts(EmailAlertSource):
    name = "theprotocol"
    senders = ("theprotocol.it",)
    parse = staticmethod(parse_theprotocol)


class IndeedAlerts(EmailAlertSource):
    name = "indeed"
    senders = ("indeed.com",)
    parse = staticmethod(parse_indeed)


class UsemeAlerts(EmailAlertSource):
    name = "useme"
    senders = ("useme.com",)
    parse = staticmethod(parse_useme)


EMAIL_SOURCES: dict[str, type[EmailAlertSource]] = {
    cls.name: cls
    for cls in (
        LinkedInAlerts, PracujAlerts, BulldogJobAlerts, TheProtocolAlerts, IndeedAlerts,
        UsemeAlerts,
    )
}
