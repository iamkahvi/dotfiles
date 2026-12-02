import {
  DEFAULT_SETTINGS,
  GROUP_COLORS,
  formatPatternDisplay,
  matchTabAll,
  validateRules,
  wildcardToRegex,
} from "./rules.js";

const settingIds = [
  "enabled",
  "overrideOpenerGroup",
  "focusTargetWindow",
  "expandTargetGroup",
  "deduplicate",
];

const statusEl = document.getElementById("status");
const rulesBodyEl = document.getElementById("rulesBody");
const rulesTextEl = document.getElementById("rulesText");
const fileInputEl = document.getElementById("fileInput");

const testPanelEl = document.getElementById("testPanel");
const settingsPanelEl = document.getElementById("settingsPanel");
const jsonPanelEl = document.getElementById("jsonPanel");

const toggleTestBtn = document.getElementById("toggleTest");
const toggleSettingsBtn = document.getElementById("toggleSettings");
const toggleJsonBtn = document.getElementById("toggleJson");

const testUrlEl = document.getElementById("testUrl");
const testTitleEl = document.getElementById("testTitle");
const testBadgeEl = document.getElementById("testBadge");

const addBarEl = document.getElementById("addBar");
const newModeEl = document.getElementById("newMode");
const newPatternEl = document.getElementById("newPattern");
const newGroupEl = document.getElementById("newGroup");
const newColorEl = document.getElementById("newColor");
const newWindowEl = document.getElementById("newWindow");

let rulesData = { windows: [{ name: "main", groups: [] }] };
let compiledRules = null;
let editingGroupKey = null; // titleKey of row with open color/rename controls
let addingPatternKey = null; // titleKey of row with open inline pattern input

for (const color of GROUP_COLORS) {
  const opt = document.createElement("option");
  opt.value = color;
  opt.textContent = color;
  if (color === "green") opt.selected = true;
  newColorEl.appendChild(opt);
}

let statusTimer = null;
function setStatus(text, isError = false) {
  clearTimeout(statusTimer);
  statusEl.textContent = text;
  statusEl.className = `status ${isError ? "err" : "ok"}`;
  if (!isError && text) {
    statusTimer = setTimeout(() => {
      if (statusEl.textContent === text) statusEl.textContent = "";
    }, 2500);
  }
}

function togglePanel(panel, btn) {
  const willOpen = panel.hidden;
  panel.hidden = !willOpen;
  btn.classList.toggle("active", willOpen);
  if (panel === testPanelEl) {
    if (willOpen) testUrlEl.focus();
    renderTable();
  }
  if (panel === jsonPanelEl && willOpen) {
    rulesTextEl.value = JSON.stringify(rulesData, null, 2);
  }
}

function getAllRows() {
  const rows = [];
  let rank = 1;
  rulesData.windows.forEach((win, wi) => {
    (win.groups || []).forEach((grp, gi) => {
      rows.push({
        rank: rank++,
        wi,
        gi,
        win,
        grp,
        titleKey: grp.title.trim().toLowerCase(),
        ruleKey: `${wi}:group:${grp.title.trim().toLowerCase()}`,
      });
    });
  });
  return rows;
}

function getTestEvaluation() {
  if (testPanelEl.hidden || !compiledRules) {
    return { winner: null, matchedKeys: new Set() };
  }
  const url = testUrlEl.value.trim();
  if (!url) {
    testBadgeEl.textContent = "Enter a URL";
    testBadgeEl.className = "badge";
    return { winner: null, matchedKeys: new Set() };
  }
  const { winner, matches } = matchTabAll(compiledRules, url, testTitleEl.value.trim());
  const matchedKeys = new Set(matches.map((m) => m.key));
  if (!winner) {
    testBadgeEl.textContent = "No match (stays loose)";
    testBadgeEl.className = "badge";
  } else if (winner.kind === "group") {
    const extra = matches.length > 1 ? ` (${matches.length - 1} lower shadowed)` : "";
    testBadgeEl.textContent = `${winner.windowName} -> ${winner.title}${extra}`;
    testBadgeEl.className = "badge match";
  } else {
    testBadgeEl.textContent = `Window ${winner.windowName} (loose tab)`;
    testBadgeEl.className = "badge match";
  }
  return { winner, matchedKeys };
}

