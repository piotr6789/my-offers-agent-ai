"""Companies "not to be turned down" (owner's request, 2026-12-02).

Companies whose offers get looser rules (see `scoring.apply_rules`).

The list is private (`profile/criteria.json`, key `top_companies`); this module only
matches names against it. Names are matched
on the normalized company key used by deduplication (lower case, ASCII, legal forms such
as "Sp. z o.o." / "Ltd" removed): an offer matches when its company key equals an alias or
starts with "<alias> " (e.g. "acme labs europe"). Aliases that are ordinary words
start with "=" and match only exactly, so "Sun Solutions" is not "Sun".
"""

from offers_agent import criteria
from offers_agent.dedup import company_key

_index: tuple[int, dict[str, str], dict[str, str]] | None = None


def _tables() -> tuple[dict[str, str], dict[str, str]]:
    global _index
    companies = criteria.current().top_companies
    if _index is None or _index[0] != id(companies):
        exact = {a.lstrip("="): n for n, aliases in companies.items() for a in aliases}
        prefix = {a: n for n, aliases in companies.items() for a in aliases if not a.startswith("=")}
        _index = (id(companies), exact, prefix)
    return _index[1], _index[2]


def top_company(company: str) -> str | None:
    """Display name of the top company the offer comes from, else None."""
    key = company_key(company or "")
    if not key:
        return None
    exact, prefix = _tables()
    if key in exact:
        return exact[key]
    for alias, name in prefix.items():
        if key.startswith(alias + " "):
            return name
    return None
