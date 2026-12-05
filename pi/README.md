# pi

Three local pi packages. Each has `extensions/` and `skills/`.

| Folder | Profile | Content |
|---|---|---|
| `common/` | all | Extensions and skills for every machine. |
| `personal/` | personal | Tailnet proxy items (gemini-thought-signatures, web-search, sync-models, browser-mcp) and pi-worktree-subagent. |
| `work/` | work | Shopify items (textarea-decode, tldr). |

`settings.personal.json` and `settings.work.json` list `common` and the profile folder in `packages`.
`setups/install.sh` links `settings.$DOTFILES_PROFILE.json` to `~/.pi/agent/settings.json`.
To add an item, put it in a folder. Do not edit the settings files.

The package step in `setups/install.sh` installs the personal extension dependencies.
To install the browser tools separately, run:

```sh
sh ~/dotfiles/pi/personal/extensions/browser-tools/install.sh
```

To install Rex `/btw` separately, run:

```sh
sh ~/dotfiles/pi/personal/extensions/rex-btw/install.sh
```

The install script applies a patch for Rex versions that require a session ID for API calls.
Run `/reload` in Pi. Use `/btw` from a Rex terminal in a saved Pi session.

pi writes through the symlink. `/model`, a thinking-level change, and a pi update change the linked file.
Commit the change, or discard it with `git checkout`.

`models.json` is for personal machines. The work Mac keeps a local `~/.pi/agent/models.json`.
