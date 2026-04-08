from __future__ import annotations

import argparse
import json
import urllib.request
from typing import Any

from linear_codex_demo.linear_client import LinearClient


def http_json(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the live Linear -> Codex demo against a local server.")
    parser.add_argument("--team", default="KEY", help="Linear team key to create the demo issue in.")
    parser.add_argument("--server", default="http://127.0.0.1:8080", help="Base URL of the local demo server.")
    parser.add_argument("--push", action="store_true", help="Push the generated branch to origin.")
    args = parser.parse_args()

    client = LinearClient()
    issue = client.create_issue(
        team_value=args.team,
        title="Fix division helper bug in buggy_math demo",
        description=(
            "The divide helper in demo_target/buggy_math.py multiplies instead of dividing. "
            "Please repair it, run regression tests, and prepare a PR."
        ),
        labels=["bug"],
        priority=2,
    )

    webhook_payload = {
        "event": "issue.assigned",
        "repository": "0xKeyL/keyL-demo-v1",
        "issue": {
            "id": issue.identifier,
            "uuid": issue.id,
            "identifier": issue.identifier,
            "url": issue.url,
            "title": issue.title,
            "description": (
                "The divide helper in demo_target/buggy_math.py multiplies instead of dividing. "
                "Please repair it, run regression tests, and prepare a PR."
            ),
            "labels": ["bug", "demo", "safe-to-auto-fix"],
        },
    }
    created_run = http_json(f"{args.server}/webhooks/linear", webhook_payload)
    executed_run = http_json(f"{args.server}/runs/{created_run['run_id']}/execute", {"push": args.push})

    result = {
        "issue_identifier": issue.identifier,
        "issue_url": issue.url,
        "run_id": created_run["run_id"],
        "status": executed_run["status"],
        "branch_name": executed_run["branch_name"],
        "commit_sha": executed_run["commit_sha"],
        "compare_url": executed_run["compare_url"],
        "tests_passed": executed_run["tests_passed"],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
