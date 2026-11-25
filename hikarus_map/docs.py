"""Generate markdown documentation for every indexed project."""

from __future__ import annotations

import re
import time
from pathlib import Path

from . import db, render, scan as scanner

SKIP_DESC_LINES = ("![", "[![", "<img", "<p align", "---", "===", "<h1", "<div")
GENERATED_PARTS = {"generated", "dist", "build", "vendor", "node_modules", "__pycache__",
                   "coverage", "migrations", "generated-code"}
GENERATED_SUFFIXES = (".min.js", ".min.css", ".d.ts", "-lock.json", ".map")


def is_generated(path: str) -> bool:
    low = path.lower()
    parts = low.split("/")
    generated = any(p in GENERATED_PARTS or p.startswith(("dist-", "build-", "generated")) for p in parts)
    return generated or low.endswith(GENERATED_SUFFIXES)


def slug(name: str, pid: int) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("ı", "i").replace("ş", "s")
                  .replace("ğ", "g").replace("ü", "u").replace("ö", "o").replace("ç", "c")).strip("-")
    return f"{base or 'proje'}-{pid}.md"


def _clean(line: str) -> str:
    line = re.sub(r"<[^>]+>", "", line)
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
    return line.strip().lstrip("#").strip()


def read_description(project_path: str) -> str:
    """First real paragraphs of the project README (fallback: manifest description)."""
    root = Path(project_path)
    for name in scanner.DESC_FILES:
        candidate = root / name
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")[:8000]
        except OSError:
            continue
        blocks, current = [], []
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                if current:
                    blocks.append(" ".join(current))
                    current = []
                continue
            if line.startswith(SKIP_DESC_LINES) or "shields.io" in line or "badge" in line.lower():
                continue
            if line.startswith(("```", "    ")):
                break
            if line.startswith("#") and blocks:
                break
            cleaned = _clean(line)
            if cleaned and len(cleaned) > 12:
                current.append(cleaned)
            if len(" ".join(current)) > 700:
                break
        if current:
            blocks.append(" ".join(current))
        desc = "\n\n".join(b for b in blocks if len(b) > 25)[:1200].strip()
        if desc:
            return desc
    return ""


def project_doc(con, p, home: str) -> str:
    path = db.display_path(p["path"])
    stack = db.jloads(p["stack"])
    lines = [f"# {p['name']}", ""]

    description = read_description(p["path"]) or p["summary"] or ""
    if description:
        lines += [description, ""]

    meta = [
        ("Kategori", p["category"] or "-"),
        ("Stack", ", ".join(stack) or "-"),
        ("Yol", f"`{path}`"),
        ("Boyut", f"{render.num(p['files'])} dosya · {render.num(p['code_lines'] or 0)} satır kod "
                  f"· {_bytes(p['bytes'] or 0)}"),
        ("Son değişim", f"{render.ago(p['last_mtime'])} önce"),
    ]
    if p["git_remote"] or p["git_branch"]:
        meta.append(("Git", f"{p['git_remote'] or ''} `{p['git_branch'] or ''}`".strip()))
    lines += ["| | |", "|---|---|"]
    lines += [f"| **{k}** | {v} |" for k, v in meta]
    lines.append("")

    files = [
        f
        for f in con.execute(
            "SELECT path, kind, lang, lines, mtime FROM files WHERE project_id = ? "
            "ORDER BY (kind='code') DESC, lines DESC LIMIT 60",
            (p["id"],),
        )
        if not is_generated(f["path"])
    ][:10]
    if files:
        lines += ["## Öne çıkan dosyalar", ""]
        for f in files:
            rel = f["path"][len(p["path"]) + 1:] if f["path"].startswith(p["path"]) else f["path"]
            extra = " · ".join(
                x for x in (f"{f['lang']}" if f["lang"] else "",
                            f"{render.num(f['lines'] or 0)}L" if f["lines"] else "",
                            f"{render.ago(f['mtime'])} önce") if x
            )
            lines.append(f"- `{rel}` — {extra}")
        lines.append("")

    links = con.execute(
        "SELECT rel, CASE WHEN src = ? THEN dst ELSE src END other FROM links WHERE src = ? OR dst = ?",
        (f"project:{p['id']}", f"project:{p['id']}", f"project:{p['id']}"),
    ).fetchall()
    grouped: dict[str, list[str]] = {}
    for link in links:
        other = link["other"]
        if other.startswith("project:"):
            row = con.execute("SELECT name FROM projects WHERE id = ?", (int(other.split(":")[1]),)).fetchone()
            label = row["name"] if row else other
        elif other.startswith("file:"):
            row = con.execute("SELECT path FROM files WHERE id = ?", (int(other.split(":")[1]),)).fetchone()
            label = f"`{db.display_path(row['path'])}`" if row else other
        else:
            label = other
        bucket = grouped.setdefault(link["rel"], [])
        if label not in bucket:
            bucket.append(label)
    if grouped:
        lines += ["## Bağlar", ""]
        for rel, labels in grouped.items():
            lines.append(f"- **{rel}** → {', '.join(labels[:12])}")
        lines.append("")

    notes = con.execute(
        "SELECT path, summary FROM files WHERE project_id = ? AND kind IN ('note', 'doc') "
        "ORDER BY mtime DESC LIMIT 6",
        (p["id"],),
    ).fetchall()
    if notes:
        lines += ["## Bu projedeki notlar", ""]
        for n in notes:
            summary = f" — {n['summary']}" if n["summary"] else ""
            lines.append(f"- `{db.display_path(n['path'])}`{summary}")
        lines.append("")

    lines.append(f"<sub>hikarus-map tarafından üretildi · {time.strftime('%Y-%m-%d %H:%M')}</sub>")
    lines.append("")
    return "\n".join(lines)


