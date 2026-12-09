# Job sources (Poland, IT)

Research done 2026-11-30: web search for Polish IT job boards, then a technical probe of
each site — `robots.txt`, sitemaps, and whether offer pages expose schema.org
`JobPosting` JSON-LD (the structured data boards publish for Google for Jobs).

**Rule:** we only read what a site publicly allows (robots.txt, sitemaps, public offer
pages) at a low request rate. We never bypass anti-bot protection, log in, or call
endpoints disallowed in robots.txt (e.g. `/api/`). Sites that block plain HTTP get
**email alerts** to the dedicated Gmail instead (stage 6).

## Summary

| Source | Type | robots.txt | Plain HTTP | JobPosting JSON-LD | Discovery of new offers | Verdict |
|---|---|---|---|---|---|---|
| **justjoin.it** | IT | offers allowed, `/api/` disallowed | ✅ 200 | ✅ title, company, `employmentType`, salary (min/max, unit), location, `validThrough` | sitemap `active-jobs/part0.xml` (~10.8k offers, `lastmod`) | **MVP candidate #1** |
| **nofluffjobs.com** | IT | offers (`/pl/job/...`) allowed, `/api/` + `/posting/` disallowed | ✅ 200 | ✅ very rich: `employmentType` (e.g. CONTRACTOR), salary incl. per-day, skills, seniority, location | category listing pages (20 offers/page), no sitemap in robots | **Fetcher #2** |
| **solid.jobs** | IT | everything allowed | ✅ 200 | ✅ `employmentType`, salary, skills, experience | `sitemap-offers.xml` (~3.8k, `lastmod`) | **Fetcher #3** — ToS has no scraping clause |
| **czyjesteldorado.pl** | IT aggregator (~29k offers from boards, career pages, ATS; ~1500 new/day) | `Allow: /`, `/api/` and `/redirect/` disallowed (outbound apply links), crawl-delay only for SEO bots | ✅ 200 | ✅ title, description, `datePosted`, company, location, `jobLocationType`, `employmentType`, `baseSalary` (min/max, unit) when the offer has one | sitemap index → `sitemap/jobs/1..4.xml` (~5000 offers each, ascending ids); no ETag | **Fetcher #4** (added 2026-12-09); no automated-access clause found in the terms of use, privacy policy or about page; also advertises an MCP server (`/_mcp`, needs a session; not used) |
| theprotocol.it | IT | allowed | ❌ 403 (anti-bot) | — | — | Email alerts |
| pracuj.pl | general (big IT section) | offers allowed | ❌ 403 (Cloudflare, re-checked 2026-12-01) | — | — | **Email alerts, header only** |
| bulldogjob.pl | IT | mostly allowed (`/feeds` disallowed); `/companies/jobs/` allowed | ✅ 200 on offer pages (re-checked 2026-12-01; was 403) | ✅ JobPosting JSON-LD | none used | **Email alerts for discovery + offer page fetch** (full description) |
| useme.com | freelance | `/pl/jobs/` allowed, crawl-delay 10 | ❌ 403 (anti-bot) | — | — | **Email alerts** (since 2026-12-07) — category notifications of new gigs |
| 4programmers.net/Praca | IT community | allowed | ❌ 403 (anti-bot) | — | — | Low priority |
| pl.indeed.com | general | heavy restrictions | anti-bot | — | — | Email alerts |
| aplikuj.pl | general | allowed | — | — | — | ToS explicitly forbids scraping → email alerts or skip |
| olx.pl, gowork.pl, praca.pl, infopraca.pl | general | mostly allowed | not probed | — | — | Skip (low IT quality, duplicates) |
| rocketjobs.pl | general (Just Join IT's sister) | same as justjoin | ✅ | ✅ | sitemap (~13k) | Skip — IT offers are on justjoin.it |
| pl.jooble.org, nuzle.pl | aggregators | partly restricted | — | — | — | Skip — only duplicates of other boards |
| inhire.io | IT | allowed; `app.inhire.io` has none | ✅ | ❌ | none — offers render client-side from an undisclosed backend; sitemap lists only blog posts | **Email alerts** — no direct fetching possible; profile must stay hidden from companies |
| LinkedIn | general | — | — | — | job-alert emails | Already set up (email alerts) |

## Implementation status

- ✅ justjoin.it, nofluffjobs.com (categories backend, frontend, fullstack; `?page=5` →
  up to 100 newest per category), solid.jobs — implemented in `src/offers_agent/sources/`
  and verified live on 2026-11-30 (10 800 / 244 / 3 825 offers listed).
- Notes from live checks: justjoin's sitemap repeats some URLs (deduplicated), is not
  ordered; its JSON-LD can list both B2B and UoP (`["full_time", "b2b"]`) — only the
  first salary is kept for now.
- **justjoin sitemap is regenerated once a day (~04:00 UTC)** (`Last-Modified` header;
  no new URLs during the day). Fix: every cycle also reads the public listing
  `/job-offers/all-locations?orderBy=DESC&sortBy=published`, whose HTML embeds the 50
  newest offer slugs (16 of them were missing from the sitemap at 12:05 UTC). The
  sitemap part is fetched with `If-None-Match` and only re-downloaded when its ETag
  changes (verified: 304 Not Modified).

## Recommended approach per source

### justjoin.it (MVP)
1. Every cycle: newest-offers listing (50 slugs, near real time) + sitemap part
   `active-jobs/part0.xml` (~2.5 MB, conditional GET, changes daily).
2. Diff URLs against `seen_urls` → only new offers.
3. Fetch each new offer page, parse the `JobPosting` JSON-LD.
   Example fields: `employmentType: ["FULL_TIME"]`, `baseSalary {currency, unitText:
   MONTH, minValue, maxValue}`, `jobLocation.address`, `applicantLocationRequirements`.

Caveat: JJ's JSON-LD showed only one salary/contract variant in the sample; offers with
both B2B and UoP may expose more detail in the page body — check during implementation.

### nofluffjobs.com
Listing pages such as `/pl/backend` link to `/pl/job/<slug>`; each offer page has rich
JSON-LD (`employmentType: CONTRACTOR`, `baseSalary` per day/month, `skills`, location
requirements). Paginate category listings relevant to the owner's stack.

### solid.jobs
`sitemap-offers.xml` with `lastmod` + JSON-LD on offer pages (`employmentType:
CONTRACTOR`, salary, skills). Same pattern as justjoin.

### czyjesteldorado.pl
Aggregator that also indexes employer career pages and ATS systems, so it shows offers
that appear on no job board. Each offer page names its original source ("Źródło: …"),
so many are duplicates of boards we already read; deduplication links them. Only the
last sitemap part gets new offers each cycle, older parts are re-read every 6 h. The
`/redirect/` apply links are never requested.

### Blocked boards (theprotocol, pracuj, bulldogjob, useme, indeed)
Plain HTTP gets 403 from anti-bot protection. Bypassing it (headless browser stealth,
proxies) is fragile and against the sites' intent, so we don't. Instead the owner sets up
each board's **email alerts** to the dedicated Gmail; the IMAP reader (stage 6) parses them.

## Email-alert sources (all delivered to the dedicated Gmail)

| Source | Alert set up | Parser (`sources/email_alerts.py`) | Offer data |
|---|---|---|---|
| LinkedIn | ✅ 3 alerts — see `ARCHITECTURE.md` | ✅ `linkedin` (job alerts and "job expiring / recommended" e-mails) | **Header only**: title, company, place. Offer pages exist but robots.txt forbids any automated access ("strictly prohibited") — never fetched |
| pracuj.pl | ✅ saved searches, daily e-mail ~05:10 | ✅ `pracuj` ("Oferty na które czekasz") | **Header only**: title, company, place, salary when shown ("netto (+ VAT) / godz." → B2B hourly; "brutto" → employment). Pages: Cloudflare 403 |
| bulldogjob.pl | ✅ | ✅ `bulldogjob` ("New match") | **Full**: tracked links (`email.bulldogjob.com/CL0/…`) are decoded and the offer page's JSON-LD is fetched; the header is used only if that fails |
| theprotocol.it | ✅ | ✅ `theprotocol` ("Nowe oferty dla obserwowanego wyszukiwania", incl. the "Inne oferty wybrane dla Ciebie" block) | **Header only**: title, company, place; salary only as the top of the range ("maks. 180 zł / godz." → `rate_max`), contract type unknown. Pages: 403 |
| pl.indeed.com | ✅ | ✅ `indeed` (Job Alert with `rc/clk?jk=<id>` links; the "alert activated" e-mail lists sample offers behind opaque tracking links and is skipped) | **Header only**: title, company, place, salary when shown (Indeed shows its own estimate when the employer gives none, so it can be a guess). Offer URL rebuilt as `pl.indeed.com/viewjob?jk=<id>` |
| inhire.io | ✅ | ⏳ only the welcome e-mail so far | — |
| useme.com | ✅ observed categories (first digest 2026-12-07) | ✅ `useme` ("Nowe zlecenia w Twoich kategoriach", parsed from the plain-text part, which has direct links) | **Header only**: gig title and link; the client is not named. Delivered as contract "zlecenie" |

Account rules for every board: registered with the dedicated Gmail, CV not uploaded,
profile hidden from employers, marketing consents off. Parsers are written from real
alert e-mails; the pending one (inhire) is added when its first alert arrives.

Header-only offers are delivered with the label "📧 Tylko nagłówek z alertu" and are not
rejected for workload / contract / work mode (decision 47). When the same job is also on
a board with a description, deduplication links them.

## Open items

- Terms of service for justjoin.it and nofluffjobs.com could not be fetched automatically
  (JS-rendered / connection closed); read them manually before going to production.
- ~~Owner: confirm that pracuj.pl sends email.~~ Confirmed 2026-12-01 (daily alert e-mails).
