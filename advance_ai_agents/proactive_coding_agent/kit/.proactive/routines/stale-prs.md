---
name: stale-prs
trigger:
  schedule: "0 8 * * 1"
can: [read, comment-pr]
---
Find open pull requests with no activity in the last 7 days. For each one, work out what it is waiting on (the author, a reviewer, a failing check, a merge conflict) and comment one short line with the next step.

- Don't comment on a PR if this routine already commented and nothing has changed since.
- Never close, merge or approve anything.

If no PR has been idle for 7+ days, do nothing.
