"""Text renderers. Brief output is optimized for LLM context (short, prefix-coded)."""

from __future__ import annotations

import time
from pathlib import Path

from . import db


def ago(ts: float | None) -> str:
    if not ts:
        return "?"
    delta = max(0.0, time.time() - ts)
    for limit, unit, div in ((90, "s", 1), (5400, "m", 60), (172800, "h", 3600), (None, "d", 86400)):
        if limit is None or delta < limit:
            return f"{int(delta / div)}{unit}"
    return "?"


def num(n: int | None) -> str:
    return f"{n:,}".replace(",", ".")


def short(path: str) -> str:
    return db.display_path(path)


def fit(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def fit_path(path: str, width: int) -> str:
    """Shorten from the middle so the last folder (the one that identifies it) survives."""
    p = short(path)
    if len(p) <= width:
        return p
    parts = p.split("/")
    for i in range(2, len(parts) + 1):
        candidate = "…/" + "/".join(parts[-i:])
        if len(candidate) > width:
            break
        p = candidate
    return fit(p, width)


def project_line(p) -> str:
    bits = [b for b in (p["stack"] and ", ".join(db.jloads(p["stack"])[:3]),) if b]
    return bits[0] if bits else "-"


def map_text(con, roots: list[str]) -> str:
    projects = con.execute(
        "SELECT * FROM projects ORDER BY category, last_mtime DESC"
    ).fetchall()
    totals = con.execute(
        """SELECT COUNT(*) files, COALESCE(SUM(size),0) bytes FROM files"""
    ).fetchone()
    kinds = {r["kind"]: r["c"] for r in con.execute("SELECT kind, COUNT(*) c FROM files GROUP BY kind")}
    last = db.meta_get(con, "last_scan")
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(last))) if last else "hiç"

    out = [
        f"HIKARUS-MAP · tarama {when} · {num(totals['files'])} dosya · {num(len(projects))} proje"
        f" · kökler: {', '.join(short(r) for r in roots) or '—'}",
        f"türler: " + " · ".join(f"{k} {num(v)}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])),
        "",
        "PROJELER",
    ]
    current = None
    for p in projects:
        if p["category"] != current:
            current = p["category"]
            out.append(f"  [{current}]")
        summary = (p["summary"] or "")[:60]
        out.append(
            f"    {fit(p['name'], 26):26} {fit_path(p['path'], 52):52} "
            f"{fit(project_line(p), 22):22} {p['files']:>4}f {num(p['code_lines'] or 0):>7}L  "
            f"{ago(p['last_mtime']):>4}  {fit(summary, 52)}"
        )
    notes = con.execute(
        "SELECT name, path, summary FROM files WHERE kind='note' ORDER BY mtime DESC LIMIT 25"
    ).fetchall()
    if notes:
        out.append("")
        out.append(f"NOTLAR ({len(notes)} gösteriliyor)")
        for n in notes:
            out.append(f"    {fit_path(n['path'], 72):72} {fit(n['summary'] or '', 60)}")
    orphan = con.execute(
        "SELECT COUNT(*) c FROM files WHERE project_id IS NULL AND kind IN ('code','config')"
    ).fetchone()["c"]
    out.append("")
    out.append(f"proje dışı kod/config dosyası: {num(orphan)}  ·  hikarus-map: ~/.hikarus-map/index.db")
    return "\n".join(out)


def brief_text(con, roots: list[str], budget_tokens: int = 3000) -> str:
    """Compact, prefix-coded snapshot for an agent: P=project, N=note, R=recent, L=link."""
    limit_chars = max(800, budget_tokens * 4)
    last = db.meta_get(con, "last_scan")
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(last))) if last else "?"
    total = con.execute("SELECT COUNT(*) c FROM files").fetchone()["c"]
    lines = [
        f"# HIKARUS-MAP {when} · {num(total)} dosya · kökler: {', '.join(short(r) for r in roots)}",
        "# P=<proje> ad | kategori | yol | stack | dosya/satır | özet | son-değişim",
    ]

    projects = con.execute("SELECT * FROM projects ORDER BY last_mtime DESC").fetchall()
    by_cat: dict[str, list] = {}
    for p in projects:
        by_cat.setdefault(p["category"] or "Diğer", []).append(p)
    for cat, items in by_cat.items():
        lines.append(f"## {cat} ({len(items)})")
        for p in items:
            stack = ",".join(db.jloads(p["stack"])[:4]) or "-"
            lines.append(
                f"P {p['name']} | {cat} | {short(p['path'])} | {stack} | "
                f"{p['files']}f/{p['code_lines'] or 0}L | {(p['summary'] or '')[:70]} | {ago(p['last_mtime'])}"
            )

    notes = con.execute(
        "SELECT name, path, summary FROM files WHERE kind='note' ORDER BY mtime DESC LIMIT 40"
    ).fetchall()
    if notes:
        lines.append(f"## Notlar ({len(notes)})")
        for n in notes:
            lines.append(f"N {short(n['path'])} | {(n['summary'] or '')[:70]}")

    recent = con.execute(
        "SELECT path, kind, lines, mtime FROM files WHERE project_id IS NULL AND kind IN ('code','config') "
        "ORDER BY mtime DESC LIMIT 15"
    ).fetchall()
    if recent:
        lines.append("## Proje dışı son değişenler")
        for r in recent:
            lines.append(f"R {short(r['path'])} | {r['kind']} | {r['lines'] or 0}L | {ago(r['mtime'])}")

    links = con.execute(
        """SELECT l.src, l.dst, l.rel, l.weight, a.name an, b.name bn
           FROM links l
           LEFT JOIN projects a ON l.src = 'project:' || a.id
           LEFT JOIN projects b ON l.dst = 'project:' || b.id
           WHERE l.rel IN ('shares-stack', 'duplicate-of') AND l.src < l.dst
           ORDER BY l.rel, l.weight DESC LIMIT 15"""
    ).fetchall()
    if links:
        lines.append("## Bağlar (~ ortak stack · = aynı projenin kopyası)")
        for l in links:
            mark = "~" if l["rel"] == "shares-stack" else "="
            lines.append(f"L {l['an']} {mark} {l['bn']}")

    text = "\n".join(lines)
    if len(text) > limit_chars:
        text = text[:limit_chars].rsplit("\n", 1)[0] + f"\n… kırpıldı ({len(lines)} satırın ~{int(limit_chars/60)} kadarı)"
    return text


