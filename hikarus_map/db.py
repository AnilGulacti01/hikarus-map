"""SQLite index for hikarus-map: schema, connection and small helpers."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

HOME = Path(os.environ.get("HIKARUS_MAP_HOME") or (Path.home() / ".hikarus-map"))
DB_PATH = HOME / "index.db"
CONFIG_PATH = HOME / "config.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    category TEXT,
    stack TEXT,          -- json array
    tags TEXT,           -- json array
    summary TEXT,
    files INTEGER DEFAULT 0,
    code_lines INTEGER DEFAULT 0,
    bytes INTEGER DEFAULT 0,
    last_mtime REAL,
    git_remote TEXT,
    git_branch TEXT
);

CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    ext TEXT,
    kind TEXT,           -- code | doc | note | media | archive | config | other
    lang TEXT,
    size INTEGER,
    mtime REAL,
    lines INTEGER,
    summary TEXT,
    project_id INTEGER,
    scan_gen INTEGER
);

CREATE INDEX IF NOT EXISTS idx_files_project ON files(project_id);
CREATE INDEX IF NOT EXISTS idx_files_kind ON files(kind);
CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime);
CREATE INDEX IF NOT EXISTS idx_files_name ON files(name);

CREATE TABLE IF NOT EXISTS links (
    src TEXT NOT NULL,
    dst TEXT NOT NULL,
    rel TEXT NOT NULL,
    weight REAL DEFAULT 1,
    PRIMARY KEY (src, dst, rel)
);
"""


def file_row(r) -> dict:
    return {
        "id": r["id"],
        "path": r["path"],
        "name": r["name"],
        "kind": r["kind"],
        "lang": r["lang"],
        "size": r["size"],
        "lines": r["lines"],
        "summary": r["summary"],
        "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(r["mtime"])) if r["mtime"] else None,
        "mtime": r["mtime"],
        "project": r["pname"] if "pname" in r.keys() else None,
    }


def project_row(r) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "path": r["path"],
        "category": r["category"],
        "stack": jloads(r["stack"]),
        "tags": jloads(r["tags"]),
        "summary": r["summary"],
        "files": r["files"],
        "code_lines": r["code_lines"],
        "bytes": r["bytes"],
        "mtime": r["last_mtime"],
        "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(r["last_mtime"])) if r["last_mtime"] else None,
        "git": {"remote": r["git_remote"], "branch": r["git_branch"]} if r["git_remote"] else None,
    }


def connect() -> sqlite3.Connection:
    HOME.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def meta_get(con: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = con.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
    return row["v"] if row else default


def meta_set(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute(
        "INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
        (key, value),
    )


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def save_config(cfg: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def jloads(raw: str | None) -> list:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except json.JSONDecodeError:
        return []


def jdumps(items) -> str:
    return json.dumps(sorted(set(items), key=str), ensure_ascii=False)


def display_path(path: str, home: Path | None = None) -> str:
    """Absolute path -> ~/relative form, for compact output."""
    home = home or Path.home()
    try:
        rel = Path(path).relative_to(home).as_posix()
    except ValueError:
        return Path(path).as_posix()
    return "~" if rel == "." else "~/" + rel
