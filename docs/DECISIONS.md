# Decision log

Newest at the bottom. Before proposing an alternative to something listed here, read the
reason — re-open a decision only with new information.

| # | Date | Decision | Reason |
|---|---|---|---|
| 1 | 2026-11 | Mostly deterministic pipeline, LLM only for judgement tasks | Cost, speed, predictability, debuggability |
| 2 | 2026-11 | Python | Owner's choice; best scraping ecosystem |
| 3 | 2026-11 | Telegram as the notification channel | Native buttons, silent vs sound messages, free, simple |
| 4 | 2026-11 | LinkedIn via private job-alert emails, no account access | LinkedIn ToS forbids scraping, ban risk; alerts are invisible to recruiters and employer |
| 5 | 2026-11 | No fake LinkedIn account | ToS violation, quick ban, weaker results; alerts on real account are private anyway |
| 6 | 2026-11 | No Facebook | Low-structure, spammy source; not worth it |
| 7 | 2026-11 | Dedicated private Gmail for alerts, read via IMAP + app password (later stage) | Isolation from work email; simplest access for a single-purpose mailbox |
| 8 | 2026-11 | Anthropic API key in Claude Console, 10 USD/month limit, no auto-reload | Subscription does not cover API; Agent SDK subscription credit is fragile for unattended 24/7 use |
| 9 | 2026-11 | Develop on Windows 11, deploy to VPS (~4–5 EUR/month) via Docker Compose | Home PC sleeps/reboots (Windows Update); VPS is always on and isolated from work hardware |
| 10 | 2026-11 | Recall over precision; no sorting by score; 80+ gets sound | Owner wants to judge offers personally and not miss anything |
| 11 | 2026-11 | Reposts flagged, not dropped | Owner's explicit request |
| 12 | 2026-11 | Gmail reply tracking deferred | Low value at low application volume; adds mailbox access |
| 13 | 2026-11-30 | Repo `piotr6789/my-offers-agent-ai` (private), work via PRs merged by Claude, English commits without Co-Authored-By | Owner's workflow preference |
| 14 | 2026-11-30 | Repo-local git identity = GitHub noreply address | Global git config uses the work email; privacy toward the current employer |
| 15 | 2026-11-30 | Foreign offers in scope, labelled 🌍 Zagraniczna, score penalty | Owner wants foreign offers too, but domestic ones are preferred; label + penalty keep them visible without competing equally |
| 16 | 2026-11-30 | LinkedIn: several search/preference alerts for Poland, daily email | Broad recall |
| 17 | 2026-11-30 | Foreign offers only from Polish sources; foreign job boards and the EU LinkedIn alert dropped | Owner's clarification of decision 15 |
| 18 | 2026-11-30 | Work modes in scope decided by the owner (private criteria) | Owner's choice |
| 19 | 2026-11-30 | LinkedIn cannot save a city + hybrid filter; one broad alert, the agent enforces the allowed work modes | LLM classification handles it |
| 20 | 2026-11-30 | Score penalties for foreign and hybrid offers, cumulative, floor 0 | Owner prefers remote, domestic offers; confirms the proposed foreign value |
| 21 | 2026-11-30 | SQLite via stdlib `sqlite3` (no ORM), `httpx` for HTTP, `python-dotenv`, `pytest` | Small dependency surface; schema is simple enough without an ORM |
| 22 | 2026-11-30 | Repo outside OneDrive with `.venv` inside it; Docker Desktop used from stage 1 | OneDrive would sync thousands of venv files and the `.env`; owner wants to work with Docker right away |
| 23 | 2026-11-30 | Direct fetchers only for sites that allow plain HTTP + expose JobPosting JSON-LD (justjoin.it, nofluffjobs.com, solid.jobs); anti-bot-protected boards via email alerts | Respect robots.txt and site intent; JSON-LD is stable structured data; bypassing anti-bot is fragile |
| 24 | 2026-11-30 | First poll of a source is a silent baseline; afterwards only unseen URLs are fetched | Avoids ~15k messages on first run; URL diff is reliable because justjoin's sitemap `lastmod` changes daily for all offers |
| 25 | 2026-11-30 | Until scoring exists: pre-filter = offer mentions one of the owner's stack technologies (title or description); all messages silent | Keeps volume manageable without hiding plausible offers; no score → nothing qualifies for sound |
| 26 | 2026-11-30 | Skip useme.com; bulldogjob.pl and pracuj.pl via email alerts | useme offers no alerts |
| 27 | 2026-11-30 | inhire.io via email notifications (supersedes the inhire part of 26); theprotocol.it and Indeed alerts set up | No direct fetching is possible, but email alerts are; privacy kept by a hidden profile |
| 28 | 2026-11-30 | Bot as a separate long-polling process sharing SQLite (WAL); every status change undoable | Taps must be handled in seconds while polling sleeps 15 min; owner confirms everything and can correct mistakes |
| 29 | 2026-11-30 | Dedup without LLM: company key + word-set title similarity with synonyms and a seniority guard; thresholds 0.9 duplicate / 0.7 possible; repost after 30 days | Character-level similarity confused Java/JavaScript and Mid/Senior; word sets with a seniority guard gave 7/7 correct merges and no false merges on live data |
| 30 | 2026-11-30 | justjoin.it discovery = newest-offers listing every cycle + daily sitemap via conditional GET | Sitemap alone delays offers up to 24 h; the listing page is public and allowed by robots.txt |
| 31 | 2026-11-30 | LLM only extracts facts (structured output); all reject/penalty decisions are code rules from the owner's criteria | Predictable, testable without paid API, easy to change one rule without re-prompting |
| 32 | 2026-11-30 | Default model `claude-haiku-5-5`, effort `low`, configurable via `ANTHROPIC_MODEL`; daily call cap | Owner's 10 USD/month budget: Haiku ~$3–8/month vs ~$50+/month for Opus 5.5 |
| 33 | 2026-11-30 | Stack-keyword pre-filter replaced by a non-dev-title / junior-without-rate / low-B2B-rate pre-filter | Owner accepts "any backend tech" and AI-any-language offers, which keyword matching would drop |
| 34 | 2026-11-30 | Workload rule based on stated hours (details private) | Owner's explicit decision |
| 35 | 2026-11-30 | CV summary kept in gitignored `profile/profile.md` without contact data or employer names | Profile is sent to the API with each offer; it should not live on GitHub |
| 36 | 2026-11-30 | No API key / repeated API failures → offer delivered unscored ("❔ Bez oceny") instead of being held back | Recall first: the owner must never lose an offer because of the model |
| 37 | 2026-11-30 | Hybrid decision model: code rules + model veto (`worth_showing_anyway`, fit ≥ 70) + weekly review of high-fit rejections; mixed dev titles bypass the title pre-filter | Owner's concern that static rules could drop vague but interesting offers; keeps rules predictable while giving nuance a path; same single LLM call, no extra cost |
| 38 | 2026-11-30 | Workload: model extracts hours per week + verbatim evidence from any phrasing; code applies the owner's workload rule | Workload is rarely written literally |
| 39 | 2026-11-30 | Workload threshold corrected (details private); supersedes 34 and 38 | Owner's correction |
| 40 | 2026-11-30 | Health monitoring as stateful Telegram alerts (sent once when a problem starts, "resolved" when it ends) + silent daily report at 09:00 + `/status`; the bot process runs a watchdog on the poller's heartbeat | A broken source or a dead poller would otherwise look like "no new offers"; one alert per incident avoids spam every 15 min; a process cannot report its own death |
| 41 | 2026-11-30 | Blocking API errors (no credits, invalid key, no permission) stop scoring for the cycle without burning retry attempts; offers wait instead of going out unscored. Transient errors keep the 3-attempt rule of 36 | Without credits every offer would arrive unscored and unfiltered (dozens of rejectable messages); waiting + an alert is better and nothing is lost |
| 42 | 2026-11-30 | Agent runs 24/7 on the owner's private PC (Docker Desktop) first; VPS later | The PC is private (not used for the current employer), so no privacy issue; free; move to VPS once stable |
| 43 | 2026-11-30 | Watchdog grace period: after the bot starts or the machine wakes (gap > 5 min between bot loop ticks) the poller gets a full watchdog limit before "agent down" is reported; recovery is still reported at once | On a PC that reboots or sleeps, both processes resume together and the stale heartbeat would otherwise trigger a false alarm |
| 44 | 2026-11-30 | Model veto no longer requires fit ≥ 70: it needs `worth_showing_anyway` plus a concrete reason from the offer text; supersedes the fit condition in 37. The weekly review of high-fit rejections stays (informational only) | Owner: the score must never decide whether an offer passes — only the criteria do |
| 45 | 2026-11-30 | Continuous deployment: push to `main` → self-hosted GitHub Actions runner on the owner's PC runs tests and `docker compose up -d --build`. Production state (.env, DB, profile) moved to a separate folder (`AGENT_HOME`, required by compose); compose project name fixed to `offers-agent` | Owner wants every merged PR live without manual steps; the runner connects out (no open ports) and shows logs in GitHub; separating prod from the dev checkout stops branch work or local runs from touching the live agent and its database. Scheduled git polling was the alternative (no install, but delayed and logs only on disk) |
| 46 | 2026-12-01 | The poll loop waits for the next cycle by checking the wall clock every 30 s instead of one long `time.sleep` | The PC is a laptop that sleeps when the lid closes; the sleep clock stops meanwhile, so after waking the agent kept waiting (9 h without a cycle on 2026-12-01) instead of catching up right away |
| 47 | 2026-12-01 | Offers known only from an alert e-mail header (LinkedIn, pracuj.pl) are delivered with a "📧 Tylko nagłówek" label; B2B / workload / work-mode rules do not reject them, the pre-filter and rate / level / language / technology rules still apply | Owner's choice. Their pages cannot be read (LinkedIn robots.txt forbids automated access; pracuj.pl is behind Cloudflare), so "no hours stated" would reject every one of them; dedup still links them to full copies on other boards |
| 48 | 2026-12-01 | Bulldogjob: discovery from alert e-mails, data from its offer pages (JSON-LD), header only as fallback | A re-check showed offer pages are served (200) and allowed by robots.txt |
| 49 | 2026-12-01 | Alert mailbox read-only (IMAP EXAMINE, BODY.PEEK) over "All Mail", progress tracked by IMAP UID per board | The owner reads alerts by hand too, so read/unread flags cannot be the agent's state; never changing the mailbox keeps it safe |
| 50 | 2026-12-01 | Code guards on the workload rule: "fewer hours possible" counts only with a quoted fragment about hours / FTE / reduced workload — a choice of contract type does not | Live offers slipped through when the model read a contract-type choice as negotiable hours |
| 51 | 2026-12-01 | Daily gems: up to 3 rejected, very well paid offers per day proposed with the 09:00 report (thresholds in `gems.py`); the model classifies the role's main stack, code picks and ranks | Owner's request. A separate, explicitly requested recommendation — regular delivery is still decided only by the criteria (decision 44) |
| 52 | 2026-12-02 | Default `MAX_LLM_CALLS_PER_DAY` raised from 500 to 1000 | Owner's request; with e-mail sources and catch-up cycles after the laptop sleeps, 500 could be hit. At the measured ~$0.00037/offer the worst case is ~$11/month; the monthly budget alert still applies |
| 53 | 2026-12-02 | Companies "not to be turned down": a curated list (proposed by Claude, contents in code) with looser rules; matching on normalized company keys, exact-only for ordinary words | Owner's request |
| 54 | 2026-12-03 | Repository made public under the MIT license; self-hosted runner guarded (deploy only for `main` of the owner's repo, test forbids `pull_request`-like triggers), `scripts/harden_repo.py` applies fork approval / read-only token / secret scanning / `main` ruleset right after the flip; `tests/test_repo_safety.py` blocks secrets, e-mails and local state in tracked files | Owner's request, mirrored from `my-invoices`. History already used only the GitHub noreply identity and never contained `.env` or the profile, so it is published as is |
| 55 | 2026-12-07 | useme.com followed through its "new gigs in your categories" e-mails (supersedes the useme part of 26) | Useme does send such alerts after all; the first one arrived on 2026-12-07 |
| 56 | 2026-12-07 | The "no new offers" alert repeats every 72 h while it lasts, and for e-mail sources names the likely cause (no e-mail / parser finds nothing / only known offers); other alerts stay one per incident | Owner's request. Indeed alerts arrived daily with the same two offers, which looked like a broken parser |
| 57 | 2026-12-07 | `/zapisane` is a paged list with action buttons per offer; "find in chat" is a quoting reply to the offer message | Owner had to scroll far back to mark a saved offer as applied. Telegram offers no links to messages in private chats |
| 58 | 2026-12-07 | Learning from decisions = owner-approved ±10 score corrections per technology, computed in code; no automatic changes, no decision history in the LLM prompt; rule changes stay a discussion | ~100 decisions in the first week: enough to start. A score correction cannot hide an offer (recall first), is predictable and reversible, and costs no extra API calls |
| 59 | 2026-12-09 | Workload-dependent criteria revised (details private): part time rewarded, other workloads accepted under stricter conditions. `Assessment` gained fields for frontend framework and Azure; `reconsider_top_companies` became `reconsider_rejected` (all rule rejections of the last 7 days, no LLM call); nofluffjobs also polls its AI/ML category | Owner's request: the app is a general job search, not one workload only |

## Proposed, awaiting confirmation

- Nothing pending (quiet-hours behaviour confirmed 2026-11-30: silent at night, one
  morning digest with sound for 80+ offers).
