from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

import certifi


LINEAR_API_URL = "https://api.linear.app/graphql"


class LinearApiError(Exception):
    """Raised when a request to Linear fails."""


@dataclass(frozen=True)
class TeamInfo:
    id: str
    name: str
    key: str


@dataclass(frozen=True)
class IssueRef:
    id: str
    identifier: str
    title: str
    url: str | None
    team_id: str
    team_key: str
    state_id: str | None
    state_name: str | None


class LinearClient:
    def __init__(self, api_token: str | None = None):
        token = (api_token or os.getenv("LINEAR_API_TOKEN", "")).strip()
        if not token:
            raise LinearApiError("Missing LINEAR_API_TOKEN.")
        self.api_token = token
        self.ssl_context = ssl.create_default_context(cafile=certifi.where())

    def execute(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
        request = urllib.request.Request(
            LINEAR_API_URL,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": self.api_token,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, context=self.ssl_context) as response:
                raw_body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise LinearApiError(f"Linear API returned HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise LinearApiError(f"Failed to reach Linear API: {exc.reason}") from exc

        try:
            parsed = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise LinearApiError(f"Linear API returned non-JSON response: {raw_body}") from exc

        if parsed.get("errors"):
            messages = []
            for error in parsed["errors"]:
                if isinstance(error, dict):
                    messages.append(str(error.get("message", error)))
                else:
                    messages.append(str(error))
            raise LinearApiError("; ".join(messages))

        if "data" not in parsed or parsed["data"] is None:
            raise LinearApiError(f"Linear API response did not contain data: {parsed}")

        return parsed["data"]

    def find_team(self, team_value: str) -> TeamInfo:
        data = self.execute(
            """
            query Teams {
              teams(first: 250) {
                nodes {
                  id
                  name
                  key
                }
              }
            }
            """
        )
        requested = team_value.casefold()
        for node in data["teams"]["nodes"]:
            team = TeamInfo(id=node["id"], name=node["name"], key=node["key"])
            if requested in {team.id.casefold(), team.name.casefold(), team.key.casefold()}:
                return team
        raise LinearApiError(f"Team '{team_value}' was not found.")

    def fetch_team_labels(self, team_id: str) -> dict[str, str]:
        data = self.execute(
            """
            query TeamLabels($teamId: String!) {
              team(id: $teamId) {
                labels(first: 250) {
                  nodes {
                    id
                    name
                  }
                }
              }
            }
            """,
            {"teamId": team_id},
        )
        labels = data.get("team", {}).get("labels", {}).get("nodes", [])
        return {
            label["name"].casefold(): label["id"]
            for label in labels
            if isinstance(label.get("name"), str) and isinstance(label.get("id"), str)
        }

    def resolve_label_ids(self, team_id: str, label_names: list[str]) -> list[str]:
        available_labels = self.fetch_team_labels(team_id)
        label_ids: list[str] = []
        missing: list[str] = []
        for label_name in label_names:
            label_id = available_labels.get(label_name.casefold())
            if label_id:
                label_ids.append(label_id)
            else:
                missing.append(label_name)
        if missing:
            available = ", ".join(sorted(available_labels)) or "(none)"
            raise LinearApiError(
                f"Missing labels: {', '.join(missing)}. Available labels for team are: {available}"
            )
        return label_ids

    def create_issue(
        self,
        team_value: str,
        title: str,
        description: str,
        labels: list[str],
        priority: int = 2,
    ) -> IssueRef:
        team = self.find_team(team_value)
        label_ids = self.resolve_label_ids(team.id, labels)
        data = self.execute(
            """
            mutation IssueCreate($input: IssueCreateInput!) {
              issueCreate(input: $input) {
                success
                issue {
                  id
                  identifier
                  title
                  url
                  team {
                    id
                    key
                  }
                  state {
                    id
                    name
                  }
                }
              }
            }
            """,
            {
                "input": {
                    "teamId": team.id,
                    "title": title,
                    "description": description,
                    "priority": priority,
                    "labelIds": label_ids,
                }
            },
        )
        issue = data["issueCreate"]["issue"]
        return IssueRef(
            id=issue["id"],
            identifier=issue["identifier"],
            title=issue["title"],
            url=issue.get("url"),
            team_id=issue["team"]["id"],
            team_key=issue["team"]["key"],
            state_id=(issue.get("state") or {}).get("id"),
            state_name=(issue.get("state") or {}).get("name"),
        )

    def get_issue(self, issue_id: str) -> IssueRef:
        data = self.execute(
            """
            query Issue($issueId: String!) {
              issue(id: $issueId) {
                id
                identifier
                title
                url
                team {
                  id
                  key
                }
                state {
                  id
                  name
                }
              }
            }
            """,
            {"issueId": issue_id},
        )
        issue = data["issue"]
        if not issue:
            raise LinearApiError(f"Issue '{issue_id}' was not found.")
        return IssueRef(
            id=issue["id"],
            identifier=issue["identifier"],
            title=issue["title"],
            url=issue.get("url"),
            team_id=issue["team"]["id"],
            team_key=issue["team"]["key"],
            state_id=(issue.get("state") or {}).get("id"),
            state_name=(issue.get("state") or {}).get("name"),
        )

    def find_team_state_id(self, team_id: str, preferred_names: list[str]) -> str | None:
        data = self.execute(
            """
            query TeamStates($teamId: String!) {
              team(id: $teamId) {
                states(first: 50) {
                  nodes {
                    id
                    name
                    type
                  }
                }
              }
            }
            """,
            {"teamId": team_id},
        )
        states = data.get("team", {}).get("states", {}).get("nodes", [])
        preferred = [name.casefold() for name in preferred_names]
        for wanted in preferred:
            for state in states:
                if str(state.get("name", "")).casefold() == wanted:
                    return state["id"]
        return None

    def update_issue_state(self, issue_id: str, state_id: str) -> None:
        self.execute(
            """
            mutation IssueUpdate($issueId: String!, $input: IssueUpdateInput!) {
              issueUpdate(id: $issueId, input: $input) {
                success
              }
            }
            """,
            {"issueId": issue_id, "input": {"stateId": state_id}},
        )

    def create_comment(self, issue_id: str, body: str) -> None:
        self.execute(
            """
            mutation CommentCreate($input: CommentCreateInput!) {
              commentCreate(input: $input) {
                success
              }
            }
            """,
            {"input": {"issueId": issue_id, "body": body}},
        )
