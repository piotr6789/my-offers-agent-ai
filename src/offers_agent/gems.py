"""Daily "gems": offers the owner's rules rejected that could still tempt him to change
his current job (owner's request, 2026-12-01).

A gem is a rejected offer (typically for full time) that:
- is B2B — the only hard condition (`b2b_possible == "yes"`),
- pays well: B2B rate of at least 140 PLN/h; 135-139 PLN/h only when the model rated the
  offer as really good (fit >= 80),
- is a .NET role (alone or with other technologies), a frontend role, or an AI/LLM
  developer role — Python-only, data/analytics, JVM and the rest are not gems,
- is something the owner can do: not junior, not pure DevOps, no other required foreign
  language.

Up to three per day are proposed with the daily report, best first (rate >= 140 before
the softer band, then the model's fit, then the rate). Each offer is proposed only once.
This is a separate recommendation, not a delivery rule: regular offers are still only
decided by the owner's criteria.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape

from offers_agent import db

GEM_RATE = 140.0
SOFT_GEM_RATE = 135.0
SOFT_RATE_MIN_FIT = 80
MAX_GEMS = 3
# Look back further than a day so nothing is missed when the PC slept through 09:00.
LOOKBACK = timedelta(days=3)
GEM_STACKS = {"dotnet": ".NET", "frontend": "frontend", "ai_llm": "AI/LLM"}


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
    rate = row["hourly_max"]
    fit = row["raw_score"] or 0
    if (
        a.get("b2b_possible") != "yes"
        or a.get("main_stack") not in GEM_STACKS
        or a.get("seniority") in ("intern", "junior")
        or a.get("pure_devops_or_infra")
        or a.get("other_required_language")
        or rate is None
        or rate < SOFT_GEM_RATE
        or (rate < GEM_RATE and fit < SOFT_RATE_MIN_FIT)
    ):
        return None
    return Gem(
        offer_id=row["id"],
        title=row["title"],
        company=row["company"],
        hourly_min=row["hourly_min"],
        hourly_max=rate,
        fit=fit,
        stack=GEM_STACKS[a["main_stack"]],
        reason=(row["filter_reason"] or "").removeprefix("llm: "),
    )


def select_gems(conn: sqlite3.Connection, now: datetime | None = None) -> list[Gem]:
    since = (now or datetime.now(UTC)) - LOOKBACK
    candidates = [g for g in map(_gem, db.gem_candidates(conn, since, SOFT_GEM_RATE)) if g]
    candidates.sort(key=lambda g: (g.hourly_max >= GEM_RATE, g.fit, g.hourly_max), reverse=True)
    return candidates[:MAX_GEMS]


def _rate(gem: Gem) -> str:
    if gem.hourly_min is not None and round(gem.hourly_min) != round(gem.hourly_max):
        return f"{round(gem.hourly_min)}–{round(gem.hourly_max)} PLN/h"
    return f"{round(gem.hourly_max)} PLN/h"


def report_lines(gems: list[Gem]) -> list[str]:
    if not gems:
        return ["💎 <b>Perełki</b>: dziś brak (B2B, .NET / frontend / AI, 140+ PLN/h)."]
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
