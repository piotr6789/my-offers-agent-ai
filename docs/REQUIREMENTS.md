# Requirements

## Goal

Help the owner find a new **B2B programming** contract while employed — full time or part time, with part time strongly preferred (+20 points). Until 2026-12-09 only part time was wanted (decision 59).
Run 24/7, catch every new matching offer quickly, show it on Telegram, remember what the
owner did with it.

## Core requirements

1. Runs 24/7 (local during development, VPS in production).
2. Discovers and evaluates which job sources are worth monitoring; new sources are added
   only after the owner approves them.
3. Catches every new offer (polling every 10–15 min per source) and delivers it immediately.
4. Target: programmer, B2B; any workload, part time (niepełny etat) preferred — detailed criteria below.
5. Same position published on several sites is shown once, with "also seen on: ...".
6. Tracks which offers the owner applied to and which were skipped.
7. Never applies. The owner applies manually and reports the outcome via Telegram buttons.
8. LinkedIn only via private job-alert emails (no account access). No Facebook.

## Behavioural rules

- **Recall over precision.** Hard filters reject only offers that break a critical
  criterion with high confidence (e.g. explicitly "full-time employment contract only").
  If unsure → deliver with an "uncertain" tag.
- **No sorting by score.** Offers arrive in discovery order. Score is information only.
- **Score ≥ 80** → message with sound notification; others → silent message.
- **Quiet hours 23:00–08:30** (Warsaw time): everything silent; after 08:30 one message
  with sound lists the 80+ offers that arrived during the night (confirmed).
- **Reposts** are flagged ("you already saw / skipped this") and still delivered.
- **Foreign offers** are in scope (changed 2026-11-30), **but only when found on Polish
  sources** — Polish job boards and LinkedIn alerts with location Poland. The agent does
  not search foreign job boards (RemoteOK, We Work Remotely, HN, Upwork, ...) nor
  EU/worldwide LinkedIn alerts. An offer is *foreign* when its location or hiring entity
  is outside Poland — including remote offers for "European Union", "EMEA", "Europe" or
  "Worldwide". Foreign offers:
  - are delivered like any other offer (same discovery order, never hidden),
  - always carry a visible **🌍 Zagraniczna** label in the Telegram message,
  - get a **weaker score**: −15 points from the LLM score (configurable, floor 0), so
    they reach the 80+ sound threshold less often.
- **Work mode**: remote, or hybrid **in Poznań with at most 1–2 office days per month**.
  - Such hybrid: delivered with **−15 points** score penalty.
  - Hybrid with more office days (1 day/week or more) or outside Poznań: rejected.
  - On-site: rejected.
  - Penalties add up (e.g. foreign + hybrid = −30), floor 0.
  Unclear location or office frequency → delivered, tagged "uncertain".
- Status changes are always confirmed by the owner.

## Owner's criteria (given 2026-11-30, applied in stage 5)

The candidate profile (CV summary without personal data) lives in the gitignored
`profile/profile.md`; `profile/profile.example.md` shows the format.

| Criterion | Rule |
|---|---|
| Technologies — full time | Only target stacks: **.NET backend**, **frontend** (Vue / React / Angular, one or several), **fullstack** (.NET or Python + Vue/React/Angular), **AI/LLM developer** (any language, also Python). **Python alone is rejected, Python + Azure too** (the owner is not a typical Python developer, Python is an add-on); so are JVM, data/BI and other stacks. **Azure** next to a target stack is a plus (+5). Applies to offers with full time or an unstated workload. |
| Technologies — part time | No must-have. Any technology from the CV fits, **including Python alone**. "X or other backend/frontend technology" fits. DB-centric roles with a .NET/Python option fit. AI/LLM developer roles fit. Only roles with technologies completely outside the profile are rejected. |
| Avoid | Pure DevOps / SRE / cloud-infrastructure roles → rejected. Azure is fine together with the owner's languages. Roles requiring only technologies outside the CV → rejected. |
| Contract | B2B only (freelance fine when invoiced B2B). UoP-only → rejected. |
| Workload | **Any workload is accepted** (changed 2026-12-09; before, full time and unstated workload were rejected). **Part time** (< 40 h/week, e.g. 0,5 / 0,75 / 0,8 / 0,9 FTE, no minimum) **adds +20 points** to the score (capped at 100). Full time and an **unstated workload** (treated as full time) are accepted but must meet the full-time bar (stack above, 120+ PLN/h). Full time with an explicit option of fewer hours is judged by the part-time rules, without the bonus. Part time is recognised in any form ("0,5 FTE", "pół etatu", "20 h/tydz.", "80 h/mies.", "10 MD/mies.", "2–3 dni w tygodniu", "part-time"…), converted to hours per week; the hours decide (0,8 FTE = 32 h → accepted, 1 FTE = 40 h → rejected). |
| Rate | If stated: **part time ≥ 80 PLN/h, full time (or unstated workload) ≥ 120 PLN/h** net B2B, any currency (NBP rate). The cheap pre-filter before the LLM only drops B2B rates below 80 PLN/h (it cannot know the workload). Range counts by its upper bound. Month = 168 h, day = 8 h. If not stated: mid level or higher (junior/intern rejected). Years of experience ignored. |
| Languages | Owner: Polish, English B2. English C1/C2 required → −15. Any other required language → rejected. |
| Companies "not to be turned down" | For ~40 fast-growing product companies (ElevenLabs, Revolut, Anthropic, Stripe, JetBrains, Booksy, … — list in `src/offers_agent/top_companies.py`) **the part-time bar applies even to full time** (80 PLN/h, any stack related to the profile — they were exempt from the part-time-only rule before full time was accepted for everyone); all other criteria still apply (B2B, remote or Poznań hybrid, level, language). Such offers carry "🏆 Firma nie do odrzucenia" and arrive in the normal flow (added 2026-12-02). |
| Time zones, industries, company blacklist, non-compete | None. |
| Scoring preferences | **+20 for part time** (added by code after the LLM score, capped at 100), +5 for Azure next to a target stack, flexible hours rated by the LLM. Full-time targets (.NET, frontend, fullstack, AI) are the LLM's best fits. |
| Sound | Final score ≥ 80, outside quiet hours. |
| Exceptions | Rules are strict, but the model can veto a rejection when the offer text gives a concrete reason it may still be interesting (vague/negotiable terms) — the score never decides delivery (decision 44). Since 2026-12-09 this covers the full-time stack and rate rules as well. "Full time, fewer hours possible" needs a quoted fragment about hours, not a choice of contract type (decision 50); it arrives as "⚠️ Wyjątek". A weekly silent review lists rejected offers the model rated 70+. |

