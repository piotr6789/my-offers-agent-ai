"""LLM assessment of an offer + deterministic rules that turn it into a verdict.

The model *reads* the offer (contract, hours, work mode, rate, languages, stack
fit) and gives a raw fit score. Reject/penalty decisions are made here in code
from the owner's criteria, so the rules are predictable and testable. Fields the
model is unsure about are "unknown" and never cause a rejection. The model can
veto a rule-based rejection (worth_showing_anyway + a concrete reason; the fit score
never decides delivery):
such offers are delivered with an "exception" label instead of being dropped.
"""

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, Field

from offers_agent import criteria
from offers_agent.models import STACK_LABELS, Offer
from offers_agent.rates import hourly_pln
from offers_agent.top_companies import top_company

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
TOP_COMPANY_LABEL = "🏆 Firma nie do odrzucenia"
HEADER_ONLY_LABEL = "📧 Tylko nagłówek z alertu — sprawdź wymiar, umowę i tryb pracy"
FULL_TIME_HOURS_PER_WEEK = 40  # anything below a 40 h full-time job counts as part time
MAX_DESCRIPTION_CHARS = 20_000


class Assessment(BaseModel):
    """What the model reads from one offer. 'unknown' = not stated or unclear."""

    b2b_possible: Literal["yes", "no", "unknown"] = Field(
        description="Can the job be done on a B2B contract (incl. freelance invoiced as B2B)?"
    )
    workload: Literal["part_time", "full_time_negotiable", "full_time", "unspecified"] = Field(
        description=(
            "part_time: any workload below full time, however it is expressed. "
            "full_time_negotiable: full time but the offer explicitly allows FEWER HOURS "
            "(a choice of contract type such as UoP or B2B is not that). "
            "full_time: full time / 1 FTE / 40 h per week / 160-168 h per month. "
            "unspecified: workload not stated anywhere in the offer."
        )
    )
    hours_per_week: float | None = Field(
        description=(
            "Weekly hours implied by the offer (1 FTE = 40 h; 0.5 FTE = 20 h; 80 h/month = "
            "18.5 h; 10 man-days/month = 18.5 h; 3 days/week = 24 h). Use the upper bound of "
            "a range. null if the workload is not stated as a number or fraction."
        )
    )
    workload_evidence: str | None = Field(
        description="Short verbatim fragment of the offer that states the workload, else null."
    )
    flexible_hours: bool = Field(description="Offer explicitly mentions flexible working hours.")
    work_mode: Literal["remote", "hybrid", "onsite", "unknown"]
    office_city: str | None = Field(description="City of the office for hybrid/onsite work.")
    office_days_per_month: float | None = Field(
        description="Required office presence converted to days per month (1 day/week = 4)."
    )
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "unknown"]
    b2b_rate_min: float | None = Field(description="Lowest B2B rate stated (net).")
    b2b_rate_max: float | None = Field(description="Highest B2B rate stated (net).")
    rate_currency: str | None = Field(description="ISO currency code of the B2B rate.")
    rate_unit: Literal["hour", "day", "month", "year", "unknown"]
    english_level: Literal["none", "basic", "b1", "b2", "c1", "c2", "unknown"] = Field(
        description="Required English level ('fluent'/'proficient' = c1)."
    )
    other_required_language: str | None = Field(
        description="A REQUIRED language other than Polish and English (e.g. German), else null."
    )
    stack_fit: Literal["match", "open", "partial", "none"] = Field(
        description=(
            "match: requires technologies the candidate knows. open: technology-agnostic or "
            "'X or other backend/frontend technology' or AI/LLM developer in any language. "
            "partial: candidate's stack is a minor/optional part (e.g. DB role with optional "
            ".NET/Python). none: requires only technologies the candidate does not use."
        )
    )
    main_stack: Literal["dotnet", "frontend", "ai_llm", "python", "jvm", "data", "other"] = Field(
        description=(
            "The role's main technology. dotnet: C#/.NET is the main backend, alone or with "
            "other technologies (e.g. fullstack .NET + Angular/React). frontend: mainly "
            "frontend (Angular/React/Vue/TypeScript). ai_llm: building AI/LLM features, "
            "agents or ML models into products, in any language. python: Python backend or "
            "scripting without an AI focus. jvm: Java/Kotlin/Scala. data: data engineering, "
            "analytics, BI, data science reporting. other: anything else."
        )
    )
    has_frontend_framework: bool = Field(
        description=(
            "A substantial part of the role is frontend work in Angular, React or Vue "
            "(also as part of a fullstack role, with any backend language)."
        )
    )
    python_centric: bool = Field(
        description=(
            "The role's programming language is Python - alone, with AI/ML/LLM work, or with "
            "data work - and the role involves neither .NET/C# nor a frontend framework."
        )
    )
    uses_azure: bool = Field(description="The offer asks for or clearly uses Microsoft Azure.")
    pure_devops_or_infra: bool = Field(
        description="Role is DevOps/SRE/cloud-infrastructure without application development."
    )
    fit_score: int = Field(ge=0, le=100, description="How well the offer fits the candidate.")
    summary_pl: str = Field(
        description="1-2 short sentences in Polish: why it fits and main doubts."
    )
    worth_showing_anyway: bool = Field(
        description=(
            "True if the offer seems to break one of the candidate's criteria but could still "
            "interest them (vague wording, negotiable terms, just below a threshold)."
        )
    )
    exception_reason_pl: str | None = Field(
        description="If worth_showing_anyway: one short sentence in Polish why, else null."
    )


