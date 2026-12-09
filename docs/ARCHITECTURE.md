# Architecture

## Principle

~90% deterministic pipeline, LLM only where rules are not enough. A fully LLM-driven
agent "browsing the web" every few minutes would be expensive, slow and unpredictable.

LLM is used for:
- scoring fit 0–100 with reasoning,
- classifying part-time / B2B / rate / red flags from free-text descriptions,
- fuzzy deduplication of borderline cases,
- (agentic part) discovering and evaluating new sources, on demand.

## Pipeline

```
[Sources] -> [Fetchers] -> [Normalize] -> [Dedup] -> [Hard filters] -> [LLM scoring]
 job boards   API/RSS/      one Offer      URL/key/    high-confidence   score, reasoning,
 RSS, email   HTTP/         model          fuzzy       rejects only      part-time/B2B,
 alerts       Playwright                                                 rate, red flags
                                                                              |
[Telegram bot] <- [Notifier: silent / sound, quiet hours] <-------------------+
 buttons: Applied / Skip(reason) / Save
      |
      v
[SQLite: offers, sources, sightings, statuses, feedback, source stats]
```

Order matters: cheap filters and dedup before the LLM, so only surviving offers cost tokens.

## Scoring (stage 5, `scoring.py`, `rates.py`, `quiet.py`)

Split of responsibilities: **the LLM only reads the offer, code decides.**

1. `filters.reject_reason` (before the LLM, free): non-programming titles (QA, PM, PO,
   designer, analyst, support, admin, DevOps/SRE, SAP/Salesforce/ServiceNow, sales…)
   unless the title also names a programming role (developer, engineer, programista,
   fullstack, backend, frontend…), junior/intern titles without a salary, and B2B-only
   salaries below 80 PLN/h (the lowest bar; the 120 PLN/h full-time bar is a rule after
   the LLM, which reads the workload). No title or keyword filter touches e-mail alerts:
   the mailbox is selected by sender only.
2. `Scorer.assess` (Claude, default `claude-haiku-5-5`, effort `low`, structured output
   via `messages.parse` + Pydantic `Assessment`): B2B possible, workload (part-time /
   full-time negotiable / full-time / unspecified) plus `hours_per_week` (FTE fractions,
   monthly hours, man-days and days per week converted; 1 FTE = 40 h) and a verbatim
   `workload_evidence`; `effective_workload` lets the hours override the label (< 40 h =
   part time), flexible hours, work mode, office city
   and days per month, seniority, B2B rate (min/max/currency/unit), required English level,
   other required language, stack fit (match / open / partial / none), `main_stack`,
   `has_frontend_framework` (Angular/React/Vue part of the role), `uses_azure`, pure DevOps,
   `fit_score` 0–100 and a Polish one-line summary. "unknown"/null when not stated.
   The system prompt = instructions + `profile/profile.md`, cached (`cache_control`).
3. `apply_rules` turns the assessment into a verdict using the owner's criteria
   (`REQUIREMENTS.md`): rejections only on definite values (never on "unknown"); penalties
   foreign −15, hybrid/on-site −15, English C1+ −15 (cumulative, floor 0); bonuses
   part time +20 and Azure +5 (cap 100); labels for part-time, Azure, flexible hours, hybrid,
   C1+, foreign and uncertain fields. **Full-time rules** (workload full time or unstated,
   description available, not a top company): rate ≥ 120 PLN/h and `main_stack` in
   `FULL_TIME_STACKS` (.NET, frontend, AI/LLM) or Python with a frontend framework;
   part time needs only 80 PLN/h and any stack related to the profile.
   **Model veto:** the prompt also lists the criteria; when an offer breaks a rule but the
   model sets `worth_showing_anyway` (vague/negotiable terms, rate just below the
   threshold…) with a concrete reason from the offer text (the fit score plays no part —
   decision 44), the offer is delivered with "⚠️ Wyjątek: <rule>" and
   the model's reason instead of being rejected. `raw_score` is stored for rejected offers
   too.
4. Rates: `rates.hourly_pln` converts any currency/period to PLN/h (NBP table A, cached
   daily in `kv`; month = 168 h, day = 8 h, year = 2016 h).
5. `pipeline.score_pending` stores the verdict (`filter_reason = "llm: …"` for rejections).
   No API key → offers are delivered unscored ("❔ Bez oceny"). API errors retry next cycle;
   after 3 failed attempts the offer is delivered unscored. `MAX_LLM_CALLS_PER_DAY`
   (default 1000) caps spend; over the cap offers wait for the next day.