def _bytes(n: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value, i = float(n), 0
    while value >= 1024 and i < len(units) - 1:
        value /= 1024
        i += 1
    return f"{value:.0f} {units[i]}" if i == 0 else f"{value:.1f} {units[i]}"


def index_doc(projects, generated: dict[int, str], total_files: int) -> str:
    out = [
        "# Projeler",
        "",
        f"Bu makinede {len(projects)} proje, {render.num(total_files)} dosya indekslendi. "
        f"Kaynak: `hikarus-map scan` · üretim: {time.strftime('%Y-%m-%d %H:%M')}",
        "",
    ]
    by_cat: dict[str, list] = {}
    for p in projects:
        by_cat.setdefault(p["category"] or "Diğer", []).append(p)
    for cat in sorted(by_cat, key=lambda c: -len(by_cat[c])):
        out += [f"## {cat} ({len(by_cat[cat])})", "",
                "| Proje | Stack | Dosya | Satır | Son değişim | Açıklama |",
                "|---|---|---|---|---|---|"]
        for p in sorted(by_cat[cat], key=lambda x: -(x["code_lines"] or 0)):
            stack = ", ".join(db.jloads(p["stack"])[:3]) or "-"
            summary = (p["summary"] or "").replace("|", "/")[:90]
            doc = generated.get(p["id"])
            name = f"[{p['name']}]({doc})" if doc else p["name"]
            name += f"<br><sub>{db.display_path(p['path'])}</sub>"
            out.append(
                f"| {name} | {stack} | {render.num(p['files'])} | "
                f"{render.num(p['code_lines'] or 0)} | {render.ago(p['last_mtime'])} | {summary} |"
            )
        out.append("")
    return "\n".join(out)


def write_docs(con, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    projects = con.execute("SELECT * FROM projects ORDER BY category, last_mtime DESC").fetchall()
    generated: dict[int, str] = {}
    for p in projects:
        filename = slug(p["name"], p["id"])
        (out_dir / filename).write_text(project_doc(con, p, str(Path.home())), encoding="utf-8")
        generated[p["id"]] = filename
    total = con.execute("SELECT COUNT(*) c FROM files").fetchone()["c"]
    (out_dir / "INDEX.md").write_text(index_doc(projects, generated, total), encoding="utf-8")
    return {"out": str(out_dir), "projects": len(projects), "files": len(generated) + 1}