async function persistRules(message = "Saved.") {
  const check = validateRules(rulesData);
  if (!check.ok) {
    setStatus(check.errors[0], true);
    return false;
  }
  compiledRules = check.compiled;
  const formatted = JSON.stringify(rulesData, null, 2);
  await chrome.storage.local.set({ rulesText: formatted });
  if (!jsonPanelEl.hidden) {
    rulesTextEl.value = formatted;
  }
  setStatus(message);
  render();
  return true;
}

function syncWindowControls() {
  const multi = rulesData.windows.length > 1;
  addBarEl.classList.toggle("with-win", multi);
  newWindowEl.hidden = !multi;
  const prev = newWindowEl.value;
  newWindowEl.textContent = "";
  rulesData.windows.forEach((w, wi) => {
    const opt = document.createElement("option");
    opt.value = String(wi);
    opt.textContent = w.name || `window-${wi + 1}`;
    newWindowEl.appendChild(opt);
  });
  if (prev && Number(prev) < rulesData.windows.length) {
    newWindowEl.value = prev;
  }
}

function moveGroupRow(rowIndex, delta) {
  const rows = getAllRows();
  const nextIndex = rowIndex + delta;
  if (rowIndex < 0 || nextIndex < 0 || nextIndex >= rows.length) return;
  const a = rows[rowIndex];
  const b = rows[nextIndex];
  if (a.wi === b.wi) {
    const groups = a.win.groups;
    [groups[a.gi], groups[b.gi]] = [groups[b.gi], groups[a.gi]];
  } else {
    const [moved] = a.win.groups.splice(a.gi, 1);
    const targetGroups = b.win.groups;
    targetGroups.splice(delta > 0 ? b.gi + 1 : b.gi, 0, moved);
  }
  persistRules("Priority updated.");
}

function moveGroupToWindow(row, targetWi) {
  if (row.wi === targetWi) return;
  const [moved] = row.win.groups.splice(row.gi, 1);
  const targetWin = rulesData.windows[targetWi];
  if (!targetWin.groups) targetWin.groups = [];
  targetWin.groups.push(moved);
  persistRules(`Moved "${moved.title}" to ${targetWin.name}.`);
}

function toStoredPattern(mode, value) {
  const trimmed = value.trim();
  if (!trimmed) return { ok: false, error: "Enter a URL pattern." };
  const pattern = mode === "wildcard" ? wildcardToRegex(trimmed) : trimmed;
  try {
    new RegExp(pattern, "i");
  } catch (err) {
    return { ok: false, error: `Invalid regex: ${err.message}` };
  }
  return { ok: true, pattern };
}

