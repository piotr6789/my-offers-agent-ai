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

## Deduplication (cheapest first)

1. Canonical URL (strip tracking params).
2. Key: normalized company + normalized title + work mode/location.
3. Fuzzy: embeddings similarity or a short LLM check for borderline cases.

A duplicate is not discarded — it is attached as a new *sighting* ("also seen on ...");
sightings feed source ranking. Reposts (same offer returning after ~30 days) are detected
and flagged.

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

Names are a plan, not yet code — update this table when the code lands.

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

Polish IT: Just Join IT, No Fluff Jobs, theprotocol.it, Bulldogjob, Pracuj.pl, Indeed.
Remote/contract: RemoteOK, We Work Remotely, HN "Who is hiring".
Freelance: Useme, Upwork.
Other: company careers-page watchlist, LinkedIn job-alert emails (daily, via IMAP).

Each source must be fetched in a way compatible with its terms of service.
