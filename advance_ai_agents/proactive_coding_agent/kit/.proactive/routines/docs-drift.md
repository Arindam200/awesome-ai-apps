---
name: docs-drift
trigger:
  event: push.main
can: [read, open-pr]
---
A push just landed on main. Look at what it changed and check whether the README and files in docs/ still match. Focus on things users rely on: CLI flags, environment variables, config keys, commands and public function names.

- If the docs are out of date, update only the docs and open one PR with the `proactive-agent` label. If an open docs PR from this routine already exists, update that PR instead of opening a new one.
- If the docs still match, do nothing.

Never change code, only documentation.
