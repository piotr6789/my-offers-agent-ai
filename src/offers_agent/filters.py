"""Cheap pre-filter applied before the LLM, to avoid paying for obvious misses.

Only rules that are certain from structured data or the title are used here;
everything else is decided by `scoring.apply_rules` after the LLM read the offer.
"""

import re

from offers_agent.models import Offer
from offers_agent import criteria
from offers_agent.rates import hourly_pln

STACK_PATTERNS = {
    ".NET": r"\.net\b|\bdotnet\b|\basp\.net",
    "C#": r"\bc#",
    "Python": r"\bpython\b|\bdjango\b|\bfastapi\b|\bflask\b",
    "Angular": r"\bangular",
    "React": r"\breact\b|\breact\.js|\bnext\.js",
    "Vue": r"\bvue\b|\bvue\.js|\bnuxt",
    "TypeScript": r"\btypescript\b",
    "JavaScript": r"\bjavascript\b|\bnode\.?js\b",
    "Azure": r"\bazure\b",
}
_COMPILED = {name: re.compile(p, re.I) for name, p in STACK_PATTERNS.items()}

# Roles that are never programming jobs, matched on the title only.
_NON_DEV_TITLE = re.compile(
    r"\b(tester|qa|quality assurance|test automation|project manager|product manager|"
    r"product owner|scrum master|agile coach|delivery manager|recruiter|rekruter|"
    r"talent acquisition|sales|account manager|key account|business analyst|"
    r"system analyst|analityk|ux|ui designer|graphic designer|designer|helpdesk|"
    r"help desk|service desk|support engineer|it support|administrator|sysadmin|"
    r"network engineer|sre|site reliability|devops engineer|devops specialist|"
    r"sap|salesforce|servicenow|controller|accountant|ksiegow|marketing)\b",
    re.I,
)
# A title that also names a programming role goes to the LLM even if it matches
# _NON_DEV_TITLE (e.g. "QA Automation Engineer (.NET)", "Developer / Business Analyst").
_DEV_TITLE = re.compile(
    r"\b(developer|engineer|programista|programmer|inżynier|inzynier|dev|fullstack|"
    r"full stack|full-stack|backend|frontend)\b",
    re.I,
)
_JUNIOR_TITLE = re.compile(r"\b(junior|intern|internship|trainee|stażysta|stazysta|staż|praktykant)\b", re.I)


def matched_stack(offer: Offer) -> list[str]:
    """Owner's technologies mentioned in the offer (shown in the message)."""
    text = f"{offer.title}\n{offer.description}"
    return [name for name, rx in _COMPILED.items() if rx.search(text)]


def reject_reason(offer: Offer, rates: dict[str, float] | None = None) -> str | None:
    """Why the offer is dropped before the LLM, or None if it goes on to scoring."""
    if _NON_DEV_TITLE.search(offer.title) and not _DEV_TITLE.search(offer.title):
        return "rola poza programowaniem (tytuł)"
    no_salary = offer.rate_min is None and offer.rate_max is None
    if no_salary and _JUNIOR_TITLE.search(offer.title):
        return "junior bez podanej stawki"
    if offer.contract_types == ["b2b"] and not no_salary:
        best = offer.rate_max if offer.rate_max is not None else offer.rate_min
        hourly = hourly_pln(best, offer.rate_currency, offer.rate_unit, rates or {})
        minimum = criteria.current().min_hourly_any
        if hourly is not None and hourly < minimum:
            return f"stawka poniżej {minimum:g} PLN/h"
    return None
