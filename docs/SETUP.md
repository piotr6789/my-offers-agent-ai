# Setup

Things the owner prepares. Secrets go only into the local `.env` (copy from
`.env.example`), never into chat or git.

## Local tools (Windows 11)

```powershell
winget install Python.Python.3.12
winget install Git.Git
winget install Microsoft.VisualStudioCode
winget install Docker.DockerDesktop   # needs virtualization + WSL2, reboots once
```

## Telegram bot

1. In Telegram open `@BotFather` (verified), send `/newbot`, choose a display name and a
   username ending in `bot`.
2. Put the token in `.env` as `TELEGRAM_BOT_TOKEN`.
3. Open the bot, press Start, send any message.
4. Open `https://api.telegram.org/bot<TOKEN>/getUpdates`, read `"chat":{"id":...}` and put
   it in `.env` as `TELEGRAM_CHAT_ID`. The bot will obey only this chat.
5. `/setjoingroups` → disable. If the token leaks: `/revoke`.
6. Consider hiding notification previews on the lock screen.

## Private Gmail

1. New Gmail account with a neutral name (no employer name). Enable 2-step verification.
2. IMAP access with an app password is configured later (stage 6), not needed for MVP.
3. The same mailbox will receive alerts from other job boards.

## LinkedIn job alerts

1. Check the account email (Settings → Sign in & security → Email addresses).
   - Private address: keep it; forward LinkedIn emails to the new Gmail.
   - Employer-related address: add the new Gmail, verify, make it primary; set email
     visibility to "Only you".
2. Keep "Open to work" **off**.
3. Jobs → search a phrase → set filters → enable job alert (daily). Create several alerts.
4. Turn off "Share profile updates" while editing the profile; don't change the headline.

Alert emails arrive daily, so LinkedIn is a slow, complementary source.

## Anthropic API

1. Create an account at platform.claude.com (separate billing from the Claude subscription).
2. Billing: add card, buy 10 USD credits, **auto-reload off**.
3. Limits: monthly spend limit 10 USD.
4. API Keys → Create Key `job-agent` → put in `.env` as `ANTHROPIC_API_KEY`.

## Running 24/7 on the owner's PC (stage 7b)

The PC is a private desktop that stays on. Docker Compose runs two services with
`restart: unless-stopped`: `agent` (poll every 15 min, Docker healthcheck via
`offers-agent health`) and `bot` (Telegram buttons, commands, watchdog).

1. Power: sleep and hibernate set to **Never** on AC (checked 2026-11-30, already so).
   The screen may turn off.
2. Docker Desktop → Settings → General → **Start Docker Desktop when you sign in** —
   containers come back with Docker after a reboot.
3. `%USERPROFILE%\.wslconfig` limits the Docker VM to 3 GB RAM (default was half of
   16 GB); applies after a reboot or `wsl --shutdown`.
4. Start / update: `docker compose up -d --build`. Status: `docker compose ps`,
   `docker compose logs -f agent`, `/status` in the bot.
5. Before running the agent from `.venv` by hand, stop the containers
   (`docker compose stop`) — two bots would fight over Telegram updates.

Limits of a PC: Docker Desktop starts only after the owner signs in, so after an
unattended reboot (e.g. Windows Update) nothing runs until login. Offers published
meanwhile are not lost — the next cycle fetches every unseen URL (justjoin also via its
daily sitemap). After a start or wake-up the bot's watchdog waits one full
`max(3 × interval, 45 min)` before reporting the poller as down.
