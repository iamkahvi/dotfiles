---
description: Rebase the current branch on the default branch
argument-hint: "[base-branch]"
---
Rebase the current branch on ${1:-the default branch}.
- Check `git status` first and stop if there are uncommitted changes that would block the rebase.
- Use `dt` in `shop/world` and `git fetch` plus `git rebase` in other repositories.
- Resolve any merge conflicts carefully and preserve the intent of this branch.
- Do not push unless I ask.
${@:2}