6. Delivery: only scored offers are sent, still in discovery order. Sound only for final
   score ≥ 80 outside quiet hours 23:00–08:30 Warsaw time; after 08:30 one digest message
   with sound lists the 80+ offers delivered during the night.
7. Weekly review (silent message every 7 days): offers rejected by rules although the
   model rated them 70+, with the rule that rejected them — input for tuning the rules.

`poll --no-notify` stores offers only — no Telegram and no paid LLM calls.

## Deduplication (stage 4, `dedup.py`, no LLM)

1. Same source + external id → already known, skipped (`sightings` unique key).
2. Normalized keys stored per offer: `company_key` (lowercase, ASCII, legal forms such as
   "Sp. z o.o.", "S.A.", "Polska" removed) and `title_key` (ASCII, `.NET`→`dotnet`,
   `C#`→`csharp`, gender markers like "(k/m)" and work-mode words removed).
3. Candidates = offers of the same `company_key` seen in the last 365 days. Score =
   Jaccard similarity of title word sets after synonyms (engineer/programista/dev →
   developer, regular/medior → mid); different explicit seniority levels score 0.
4. Decision:
   - score ≥ 0.9 and last seen ≤ 30 days ago → **duplicate**: attached as a new sighting,
     no new message; the original message is re-rendered with "👀 Także na: …".
   - score ≥ 0.9 and last seen > 30 days ago → **repost**: new offer with `repost_of`,
     delivered with "🔁 Repost — widziana <date>, status: … (reason)".
   - 0.7 ≤ score < 0.9 → **possible duplicate**: new offer with `possible_duplicate_of`,
     delivered with "⚠️ Możliwy duplikat: <link>" (never hidden).
5. Not covered: the same client offer posted by different agencies (different company
   names). An LLM check for borderline cases is a possible later addition.

Live check 2026-11-30: 40 nofluffjobs offers vs. justjoin.it candidates → 7 correct
duplicates, 0 false merges.

## Planned modules (Python)

| Module | Responsibility |
|---|---|
| `sources/` | One fetcher per source behind a common interface |
| `normalize` | Map raw data to the `Offer` model; parse rates, mode, location |
| `dedup` | Three-layer duplicate detection, sightings, reposts |
| `filters` | Hard, high-confidence rejection rules from critical criteria |
| `scoring` | Anthropic API calls, structured JSON output |
| `notify` | Telegram messages, buttons, quiet hours, digests |
| `bot` | Handles button callbacks; accepts commands only from `TELEGRAM_CHAT_ID` |
| `scheduler` | Polling loop per source, health checks |
| `db` | SQLite schema and access |

Implemented (stages 1–5): `sources/` (justjoin, nofluffjobs, solidjobs), `normalize`
(inside `sources/jsonld.py`), `filters` (cheap pre-filter), `notify` (client +
formatting), `db`, `pipeline`, `http`, `models`, `config`, `cli` (`poll --loop` acts as
the scheduler), `bot` (stage 3), `dedup` (stage 4), `scoring`, `rates`, `quiet`
(stage 5). Still planned: email-alert sources (stage 6), health checks (stage 7).

### Telegram bot (stage 3)

Separate process (`offers-agent bot`, compose service `bot`) long-polling `getUpdates`;
the update offset is stored in `kv` so restarts don't replay taps. Only the owner's chat
id is served. Callback data is `<action>:<offer_id>[:<reason>]`:

| Action | Effect |
|---|---|
| `a` / `v` | status `applied` / `saved` |
| `s` → `r:<code>` | show skip reasons → status `skipped` with reason (`rate`, `fulltime`, `tech`, `company`, `mode`, `level`, `other`) |
| `p` / `i` / `x` | after applying: `reply` / `interview` / `rejected` |
| `u` | undo: return to the previous status (status stack rebuilt from `status_events`, undo events carry reason `undo`) |
| `b` | back from the reason picker |

The keyboard under a message is replaced after each tap to reflect the current status.

`/zapisane` is actionable, so the owner does not scroll back to old messages: 8 offers per
page, each with a button row ✅ applied / ⏭ skip (asks the reason) / 🗑 remove from saved /
🔎 locate, plus "undo last change". Callback data is `l:<op>:<offer_id>:<page>[:<reason>]`.
A change made in the list also updates the buttons under the offer's own message. Private
chats have no message links, so 🔎 sends a short reply to the offer's message — tapping the
quote scrolls to it.

Commands: `/zapisane`, `/aplikowane`, `/statystyki`, `/pomoc`. SQLite runs in WAL mode
because poller and bot write concurrently.

### Polling cycle (stage 2)

