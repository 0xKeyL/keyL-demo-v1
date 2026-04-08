from __future__ import annotations

import argparse
import json
import urllib.request
from typing import Any

from linear_codex_demo.linear_client import IssueRef, LinearApiError, LinearClient


def http_json(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read().decode("utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manually dispatch a bug issue from Linear to the local Codex demo service."
    )
    parser.add_argument("--team", default="KEY", help="Linear team key to create the demo issue in.")
    parser.add_argument("--server", default="http://127.0.0.1:8080", help="Base URL of the local demo server.")
    parser.add_argument("--push", action="store_true", help="Push the generated branch to origin.")
    parser.add_argument(
        "--title",
        default="Fix division helper bug in buggy_math demo",
        help="Issue title to create in Linear or attach to an existing issue dispatch.",
    )
    parser.add_argument(
        "--description",
        default=(
            "The divide helper in demo_target/buggy_math.py multiplies instead of dividing. "
            "Please repair it, run regression tests, and prepare a PR."
        ),
        help="Issue description. Keep it aligned with the demo bug so Codex can auto-fix it.",
    )
    parser.add_argument(
        "--linear-labels",
        default="bug",
        help="Comma-separated Linear labels used when creating a real issue. Labels must exist in the team.",
    )
    parser.add_argument(
        "--dispatch-labels",
        default="bug,demo,safe-to-auto-fix",
        help="Comma-separated labels forwarded to the Codex webhook payload.",
    )
    parser.add_argument(
        "--priority",
        type=int,
        default=2,
        help="Linear priority to use when creating a new issue.",
    )
    parser.add_argument(
        "--existing-issue-uuid",
        help="If provided, dispatch this existing Linear issue instead of creating a new one.",
    )
    parser.add_argument(
        "--existing-issue-identifier",
        help="Human-readable issue identifier for an existing issue, e.g. KEY-8.",
    )
    parser.add_argument(
        "--existing-issue-url",
        help="Issue URL for an existing issue so the result object includes the clickable link.",
    )
    return parser


def parse_labels(raw_labels: str) -> list[str]:
    return [label.strip() for label in raw_labels.split(",") if label.strip()]


def create_or_use_issue(args: argparse.Namespace, client: LinearClient) -> IssueRef:
    linear_labels = parse_labels(args.linear_labels)
    if args.existing_issue_uuid:
        if not args.existing_issue_identifier:
            raise LinearApiError("Using --existing-issue-uuid also requires --existing-issue-identifier.")
        return IssueRef(
            id=args.existing_issue_uuid,
            identifier=args.existing_issue_identifier,
            title=args.title,
            url=args.existing_issue_url,
            team_id="",
            team_key=args.team,
            state_id=None,
            state_name=None,
        )

    return client.create_issue(
        team_value=args.team,
        title=args.title,
        description=args.description,
        labels=linear_labels,
        priority=args.priority,
    )


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    client = LinearClient()
    issue = create_or_use_issue(args, client)

    webhook_payload = {
        "event": "issue.assigned",
        "repository": "0xKeyL/keyL-demo-v1",
        "issue": {
            "id": issue.identifier,
            "uuid": issue.id,
            "identifier": issue.identifier,
            "url": issue.url,
            "title": args.title,
            "description": args.description,
            "labels": parse_labels(args.dispatch_labels),
        },
    }
    created_run = http_json(f"{args.server}/webhooks/linear", webhook_payload)
    executed_run = http_json(f"{args.server}/runs/{created_run['run_id']}/execute", {"push": args.push})

    result = {
        "issue_identifier": issue.identifier,
        "issue_uuid": issue.id,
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
