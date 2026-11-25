"""Local web UI for hikarus-map — stdlib only, no build step, no external assets."""

from __future__ import annotations

import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import db, docs, render, scan as scanner

_scan_lock = threading.Lock()


# ------------------------------------------------------------------ payloads

def map_payload(con) -> dict:
    roots = db.jloads(db.meta_get(con, "roots")) or [str(Path.home())]
    projects = con.execute("SELECT * FROM projects ORDER BY category, last_mtime DESC").fetchall()
    total = con.execute("SELECT COUNT(*) c, COALESCE(SUM(size),0) b FROM files").fetchone()
    kinds = {r["kind"]: r["c"] for r in con.execute("SELECT kind, COUNT(*) c FROM files GROUP BY kind")}
    notes = con.execute(
        "SELECT *, NULL pname FROM files WHERE kind='note' ORDER BY mtime DESC LIMIT 60"
    ).fetchall()
    cats: dict[str, int] = {}
    for p in projects:
        cats[p["category"] or "Diğer"] = cats.get(p["category"] or "Diğer", 0) + 1
    return {
        "home": str(Path.home()),
        "scanned_at": db.meta_get(con, "last_scan"),
        "roots": roots,
        "files": total["c"],
        "bytes": total["b"],
        "kinds": kinds,
        "categories": cats,
        "projects": [db.project_row(p) for p in projects],
        "notes": [db.file_row(n) for n in notes],
    }


def project_payload(con, pid: int) -> dict | None:
    row = con.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
    if not row:
        return None
    payload = db.project_row(row)
    payload["file_list"] = [
        db.file_row(r)
        for r in con.execute(
            "SELECT *, NULL pname FROM files WHERE project_id = ? "
            "ORDER BY (kind='code') DESC, lines DESC LIMIT 120",
            (pid,),
        )
    ]
    me = f"project:{pid}"
    seen = set()
    links = []
    for r in con.execute(
        "SELECT rel, CASE WHEN src = ? THEN dst ELSE src END other FROM links "
        "WHERE src = ? OR dst = ? LIMIT 80",
        (me, me, me),
    ):
        label, target = None, None
        other = r["other"]
        if other.startswith("project:"):
            other_row = con.execute(
                "SELECT id, name FROM projects WHERE id = ?", (int(other.split(":", 1)[1]),)
            ).fetchone()
            if other_row:
                label, target = other_row["name"], {"kind": "project", "id": other_row["id"]}
        elif other.startswith("file:"):
            file_row_ = con.execute(
                "SELECT path FROM files WHERE id = ?", (int(other.split(":", 1)[1]),)
            ).fetchone()
            if file_row_:
                label = db.display_path(file_row_["path"])
        key = (r["rel"], label)
        if label and key not in seen:
            seen.add(key)
            links.append({"rel": r["rel"], "label": label, "target": target})
    payload["links"] = links
    doc_file = db.HOME / "docs" / docs.slug(row["name"], row["id"])
    payload["doc"] = f"/docs/{doc_file.name}" if doc_file.exists() else None
    return payload


def search_payload(con, query: str, limit: int = 15) -> dict:
    like = f"%{query}%"
    files = con.execute(
        "SELECT f.*, p.name pname FROM files f LEFT JOIN projects p ON f.project_id = p.id "
        "WHERE f.name LIKE ? OR f.path LIKE ? OR f.summary LIKE ? "
        "ORDER BY f.mtime DESC LIMIT ?",
        (like, like, like, limit),
    ).fetchall()
    projects = con.execute(
        "SELECT * FROM projects WHERE name LIKE ? OR path LIKE ? OR summary LIKE ? OR tags LIKE ? "
        "ORDER BY last_mtime DESC LIMIT ?",
        (like, like, like, like, limit),
    ).fetchall()
    return {
        "query": query,
        "projects": [db.project_row(p) for p in projects],
        "files": [db.file_row(f) for f in files],
    }


def recent_payload(con, days: int = 14, limit: int = 40) -> list:
    since = time.time() - days * 86400
    rows = con.execute(
        "SELECT f.*, p.name pname FROM files f LEFT JOIN projects p ON f.project_id = p.id "
        "WHERE f.mtime >= ? ORDER BY f.mtime DESC LIMIT ?",
        (since, limit),
    ).fetchall()
    return [db.file_row(r) for r in rows]


