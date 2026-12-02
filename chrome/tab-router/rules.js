export const GROUP_COLORS = [
  "grey",
  "blue",
  "red",
  "yellow",
  "green",
  "pink",
  "purple",
  "cyan",
  "orange",
];

export const DEFAULT_SETTINGS = {
  enabled: true,
  overrideOpenerGroup: false,
  focusTargetWindow: true,
  expandTargetGroup: true,
  deduplicate: false,
};

const INTERNAL_PREFIXES = [
  "chrome://",
  "chrome-extension://",
  "devtools://",
  "edge://",
  "about:",
  "view-source:",
];

export function isNewTabUrl(url) {
  if (!url) return true;
  return (
    url === "about:blank" ||
    url.startsWith("chrome://newtab") ||
    url.startsWith("chrome://new-tab-page")
  );
}

export function isInternalUrl(url) {
  if (!url) return true;
  return INTERNAL_PREFIXES.some((prefix) => url.startsWith(prefix));
}

export function normalizeUrlForDedup(url) {
  if (!url || isInternalUrl(url)) return "";
  return url.split("#")[0];
}

export function validateRules(raw) {
  const errors = [];
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return { ok: false, errors: ["Top-level value must be a JSON object."] };
  }
  if (!Array.isArray(raw.windows) || raw.windows.length === 0) {
    return { ok: false, errors: ['"windows" must be a non-empty array.'] };
  }

  const seenTitles = new Set();
  const windows = [];
  const groups = [];

  raw.windows.forEach((rw, wi) => {
    if (!rw || typeof rw !== "object" || Array.isArray(rw)) {
      errors.push(`windows[${wi}] must be an object.`);
      return;
    }
    const name = typeof rw.name === "string" && rw.name.trim() ? rw.name.trim() : `window-${wi + 1}`;
    const createWindow = rw.createWindow !== false;

    const winRegexes = [];
    if (rw.match !== undefined) {
      if (!Array.isArray(rw.match)) {
        errors.push(`windows[${wi}].match must be an array of regex strings.`);
      } else {
        rw.match.forEach((pattern, pi) => {
          if (typeof pattern !== "string") {
            errors.push(`windows[${wi}].match[${pi}] must be a string.`);
            return;
          }
          try {
            winRegexes.push(new RegExp(pattern, "i"));
          } catch (err) {
            errors.push(`windows[${wi}].match[${pi}] invalid regex "${pattern}": ${err.message}`);
          }
        });
      }
    }

    const rawGroups = rw.groups ?? [];
    if (!Array.isArray(rawGroups)) {
      errors.push(`windows[${wi}].groups must be an array.`);
      return;
    }

    const compiledGroups = [];
    rawGroups.forEach((rg, gi) => {
      if (!rg || typeof rg !== "object" || Array.isArray(rg)) {
        errors.push(`windows[${wi}].groups[${gi}] must be an object.`);
        return;
      }
      if (typeof rg.title !== "string" || !rg.title.trim()) {
        errors.push(`windows[${wi}].groups[${gi}].title must be a non-empty string.`);
        return;
      }
      const title = rg.title.trim();
      const titleKey = title.toLowerCase();
      if (seenTitles.has(titleKey)) {
        errors.push(`Duplicate group title "${title}".`);
        return;
      }
      seenTitles.add(titleKey);

      const color = rg.color || "grey";
      if (!GROUP_COLORS.includes(color)) {
        errors.push(`windows[${wi}].groups[${gi}].color "${color}" is invalid. Use: ${GROUP_COLORS.join(", ")}.`);
        return;
      }

      const rawMatch = rg.match ?? [];
      if (!Array.isArray(rawMatch)) {
        errors.push(`windows[${wi}].groups[${gi}].match must be an array of regex strings.`);
        return;
      }
      const res = [];
      rawMatch.forEach((pattern, pi) => {
        if (typeof pattern !== "string") {
          errors.push(`windows[${wi}].groups[${gi}].match[${pi}] must be a string.`);
          return;
        }
        try {
          res.push(new RegExp(pattern, "i"));
        } catch (err) {
          errors.push(`windows[${wi}].groups[${gi}].match[${pi}] invalid regex "${pattern}": ${err.message}`);
        }
      });

      const entry = {
        kind: "group",
        wi,
        windowName: name,
        createWindow,
        title,
        titleKey,
        color,
        res,
      };
      compiledGroups.push(entry);
      groups.push(entry);
    });

    windows.push({
      wi,
      name,
      createWindow,
      res: winRegexes,
      groups: compiledGroups,
    });
  });

  if (errors.length > 0) {
    return { ok: false, errors };
  }

  return {
    ok: true,
    compiled: {
      windows,
      groups,
      groupByTitle: new Map(groups.map((g) => [g.titleKey, g])),
    },
  };
}

export function matchTab(compiled, url, title = "") {
  return matchTabAll(compiled, url, title).winner;
}

export function matchTabAll(compiled, url, title = "") {
  if (!compiled || !url || isInternalUrl(url)) {
    return { winner: null, matches: [] };
  }
  const target = `${url}\n${title || ""}`;
  const matches = [];

  for (const g of compiled.groups) {
    if (g.res.some((re) => re.test(target))) {
      matches.push({
        kind: "group",
        wi: g.wi,
        windowName: g.windowName,
        createWindow: g.createWindow,
        title: g.title,
        titleKey: g.titleKey,
        color: g.color,
        key: `${g.wi}:group:${g.titleKey}`,
      });
    }
  }

  for (const w of compiled.windows) {
    if (w.res.some((re) => re.test(target))) {
      matches.push({
        kind: "window",
        wi: w.wi,
        windowName: w.name,
        createWindow: w.createWindow,
        key: `${w.wi}:window:${w.name}`,
      });
    }
  }

  return { winner: matches[0] || null, matches };
}