INSTRUCTIONS = """\
You assess job offers for one candidate. Read the offer and fill every field of the
schema from the offer text only. Use "unknown"/null when the offer does not say it - never
guess. fit_score (0-100) says how attractive the offer is for this candidate, judged by
the candidate's criteria and preferences below. Do NOT add or remove points for workload,
rate, foreign location or contract type, and do NOT lower the score for required years
of experience - code handles those.

Reading the workload - it is rarely written as "part-time"; recognise any form, in Polish
or English, and fill workload, hours_per_week and workload_evidence:
- fractions of a full-time job: "0,5 FTE", "0.75 FTE", "1/2 etatu", "pół etatu", "3/4 etatu",
  "niepełny etat", "część etatu", "part-time", "half-time";
- hours: "20 h/tydzień", "20-30h per week", "80 h/mies.", "do 100 godzin miesięcznie",
  "kontrakt godzinowy, ok. 60 h w miesiącu";
- days: "2-3 dni w tygodniu", "10 MD/mies.", "8 man-days per month", "dostępność 3 dni";
- board metadata "part_time" in contract types also means part time;
- full time: "pełny etat", "full-time", "1 FTE", "40h/tydz.", "160 h/mies.", "8h dziennie";
- negotiable: "możliwy niepełny wymiar", "open to part-time", "elastyczny wymiar godzin".
  Only fewer hours count: "full-time contract, choose UoP or B2B", "forma współpracy do
  wyboru" or flexible start/end times of the working day are NOT negotiable workload.
  Without such a fragment to quote in workload_evidence, never answer full_time_negotiable.
- Fill main_stack, has_frontend_framework, python_centric and uses_azure carefully
  (e.g. "Python + React" fullstack -> has_frontend_framework true; a role whose language
  is Python without .NET or a frontend framework -> python_centric true): code rules
  depend on them.

Exceptions: if an offer seems to break a criterion but could still be worth the
candidate's attention (vague or negotiable terms, "rate open for experienced people",
"flexible cooperation model", a rate just below the threshold), set
worth_showing_anyway=true and explain why in one Polish sentence that names the concrete
signal from the offer text. Use it sparingly - not for offers that clearly and firmly
break a criterion, and never just because the fit is good: the decision must rest on
what the offer says, not on fit_score. Do not use it for a workload that is not stated
or for a technology that is merely "maybe".

The candidate's criteria and preferences:
"""


