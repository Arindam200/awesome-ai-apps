---
name: morning-brief
title: Morning brief
description: Posts a summary of what changed since the last brief (merged PRs, PRs waiting for review, failed CI, new issues) as a comment on the "Daily brief" issue.
trigger:
  schedule: "0 9 * * 1-5"     # weekdays 09:00 UTC; must also be in the workflow's cron list
can: [read, comment-issue, create-issue]
settings:
  lookback_hours: 24          # used only for the first run; after that it covers everything since the last brief
---
Summarize what happened in this repository since {{since}}:

- PRs merged
- PRs opened or still waiting for review, and how long they've waited
- failed CI runs on `{{default_branch}}`
- new issues

End with one line: what to look at first, and why.

Post it as a comment on the open issue titled "Daily brief". If that issue doesn't exist, create it once (title "Daily brief", label `{{label}}`, body: "The proactive agent posts a summary here every weekday.") and then comment on it.

If nothing happened since {{since}}, don't post anything and report `quiet`.
