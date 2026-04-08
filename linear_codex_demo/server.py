from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from linear_codex_demo.linear_client import LinearApiError, LinearClient


REPO_ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = REPO_ROOT / ".demo_state"
STATE_PATH = STATE_DIR / "runs.json"
HOST = "127.0.0.1"
PORT = 8080
DEFAULT_BASE_BRANCH = "main"
DEMO_ISSUE_PATTERN = re.compile(r"division helper|buggy_math|divide", re.IGNORECASE)


@dataclass
class RunRecord:
    run_id: str
    issue_id: str
    issue_title: str
    issue_description: str
    labels: list[str]
    status: str
    repository: str
    issue_uuid: str | None = None
    issue_url: str | None = None
    branch_name: str | None = None
    commit_sha: str | None = None
    compare_url: str | None = None
    pr_url: str | None = None
    tests_passed: bool = False
    activity: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_state_dir() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not STATE_PATH.exists():
        STATE_PATH.write_text("{}", encoding="utf-8")


def load_state() -> dict[str, RunRecord]:
    ensure_state_dir()
    raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {run_id: RunRecord(**record) for run_id, record in raw.items()}


def save_state(runs: dict[str, RunRecord]) -> None:
    ensure_state_dir()
    payload = {run_id: asdict(record) for run_id, record in runs.items()}
    STATE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def next_run_id(existing_runs: dict[str, RunRecord]) -> str:
    return f"run-{len(existing_runs) + 1:03d}"


def load_request_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length) if length else b"{}"
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def send_json(handler: BaseHTTPRequestHandler, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def parse_issue_payload(payload: dict[str, Any]) -> tuple[str, str | None, str | None, str, str, list[str], str]:
    issue = payload.get("issue", {})
    repository = payload.get("repository", "0xKeyL/keyL-demo-v1")
    issue_uuid = issue.get("uuid")
    raw_id = str(issue.get("id", "KEY-UNKNOWN"))
    identifier = str(issue.get("identifier") or raw_id)
    if issue_uuid is None and "-" in raw_id and raw_id.count("-") == 4:
        issue_uuid = raw_id
    return (
        identifier,
        str(issue_uuid) if issue_uuid else None,
        issue.get("url"),
        str(issue.get("title", "Untitled issue")),
        str(issue.get("description", "")),
        [str(label) for label in issue.get("labels", [])],
        str(repository),
    )


def record_activity(run: RunRecord, message: str) -> None:
    run.activity.append(message)
    run.updated_at = now_iso()


def maybe_get_linear_client() -> LinearClient | None:
    token = os.getenv("LINEAR_API_TOKEN", "").strip()
    if not token:
        return None
    return LinearClient(token)


def write_linear_comment(run: RunRecord, body: str) -> None:
    if not run.issue_uuid:
        return
    client = maybe_get_linear_client()
    if not client:
        return
    try:
        client.create_comment(run.issue_uuid, body)
        record_activity(run, "Synced a comment back to Linear.")
    except LinearApiError as exc:
        record_activity(run, f"Linear comment sync failed: {exc}")


def update_linear_state(run: RunRecord, preferred_names: list[str]) -> None:
    if not run.issue_uuid:
        return
    client = maybe_get_linear_client()
    if not client:
        return
    try:
        issue = client.get_issue(run.issue_uuid)
        state_id = client.find_team_state_id(issue.team_id, preferred_names)
        if state_id:
            client.update_issue_state(issue.id, state_id)
            record_activity(run, f"Updated Linear issue state to one of: {', '.join(preferred_names)}.")
    except LinearApiError as exc:
        record_activity(run, f"Linear state sync failed: {exc}")


def repo_remote_url() -> str:
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def github_compare_url(remote_url: str, base_branch: str, branch_name: str) -> str:
    cleaned = remote_url.removesuffix(".git")
    if cleaned.startswith("git@github.com:"):
        cleaned = cleaned.replace("git@github.com:", "https://github.com/")
    return f"{cleaned}/compare/{base_branch}...{branch_name}?expand=1"


def git_current_branch() -> str:
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
    )
    branch = result.stdout.strip()
    return branch or DEFAULT_BASE_BRANCH


def create_branch(branch_name: str, base_branch: str) -> None:
    subprocess.run(["git", "-C", str(REPO_ROOT), "checkout", "-B", branch_name, base_branch], check=True)


def reset_to_branch(branch_name: str) -> None:
    subprocess.run(["git", "-C", str(REPO_ROOT), "checkout", branch_name], check=True)


def apply_demo_fix() -> bool:
    target = REPO_ROOT / "demo_target" / "buggy_math.py"
    before = target.read_text(encoding="utf-8")
    buggy = "    return left * right\n"
    fixed = "    return left / right\n"
    if fixed in before:
        return False
    if buggy not in before:
        raise RuntimeError("Expected buggy division implementation was not found.")
    target.write_text(before.replace(buggy, fixed, 1), encoding="utf-8")
    return True


