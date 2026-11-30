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
| theprotocol.it | IT | allowed | ❌ 403 (anti-bot) | — | — | Email alerts |
| pracuj.pl | general (big IT section) | offers allowed | ❌ 403 (anti-bot) | — | — | Email alerts — ✅ set up |
| bulldogjob.pl | IT | mostly allowed (`/feeds` disallowed) | ❌ 403 (anti-bot) | — | — | Email alerts — ✅ set up |
| useme.com | freelance | `/pl/jobs/` allowed, crawl-delay 10 | ❌ 403 (anti-bot) | — | — | **Skipped** — no offer alerts available to the owner |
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

### Blocked boards (theprotocol, pracuj, bulldogjob, useme, indeed)
Plain HTTP gets 403 from anti-bot protection. Bypassing it (headless browser stealth,
proxies) is fragile and against the sites' intent, so we don't. Instead the owner sets up
each board's **email alerts** to the dedicated Gmail; the IMAP reader (stage 6) parses them.

## Email-alert sources (all delivered to the dedicated Gmail)

| Source | Status | Configuration |
|---|---|---|
| LinkedIn | ✅ | 3 alerts — see `ARCHITECTURE.md` |
| pracuj.pl | ✅ | Saved search with notifications on; email channel and first email to confirm |
| bulldogjob.pl | ✅ | Alert set up |
| theprotocol.it | ✅ | Alert set up |
| pl.indeed.com | ✅ | Alert set up |
| inhire.io | ✅ | Email notifications on; profile hidden from companies, current employer blocked if possible |
| useme.com | ❌ skipped | No offer alerts |

Account rules for every board: registered with the dedicated Gmail, CV not uploaded,
profile hidden from employers, marketing consents off. The email parser per board will
be built from real alert emails once they arrive (stage 6).

## Open items

- Terms of service for justjoin.it and nofluffjobs.com could not be fetched automatically
  (JS-rendered / connection closed); read them manually before going to production.
- Owner: confirm that pracuj.pl sends email.
