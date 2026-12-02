# Tab Router

Manifest V3 Chrome extension that routes new tabs into target tab groups and windows. It uses the `tab-rules.json` format from `chrome-live`.

## Install

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select `~/dotfiles/chrome/tab-router`.

On first load, the extension reads `local-rules.json` (gitignored) if present, or falls back to `default-rules.json`.

## Rules format

Each entry in `windows` has:

- `name`: label for the Chrome window.
- `createWindow`: optional boolean (default `true`). When `true`, Chrome opens a new window if no open window matches.
- `match`: optional array of case-insensitive regexes that route tabs as loose tabs into that window.
- `groups`: array of `{ "title", "color", "match" }`.

Group rules run first (top to bottom across all windows), against `"<url>\n<title>"`. Window `match` arrays run second.

## Sync with `chrome-live`

Copy `~/.config/chrome-live/tab-rules.json` to `~/dotfiles/chrome/tab-router/local-rules.json`, then click **Reload local-rules.json** in the extension options page. You can also import or export JSON directly in Options.