def run_tests() -> None:
    subprocess.run(
        ["python3", "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(REPO_ROOT),
        check=True,
    )


def commit_fix(run: RunRecord) -> str:
    subprocess.run(["git", "-C", str(REPO_ROOT), "add", "demo_target/buggy_math.py"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(REPO_ROOT),
            "commit",
            "-m",
            f"fix: auto-resolve {run.issue_id} division helper bug",
        ],
        check=True,
    )
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def push_branch(branch_name: str) -> None:
    subprocess.run(["git", "-C", str(REPO_ROOT), "push", "-u", "origin", branch_name], check=True)


def execute_run(run: RunRecord, push: bool) -> RunRecord:
    if not DEMO_ISSUE_PATTERN.search(f"{run.issue_title}\n{run.issue_description}"):
        raise RuntimeError("This demo only auto-fixes issues targeting the division helper sample bug.")

    base_branch = git_current_branch() or DEFAULT_BASE_BRANCH
    branch_name = f"codex/{run.issue_id.lower().replace('-', '-')}-demo-fix"
    run.status = "executing"
    run.branch_name = branch_name
    record_activity(run, f"Created execution plan for branch {branch_name}.")
    update_linear_state(run, ["In Progress"])
    write_linear_comment(
        run,
        "\n".join(
            [
                "Codex accepted this issue and started the automated fix run.",
                f"- Planned branch: `{branch_name}`",
                f"- Repository: `{run.repository}`",
            ]
        ),
    )

    create_branch(branch_name, base_branch)
    record_activity(run, "Checked out working branch.")

    changed = apply_demo_fix()
    if changed:
        record_activity(run, "Patched demo_target/buggy_math.py.")
    else:
        record_activity(run, "Demo fix was already present; continuing with existing file state.")

    run_tests()
    run.tests_passed = True
    record_activity(run, "Regression tests passed.")

    run.commit_sha = commit_fix(run)
    record_activity(run, f"Created commit {run.commit_sha}.")

    remote = repo_remote_url()
    if push:
        push_branch(branch_name)
        run.status = "pushed"
        record_activity(run, "Pushed branch to origin.")
    else:
        run.status = "ready_for_push"
        record_activity(run, "Branch is ready locally; push skipped.")

    run.compare_url = github_compare_url(remote, base_branch, branch_name)
    record_activity(run, f"Prepared compare URL {run.compare_url}.")
    review_state = ["In Review"] if push else ["In Progress"]
    update_linear_state(run, review_state)
    write_linear_comment(
        run,
        "\n".join(
            [
                "Codex completed the automated bug-fix run.",
                f"- Branch: `{branch_name}`",
                f"- Commit: `{run.commit_sha}`",
                f"- Tests passed: `{str(run.tests_passed).lower()}`",
                f"- Compare URL: {run.compare_url}",
            ]
        ),
    )

    reset_to_branch(base_branch)
    record_activity(run, f"Returned workspace to {base_branch}.")
    return run


class DemoHandler(BaseHTTPRequestHandler):
    server_version = "LinearCodexDemo/0.1"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        runs = load_state()

        if parsed.path == "/health":
            send_json(self, {"status": "ok", "runs": len(runs)})
            return

        if parsed.path == "/runs":
            send_json(self, {"runs": [asdict(run) for run in runs.values()]})
            return

        if parsed.path.startswith("/runs/"):
            run_id = parsed.path.split("/")[-1]
            run = runs.get(run_id)
            if not run:
                send_json(self, {"error": f"Run '{run_id}' not found."}, status=HTTPStatus.NOT_FOUND)
                return
            send_json(self, asdict(run))
            return

        send_json(self, {"error": "Not found."}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        runs = load_state()

        try:
            payload = load_request_body(self)
        except json.JSONDecodeError as exc:
            send_json(self, {"error": f"Invalid JSON: {exc}"}, status=HTTPStatus.BAD_REQUEST)
            return

        if parsed.path == "/webhooks/linear":
            issue_id, issue_uuid, issue_url, title, description, labels, repository = parse_issue_payload(payload)
            run_id = next_run_id(runs)
            run = RunRecord(
                run_id=run_id,
                issue_id=issue_id,
                issue_title=title,
                issue_description=description,
                labels=labels,
                status="triaged",
                repository=repository,
                issue_uuid=issue_uuid,
                issue_url=str(issue_url) if issue_url else None,
            )
            record_activity(run, "Accepted Linear issue webhook.")
            record_activity(run, "Run is ready for execution.")
            runs[run_id] = run
            save_state(runs)
            send_json(self, asdict(run), status=HTTPStatus.CREATED)
            return

        if parsed.path.startswith("/runs/") and parsed.path.endswith("/execute"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) != 3:
                send_json(self, {"error": "Invalid execute path."}, status=HTTPStatus.NOT_FOUND)
                return
            run_id = parts[1]
            run = runs.get(run_id)
            if not run:
                send_json(self, {"error": f"Run '{run_id}' not found."}, status=HTTPStatus.NOT_FOUND)
                return
            push = bool(payload.get("push", False))
            try:
                updated = execute_run(run, push=push)
            except subprocess.CalledProcessError as exc:
                run.status = "failed"
                record_activity(run, f"Command failed: {' '.join(exc.cmd)}")
                save_state(runs)
                send_json(
                    self,
                    {"error": "Execution failed.", "run": asdict(run)},
                    status=HTTPStatus.INTERNAL_SERVER_ERROR,
                )
                return
            except Exception as exc:  # noqa: BLE001
                run.status = "failed"
                record_activity(run, str(exc))
                save_state(runs)
                send_json(
                    self,
                    {"error": str(exc), "run": asdict(run)},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            runs[run_id] = updated
            save_state(runs)
            send_json(self, asdict(updated))
            return

        send_json(self, {"error": "Not found."}, status=HTTPStatus.NOT_FOUND)


def main() -> None:
    ensure_state_dir()
    server = ThreadingHTTPServer((HOST, PORT), DemoHandler)
    print(f"Linear Codex demo server listening on http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