export function wildcardToRegex(input) {
  const trimmed = String(input || "").trim();
  if (!trimmed) return "";
  const hasScheme = /^https?:\/\//i.test(trimmed);
  const escaped = trimmed.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
  return hasScheme ? `^${escaped}` : `^https?://${escaped}`;
}

export function formatPatternDisplay(regexStr) {
  const raw = String(regexStr || "");
  if (raw === "^https?://" || raw === "^https?://.*") {
    return { kind: "url", label: "all web links" };
  }
  const m = raw.match(/^\^(https\?:\/\/|https:\/\/|http:\/\/)(.+?)(\$)?$/);
  if (m) {
    const scheme = m[1] === "https?://" ? "" : m[1];
    const body = m[2];
    const hasEnd = Boolean(m[3]);
    // Only simplify when body consists of escaped literals and optional ".*" wildcards.
    const withoutWildcards = body.replace(/\.\*/g, "");
    const withoutEscapes = withoutWildcards.replace(/\\[.+?^${}()|[\]\\/-]/g, "");
    if (!/[.+?^${}()|[\]\\]/.test(withoutEscapes)) {
      let readable = body.replace(/\.\*/g, "*").replace(/\\([.+?^${}()|[\]\\/-])/g, "$1");
      if (!hasEnd && !readable.endsWith("*")) {
        readable += "*";
      }
      return { kind: "url", label: `${scheme}${readable}` };
    }
  }
  return { kind: "re", label: raw };
}

/**
 * Map each configured rule window index (wi) to an existing normal Chrome window ID.
 * Reuses the chrome-live heuristic plus explicit session-remembered window IDs.
 */
export function mapWindows(compiled, chromeWindows, chromeGroups, knownWindowIds = {}, currentWindowId = null) {
  const normalWins = chromeWindows.filter((w) => !w.incognito && w.type === "normal");
  const winById = new Map(normalWins.map((w) => [w.id, w]));
  const groupById = new Map(chromeGroups.map((g) => [g.id, g]));

  // Score each (wi, chromeWindow) pair.
  const pairs = [];
  for (const rw of compiled.windows) {
    for (const w of normalWins) {
      const unpinned = (w.tabs || []).filter((t) => !t.pinned);
      let managedGroupTabs = 0;
      let hasManagedGroup = false;
      let matchingTabs = 0;

      for (const g of chromeGroups) {
        if (g.windowId === w.id) {
          const ruleGroup = compiled.groupByTitle.get((g.title || "").toLowerCase());
          if (ruleGroup && ruleGroup.wi === rw.wi) {
            hasManagedGroup = true;
          }
        }
      }

      for (const t of unpinned) {
        const curGroup = t.groupId !== -1 ? groupById.get(t.groupId) : null;
        if (curGroup) {
          const rg = compiled.groupByTitle.get((curGroup.title || "").toLowerCase());
          if (rg && rg.wi === rw.wi) {
            managedGroupTabs += 1;
            matchingTabs += 1;
          }
        } else {
          const m = matchTab(compiled, t.url || t.pendingUrl || "", t.title || "");
          if (m && m.wi === rw.wi) {
            matchingTabs += 1;
          }
        }
      }

      const ratio = unpinned.length > 0 ? matchingTabs / unpinned.length : 0;
      if (hasManagedGroup || (matchingTabs > 0 && ratio >= 0.5)) {
        pairs.push({
          wi: rw.wi,
          windowId: w.id,
          score: (hasManagedGroup ? 10000 : 0) + managedGroupTabs * 10 + matchingTabs,
          isCurrent: w.id === currentWindowId ? 1 : 0,
        });
      }
    }
  }

  pairs.sort((a, b) => b.score - a.score || b.isCurrent - a.isCurrent);

  const winOf = new Map(); // wi -> windowId
  const taken = new Set();

  for (const p of pairs) {
    if (!winOf.has(p.wi) && !taken.has(p.windowId)) {
      winOf.set(p.wi, p.windowId);
      taken.add(p.windowId);
    }
  }

  // Next, honor remembered window IDs from this browser session if still open and unclaimed.
  for (const rw of compiled.windows) {
    if (winOf.has(rw.wi)) continue;
    const savedId = knownWindowIds[rw.name];
    if (savedId != null && winById.has(savedId) && !taken.has(savedId)) {
      winOf.set(rw.wi, savedId);
      taken.add(savedId);
    }
  }

  // Fallback for the first window if nothing matched yet:
  // If only one rule window is configured, or if only one normal window exists, bind wi=0 to it.
  if (!winOf.has(0) && normalWins.length > 0) {
    if (compiled.windows.length === 1 || normalWins.length === 1) {
      const preferred =
        currentWindowId != null && winById.has(currentWindowId) && !taken.has(currentWindowId)
          ? currentWindowId
          : normalWins.find((w) => !taken.has(w.id))?.id;
      if (preferred != null) {
        winOf.set(0, preferred);
        taken.add(preferred);
      }
    }
  }

  return winOf;
}
