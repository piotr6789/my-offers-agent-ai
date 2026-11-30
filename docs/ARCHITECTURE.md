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

## Foreign and hybrid offers (score penalties)

`normalize` sets `is_foreign` and `work_mode` from location / hiring entity (rule-based
first, the LLM classification may correct it). `scoring` subtracts configurable penalties
from the LLM score — `FOREIGN_SCORE_PENALTY=15` and `HYBRID_SCORE_PENALTY=15`, cumulative,
floor 0 — and keeps both raw and final scores for later calibration. `notify` renders the
🌍 Zagraniczna label. Penalised offers are never reordered.

Hybrid outside Poznań is rejected by `filters` only when the LLM is confident about it;
otherwise the offer passes tagged "uncertain".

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
   names). An LLM check for borderline cases can be added in stage 5.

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

Implemented so far (stages 1–2): `sources/` (justjoin, nofluffjobs, solidjobs),
`normalize` (inside `sources/jsonld.py`), `filters` (stack keywords only), `notify`
(client + formatting), `db`, plus `pipeline`, `http`, `models`, `config` and `cli`
(`poll --loop` acts as the scheduler), `bot` (stage 3) and `dedup` (stage 4).
Still planned: `scoring`.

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
Commands: `/zapisane`, `/aplikowane`, `/statystyki`, `/pomoc`. SQLite runs in WAL mode
because poller and bot write concurrently.

### Polling cycle (stage 2)

1. `discover()` lists offer URLs cheaply (sitemap or listing pages).
2. First run of a source: all URLs go to `seen_urls` silently (baseline).
3. Later runs: unseen URLs (max 300 per cycle) are fetched one by one with a 1 s delay;
   JSON-LD → `Offer` → `offers` + `sightings`. Fetch errors leave the URL unseen for retry.
4. `filters.reject_reason` sets `offers.filter_reason` (kept for later calibration).
5. `deliver_pending` sends every unfiltered, undelivered offer in id (discovery) order and
   sets status `shown`; `refresh_messages` then edits messages of offers that gained new
   sightings (text + current status keyboard). Telegram failures leave work pending for
   the next cycle.

Since stage 4, step 3 runs `dedup.find_match` before storing a new offer (see below).

## Data model (SQLite)

- `offers` — one row per unique offer; normalized fields, `is_foreign`, current `status`,
  `filter_reason` (why it was not delivered), `notified_at` / `message_id`, dedup keys
  (`company_key`, `title_key`), `possible_duplicate_of`, `repost_of`, `needs_refresh`
  (message must be re-rendered after a new sighting).
- `seen_urls` — every URL a source listed (incl. the silent baseline), per source.
- `source_state` — baseline time, last poll time and last error per source (input for
  health monitoring later).
- `kv` — small key/value store (e.g. Telegram update offset).
- `sightings` — every publication of an offer on a source (`UNIQUE(source, external_id)`);
  multiple sightings per offer = "also seen on".
- `status_events` — append-only history of status changes with optional reason
  (e.g. skip reason), used later for scoring calibration.

## Stack

- Python, SQLite (proposed, awaiting confirmation), `requests`/`httpx`, Playwright where
  a site needs a browser, Anthropic Python SDK (`claude-haiku-5-5`), Telegram Bot API.
- Docker Compose for both local runs and the VPS.
- Secrets in `.env`.

## Estimated cost

- LLM: a few USD/month (tens to ~150 offers/day reaching the model). Hard cap: 10 USD/month
  spending limit in Claude Console, no auto-reload.
- VPS: ~4–5 EUR/month (e.g. Hetzner), only from the deployment stage.

## Candidate sources (to be verified in source discovery)

Only **Polish sources** are in scope (foreign offers are accepted only when they appear
there — see `REQUIREMENTS.md`). Researched verdicts per source: **`docs/SOURCES.md`**.

Polish IT: Just Join IT, No Fluff Jobs, theprotocol.it, Bulldogjob, Pracuj.pl, Indeed (pl).
Freelance: Useme.
Other: company careers-page watchlist, LinkedIn job-alert emails with location Poland
(daily, via IMAP).

Dropped: RemoteOK, We Work Remotely, HN "Who is hiring", Upwork — foreign job boards.

### LinkedIn alerts configured (2026-11-30, delivered to the dedicated Gmail)

| Alert | Location | Filters |
|---|---|---|
| `("part-time" OR "part time" OR "niepełny etat" OR "B2B" OR "freelance" OR "kontrakt") AND (".NET" OR "C#" OR Python OR Angular OR React OR Vue OR TypeScript OR JavaScript)` | Poland | Remote |
| Same part-time/B2B query as above (meant as Poznań hybrid; LinkedIn kept Poland, no filter) | Poland | — (any mode) |
| `(".NET" OR "C#" OR Python OR Angular OR React OR Vue OR TypeScript OR JavaScript OR Azure) AND (developer OR engineer OR programista)` | Poland | Remote |
| Job preferences: 9 developer titles (Full Stack, .NET, Python, Frontend, Backend, Angular, React, Vue.js, TypeScript) | Poland | Remote |
| "Top job picks for you" recommendations | — | — |

LinkedIn ignores the employment-type filter in saved alerts, so most alert results are
full-time; part-time/B2B detection is the agent's job. It also failed to save a Poznań +
hybrid alert, so one alert covers all of Poland in any work mode — the agent enforces
"hybrid only in Poznań".

Each source must be fetched in a way compatible with its terms of service.