function renderTable() {
  const rows = getAllRows();
  const multiWin = rulesData.windows.length > 1;
  const evalRes = getTestEvaluation();
  rulesBodyEl.textContent = "";

  if (rows.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 4;
    td.className = "empty";
    td.textContent = "No tab groups configured. Add a rule below.";
    tr.appendChild(td);
    rulesBodyEl.appendChild(tr);
    return;
  }

  rows.forEach((row, idx) => {
    const { rank, grp, win, titleKey, ruleKey } = row;
    const isWinner = evalRes.winner && evalRes.winner.key === ruleKey;
    const isShadowed = !isWinner && evalRes.matchedKeys.has(ruleKey);

    const tr = document.createElement("tr");
    if (isWinner) tr.className = "row-winner";
    else if (isShadowed) tr.className = "row-shadowed";

    // Rank cell
    const rankTd = document.createElement("td");
    rankTd.className = "rank";
    rankTd.textContent = String(rank);
    tr.appendChild(rankTd);

    // Group cell
    const groupTd = document.createElement("td");
    groupTd.className = "group-cell";

    const headerDiv = document.createElement("div");
    headerDiv.className = "group-header";

    const pillBtn = document.createElement("button");
    pillBtn.type = "button";
    pillBtn.className = `pill-btn c-${grp.color || "grey"}`;
    pillBtn.textContent = grp.title;
    pillBtn.title = "Click to rename or change color";
    pillBtn.addEventListener("click", () => {
      editingGroupKey = editingGroupKey === titleKey ? null : titleKey;
      renderTable();
    });
    headerDiv.appendChild(pillBtn);

    if (isWinner) {
      const b = document.createElement("span");
      b.className = "badge match";
      b.textContent = "matched";
      headerDiv.appendChild(b);
    } else if (isShadowed) {
      const b = document.createElement("span");
      b.className = "badge";
      b.textContent = "shadowed";
      headerDiv.appendChild(b);
    }
    groupTd.appendChild(headerDiv);

    if (multiWin) {
      const meta = document.createElement("div");
      meta.className = "group-meta";
      const winSel = document.createElement("select");
      winSel.className = "win-select";
      winSel.title = "Target window";
      rulesData.windows.forEach((w, wi) => {
        const opt = document.createElement("option");
        opt.value = String(wi);
        opt.textContent = `Window: ${w.name || `window-${wi + 1}`}`;
        if (wi === row.wi) opt.selected = true;
        winSel.appendChild(opt);
      });
      winSel.addEventListener("change", () => moveGroupToWindow(row, Number(winSel.value)));
      meta.appendChild(winSel);
      groupTd.appendChild(meta);
    }

    if (editingGroupKey === titleKey) {
      const editBox = document.createElement("div");
      editBox.className = "swatch-popover";

      const nameInput = document.createElement("input");
      nameInput.type = "text";
      nameInput.className = "rename-input";
      nameInput.value = grp.title;
      nameInput.addEventListener("change", async () => {
        const nextTitle = nameInput.value.trim();
        if (!nextTitle) return;
        const dup = rows.some((r) => r !== row && r.titleKey === nextTitle.toLowerCase());
        if (dup) {
          setStatus(`Group "${nextTitle}" already exists.`, true);
          nameInput.value = grp.title;
          return;
        }
        grp.title = nextTitle;
        editingGroupKey = nextTitle.toLowerCase();
        await persistRules("Group renamed.");
      });
      nameInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") nameInput.blur();
        if (e.key === "Escape") {
          editingGroupKey = null;
          renderTable();
        }
      });
      editBox.appendChild(nameInput);

      for (const color of GROUP_COLORS) {
        const sw = document.createElement("button");
        sw.type = "button";
        sw.className = `swatch c-${color}${(grp.color || "grey") === color ? " active" : ""}`;
        sw.title = color;
        sw.addEventListener("click", async () => {
          grp.color = color;
          await persistRules("Color updated.");
        });
        editBox.appendChild(sw);
      }
      groupTd.appendChild(editBox);
    }
    tr.appendChild(groupTd);

    // Patterns cell
    const patTd = document.createElement("td");
    const chipRow = document.createElement("div");
    chipRow.className = "chip-row";

    (grp.match || []).forEach((regexStr, pi) => {
      const disp = formatPatternDisplay(regexStr);
      const chip = document.createElement("span");
      chip.className = "pattern-chip";

      const kind = document.createElement("span");
      kind.className = "kind";
      kind.textContent = disp.kind;
      chip.appendChild(kind);

      const code = document.createElement("code");
      code.textContent = disp.label;
      code.title = `Regex: ${regexStr}`;
      chip.appendChild(code);

      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.textContent = "×";
      rmBtn.title = "Remove pattern";
      rmBtn.addEventListener("click", async () => {
        grp.match.splice(pi, 1);
        await persistRules("Pattern removed.");
      });
      chip.appendChild(rmBtn);
      chipRow.appendChild(chip);
    });

    const addPatBtn = document.createElement("button");
    addPatBtn.type = "button";
    addPatBtn.className = "ghost";
    addPatBtn.style.fontSize = "11px";
    addPatBtn.style.padding = "2px 6px";
    addPatBtn.textContent = "+ pattern";
    addPatBtn.addEventListener("click", () => {
      addingPatternKey = addingPatternKey === titleKey ? null : titleKey;
      renderTable();
      document.getElementById("inlinePatInput")?.focus();
    });
    chipRow.appendChild(addPatBtn);
    patTd.appendChild(chipRow);

    if (addingPatternKey === titleKey) {
      const form = document.createElement("div");
      form.className = "inline-pat-form";

      const modeSel = document.createElement("select");
      modeSel.innerHTML = `<option value="wildcard">URL wildcard</option><option value="regex">Regex</option>`;

      const patIn = document.createElement("input");
      patIn.id = "inlinePatInput";
      patIn.type = "text";
      patIn.placeholder = "github.com/org/*";

      const submitBtn = document.createElement("button");
      submitBtn.type = "button";
      submitBtn.className = "primary";
      submitBtn.textContent = "Add";

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "ghost";
      cancelBtn.textContent = "Cancel";

      const submit = async () => {
        const res = toStoredPattern(modeSel.value, patIn.value);
        if (!res.ok) {
          setStatus(res.error, true);
          return;
        }
        if (!Array.isArray(grp.match)) grp.match = [];
        if (!grp.match.includes(res.pattern)) {
          grp.match.push(res.pattern);
        }
        addingPatternKey = null;
        await persistRules("Pattern added.");
      };

      submitBtn.addEventListener("click", submit);
      cancelBtn.addEventListener("click", () => {
        addingPatternKey = null;
        renderTable();
      });
      patIn.addEventListener("keydown", (e) => {
        if (e.key === "Enter") submit();
        if (e.key === "Escape") {
          addingPatternKey = null;
          renderTable();
        }
      });

      form.append(modeSel, patIn, submitBtn, cancelBtn);
      patTd.appendChild(form);
    }

    tr.appendChild(patTd);

    // Actions cell
    const actTd = document.createElement("td");
    const actDiv = document.createElement("div");
    actDiv.className = "row-actions";

    const upBtn = document.createElement("button");
    upBtn.type = "button";
    upBtn.textContent = "↑";
    upBtn.title = "Move up";
    upBtn.disabled = idx === 0;
    upBtn.addEventListener("click", () => moveGroupRow(idx, -1));

    const downBtn = document.createElement("button");
    downBtn.type = "button";
    downBtn.textContent = "↓";
    downBtn.title = "Move down";
    downBtn.disabled = idx === rows.length - 1;
    downBtn.addEventListener("click", () => moveGroupRow(idx, 1));

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "danger";
    delBtn.textContent = "×";
    delBtn.title = "Delete tab group";
    delBtn.addEventListener("click", async () => {
      win.groups.splice(row.gi, 1);
      if (editingGroupKey === titleKey) editingGroupKey = null;
      if (addingPatternKey === titleKey) addingPatternKey = null;
      await persistRules(`Deleted "${grp.title}".`);
    });

    actDiv.append(upBtn, downBtn, delBtn);
    actTd.appendChild(actDiv);
    tr.appendChild(actTd);

    rulesBodyEl.appendChild(tr);
  });
}

