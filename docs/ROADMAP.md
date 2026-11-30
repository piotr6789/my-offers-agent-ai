# Roadmap

Estimated total: 40–60 hours, working MVP after stage 2.

| Stage | Scope | Status |
|---|---|---|
| 0 | Repository, docs, project context | ✅ done |
| 1 | Foundation: data model, SQLite, project layout, Docker, `.env` | ✅ done |
| 2 | MVP: direct sources (justjoin.it, nofluffjobs.com, solid.jobs) → DB → Telegram | ✅ done |
| 3 | Status buttons (Applied / Skip + reason / Save), application memory | ✅ done |
| 4 | Deduplication (URL, key, fuzzy), sightings, reposts | ✅ done |
| 5 | LLM scoring and part-time/B2B classification | ⬜ |
| 6 | Email-alert sources (LinkedIn, theprotocol, pracuj, bulldogjob, useme, indeed) via Gmail/IMAP, watchlist | ⬜ |
| 7 | 24/7 on VPS, health monitoring, failure alerts | ⬜ |
| 8 | Weekly source ranking, feedback loop, later dashboard & analytics | ⬜ |

Parallel task: **source discovery** — research and rate candidate sources (offer volume,
rate/contract data, ToS-compatible access, effort); owner picks MVP source.

## Setup progress

- ✅ Telegram bot `@piotr_offers_bot` works; token and chat id in local `.env`.
- ✅ Dedicated Gmail created and set as the LinkedIn email.
- ✅ LinkedIn alerts configured (see `ARCHITECTURE.md`).
- ✅ Python 3.12, WSL2 and Docker Desktop installed; repo moved out of OneDrive to
  `C:\projekty\my-offers-agent-ai`.
- ⬜ Anthropic Console account + API key.
- ⬜ Before production (stage 7): revoke the Telegram token (it was pasted in chat).

## Open questions for the owner

Setup
- SQLite OK? Bot language Polish?
- Installed: VS Code?
- Is this Windows PC also used for work for the current employer?

Profile
- CV text; technologies must-have / nice-to-have / avoid; target seniority and years.

Critical criteria
- Accepted contract types (B2B, mandate, project contract, freelance).
- Hours per week min/max.
- Work mode: remote (Poland) and hybrid in Poznań (−15) confirmed; hybrid elsewhere is
  filtered out. Still open: on-site work (Poznań or elsewhere) — reject or pass tagged?
  Foreign offers allowed with label and −15 (only from Polish sources).
- Minimum rate (amount, currency, hourly/monthly, net B2B).
- Accepted time zones / working hours.
- Excluded industries and company types.

Preferences & conflicts
- Soft preferences for scoring.
- Company blacklist (incl. clients/competitors of current contractors).
- Non-compete / exclusivity clauses in current contracts.

History & settings
- Past applications to import.
- Confirm threshold 80 and quiet hours 23:00–08:30.
- Daily volume comfort ceiling (30 / 60 / 100).