1. `discover()` lists offer URLs cheaply (sitemap or listing pages).
2. First run of a source: all URLs go to `seen_urls` silently (baseline).
3. Later runs: unseen URLs (max 300 per cycle) are fetched one by one with a 1 s delay;
   JSON-LD → `Offer` → `offers` + `sightings`. Fetch errors leave the URL unseen for retry.
4. `filters.reject_reason` sets `offers.filter_reason` (kept for later calibration);
   since stage 5 the remaining offers are scored by the LLM (see Scoring).
5. `deliver_pending` sends every unfiltered, scored, undelivered offer in id (discovery) order and
   sets status `shown`; `refresh_messages` then edits messages of offers that gained new
   sightings (text + current status keyboard). Telegram failures leave work pending for
   the next cycle.

Since stage 4, step 3 runs `dedup.find_match` before storing a new offer (see below).

## Companies "not to be turned down" (`top_companies.py`)

`TOP_COMPANIES` maps a display name to aliases in the normalized `dedup.company_key`
form; an offer matches when its key equals an alias or starts with `"<alias> "` (aliases
prefixed with `=` are ordinary words and match exactly only). In `apply_rules` a match
adds "🏆 Firma nie do odrzucenia: <name>" and switches off the full-time rules (120 PLN/h and
target stacks), so the part-time bar applies; every other rule stays. Each cycle
`reconsider_rejected` re-applies the rules to all offers rejected in the last 7 days,
reusing the stored assessment (no LLM call), so list edits and rule changes take effect
for recent offers too.

## Daily gems (`gems.py`)

