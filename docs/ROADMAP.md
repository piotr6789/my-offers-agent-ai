# Roadmap

Estimated total: 40–60 hours, working MVP after stage 2.

| Stage | Scope | Status |
|---|---|---|
| 0 | Repository, docs, project context | ✅ done |
| 1 | Foundation: data model, SQLite, project layout, Docker, `.env` | ✅ done |
| 2 | MVP: direct sources (justjoin.it, nofluffjobs.com, solid.jobs) → DB → Telegram | ✅ done |
| 3 | Status buttons (Applied / Skip + reason / Save), application memory | ✅ done |
| 4 | Deduplication (URL, key, fuzzy), sightings, reposts | ✅ done |
| 5 | LLM scoring and part-time/B2B classification | ✅ done — verified live 2026-11-30 |
| 6 | Email-alert sources via Gmail/IMAP: LinkedIn, pracuj.pl, bulldogjob ✅ (2026-12-01), theprotocol, Indeed ✅ (2026-12-02), Useme ✅ (2026-12-07); inhire ⏳ when its first alert e-mail arrives; company watchlist later | 🟡 in progress |
| 7 | Health monitoring and failure alerts | ✅ done |
| 7b | 24/7 run on the owner's PC (Docker Desktop, autostart); VPS later | ✅ running since 2026-11-30 |
| 7c | Auto-deploy on merge to main (self-hosted runner) | ✅ done |
| 7d | Central monitoring: Prometheus exporter + Loki/Grafana hub (`my-monitoring`) shared with the owner's other apps | ✅ done (2026-12-02) |
| 8 | Weekly source ranking, feedback loop, later dashboard & analytics | ⏸ waiting for data (owner, 2026-12-02): after ~2–3 weeks / 100+ decisions; first cut = weekly source ranking + decision summary, then rule/score suggestions the owner approves; dashboard only if Telegram falls short |

Parallel task: **source discovery** — research and rate candidate sources (offer volume,
rate/contract data, ToS-compatible access, effort); owner picks MVP source.

## Setup progress

- ✅ Telegram bot works; token and chat id in local `.env`.
- ✅ Dedicated Gmail created and set as the LinkedIn email.
- ✅ LinkedIn alerts configured (see `ARCHITECTURE.md`).
- ✅ Python 3.12, WSL2 and Docker Desktop installed; repo moved out of OneDrive to
  `C:\projekty\my-offers-agent-ai`.
- ✅ Candidate profile (`profile/profile.md`, local only) and criteria (stage 5).
- ✅ Anthropic API key in `.env`, 5 USD credits, auto-reload off; live scoring check done.
- ⏸ Revoking the Telegram token (it was pasted in chat): owner decided 2026-11-30 to keep
  the current token for now; revisit before moving to a VPS.

## Open questions for the owner

- Past applications to import into the database?
- Daily volume comfort ceiling — check after the first days of real scoring.

Answered on 2026-11-30: the PC is private (not used for the current employer) → the
agent runs on it first, VPS later (decision 42).

Also answered on 2026-11-30 (see `REQUIREMENTS.md` → Owner's criteria): SQLite, Polish bot,
contract types, hours, work mode, rate, languages, time zones, industries, blacklist,
non-compete, preferences, threshold 80, quiet hours.
