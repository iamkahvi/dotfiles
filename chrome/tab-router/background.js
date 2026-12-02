import {
  DEFAULT_SETTINGS,
  isInternalUrl,
  isNewTabUrl,
  mapWindows,
  matchTab,
  normalizeUrlForDedup,
  validateRules,
} from "./rules.js";

const STORAGE_KEYS = {
  RULES_TEXT: "rulesText",
  SETTINGS: "settings",
};

const SESSION_KEYS = {
  PENDING: "pendingTabs",
  KNOWN_WINDOWS: "knownWindowIds",
  LOG: "recentLog",
};

const MAX_LOG = 15;
const STALE_PENDING_MS = 10 * 60 * 1000;

let compiledCache = null;
let settingsCache = null;
let queue = Promise.resolve();

function enqueue(fn) {
  queue = queue.then(fn, fn);
  return queue;
}

async function fetchBundledJson(filename) {
  try {
    const res = await fetch(chrome.runtime.getURL(filename));
    if (!res.ok) return null;
    return await res.text();
  } catch {
    return null;
  }
}

async function ensureRulesLoaded() {
  if (compiledCache) return compiledCache;
  const stored = await chrome.storage.local.get(STORAGE_KEYS.RULES_TEXT);
  let text = stored[STORAGE_KEYS.RULES_TEXT];
  if (!text) {
    text = (await fetchBundledJson("local-rules.json")) || (await fetchBundledJson("default-rules.json"));
    if (text) {
      await chrome.storage.local.set({ [STORAGE_KEYS.RULES_TEXT]: text });
    }
  }
  if (!text) return null;
  try {
    const parsed = JSON.parse(text);
    const res = validateRules(parsed);
    if (res.ok) {
      compiledCache = res.compiled;
      return compiledCache;
    }
  } catch {
    // Invalid stored rules; user will see error in Options.
  }
  return null;
}

async function getSettings() {
  if (settingsCache) return settingsCache;
  const stored = await chrome.storage.local.get(STORAGE_KEYS.SETTINGS);
  settingsCache = { ...DEFAULT_SETTINGS, ...(stored[STORAGE_KEYS.SETTINGS] || {}) };
  return settingsCache;
}

async function updateBadge() {
  const settings = await getSettings();
  if (settings.enabled) {
    await chrome.action.setBadgeText({ text: "" });
  } else {
    await chrome.action.setBadgeText({ text: "OFF" });
    await chrome.action.setBadgeBackgroundColor({ color: "#6b7280" });
  }
}

async function getSessionMap(key) {
  const data = await chrome.storage.session.get(key);
  return data[key] || {};
}

async function setSessionMap(key, value) {
  await chrome.storage.session.set({ [key]: value });
}

async function appendLog(entry) {
  const data = await chrome.storage.session.get(SESSION_KEYS.LOG);
  const log = Array.isArray(data[SESSION_KEYS.LOG]) ? data[SESSION_KEYS.LOG] : [];
  log.unshift({ ...entry, time: Date.now() });
  if (log.length > MAX_LOG) log.length = MAX_LOG;
  await chrome.storage.session.set({ [SESSION_KEYS.LOG]: log });
}

function prunePending(pending) {
  const cutoff = Date.now() - STALE_PENDING_MS;
  for (const [id, info] of Object.entries(pending)) {
    if (!info || info.createdAt < cutoff) {
      delete pending[id];
    }
  }
  return pending;
}

async function markPending(tabId, patch = {}) {
  const pending = prunePending(await getSessionMap(SESSION_KEYS.PENDING));
  const key = String(tabId);
  pending[key] = {
    createdAt: Date.now(),
    routedKey: null,
    ...pending[key],
    ...patch,
  };
  await setSessionMap(SESSION_KEYS.PENDING, pending);
  return pending[key];
}

async function getPending(tabId) {
  const pending = await getSessionMap(SESSION_KEYS.PENDING);
  return pending[String(tabId)] || null;
}

async function clearPending(tabId) {
  const pending = await getSessionMap(SESSION_KEYS.PENDING);
  const key = String(tabId);
  if (key in pending) {
    delete pending[key];
    await setSessionMap(SESSION_KEYS.PENDING, pending);
  }
}

