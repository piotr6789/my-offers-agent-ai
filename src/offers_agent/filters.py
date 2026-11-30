"""Cheap, recall-first pre-filter applied before notifying.

Until the owner's critical criteria and LLM scoring exist, the only rule is:
the offer must mention at least one technology from the owner's stack.
"""

import re

from offers_agent.models import Offer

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


def matched_stack(offer: Offer) -> list[str]:
    text = f"{offer.title}\n{offer.description}"
    return [name for name, rx in _COMPILED.items() if rx.search(text)]


def reject_reason(offer: Offer) -> str | None:
    """Return why the offer is not delivered, or None if it passes."""
    if not matched_stack(offer):
        return "no stack technology mentioned"
    return None
