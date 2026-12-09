# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project in one paragraph

A 24/7 job-offer agent for a single user (the owner). It looks for B2B programming
contracts matching the owner's private criteria (kept in the gitignored
`docs/CRITERIA.private.md`, `profile/criteria.json`/`.md` and `profile/profile.md`, never in the repo). It polls
job boards and email alerts, normalizes offers into one model, deduplicates them, drops
only offers that clearly violate critical criteria, scores the rest with an LLM and
pushes them to Telegram in the order they were found. The owner decides and applies
manually; the agent only records the status the owner reports via Telegram buttons.

Status: **stages 0–5, 7 and 8 done, stage 6 in progress** (e-mail alerts: LinkedIn, pracuj.pl,
bulldogjob, theprotocol, Indeed, Useme live; inhire waits for its first alert e-mail) — running
24/7 in Docker on the owner's private laptop since 2026-11-30 (see `docs/SETUP.md`); VPS
later. Direct sources
justjoin.it, nofluffjobs.com, solid.jobs, czyjesteldorado.pl are polled, deduplicated, pre-filtered, scored by
Claude (facts extracted by the LLM, decisions made by code rules from the owner's
criteria) and delivered to Telegram with status buttons, sound for 80+ outside quiet
hours and a morning digest. Without `ANTHROPIC_API_KEY` offers go out unscored. Health
monitoring sends one Telegram alert per incident (broken/stale source, crashing cycles,
dead poller via the bot's watchdog, Claude API blocked/failing, call cap, budget) plus a
silent daily report and `/status`.
A weekly report (also `/raport`) ranks sources, summarizes the owner's decisions and
proposes score corrections the owner switches on.
See `docs/ROADMAP.md`.

## Commands

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev]"   # install (venv lives in .venv)
.\.venv\Scripts\python -m pytest -q                 # tests
.\.venv\Scripts\offers-agent init-db                # create data/offers.db
.\.venv\Scripts\offers-agent check-telegram --silent
.\.venv\Scripts\offers-agent poll --no-notify        # one cycle, store only (no Telegram, no LLM)
.\.venv\Scripts\offers-agent poll --source justjoin  # one cycle for one source, with Telegram
.\.venv\Scripts\offers-agent bot                     # handle Telegram buttons/commands
.\.venv\Scripts\offers-agent health --report         # status report; exit 1 if poller stalled
# Production runs in Docker and is redeployed automatically on every push to main
# (self-hosted runner, .github/workflows/deploy.yml). Manual access needs AGENT_HOME:
$env:AGENT_HOME="C:/projekty/my-offers-agent-prod"; docker compose ps
docker compose logs -f agent
```

The first poll of a source only records currently listed URLs (silent baseline);
later polls fetch and deliver only URLs not seen before.

## Code layout

| Path | Responsibility |
|---|---|
| `src/offers_agent/models.py` | `Offer`, `OfferStatus`, `WorkMode` |
| `src/offers_agent/db.py` | SQLite schema (`offers`, `sightings`, `status_events`) and access |
| `src/offers_agent/config.py` | `Settings` from env / `.env` |
| `src/offers_agent/notify/telegram.py` | Telegram Bot API client (silent flag, inline buttons) |
| `src/offers_agent/notify/format.py` | Offer → Telegram HTML message |
| `src/offers_agent/http.py` | `PoliteClient`: honest user agent, delay between requests |
| `src/offers_agent/sources/` | `Source` interface, JSON-LD + sitemap helpers, one module per site |
| `src/offers_agent/sources/email_alerts.py` | Gmail IMAP (read-only) + parsers for alert e-mails: LinkedIn, pracuj.pl, theprotocol, Indeed, Useme (header only), bulldogjob (page fetch) |
| `src/offers_agent/dedup.py` | Company/title keys, title similarity, duplicate / possible / repost matching |
| `src/offers_agent/filters.py` | Cheap pre-filter before the LLM (non-dev titles, junior w/o rate, low B2B rate); stack keywords for display |
| `src/offers_agent/scoring.py` | `Assessment` schema, `Scorer` (Claude structured output), `apply_rules` (owner's criteria → reject / penalties / labels) |
| `src/offers_agent/top_companies.py` | Companies "not to be turned down" (looser rules) and their name matching |
| `src/offers_agent/gems.py` | Daily "gems": rejected but tempting, very well paid offers sent with the 09:00 report |
| `src/offers_agent/rates.py` | NBP exchange rates, any rate → PLN/h |
| `src/offers_agent/quiet.py` | Quiet hours 23:00–08:30 Warsaw, sound rule (80+), last night window |
| `profile/profile.md` | Candidate profile sent to the LLM — local only (gitignored), see `profile.example.md` |
| `profile/criteria.json`, `profile/criteria.md` | The owner's private criteria (thresholds, bonuses, stack lists, top companies; criteria in words for the prompt) — local only, examples `criteria.example.*` |
| `src/offers_agent/criteria.py` | `Criteria` model and loader; neutral defaults when the files are missing |
| `src/offers_agent/pipeline.py` | `poll_source` (discover → fetch new → dedup → store → pre-filter), `score_pending`, `deliver_pending`, `refresh_messages` |
| `src/offers_agent/health.py` | Stateful alerts, LLM cost tracking, daily report, poller watchdog |
| `src/offers_agent/feedback.py` | Weekly report: source ranking, decision summary, owner-approved score corrections |
| `src/offers_agent/metrics.py` | Prometheus exporter (`offers-agent metrics`): reads the DB read-only at scrape time, counts and states only; scraped by the monitoring hub `my-monitoring` |
| `src/offers_agent/bot.py` | Status buttons, skip reasons, undo, `/zapisane` `/aplikowane` `/statystyki` `/status`; runs the watchdog |
| `scripts/harden_repo.py` | One-off GitHub settings for the public repo (fork approval, read-only token, secret scanning, `main` ruleset) |
| `src/offers_agent/cli.py` | `offers-agent` entry point (`init-db`, `check-telegram`, `poll`, `bot`, `health`) |

## Where to look

| File | What it holds |
|---|---|
| `docs/REQUIREMENTS.md` | What the agent must do, accepted/rejected features, behavioural rules |
| `docs/ARCHITECTURE.md` | Pipeline, modules, data model, stack |
| `docs/DECISIONS.md` | Decision log with reasons — check before re-proposing an alternative |
| `docs/ROADMAP.md` | Stages, current status, open questions waiting for the owner |
| `docs/SOURCES.md` | Researched job sources: access method, robots.txt, data available, verdict |
| `docs/SETUP.md` | Accounts and local environment the owner prepares (Telegram, Gmail, LinkedIn, Anthropic) |

Keep these docs current: when a decision is made, a stage finishes or a question is
answered, update the relevant doc in the same PR as the change.

## Non-negotiable rules

- **Never hide or reorder offers by score.** Delivery order = discovery order. Score 80+
  only adds a sound notification. Filters favour recall: uncertain offers pass, tagged.
- **The agent never applies, never sends anything on the owner's behalf**, and never
  changes an application status without the owner confirming it.
- **Privacy:** the owner's current employer must not learn about the job search. No
  LinkedIn account automation or scraping, no "Open to work", nothing using the
  employer's email or infrastructure. Git identity in this repo is the GitHub noreply
  address — never the work email from global git config.
- **Never commit critical or personal data** (the repo is public, MIT). That means: tokens,
  API keys, passwords, `.env`, the database, `profile/profile.md`, the owner's real e-mail
  addresses (personal, work or the alerts mailbox), Telegram chat ids / bot handles, real
  offers or e-mails from the owner's mailbox (use invented fixtures), employer names, **the owner's exact job criteria** (rate thresholds, workload rules,
  technology lists, work-mode rules, alert queries, top-company list contents): they go in
  the gitignored `profile/criteria.json`/`.md` (and notes in `docs/CRITERIA.private.md`);
  code, tests, docs and PRs use neutral or invented values and only say that criteria exist.
  Before every commit read the diff for these; `tests/test_repo_safety.py` is only a safety
  net. Git identity is the noreply address. If something leaks, rotate the secret first,
  then rewrite history — deleting the file in a new commit is not enough.
- **Secrets** live only in a local `.env` (gitignored). Never commit them, never ask the
  owner to paste keys or tokens into chat. Keep `.env.example` with empty values.

## Git workflow

- `main` is protected by convention: all work goes through a feature branch + PR,
  which Claude creates, merges (squash is not used — merge commit) and pushes.
- **Merging to `main` deploys to production** (the owner's PC) via the Deploy workflow:
  only merge what passed tests; check the run with `gh run list --workflow Deploy`.
- Never put runtime state in the repo: production `.env`, database and profile live in
  `AGENT_HOME` (`C:\projekty\my-offers-agent-prod`).
- Branch names: `feat/...`, `fix/...`, `docs/...`, `chore/...`, `refactor/...`.
- Commits: English, imperative title (≤ 72 chars) + body explaining exactly what the
  change brings and why. **No `Co-Authored-By` trailer.**
- PR descriptions: English, summary of changes + how it was verified.
- Pass multi-line commit messages via a file (`git commit -F <file>`) — PowerShell 5.1
  breaks here-strings piped to native commands.

## Environment

- Development: Windows 11, PowerShell 5.1, Python, Docker Desktop (WSL2).
- Production (later): small Linux VPS running the same Docker Compose setup.
- Repo lives in `C:\projekty\my-offers-agent-ai` (outside OneDrive); local data in
  gitignored `data/`.
- In PowerShell, refresh PATH before calling `python`/`docker` if a command is not
  found (they were installed after the session started). Docker's progress output on
  stderr shows up as `NativeCommandError` — it is not a failure.

## Communication

- Talk to the owner in **Polish**; code, comments, commits, PRs and docs in **English**.
- The owner is new to building AI agents: explain new concepts briefly when introducing them.
