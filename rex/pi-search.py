#!/usr/bin/env python3
"""Rex-native full-text search overlay for currently open pi sessions.

Discovers open pi panes across all Rex sessions via OSC 7577 resume records,
incrementally indexes only those JSONL transcripts into a local SQLite FTS5
cache, and runs an interactive fzf overlay that jumps to the selected pane.
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Any

SCOPES = ["chat", "all", "user", "assistant", "tool"]
SCOPE_ROLES: dict[str, tuple[str, ...]] = {
    "chat": ("user", "assistant"),
    "all": ("user", "assistant", "tool"),
    "user": ("user",),
    "assistant": ("assistant",),
    "tool": ("tool",),
}
SCOPE_LABELS: dict[str, str] = {
    "chat": "chat",
    "all": "all+tools",
    "user": "prompts",
    "assistant": "replies",
    "tool": "tools",
}

MAX_TOOL_TEXT = 16_384
MAX_TOOL_ARGS = 4_096

# ANSI helpers
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
BLUE = "\033[34m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
GRAY = "\033[90m"
HL_START = "\033[1;30;43m"  # bold black on yellow
HL_END = RESET

DISCOVER_LUA = """
local sl = rex.call("session.list")
local out = {}
for _, s in ipairs(sl and sl.sessions or {}) do
  rex.call("session.attach", { session_id = s.session_id })
  local view = rex.call("session.view", { session_id = s.session_id })
  local win_labels = {}
  for _, w in ipairs(view and view.windows or {}) do
    win_labels[w.window_id] = w.label or ""
  end
  local lb = rex.call("session.list_blocks", { session_id = s.session_id })
  for _, b in ipairs(lb and lb.blocks or {}) do
    if b.window_id and b.window_id ~= "" then
      local r = rex.block.call("com.superlogical.terminal", "program_resume_records", {
        session_id = s.session_id,
        block_id = b.block_id,
      })
      if r and r.records then
        for _, rec in ipairs(r.records) do
          if rec.program == "pi" and type(rec.command) == "table" and rec.command[2] == "--session" and rec.command[3] then
            local t = rex.block.call("com.superlogical.terminal", "title", {
              session_id = s.session_id,
              block_id = b.block_id,
            })
            table.insert(out, {
              session_id = s.session_id,
              session_label = s.label or "",
              window_id = b.window_id,
              window_label = win_labels[b.window_id] or "",
              block_id = b.block_id,
              block_label = b.label or "",
              pi_session_id = rec.command[3],
              cwd = rec.cwd or "",
              reported_at = rec.reported_at or "",
              term_title = (t and t.title) or "",
            })
            break
          end
        end
      end
    end
  end
end
return out
"""


def find_bin(name: str, fallbacks: list[str]) -> str:
    found = shutil.which(name)
    if found:
        return found
    for raw in fallbacks:
        p = Path(os.path.expanduser(raw))
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    raise RuntimeError(f"Missing required command: {name}")


def find_rex() -> str:
    return find_bin(
        "rex",
        [
            "~/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex",
            "/opt/homebrew/bin/rex",
            "/usr/local/bin/rex",
            "~/.local/bin/rex",
        ],
    )


def find_fzf() -> str:
    return find_bin(
        "fzf",
        [
            "/opt/homebrew/bin/fzf",
            "/usr/local/bin/fzf",
            "~/.local/bin/fzf",
            "/usr/bin/fzf",
        ],
    )


def cache_db_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    path = Path(base) / "rex-pi-search" / "index.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def open_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS files (
            path TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            cwd TEXT NOT NULL DEFAULT '',
            first_prompt TEXT NOT NULL DEFAULT '',
            offset INTEGER NOT NULL DEFAULT 0,
            mtime REAL NOT NULL DEFAULT 0,
            size INTEGER NOT NULL DEFAULT 0,
            msg_count INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_files_session_id ON files(session_id);

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            role TEXT NOT NULL,
            ts TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_messages_session_role ON messages(session_id, role, seq);

        CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
            text,
            content='messages',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
            INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text);
        END;

        CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
            INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text);
        END;
        """
    )
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(files)").fetchall()}
    if "created_at" not in cols:
        conn.execute("ALTER TABLE files ADD COLUMN created_at REAL NOT NULL DEFAULT 0")
    return conn