function render() {
  syncWindowControls();
  renderTable();
}

async function addRuleFromBar() {
  const title = newGroupEl.value.trim();
  if (!title) {
    setStatus("Enter a tab group name.", true);
    newGroupEl.focus();
    return;
  }
  const patRes = toStoredPattern(newModeEl.value, newPatternEl.value);
  if (!patRes.ok) {
    setStatus(patRes.error, true);
    newPatternEl.focus();
    return;
  }

  // Enforce strictly one row per tab group: append to existing group if title matches.
  const existing = getAllRows().find((r) => r.titleKey === title.toLowerCase());
  if (existing) {
    if (!existing.grp.match.includes(patRes.pattern)) {
      existing.grp.match.push(patRes.pattern);
    }
    newPatternEl.value = "";
    await persistRules(`Added pattern to "${existing.grp.title}".`);
    return;
  }

  const targetWi = rulesData.windows.length > 1 ? Number(newWindowEl.value) || 0 : 0;
  const win = rulesData.windows[targetWi];
  if (!win.groups) win.groups = [];
  const newGrp = {
    title,
    color: newColorEl.value || "grey",
    match: [patRes.pattern],
  };

  // Place before a catch-all "inbox" group when present at the bottom.
  const last = win.groups[win.groups.length - 1];
  if (last && last.title.trim().toLowerCase() === "inbox") {
    win.groups.splice(win.groups.length - 1, 0, newGrp);
  } else {
    win.groups.push(newGrp);
  }

  newPatternEl.value = "";
  newGroupEl.value = "";
  await persistRules(`Added "${title}".`);
}

