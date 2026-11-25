"""Harita scanner: walk the filesystem, classify files, find projects, build links."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import db

# ---------------------------------------------------------------- constants

DEFAULT_PRUNE = {
    # noise / system / duplicate trees
    "AppData", "Application Data", "Local Settings", "My Documents", "OneDrive",
    "NetHood", "PrintHood", "Recent", "SendTo", "Templates", "Start Menu",
    "Saved Games", "Contacts", "Searches", "Links", "Favorites", "$Recycle.Bin",
    "System Volume Information", "Windows", "Program Files", "Program Files (x86)",
    "ProgramData", "$WinREAgent", "$sysreset", "Recovery",
    # build output / vendored deps
    "node_modules", "bower_components", "jspm_packages", ".git", ".hg", ".svn",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    ".venv", "venv", "env", "site-packages", "htmlcov", "coverage",
    ".next", ".nuxt", ".svelte-kit", "dist", "build", "out", "target", "obj",
    ".gradle", ".idea", ".vs", ".cache", ".npm", ".yarn", ".pnpm-store",
    ".cargo", ".rustup", ".conda", "pkgs", ".ollama", ".hikarus-map",
    ".playwright", ".patchright", "curseforge", "curseforge-minecraft",
    "Marvel's Spider-Man 2", ".probe-profile",
}

SKIP_FILES = {
    "desktop.ini", "thumbs.db", ".ds_store", "ehthumbs.db", "iconcache.db",
}

CODE_LANG = {
    "py": "Python", "ipynb": "Jupyter", "js": "JavaScript", "mjs": "JavaScript",
    "cjs": "JavaScript", "jsx": "JavaScript", "ts": "TypeScript", "tsx": "TypeScript",
    "html": "HTML", "htm": "HTML", "css": "CSS", "scss": "SCSS", "sass": "SCSS",
    "less": "Less", "vue": "Vue", "svelte": "Svelte", "java": "Java", "kt": "Kotlin",
    "kts": "Kotlin", "swift": "Swift", "m": "Objective-C", "mm": "Objective-C",
    "c": "C", "h": "C", "cpp": "C++", "cxx": "C++", "hpp": "C++", "cc": "C++",
    "cs": "C#", "go": "Go", "rs": "Rust", "rb": "Ruby", "php": "PHP", "pl": "Perl",
    "lua": "Lua", "sh": "Shell", "bash": "Shell", "zsh": "Shell", "ps1": "PowerShell",
    "bat": "Batch", "cmd": "Batch", "sql": "SQL", "r": "R", "dart": "Dart",
    "ex": "Elixir", "exs": "Elixir", "scala": "Scala", "hs": "Haskell", "zig": "Zig",
    "nim": "Nim", "sol": "Solidity", "asm": "Assembly", "vbs": "VBScript",
}

DOC_EXTS = {"md", "markdown", "rst", "txt", "pdf", "docx", "doc", "odt", "rtf",
            "xlsx", "xls", "csv", "pptx", "ppt", "epub", "tex"}
NOTE_EXTS = {"md", "markdown", "rst", "txt"}
CONFIG_EXTS = {"json", "jsonc", "yaml", "yml", "toml", "ini", "cfg", "conf",
               "env", "xml", "lock", "properties", "gradle", "plist", "modelfile"}
ARCHIVE_EXTS = {"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso", "dmg", "tgz"}
MEDIA_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "bmp", "tiff",
              "mp4", "mkv", "avi", "mov", "webm", "mp3", "wav", "flac", "ogg", "m4a"}

# marker file -> stack label
STRONG_MARKERS = {
    "package.json": "Node.js",
    "pyproject.toml": "Python",
    "setup.py": "Python",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "pom.xml": "Java",
    "build.gradle": "Java",
    "build.gradle.kts": "Kotlin",
    "Gemfile": "Ruby",
    "composer.json": "PHP",
    "pubspec.yaml": "Flutter",
    "Podfile": "iOS",
    "Package.swift": "Swift",
    "mix.exs": "Elixir",
}
STRONG_SUFFIXES = {".sln": "C#", ".csproj": "C#", ".xcodeproj": "iOS", ".xcworkspace": "iOS"}
# markers that prove a folder is its own project (not just a module of the folder above it)
SELF_MARKERS = {".git", "package.json", "pyproject.toml", "setup.py", "Cargo.toml", "go.mod",
                "Podfile", "pubspec.yaml", "Package.swift", "composer.json", "Gemfile", "mix.exs"}
WEAK_MARKERS = {
    "requirements.txt": "Python",
    "Pipfile": "Python",
    "Makefile": "Make",
    "CMakeLists.txt": "CMake",
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker",
    "docker-compose.yaml": "Docker",
    "tsconfig.json": "TypeScript",
    "vite.config.ts": "Vite",
    "vite.config.js": "Vite",
}
DESC_FILES = ("README.md", "README.MD", "readme.md", "README.rst", "README.txt", "README")

NOISE_STEMS = {"license", "license-mit", "license-apache", "notice", "changelog",
              "copying", "authors", "contributing", "third_party_notices", "debug",
              "uidebug", "unins000"}
NOISE_PARTS = {"lib", "driver", "drivers", "res", "include", "vendor", "third_party"}
NOISE_TAGS = {"HTML", "CSS", "SCSS", "Less", "JSON", "Markdown"}

MAX_READ = 400_000
MAX_FILES = 600_000


# ---------------------------------------------------------------- helpers

def posix(p: Path) -> str:
    return p.as_posix()


def classify(ext: str, inside_project: bool) -> tuple[str, str | None]:
    """-> (kind, language)"""
    if ext in CODE_LANG:
        return "code", CODE_LANG[ext]
    if ext in NOTE_EXTS:
        return ("doc", None) if inside_project else ("note", None)
    if ext in DOC_EXTS:
        return "doc", None
    if ext in CONFIG_EXTS:
        return "config", None
    if ext in ARCHIVE_EXTS:
        return "archive", None
    if ext in MEDIA_EXTS:
        return "media", None
    return "other", None


def clean_line(line: str) -> str:
    line = line.strip()
    line = re.sub(r"^#{1,6}\s*", "", line)
    line = re.sub(r"^[-*+]\s+", "", line)
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)      # images
    line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)  # links
    line = re.sub(r"^```.*", "", line)
    line = re.sub(r"<[^>]{1,80}>", "", line)
    return " ".join(line.split())


def read_text(path: Path, limit: int = MAX_READ) -> str:
    try:
        with path.open("rb") as fh:
            raw = fh.read(limit)
    except OSError:
        return ""
    if b"\x00" in raw[:4096]:
        return ""
    return raw.decode("utf-8", errors="replace")


def summarize(path: Path, ext: str) -> tuple[str | None, int | None]:
    """First meaningful line of a text file + line count."""
    if ext not in (NOTE_EXTS | CONFIG_EXTS | {"pdf", "docx"}):
        return None, None
    if ext not in (NOTE_EXTS | CONFIG_EXTS):
        return None, None
    text = read_text(path)
    if not text:
        return None, None
    lines = text.count("\n") + 1
    for raw in text.splitlines()[:60]:
        line = clean_line(raw)
        if len(line) < 3:
            continue
        if line.startswith(("---", "===", "```", "|", "---")):
            continue
        low = line.lower()
        if low.startswith(("copyright", "permission is hereby", "licensed under", "all rights reserved",
                           "redistribution and use", "this program is free software", "bu yazılım")):
            continue
        return (line[:180] + ("…" if len(line) > 180 else "")), lines
    return None, lines


def parse_package_json(path: Path) -> dict:
    try:
        data = json.loads(read_text(path, 200_000) or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def detect_stack(root: Path, markers: list[str]) -> tuple[list[str], str | None]:
    stack: list[str] = []
    for m in markers:
        label = STRONG_MARKERS.get(m) or WEAK_MARKERS.get(m)
        if label:
            stack.append(label)
    summary = None

    pkg = root / "package.json"
    if pkg.is_file():
        data = parse_package_json(pkg)
        deps = {}
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            if isinstance(data.get(key), dict):
                deps.update(data[key])
        summary = data.get("description") if isinstance(data.get("description"), str) else None
        hints = {
            "react": "React", "next": "Next.js", "vue": "Vue", "svelte": "Svelte",
            "@angular/core": "Angular", "express": "Express", "fastify": "Fastify",
            "@nestjs/core": "NestJS", "electron": "Electron", "react-native": "React Native",
            "discord.js": "Discord.js", "telegraf": "Telegram Bot", "grammy": "Telegram Bot",
            "discord": "Discord.js", "vite": "Vite", "tailwindcss": "Tailwind",
            "three": "three.js", "typescript": "TypeScript", "prisma": "Prisma",
            "@prisma/client": "Prisma", "playwright": "Playwright",
            "puppeteer": "Puppeteer", "socket.io": "Socket.IO",
        }
        for dep, label in hints.items():
            if dep in deps:
                stack.append(label)
        if not summary:
            name = data.get("name")
            summary = name if isinstance(name, str) else None

    for name in ("pyproject.toml", "requirements.txt", "setup.py"):
        f = root / name
        if not f.is_file():
            continue
        text = read_text(f, 60_000)
        for dep, label in {
            "fastapi": "FastAPI", "flask": "Flask", "django": "Django",
            "pandas": "pandas", "numpy": "NumPy", "torch": "PyTorch",
            "tensorflow": "TensorFlow", "playwright": "Playwright",
            "selenium": "Selenium", "click": "Click CLI", "typer": "Typer CLI",
            "rich": "Rich", "requests": "requests", "scrapy": "Scrapy",
            "roborock": "Roborock", "ollama": "Ollama", "openai": "OpenAI",
        }.items():
            if re.search(rf"['\"]?{re.escape(dep)}['\"]?\s*[>=<\[]", text):
                stack.append(label)
        if summary is None:
            m = re.search(r'^\s*description\s*=\s*"([^"]{3,160})"', text, re.M)
            m2 = re.search(r"^\s*name\s*=\s*[\"']([^\"']{2,80})[\"']", text, re.M)
            summary = (m.group(1) if m else None) or (m2.group(1) if m2 else None)
        break

    if summary is None:
        for candidate in DESC_FILES:
            f = root / candidate
            if f.is_file():
                for raw in read_text(f, 20_000).splitlines()[:40]:
                    line = clean_line(raw)
                    if len(line) > 5 and not line.lower().startswith(("readme", "license", "table of contents", "içindekiler")):
                        summary = line[:180]
                        break
            if summary:
                break

    if (root / ".git").exists():
        stack.append("git")
    return stack, summary


def git_info(root: Path) -> tuple[str | None, str | None]:
    gitdir = root / ".git"
    remote = branch = None
    try:
        head = (gitdir / "HEAD").read_text(encoding="utf-8", errors="ignore").strip()
        if head.startswith("ref: refs/heads/"):
            branch = head[len("ref: refs/heads/"):]
        cfg = gitdir / "config"
        if cfg.is_file():
            text = cfg.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"url\s*=\s*(\S+)", text)
            if m:
                remote = m.group(1)
    except OSError:
        pass
    return remote, branch


def categorize(name: str, category_hint: str, stack: list[str], summary: str | None) -> str:
    blob = f"{name} {summary or ''}".lower()
    st = {s.lower() for s in stack}
    if {"ios", "swift"} & st or "ios" in blob or "iphone" in blob:
        return "Mobil"
    if {"flutter", "react native", "dart"} & st:
        return "Mobil"
    if "electron" in st:
        return "Masaüstü"
    if "discord.js" in st or "telegram bot" in st or "bot" in blob:
        return "Bot"
    if {"next.js", "react", "vue", "svelte", "angular", "web", "vite"} & st or "site" in blob:
        return "Web"
    if {"fastapi", "flask", "django", "express", "nestjs", "fastify"} & st:
        return "Backend"
    if "cli" in blob or {"click cli", "typer cli"} & st:
        return "CLI"
    if "python" in st:
        return "Python"
    if {"rust", "go", "c#", "java", "kotlin"} & st:
        return "Sistem"
    return category_hint or "Diğer"


# ---------------------------------------------------------------- scan

def scan(roots: list[Path] | None = None, full: bool = False, verbose: bool = False) -> dict:
    cfg = db.load_config()
    prune = DEFAULT_PRUNE | set(cfg.get("prune", []))
    roots = [Path(r) for r in roots] if roots else [Path(r) for r in cfg.get("roots", [str(Path.home())])]
    roots = [r.resolve() for r in roots if r.exists()]

    con = db.connect()
    gen = int(time.time() * 1000)
    known: dict[str, tuple[int, float]] = {}
    if not full:
        for row in con.execute("SELECT path, size, mtime FROM files"):
            known[row["path"]] = (row["size"], row["mtime"])

    stats = {"gen": gen, "seen": 0, "added": 0, "updated": 0, "removed": 0,
             "projects": 0, "roots": [posix(r) for r in roots], "bytes": 0}
    project_candidates: dict[str, dict] = {}   # dir path -> {"markers": [...], "strong": bool}
    rows: list[tuple] = []

    def flush() -> None:
        if not rows:
            return
        con.executemany(
            """INSERT INTO files(path, name, ext, kind, lang, size, mtime, lines, summary, project_id, scan_gen)
               VALUES(?,?,?,?,?,?,?,?,?,NULL,?)
               ON CONFLICT(path) DO UPDATE SET
                 name=excluded.name, ext=excluded.ext, kind=excluded.kind, lang=excluded.lang,
                 size=excluded.size, mtime=excluded.mtime, lines=excluded.lines,
                 summary=excluded.summary, scan_gen=excluded.scan_gen""",
            rows,
        )
        con.commit()
        rows.clear()

    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None, followlinks=False):
            d = Path(dirpath)
            dirnames[:] = sorted(
                n for n in dirnames
                if n not in prune and not n.startswith(".") and not n.lower().endswith(".app")
            )
            if d != root and len(posix(d)) > 400:
                dirnames[:] = []

            names = set(filenames)
            strong = [m for m in names if m in STRONG_MARKERS]
            strong += [n for n in names if Path(n).suffix in STRONG_SUFFIXES]
            if (d / ".git").exists() and not any(p.startswith(posix(d) + "/") for p in project_candidates):
                strong.append(".git")
            weak = [m for m in names if m in WEAK_MARKERS]
            if strong or weak:
                project_candidates[posix(d)] = {"markers": strong + weak, "strong": bool(strong)}

            inside_project = any(posix(d) == p or posix(d).startswith(p + "/") for p in project_candidates)
            for fname in filenames:
                stats["seen"] += 1
                if stats["seen"] > MAX_FILES:
                    break
                low = fname.lower()
                if low in SKIP_FILES or low.startswith("~$") or low.startswith("ntuser."):
                    continue
                fpath = d / fname
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                if not fpath.is_file():
                    continue
                size, mtime = st.st_size, st.st_mtime
                key = posix(fpath)
                prev = known.get(key)
                if prev is not None and prev[0] == size and prev[1] == mtime:
                    con.execute("UPDATE files SET scan_gen = ? WHERE path = ?", (gen, key))
                    continue
                ext = fpath.suffix.lower().lstrip(".")
                kind, lang = classify(ext, inside_project)
                if kind == "note":
                    lowered = [p.lower() for p in fpath.parts]
                    parts = set(lowered)
                    nested_download = "downloads" in parts and (
                        len(lowered) - lowered.index("downloads") > 2
                    )
                    if parts & NOISE_PARTS or fpath.stem.lower() in NOISE_STEMS or nested_download:
                        kind = "doc"
                summary = lines = None
                if kind in ("note", "doc", "config") and fpath.name.lower().split(".")[0] not in ("", "env", ".env"):
                    summary, lines = summarize(fpath, ext)
                elif kind == "code" and size <= MAX_READ:
                    lines = read_text(fpath).count("\n") + 1
                rows.append((key, fname, ext, kind, lang, size, mtime, lines, summary, gen))
                if prev is None:
                    stats["added"] += 1
                else:
                    stats["updated"] += 1
                stats["bytes"] += size
                if len(rows) >= 500:
                    flush()
            if stats["seen"] > MAX_FILES:
                break
        if stats["seen"] > MAX_FILES:
            break
    flush()

    # project rows
    stale = con.execute("SELECT path FROM projects").fetchall()
    keep = set()
    for ppath in sorted(project_candidates, key=lambda p: p.count("/")):
        info = project_candidates[ppath]
        root = Path(ppath)
        if root == Path.home():
            continue  # the home folder itself is never a project
        nested = any(ppath.startswith(p + "/") for p in project_candidates if p != ppath)
        if nested and not info["strong"]:
            continue
        # a nested folder needs a real project manifest of its own, otherwise it is a module
        # of the parent (android/app, gradle submodules, www/) and would only add noise
        if nested and not (set(info["markers"]) & SELF_MARKERS):
            continue
        stack, summary = detect_stack(root, info["markers"])
        remote, branch = git_info(root)
        name = root.name
        agg = con.execute(
            """SELECT COUNT(*) n, COALESCE(SUM(size),0) b,
                      COALESCE(SUM(CASE WHEN kind='code' THEN lines ELSE 0 END),0) l,
                      MAX(mtime) m
               FROM files WHERE path LIKE ?""",
            (ppath + "/%",),
        ).fetchone()
        langs = [r["lang"] for r in con.execute(
            "SELECT lang, COUNT(*) c FROM files WHERE path LIKE ? AND lang IS NOT NULL GROUP BY lang ORDER BY c DESC LIMIT 4",
            (ppath + "/%",),
        )]
        proj_files = con.execute("SELECT COUNT(*) c FROM files WHERE path LIKE ?", (ppath + "/%",)).fetchone()["c"]
        category = categorize(name, "", stack, summary)
        tags = [t for t in langs if t not in NOISE_TAGS] + [t for t in stack if t not in ("git",)]
        tags += [t for t in ("test", "docs", "docker") if (root / t).exists()]
        con.execute(
            """INSERT INTO projects(path, name, category, stack, tags, summary, files, code_lines, bytes,
                                    last_mtime, git_remote, git_branch)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(path) DO UPDATE SET
                 name=excluded.name, category=excluded.category, stack=excluded.stack,
                 tags=excluded.tags, summary=excluded.summary, files=excluded.files,
                 code_lines=excluded.code_lines, bytes=excluded.bytes,
                 last_mtime=excluded.last_mtime, git_remote=excluded.git_remote,
                 git_branch=excluded.git_branch""",
            (ppath, name, category, db.jdumps(stack), db.jdumps(tags), summary,
             proj_files, agg["l"], agg["b"], agg["m"], remote, branch),
        )
        keep.add(ppath)

    for row in stale:
        if row["path"] not in keep:
            con.execute("DELETE FROM projects WHERE path = ?", (row["path"],))
    con.commit()
    stats["projects"] = len(keep)

    # file -> project attribution (shallow to deep, so nested projects win)
    con.execute("UPDATE files SET project_id = NULL")
    idmap = {r["path"]: r["id"] for r in con.execute("SELECT id, path FROM projects")}
    for ppath in sorted(idmap, key=lambda p: p.count("/")):
        con.execute("UPDATE files SET project_id = ? WHERE path LIKE ?", (idmap[ppath], ppath + "/%"))
    con.commit()

    # code folders without any marker file still count as projects
    stats["promoted"] = promote_code_dirs(con, roots)

    # drop deleted files
    removed = con.execute("DELETE FROM files WHERE scan_gen IS NOT ?", (gen,)).rowcount
    con.commit()
    stats["removed"] = max(removed, 0)

    stats["projects"] = con.execute("SELECT COUNT(*) c FROM projects").fetchone()["c"]
    stats["links"] = build_links(con)
    db.meta_set(con, "last_scan", str(int(time.time())))
    db.meta_set(con, "roots", db.jdumps(stats["roots"]))
    con.commit()
    con.close()
    return stats


def promote_code_dirs(con, roots: list[Path]) -> int:
    """A folder with several code files but no marker file is still a project (e.g. a small script tool)."""
    home_depth = len(Path.home().parts)
    rows = con.execute(
        "SELECT path, name, lang, lines FROM files "
        "WHERE project_id IS NULL AND kind = 'code' ORDER BY path"
    ).fetchall()
    groups: dict[str, list] = {}
    for r in rows:
        parent = r["path"].rsplit("/", 1)[0]
        groups.setdefault(parent, []).append(r)

    created = 0
    for parent in sorted(groups, key=lambda p: p.count("/")):
        path = Path(parent)
        if path in roots or path == Path.home():
            continue
        if len(path.parts) > home_depth + 4:
            continue
        if "downloads" in {p.lower() for p in path.parts}:
            continue
        langs: dict[str, tuple[int, int]] = {}
        for r in groups[parent]:
            n, total = langs.get(r["lang"] or "?", (0, 0))
            langs[r["lang"] or "?"] = (n + 1, total + (r["lines"] or 0))
        if not langs:
            continue
        top_lang, (top_n, top_lines) = max(langs.items(), key=lambda kv: (kv[1][0], kv[1][1]))
        if top_n < 2 or top_lines < 40:
            continue
        if con.execute(
            "SELECT 1 FROM files WHERE project_id IS NOT NULL AND path LIKE ? LIMIT 1",
            (parent + "/%",),
        ).fetchone():
            continue

        stack = [top_lang]
        if (path / ".git").exists():
            stack.append("git")
        name = path.name
        remote, branch = git_info(path)
        agg = con.execute(
            """SELECT COUNT(*) n, COALESCE(SUM(size),0) b,
                      COALESCE(SUM(CASE WHEN kind='code' THEN lines ELSE 0 END),0) l,
                      MAX(mtime) m
               FROM files WHERE path LIKE ?""",
            (parent + "/%",),
        ).fetchone()
        con.execute(
            """INSERT INTO projects(path, name, category, stack, tags, summary, files, code_lines,
                                    bytes, last_mtime, git_remote, git_branch)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(path) DO UPDATE SET category=excluded.category, stack=excluded.stack,
                 tags=excluded.tags, files=excluded.files, code_lines=excluded.code_lines,
                 bytes=excluded.bytes, last_mtime=excluded.last_mtime""",
            (parent, name, categorize(name, "", stack, None), db.jdumps(stack),
             db.jdumps(list(langs)), None, agg["n"], agg["l"], agg["b"], agg["m"], remote, branch),
        )
        pid = con.execute("SELECT id FROM projects WHERE path = ?", (parent,)).fetchone()["id"]
        con.execute("UPDATE files SET project_id = ? WHERE path LIKE ?", (pid, parent + "/%"))
        created += 1
    con.commit()
    return created


def build_links(con) -> int:
    con.execute("DELETE FROM links")
    projects = con.execute("SELECT id, name, path, stack FROM projects").fetchall()

    # shared stack between projects
    stacks = {p["id"]: set(db.jloads(p["stack"])) - {"git", "Node.js", "Python"} for p in projects}
    for i, a in enumerate(projects):
        for b in projects[i + 1:]:
            common = stacks[a["id"]] & stacks[b["id"]]
            if not common:
                continue
            for src, dst in ((a, b), (b, a)):
                con.execute(
                    "INSERT OR REPLACE INTO links(src, dst, rel, weight) VALUES(?,?,?,?)",
                    (f"project:{src['id']}", f"project:{dst['id']}", "shares-stack", float(len(common))),
                )

    # hierarchy: a project nested inside another project (app/backend, app/frontend)
    paths = sorted((p["path"] for p in projects), key=len)
    by_path = {p["path"]: p for p in projects}
    for p in projects:
        parents = [q for q in paths if p["path"].startswith(q + "/")]
        if not parents:
            continue
        parent = by_path[parents[-1]]
        con.execute(
            "INSERT OR REPLACE INTO links(src, dst, rel, weight) VALUES(?,?,?,?)",
            (f"project:{p['id']}", f"project:{parent['id']}", "part-of", 1.0),
        )
        con.execute(
            "INSERT OR REPLACE INTO links(src, dst, rel, weight) VALUES(?,?,?,?)",
            (f"project:{parent['id']}", f"project:{p['id']}", "has-part", 1.0),
        )

    # duplicates: same project name living in several places (backups, copies)
    by_name: dict[str, list] = {}
    for p in projects:
        by_name.setdefault(p["name"].lower(), []).append(p)
    for group in by_name.values():
        if len(group) < 2:
            continue
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                for src, dst in ((a, b), (b, a)):
                    con.execute(
                        "INSERT OR REPLACE INTO links(src, dst, rel, weight) VALUES(?,?,?,?)",
                        (f"project:{src['id']}", f"project:{dst['id']}", "duplicate-of", 1.0),
                    )

    # notes/docs mentioning a project name
    names = [
        (p["id"], re.compile(
            r"(?<![0-9a-zçğıöşü])" + re.escape(p["name"].lower()) + r"(?![0-9a-zçğıöşü])"
        ))
        for p in projects if len(p["name"]) >= 4
    ]
    for row in con.execute(
        "SELECT id, name, summary, path FROM files WHERE kind IN ('note','doc') AND summary IS NOT NULL"
    ):
        hay = f"{row['name']} {row['summary']}".lower()
        for pid, pattern in names:
            if pattern.search(hay):
                con.execute(
                    "INSERT OR REPLACE INTO links(src, dst, rel, weight) VALUES(?,?,?,?)",
                    (f"file:{row['id']}", f"project:{pid}", "mentions", 1.0),
                )
    con.commit()
    return con.execute("SELECT COUNT(*) c FROM links").fetchone()["c"]
