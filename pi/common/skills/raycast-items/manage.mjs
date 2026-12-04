#!/usr/bin/env node

import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { parseArgs } from "node:util";

const DEFAULT_SUPPORT_DIR = path.join(os.homedir(), "Library/Application Support/com.raycast.macos");
const DEFAULT_DATA_BINDING =
  "/Applications/Raycast.app/Contents/Resources/macos-app_RaycastDesktopApp.bundle/Contents/Resources/backend/data.darwin-arm64.node";
const DEFAULT_CONFIG_PATH = path.join(os.homedir(), ".config/raycast-items/config.json");
const PASSPHRASE_SALT = "yvkwWXzxPPBAqY2tmaKrB*DvYjjMaeEf";
const ULID_CHARS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

function expandHome(p) {
  if (!p) return null;
  return p.startsWith("~/") ? path.join(os.homedir(), p.slice(2)) : p;
}

function loadConfig(flags) {
  const cfgPath = expandHome(flags.config || process.env.RAYCAST_ITEMS_CONFIG || DEFAULT_CONFIG_PATH);
  let fileCfg = {};
  if (cfgPath && fs.existsSync(cfgPath)) {
    const raw = fs.readFileSync(cfgPath, "utf8").trim();
    if (raw) fileCfg = JSON.parse(raw);
  }
  const explicitExportDir = expandHome(flags["export-dir"]);
  const explicitExportScript = expandHome(flags["export-script"]);
  return {
    supportDir: expandHome(flags["support-dir"] || process.env.RAYCAST_SUPPORT_DIR || fileCfg.supportDir) || DEFAULT_SUPPORT_DIR,
    dataBinding: expandHome(process.env.RAYCAST_DATA_BINDING || fileCfg.dataBinding) || DEFAULT_DATA_BINDING,
    exportScript: explicitExportScript || (explicitExportDir ? null : expandHome(process.env.RAYCAST_EXPORT_SCRIPT || fileCfg.exportScript)),
    exportDir: explicitExportDir || expandHome(process.env.RAYCAST_EXPORT_DIR || fileCfg.exportDir),
  };
}

function ulid() {
  let t = Date.now(), tStr = "";
  for (let i = 0; i < 10; i++) {
    tStr = ULID_CHARS[t % 32] + tStr;
    t = Math.floor(t / 32);
  }
  let val = BigInt(`0x${crypto.randomBytes(10).toString("hex")}`), rStr = "";
  for (let i = 0; i < 16; i++) {
    rStr = ULID_CHARS[Number(val & 31n)] + rStr;
    val >>= 5n;
  }
  return tStr + rStr;
}

function makeDoc(text) {
  return {
    type: "doc",
    content: text.split("\n").map((line) =>
      line.length ? { type: "paragraph", content: [{ type: "text", text: line }] } : { type: "paragraph" },
    ),
  };
}

function readDatabaseKey() {
  const raw = execFileSync(
    "security",
    ["find-generic-password", "-s", "com.raycast.macos", "-a", "database_key_backup", "-w"],
    { encoding: "utf8" },
  ).trim();
  return crypto.createHash("sha256").update(`${raw}${PASSPHRASE_SALT}`).digest("hex");
}

function copyDbFiles(srcDir, dstDir) {
  fs.mkdirSync(dstDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir)) {
    if (/\.db(-wal|-shm)?$/.test(entry)) fs.copyFileSync(path.join(srcDir, entry), path.join(dstDir, entry));
  }
}

function openClient(dbDir, dataBindingPath) {
  const require = createRequire(import.meta.url);
  const { DatabaseClient } = require(dataBindingPath);
  const client = new DatabaseClient(dbDir, readDatabaseKey(), () => {});
  const failed = client.initReport.databaseResults.filter((r) => !r.success);
  if (failed.length) throw new Error(`Failed to open Raycast databases: ${failed[0].errorMessage}`);
  return client;
}

async function listAll(repo) {
  const all = [];
  let cursor;
  while (true) {
    const page = cursor ? await repo.list(cursor) : await repo.list();
    all.push(...(Object.values(page).find(Array.isArray) || []));
    if (!page.nextCursor) break;
    cursor = page.nextCursor;
  }
  return all;
}

function isRaycastRunning() {
  for (const args of [["-x", "Raycast"], ["-f", "Raycast Backend"]]) {
    try { execFileSync("pgrep", args, { stdio: "ignore" }); return true; } catch {}
  }
  return false;
}

