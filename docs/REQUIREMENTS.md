# Requirements

## Goal

Help the owner find a new programming contract while employed. Detailed criteria are private (see below).
Run 24/7, catch every new matching offer quickly, show it on Telegram, remember what the
owner did with it.

## Core requirements

1. Runs 24/7 (local during development, VPS in production).
2. Discovers and evaluates which job sources are worth monitoring; new sources are added
   only after the owner approves them.
3. Catches every new offer (polling every 10–15 min per source) and delivers it immediately.
4. Target: programmer contract — detailed criteria are private (see below).
5. Same position published on several sites is shown once, with "also seen on: ...".
6. Tracks which offers the owner applied to and which were skipped.
7. Never applies. The owner applies manually and reports the outcome via Telegram buttons.
8. LinkedIn only via private job-alert emails (no account access). No Facebook.

## Behavioural rules

- **Recall over precision.** Hard filters reject only offers that break a critical
  criterion with high confidence (e.g. an explicit contract type the owner excluded).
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
  - get a **weaker score**: a penalty from the LLM score (configurable, floor 0), so
    they reach the 80+ sound threshold less often.
- **Work mode**: the owner's allowed work modes are private (see below). Allowed hybrid
  gets a score penalty, other modes are rejected; penalties add up, floor 0.
  Unclear location or office frequency → delivered, tagged "uncertain".
- Status changes are always confirmed by the owner.

## Owner's criteria

The exact criteria (contract, workload, rate thresholds, technologies, work mode,
languages, top-company list) are the owner's private data and are **not** kept in this
public repository. They live in the gitignored `profile/criteria.json` (numbers, lists), `profile/criteria.md`
(in words, for the LLM), `docs/CRITERIA.private.md` (notes) and the candidate profile
`profile/profile.md`; `src/offers_agent/scoring.py` only holds the rule logic. Principles that do not reveal them:

- Hard rules reject only definite violations; "unknown" never rejects.
- The model may veto a rejection with a concrete reason from the offer text; the score
  never decides delivery.
- Sound for high scores outside quiet hours.

## Offer status lifecycle

`new → shown → saved | skipped | applied → reply | interview | rejected`

On "skip" the bot asks (one tap) for a reason: rate too low, workload / contract,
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
| 17 | Market analytics (technologies and rates) | ✅ later | |
| 18 | Foreign offers with 🌍 label and score penalty | ✅ | See behavioural rules |
| 19 | Hybrid score penalty | ✅ | See behavioural rules |
| 20 | Language-level requirement penalty | ✅ | Other required languages → rejected |
| 22 | Companies "not to be turned down" | ✅ 2026-12-02 | A curated list of top companies gets looser rules; delivered in the normal flow with a 🏆 label |
| 21 | Daily "gems" (💎 perełki) with the 09:00 report | ✅ 2026-12-01 | 0–3 well-paid offers in the owner's favourite technologies that the rules rejected for another reason; sent once each, silently, with status buttons |

## Volume risk

Loose filter + every offer delivered may mean 30–100 messages/day. Calibrate after the
first week; the owner's comfort ceiling is **pending**.