def show_text(con, target: str) -> str:
    proj = con.execute(
        "SELECT * FROM projects WHERE name = ? COLLATE NOCASE OR path LIKE ? OR path LIKE ? LIMIT 1",
        (target, f"%{target}%", f"%/{target}%"),
    ).fetchone()
    if proj:
        out = [
            f"{proj['name']}  [{proj['category']}]",
            f"yol        {proj['path']}",
            f"stack      {', '.join(db.jloads(proj['stack'])) or '-'}",
            f"etiketler  {', '.join(db.jloads(proj['tags'])) or '-'}",
            f"özet       {proj['summary'] or '-'}",
            f"boyut      {proj['files']} dosya · {num(proj['code_lines'] or 0)} satır kod"
            f" · {num(proj['bytes'] or 0)} bayt · son değişim {ago(proj['last_mtime'])}",
        ]
        if proj["git_remote"]:
            out.append(f"git        {proj['git_remote']} ({proj['git_branch'] or '-'})")
        out.append("")
        out.append("DOSYALAR (en büyük kod dosyaları)")
        for r in con.execute(
            "SELECT path, lines, kind, mtime FROM files WHERE project_id = ? AND kind='code' "
            "ORDER BY lines DESC LIMIT 12", (proj["id"],)
        ):
            out.append(f"  {short(r['path'])[:66]:66} {r['lines'] or 0:>6}L  {ago(r['mtime'])}")
        notes = con.execute(
            "SELECT path, summary FROM files WHERE project_id = ? AND kind IN ('note','doc') "
            "ORDER BY mtime DESC LIMIT 8", (proj["id"],)
        ).fetchall()
        if notes:
            out.append("BELGELER")
            for n in notes:
                out.append(f"  {short(n['path'])[:66]:66} {(n['summary'] or '')[:50]}")
        me = f"project:{proj['id']}"
        rel = con.execute(
            """SELECT rel, weight, CASE WHEN src = ? THEN dst ELSE src END AS other
               FROM links WHERE src = ? OR dst = ? LIMIT 40""",
            (me, me, me),
        ).fetchall()
        if rel:
            out.append("BAĞLAR")
            seen = set()
            for r in rel:
                label = r["other"]
                if label.startswith("project:"):
                    row = con.execute("SELECT name FROM projects WHERE id = ?",
                                      (int(label.split(":", 1)[1]),)).fetchone()
                    label = row["name"] if row else label
                elif label.startswith("file:"):
                    row = con.execute("SELECT path FROM files WHERE id = ?",
                                      (int(label.split(":", 1)[1]),)).fetchone()
                    label = short(row["path"]) if row else label
                key = (r["rel"], label)
                if key in seen:
                    continue
                seen.add(key)
                out.append(f"  {r['rel']:<14} {label}")
        return "\n".join(out)

    rows = con.execute(
        """SELECT f.*, p.name pname FROM files f LEFT JOIN projects p ON f.project_id = p.id
           WHERE f.path LIKE ? ORDER BY f.mtime DESC LIMIT 15""",
        (f"%{target}%",),
    ).fetchall()
    if not rows:
        return f"bulunamadı: {target}"
    out = [f"DOSYALAR (~ ile eşleşen)"]
    for r in rows:
        out.append(
            f"  {short(r['path'])[:72]:72} {r['kind']:<7} {(r['lines'] or 0):>6}L "
            f"{ago(r['mtime']):>4}  {('[' + r['pname'] + ']') if r['pname'] else ''}"
        )
    return "\n".join(out)
