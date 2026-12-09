# MyOffersAgent

**A private, 24/7 AI agent that hunts for B2B programming contracts (full time or part time, part time strongly preferred) on Polish job boards and delivers only the offers worth reading to Telegram, built with production-grade engineering practices.**

It polls job boards and job-alert e-mails every 15 minutes, merges the same position
published on several sites, lets Claude read every offer and extract the facts that
matter (contract type, real workload in any phrasing, work mode, B2B rate, languages,
stack), applies the owner's criteria as deterministic code rules and pushes what is left
to Telegram with one-tap status buttons. Think of a personal recruiter that reads
hundreds of ads a day, but never applies on your behalf and never tells your employer.

[![Deploy](https://github.com/piotr6789/my-offers-agent-ai/actions/workflows/deploy.yml/badge.svg)](https://github.com/piotr6789/my-offers-agent-ai/actions/workflows/deploy.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Claude](https://img.shields.io/badge/LLM-Claude%20Haiku%205.5-D97757)
![Telegram](https://img.shields.io/badge/Telegram-bot-26A5E4)
![Docker](https://img.shields.io/badge/docker-ready-2496ED)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57)
![Status](https://img.shields.io/badge/status-running%2024%2F7-success)

---

## Why this project exists

Good B2B contracts for senior developers exist, but they are a needle in a haystack:
most offers never state the workload, the same ad is copied across five boards, and the
good ones are gone within days. Part-time contracts are the rarest and the most wanted,
so they get a big score bonus; full-time offers are accepted too, but only for target
stacks and at a higher rate. Checking every board by hand is a part-time job in
itself. This project is built around four ideas:

1. **The LLM reads, the code decides.** Claude extracts facts into a strict schema
   (`hours_per_week` from "0,5 FTE", "80 h/mies.", "2–3 dni w tygodniu", the B2B rate,
   office days per month...). The owner's criteria are plain, tested Python rules on top
   of those facts, so a rejection is always explainable and the model cannot "feel" an
   offer through.
2. **Recall first, never reorder.** Only offers that clearly break a hard criterion are
   dropped; uncertain ones arrive tagged. Offers arrive in the order they were found: the
   score is information (and a sound above 80), never a filter or a ranking.
3. **Private by design.** The current employer must not learn about the search: no
   LinkedIn automation or scraping, a dedicated alerts mailbox read strictly read-only,
   an anonymized candidate profile kept out of git, secrets only in a local `.env`.
4. **Polite and lawful collection.** Honest user agent, low request rate, `robots.txt`
   respected, anti-bot protection never bypassed. Boards that block automation are
   followed through their own alert e-mails instead.

## Status

Running 24/7 since 2026-11-30 on the owner's private machine (Docker Desktop), deployed
automatically on every merge to `main`.

| Stage | Scope | State |
|---|---|---|
| 0. Foundation | Repo, docs, data model, SQLite, Docker, `.env` | Done |
| 1. Direct sources | justjoin.it, nofluffjobs.com, solid.jobs via sitemaps / listings + JSON-LD | Done |
| 2. Telegram workflow | Status buttons, skip reasons, undo, `/zapisane` `/aplikowane` `/statystyki` | Done |
| 3. Deduplication | Canonical URLs, company/title keys, fuzzy titles, reposts, "also on" | Done |
| 4. LLM scoring | Claude structured output, owner's rules, penalties, labels, model veto, weekly review | Done |
| 5. E-mail alert sources | LinkedIn, pracuj.pl, bulldogjob, theprotocol, Indeed, Useme live; inhire pending | In progress |
| 6. Operations | Health alerts, watchdog, daily report, cost tracking, CI/CD to the local machine | Done |
| 7. Recommendations | Daily "gems", companies "not to be turned down" | Done |
| 7b. Central monitoring | Prometheus exporter, logs and dashboards in the shared `my-monitoring` Grafana | Done |
| 8. Feedback loop | Weekly source ranking, decision summary, owner-approved score corrections; dashboard later | Done |
| 9. VPS | Same Docker Compose stack on a small Linux server | Planned |

Details: [`docs/ROADMAP.md`](docs/ROADMAP.md).

## How an offer flows

```mermaid
flowchart LR
    subgraph Sources
        D[Job boards<br/>sitemaps, listings]
        M[Alert e-mails<br/>Gmail IMAP, read-only]
    end
    D --> N[Normalize<br/>JSON-LD, e-mail parsers]
    M --> N
    N --> X{Dedup}
    X -- same job elsewhere --> S[(Sighting:<br/>also on ...)]
    X -- new --> P[Pre-filter<br/>no LLM cost]
    P --> L[Claude Haiku<br/>fact extraction]
    L --> R[Owner's rules<br/>in code]
    R -- passes --> T[Telegram<br/>buttons, sound 80+]
    R -- rejected --> G[Gems / weekly review]
    T --> B[Owner taps:<br/>applied / saved / skipped]
    B --> DB[(SQLite)]
```

## Architecture

```mermaid
flowchart LR
    subgraph agent [Container: agent - poll every 15 min]
        SRC[sources/] --> PIPE[pipeline]
        PIPE --> DEDUP[dedup]
        PIPE --> SCORE[scoring<br/>Assessment + apply_rules]
        PIPE --> HEALTH[health<br/>alerts, report, cost]
    end
    subgraph bot [Container: bot - long-poll Telegram]
        BOT[bot<br/>buttons, commands] --> WD[watchdog]
    end
    SCORE <--> CL[Claude API]
    PIPE <--> DB[(SQLite WAL<br/>shared volume)]
    BOT <--> DB
    PIPE --> TG[Telegram Bot API]
    BOT <--> TG
```

- **Two processes, one database.** The poller works in cycles; the bot answers taps
  instantly and also watches the poller's heartbeat, because a dead process cannot report
  its own death.
- **LLM as a parser, not a judge.** `Assessment` is a Pydantic schema returned via
  structured output; `apply_rules` turns it into reject / penalties / labels. The model
  may only veto a rule with a concrete reason quoted from the offer, and an unstated
  workload can never be vetoed.
- **Sources behind one interface.** `discover()` lists offer URLs cheaply, `fetch()`
  normalizes one offer; e-mail sources implement the same interface on top of IMAP.
- **Stateful, de-duplicated alerts.** Every incident (broken or stale source, crashing
  cycles, blocked API, budget) is reported once, with a "resolved" message when it ends.

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
[`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md).

## Sources

| Source | Access | Data |
|---|---|---|
| justjoin.it | Newest listing + daily sitemap, JobPosting JSON-LD | Full |
| nofluffjobs.com | Category listings, JSON-LD | Full |
| solid.jobs | Offers sitemap, JSON-LD | Full |
| bulldogjob.pl | Discovered from alert e-mails, offer page JSON-LD | Full |
| pracuj.pl | Alert e-mails (pages behind anti-bot) | Header + salary |
| LinkedIn | Alert e-mails (automated access forbidden) | Header |
| theprotocol.it, Indeed, Useme | Alert e-mails | Live (header only) |
| inhire.io | Alert e-mails | Parser added when its first alert arrives |

Research, `robots.txt` findings and verdicts for 19 boards: [`docs/SOURCES.md`](docs/SOURCES.md).

## What the agent looks for

| | Part time (below 40 h/week) | Full time (or workload not stated) |
|---|---|---|
| Score | **+20 points** | no bonus |
| Rate (net B2B) | 80+ PLN/h | **120+ PLN/h** |
| Stack | any stack related to the profile, including Python alone | .NET backend; frontend (Vue / React / Angular); fullstack (.NET or Python + frontend); AI/LLM developer in any language. Python alone is not enough, nor Python + Azure |

Azure next to a target stack adds 5 points. Everywhere: B2B contract, remote (or Poznań
hybrid with at most 1–2 office days a month), English up to B2, no pure DevOps. Offers
from a curated list of top companies keep the part-time bar even when full time. The
agent only reports; the owner decides and applies.

## What the owner gets on Telegram

- **Offers** in discovery order: final score, title, company, location, contract, rate
  normalized to PLN/h (NBP exchange rates), detected stack, labels (🌍 foreign,
  🏢 hybrid, ⏱ part time (+20 points), ☁️ Azure, 📧 header only, 🏆 top company, ⚠️ uncertain), a two-sentence
  summary and links to every board it appeared on.
- **Buttons**: applied / saved / skip (one tap for the reason) / reply / interview /
  rejection, with undo; statuses feed later calibration.
- **Sound only for 80+** outside quiet hours (23:00–08:30), plus a morning digest of the
  night's 80+ offers.
- **Daily report** at 09:00: per-source activity, rejections, Claude cost, open alerts,
  and up to three **💎 gems**: B2B offers in .NET / frontend / AI at 140+ PLN/h that the
  criteria rejected for another reason (e.g. on-site or hybrid outside Poznań) but that
  might still be worth a look.
- **Commands**: `/status`, `/zapisane` (with action buttons per offer), `/aplikowane`, `/statystyki`, `/raport`, `/pomoc`.

## Tech stack

| Area | Choice |
|---|---|
| Language / runtime | Python 3.12, standard library first |
| LLM | Anthropic Python SDK, Claude Haiku 5.5 with structured output (Pydantic), prompt caching, `effort: low` |
| HTTP | httpx with a polite client (honest user agent, delay, conditional GET with ETag) |
| Data | SQLite in WAL mode, in-place migrations, `sqlite3` without an ORM |
| Messaging | Telegram Bot API (HTML messages, inline keyboards, long polling) |
| Mail | `imaplib` (read-only EXAMINE + BODY.PEEK) and `email` with an HTML tokenizer |
| Quality | pytest (175 tests), synthetic fixtures for every parser and rule |
| Delivery | Docker Compose (agent + bot + metrics exporter), healthcheck, GitHub Actions on a self-hosted runner |

## Engineering practices

- **Rules are code, and code is tested.** Every owner criterion, penalty, label, veto
  guard and edge case (0,8 FTE, "choose UoP or B2B", hybrid outside Poznań, foreign
  currency rates) has a test; the LLM is replaced by fakes in tests and checked live on
  real offers before merging.
- **Continuous deployment to a local machine.** Merging to `main` triggers a self-hosted
  runner that runs the whole test suite, rebuilds and restarts the containers, verifies
  both are running and prunes replaced images. A failing test never reaches production.
- **Production state outside the repository.** `.env`, database and profile live in a
  separate folder selected by `AGENT_HOME`; Compose refuses to start without it, so a
  development checkout cannot replace the running agent by accident.
- **Resilient by default.** One broken source never stops the others; API errors retry,
  then deliver unscored; an empty credit balance pauses scoring instead of flooding the
  chat; the loop waits on the wall clock, so it resumes right after the laptop wakes up.
- **Cost under control.** Cached system prompt, cheap pre-filter, daily call cap, cost
  tracked per response and an alert at 80% of the monthly budget. Measured cost is about
  $0.0004 per offer.
- **Decisions are written down.** 50+ numbered decisions with their reasons in
  [`docs/DECISIONS.md`](docs/DECISIONS.md), kept in sync with the code in the same pull
  request.
- **Disciplined git history.** One branch per stage or fix, descriptive English commits
  explaining what and why, a pull request for every change.

## Getting started

Prerequisites: Python 3.12, Docker, a Telegram bot token, an Anthropic API key and
(optionally) a dedicated Gmail with an app password for alert e-mails.

```powershell
# Development
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -q
copy .env.example .env                               # fill in tokens, never commit
copy profile\profile.example.md profile\profile.md   # anonymized candidate profile

.\.venv\Scripts\offers-agent check-telegram          # test message
.\.venv\Scripts\offers-agent poll --no-notify        # one cycle, store only (no Telegram, no LLM)
.\.venv\Scripts\offers-agent poll                    # one full cycle
.\.venv\Scripts\offers-agent bot                     # buttons and commands
.\.venv\Scripts\offers-agent health --report         # status report
```

Production runs from a separate folder (`.env`, `data/`, `profile/`) selected by
`AGENT_HOME` and is deployed by the self-hosted runner on every merge to `main`:

```powershell
$env:AGENT_HOME = "C:/path/to/production-folder"
docker compose up -d --build
docker compose logs -f agent
```

Configuration is via environment variables (see [`.env.example`](.env.example)); setup
of every account step by step: [`docs/SETUP.md`](docs/SETUP.md).

## Safety notes

- **The agent never applies and never contacts anyone.** It only reads, scores and
  notifies; every application is made by the owner, and statuses change only on the
  owner's tap.
- **No account automation.** LinkedIn is followed only through its own job-alert
  e-mails; the alerts mailbox is opened read-only.
- **Scores are an opinion of a model.** They never hide an offer; hard criteria are
  explicit code you can read in `src/offers_agent/scoring.py`.

## License

[MIT](LICENSE).
