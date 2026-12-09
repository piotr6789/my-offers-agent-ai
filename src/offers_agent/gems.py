"""Daily "gems": offers the owner's rules rejected that could still tempt him to change
his current job (owner's request, 2026-12-01).

A gem is a rejected offer that:
- is B2B - the only hard condition (`b2b_possible == "yes"`),
- pays well: a B2B rate in the upper band (`gem_rate`), or in the softer band
  (`soft_gem_rate`) when the model rated the offer as really good,
- has a main stack from the owner's list (`gem_stacks`),
- is something the owner can do: not junior, not pure DevOps, no other required foreign
  language.

The thresholds and stacks are private (`profile/criteria.json`); with the neutral defaults
no offer qualifies. Up to three per day are proposed with the daily report, best first
(upper band before the softer band, then the model's fit, then the rate). Each offer is
proposed only once. This is a separate recommendation, not a delivery rule: regular offers
are still only decided by the owner's criteria.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape

from offers_agent import criteria, db

MAX_GEMS = 3
# Look back further than a day so nothing is missed when the PC slept through 09:00.
LOOKBACK = timedelta(days=3)


@dataclass
class Gem:
    offer_id: int
    title: str
    company: str
    hourly_min: float | None
    hourly_max: float
    fit: int
    stack: str
    reason: str


def _gem(row: sqlite3.Row) -> Gem | None:
    try:
        a = json.loads(row["assessment"] or "{}")
    except json.JSONDecodeError:
        return None
    c = criteria.current()
    rate = row["hourly_max"]
    fit = row["raw_score"] or 0
    if (
        a.get("b2b_possible") != "yes"
        or a.get("main_stack") not in c.gem_stacks
        or a.get("seniority") in ("intern", "junior")
        or a.get("pure_devops_or_infra")
        or a.get("other_required_language")
        or rate is None
        or rate < c.soft_gem_rate
        or (rate < c.gem_rate and fit < c.soft_gem_min_fit)
    ):
        return None
    return Gem(
        offer_id=row["id"],
        title=row["title"],
        company=row["company"],
        hourly_min=row["hourly_min"],
        hourly_max=rate,
        fit=fit,
        stack=c.gem_stacks[a["main_stack"]],
        reason=(row["filter_reason"] or "").removeprefix("llm: "),
    )


def select_gems(conn: sqlite3.Connection, now: datetime | None = None) -> list[Gem]:
    since = (now or datetime.now(UTC)) - LOOKBACK
    c = criteria.current()
    candidates = [g for g in map(_gem, db.gem_candidates(conn, since, c.soft_gem_rate)) if g]
    candidates.sort(key=lambda g: (g.hourly_max >= c.gem_rate, g.fit, g.hourly_max), reverse=True)
    return candidates[:MAX_GEMS]


def _rate(gem: Gem) -> str:
    if gem.hourly_min is not None and round(gem.hourly_min) != round(gem.hourly_max):
        return f"{round(gem.hourly_min)}–{round(gem.hourly_max)} PLN/h"
    return f"{round(gem.hourly_max)} PLN/h"


def report_lines(gems: list[Gem]) -> list[str]:
    if not gems:
        return ["💎 <b>Perełki</b>: dziś brak."]
    lines = [f"💎 <b>Perełki dnia: {len(gems)}</b> — odrzucone przez kryteria, ale mogą kusić "
             "(osobne wiadomości poniżej):"]
    lines += [
        f"• {escape(g.title)} ({escape(g.company)}) — {_rate(g)}, {g.stack}"
        for g in gems
    ]
    return lines


def header(gem: Gem) -> str:
    return (
        f"💎 <b>Perełka</b> — {gem.stack}, {_rate(gem)} B2B\n"
        f"Odrzucona przez kryteria: {escape(gem.reason)}"
    )