def stats_payload(con) -> dict:
    total = con.execute("SELECT COUNT(*) c, COALESCE(SUM(size),0) b FROM files").fetchone()
    kinds = {r["kind"]: r["c"] for r in con.execute("SELECT kind, COUNT(*) c FROM files GROUP BY kind")}
    langs = [
        {"lang": r["lang"], "files": r["c"], "lines": r["lines"]}
        for r in con.execute(
            "SELECT lang, COUNT(*) c, COALESCE(SUM(lines),0) lines FROM files "
            "WHERE lang IS NOT NULL GROUP BY lang ORDER BY lines DESC LIMIT 12"
        )
    ]
    cats = {
        (r["category"] or "Diğer"): r["c"]
        for r in con.execute("SELECT category, COUNT(*) c FROM projects GROUP BY category")
    }
    return {
        "files": total["c"],
        "bytes": total["b"],
        "kinds": kinds,
        "languages": langs,
        "categories": cats,
        "scanned_at": db.meta_get(con, "last_scan"),
        "db_bytes": db.DB_PATH.stat().st_size if db.DB_PATH.exists() else 0,
    }


# ------------------------------------------------------------------ handler

class Handler(BaseHTTPRequestHandler):
    server_version = "hikarus-map"

    def log_message(self, fmt, *args):  # keep the terminal quiet
        return

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def do_GET(self) -> None:
        url = urlparse(self.path)
        qs = parse_qs(url.query)
        con = db.connect()
        try:
            if url.path in ("/", "/index.html"):
                self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif url.path == "/api/map":
                self._json(map_payload(con))
            elif url.path == "/api/project":
                pid = (qs.get("id") or ["0"])[0]
                payload = project_payload(con, int(pid)) if pid.isdigit() else None
                self._json(payload or {"error": "proje yok"}, 200 if payload else 404)
            elif url.path == "/api/search":
                query = (qs.get("q") or [""])[0].strip()
                self._json(search_payload(con, query) if query else {"query": "", "projects": [], "files": []})
            elif url.path == "/api/recent":
                days = int((qs.get("days") or ["14"])[0] or 14)
                self._json(recent_payload(con, days))
            elif url.path == "/api/stats":
                self._json(stats_payload(con))
            elif url.path.startswith("/docs/"):
                name = url.path.split("/", 2)[2]
                target = (db.HOME / "docs" / name).resolve()
                root = (db.HOME / "docs").resolve()
                if target.suffix == ".md" and root in target.parents and target.is_file():
                    self._send(200, target.read_bytes(), "text/markdown; charset=utf-8")
                else:
                    self._send(404, b"dokuman yok", "text/plain; charset=utf-8")
            elif url.path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
            else:
                self._send(404, b"yok", "text/plain; charset=utf-8")
        except Exception as exc:  # keep the UI alive on a bad index
            self._json({"error": str(exc)}, 500)
        finally:
            con.close()

    def do_POST(self) -> None:
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if url.path != "/api/scan":
            self._json({"error": "yok"}, 404)
            return
        if not _scan_lock.acquire(blocking=False):
            self._json({"error": "tarama zaten çalışıyor"}, 409)
            return
        try:
            stats = scanner.scan()
            self._json(stats)
        except Exception as exc:
            self._json({"error": str(exc)}, 500)
        finally:
            _scan_lock.release()


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> int:
    if not db.DB_PATH.exists():
        print("indeks yok — önce: hikarus-map scan")
        return 1
    httpd = None
    for candidate in range(port, port + 10):
        try:
            httpd = ThreadingHTTPServer((host, candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    if httpd is None:
        print(f"port {host}:{port} kullanılamıyor")
        return 1
    url = f"http://{host}:{port}/"
    print(f"hikarus-map arayüzü: {url}  (durdurmak için Ctrl+C)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nkapatıldı")
    finally:
        httpd.server_close()
    return 0


HTML = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>hikarus-map</title>
<style>
  :root {
    --bg: #0e1013; --panel: #15181d; --line: #23272f; --text: #e6e8ec;
    --muted: #8a92a0; --accent: #ffb454; --accent-dim: #3a2e1c; --ok: #7ee787;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font: 13px/1.5 ui-monospace, "Cascadia Mono", Consolas, monospace;
    height: 100vh; display: flex; flex-direction: column; overflow: hidden;
  }
  header {
    display: flex; align-items: center; gap: 14px; padding: 10px 16px;
    border-bottom: 1px solid var(--line); background: var(--panel); flex: none;
  }
  .brand { color: var(--accent); font-weight: 700; letter-spacing: .5px; }
  .meta { color: var(--muted); flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  button {
    background: #1b1f26; color: var(--text); border: 1px solid var(--line);
    border-radius: 6px; padding: 5px 11px; cursor: pointer; font: inherit;
  }
  button:hover { border-color: var(--accent); color: var(--accent); }
  main { display: flex; flex: 1; min-height: 0; }
  aside {
    width: 360px; flex: none; border-right: 1px solid var(--line);
    display: flex; flex-direction: column; min-height: 0; background: #101317;
  }
  #q {
    margin: 10px; padding: 8px 10px; background: #0b0d10; color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; outline: none;
  }
  #q:focus { border-color: var(--accent); }
  .chips { display: flex; flex-wrap: wrap; gap: 5px; padding: 0 10px 8px; }
  .chip {
    padding: 2px 8px; border: 1px solid var(--line); border-radius: 99px;
    color: var(--muted); cursor: pointer; font-size: 11px;
  }
  .chip.on { border-color: var(--accent); color: var(--accent); background: var(--accent-dim); }
  .list { overflow: auto; flex: 1; padding-bottom: 20px; }
  .item { padding: 8px 12px; border-bottom: 1px solid #191d23; cursor: pointer; }
  .item:hover { background: #171b21; }
  .item.sel { background: #1d222a; box-shadow: inset 2px 0 0 var(--accent); }
  .row1 { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
  .nm { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cat { color: var(--muted); font-size: 10.5px; flex: none; }
  .row2 { color: var(--muted); font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .detail { flex: 1; overflow: auto; padding: 20px 26px; min-width: 0; }
  h1 { font-size: 21px; margin: 0 0 4px; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .09em; color: var(--muted); margin: 26px 0 8px; }
  .path { color: var(--muted); word-break: break-all; margin-bottom: 12px; }
  .tags { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
  .tag { border: 1px solid var(--line); border-radius: 5px; padding: 1px 7px; font-size: 11px; color: #b6bdc9; }
  .tag.acc { border-color: #4b3a22; color: var(--accent); background: var(--accent-dim); }
  .summary { color: #c9ced8; max-width: 76ch; }
  .stats { display: flex; gap: 22px; flex-wrap: wrap; margin-top: 14px; }
  .stat b { display: block; font-size: 16px; color: var(--accent); }
  .stat span { color: var(--muted); font-size: 11px; }
  table { border-collapse: collapse; width: 100%; font-size: 12px; }
  td { padding: 3px 8px 3px 0; border-bottom: 1px solid #191d23; white-space: nowrap; }
  td.pth { white-space: normal; word-break: break-all; color: #c3c9d4; }
  td.n { color: var(--muted); text-align: right; }
  .linkrow { display: flex; gap: 10px; padding: 3px 0; }
  .rel { color: var(--muted); min-width: 118px; font-size: 11px; }
  .linkrow a { color: #9ecbff; text-decoration: none; cursor: pointer; }
  .linkrow a:hover { text-decoration: underline; }
  .muted { color: var(--muted); }
  .empty { color: var(--muted); }
  .note { display: flex; gap: 12px; padding: 3px 0; font-size: 12px; }
  .note .p { color: #c3c9d4; min-width: 46ch; }
  .note .s { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #toast {
    position: fixed; right: 16px; bottom: 16px; padding: 8px 14px; border-radius: 6px;
    background: #1d222a; border: 1px solid var(--line); opacity: 0; transition: opacity .2s;
    pointer-events: none;
  }
  #toast.on { opacity: 1; }
  .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 26px; }
</style>
</head>
<body>
<header>
  <div class="brand">hikarus-map</div>
  <div class="meta" id="meta">yükleniyor…</div>
  <button id="rescan" title="indeksi güncelle">tara</button>
</header>
<main>
  <aside>
    <input id="q" placeholder="proje, dosya, not ara…" autocomplete="off">
    <div class="chips" id="cats"></div>
    <div class="list" id="list"></div>
  </aside>
  <section class="detail" id="detail"></section>
</main>
<div id="toast"></div>
<script>
const $ = (s) => document.querySelector(s);
let MAP = null, SEL = null, CAT = "", Q = "", HOME = "", SEARCH = null, timer = null;

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const num = (n) => (n ?? 0).toLocaleString("tr-TR");
const short = (p) => (HOME && p && p.startsWith(HOME)) ? "~" + p.slice(HOME.length) : (p || "");
const size = (n) => {
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, v = n || 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return (i === 0 ? v : v.toFixed(1)) + " " + u[i];
};
const ago = (ts) => {
  if (!ts) return "?";
  const d = Math.max(0, Date.now() / 1000 - ts);
  if (d < 90) return Math.round(d) + "s";
  if (d < 5400) return Math.round(d / 60) + "dk";
  if (d < 172800) return Math.round(d / 3600) + "sa";
  return Math.round(d / 86400) + "g";
};
const tail = (p, n = 3) => short(p).split("/").slice(-n).join("/");
const toast = (msg) => { const t = $("#toast"); t.textContent = msg; t.classList.add("on"); setTimeout(() => t.classList.remove("on"), 2200); };

async function api(url, opts) { return (await fetch(url, opts)).json(); }

async function load(keep) {
  MAP = await api("/api/map");
  HOME = MAP.home;
  $("#meta").textContent = `${num(MAP.projects.length)} proje · ${num(MAP.files)} dosya · ` +
    `${MAP.roots.map(short).join(", ")} · ${MAP.scanned_at ? new Date(MAP.scanned_at * 1000).toLocaleString("tr-TR") : "hiç taranmadı"}`;
  renderCats();
  renderList();
  if (keep && SEL) show(SEL); else overview();
  document.title = "hikarus-map · " + num(MAP.projects.length) + " proje";
}

function renderCats() {
  const cats = Object.entries(MAP.categories).sort((a, b) => b[1] - a[1]);
  $("#cats").innerHTML = [`<div class="chip ${CAT ? "" : "on"}" data-cat="">tümü ${MAP.projects.length}</div>`]
    .concat(cats.map(([c, n]) => `<div class="chip ${CAT === c ? "on" : ""}" data-cat="${esc(c)}">${esc(c)} ${n}</div>`))
    .join("");
}

function filtered() {
  const q = Q.toLowerCase();
  return MAP.projects.filter(p => (!CAT || (p.category || "Diğer") === CAT) &&
    (!q || (p.name + " " + p.path + " " + (p.stack || []).join(" ") + " " + (p.summary || "")).toLowerCase().includes(q)));
}

function renderList() {
  const items = filtered().sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  let html = items.map(p => `
    <div class="item ${SEL === p.id ? "sel" : ""}" data-id="${p.id}">
      <div class="row1"><span class="nm">${esc(p.name)}</span><span class="cat">${esc(p.category || "")}</span></div>
      <div class="row2">${esc(tail(p.path, 2))} · ${num(p.files)}f ${num(p.code_lines)}L · ${ago(p.mtime)}</div>
    </div>`).join("");
  if (!items.length) html = `<div class="item empty">eşleşen proje yok</div>`;
  if (SEARCH && SEARCH.files && SEARCH.files.length) {
    html += `<div class="item" style="background:#12161b;color:var(--muted)">dosyalar (${SEARCH.files.length})</div>`;
    html += SEARCH.files.map(f => `<div class="item" data-file="${esc(f.path)}">
      <div class="row1"><span class="nm">${esc(f.name)}</span><span class="cat">${esc(f.kind)}</span></div>
      <div class="row2">${esc(short(f.path))}</div></div>`).join("");
  }
  $("#list").innerHTML = html;
}

async function show(id) {
  SEL = id;
  renderList();
  const p = await api("/api/project?id=" + id);
  if (p.error) { overview(); return; }
  const stack = (p.stack || []).map(s => `<span class="tag acc">${esc(s)}</span>`).join("");
  const tags = (p.tags || []).filter(t => !(p.stack || []).includes(t)).map(t => `<span class="tag">${esc(t)}</span>`).join("");
  const files = (p.file_list || []).slice(0, 80).map(f => `
    <tr><td class="pth">${esc(short(f.path))}</td><td class="n">${esc(f.kind)}</td>
    <td class="n">${f.lines ? num(f.lines) + "L" : ""}</td><td class="n">${ago(f.mtime)}</td></tr>`).join("");
  const links = (p.links || []).map(l => `<div class="linkrow"><span class="rel">${esc(l.rel)}</span>` +
    (l.target && l.target.kind === "project"
      ? `<a data-id="${l.target.id}">${esc(l.label)}</a>`
      : `<span class="muted">${esc(l.label)}</span>`) + `</div>`).join("");
  $("#detail").innerHTML = `
    <h1>${esc(p.name)}</h1>
    <div class="path">${esc(short(p.path))}${p.git ? " · " + esc(p.git.remote || "") + " @" + esc(p.git.branch || "") : ""}
      ${p.doc ? ` · <a style="color:#9ecbff" href="${p.doc}" target="_blank">doküman ↗</a>` : ""}</div>
    <div class="tags">${stack}${tags}</div>
    ${p.summary ? `<div class="summary">${esc(p.summary)}</div>` : ""}
    <div class="stats">
      <div class="stat"><b>${num(p.files)}</b><span>dosya</span></div>
      <div class="stat"><b>${num(p.code_lines)}</b><span>satır kod</span></div>
      <div class="stat"><b>${size(p.bytes)}</b><span>boyut</span></div>
      <div class="stat"><b>${ago(p.mtime)}</b><span>son değişim</span></div>
      <div class="stat"><b>${esc(p.category || "-")}</b><span>kategori</span></div>
    </div>
    ${files ? `<h2>dosyalar</h2><table>${files}</table>` : ""}
    ${links ? `<h2>bağlar</h2>${links}` : ""}`;
  $("#detail").scrollTop = 0;
}

function overview() {
  SEL = null;
  renderList();
  const cats = Object.entries(MAP.categories).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...cats.map(c => c[1]), 1);
  const bars = cats.map(([c, n]) => `
    <div style="display:flex;align-items:center;gap:10px;margin:3px 0">
      <span style="width:100px;color:var(--muted)">${esc(c)}</span>
      <div style="height:9px;width:${Math.round(n / max * 46)}%;background:var(--accent);opacity:.75;border-radius:2px"></div>
      <span class="muted">${n}</span></div>`).join("");
  const kinds = Object.entries(MAP.kinds).sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `<span class="tag">${esc(k)} ${num(n)}</span>`).join("");
  const notes = (MAP.notes || []).slice(0, 14).map(n => `
    <div class="note"><span class="p">${esc(short(n.path))}</span><span class="s">${esc(n.summary || "")}</span></div>`).join("");
  $("#detail").innerHTML = `
    <h1>hikarus-map</h1>
    <div class="path">bu makinedeki projeler, dosyalar, notlar ve bağları — soldan seç</div>
    <div class="cols">
      <div><h2>kategoriler</h2>${bars}</div>
      <div><h2>dosya türleri</h2><div class="tags">${kinds}</div></div>
    </div>
    <h2>notlar</h2>${notes || '<div class="empty">not bulunamadı</div>'}`;
  $("#detail").scrollTop = 0;
}

$("#q").addEventListener("input", (e) => {
  Q = e.target.value.trim();
  renderList();
  clearTimeout(timer);
  if (Q.length < 2) { SEARCH = null; renderList(); return; }
  timer = setTimeout(async () => {
    SEARCH = await api("/api/search?q=" + encodeURIComponent(Q));
    renderList();
  }, 250);
});

$("#cats").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  CAT = chip.dataset.cat;
  renderCats(); renderList();
});

$("#list").addEventListener("click", (e) => {
  const item = e.target.closest("[data-id],[data-file]");
  if (!item) return;
  if (item.dataset.id) show(Number(item.dataset.id));
  else if (item.dataset.file) {
    const f = (SEARCH.files || []).find(x => x.path === item.dataset.file);
    toast(short(f.path));
  }
});

$("#detail").addEventListener("click", (e) => {
  const a = e.target.closest("a[data-id]");
  if (a) show(Number(a.dataset.id));
});

$("#rescan").addEventListener("click", async () => {
  const btn = $("#rescan");
  btn.disabled = true; btn.textContent = "tarıyor…";
  try {
    const s = await api("/api/scan", { method: "POST" });
    toast(s.error ? s.error : `${num(s.seen)} dosya · ${s.projects} proje · ${s.links} bağ`);
    await load(true);
  } finally { btn.disabled = false; btn.textContent = "tara"; }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { $("#q").value = ""; Q = ""; SEARCH = null; CAT = ""; renderCats(); overview(); }
  if (e.key === "/" && document.activeElement !== $("#q")) { e.preventDefault(); $("#q").focus(); }
});

load();
</script>
</body>
</html>
"""
