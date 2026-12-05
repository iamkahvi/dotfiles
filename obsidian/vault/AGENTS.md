
This is Kahvi's personal notes repo. It is an **Obsidian vault**.
<!-- Logseq: if the vault also contains a Logseq graph, add "It also contains a **Logseq graph**. Obey the conventions of both tools." -->

The full folder template is in `reference/vault_structure.yml`. In that file, `[]` marks a repeatable pattern.

## Write rules

Do not write to any file in this vault. There are only two exceptions:

1. The user explicitly tells you to write, change, move, or delete a specific file or folder.
2. You write a new note in `agent/`. Name it `<topic> agent.md` and add a created date to the frontmatter.

This rule includes edits, moves, renames, deletes, and new files. It also includes scripts that write files.

If you think that a file outside `agent/` needs a change, show the change in the chat and ask. Do not make the change.

For `archive/` and `.obsidian/`, a general instruction is not sufficient. The user must name the location or the file.

Do not add files to the root. Only `AGENTS.md`, `README.md`, and `daily_log.md` go there.

Reading is always permitted. `qmd update` and `qmd embed` are permitted, because they write only to `~/.cache/qmd/`.

## Where things go (only when the user tells you to save)

**Daily notes →** `daily_log.md` at the root. It has one entry for each day, newest first.

**This week's to-do list →** `logs/YYYY/weekly/wWW_TODO.md`
- `WW` is the ISO week number, with two digits (`01` to `53`). `YYYY` is the ISO year.
- The file contains only the to-do list. Put other notes from the week in the folders below.

**A note about a project (design, plan, meeting notes, investigation) →** `projects/<project>/`
- Use one folder for each project. Use subfolders for large projects.
- Name files in lowercase with underscores. Do not add a `project_` prefix, because the folder gives the context.
- One-off investigations go in `projects/investigations/<topic>/`.

**A note about an ongoing responsibility with no end date →** `areas/<area>/`
- Examples: <!-- list the areas of this vault -->.

**An idea that is not a project yet →** `ideas/`

**A quick note, or a note that has no clear location →** `inbox/`
- Use a descriptive filename in lowercase with underscores.
- Sort `inbox/` from time to time. It is not long-term storage.

**Stable technical reference (commands, configs, tool docs) →** `reference/`
- Reusable LLM prompts: `reference/prompts/<name>.md`.
- Pi session exports: `reference/pi-sessions/`.

**A note that an agent writes →** `agent/<topic> agent.md`
- You do not need an instruction to write here (see "Write rules").
- Keep the ` agent` suffix in the filename.
- Do not change an existing note in `agent/` unless you wrote it in this session or the user tells you to.

**A screenshot or pasted image →** `assets/`

**A note template →** `templates/`

**A script →** `scripts/<language or purpose>/`

## Search the vault (qmd)

qmd indexes the `.md` files of this vault as the `<collection>` collection. The config is `~/.config/qmd/index.yml`.

Search:
- Exact words (fast): `qmd search "<words>" -c <collection> --files -n 10`
- Meaning (about 5 seconds): `qmd vsearch "<question>" -c <collection> --files -n 10`
- Best results (about 20 seconds): `qmd query "<question>" -c <collection> --files -n 10`
- Read a result: `qmd get "#<docid>"`. Add `-l <N>` to limit the lines.
- For exact strings or for non-`.md` files, use `rg`. qmd does not index them.

Rules for results:
- A qmd path is a slug, not a file path. qmd changes underscores and spaces to hyphens. To find the real file, run `rg --files | rg -i '<words>'`.
- Results under `qmd://<collection>/archive/` are old notes. Use them only for history.
- `qmd query` can print a `GGML_ASSERT` crash when it stops. The results above the crash are correct.

Update the index:
- After you add, move, rename, or delete files, run `qmd update && qmd embed`.
- `qmd update` updates all collections. `qmd embed` adds vectors only for new content.

## Conventions

- **Dates:** ISO-8601 `YYYY-MM-DD` everywhere.
- **Filenames:** lowercase. Use underscores, not spaces or hyphens. Exception: ISO dates use hyphens.
- **Markdown:** plain GFM. Use prose or bullets.
- **Obsidian excludes** `archive/` and `reference/pi-sessions/` (see `.obsidian/app.json`).
- **Links:** Obsidian finds most `[[links]]` by filename. A move keeps the link. A rename breaks the link.

## Gotchas

- Scripts in `scripts/` use paths relative to `__dir__`. If you move a script to a different subfolder, check its path resolution.
- Many notes are old drafts. Check the file mtime, and compare with `daily_log.md` for current information.

## When unsure

Ask. Do not make a new top-level folder. Before you rename a file, search for links to it (`rg -n <filename>`).