async function placeTabInTarget(tab, match, compiled, settings, knownWindows, chromeWindows, chromeGroups) {
  const winOf = mapWindows(compiled, chromeWindows, chromeGroups, knownWindows, tab.windowId);
  let targetWindowId = winOf.get(match.wi) ?? null;
  let existingGroup = null;

  if (match.kind === "group") {
    existingGroup = chromeGroups
      .filter((g) => (g.title || "").toLowerCase() === match.titleKey)
      .sort((a, b) => Number(b.windowId === targetWindowId) - Number(a.windowId === targetWindowId))[0] || null;
    if (existingGroup) {
      targetWindowId = existingGroup.windowId;
    }
  }

  const wasActive = tab.active;
  let movedWindow = false;

  if (targetWindowId == null) {
    if (match.createWindow) {
      const created = await chrome.windows.create({
        tabId: tab.id,
        focused: Boolean(wasActive && settings.focusTargetWindow),
      });
      targetWindowId = created.id;
      movedWindow = true;
    } else {
      targetWindowId = tab.windowId;
    }
  }

  knownWindows[match.windowName] = targetWindowId;
  await setSessionMap(SESSION_KEYS.KNOWN_WINDOWS, knownWindows);

  if (match.kind === "group") {
    if (tab.windowId !== targetWindowId) {
      await chrome.tabs.move(tab.id, { windowId: targetWindowId, index: -1 });
      movedWindow = true;
    }

    if (existingGroup) {
      if (tab.groupId !== existingGroup.id) {
        await chrome.tabs.group({ groupId: existingGroup.id, tabIds: [tab.id] });
      }
      if (wasActive && settings.expandTargetGroup && existingGroup.collapsed) {
        await chrome.tabGroups.update(existingGroup.id, { collapsed: false });
      }
    } else {
      const gid = await chrome.tabs.group({
        createProperties: { windowId: targetWindowId },
        tabIds: [tab.id],
      });
      await chrome.tabGroups.update(gid, { title: match.title, color: match.color });
    }
  } else if (match.kind === "window") {
    if (tab.windowId !== targetWindowId) {
      await chrome.tabs.move(tab.id, { windowId: targetWindowId, index: -1 });
      movedWindow = true;
    }
    if (tab.groupId !== chrome.tabGroups.TAB_GROUP_ID_NONE) {
      await chrome.tabs.ungroup([tab.id]).catch(() => {});
    }
  }

  if (wasActive && movedWindow) {
    await chrome.tabs.update(tab.id, { active: true });
    if (settings.focusTargetWindow) {
      await chrome.windows.update(targetWindowId, { focused: true });
    }
  }

  return targetWindowId;
}

async function routeTab(tabId, { isComplete = false } = {}) {
  const settings = await getSettings();
  if (!settings.enabled) return;

  const compiled = await ensureRulesLoaded();
  if (!compiled) return;

  const pending = await getPending(tabId);
  if (!pending) return;

  let tab;
  try {
    tab = await chrome.tabs.get(tabId);
  } catch {
    await clearPending(tabId);
    return;
  }

  if (tab.pinned || tab.incognito) {
    await clearPending(tabId);
    return;
  }

  let win;
  try {
    win = await chrome.windows.get(tab.windowId);
  } catch {
    await clearPending(tabId);
    return;
  }
  if (win.type !== "normal") {
    await clearPending(tabId);
    return;
  }

  const url = tab.url || tab.pendingUrl || "";
  if (isNewTabUrl(url)) {
    // Keep pending until the user navigates away from the new tab page.
    return;
  }
  if (isInternalUrl(url)) {
    await clearPending(tabId);
    return;
  }

  const alreadyGrouped = tab.groupId !== chrome.tabGroups.TAB_GROUP_ID_NONE;
  if (alreadyGrouped && !pending.routedKey && !settings.overrideOpenerGroup) {
    await clearPending(tabId);
    return;
  }

  const match = matchTab(compiled, url, tab.title || "");
  if (!match) {
    if (isComplete) {
      await clearPending(tabId);
    }
    return;
  }

  if (pending.routedKey === match.key) {
    if (isComplete) {
      await clearPending(tabId);
    }
    return;
  }

  // Optional deduplication: focus an existing tab with the same URL (minus hash).
  if (settings.deduplicate && !pending.routedKey) {
    const norm = normalizeUrlForDedup(url);
    if (norm) {
      const allTabs = await chrome.tabs.query({});
      const dup = allTabs.find(
        (other) =>
          other.id !== tab.id &&
          !other.incognito &&
          normalizeUrlForDedup(other.url || other.pendingUrl || "") === norm,
      );
      if (dup) {
        await chrome.tabs.update(dup.id, { active: true });
        await chrome.windows.update(dup.windowId, { focused: true });
        await chrome.tabs.remove(tab.id).catch(() => {});
        await clearPending(tabId);
        await appendLog({
          action: "dedup",
          url,
          target: `Existing tab #${dup.id}`,
        });
        return;
      }
    }
  }

  const [chromeWindows, chromeGroups, knownWindows] = await Promise.all([
    chrome.windows.getAll({ populate: true, windowTypes: ["normal"] }),
    chrome.tabGroups.query({}),
    getSessionMap(SESSION_KEYS.KNOWN_WINDOWS),
  ]);

  try {
    await placeTabInTarget(tab, match, compiled, settings, knownWindows, chromeWindows, chromeGroups);
    await markPending(tabId, { routedKey: match.key });
    await appendLog({
      action: match.kind,
      url,
      target: match.kind === "group" ? `${match.windowName} / ${match.title}` : match.windowName,
    });
  } catch {
    // Tab or window closed mid-route.
  }

  if (isComplete) {
    await clearPending(tabId);
  }
}

