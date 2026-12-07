"""Feedback loop: what the owner did with the offers, and what to change because of it.

The weekly report (also `/raport`) ranks sources, summarizes decisions and shows how the
score and the technology relate to them. When one technology is clearly wanted more or
less than the rest, it proposes a score correction that only the owner can switch on.
A correction moves the score (so the 80+ sound) and never decides which offers arrive.
"""

import json
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from offers_agent import db
from offers_agent.models import SKIP_REASONS, SOURCE_LABELS, STACK_LABELS, OfferStatus

REPORT_PERIOD = timedelta(days=7)
# Suggestions look further back than one week, to rest on enough decisions.
SUGGESTION_PERIOD = timedelta(days=60)
MIN_DECISIONS = 5
LOW_SHARE = 0.5  # wanted at most half as often as average -> propose a minus
HIGH_SHARE = 1.75  # wanted much more often than average (and mostly) -> propose a plus
CORRECTION = 10
DISMISSED_FOR = timedelta(days=28)

INTERESTED = {
    OfferStatus.SAVED,
    OfferStatus.APPLIED,
    OfferStatus.REPLY,
    OfferStatus.INTERVIEW,
    OfferStatus.REJECTED,  # rejected by the company: the owner did apply
}
APPLIED = INTERESTED - {OfferStatus.SAVED}

Buttons = list[list[tuple[str, str]]]


@dataclass
class Tally:
    sent: int = 0
    applied: int = 0
    saved: int = 0
    skipped: int = 0

    def add(self, status: str) -> None:
        self.sent += 1
        if status in APPLIED:
            self.applied += 1
        elif status == OfferStatus.SAVED:
            self.saved += 1
        elif status == OfferStatus.SKIPPED:
            self.skipped += 1

    @property
    def interested(self) -> int:
        return self.applied + self.saved

    @property
    def decided(self) -> int:
        return self.interested + self.skipped

    @property
    def share(self) -> float:
        return self.interested / self.decided if self.decided else 0.0

    def __str__(self) -> str:
        if not self.decided:
            return "bez decyzji"
        return f"{self.interested}/{self.decided} ({self.share:.0%})"


def _stack(row: sqlite3.Row) -> str | None:
    return json.loads(row["assessment"]).get("main_stack") if row["assessment"] else None


def _tally(rows: list[sqlite3.Row], key: Callable[[sqlite3.Row], str | None]) -> dict[str, Tally]:
    groups: dict[str, Tally] = {}
    for row in rows:
        group = key(row)
        if group is not None:
            groups.setdefault(group, Tally()).add(row["status"])
    return groups


def _score_band(row: sqlite3.Row) -> str:
    score = row["score"]
    if score is None:
        return "bez oceny"
    if score >= 80:
        return "80+"
    if score >= 60:
        return "60–79"
    return "40–59" if score >= 40 else "poniżej 40"


def suggestions(conn: sqlite3.Connection, now: datetime | None = None) -> list[tuple[str, int, Tally, float]]:
    """Proposed corrections: (stack, points, its tally, average share)."""
    now = now or datetime.now(UTC)
    rows = db.delivered_since(conn, now - SUGGESTION_PERIOD)
    groups = _tally(rows, _stack)
    total = Tally()
    for row in rows:
        if _stack(row) is not None:
            total.add(row["status"])
    if not total.interested:
        return []
    active = db.score_adjustments(conn)
    found = []
    for stack, tally in sorted(groups.items()):
        # "other" is a mix of unrelated technologies: nothing to learn from it.
        if stack == "other" or stack in active or tally.decided < MIN_DECISIONS:
            continue
        dismissed = db.kv_get(conn, f"score_adjust_dismissed:{stack}")
        if dismissed and now - datetime.fromisoformat(dismissed) < DISMISSED_FOR:
            continue
        if tally.share <= LOW_SHARE * total.share:
            found.append((stack, -CORRECTION, tally, total.share))
        elif tally.share >= max(HIGH_SHARE * total.share, 0.5):
            found.append((stack, CORRECTION, tally, total.share))
    return found


def _observations(rows: list[sqlite3.Row]) -> list[str]:
    """Patterns that need a rule discussion rather than a score correction."""
    notes = []
    for reason in ("fulltime", "mode"):
        skipped = [r for r in rows if r["status"] == OfferStatus.SKIPPED and r["skip_reason"] == reason]
        header = sum(1 for r in skipped if r["header_only"])
        if len(skipped) >= 5 and header * 2 >= len(skipped):
            notes.append(
                f"{header} z {len(skipped)} pominięć „{SKIP_REASONS[reason]}” to oferty znane "
                "tylko z nagłówka maila — tam nie widzę wymiaru, umowy ani trybu pracy."
            )
    exceptions = Tally()
    for row in rows:
        if "⚠️ Wyjątek" in (row["labels"] or ""):
            exceptions.add(row["status"])
    if exceptions.decided >= 3 and not exceptions.interested:
        notes.append(
            f"Pominąłeś wszystkie {exceptions.decided} oferty oznaczone „⚠️ Wyjątek” — "
            "jeśli to szum, daj znać, a wyłączymy wyjątki."
        )
    return notes