def build_system_prompt(profile_path: Path) -> str:
    return (
        INSTRUCTIONS
        + criteria.current().prompt_text
        + "\n\nCandidate profile:\n"
        + profile_path.read_text(encoding="utf-8")
    )


def offer_prompt(offer: Offer) -> str:
    salary = (
        f"{offer.rate_min}-{offer.rate_max} {offer.rate_currency}/{offer.rate_unit}"
        if offer.rate_min is not None or offer.rate_max is not None
        else "not stated in structured data"
    )
    if offer.header_only:
        description = (
            "(none - only the job-alert e-mail header above is available; the offer page "
            "cannot be read. Answer 'unknown' for everything the header does not state.)"
        )
    else:
        description = offer.description[:MAX_DESCRIPTION_CHARS]
    return (
        f"Title: {offer.title}\nCompany: {offer.company}\nLocation: {offer.location or '?'}\n"
        f"Contract types (board metadata): {', '.join(offer.contract_types) or '?'}\n"
        f"Salary (board metadata, may be UoP): {salary}\n\n"
        f"Description:\n{description}"
    )


class Scorer:
    """Claude-backed assessment. Raises anthropic errors to the caller."""

    def __init__(self, api_key: str, profile_path: Path, model: str = DEFAULT_MODEL) -> None:
        self.model = model
        self._client = anthropic.Anthropic(api_key=api_key)
        # Called with (model, response.usage) after every response, for cost tracking.
        self.on_usage: Callable[[str, Any], None] | None = None
        # Stable prefix (instructions + profile) is cached across offers.
        self._system = [
            {
                "type": "text",
                "text": build_system_prompt(profile_path),
                "cache_control": {"type": "ephemeral"},
            }
        ]

    def assess(self, offer: Offer) -> Assessment | None:
        response = self._client.messages.parse(
            model=self.model,
            max_tokens=2048,
            system=self._system,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": offer_prompt(offer)}],
            output_format=Assessment,
        )
        if self.on_usage is not None:
            self.on_usage(self.model, response.usage)
        if response.stop_reason == "refusal":
            log.warning("model refused offer %r", offer.title)
            return None
        return response.parsed_output


@dataclass
class Verdict:
    reject_reason: str | None = None
    raw_score: int | None = None
    score: int | None = None
    hourly_min: float | None = None
    hourly_max: float | None = None
    labels: list[str] = field(default_factory=list)
    summary: str = ""


def _rate_range(a: Assessment, offer: Offer, rates: dict[str, float]):
    if a.b2b_rate_min is not None or a.b2b_rate_max is not None:
        low, high, cur, unit = a.b2b_rate_min, a.b2b_rate_max, a.rate_currency, a.rate_unit
    elif offer.contract_types == ["b2b"]:
        # Board metadata is reliable only when B2B is the sole contract type.
        low, high, cur, unit = offer.rate_min, offer.rate_max, offer.rate_currency, offer.rate_unit
    else:
        return None, None
    return hourly_pln(low, cur, unit, rates), hourly_pln(high, cur, unit, rates)


# Words a fragment about a reduced or flexible number of hours contains.
_NEGOTIABLE_EVIDENCE = re.compile(
    r"part|niepełn|niepeln|mniejsz|wymiar|godzin|hour|\d\s*h\b|fte|etat|\bdni\b|days|\bmd\b|"
    r"elastyczn\w* (?:wymiar|liczb|ilo)|flexible (?:hours|workload)|reduced",
    re.I,
)


