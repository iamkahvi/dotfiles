---
description: Check Buildkite CI failures for the current branch or PR
argument-hint: "[pr-url-or-number]"
---
Check CI status and diagnose any failed Buildkite jobs for ${@:-the current branch PR}.
- Use `bk_builds_for_pr`, `bk_failed_jobs`, and `bk_job_failure` (or `dt pr checks` in `shop/world`).
- Lead with the root cause of each failure and the file or test involved.
- Do not edit code until I ask.