async function tidyOpenTabs() {
  const compiled = await ensureRulesLoaded();
  if (!compiled) return { ok: false, error: "Rules are missing or invalid." };

  const settings = await getSettings();
  const [chromeWindows, chromeGroups, knownWindows] = await Promise.all([
    chrome.windows.getAll({ populate: true, windowTypes: ["normal"] }),
    chrome.tabGroups.query({}),
    getSessionMap(SESSION_KEYS.KNOWN_WINDOWS),
  ]);

  let moved = 0;
  for (const w of chromeWindows) {
    if (w.incognito) continue;
    for (const tab of w.tabs || []) {
      if (tab.pinned) continue;
      if (tab.groupId !== chrome.tabGroups.TAB_GROUP_ID_NONE) continue;
      const url = tab.url || tab.pendingUrl || "";
      const match = matchTab(compiled, url, tab.title || "");
      if (!match) continue;
      try {
        const freshTab = await chrome.tabs.get(tab.id);
        const [winsNow, groupsNow] = await Promise.all([
          chrome.windows.getAll({ populate: true, windowTypes: ["normal"] }),
          chrome.tabGroups.query({}),
        ]);
        await placeTabInTarget(
          freshTab,
          match,
          compiled,
          { ...settings, focusTargetWindow: false, expandTargetGroup: false },
          knownWindows,
          winsNow,
          groupsNow,
        );
        moved += 1;
      } catch {
        // Ignore closed tabs.
      }
    }
  }
  return { ok: true, moved };
}

chrome.runtime.onInstalled.addListener(() => {
  enqueue(async () => {
    await ensureRulesLoaded();
    await updateBadge();
  });
});

chrome.runtime.onStartup.addListener(() => {
  enqueue(async () => {
    await ensureRulesLoaded();
    await updateBadge();
  });
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (STORAGE_KEYS.RULES_TEXT in changes) {
    compiledCache = null;
    enqueue(() => ensureRulesLoaded());
  }
  if (STORAGE_KEYS.SETTINGS in changes) {
    settingsCache = null;
    enqueue(() => updateBadge());
  }
});

chrome.tabs.onCreated.addListener((tab) => {
  if (tab.id == null || tab.incognito || tab.pinned) return;
  enqueue(async () => {
    await markPending(tab.id);
    const url = tab.url || tab.pendingUrl || "";
    if (url && !isNewTabUrl(url) && !isInternalUrl(url)) {
      await routeTab(tab.id, { isComplete: tab.status === "complete" });
    }
  });
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tab.incognito || tab.pinned) return;
  const relevant = Boolean(changeInfo.url || changeInfo.title || changeInfo.status === "complete");
  if (!relevant) return;
  enqueue(async () => {
    const pending = await getPending(tabId);
    if (!pending) return;
    await routeTab(tabId, { isComplete: changeInfo.status === "complete" });
  });
});

chrome.tabs.onRemoved.addListener((tabId) => {
  enqueue(() => clearPending(tabId));
});

chrome.windows.onRemoved.addListener((windowId) => {
  enqueue(async () => {
    const known = await getSessionMap(SESSION_KEYS.KNOWN_WINDOWS);
    let changed = false;
    for (const [name, id] of Object.entries(known)) {
      if (id === windowId) {
        delete known[name];
        changed = true;
      }
    }
    if (changed) {
      await setSessionMap(SESSION_KEYS.KNOWN_WINDOWS, known);
    }
  });
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "tidy") {
    enqueue(() => tidyOpenTabs()).then(sendResponse);
    return true;
  }
  if (msg?.type === "status") {
    enqueue(async () => {
      const [settings, logData, compiled] = await Promise.all([
        getSettings(),
        chrome.storage.session.get(SESSION_KEYS.LOG),
        ensureRulesLoaded(),
      ]);
      return {
        settings,
        log: logData[SESSION_KEYS.LOG] || [],
        ruleCount: compiled ? compiled.groups.length : 0,
        windowCount: compiled ? compiled.windows.length : 0,
      };
    }).then(sendResponse);
    return true;
  }
  return false;
});
