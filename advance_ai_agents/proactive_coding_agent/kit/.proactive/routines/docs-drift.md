---
name: docs-drift
title: Docs drift
description: After a push to the default branch, checks if the README and docs still match the code, and opens or updates one PR to fix them if not.
trigger:
  event: push                 # pushes to the default branch (set `branches:` to watch others)
  paths_ignore:               # skip pushes that only touch docs, e.g. merging this routine's own PR
    - "**/*.md"
    - "docs/**"
    - "**/*.mdx"
    - "**/*.rst"
    - ".github/**"            # workflow changes, e.g. adding this kit
    - ".proactive/**"
can: [read, open-pr]
---
A push just landed on `{{branch}}`. Look at what it changed (see "What started this run") and check whether the README and the files in `docs/` still match.

Focus on things users rely on: CLI flags and commands, environment variables, config keys, public function or endpoint names, install steps, and default values. Ignore internal refactors that don't change behavior.

- If the docs are out of date, update only the documentation files that are wrong. Work on the branch `{{branch_prefix}}{{routine}}`:
  - If an open PR from that branch exists (see "Items you already created"): `git fetch origin {{branch_prefix}}{{routine}}`, `git switch {{branch_prefix}}{{routine}}`, add your changes on top, push it with `python {{tools}}/push_branch.py {{branch_prefix}}{{routine}}`, and update the PR description.
  - If not: `git switch -c {{branch_prefix}}{{routine}}` (the current checkout is `{{branch}}`), commit, push it the same way, and open a PR with the `{{label}}` label. In the description, list each doc change and the code change that caused it.
- If the docs still match, change nothing and report `quiet`.

Never change code, only documentation.