async function loadRulesFromText(text, message) {
  let raw;
  try {
    raw = JSON.parse(text);
  } catch (err) {
    setStatus(`JSON syntax error: ${err.message}`, true);
    return false;
  }
  const check = validateRules(raw);
  if (!check.ok) {
    setStatus(check.errors[0], true);
    return false;
  }
  rulesData = raw;
  compiledRules = check.compiled;
  rulesTextEl.value = JSON.stringify(raw, null, 2);
  await chrome.storage.local.set({ rulesText: rulesTextEl.value });
  editingGroupKey = null;
  addingPatternKey = null;
  render();
  if (message) setStatus(message);
  return true;
}

async function saveSettings() {
  const settings = { ...DEFAULT_SETTINGS };
  for (const id of settingIds) {
    settings[id] = document.getElementById(id).checked;
  }
  await chrome.storage.local.set({ settings });
  setStatus("Settings saved.");
}

async function init() {
  const stored = await chrome.storage.local.get(["rulesText", "settings"]);
  const settings = { ...DEFAULT_SETTINGS, ...(stored.settings || {}) };
  for (const id of settingIds) {
    const el = document.getElementById(id);
    el.checked = Boolean(settings[id]);
    el.addEventListener("change", saveSettings);
  }

  let text = stored.rulesText;
  if (!text) {
    for (const file of ["local-rules.json", "default-rules.json"]) {
      try {
        const res = await fetch(chrome.runtime.getURL(file));
        if (res.ok) {
          text = await res.text();
          break;
        }
      } catch {
        // Try next bundled fallback.
      }
    }
  }
  if (text) {
    await loadRulesFromText(text, "");
  } else {
    render();
  }
}

toggleTestBtn.addEventListener("click", () => togglePanel(testPanelEl, toggleTestBtn));
toggleSettingsBtn.addEventListener("click", () => togglePanel(settingsPanelEl, toggleSettingsBtn));
toggleJsonBtn.addEventListener("click", () => togglePanel(jsonPanelEl, toggleJsonBtn));

document.getElementById("closeTest").addEventListener("click", () => togglePanel(testPanelEl, toggleTestBtn));
document.getElementById("closeSettings").addEventListener("click", () => togglePanel(settingsPanelEl, toggleSettingsBtn));
document.getElementById("closeJson").addEventListener("click", () => togglePanel(jsonPanelEl, toggleJsonBtn));

document.getElementById("addWindowBtn").addEventListener("click", async () => {
  const n = rulesData.windows.length + 1;
  const name = window.prompt("New Chrome window name:", `window-${n}`);
  if (!name || !name.trim()) return;
  rulesData.windows.push({ name: name.trim(), createWindow: true, groups: [] });
  await persistRules(`Added window "${name.trim()}".`);
});

document.getElementById("addRuleBtn").addEventListener("click", addRuleFromBar);
newPatternEl.addEventListener("keydown", (e) => { if (e.key === "Enter") addRuleFromBar(); });
newGroupEl.addEventListener("keydown", (e) => { if (e.key === "Enter") addRuleFromBar(); });

testUrlEl.addEventListener("input", renderTable);
testTitleEl.addEventListener("input", renderTable);

document.getElementById("saveJson").addEventListener("click", () => {
  loadRulesFromText(rulesTextEl.value, "JSON applied.");
});

document.getElementById("formatJson").addEventListener("click", () => {
  try {
    rulesTextEl.value = JSON.stringify(JSON.parse(rulesTextEl.value), null, 2);
    setStatus("Formatted JSON.");
  } catch (err) {
    setStatus(`JSON syntax error: ${err.message}`, true);
  }
});

document.getElementById("importBtn").addEventListener("click", () => fileInputEl.click());
fileInputEl.addEventListener("change", async () => {
  const file = fileInputEl.files?.[0];
  if (!file) return;
  await loadRulesFromText(await file.text(), `Imported ${file.name}.`);
  fileInputEl.value = "";
});

document.getElementById("exportBtn").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(rulesData, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "tab-rules.json";
  a.click();
  URL.revokeObjectURL(url);
});

document.getElementById("reloadLocal").addEventListener("click", async () => {
  try {
    const res = await fetch(chrome.runtime.getURL("local-rules.json"));
    if (!res.ok) {
      setStatus("local-rules.json not found in extension folder.", true);
      return;
    }
    await loadRulesFromText(await res.text(), "Reloaded local-rules.json.");
  } catch {
    setStatus("local-rules.json not found in extension folder.", true);
  }
});

init();
