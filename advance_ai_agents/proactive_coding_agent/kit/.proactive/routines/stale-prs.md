---
name: stale-prs
title: Stale PRs
description: Every Monday, finds PRs with no activity for 7+ days and comments on each with what it's waiting on and the next step.
trigger:
  schedule: "0 8 * * 1"       # Mondays 08:00 UTC; must also be in the workflow's cron list
can: [read, comment-pr]
settings:
  idle_days: 7
---
Find open pull requests (not drafts) with no activity (commits, comments, reviews) in the last {{idle_days}} days. Ignore PRs from branches starting with `{{branch_prefix}}`.

For each one, work out what it's waiting on: the author, a reviewer, a failing check, or a merge conflict. Then comment one short line with the next step and who should take it, mentioning them with @.

- Don't comment if this routine already commented on that PR and nothing has happened since.
- Never close, merge, approve or label PRs.

If no PR has been idle for {{idle_days}}+ days, do nothing and report `quiet`.