def effective_workload(a: Assessment) -> str:
    """The model's workload label, overridden by the hours it read when they are known.

    Hours decide: anything below 40 h/week is part time even if the model labelled it
    otherwise; 40 h or more is full time unless the offer explicitly allows fewer hours.
    """
    if a.workload == "full_time_negotiable" and not _NEGOTIABLE_EVIDENCE.search(
        a.workload_evidence or ""
    ):
        # "Negotiable" must rest on a quoted fragment about fewer hours; a choice of
        # contract type (UoP/B2B) or nothing at all does not count.
        return "full_time" if a.hours_per_week is not None or a.workload_evidence else "unspecified"
    if a.hours_per_week is None:
        return a.workload
    if a.hours_per_week < FULL_TIME_HOURS_PER_WEEK:
        return "part_time"
    return "full_time_negotiable" if a.workload == "full_time_negotiable" else "full_time"


def apply_rules(
    a: Assessment | None,
    offer: Offer,
    rates: dict[str, float],
    adjustments: dict[str, int] | None = None,
) -> Verdict:
    """Owner's criteria (docs/REQUIREMENTS.md) applied to an assessment.

    `adjustments` are the score corrections the owner approved (main stack -> points);
    they change the score only, never the rejection.
    """
    c = criteria.current()
    v = Verdict()
    if offer.is_foreign:
        v.labels.append("🌍 Zagraniczna")
    if a is None:
        v.labels.append("❔ Bez oceny")
        return v

    v.summary = a.summary_pl
    v.raw_score = a.fit_score  # kept for rejected offers too (weekly review of rejections)
    v.hourly_min, v.hourly_max = _rate_range(a, offer, rates)
    best_rate = v.hourly_max if v.hourly_max is not None else v.hourly_min
    workload = effective_workload(a)

    # Header-only offers (alert e-mail, page not readable): the rules that need the
    # description (contract, workload, work mode) cannot be judged, so they do not reject;
    # rate, level, language and technology can still be read from the header.
    needs_description = not offer.header_only
    if offer.header_only:
        v.labels.append(HEADER_ONLY_LABEL)
    # Companies "not to be turned down" keep the part-time criteria (80 PLN/h, any stack
    # related to the profile) even for full time; all other criteria apply as usual.
    top = top_company(offer.company)
    if top:
        v.labels.append(f"{TOP_COMPANY_LABEL}: {top}")
    # Full time (stated, or not stated at all) is accepted but held to a higher bar: a
    # 120+ PLN/h rate and a target stack. Header-only offers cannot be judged for it.
    full_time_rules = (
        needs_description and top is None and workload in ("full_time", "unspecified")
    )
    python_role = (
        a.python_centric or a.main_stack == "python"
    ) and not a.has_frontend_framework
    stack_ok = (
        not c.full_time_stacks
        or a.main_stack in c.full_time_stacks
        or (a.main_stack == "python" and a.has_frontend_framework)
    )
    clearly_part_time = workload == "part_time" and bool(
        a.hours_per_week is not None or a.workload_evidence or "part_time" in offer.contract_types
    )
    rejects = [
        (needs_description and a.b2b_possible == "no", "brak umowy B2B"),
        (
            full_time_rules and best_rate is not None and best_rate < c.min_hourly_full_time,
            f"pełny etat: stawka poniżej {c.min_hourly_full_time:g} PLN/h",
        ),
        (
            c.python_roles_need_part_time and python_role and not clearly_part_time,
            "technologia wymaga jednoznacznego niepełnego etatu",
        ),
        (
            full_time_rules and not stack_ok
            and not (c.python_roles_need_part_time and python_role),
            "pełny etat: technologia spoza listy docelowych",
        ),
        (
            best_rate is not None and best_rate < c.min_hourly_part_time,
            f"stawka poniżej {c.min_hourly_part_time:g} PLN/h",
        ),
        (best_rate is None and a.seniority in ("intern", "junior"), "junior bez podanej stawki"),
        (needs_description and a.work_mode == "onsite", "praca stacjonarna"),
        (
            needs_description and a.work_mode == "hybrid" and a.office_city is not None
            and not (c.hybrid_city_keyword and c.hybrid_city_keyword in a.office_city.lower()),
            "hybryda poza dozwolonym miastem",
        ),
        (
            needs_description and a.work_mode == "hybrid"
            and a.office_days_per_month is not None
            and a.office_days_per_month > c.max_office_days_per_month,
            f"hybryda częściej niż {c.max_office_days_per_month:g} dni w miesiącu",
        ),
        (a.other_required_language is not None, f"wymagany język: {a.other_required_language}"),
        (a.pure_devops_or_infra, "czysty DevOps / infrastruktura"),
        (a.stack_fit == "none", "technologie spoza profilu"),
    ]
    # All broken rules, not just the first, so reviews show the full picture.
    violated = "; ".join(reason for hit, reason in rejects if hit)
    if violated:
        # The veto rests on a concrete reason from the offer, never on the fit score.
        if not (a.worth_showing_anyway and (a.exception_reason_pl or "").strip()):
            v.reject_reason = violated
            return v
        # The model vetoes the rule: deliver, clearly marked as an exception.
        v.labels.append(f"⚠️ Wyjątek: {violated}")
        v.summary = f"{a.summary_pl} Mimo to warto: {a.exception_reason_pl}"

    penalty = 0
    if offer.is_foreign:
        penalty += c.foreign_penalty
    if needs_description and a.work_mode in ("hybrid", "onsite"):
        # On-site and hybrid outside the allowed city only get here as model-vetoed exceptions.
        penalty += c.hybrid_penalty
        city = a.office_city or "?"
        if a.work_mode == "onsite":
            v.labels.append(f"🏢 Stacjonarnie: {city}")
        elif a.office_city is None or (
            c.hybrid_city_keyword and c.hybrid_city_keyword in city.lower()
        ):
            v.labels.append(f"🏢 Hybryda {c.hybrid_city_name}".strip())
        else:
            v.labels.append(f"🏢 Hybryda: {city}")
        if a.work_mode == "hybrid" and (a.office_days_per_month is None or a.office_city is None):
            v.labels.append("⚠️ Niepewne: częstotliwość biura")
    if a.english_level in ("c1", "c2"):
        penalty += c.english_c1_penalty
        v.labels.append("🇬🇧 Angielski C1+")

    if workload == "part_time":
        hours = f" (~{a.hours_per_week:g} h/tydz.)" if a.hours_per_week else ""
        bonus_text = f", +{c.part_time_bonus} pkt" if c.part_time_bonus else ""
        v.labels.append(f"⏱ Niepełny etat{hours}{bonus_text}")
    elif workload == "full_time_negotiable":
        v.labels.append("⏱ Pełny etat, możliwy niepełny")
    if a.workload_evidence and workload in ("part_time", "full_time_negotiable"):
        v.summary = f"{v.summary} Wymiar: „{a.workload_evidence}”."
    if a.flexible_hours:
        v.labels.append("🕐 Elastyczne godziny")
    if a.work_mode == "unknown":
        v.labels.append("⚠️ Niepewne: tryb pracy")
    if a.b2b_possible == "unknown":
        v.labels.append("⚠️ Niepewne: B2B")

    bonus = c.part_time_bonus if workload == "part_time" else 0
    if a.uses_azure and stack_ok and c.azure_bonus:
        bonus += c.azure_bonus
        v.labels.append("☁️ Azure")
    correction = (adjustments or {}).get(a.main_stack, 0)
    if correction:
        stack = STACK_LABELS.get(a.main_stack, a.main_stack)
        v.labels.append(f"📊 Korekta z Twoich decyzji: {correction:+d} ({stack})")
    v.score = min(100, max(0, a.fit_score - penalty + bonus + correction))
    return v


def verdict_json(a: Assessment | None) -> str | None:
    return json.dumps(a.model_dump(), ensure_ascii=False) if a else None
