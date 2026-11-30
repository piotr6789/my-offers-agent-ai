# Requirements

## Goal

Help the owner find a new **part-time, B2B programming** contract while employed.
Run 24/7, catch every new matching offer quickly, show it on Telegram, remember what the
owner did with it.

## Core requirements

1. Runs 24/7 (local during development, VPS in production).
2. Discovers and evaluates which job sources are worth monitoring; new sources are added
   only after the owner approves them.
3. Catches every new offer (polling every 10–15 min per source) and delivers it immediately.
4. Target: programmer, part-time (niepełny etat), B2B. Detailed critical criteria —
   **pending from the owner** (see `ROADMAP.md`).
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
- **Quiet hours 23:00–08:30**: everything silent; 80+ sound notifications deferred to
  08:30 (proposed, awaiting confirmation).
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
- **Work mode**: remote (Poland) or hybrid **in Poznań only**.
  - Hybrid in Poznań: delivered with **−15 points** score penalty (configurable).
  - Hybrid outside Poznań: rejected when the classification is confident, otherwise
    delivered tagged "uncertain".
  - Penalties add up (e.g. foreign + hybrid = −30), floor 0.
  Unclear location → treat as domestic, tag as uncertain.
- Status changes are always confirmed by the owner.

## Offer status lifecycle

`new → shown → saved | skipped | applied → reply | interview | rejected`

On "skip" the bot asks (one tap) for a reason: rate too low, full-time, wrong tech,
company, other. Reasons feed scoring calibration.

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
| 10 | Learning from decisions | ✅ | Tunes scoring; owner also gives periodic feedback |
| 11 | Source ranking report | ✅ | **Weekly** |
| 12 | Company enrichment (size, reviews, funding) | ✅ | Curiosity only, non-critical |
| 13 | Company careers-page watchlist | ✅ | |
| 14 | Health monitoring (source stopped returning offers) | ✅ | Telegram alert |
| 15 | Quiet hours 23:00–08:30 | ✅ | |
| 16 | Web dashboard (kanban, stats, filters) | ✅ later | Telegram is enough for MVP |
| 17 | Market analytics (tech & rates in part-time B2B) | ✅ later | |
| 18 | Foreign offers with 🌍 label and score penalty | ✅ | See behavioural rules |
| 19 | Hybrid (Poznań) score penalty −15 | ✅ | See behavioural rules |

## Volume risk

Loose filter + every offer delivered may mean 30–100 messages/day. Calibrate after the
first week; the owner's comfort ceiling is **pending**.
