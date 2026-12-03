# Security

This is a single-user agent that runs only on its owner's machine and never applies for
jobs on anyone's behalf.

- Secrets (Telegram token, Anthropic key, Gmail app password) live only in a local `.env`
  in the production folder, never in the repository or in GitHub secrets. The candidate
  profile and the database are local too (git-ignored). A test (`tests/test_repo_safety.py`)
  fails the build if a tracked file looks like a token, a key, a real e-mail address, a
  `.env`, a profile or a database.
- Gmail is opened read-only over IMAP; nothing is ever sent from it.
- The deploy workflow runs on a self-hosted runner only for pushes to `main` of the owner's
  repository. It must never get a `pull_request`-like trigger; a test enforces this.
- Workflows from outside contributors need the owner's approval, the default Actions token is
  read-only and `main` requires a pull request (see `scripts/harden_repo.py`).

Found a vulnerability? Open a private security advisory on the repository.
