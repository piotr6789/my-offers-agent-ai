"""The owner's private job criteria, loaded from local files outside git.

The repository is public, so the actual thresholds, technology lists, bonuses and the
list of top companies live in two gitignored files next to the candidate profile:

- `profile/criteria.json` - numbers, stack lists, top companies (this module),
- `profile/criteria.md`   - the criteria in words, added to the LLM prompt.

Without them the neutral defaults below apply (see `profile/criteria.example.json`).
`CRITERIA_PATH` overrides the location of the JSON file; the Markdown file sits next to it.
"""

import json
import logging
import os
from pathlib import Path

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

DEFAULT_PATH = Path("profile/criteria.json")


class Criteria(BaseModel):
    # Minimum net B2B rate in PLN/h by workload. Full time also covers an unstated workload.
    min_hourly_part_time: float = 30.0
    min_hourly_full_time: float = 30.0
    # Score points added after the LLM score (the score is capped at 100).
    part_time_bonus: int = 0
    azure_bonus: int = 0
    # Score points taken off.
    foreign_penalty: int = 10
    hybrid_penalty: int = 10
    english_c1_penalty: int = 10
    # Hybrid work is allowed only in this city (substring of the lower-cased city, no
    # diacritics) and up to this many office days a month; "" = no hybrid at all.
    hybrid_city_keyword: str = ""
    hybrid_city_name: str = ""
    max_office_days_per_month: float = 0
    # Main stacks accepted for full-time offers; empty = every stack.
    full_time_stacks: list[str] = Field(default_factory=list)
    # Python-centric roles (alone or with AI) only when part time is clearly stated.
    python_roles_need_part_time: bool = False
    # Daily "gems": rate bands, minimum fit for the softer band and stacks (id -> label).
    gem_rate: float = 1e9
    soft_gem_rate: float = 1e9
    soft_gem_min_fit: int = 100
    gem_stacks: dict[str, str] = Field(default_factory=dict)
    # Companies with looser rules: display name -> aliases (normalized company keys;
    # an alias starting with "=" matches the whole name only).
    top_companies: dict[str, list[str]] = Field(default_factory=dict)
    # Criteria in words for the LLM prompt (from criteria.md).
    prompt_text: str = ""

    @property
    def min_hourly_any(self) -> float:
        return min(self.min_hourly_part_time, self.min_hourly_full_time)


_current: Criteria | None = None


def load(path: Path | None = None) -> Criteria:
    path = path or Path(os.getenv("CRITERIA_PATH", str(DEFAULT_PATH)))
    if not path.is_file():
        log.warning("criteria file %s not found - using neutral defaults", path)
        return Criteria()
    data = json.loads(path.read_text(encoding="utf-8"))
    text_path = path.with_suffix(".md")
    if text_path.is_file():
        data["prompt_text"] = text_path.read_text(encoding="utf-8")
    return Criteria(**data)


def current() -> Criteria:
    global _current
    if _current is None:
        _current = load()
    return _current


def set_current(criteria: Criteria | None) -> None:
    """Replace the loaded criteria (tests); None reloads from disk on next use."""
    global _current
    _current = criteria