With the 09:00 report (first cycle after 09:00 Warsaw), `select_gems` looks at offers
rejected by the owner's rules (`filter_reason LIKE 'llm:%'`) in the last 3 days that were
never sent (`gem_at`, `notified_at` empty) and keeps those with `b2b_possible = yes`,
`main_stack` in dotnet / frontend / ai_llm (new Assessment field, the role's main
technology), a B2B rate ≥ 140 PLN/h (135–139 only with fit ≥ 80), not junior, not pure
DevOps, no other required language. Order: rate ≥ 140 first, then fit, then rate; at most
3. The report lists them, then each is sent as its own silent offer message ("💎 Perełka —
stack, rate", rejection reason, model fit as the score) with the usual status buttons, and
marked `gem_at` + `notified_at`. Offers scored before the field existed have no
`main_stack` and are never gems.

## Feedback loop (stage 8, `feedback.py`)

The weekly silent message (sent with the review of high-fit rejections) and `/raport`
show the last 7 days: sources ranked by offers the owner wanted (applied or saved), skip
reasons, how score bands and technologies relate to decisions, and observations that
need a rule discussion (e.g. most "full time" skips being header-only offers).

**Score corrections.** Over the last 60 days, a technology (`main_stack`, without
"other") with at least 5 decisions that is wanted at most half as often as average gets a
proposed −10; one wanted 1.75× as often (and at least half the time) a proposed +10.
Nothing changes until the owner taps ✅. A correction is stored in `kv`
(`score_adjust:<stack>`), applies to offers scored afterwards, is shown as a "📊" label
and can be switched off in the same report; "✖ Nie" hides a proposal for 4 weeks. It
moves the score (and so the 80+ sound) and never affects rejection or order.

## Health monitoring (stage 7, `health.py`)

Alerts go to the same Telegram chat; each is sent **once** when a problem starts (except `source_stale`, which repeats; sound
outside quiet hours, silent at night) and a silent "✅ resolved" follows when it ends.
Open alerts are kept in `kv` as `alert:<key>`.

| Alert | Trigger | Checked by |
|---|---|---|
| `source_fail:<name>` | 3 failed polls in a row: discovery error, page layout change (exception), empty listing, or every new offer fetch failing | poller, after each cycle |
| `source_stale:<name>` | No new offer URL for 12 h (justjoin), 24 h (nofluffjobs), 72 h (others). **Repeated every 72 h** while it lasts (outside quiet hours). For e-mail sources the text says whether no alert arrived, alerts arrive but yield no offers (parser), or they only repeat known offers | poller |
| `cycle` | 3 poll cycles in a row ended with an unexpected exception | poller |
| `watchdog` | No finished cycle for max(3 × interval, 45 min) — process dead or stuck | **bot** process (a dead poller cannot report itself); no alert during a grace period after the bot starts or the machine wakes up (decision 43) |
| `llm_blocked` | Claude API refuses calls: no credits, bad key, no permission. Scoring stops, offers wait (decision 41) | poller |
| `llm_errors` | Transient API errors with no successful scoring for 3 cycles | poller |
| daily cap | `MAX_LLM_CALLS_PER_DAY` reached (once per UTC day) | poller |
| budget | Month-to-date Claude cost ≥ 80% of `LLM_MONTHLY_BUDGET_USD` (once per month) | poller |

Cost tracking: `Scorer.on_usage` passes each response's `usage` to
`health.record_llm_usage`, which prices it (Haiku 5.5: $0.10 / $0.50 per MTok in/out,
cache write 1.25×, cache read 0.1×) and adds it to `kv` day and month totals. The
Anthropic API has no balance endpoint, so the budget alert is based on this estimate.

Daily report (silent, first cycle after 09:00 Warsaw) and `/status` in the bot: last
cycle, per-source new URLs / offers in 24 h, new / duplicate / pre-filtered /
rule-rejected / delivered / waiting offers, Claude calls and cost (today, month, budget),
open alerts. `offers-agent health` exits 1 when the poller is stalled (Docker healthcheck;
`--report` prints the report).

## Central monitoring (`metrics.py`, hub: github.com/piotr6789/my-monitoring)

Besides its own Telegram alerts (stage 7) the agent is plugged into the owner's central
monitoring hub: one Prometheus, Loki and Grafana shared by all of the owner's apps.

- **Exporter:** a third container, `metrics` (`offers-agent metrics`, port 9101), serves
  `/metrics`. It opens the SQLite database **read-only at scrape time**, so it needs no hooks in
  the poller or the bot, survives their restarts and can never change the data. The agent does not
  depend on it (nor on the hub).
- **What it exposes:** counts, states and timestamps only - never titles, companies, URLs or skip
  reasons. Poller (`offers_agent_last_cycle_timestamp_seconds`, `..._poll_interval_minutes`,
  `..._cycle_failures`, `..._open_alerts`), per source (`..._source_consecutive_failures`,
  `..._source_last_poll_timestamp_seconds`, `..._source_last_new_timestamp_seconds`,
  `..._sightings_total`), pipeline (`..._offers_stored_total`, `..._offers_delivered_total`,
  `..._offers_filtered_total`, `..._offers_waiting`, `..._offers{status}`), owner decisions
  (`..._decisions_total{status}`), Claude usage (`..._llm_cost_usd{period}`,
  `..._llm_calls_today`) and `..._metrics_up` (0 when the database cannot be read).
- **Wiring:** the `metrics` container joins the shared Docker network `monitoring` under the alias
  `offers-agent-metrics`; the hub scrapes it through `prometheus/targets/offers-agent.yml`. All
  three containers carry the labels `monitoring.logs=true` and `monitoring.app=offers-agent`, which
  makes the hub's Alloy ship their logs to Loki.
- **Dashboards and alert rules live in the hub repository**, not here. A metric renamed here must be
  renamed there too (the hub's post-deploy smoke test catches a miss).

## Data model (SQLite)

- `offers` — one row per unique offer; normalized fields, `is_foreign`, current `status`,
  `filter_reason` (why it was not delivered), `notified_at` / `message_id`, dedup keys
  (`company_key`, `title_key`), `possible_duplicate_of`, `repost_of`, `needs_refresh`
  (message must be re-rendered after a new sighting), scoring (`scored_at`,
  `score_attempts`, `assessment` JSON, `raw_score`, `score`, `hourly_min`/`hourly_max`
  in PLN/h, `labels` JSON, `summary`).
- `seen_urls` — every URL a source listed (incl. the silent baseline), per source.
- `source_state` — baseline time, last poll time, last error, consecutive failures and
  time of the last new URL per source (input for health monitoring).
- `kv` — small key/value store (Telegram update offset, NBP rates, daily LLM call count,
  last morning digest).
- `sightings` — every publication of an offer on a source (`UNIQUE(source, external_id)`);
  multiple sightings per offer = "also seen on".
- `status_events` — append-only history of status changes with optional reason
  (e.g. skip reason), used later for scoring calibration.

## Stack

- Python 3.12, SQLite (stdlib, WAL), `httpx`, Anthropic Python SDK 2.x
  (`claude-haiku-5-5`, configurable via `ANTHROPIC_MODEL`), Pydantic (structured output),
  `tzdata` (Warsaw time on Windows/Docker), Telegram Bot API.
- Docker Compose for both local runs and the VPS.
- Secrets in `.env`.

## Estimated cost

- LLM (Haiku 5.5, $0.10 / $0.50 per 1M tokens): ~3k input + ~500 output tokens per
  offer ≈ $0.00055; 150–250 offers/day reaching the model ≈ **$2–6/month** (max ~$11 at the measured cost with
  the default `MAX_LLM_CALLS_PER_DAY=1000`), plus the 10 USD/month limit in Claude Console.
  Sonnet 5.5 would be ~$15–30/month, Opus 5.5 ~$50–80/month.
  **Measured 2026-11-30** (11 real offers, Haiku 5.5): ~$0.00037 per offer — most input
  tokens are cache reads of the instructions + profile — i.e. ≈ $3/month at 250 offers/day.
- Total with a VPS: ≈ 25–47 PLN/month; without a VPS (own PC): ≈ 8–25 PLN/month.
- VPS: ~4–5 EUR/month (e.g. Hetzner), only from the deployment stage.

## Candidate sources (to be verified in source discovery)

Only **Polish sources** are in scope (foreign offers are accepted only when they appear
there — see `REQUIREMENTS.md`). Researched verdicts per source: **`docs/SOURCES.md`**.

Polish IT: Just Join IT, No Fluff Jobs, theprotocol.it, Bulldogjob, Pracuj.pl, Indeed (pl).
Freelance: Useme.
Other: company careers-page watchlist, LinkedIn job-alert emails with location Poland
(daily, via IMAP).

Dropped: RemoteOK, We Work Remotely, HN "Who is hiring", Upwork — foreign job boards.

### E-mail alert sources (stage 6, `sources/email_alerts.py`)

- `Mailbox` logs in to Gmail over IMAP with the app password and **EXAMINEs "All Mail"**
  (read-only, `BODY.PEEK`): nothing is marked read, moved or deleted; mails the owner
  already opened still count.
- One `Source` per board (`linkedin`, `pracuj`, `bulldogjob`), filtered by sender
  domain. Position = highest processed IMAP UID per board in `kv`
  (`email_position:<board>` = `<UIDVALIDITY>:<UID>`), saved by `poll_finished()` only after
  the poll stored its offers. The first poll reads the last 7 days.
- No silent baseline (`baseline_on_first_run = False`): an alert already is a "new
  offers" notification. An empty inbox is not a source error (`empty_listing_is_error =
  False`), so health checks rely on the stale timer (72 h without a new offer).
- Parsers flatten the HTML into (text, link, class) tokens and read each board's layout;
  canonical URLs without tracking parameters (`linkedin.com/jobs/view/<id>/`,
  `pracuj.pl/praca/…,oferta,<id>`, `bulldogjob.com/companies/jobs/<id>-<slug>`).
- `header_only` offers (LinkedIn, pracuj): the prompt tells the model there is no
  description; rules that need it (B2B, workload, work mode) do not reject; label
  "📧 Tylko nagłówek z alertu…". Bulldogjob pages are fetched for the full JSON-LD offer.
- Dedup: a full offer matching a header-only one is stored and scored separately, linked
  as a possible duplicate, so a description is never lost behind a header.

### LinkedIn alerts configured (2026-11-30, delivered to the dedicated Gmail)

| Alert | Location | Filters |
|---|---|---|
| `("part-time" OR "part time" OR "niepełny etat" OR "B2B" OR "freelance" OR "kontrakt") AND (".NET" OR "C#" OR Python OR Angular OR React OR Vue OR TypeScript OR JavaScript)` | Poland | Remote |
| Same part-time/B2B query as above (meant as Poznań hybrid; LinkedIn kept Poland, no filter) | Poland | — (any mode) |
| `(".NET" OR "C#" OR Python OR Angular OR React OR Vue OR TypeScript OR JavaScript OR Azure) AND (developer OR engineer OR programista)` | Poland | Remote |
| Job preferences: 9 developer titles (Full Stack, .NET, Python, Frontend, Backend, Angular, React, Vue.js, TypeScript) | Poland | Remote |
| "Top job picks for you" recommendations | — | — |
| `("B2B" OR "kontrakt B2B" OR contractor) AND (".NET" OR "C#" OR Angular OR React OR Vue OR TypeScript OR Python OR Azure OR "AI engineer" OR LLM) AND (developer OR engineer OR programista)` — B2B incl. full time (added 2026-12-03, owner creates it by hand) | Poland | Remote, posted in the last 24 h |

LinkedIn ignores the employment-type filter in saved alerts, so most alert results are
full-time; since 2026-12-09 full time is wanted too (for target stacks), so the agent
judges every result. The alerts above name no AI/LLM role except the last one — adding
an alert for `("AI engineer" OR "LLM" OR "AI developer")` would widen the AI pool. It also failed to save a Poznań +
hybrid alert, so one alert covers all of Poland in any work mode — the agent enforces
"hybrid only in Poznań".

Each source must be fetched in a way compatible with its terms of service.
