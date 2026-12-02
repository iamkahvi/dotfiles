import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  formatPatternDisplay,
  mapWindows,
  matchTab,
  matchTabAll,
  validateRules,
  wildcardToRegex,
} from "./rules.js";

test("validates group rules and optional window-level match rules", () => {
  const res = validateRules({
    windows: [
      {
        name: "main",
        groups: [
          { title: "Comms", color: "grey", match: ["^https://mail\\.google\\.com"] },
          { title: "PRs", color: "green", match: ["^https://github\\.com/org/repo"] },
        ],
      },
      {
        name: "research",
        match: ["^https://arxiv\\.org"],
        groups: [{ title: "Papers", color: "blue", match: ["^https://scholar\\.google\\.com"] }],
      },
    ],
  });
  assert.equal(res.ok, true);
  assert.equal(res.compiled.windows.length, 2);
  assert.equal(res.compiled.groups.length, 3);

  const gHit = matchTab(res.compiled, "https://scholar.google.com/scholar?q=tab");
  assert.equal(gHit.kind, "group");
  assert.equal(gHit.windowName, "research");
  assert.equal(gHit.title, "Papers");

  const wHit = matchTab(res.compiled, "https://arxiv.org/abs/1234.5678");
  assert.equal(wHit.kind, "window");
  assert.equal(wHit.windowName, "research");
});

test("rejects duplicate group titles, invalid colors, and bad regexes", () => {
  const dup = validateRules({
    windows: [
      {
        name: "main",
        groups: [
          { title: "Comms", color: "grey", match: [] },
          { title: "comms", color: "blue", match: [] },
        ],
      },
    ],
  });
  assert.equal(dup.ok, false);
  assert.match(dup.errors[0], /Duplicate group title/);

  const badColor = validateRules({
    windows: [{ name: "main", groups: [{ title: "A", color: "teal", match: [] }] }],
  });
  assert.equal(badColor.ok, false);

  const badRegex = validateRules({
    windows: [{ name: "main", groups: [{ title: "A", color: "red", match: ["[unclosed"] }] }],
  });
  assert.equal(badRegex.ok, false);
});

test("refines match when title arrives for negative-lookahead rules", () => {
  const res = validateRules({
    windows: [
      {
        name: "main",
        groups: [
          {
            title: "Repo PRs",
            color: "green",
            match: ["^https://github\\.com/org/repo(?![\\s\\S]*snapshots)"],
          },
          {
            title: "Visual tests",
            color: "yellow",
            match: ["snapshots"],
          },
        ],
      },
    ],
  });
  assert.equal(res.ok, true);

  const beforeTitle = matchTab(res.compiled, "https://github.com/org/repo/pull/99", "");
  assert.equal(beforeTitle.title, "Repo PRs");

  const afterTitle = matchTab(
    res.compiled,
    "https://github.com/org/repo/pull/99",
    "Add snapshots check · PR #99",
  );
  assert.equal(afterTitle.title, "Visual tests");
  assert.notEqual(beforeTitle.key, afterTitle.key);
});

test("maps Chrome windows by managed group, remembered ID, and fallback", () => {
  const { compiled } = validateRules({
    windows: [
      { name: "main", groups: [{ title: "Comms", color: "grey", match: ["mail\\.google\\.com"] }] },
      { name: "research", match: ["arxiv\\.org"], groups: [] },
    ],
  });

  const chromeWindows = [
    { id: 10, type: "normal", incognito: false, tabs: [{ id: 1, pinned: false, groupId: 100, url: "https://mail.google.com" }] },
    { id: 20, type: "normal", incognito: false, tabs: [{ id: 2, pinned: false, groupId: -1, url: "https://example.com" }] },
  ];
  const chromeGroups = [{ id: 100, windowId: 10, title: "Comms", color: "grey" }];

  const map1 = mapWindows(compiled, chromeWindows, chromeGroups, {}, 20);
  assert.equal(map1.get(0), 10);
  assert.equal(map1.get(1), undefined); // No window maps to research yet -> creates a new window.

  const map2 = mapWindows(compiled, chromeWindows, chromeGroups, { research: 20 }, 10);
  assert.equal(map2.get(0), 10);
  assert.equal(map2.get(1), 20);
});

test("default-rules.json is valid", () => {
  const raw = JSON.parse(fs.readFileSync(path.join(import.meta.dirname, "default-rules.json"), "utf8"));
  const res = validateRules(raw);
  assert.equal(res.ok, true);
});

test("wildcardToRegex and formatPatternDisplay round-trip simple URL wildcards", () => {
  const rx = wildcardToRegex("github.com/org/repo/pull/*");
  assert.equal(rx, "^https?://github\\.com/org/repo/pull/.*");
  assert.equal(new RegExp(rx, "i").test("https://github.com/org/repo/pull/123"), true);

  const disp = formatPatternDisplay(rx);
  assert.deepEqual(disp, { kind: "url", label: "github.com/org/repo/pull/*" });

  const prefixed = formatPatternDisplay("^https://github\\.com/org/repo/pull/");
  assert.deepEqual(prefixed, { kind: "url", label: "https://github.com/org/repo/pull/*" });

  const catchAll = formatPatternDisplay("^https?://");
  assert.deepEqual(catchAll, { kind: "url", label: "all web links" });

  const complex = formatPatternDisplay("^https://github\\.com/org/repo(?![\\s\\S]*snapshots)");
  assert.equal(complex.kind, "re");
});

test("matchTabAll returns winner and shadowed lower rules", () => {
  const { compiled } = validateRules({
    windows: [
      {
        name: "main",
        groups: [
          { title: "repo prs", color: "green", match: ["^https://github\\.com/org/repo/pull/"] },
          { title: "inbox", color: "grey", match: ["^https?://"] },
        ],
      },
    ],
  });
  const res = matchTabAll(compiled, "https://github.com/org/repo/pull/42");
  assert.equal(res.winner.title, "repo prs");
  assert.equal(res.matches.length, 2);
  assert.equal(res.matches[1].title, "inbox");
});
