---
name: flaky-tests
title: Flaky tests
description: When CI fails, reruns the failed tests. If they pass on a rerun, opens or updates one issue per flaky test.
trigger:
  event: workflow_run.failed  # the workflow must list your CI under on.workflow_run.workflows
can: [read, run-tests, comment-issue, create-issue]
settings:
  reruns: 3
---
The CI run {{run_url}} failed on commit `{{head_sha}}`.

1. Read the failed logs with `gh run view {{run_id}} --log-failed` and find the tests that failed. If the failure isn't a test failure (build error, lint, timeout, infrastructure), stop and report `quiet` with the reason.
2. Rerun only those tests, {{reruns}} times each, with `python {{tools}}/run_tests.py <test command>`, using the same test runner CI uses (check the workflow file under `.github/workflows/`). It runs them in an isolated container on the commit CI tested when that commit is checked out (see "What started this run"). If that says not to rerun tests, don't: report why.
3. For each test:
   - **Passes on at least one rerun:** it's flaky. Look for an open issue titled "Flaky test: <test name>".
     - If it exists, comment with this failure (link to the run, the error lines) and the rerun results.
     - If not, create it with the `{{label}}` label: the error lines, a link to the run, the rerun results, and the file and line of the test.
   - **Fails on every rerun:** it's a real failure, not flaky. Don't post anything about it.

Never change code or tests. If you can't run the tests here (missing dependencies or services), don't guess: report `failed` and say what's missing.
