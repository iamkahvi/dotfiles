---
name: raycast-items
description: Lists, creates, updates, deletes, and exports Raycast snippets and quicklinks in the local Raycast database, with optional vault snapshot export. Use when the user asks to add, edit, update, remove, list, or sync Raycast snippets or quicklinks.
---

# Raycast Items

`manage.mjs` edits Raycast snippets and quicklinks through Raycast's native database client and runs an optional post-write snapshot export.

## Quick start

```bash
SCRIPT=~/dotfiles/pi/common/skills/raycast-items/manage.mjs

# Search (read-only; never stops Raycast)
$SCRIPT list snippets --query email
$SCRIPT list quicklinks --query github

# Update or add a snippet (pass --dry-run first to verify)
$SCRIPT upsert-snippet --keyword '!sig' --text-file /tmp/sig.txt --dry-run
$SCRIPT upsert-snippet --keyword '!sig' --text-file /tmp/sig.txt

# Update or add a quicklink
$SCRIPT upsert-quicklink --name 'github' --link 'https://github.com/'

# Delete an item
$SCRIPT delete-snippet --keyword '!old'
$SCRIPT delete-quicklink --name 'old link'

# Export snapshots (requires export config or flags)
$SCRIPT export
```

## Workflow

1. Inspect the current item with `list snippets` or `list quicklinks`.
2. Show the proposed change in chat first. Wait for user confirmation before any live write or vault note edit.
3. Run the command with `--dry-run` first if the change is non-trivial.
4. Run the live command. `manage.mjs` stops Raycast, backs up `*.db*` to `/tmp/raycast-db-backup-<timestamp>`, applies the write, checkpoints WAL, restarts Raycast, and runs the configured export if present.

## Configuration

Resolution order: CLI flags > environment variables > `~/.config/raycast-items/config.json`.

- `--export-script` / `RAYCAST_EXPORT_SCRIPT` / `exportScript`: external export script to run after live writes.
- `--export-dir` / `RAYCAST_EXPORT_DIR` / `exportDir`: directory where `manage.mjs` writes built-in `snippets/` and `quicklinks/` (`YYYY-MM-DD.json` and `current.md`) snapshots.
- `--no-export`: skip export after a live write.
- If neither `exportScript` nor `exportDir` is set, live writes update Raycast only.

## Safety rules

- Never edit `~/Library/Application Support/com.raycast.macos/*.db*` while Raycast runs. `manage.mjs` enforces this.
- Report the backup directory path from the JSON output after each live write.
