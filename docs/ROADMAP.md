# Roadmap

Estimated total: 40–60 hours, working MVP after stage 2.

| Stage | Scope | Status |
|---|---|---|
| 0 | Repository, docs, project context | ✅ done |
| 1 | Foundation: data model, SQLite, project layout, Docker, `.env` | ✅ done |
| 2 | MVP: direct sources (justjoin.it, nofluffjobs.com, solid.jobs) → DB → Telegram | ✅ done |
| 3 | Status buttons (Applied / Skip + reason / Save), application memory | ✅ done |
| 4 | Deduplication (URL, key, fuzzy), sightings, reposts | ✅ done |
| 5 | LLM scoring and part-time/B2B classification | ✅ code done — ⏳ live API check after the owner buys credits |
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
- ✅ Candidate profile (`profile/profile.md`, local only) and criteria (stage 5).
- ⬜ Anthropic Console account + API key: owner buys credits at the end of stage 5;
  then run one live scoring check on real offers.
- ⬜ Before production (stage 7): revoke the Telegram token (it was pasted in chat).

## Open questions for the owner

- Is this Windows PC also used for work for the current employer?
- Past applications to import into the database?
- Daily volume comfort ceiling — check after the first days of real scoring.

Answered on 2026-11-30 (see `REQUIREMENTS.md` → Owner's criteria): SQLite, Polish bot,
contract types, hours, work mode, rate, languages, time zones, industries, blacklist,
non-compete, preferences, threshold 80, quiet hours.