const sleepMs = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

function stopRaycast() {
  try { execFileSync("osascript", ["-e", 'tell application "Raycast" to quit'], { stdio: "ignore" }); } catch {}
  for (let i = 0; i < 20; i++) {
    if (!isRaycastRunning()) return;
    sleepMs(500);
  }
  throw new Error("Raycast did not stop within 10 seconds");
}

function startRaycast() {
  execFileSync("open", ["-a", "Raycast"], { stdio: "ignore" });
  sleepMs(2000);
}

function localDateStamp(withTime = false) {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const date = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  return withTime ? `${date}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}` : date;
}

function codeFence(text) {
  let max = 0;
  for (const m of text.matchAll(/`+/g)) max = Math.max(max, m[0].length);
  return "`".repeat(Math.max(3, max + 1));
}

function writeSnapshot(dir, date, items, md) {
  fs.mkdirSync(dir, { recursive: true });
  const json = `${JSON.stringify(items, null, 2)}\n`;
  const target = `${date}.json`;
  const dated = fs.readdirSync(dir).filter((f) => /^\d{4}-\d{2}-\d{2}\.json$/.test(f)).sort();
  const latest = dated.at(-1);
  let status;
  if (latest && latest !== target && fs.readFileSync(path.join(dir, latest), "utf8") === json) {
    status = `unchanged since ${latest}`;
  } else {
    fs.writeFileSync(path.join(dir, target), json, "utf8");
    status = `wrote ${target}`;
  }
  fs.writeFileSync(path.join(dir, "current.md"), md, "utf8");
  return status;
}

async function runExport(cfg) {
  if (cfg.exportScript) {
    return execFileSync(cfg.exportScript, [], { encoding: "utf8" }).trim();
  }
  if (!cfg.exportDir) return null;

  return withDb(cfg, { write: false }, async (client) => {
    const cmp = (a, b) => (a || "").localeCompare(b || "", "en", { sensitivity: "base" });
    const date = localDateStamp(false);

    const snippets = (await listAll(client.snippets))
      .map((s) => ({ name: s.title ?? "", text: s.text ?? "", ...(s.keyword ? { keyword: s.keyword } : {}), ...(s.tags?.length ? { tags: s.tags } : {}) }))
      .sort((a, b) => cmp(a.name, b.name) || cmp(a.keyword, b.keyword));
    const quicklinks = (await listAll(client.quicklinks))
      .map((q) => ({ name: q.name ?? "", link: q.link ?? "", ...(q.openWith ? { openWith: q.openWith } : {}), ...(q.tags?.length ? { tags: q.tags } : {}) }))
      .sort((a, b) => cmp(a.name, b.name) || cmp(a.link, b.link));

    const snMd = [
      "---", `updated: ${date}`, `count: ${snippets.length}`, "source: raycast", "---", "",
      "# Raycast Snippets", "", `Exported from Raycast on ${date}. Total: ${snippets.length}.`, "",
      ...snippets.flatMap((s) => {
        const fence = codeFence(s.text);
        return [`## ${s.name || "(untitled)"}${s.keyword ? ` (\`${s.keyword}\`)` : ""}`, "", `${fence}text`, s.text, fence, ""];
      }),
    ].join("\n");

    const esc = (v) => String(v ?? "").replace(/\|/g, "\\|").replace(/\r?\n/g, " ");
    const qlMd = [
      "---", `updated: ${date}`, `count: ${quicklinks.length}`, "source: raycast", "---", "",
      "# Raycast Quicklinks", "", `Exported from Raycast on ${date}. Total: ${quicklinks.length}.`, "",
      "| Name | Link | Open With |", "|---|---|---|",
      ...quicklinks.map((q) => `| ${esc(q.name || "(untitled)")} | \`${esc(q.link)}\` | ${q.openWith ? `\`${esc(q.openWith)}\`` : ""} |`),
      "",
    ].join("\n");

    const snStatus = writeSnapshot(path.join(cfg.exportDir, "snippets"), date, snippets, snMd);
    const qlStatus = writeSnapshot(path.join(cfg.exportDir, "quicklinks"), date, quicklinks, qlMd);
    return `Snippets (${snippets.length}): ${snStatus}\nQuicklinks (${quicklinks.length}): ${qlStatus}`;
  });
}

async function withDb(cfg, { write, dryRun, noExport }, fn) {
  if (!write || dryRun) {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "rc-manage-"));
    try {
      copyDbFiles(cfg.supportDir, tmpDir);
      const client = openClient(tmpDir, cfg.dataBinding);
      try {
        return await fn(client, { dryRun: Boolean(dryRun) });
      } finally {
        await client.shutdown();
      }
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  }

  const wasRunning = isRaycastRunning();
  if (wasRunning) stopRaycast();
  const backupDir = path.join(os.tmpdir(), `raycast-db-backup-${localDateStamp(true)}`);
  copyDbFiles(cfg.supportDir, backupDir);

  let result;
  try {
    const client = openClient(cfg.supportDir, cfg.dataBinding);
    try {
      result = await fn(client, { dryRun: false });
      await client.walCheckpointAll();
    } finally {
      await client.shutdown();
    }
  } finally {
    if (wasRunning) startRaycast();
  }

  const exportOutput = noExport ? null : await runExport(cfg);
  return { ...result, backupDir, ...(exportOutput ? { exportOutput } : {}) };
}

function readSnippetText(v) {
  if (v.stdin) return fs.readFileSync(0, "utf8").replace(/\n$/, "");
  if (v["text-file"]) return fs.readFileSync(expandHome(v["text-file"]), "utf8").replace(/\n$/, "");
  return v.text;
}

const USAGE = `Usage: manage.mjs <command> [options]

Commands:
  list snippets|quicklinks [--query <text>]
  upsert-snippet [--id <id>] [--name <title>] [--keyword <kw>]
                 (--text <str> | --text-file <path> | --stdin)
                 [--dry-run] [--no-export]
  upsert-quicklink [--id <id>] [--name <name>] [--link <url>]
                   [--open-with <app>] [--dry-run] [--no-export]
  delete-snippet (--id <id> | --keyword <kw> | --name <title>) [--dry-run] [--no-export]
  delete-quicklink (--id <id> | --name <name> | --link <url>) [--dry-run] [--no-export]
  export [--export-script <path> | --export-dir <dir>]

Config (flags > env > ~/.config/raycast-items/config.json):
  --export-script / RAYCAST_EXPORT_SCRIPT   External export script to run after live writes
  --export-dir    / RAYCAST_EXPORT_DIR      Directory for built-in snippets/ & quicklinks/ snapshots`;

async function main() {
  const { positionals, values: v } = parseArgs({
    allowPositionals: true,
    options: {
      help: { type: "boolean", short: "h" },
      "dry-run": { type: "boolean" },
      "no-export": { type: "boolean" },
      stdin: { type: "boolean" },
      query: { type: "string" },
      id: { type: "string" },
      name: { type: "string" },
      keyword: { type: "string" },
      text: { type: "string" },
      "text-file": { type: "string" },
      link: { type: "string" },
      "open-with": { type: "string" },
      config: { type: "string" },
      "support-dir": { type: "string" },
      "export-script": { type: "string" },
      "export-dir": { type: "string" },
    },
  });

  const [cmd, sub] = positionals;
  if (!cmd || v.help) return console.log(USAGE);

  const cfg = loadConfig(v);
  const writeOpts = { write: true, dryRun: v["dry-run"], noExport: v["no-export"] };

  if (cmd === "export") {
    const out = await runExport(cfg);
    if (!out) throw new Error("Set --export-script, --export-dir, RAYCAST_EXPORT_SCRIPT, RAYCAST_EXPORT_DIR, or ~/.config/raycast-items/config.json");
    return console.log(out);
  }

  if (cmd === "list") {
    const q = (v.query || "").toLowerCase();
    const items = await withDb(cfg, { write: false }, async (client) => {
      if (sub === "snippets") {
        return (await listAll(client.snippets))
          .filter((s) => !q || [s.title, s.keyword, s.text].some((f) => (f || "").toLowerCase().includes(q)))
          .map((s) => ({ id: s.id, name: s.title, keyword: s.keyword || null, text: s.text }));
      }
      if (sub === "quicklinks") {
        return (await listAll(client.quicklinks))
          .filter((x) => !q || [x.name, x.link].some((f) => (f || "").toLowerCase().includes(q)))
          .map((x) => ({ id: x.id, name: x.name, link: x.link, openWith: x.openWith || null }));
      }
      throw new Error("Expected: list snippets | list quicklinks");
    });
    return console.log(JSON.stringify(items, null, 2));
  }

  if (cmd === "upsert-snippet") {
    const text = readSnippetText(v);
    if (!v.id && !v.keyword && !v.name) throw new Error("Provide --id, --keyword, or --name");
    const res = await withDb(cfg, writeOpts, async (client, meta) => {
      const all = await listAll(client.snippets);
      const existing = (v.id && all.find((s) => s.id === v.id))
        || (v.keyword && all.find((s) => s.keyword === v.keyword))
        || (v.name && all.find((s) => s.title === v.name));
      if (existing) {
        const update = {
          ...(v.name !== undefined ? { title: v.name } : {}),
          ...(v.keyword !== undefined ? { keyword: v.keyword } : {}),
          ...(text !== undefined ? { text, rawContent: makeDoc(text) } : {}),
        };
        if (!Object.keys(update).length) throw new Error("No fields to update");
        const upd = await client.snippets.updateOne(existing.id, update);
        return { action: "updated", dryRun: meta.dryRun, item: { id: upd.id, name: upd.title, keyword: upd.keyword || null } };
      }
      if (!v.name || text === undefined) throw new Error("New snippet requires --name and text");
      const ins = await client.snippets.insertOne({ icon: "blank-document", title: v.name, text, keyword: v.keyword, rawContent: makeDoc(text) });
      return { action: "inserted", dryRun: meta.dryRun, item: { id: ins?.id ?? null, name: v.name, keyword: v.keyword || null } };
    });
    return console.log(JSON.stringify(res, null, 2));
  }

  if (cmd === "upsert-quicklink") {
    if (!v.id && !v.name && !v.link) throw new Error("Provide --id, --name, or --link");
    const res = await withDb(cfg, writeOpts, async (client, meta) => {
      const all = await listAll(client.quicklinks);
      const existing = (v.id && all.find((q) => q.id === v.id))
        || (v.name && all.find((q) => q.name === v.name))
        || (v.link && all.find((q) => q.link === v.link));
      if (existing) {
        const link = v.link?.trim();
        const update = {
          ...(v.name !== undefined ? { name: v.name } : {}),
          ...(link !== undefined ? { link, rawContent: makeDoc(link) } : {}),
          ...(v["open-with"] !== undefined ? { openWith: v["open-with"] || null } : {}),
        };
        if (!Object.keys(update).length) throw new Error("No fields to update");
        await client.quicklinks.updateOne(existing.id, update);
        const upd = await client.quicklinks.getOne(existing.id);
        return { action: "updated", dryRun: meta.dryRun, item: { id: upd.id, name: upd.name, link: upd.link, openWith: upd.openWith || null } };
      }
      if (!v.name || !v.link) throw new Error("New quicklink requires --name and --link");
      const id = ulid(), link = v.link.trim();
      await client.quicklinks.insertOne({ id, name: v.name, link, icon: "link", rawContent: makeDoc(link), ...(v["open-with"] ? { openWith: v["open-with"] } : {}) });
      return { action: "inserted", dryRun: meta.dryRun, item: { id, name: v.name, link, openWith: v["open-with"] || null } };
    });
    return console.log(JSON.stringify(res, null, 2));
  }

  if (cmd === "delete-snippet" || cmd === "delete-quicklink") {
    const isSn = cmd === "delete-snippet";
    const res = await withDb(cfg, writeOpts, async (client, meta) => {
      const repo = isSn ? client.snippets : client.quicklinks;
      const all = await listAll(repo);
      const target = isSn
        ? (v.id && all.find((s) => s.id === v.id)) || (v.keyword && all.find((s) => s.keyword === v.keyword)) || (v.name && all.find((s) => s.title === v.name))
        : (v.id && all.find((q) => q.id === v.id)) || (v.name && all.find((q) => q.name === v.name)) || (v.link && all.find((q) => q.link === v.link));
      if (!target) throw new Error("Matching item not found");
      await repo.deleteOne(target.id);
      return {
        action: "deleted",
        dryRun: meta.dryRun,
        item: isSn ? { id: target.id, name: target.title, keyword: target.keyword || null } : { id: target.id, name: target.name, link: target.link },
      };
    });
    return console.log(JSON.stringify(res, null, 2));
  }

  throw new Error(`Unknown command: ${cmd}`);
}

main().catch((err) => {
  console.error(err.message || err);
  process.exit(1);
});
