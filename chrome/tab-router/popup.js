const enabledEl = document.getElementById("enabled");
const summaryEl = document.getElementById("summary");
const statusEl = document.getElementById("status");
const logEl = document.getElementById("log");
const tidyBtn = document.getElementById("tidy");
const optionsBtn = document.getElementById("options");

let currentSettings = null;

function renderLog(entries) {
  logEl.textContent = "";
  if (!entries.length) {
    const li = document.createElement("li");
    li.className = "meta";
    li.textContent = "No routed tabs in this session.";
    logEl.appendChild(li);
    return;
  }
  for (const item of entries.slice(0, 8)) {
    const li = document.createElement("li");
    const target = document.createElement("div");
    target.className = "target";
    target.textContent = item.target;
    const url = document.createElement("div");
    url.className = "url";
    url.textContent = item.url;
    url.title = item.url;
    li.appendChild(target);
    li.appendChild(url);
    logEl.appendChild(li);
  }
}

async function refresh() {
  const res = await chrome.runtime.sendMessage({ type: "status" });
  currentSettings = res.settings;
  enabledEl.checked = Boolean(res.settings.enabled);
  summaryEl.textContent = `${res.windowCount} window(s), ${res.ruleCount} group(s)`;
  renderLog(res.log || []);
}

enabledEl.addEventListener("change", async () => {
  if (!currentSettings) return;
  currentSettings = { ...currentSettings, enabled: enabledEl.checked };
  await chrome.storage.local.set({ settings: currentSettings });
  statusEl.textContent = enabledEl.checked ? "Auto-route on." : "Auto-route paused.";
});

tidyBtn.addEventListener("click", async () => {
  tidyBtn.disabled = true;
  statusEl.textContent = "";
  const res = await chrome.runtime.sendMessage({ type: "tidy" });
  tidyBtn.disabled = false;
  if (!res.ok) {
    statusEl.textContent = res.error;
  } else {
    statusEl.textContent = `Moved ${res.moved} tab(s).`;
    await refresh();
  }
});

optionsBtn.addEventListener("click", () => {
  chrome.runtime.openOptionsPage();
});

refresh();