def discover_open_panes(rex_bin: str) -> list[dict[str, Any]]:
    proc = subprocess.run(
        [rex_bin, "do", "-e", DISCOVER_LUA, "--json"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"rex discovery failed: {proc.stderr.strip() or proc.stdout.strip()}")
    data = json.loads(proc.stdout or "[]")
    if not isinstance(data, list):
        return []
    return data


def encode_cwd_dir(cwd: str) -> str:
    stripped = cwd.strip("/")
    if not stripped:
        return "----"
    return f"--{stripped.replace('/', '-')}--"


def resolve_session_files(panes: list[dict[str, Any]]) -> dict[str, str]:
    sessions_root = Path.home() / ".pi" / "agent" / "sessions"
    resolved: dict[str, str] = {}
    missing: set[str] = set()

    for pane in panes:
        sid = pane.get("pi_session_id", "")
        if not sid or sid in resolved:
            continue
        cwd = pane.get("cwd", "")
        found: str | None = None
        if cwd:
            candidate_dir = sessions_root / encode_cwd_dir(cwd)
            if candidate_dir.is_dir():
                matches = glob.glob(str(candidate_dir / f"*_{sid}.jsonl"))
                if matches:
                    found = matches[0]
        if found:
            resolved[sid] = found
        else:
            missing.add(sid)

    if missing and sessions_root.is_dir():
        for entry in sessions_root.iterdir():
            if not entry.is_dir():
                continue
            for sid in list(missing):
                matches = glob.glob(str(entry / f"*_{sid}.jsonl"))
                if matches:
                    resolved[sid] = matches[0]
                    missing.remove(sid)
            if not missing:
                break

    return resolved


def extract_text_parts(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                txt = item.get("text")
                if isinstance(txt, str) and txt:
                    parts.append(txt)
        return "\n".join(parts).strip()
    return ""


def extract_tool_calls(content: Any) -> list[str]:
    if not isinstance(content, list):
        return []
    out: list[str] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "toolCall":
            continue
        name = item.get("name") or "tool"
        args = item.get("arguments")
        if isinstance(args, dict):
            try:
                args_str = json.dumps(args, ensure_ascii=False, separators=(",", ":"))
            except TypeError:
                args_str = str(args)
        elif args is None:
            args_str = ""
        else:
            args_str = str(args)
        if len(args_str) > MAX_TOOL_ARGS:
            args_str = args_str[:MAX_TOOL_ARGS] + "…"
        out.append(f"[call:{name}] {args_str}".strip())
    return out


def parse_iso_epoch(ts: str) -> float:
    if not ts:
        return 0.0
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def read_header_created_at(path_str: str) -> float:
    try:
        with open(path_str, "rb") as fh:
            first_line = fh.readline()
        entry = json.loads(first_line.decode("utf-8", errors="replace"))
        if isinstance(entry, dict) and entry.get("type") == "session":
            return parse_iso_epoch(str(entry.get("timestamp") or ""))
    except (OSError, json.JSONDecodeError):
        pass
    return 0.0


def index_open_files(conn: sqlite3.Connection, session_files: dict[str, str]) -> dict[str, dict[str, Any]]:
    meta_by_sid: dict[str, dict[str, Any]] = {}

    for sid, path_str in session_files.items():
        path = Path(path_str)
        try:
            st = path.stat()
        except OSError:
            continue

        row = conn.execute(
            "SELECT path, session_id, name, cwd, first_prompt, offset, mtime, size, msg_count, created_at "
            "FROM files WHERE path = ?",
            (path_str,),
        ).fetchone()

        if row and row["size"] == st.st_size and abs(row["mtime"] - st.st_mtime) < 1e-6:
            created_at = float(row["created_at"] or 0)
            if not created_at:
                created_at = read_header_created_at(path_str)
                if created_at:
                    conn.execute("UPDATE files SET created_at = ? WHERE path = ?", (created_at, path_str))
            meta_by_sid[sid] = {
                "path": path_str,
                "name": row["name"],
                "cwd": row["cwd"],
                "first_prompt": row["first_prompt"],
                "mtime": row["mtime"],
                "msg_count": row["msg_count"],
                "created_at": created_at,
            }
            continue

        if row and st.st_size >= row["offset"]:
            offset = int(row["offset"])
            name = row["name"]
            cwd = row["cwd"]
            first_prompt = row["first_prompt"]
            msg_count = int(row["msg_count"])
            created_at = float(row["created_at"] or 0) or read_header_created_at(path_str)
            seq_row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS s FROM messages WHERE session_id = ?",
                (sid,),
            ).fetchone()
            seq = int(seq_row["s"]) if seq_row else 0
        else:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            offset = 0
            name = ""
            cwd = ""
            first_prompt = ""
            msg_count = 0
            created_at = 0.0
            seq = 0

        try:
            with open(path_str, "rb") as fh:
                fh.seek(offset)
                raw = fh.read()
        except OSError:
            continue

        last_nl = raw.rfind(b"\n")
        if last_nl == -1:
            new_offset = offset
            chunk = b""
        else:
            new_offset = offset + last_nl + 1
            chunk = raw[: last_nl + 1]

        to_insert: list[tuple[str, int, str, str, str]] = []
        if chunk:
            for raw_line in chunk.splitlines():
                if not raw_line:
                    continue
                try:
                    entry = json.loads(raw_line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue

                etype = entry.get("type")
                if etype == "session":
                    entry_cwd = entry.get("cwd")
                    if isinstance(entry_cwd, str) and entry_cwd:
                        cwd = entry_cwd
                    entry_ts = parse_iso_epoch(str(entry.get("timestamp") or ""))
                    if entry_ts:
                        created_at = entry_ts
                elif etype == "session_info":
                    entry_name = entry.get("name")
                    if isinstance(entry_name, str):
                        name = entry_name.strip()
                elif etype == "message":
                    msg = entry.get("message")
                    if not isinstance(msg, dict):
                        continue
                    role = msg.get("role")
                    ts = str(entry.get("timestamp") or "")
                    content = msg.get("content")

                    if role == "user":
                        text = extract_text_parts(content)
                        if text:
                            seq += 1
                            msg_count += 1
                            if not first_prompt:
                                first_prompt = " ".join(text.split())[:200]
                            to_insert.append((sid, seq, "user", ts, text))
                    elif role == "assistant":
                        text = extract_text_parts(content)
                        if text:
                            seq += 1
                            msg_count += 1
                            to_insert.append((sid, seq, "assistant", ts, text))
                        for call_text in extract_tool_calls(content):
                            seq += 1
                            to_insert.append((sid, seq, "tool", ts, call_text))
                    elif role == "toolResult":
                        text = extract_text_parts(content)
                        if text:
                            tool_name = msg.get("toolName") or "tool"
                            if len(text) > MAX_TOOL_TEXT:
                                text = text[:MAX_TOOL_TEXT] + "…"
                            seq += 1
                            to_insert.append((sid, seq, "tool", ts, f"[{tool_name}] {text}"))

        if to_insert:
            conn.executemany(
                "INSERT INTO messages(session_id, seq, role, ts, text) VALUES (?, ?, ?, ?, ?)",
                to_insert,
            )

        conn.execute(
            """
            INSERT INTO files(path, session_id, name, cwd, first_prompt, offset, mtime, size, msg_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                session_id = excluded.session_id,
                name = excluded.name,
                cwd = excluded.cwd,
                first_prompt = excluded.first_prompt,
                offset = excluded.offset,
                mtime = excluded.mtime,
                size = excluded.size,
                msg_count = excluded.msg_count,
                created_at = excluded.created_at
            """,
            (path_str, sid, name, cwd, first_prompt, new_offset, st.st_mtime, st.st_size, msg_count, created_at),
        )
        meta_by_sid[sid] = {
            "path": path_str,
            "name": name,
            "cwd": cwd,
            "first_prompt": first_prompt,
            "mtime": st.st_mtime,
            "msg_count": msg_count,
            "created_at": created_at,
        }

    conn.commit()
    return meta_by_sid


def parse_query(query: str) -> dict[str, Any]:
    trimmed = query.strip()
    if not trimmed:
        return {"mode": "empty", "tokens": [], "regex": None}

    if trimmed.startswith("re:"):
        pattern = trimmed[3:].strip()
        if not pattern:
            return {"mode": "regex", "tokens": [], "regex": None, "error": "Empty regex"}
        try:
            return {"mode": "regex", "tokens": [], "regex": re.compile(pattern, re.IGNORECASE)}
        except re.error as exc:
            return {"mode": "regex", "tokens": [], "regex": None, "error": str(exc)}

    tokens: list[dict[str, str]] = []
    buf: list[str] = []
    in_quote = False
    unclosed = False

    def flush(kind: str) -> None:
        val = "".join(buf).strip()
        buf.clear()
        if val:
            tokens.append({"kind": kind, "value": val})

    for ch in trimmed:
        if ch == '"':
            if in_quote:
                flush("phrase")
                in_quote = False
            else:
                flush("token")
                in_quote = True
        elif not in_quote and ch.isspace():
            flush("token")
        else:
            buf.append(ch)

    if in_quote:
        unclosed = True

    if unclosed:
        return {
            "mode": "tokens",
            "tokens": [{"kind": "token", "value": t} for t in trimmed.split() if t],
            "regex": None,
        }

    flush("token")
    return {"mode": "tokens", "tokens": tokens, "regex": None}


def fts_query_for_token(token: str) -> str | None:
    words = re.findall(r"[0-9A-Za-z_]+", token)
    if not words:
        return None
    if len(words) == 1:
        return f'"{words[0]}"*'
    return " AND ".join(f'"{w}"*' for w in words)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def format_age(mtime: float) -> str:
    if not mtime:
        return "-"
    delta = max(0, int(time.time() - mtime))
    if delta < 60:
        return f"{delta}s"
    if delta < 3600:
        return f"{delta // 60}m"
    if delta < 86400:
        return f"{delta // 3600}h"
    return f"{delta // 86400}d"


def short_cwd(cwd: str) -> str:
    home = str(Path.home())
    if cwd == home:
        return "~"
    if cwd.startswith(home + "/"):
        return "~/" + cwd[len(home) + 1 :]
    return cwd


def build_highlight_regex(parsed: dict[str, Any]) -> re.Pattern[str] | None:
    if parsed["mode"] == "regex":
        return parsed.get("regex")
    if parsed["mode"] == "tokens" and parsed["tokens"]:
        parts = [re.escape(t["value"]) for t in parsed["tokens"] if t["value"]]
        if parts:
            parts.sort(key=len, reverse=True)
            return re.compile("|".join(parts), re.IGNORECASE)
    return None


def highlight_text(text: str, hl_re: re.Pattern[str] | None) -> str:
    if not hl_re:
        return text
    return hl_re.sub(lambda m: f"{HL_START}{m.group(0)}{HL_END}", text)


def make_snippet(text: str, hl_re: re.Pattern[str] | None, width: int = 96) -> str:
    flat = normalize_ws(text)
    if not flat:
        return ""
    if hl_re:
        m = hl_re.search(flat)
        if m:
            start = max(0, m.start() - width // 3)
            end = min(len(flat), start + width)
            prefix = "…" if start > 0 else ""
            suffix = "…" if end < len(flat) else ""
            chunk = flat[start:end]
            return prefix + highlight_text(chunk, hl_re) + suffix
    if len(flat) > width:
        return flat[: width - 1] + "…"
    return flat


def pane_meta_blob(pane: dict[str, Any]) -> str:
    return " ".join(
        [
            pane.get("session_label", ""),
            pane.get("window_label", ""),
            pane.get("pi_name", ""),
            pane.get("cwd", ""),
            pane.get("pi_session_id", ""),
        ]
    ).lower()


def pane_name_blob(pane: dict[str, Any]) -> str:
    return " ".join(
        [
            pane.get("session_label", ""),
            pane.get("window_label", ""),
            pane.get("pi_name", ""),
        ]
    ).lower()


def find_matching_messages_for_token(
    conn: sqlite3.Connection,
    sids: list[str],
    roles: tuple[str, ...],
    token_value: str,
    is_phrase: bool,
) -> dict[str, list[sqlite3.Row]]:
    if not sids:
        return {}
    sid_ph = ",".join("?" for _ in sids)
    role_ph = ",".join("?" for _ in roles)
    fts_expr = fts_query_for_token(token_value)
    needle = normalize_ws(token_value).lower() if is_phrase else token_value.lower()
    needs_exact = is_phrase or bool(re.search(r"[^0-9A-Za-z_]", token_value))

    rows: list[sqlite3.Row]
    if fts_expr:
        sql = (
            "SELECT m.id, m.session_id, m.seq, m.role, m.ts, m.text, bm25(messages_fts) AS rank "
            "FROM messages_fts "
            "JOIN messages m ON m.id = messages_fts.rowid "
            f"WHERE messages_fts MATCH ? AND m.session_id IN ({sid_ph}) AND m.role IN ({role_ph}) "
            "ORDER BY m.seq DESC"
        )
        rows = conn.execute(sql, [fts_expr, *sids, *roles]).fetchall()
    else:
        sql = (
            "SELECT m.id, m.session_id, m.seq, m.role, m.ts, m.text, 0.0 AS rank "
            "FROM messages m "
            f"WHERE m.session_id IN ({sid_ph}) AND m.role IN ({role_ph}) AND instr(lower(m.text), ?) > 0 "
            "ORDER BY m.seq DESC"
        )
        rows = conn.execute(sql, [*sids, *roles, needle]).fetchall()
        needs_exact = False

    by_sid: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        if needs_exact:
            hay = normalize_ws(row["text"]).lower() if is_phrase else row["text"].lower()
            if needle not in hay:
                continue
        by_sid.setdefault(row["session_id"], []).append(row)
    return by_sid


AUTO_WINDOW_RE = re.compile(r"^Window [0-9a-f]{8}$", re.IGNORECASE)
TERM_TITLE_PREFIX_RE = re.compile(r"^(?:π|pi)\s*[—–-]\s*", re.IGNORECASE)


def session_display_name(pane: dict[str, Any]) -> str:
    pi_name = normalize_ws(pane.get("pi_name", ""))
    if pi_name:
        return pi_name
    term_title = normalize_ws(TERM_TITLE_PREFIX_RE.sub("", pane.get("term_title", "")))
    if term_title:
        return term_title
    sid = pane.get("pi_session_id", "")
    return f"session {sid[:8]}" if sid else "(unnamed)"


def format_loc(pane: dict[str, Any], max_len: int = 20) -> str:
    sess = pane.get("session_label") or "session"
    win = pane.get("window_label") or ""
    if win and win != sess and not AUTO_WINDOW_RE.match(win):
        loc = f"{sess}/{win}"
    else:
        loc = sess
    if len(loc) > max_len:
        loc = loc[: max_len - 1] + "…"
    return loc


def format_result_row(
    pane: dict[str, Any],
    hit_count: int,
    snippet: str,
    meta_hit: bool,
    searching: bool,
) -> str:
    opened_ts = float(pane.get("created_at") or 0) or parse_iso_epoch(pane.get("reported_at", ""))
    open_age = format_age(opened_ts)
    full_name = session_display_name(pane)

    if searching:
        name_w = 32
        loc_w = 18
        name_col = full_name[: name_w - 1] + "…" if len(full_name) > name_w else full_name
        loc = format_loc(pane, max_len=loc_w)
        if hit_count > 0:
            raw_badge = f"{hit_count} hit{'s' if hit_count != 1 else ''}"
            badge = f"{YELLOW}{raw_badge:>7}{RESET}"
        elif meta_hit:
            badge = f"{GREEN}{'name':>7}{RESET}"
        else:
            badge = " " * 7
        right = snippet if snippet else f"{DIM}{short_cwd(pane.get('cwd', ''))}{RESET}"
        display = (
            f"{CYAN}{BOLD}{name_col:<{name_w}}{RESET}  "
            f"{DIM}{loc:<{loc_w}}{RESET}  "
            f"{GRAY}{open_age:>4}{RESET}  "
            f"{badge}  {right}"
        )
    else:
        name_w = 38
        loc_w = 22
        name_col = full_name[: name_w - 1] + "…" if len(full_name) > name_w else full_name
        loc = format_loc(pane, max_len=loc_w)
        cwd_s = short_cwd(pane.get("cwd", ""))
        if len(cwd_s) > 30:
            cwd_s = "…" + cwd_s[-29:]
        msgs = int(pane.get("msg_count") or 0)
        msg_label = f"{msgs} msg" if msgs == 1 else f"{msgs} msgs"
        display = (
            f"{CYAN}{BOLD}{name_col:<{name_w}}{RESET}  "
            f"{DIM}{loc:<{loc_w}}{RESET}  "
            f"{GRAY}{open_age:>4}{RESET}  "
            f"{DIM}{msg_label:>8}{RESET}  "
            f"{GRAY}{cwd_s}{RESET}"
        )

    fields = [
        pane.get("session_id", ""),
        pane.get("window_id", ""),
        pane.get("block_id", ""),
        pane.get("pi_session_id", ""),
        display,
    ]
    return "\t".join(f.replace("\t", " ").replace("\n", " ") for f in fields)


def read_scope(scope_file: str) -> str:
    try:
        val = Path(scope_file).read_text(encoding="utf-8").strip()
        if val in SCOPE_ROLES:
            return val
    except OSError:
        pass
    return "chat"


def cycle_scope(scope_file: str, delta: int) -> None:
    cur = read_scope(scope_file)
    idx = (SCOPES.index(cur) + delta) % len(SCOPES)
    Path(scope_file).write_text(SCOPES[idx], encoding="utf-8")


def cmd_search(manifest_path: str, scope_file: str, query: str) -> int:
    panes: list[dict[str, Any]] = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    scope = read_scope(scope_file)
    roles = SCOPE_ROLES[scope]
    parsed = parse_query(query)

    if parsed.get("error"):
        print(f"\t\t\t\t{YELLOW}Invalid regex: {parsed['error']}{RESET}")
        return 0

    if parsed["mode"] == "empty":
        ordered = sorted(panes, key=lambda p: float(p.get("mtime") or 0), reverse=True)
        for pane in ordered:
            print(format_result_row(pane, 0, "", False, searching=False))
        return 0

    conn = open_db(cache_db_path())
    try:
        sids = list({p["pi_session_id"] for p in panes if p.get("pi_session_id")})
        hl_re = build_highlight_regex(parsed)
        results: list[tuple[tuple[int, int, float], str]] = []

        if parsed["mode"] == "regex":
            rx: re.Pattern[str] = parsed["regex"]
            sid_ph = ",".join("?" for _ in sids)
            role_ph = ",".join("?" for _ in roles)
            rows = (
                conn.execute(
                    f"SELECT session_id, seq, role, text FROM messages "
                    f"WHERE session_id IN ({sid_ph}) AND role IN ({role_ph}) ORDER BY seq DESC",
                    [*sids, *roles],
                ).fetchall()
                if sids
                else []
            )
            hits_by_sid: dict[str, list[sqlite3.Row]] = {}
            for row in rows:
                if rx.search(row["text"]):
                    hits_by_sid.setdefault(row["session_id"], []).append(row)

            for pane in panes:
                sid = pane.get("pi_session_id", "")
                name_hit = bool(rx.search(pane_name_blob(pane)))
                meta_hit = name_hit or bool(rx.search(pane_meta_blob(pane)))
                hits = hits_by_sid.get(sid, [])
                if not meta_hit and not hits:
                    continue
                snippet = make_snippet(hits[0]["text"], hl_re) if hits else ""
                tier = 0 if name_hit else 1
                rank_key = (tier, -len(hits), -float(pane.get("mtime") or 0))
                results.append((rank_key, format_result_row(pane, len(hits), snippet, meta_hit, searching=True)))
        else:
            tokens = parsed["tokens"]
            token_hits: list[dict[str, list[sqlite3.Row]]] = [
                find_matching_messages_for_token(conn, sids, roles, t["value"], t["kind"] == "phrase")
                for t in tokens
            ]

            for pane in panes:
                sid = pane.get("pi_session_id", "")
                name_blob = pane_name_blob(pane)
                meta_blob = pane_meta_blob(pane)

                matched_all = True
                all_in_name = True
                any_meta = False
                msg_id_sets: list[set[int]] = []
                all_msg_rows: dict[int, sqlite3.Row] = {}

                for tok, by_sid in zip(tokens, token_hits):
                    val_l = normalize_ws(tok["value"]).lower() if tok["kind"] == "phrase" else tok["value"].lower()
                    in_name = val_l in name_blob
                    in_meta = in_name or (val_l in meta_blob)
                    msg_rows = by_sid.get(sid, [])

                    if not in_name:
                        all_in_name = False
                    if in_meta:
                        any_meta = True
                    if not in_meta and not msg_rows:
                        matched_all = False
                        break
                    if msg_rows:
                        ids = set()
                        for r in msg_rows:
                            rid = int(r["id"])
                            ids.add(rid)
                            all_msg_rows[rid] = r
                        msg_id_sets.append(ids)

                if not matched_all:
                    continue

                if msg_id_sets:
                    common_ids = set.intersection(*msg_id_sets)
                    chosen_ids = common_ids if common_ids else set.union(*msg_id_sets)
                    chosen_rows = sorted(
                        (all_msg_rows[rid] for rid in chosen_ids),
                        key=lambda r: int(r["seq"]),
                        reverse=True,
                    )
                    hit_count = len(chosen_rows)
                    snippet = make_snippet(chosen_rows[0]["text"], hl_re)
                else:
                    hit_count = 0
                    snippet = ""

                tier = 0 if all_in_name else (1 if (msg_id_sets and set.intersection(*msg_id_sets)) else 2)
                rank_key = (tier, -hit_count, -float(pane.get("mtime") or 0))
                results.append((rank_key, format_result_row(pane, hit_count, snippet, any_meta, searching=True)))

        results.sort(key=lambda item: item[0])
        for _, line in results:
            print(line)
    finally:
        conn.close()
    return 0


def format_ts(ts: str) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%b %d %H:%M")
    except ValueError:
        return ts[:16]


def role_badge(role: str) -> str:
    if role == "user":
        return f"{GREEN}{BOLD}USER{RESET}"
    if role == "assistant":
        return f"{BLUE}{BOLD}ASSISTANT{RESET}"
    return f"{MAGENTA}{BOLD}TOOL{RESET}"


def focused_excerpt(text: str, hl_re: re.Pattern[str] | None, max_chars: int = 700) -> str:
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return highlight_text(cleaned, hl_re)
    if hl_re:
        m = hl_re.search(cleaned)
        if m:
            start = max(0, m.start() - max_chars // 3)
            end = min(len(cleaned), start + max_chars)
            prefix = "…\n" if start > 0 else ""
            suffix = "\n…" if end < len(cleaned) else ""
            return prefix + highlight_text(cleaned[start:end], hl_re) + suffix
    return highlight_text(cleaned[:max_chars] + "\n…", hl_re)


def cmd_preview(manifest_path: str, scope_file: str, pi_sid: str, query: str) -> int:
    if not pi_sid:
        return 0
    panes: list[dict[str, Any]] = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    pane = next((p for p in panes if p.get("pi_session_id") == pi_sid), None)
    if not pane:
        return 0

    scope = read_scope(scope_file)
    roles = SCOPE_ROLES[scope]
    parsed = parse_query(query)
    hl_re = build_highlight_regex(parsed)

    cols = int(os.environ.get("FZF_PREVIEW_COLUMNS") or "80")
    wrap_w = max(40, cols - 2)

    display_name = session_display_name(pane)
    loc = format_loc(pane, max_len=48)
    opened_ts = float(pane.get("created_at") or 0) or parse_iso_epoch(pane.get("reported_at", ""))
    open_age = format_age(opened_ts)
    msgs = int(pane.get("msg_count") or 0)
    msg_label = f"{msgs} msg" if msgs == 1 else f"{msgs} msgs"
    cwd_s = short_cwd(pane.get("cwd", ""))

    print(f"{CYAN}{BOLD}{display_name}{RESET}")
    print(
        f"{GRAY}Rex: {loc}  ·  open {open_age}  ·  {msg_label}  ·  "
        f"{cwd_s}  ·  {pi_sid[:8]}  ·  filter: {SCOPE_LABELS[scope]}{RESET}"
    )
    print(f"{GRAY}{'─' * min(wrap_w, 80)}{RESET}")

    conn = open_db(cache_db_path())
    try:
        role_ph = ",".join("?" for _ in roles)
        rows = conn.execute(
            f"SELECT seq, role, ts, text FROM messages "
            f"WHERE session_id = ? AND role IN ({role_ph}) ORDER BY seq DESC",
            [pi_sid, *roles],
        ).fetchall()

        if parsed["mode"] == "empty" or parsed.get("error"):
            shown = rows[:12]
            if not shown:
                print(f"{DIM}(no messages in filter: {SCOPE_LABELS[scope]}){RESET}")
                return 0
            print(f"{DIM}Latest messages (newest first):{RESET}\n")
            for row in shown:
                ts_s = format_ts(row["ts"])
                print(f"{role_badge(row['role'])}  {GRAY}{ts_s}{RESET}")
                body = focused_excerpt(row["text"], None, max_chars=500)
                for line in body.splitlines():
                    for wrapped in textwrap.wrap(line, width=wrap_w) or [""]:
                        print(f"  {wrapped}")
                print()
            return 0

        matches: list[sqlite3.Row] = []
        if parsed["mode"] == "regex":
            rx = parsed["regex"]
            for row in rows:
                if rx.search(row["text"]):
                    matches.append(row)
        else:
            tokens = parsed["tokens"]
            strict_matches: list[sqlite3.Row] = []
            any_matches: list[sqlite3.Row] = []
            for row in rows:
                low = row["text"].lower()
                low_norm = normalize_ws(low)
                all_hit = True
                any_hit = False
                for tok in tokens:
                    val = normalize_ws(tok["value"]).lower() if tok["kind"] == "phrase" else tok["value"].lower()
                    hit = (val in low_norm) if tok["kind"] == "phrase" else (val in low)
                    if hit:
                        any_hit = True
                    else:
                        all_hit = False
                if all_hit:
                    strict_matches.append(row)
                elif any_hit:
                    any_matches.append(row)
            matches = strict_matches if strict_matches else any_matches

        if not matches:
            print(f"{DIM}Matched session metadata (no message body hit in filter: {SCOPE_LABELS[scope]}).{RESET}\n")
            for row in rows[:5]:
                ts_s = format_ts(row["ts"])
                print(f"{role_badge(row['role'])}  {GRAY}{ts_s}{RESET}")
                body = focused_excerpt(row["text"], None, max_chars=300)
                for line in body.splitlines():
                    for wrapped in textwrap.wrap(line, width=wrap_w) or [""]:
                        print(f"  {wrapped}")
                print()
            return 0

        total = len(matches)
        print(f"{YELLOW}{total} matching message{'s' if total != 1 else ''}{RESET} {DIM}(newest first):{RESET}\n")
        for idx, row in enumerate(matches[:25], start=1):
            ts_s = format_ts(row["ts"])
            print(f"{GRAY}[{idx}/{total}]{RESET} {role_badge(row['role'])}  {GRAY}{ts_s}{RESET}")
            body = focused_excerpt(row["text"], hl_re, max_chars=650)
            for line in body.splitlines():
                print(f"  {line}")
            print()
    finally:
        conn.close()
    return 0


def jump_to_pane(rex_bin: str, client_id: str | None, session_id: str, window_id: str, block_id: str) -> None:
    if session_id and block_id:
        subprocess.run(
            [
                rex_bin,
                "api",
                "call",
                "-s",
                session_id,
                "session.focus_block",
                json.dumps({"session_id": session_id, "block_id": block_id}),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

    if session_id:
        cmd = [rex_bin]
        if client_id:
            cmd.extend(["-C", client_id])
        cmd.extend(["do", "session.select", f"session_id={session_id}"])
        if window_id:
            cmd.append(f"window_id={window_id}")
        subprocess.run(cmd, capture_output=True, text=True, timeout=10)


def run_interactive(client_id: str | None, initial_query: str) -> int:
    rex_bin = find_rex()
    fzf_bin = find_fzf()

    panes = discover_open_panes(rex_bin)
    if not panes:
        print("No open pi sessions found in Rex.", file=sys.stderr)
        time.sleep(1.2)
        return 0

    session_files = resolve_session_files(panes)
    conn = open_db(cache_db_path())
    try:
        meta_by_sid = index_open_files(conn, session_files)
    finally:
        conn.close()

    for pane in panes:
        meta = meta_by_sid.get(pane.get("pi_session_id", ""), {})
        pane["pi_name"] = meta.get("name", "")
        pane["first_prompt"] = meta.get("first_prompt", "")
        pane["mtime"] = meta.get("mtime", 0)
        pane["created_at"] = meta.get("created_at", 0)
        pane["msg_count"] = meta.get("msg_count", 0)
        if not pane.get("cwd") and meta.get("cwd"):
            pane["cwd"] = meta["cwd"]

    script_path = str(Path(__file__).resolve())
    py_bin = sys.executable or "/usr/bin/python3"

    with tempfile.TemporaryDirectory(prefix="rex-pi-search-") as tmpdir:
        manifest_path = str(Path(tmpdir) / "manifest.json")
        scope_file = str(Path(tmpdir) / "scope")
        Path(manifest_path).write_text(json.dumps(panes), encoding="utf-8")
        Path(scope_file).write_text("chat", encoding="utf-8")

        q_py = shlex.quote(py_bin)
        q_script = shlex.quote(script_path)
        q_manifest = shlex.quote(manifest_path)
        q_scope = shlex.quote(scope_file)

        search_cmd = f"{q_py} {q_script} --search --manifest {q_manifest} --scope-file {q_scope} --query {{q}}"
        preview_cmd = f"{q_py} {q_script} --preview --manifest {q_manifest} --scope-file {q_scope} --pi-session {{4}} --query {{q}}"
        prompt_cmd = f"{q_py} {q_script} --prompt --scope-file {q_scope}"
        cycle_next = f"{q_py} {q_script} --cycle-scope 1 --scope-file {q_scope}"
        cycle_prev = f"{q_py} {q_script} --cycle-scope -1 --scope-file {q_scope}"

        header = (
            f"Open pi sessions ({len(panes)})  ·  "
            "Enter: jump  ·  Tab: filter (chat/all/prompts/replies/tools)  ·  "
            "^D/^U: scroll preview  ·  re:regex  \"phrase\""
        )

        fzf_args = [
            fzf_bin,
            "--ansi",
            "--disabled",
            "--layout=reverse",
            "--delimiter=\t",
            "--with-nth=5",
            "--prompt=pi [chat]> ",
            f"--header={header}",
            f"--query={initial_query}",
            "--preview",
            preview_cmd,
            "--preview-window=down,62%,wrap,border-top",
            "--bind",
            f"start:reload:{search_cmd}",
            "--bind",
            f"change:reload:{search_cmd}",
            "--bind",
            f"tab:execute-silent({cycle_next})+transform-prompt({prompt_cmd})+reload({search_cmd})+refresh-preview",
            "--bind",
            f"btab:execute-silent({cycle_prev})+transform-prompt({prompt_cmd})+reload({search_cmd})+refresh-preview",
            "--bind",
            "ctrl-d:preview-half-page-down,ctrl-u:preview-half-page-up",
            "--border=none",
            "--info=inline-right",
        ]

        proc = subprocess.run(fzf_args, stdout=subprocess.PIPE, text=True)
        if proc.returncode != 0:
            return 0

        selected = proc.stdout.strip()
        if not selected:
            return 0

        parts = selected.split("\t")
        if len(parts) < 4:
            return 0
        session_id, window_id, block_id = parts[0], parts[1], parts[2]
        jump_to_pane(rex_bin, client_id, session_id, window_id, block_id)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Search currently open pi sessions in Rex")
    parser.add_argument("--client", default=None, help="Rex client ID to switch sessions on")
    parser.add_argument("--query", default="", help="Initial or active search query")
    parser.add_argument("--search", action="store_true", help="Internal: emit fzf search lines")
    parser.add_argument("--preview", action="store_true", help="Internal: emit preview text")
    parser.add_argument("--prompt", action="store_true", help="Internal: print current prompt label")
    parser.add_argument("--cycle-scope", type=int, default=0, help="Internal: cycle active scope")
    parser.add_argument("--manifest", default="", help="Internal: manifest JSON path")
    parser.add_argument("--scope-file", default="", help="Internal: scope state file path")
    parser.add_argument("--pi-session", default="", help="Internal: pi session UUID for preview")
    args = parser.parse_args()

    if args.cycle_scope:
        cycle_scope(args.scope_file, args.cycle_scope)
        return 0
    if args.prompt:
        scope = read_scope(args.scope_file)
        print(f"pi [{SCOPE_LABELS[scope]}]> ", end="")
        return 0
    if args.search:
        return cmd_search(args.manifest, args.scope_file, args.query)
    if args.preview:
        return cmd_preview(args.manifest, args.scope_file, args.pi_session, args.query)

    return run_interactive(args.client, args.query)


if __name__ == "__main__":
    raise SystemExit(main())