def build_report(conn: sqlite3.Connection, now: datetime | None = None) -> tuple[str, Buttons]:
    now = now or datetime.now(UTC)
    since = now - REPORT_PERIOD
    rows = db.delivered_since(conn, since)
    found = db.found_per_source_since(conn, since)
    total = Tally()
    for row in rows:
        total.add(row["status"])

    lines = [
        "📈 <b>Raport tygodniowy</b> (ostatnie 7 dni)",
        f"Wysłane: {total.sent} · ✅ {total.applied} · ⭐ {total.saved} · ⏭ {total.skipped} · "
        f"bez decyzji {total.sent - total.decided}",
        "\n<b>Ranking źródeł</b> (✅ aplikowane ⭐ zapisane / wysłane / znalezione)",
    ]
    sources = _tally(rows, lambda r: r["source"])
    for name in found:
        sources.setdefault(name, Tally())
    ranking = sorted(sources.items(), key=lambda kv: (-kv[1].interested, -kv[1].share, kv[0]))
    for place, (name, t) in enumerate(ranking, 1):
        share = f" — trafność {t.share:.0%}" if t.decided else ""
        lines.append(
            f"{place}. {SOURCE_LABELS.get(name, name)}: ✅{t.applied} ⭐{t.saved} / {t.sent} / "
            f"{found.get(name, 0)}{share}"
        )

    reasons = Counter(r["skip_reason"] for r in rows if r["status"] == OfferStatus.SKIPPED)
    if reasons:
        lines.append("\n<b>Dlaczego pomijasz</b>")
        lines += [f"{SKIP_REASONS.get(code, '❓ Inny')}: {n}" for code, n in reasons.most_common()]

    if total.decided:
        lines.append("\n<b>Ocena a Twoje decyzje</b> (interesujące / rozstrzygnięte)")
        bands = _tally(rows, _score_band)
        order = ("80+", "60–79", "40–59", "poniżej 40", "bez oceny")
        lines += [f"{band}: {bands[band]}" for band in order if band in bands]

        stacks = _tally(rows, _stack)
        if stacks:
            lines.append("\n<b>Technologie</b>")
            lines += [
                f"{STACK_LABELS.get(s, s)}: {t}"
                for s, t in sorted(stacks.items(), key=lambda kv: (-kv[1].share, kv[0]))
                if t.decided
            ]

    if notes := _observations(rows):
        lines.append("\n<b>Spostrzeżenia</b>")
        lines += [f"• {note}" for note in notes]

    buttons: Buttons = []
    proposed = suggestions(conn, now)
    if proposed:
        lines.append("\n<b>Propozycje</b> (zmieniają tylko ocenę i dźwięk, nic nie ukrywają)")
    for stack, points, tally, average in proposed:
        label = STACK_LABELS.get(stack, stack)
        lines.append(f"• {label}: {points:+d} pkt — interesuje Cię {tally}, średnio {average:.0%}")
        buttons.append(
            [(f"✅ {label} {points:+d}", f"fb:on:{stack}:{points}"), ("✖ Nie", f"fb:no:{stack}")]
        )
    active = db.score_adjustments(conn)
    if active:
        lines.append(
            "\n<b>Włączone korekty</b>: "
            + ", ".join(f"{STACK_LABELS.get(s, s)} {p:+d}" for s, p in sorted(active.items()))
        )
        buttons += [
            [(f"↩ Wyłącz: {STACK_LABELS.get(s, s)} {p:+d}", f"fb:off:{s}")]
            for s, p in sorted(active.items())
        ]
    return "\n".join(lines), buttons


def handle_callback(conn: sqlite3.Connection, data: str) -> str:
    """Apply the owner's tap under the report ("fb:<op>:<stack>[:<points>]"); returns a toast."""
    _, op, stack, *rest = data.split(":")
    if stack not in STACK_LABELS:
        return ""
    label = STACK_LABELS[stack]
    if op == "on" and rest and rest[0] in (str(CORRECTION), str(-CORRECTION)):
        db.kv_set(conn, db.SCORE_ADJUST_PREFIX + stack, rest[0])
        return f"Włączone: {label} {int(rest[0]):+d} dla nowych ofert"
    if op == "no":
        db.kv_set(conn, f"score_adjust_dismissed:{stack}", datetime.now(UTC).isoformat())
        return f"OK, nie zmieniam: {label}"
    if op == "off":
        db.kv_delete(conn, db.SCORE_ADJUST_PREFIX + stack)
        return f"Wyłączone: {label}"
    return ""
