---
name: flaky-tests
trigger:
  event: workflow_run.failed
can: [read, run-tests, comment-issue, create-issue]
---
A CI run just failed. Find the tests that failed and rerun only those tests 3 times.

- If a test passes on at least one rerun, it's flaky. Look for an open issue titled "Flaky test: <test name>".
  - If it exists, add a comment with this failure's log and the rerun results.
  - If it doesn't, create it with the `proactive-agent` label, the failing log and the rerun results.
- If a test fails on every rerun, it's a real failure, not a flaky one. Do nothing.

Never change code or tests.
