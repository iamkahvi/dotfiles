#!/bin/sh
set -eu

cd -P "$(dirname "$0")"
npm ci --omit=dev --legacy-peer-deps --ignore-scripts

# Apply the patch outside the dotfiles Git worktree.
GIT_CEILING_DIRECTORIES="$PWD" git -C node_modules/pi-browser-tools apply ../../media-defaults.patch
node_modules/.bin/playwright install chromium