## Offer status lifecycle

`new → shown → saved | skipped | applied → reply | interview | rejected`

On "skip" the bot asks (one tap) for a reason: rate too low, full-time / not B2B,
technology, company, work mode / location, level, other. Reasons feed scoring calibration.

## Features

| # | Feature | Decision | Notes |
|---|---|---|---|
| 1 | LLM score 0–100 + short reasoning | ✅ | Informational only, no sorting |
| 2 | Sound notification for 80+ | ✅ | All offers still delivered in order |
| 3 | Rate normalization (PLN/h, monthly net B2B), flag "no range" | ✅ | Informational |
| 4 | Red-flag detection | ✅ | Critical criteria come from the owner |
| 5 | Expired offer detection | ✅ | |
| 6 | Repost detection | ✅ | Flag only, never drop |
| 7 | Cover letter / CV tailoring drafts | ❌ | |
| 8 | Gmail reply tracking | ⏸ deferred | Rated 4/10; revisit after a month of use |
| 9 | Follow-up reminders | ❌ | |
| 10 | Learning from decisions | ✅ done 2026-12-07 | Proposes score corrections the owner approves; owner also gives periodic feedback |
| 11 | Source ranking report | ✅ done 2026-12-07 | **Weekly**, and `/raport` on demand |
| 12 | Company enrichment (size, reviews, funding) | ✅ | Curiosity only, non-critical |
| 13 | Company careers-page watchlist | ✅ | |
| 14 | Health monitoring (source stopped returning offers) | ✅ done | Telegram alerts, daily report, `/status`, watchdog — see ARCHITECTURE |
| 15 | Quiet hours 23:00–08:30 | ✅ | |
| 16 | Web dashboard (kanban, stats, filters) | ✅ later | Telegram is enough for MVP |
| 17 | Market analytics (tech & rates in part-time B2B) | ✅ later | |
| 18 | Foreign offers with 🌍 label and score penalty | ✅ | See behavioural rules |
| 19 | Hybrid (Poznań) score penalty −15 | ✅ | See behavioural rules |
| 20 | English C1/C2 requirement penalty −15 | ✅ | Other required languages → rejected |
| 22 | Companies "not to be turned down" | ✅ 2026-12-02 | Workload rule lifted for a curated list of top companies; delivered in the normal flow with a 🏆 label; recently rejected offers from them are re-checked from the stored assessment (no LLM call) |
| 21 | Daily "gems" (💎 perełki) with the 09:00 report | ✅ 2026-12-01 | 0–3 offers rejected by the criteria that could tempt the owner to change jobs (since full time is accepted, these are rejections for other reasons, e.g. on-site or hybrid outside Poznań): **B2B (the only hard condition)**, B2B rate ≥ 140 PLN/h (135–139 only if the model rates it 80+), main stack .NET (alone or with other tech), frontend, or AI/LLM developer; not Python-only, data/analytics, JVM; not junior, not pure DevOps, no other required language. Sent once each, silently, with status buttons |

## Volume risk

Loose filter + every offer delivered may mean 30–100 messages/day. Calibrate after the
first week; the owner's comfort ceiling is **pending**.
