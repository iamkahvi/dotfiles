# Obsidian

Templater files and agent instructions for Obsidian vaults. No setup script installs them. Copy them into a vault by hand.

## vault

`vault/` is a template for the agent instructions of a vault. The source is the kpdx work vault.

1. Copy `vault/AGENTS.md` and `vault/reference/vault_structure.yml` to the vault root.
2. Replace `<collection>` with the qmd collection name of the vault.
3. Fill in or delete each `<!-- -->` comment.
4. Add the folders, scripts, and gotchas that only this vault has.

## new_structure

`templates/new_structure.md` makes a folder structure from a type in `templates/structures/<type>/`. It shows a menu of types, asks for the inputs, and copies the files.

### Install in a vault

1. Install the Templater plugin (2.26 or later).
2. Copy `templates/new_structure.md` and `templates/structures/` into the Templater templates folder of the vault. Keep `structures/` next to `new_structure.md`.
3. In Settings > Templater > Template hotkeys, add `new_structure.md`. Turn on "Create" and turn off "Insert".
4. Run "Templater: Create <folder>/new_structure.md" from the command palette.

### Add a type

Make a folder in `structures/` with a `_structure.md` file. The frontmatter has these fields:

- `label`, `description`: text for the menu.
- `target`: folder for the new files, relative to the vault root.
- `open`: file to open after creation, relative to `target`. Default: the first `.md` file.
- `prompt_<key>`: one input. The value is the prompt label. All inputs are required. They run in frontmatter order. If there is no `prompt_` field, the runner asks for `name`.

Example:

```yaml
label: Project
target: projects/{{slug}}
prompt_name: Project folder name
prompt_owner: Owner
```

Put the files to copy next to `_structure.md`. The runner does not copy names that start with `_`.

### Placeholders

These work in file names and in file content:

- `{{key}}`: the value for each prompt, as typed.
- `{{key_slug}}`: the value in lowercase with underscores.
- `{{slug}}`: the same as `{{name_slug}}`.
- `{{date}}`: today, as `YYYY-MM-DD`.

### Behavior

- If a target file or an empty target folder exists, the runner stops and changes nothing.
- With the "Create" command, the Untitled note from Templater becomes the main file. If the type has no files, the runner deletes the Untitled note.
- Templater syntax in structure files is not run. The runner copies it as plain text.

## Handy Voice Memos

This plugin imports new Apple Voice Memos into `reference/transcripts`. It uses Handy's local Parakeet TDT 0.6B v3 model. It skips memo IDs already in that folder.

### Install in a vault

1. On an Apple silicon Mac, install Handy with `--transcribe-file` support and the Parakeet TDT 0.6B v3 (Q8_0) model.
2. Install `python3` and `ffmpeg` with Homebrew.
3. Copy `plugins/handy-voice-memos/` into the vault's `.obsidian/plugins/` folder.
4. In the vault copy of the plugin, create `data.json` with an import date and a time zone offset:

   ```json
   { "importSince": "2026-01-01T00:00:00+00:00" }
   ```

5. Give Obsidian access to Voice Memos in macOS System Settings. Full Disk Access grants Obsidian access beyond Voice Memos.
6. Reopen Obsidian. Enable **Handy Voice Memos** in **Community plugins**.
7. Run **Handy Voice Memos: Import new Voice Memos** from the command palette.

To update the plugin, copy only `manifest.json`, `main.js`, and `bridge.py`. Keep `data.json` in the vault. Keep the import date fixed so the plugin can find memos that sync late.
