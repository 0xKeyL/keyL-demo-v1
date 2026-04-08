# Linear Codex Demo Service

This repository demonstrates a minimal end-to-end workflow for:

1. Receiving a Linear issue event.
2. Creating a Codex automation run.
3. Applying a targeted bug fix to the repository.
4. Running tests.
5. Creating a git branch and commit.
6. Producing a GitHub compare URL that can be used to open a pull request.

The demo is intentionally small and uses only the Python standard library.

## Repository Layout

- `linear_codex_demo/server.py`: HTTP service for webhook intake and run execution.
- `linear_codex_demo/linear_client.py`: minimal Linear GraphQL client for issue creation, comments, and state updates.
- `linear_codex_demo/live_demo.py`: helper script that creates a real Linear issue and runs the local demo end to end.
- `linear_codex_demo/manual_dispatch_demo.py`: helper script for manually dispatching a bug issue to the local Codex service.
- `demo_target/buggy_math.py`: a tiny module with an intentional bug.
- `tests/test_buggy_math.py`: regression test for the demo bug.
- `sample_payloads/linear_issue_assigned.json`: example Linear issue payload.
- `sample_payloads/manual_bug_issue_template.json`: template payload for manually dispatching an existing Linear issue.

## Demo Workflow

1. Start the service:

   ```bash
   python3 -m linear_codex_demo.server
   ```

2. Create a run from a Linear-style webhook:

   ```bash
   curl -s http://127.0.0.1:8080/webhooks/linear \
     -H 'Content-Type: application/json' \
     -d @sample_payloads/linear_issue_assigned.json
   ```

3. Execute the run:

   ```bash
   curl -s http://127.0.0.1:8080/runs/run-001/execute \
     -X POST \
     -H 'Content-Type: application/json' \
     -d '{"push": false}'
   ```

4. If you want to push the branch after validating the commit:

   ```bash
   curl -s http://127.0.0.1:8080/runs/run-001/execute \
     -X POST \
     -H 'Content-Type: application/json' \
     -d '{"push": true}'
   ```

5. To create a real Linear issue and see comments/state updates in Linear:

   ```bash
   export LINEAR_API_TOKEN='your-token'
   python3 -m linear_codex_demo.live_demo --team KEY --push
   ```

6. To manually submit a bug issue to Codex for repair:

   ```bash
   export LINEAR_API_TOKEN='your-token'
   python3 -m linear_codex_demo.manual_dispatch_demo \
     --team KEY \
     --title "Fix division helper bug in buggy_math demo" \
     --description "The divide helper in demo_target/buggy_math.py multiplies instead of dividing. Please repair it, run regression tests, and prepare a PR." \
     --linear-labels "bug" \
     --dispatch-labels "bug,demo,safe-to-auto-fix" \
     --push
   ```

7. If you already created the issue in Linear UI and want to dispatch that exact issue:

   ```bash
   export LINEAR_API_TOKEN='your-token'
   python3 -m linear_codex_demo.manual_dispatch_demo \
     --team KEY \
     --existing-issue-uuid '<linear-issue-uuid>' \
     --existing-issue-identifier 'KEY-9' \
     --existing-issue-url 'https://linear.app/demo-v1/issue/KEY-9/...' \
     --title "Fix division helper bug in buggy_math demo" \
     --description "The divide helper in demo_target/buggy_math.py multiplies instead of dividing. Please repair it, run regression tests, and prepare a PR." \
     --push
   ```

## Notes

- The demo issue payload targets a known safe bug fix in `demo_target/buggy_math.py`.
- The service only auto-fixes issues whose title or description mentions the division helper demo.
- When `LINEAR_API_TOKEN` is set and the webhook payload includes a Linear issue UUID, the service comments back to the issue and updates its workflow state.
- PR creation is represented by a GitHub compare URL, which can be used to open a pull request from the pushed branch.
