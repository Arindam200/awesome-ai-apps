---
name: morning-brief
trigger:
  schedule: "0 9 * * 1-5"
can: [read, comment-issue, create-issue]
---
Summarize what changed in this repository in the last 24 hours:
- PRs merged
- PRs waiting for review, and for how long
- failed CI runs on the default branch
- new issues

End with one line on what to look at first.

Post it as a comment on the open issue titled "Daily brief". If that issue doesn't exist, create it once with the `proactive-agent` label.

If nothing changed in the last 24 hours, do nothing.
