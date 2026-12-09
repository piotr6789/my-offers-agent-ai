"""Guards for a public repository: the self-hosted runner and committed secrets/personal data."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
RISKY_TRIGGERS = ("pull_request", "pull_request_target", "issue_comment", "workflow_run")


def workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


def test_workflows_exist() -> None:
    assert workflow_files()


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_self_hosted_runner_never_runs_untrusted_triggers(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "self-hosted" not in text:
        return
    on_block = text.split("jobs:", 1)[0]
    for trigger in RISKY_TRIGGERS:
        assert not re.search(rf"^\s*{trigger}\s*:", on_block, re.MULTILINE), (
            f"{path.name} uses the self-hosted runner and the {trigger} trigger"
        )


def test_deploy_is_limited_to_main() -> None:
    text = (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8")
    assert "github.ref == 'refs/heads/main'" in text
    assert "github.repository ==" in text


# --- committed content -------------------------------------------------------------------

SECRET_PATTERNS = {
    "Telegram bot token": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    "Anthropic API key": re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "Gmail app password": re.compile(r"\b[a-z]{4} [a-z]{4} [a-z]{4} [a-z]{4}\b(?=\s*$)", re.M),
}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Placeholder or noreply addresses that may appear in the repository.
ALLOWED_EMAIL = re.compile(r"@(example\.(com|org)|users\.noreply\.github\.com|noreply\.anthropic\.com)$")
FORBIDDEN_FILES = re.compile(r"(^|/)(\.env(\.(?!example$).*)?|profile/(profile\.md|criteria\.(json|md))|docs/CRITERIA\.private\.md|.*\.(db|sqlite3?))$")
# This file lists the patterns above, so it is not scanned itself.
SELF = "tests/test_repo_safety.py"


def tracked_files() -> list[str]:
    run = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, text=True, capture_output=True, check=False
    )
    if run.returncode != 0:
        pytest.skip("not a git checkout")
    return [f for f in run.stdout.splitlines() if (ROOT / f).is_file()]


def test_no_local_state_is_tracked() -> None:
    bad = [f for f in tracked_files() if FORBIDDEN_FILES.search(f)]
    assert not bad, f"local state must stay out of git: {bad}"


def test_no_secrets_or_personal_emails_are_tracked() -> None:
    problems: list[str] = []
    for name in tracked_files():
        if name == SELF:
            continue
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                problems.append(f"{name}: looks like a {label}")
        for address in EMAIL.findall(text):
            if not ALLOWED_EMAIL.search(address):
                problems.append(f"{name}: e-mail address {address}")
    assert not problems, "\n".join(problems)
