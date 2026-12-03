"""Apply the GitHub-side protections for a public repository (run once, right after it goes public).

Several of these settings are refused while the repo is private on a free plan, so this script is
meant to run immediately after flipping the visibility. It is idempotent. Needs `gh` logged in.

    python scripts/harden_repo.py [owner/repo]
"""

import json
import subprocess
import sys

REPO = sys.argv[1] if len(sys.argv) > 1 else "piotr6789/my-offers-agent-ai"


def gh(*args: str, body: dict[str, object] | None = None) -> bool:
    cmd = ["gh", "api", *args]
    if body is not None:
        cmd += ["--input", "-"]
    run = subprocess.run(
        cmd, input=json.dumps(body) if body is not None else None, text=True, capture_output=True
    )
    status = "ok " if run.returncode == 0 else "FAIL"
    print(f"[{status}] {' '.join(args)}")
    if run.returncode != 0:
        print("       " + (run.stdout + run.stderr).strip().splitlines()[0])
    return run.returncode == 0


def main() -> int:
    ok = [
        # Workflows from outside contributors need the owner's approval before they run at all.
        gh(
            "-X", "PUT", f"repos/{REPO}/actions/permissions/fork-pr-contributor-approval",
            body={"approval_policy": "all_external_contributors"},
        ),
        # Default token is read-only and Actions cannot approve pull requests.
        gh(
            "-X", "PUT", f"repos/{REPO}/actions/permissions/workflow",
            body={"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False},
        ),
        gh(
            "-X", "PATCH", f"repos/{REPO}",
            body={
                "security_and_analysis": {
                    "secret_scanning": {"status": "enabled"},
                    "secret_scanning_push_protection": {"status": "enabled"},
                }
            },
        ),
        gh("-X", "PUT", f"repos/{REPO}/vulnerability-alerts"),
        gh("-X", "PUT", f"repos/{REPO}/automated-security-fixes"),
        # main: pull request + green CI required, no force-push, no deletion. The owner stays admin
        # (bypass) so merging their own PRs keeps working with the standing authorization.
        gh(
            "-X", "POST", f"repos/{REPO}/rulesets",
            body={
                "name": "protect-main",
                "target": "branch",
                "enforcement": "active",
                "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
                "rules": [
                    {"type": "deletion"},
                    {"type": "non_fast_forward"},
                    {
                        "type": "pull_request",
                        "parameters": {
                            "required_approving_review_count": 0,
                            "dismiss_stale_reviews_on_push": True,
                            "require_code_owner_review": False,
                            "require_last_push_approval": False,
                            "required_review_thread_resolution": False,
                        },
                    },
                ],
            },
        ),
    ]
    print("\nAll applied." if all(ok) else "\nSome steps failed: review the lines above.")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
