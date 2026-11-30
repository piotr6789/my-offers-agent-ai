"""Cross-source duplicate and repost detection without an LLM.

Layers (cheapest first):
1. same source + external id      -> handled by db.find_offer_id
2. same normalized company + title -> duplicate (or repost if last seen long ago)
3. similar title at the same company -> duplicate / possible duplicate by word-set
   similarity (synonyms unified, different seniority never matches)
Uncertain matches are never hidden: the offer is delivered with a hint.
"""

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from offers_agent import db
from offers_agent.models import Offer

DUPLICATE_THRESHOLD = 0.9
POSSIBLE_THRESHOLD = 0.7
REPOST_AFTER = timedelta(days=30)
LOOKBACK = timedelta(days=365)

_LEGAL_FORMS = re.compile(
    r"\b(sp\s*z\s*o\s*o|spolka z ograniczona odpowiedzialnoscia|sp\s*k|sp\s*j|s\s*a|"
    r"s\s*r\s*o|gmbh|ltd|limited|inc|llc|plc|bv|ag|polska|poland|group|sp)\b"
)
# Gender / work-mode decorations that boards add to the same title differently.
_TITLE_NOISE = re.compile(
    r"\((?:[kmfxd]\s*/\s*)+[kmfxd]\)|\b(?:she|he|they)\s*/\s*(?:she|he|they)(?:\s*/\s*(?:she|he|they))?\b"
    r"|\b(?:100\s*%\s*)?(?:remote|zdalnie|zdalna|hybrid|hybrydowo|hybrydowa)\b"
)


def _ascii(text: str) -> str:
    text = text.lower().replace("ł", "l")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _squash(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def company_key(name: str) -> str:
    return _squash(_LEGAL_FORMS.sub(" ", _squash(_ascii(name))))


def title_key(title: str) -> str:
    text = _ascii(title).replace("c#", " csharp ").replace(".net", " dotnet ")
    text = _TITLE_NOISE.sub(" ", text)
    return _squash(text)


SYNONYMS = {
    "engineer": "developer",
    "programista": "developer",
    "programmer": "developer",
    "dev": "developer",
    "inzynier": "developer",
    "full": "fullstack",
    "back": "backend",
    "front": "frontend",
    "regular": "mid",
    "medior": "mid",
}
SENIORITY = {"intern", "trainee", "junior", "mid", "senior", "lead", "principal", "staff", "head"}
_STOPWORDS = {"stack", "end", "with", "and", "for", "the", "w", "z", "i", "of", "software"}


def _tokens(key: str) -> set[str]:
    return {SYNONYMS.get(t, t) for t in key.split()} - _STOPWORDS


def similarity(a: str, b: str) -> float:
    """Word-set similarity (Jaccard) of two normalized titles, 0..1.

    Different explicit seniority levels never match: "Mid" and "Senior" openings at
    one company are separate offers.
    """
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    level_a, level_b = ta & SENIORITY, tb & SENIORITY
    if level_a and level_b and level_a != level_b:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass
class Match:
    kind: str  # "duplicate" | "repost" | "possible"
    offer_id: int
    score: float


def find_match(conn: sqlite3.Connection, offer: Offer, now: datetime | None = None) -> Match | None:
    ck = company_key(offer.company)
    if not ck:
        return None
    now = now or datetime.now(UTC)
    tk = title_key(offer.title)
    best: tuple[float, sqlite3.Row] | None = None
    for row in db.offers_by_company_key(conn, ck, since=now - LOOKBACK):
        score = 1.0 if row["title_key"] == tk else similarity(tk, row["title_key"])
        if best is None or score > best[0]:
            best = (score, row)
    if best is None:
        return None
    score, row = best
    if score >= DUPLICATE_THRESHOLD:
        last_seen = datetime.fromisoformat(row["last_seen_at"])
        kind = "repost" if now - last_seen > REPOST_AFTER else "duplicate"
        return Match(kind, row["id"], score)
    if score >= POSSIBLE_THRESHOLD:
        return Match("possible", row["id"], score)
    return None
