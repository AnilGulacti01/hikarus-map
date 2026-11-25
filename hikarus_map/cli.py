"""hikarus-map CLI — one map of every project, document, code file and note on this machine."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import db, render, scan as scanner
from .db import file_row, project_row


def out_json(payload) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def roots_from_db(con) -> list[str]:
    return db.jloads(db.meta_get(con, "roots")) or db.load_config().get("roots", [str(Path.home())])


# ---------------------------------------------------------------- commands

def cmd_scan(args) -> int:
    roots = [Path(r) for r in args.root] if getattr(args, "root", None) else None
    if roots:
        cfg = db.load_config()
        cfg["roots"] = sorted({*cfg.get("roots", [str(Path.home())]), *(str(r) for r in roots)})
        db.save_config(cfg)
    stats = scanner.scan(roots=roots, full=args.full)
    if args.json:
        out_json(stats)
        return 0
    print(
        f"tarandı: {stats['seen']} dosya · yeni {stats['added']} · güncel {stats['updated']} "
        f"· silinen {stats['removed']} · {stats['projects']} proje · {stats['links']} bağ"
    )
    print(f"kökler: {', '.join(stats['roots'])}")
    print(f"indeks: {db.DB_PATH}")
    if stats["seen"]:
        print("hikarus-map:", "hikarus-map map  ·  hikarus-map brief")
    return 0


def cmd_map(args) -> int:
    con = db.connect()
    roots = roots_from_db(con)
    if args.json:
        projects = con.execute("SELECT * FROM projects ORDER BY category, last_mtime DESC").fetchall()
        kinds = {r["kind"]: r["c"] for r in con.execute("SELECT kind, COUNT(*) c FROM files GROUP BY kind")}
        out_json({
            "scanned_at": db.meta_get(con, "last_scan"),
            "roots": roots,
            "files": con.execute("SELECT COUNT(*) c FROM files").fetchone()["c"],
            "kinds": kinds,
            "projects": [project_row(p) for p in projects],
            "notes": [file_row(r) for r in con.execute(
                "SELECT *, NULL pname FROM files WHERE kind='note' ORDER BY mtime DESC LIMIT 100")],
            "links": [dict(r) for r in con.execute("SELECT * FROM links LIMIT 500")],
        })
        return 0
    print(render.map_text(con, roots))
    return 0


def cmd_brief(args) -> int:
    con = db.connect()
    if args.json:
        out_json({
            "scanned_at": db.meta_get(con, "last_scan"),
            "projects": [
                {**project_row(p), "age_s": int(time.time() - (p["last_mtime"] or 0))}
                for p in con.execute("SELECT * FROM projects ORDER BY last_mtime DESC")
            ],
            "map": render.brief_text(con, roots_from_db(con), args.tokens),
        })
        return 0
    print(render.brief_text(con, roots_from_db(con), args.tokens))
    return 0


def cmd_find(args) -> int:
    con = db.connect()
    q = f"%{args.query}%"
    where = ["(f.name LIKE ? OR f.path LIKE ? OR f.summary LIKE ?)"]
    params: list = [q, q, q]
    if args.kind:
        where.append("f.kind = ?")
        params.append(args.kind)
    if args.lang:
        where.append("f.lang = ? COLLATE NOCASE")
        params.append(args.lang)
    if args.project:
        where.append("f.project_id IN (SELECT id FROM projects WHERE name LIKE ?)")
        params.append(f"%{args.project}%")
    sql = (
        f"SELECT f.*, p.name pname FROM files f LEFT JOIN projects p ON f.project_id = p.id "
        f"WHERE {' AND '.join(where)} ORDER BY f.mtime DESC LIMIT ?"
    )
    rows = con.execute(sql, (*params, args.limit)).fetchall()
    projs = con.execute(
        "SELECT * FROM projects WHERE name LIKE ? OR path LIKE ? OR summary LIKE ? "
        "OR tags LIKE ? ORDER BY last_mtime DESC LIMIT ?",
        (q, q, q, q, args.limit),
    ).fetchall()
    if args.json:
        out_json({"query": args.query, "projects": [project_row(p) for p in projs],
                  "files": [file_row(r) for r in rows]})
        return 0 if (rows or projs) else 1
    if not rows and not projs:
        print(f"sonuç yok: {args.query}")
        return 1
    if projs:
        print(f"PROJELER ({len(projs)})")
        for p in projs:
            print(f"  {p['name'][:28]:28} {db.display_path(p['path'])[:50]:50} "
                  f"{(p['summary'] or '')[:60]}")
    if rows:
        print(f"DOSYALAR ({len(rows)})")
        for r in rows:
            print(f"  {db.display_path(r['path'])[:74]:74} {r['kind']:<6} {(r['lines'] or 0):>6}L "
                  f"{render.ago(r['mtime']):>4}  {('[' + r['pname'] + ']') if r['pname'] else ''}")
    return 0


def cmd_show(args) -> int:
    con = db.connect()
    target = args.target
    proj = con.execute(
        "SELECT * FROM projects WHERE name = ? COLLATE NOCASE OR path = ? OR path LIKE ? LIMIT 1",
        (target, target, f"%/{target}"),
    ).fetchone()
    if args.json:
        if proj:
            payload = project_row(proj)
            payload["file_list"] = [file_row(r) for r in con.execute(
                "SELECT *, NULL pname FROM files WHERE project_id = ? ORDER BY kind, lines DESC LIMIT 200",
                (proj["id"],))]
            payload["related"] = [dict(r) for r in con.execute(
                "SELECT rel, weight, dst FROM links WHERE src = ? OR dst = ? LIMIT 50",
                (f"project:{proj['id']}", f"project:{proj['id']}"))]
            out_json(payload)
            return 0
        rows = con.execute(
            "SELECT f.*, p.name pname FROM files f LEFT JOIN projects p ON f.project_id = p.id "
            "WHERE f.path LIKE ? ORDER BY f.mtime DESC LIMIT 50", (f"%{target}%",)).fetchall()
        out_json({"query": target, "files": [file_row(r) for r in rows]})
        return 0 if rows else 1
    print(render.show_text(con, target))
    return 0


def cmd_projects(args) -> int:
    con = db.connect()
    where, params = ["1=1"], []
    if args.category:
        where.append("category LIKE ?")
        params.append(f"%{args.category}%")
    if args.stack:
        where.append("stack LIKE ?")
        params.append(f"%{args.stack}%")
    rows = con.execute(
        f"SELECT * FROM projects WHERE {' AND '.join(where)} ORDER BY last_mtime DESC", params
    ).fetchall()
    if args.json:
        out_json([project_row(p) for p in rows])
        return 0
    if not rows:
        print("proje yok — önce: hikarus-map scan")
        return 1
    print(f"{len(rows)} proje")
    for p in rows:
        print(f"  {p['name'][:26]:26} {p['category']:<10} {db.display_path(p['path'])[:46]:46} "
              f"{p['files']:>4}f {render.num(p['code_lines'] or 0):>7}L {render.ago(p['last_mtime']):>4}  "
              f"{(p['summary'] or '')[:50]}")
    return 0


def cmd_recent(args) -> int:
    con = db.connect()
    since = time.time() - args.days * 86400
    rows = con.execute(
        "SELECT f.*, p.name pname FROM files f LEFT JOIN projects p ON f.project_id = p.id "
        "WHERE f.mtime >= ? ORDER BY f.mtime DESC LIMIT ?", (since, args.limit)).fetchall()
    if args.json:
        out_json([file_row(r) for r in rows])
        return 0
    if not rows:
        print(f"son {args.days} günde değişen dosya yok")
        return 0
    for r in rows:
        print(f"  {db.display_path(r['path'])[:74]:74} {r['kind']:<6} {render.ago(r['mtime']):>4}  "
              f"{('[' + r['pname'] + ']') if r['pname'] else ''}")
    return 0


def cmd_stats(args) -> int:
    con = db.connect()
    kinds = {r["kind"]: r["c"] for r in con.execute("SELECT kind, COUNT(*) c FROM files GROUP BY kind")}
    langs = [(r["lang"], r["c"], r["lines"]) for r in con.execute(
        "SELECT lang, COUNT(*) c, COALESCE(SUM(lines),0) lines FROM files "
        "WHERE lang IS NOT NULL GROUP BY lang ORDER BY lines DESC LIMIT 12")]
    cats = [(r["category"], r["c"]) for r in con.execute(
        "SELECT category, COUNT(*) c FROM projects GROUP BY category ORDER BY c DESC")]
    total = con.execute("SELECT COUNT(*) c, COALESCE(SUM(size),0) b FROM files").fetchone()
    payload = {
        "files": total["c"],
        "bytes": total["b"],
        "kinds": kinds,
        "languages": [{"lang": l, "files": c, "lines": n} for l, c, n in langs],
        "categories": dict(cats),
        "scanned_at": db.meta_get(con, "last_scan"),
        "db_bytes": db.DB_PATH.stat().st_size if db.DB_PATH.exists() else 0,
        "roots": roots_from_db(con),
    }
    if args.json:
        out_json(payload)
        return 0
    print(f"dosya      {render.num(total['c'])} ({render.num(total['b'])} bayt)")
    print(f"türler     {', '.join(f'{k} {render.num(v)}' for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]))}")
    print(f"kategoriler {', '.join(f'{(k or "-")} {v}' for k, v in cats)}")
    print("diller")
    for lang, count, lines in langs:
        print(f"  {lang:<12} {count:>6} dosya {render.num(lines):>9} satır")
    print(f"indeks     {db.DB_PATH} ({render.num(payload['db_bytes'])} bayt)")
    return 0


def cmd_roots(args) -> int:
    cfg = db.load_config()
    roots = cfg.get("roots", [str(Path.home())])
    if args.add:
        p = str(Path(args.add).expanduser().resolve())
        if p not in roots:
            roots.append(p)
        cfg["roots"] = roots
        db.save_config(cfg)
        print(f"eklendi: {p} — tarama için: hikarus-map scan")
        return 0
    if args.remove:
        p = str(Path(args.remove).expanduser().resolve())
        cfg["roots"] = [r for r in roots if r != p]
        db.save_config(cfg)
        print(f"çıkarıldı: {p}")
        return 0
    for r in roots:
        print(r)
    return 0


def cmd_docs(args) -> int:
    from . import docs
    con = db.connect()
    out_dir = Path(args.out).expanduser() if args.out else db.HOME / "docs"
    result = docs.write_docs(con, out_dir)
    if args.json:
        out_json(result)
        return 0
    print(f"{result['projects']} proje dokümanı yazıldı: {result['out']}")
    print(f"özet tablo: {Path(result['out']) / 'INDEX.md'}")
    return 0


def cmd_serve(args) -> int:
    from . import web
    return web.serve(host=args.host, port=args.port, open_browser=not args.no_open)


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    ap = argparse.ArgumentParser(
        prog="hikarus-map",
        description="Projeleri, belgeleri, kodu ve notları makinenin tek haritasında indeksler.",
    )
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("scan", help="dizini tara ve indeksi güncelle (artımlı)")
    p.add_argument("--root", action="append", help="ek taranacak kök dizin (kalıcı olarak eklenir)")
    p.add_argument("--full", action="store_true", help="değişmemiş dosyaları da yeniden oku")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("map", help="tam harita (projeler, notlar, türler)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_map)

    p = sub.add_parser("brief", help="agent için kompakt harita (token dostu)")
    p.add_argument("--tokens", type=int, default=3000, help="yaklaşık token bütçesi")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_brief)

    p = sub.add_parser("find", help="dosya/proje ara (ad, yol, özet, etiket)")
    p.add_argument("query")
    p.add_argument("--kind", choices=["code", "doc", "note", "config", "media", "archive", "other"])
    p.add_argument("--lang")
    p.add_argument("--project", help="sadece bu projenin içinde ara")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("show", help="proje veya dosya detayı")
    p.add_argument("target")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("projects", help="projeleri listele")
    p.add_argument("--category")
    p.add_argument("--stack")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_projects)

    p = sub.add_parser("recent", help="son değişen dosyalar")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_recent)

    p = sub.add_parser("stats", help="indeks istatistikleri")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("docs", help="her proje için markdown dokümanı üret")
    p.add_argument("--out", help="çıktı klasörü (varsayılan: ~/.hikarus-map/docs)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_docs)

    p = sub.add_parser("serve", help="yerel web arayüzünü aç")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--no-open", action="store_true", help="tarayıcıyı otomatik açma")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("roots", help="taranan kök dizinler")
    p.add_argument("--add")
    p.add_argument("--remove")
    p.set_defaults(func=cmd_roots)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
