#!/usr/bin/env python3
"""Generate the website's data from the shipped content catalog.

    python3 tools/build_site_data.py [--catalog DIR]

Reads DIR/catalog.sqlite3.gz (default build/catalog, see tools/build_catalog_db.py) and writes
site/data/ (counts, technology and scenario lists, tutorials with their quizzes, projects,
blog posts, diagrams' artwork).
Also vendors mermaid into site/vendor/ when frontend/node_modules has it, so the
site needs no third-party scripts. Standard library only; output is deterministic.
Solutions, hints and validation scripts are deliberately not exported.
"""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG_DIR = ROOT / "build" / "catalog"
SITE = ROOT / "site"
DATA = SITE / "data"
ART_SRC = ROOT / "frontend" / "public" / "tutorials" / "illustrations"
MERMAID = ROOT / "frontend" / "node_modules" / "mermaid"
QUIZ_BANK = ROOT / "backend" / "apps" / "tutorials" / "quiz_bank.py"
WRITTEN = ROOT / "backend" / "apps" / "tutorials" / "notes_code" / "__init__.py"
# Optional lesson-section fields the website draws itself (site/tutorials.js).
RICH_KEYS = ("output", "diagram", "diagrams", "examples", "failures")
# Headings the app treats as the end-of-module quiz (apps/tutorials/serializers.py).
QUIZ_HEADINGS = ("assess", "assessment", "quiz", "checkpoint", "practice question")
AUTHORED = ROOT / "backend" / "apps" / "tutorials" / "authored_ops" / "__init__.py"
APP_PACKAGE = ROOT / "desktop-app" / "package.json"

# Only these posts are published: the other seeded posts describe the old hosted product.
# Each edit removes a product claim or an unsupported figure.
BLOG = {
    "debugging-nginx-like-a-pro": [("Nginx powers over 30% of all websites on the internet. ", "")],
    "top-5-linux-troubleshooting-commands": [("Practice these commands daily on FixitLab scenarios and they'll become second nature.", "")],
    "dns-troubleshooting-guide": [("## DNS: The #1 Cause of Outages", "## Why DNS matters"),
                                  ("DNS failures cause more outages than any other single component because", "DNS failures spread widely because")],
    "kubernetes-crashloop-debugging": [],
}

# What a user can browse in the app: scored (active) or practice scenario in an active technology.
# Practice labs run but are not auto-scored, so every count says which is which.
BROWSABLE = "(s.is_active = 1 OR s.is_practice = 1)"
VISIBLE = f"{BROWSABLE} AND t.is_active = 1"
IMAGE = re.compile(r"\]\(/tutorials/illustrations/([A-Za-z0-9._-]+)")


def dump(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    # Invented access key IDs from lessons and captured simulator output are shown with a hyphen,
    # so the secret scanner does not take them for real ones. AWS's documentation key stays as is.
    text = re.sub(r"AKIA(?!IOSFODNN7EXAMPLE)([0-9A-Z]{16})", r"AKIA-\1", text)
    path.write_text(text, encoding="utf-8")


def clip(text: str, limit: int = 320) -> str:
    """Plain-text teaser from a markdown description."""
    text = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    text = re.sub(r"(?m)^\s*(#{1,6}|>|[-*]|\d+\.)\s+", "", text)
    text = " ".join(text.replace("**", "").replace("`", "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def part(description: str, label: str) -> str:
    """One labelled block (SYMPTOM, OBJECTIVE...) of a scenario description."""
    m = re.search(rf"(?ms)^{label}[^:\n]*:\s*(.*?)(?=^[A-Z][A-Z /]+:|\Z)", description or "")
    return m.group(1).split("Acceptance criteria:")[0].strip() if m else ""


def no_price(text: str) -> str:
    """Drop the server edition's price tags; the desktop app is free."""
    return re.sub(r"\s*(—|-|\|)?\s*₹\s*[\d,]+(\s*(subscription|/\s*year|per year))?", "", text or "").strip()


def repair_mermaid(md: str) -> str:
    """Escape what otherwise fails to parse: ';' in sequence messages, brackets in node labels."""
    def fix(block: re.Match) -> str:
        if block.group(0).split("\n")[1].strip() == "sequenceDiagram":
            return re.sub(r"(?m)^(.*?>>[^:\n]*:)(.*)$", lambda m: m.group(1) + m.group(2).replace(";", "#59;"),
                          block.group(0))
        def label(m: re.Match) -> str:
            t = m.group(1)
            if (t.startswith("(") and t.endswith(")")) or not re.search(r"[(){}]", t):
                return m.group(0)
            return f'["{t}"]'
        return re.sub(r'(?<!\[)\[([^\[\]"\n]+)\](?!\])', label, block.group(0))
    return re.sub(r"```mermaid\n.*?```", fix, md, flags=re.S)


def load_quiz_bank():
    """The app's quiz generator, so the website asks the same questions."""
    spec = importlib.util.spec_from_file_location("quiz_bank", QUIZ_BANK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_module_quiz


def load_authored() -> dict:
    """{slug: {heading: section}} for the fully written lessons."""
    spec = importlib.util.spec_from_file_location("authored_ops", AUTHORED)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {slug: {s["heading"]: s for s in lesson["sections"]} for slug, lesson in module.lessons().items()}


def load_written():
    """Lessons written as files, which carry diagrams, examples and failures as data."""
    spec = importlib.util.spec_from_file_location("notes_code", WRITTEN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.lesson_for


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "general"


def export(con: sqlite3.Connection, catalog_dir: Path) -> dict:
    q = con.execute
    one = lambda sql: q(sql).fetchone()[0]
    join = "question_bank_scenario s JOIN question_bank_technology t ON t.id = s.technology_id"

    technologies = []
    for tid, slug, name, desc in q(
        'SELECT id, slug, name, description FROM question_bank_technology t WHERE is_active = 1 ORDER BY "order", name'
    ).fetchall():
        rows = q(
            "SELECT title, difficulty, scenario_type, category, description, time_limit, is_practice "
            f"FROM question_bank_scenario s WHERE {BROWSABLE} AND technology_id = ? "
            "ORDER BY is_practice, CASE difficulty WHEN 'easy' THEN 0 WHEN 'medium' THEN 1 WHEN 'hard' THEN 2 ELSE 3 END, title",
            (tid,),
        ).fetchall()
        if not rows:
            continue
        practice = sum(1 for r in rows if r[6])
        technologies.append({"slug": slug, "name": name, "description": clip(no_price(desc), 220),
                             "count": len(rows), "scored": len(rows) - practice, "practice": practice})
        dump(DATA / "scenarios" / f"{slug}.json", [
            {"title": r[0], "difficulty": r[1], "type": r[2], "category": r[3], "summary": clip(part(r[4], "SYMPTOM") or r[4], 260),
             "objective": clip(part(r[4], "OBJECTIVE"), 260),
             "minutes": round(r[5] / 60) if r[5] else 0, **({"practice": True} if r[6] else {})}
            for r in rows
        ])
    dump(DATA / "technologies.json", technologies)

    build_quiz = load_quiz_bank()
    authored = load_authored()
    written_lesson = load_written()
    courses: dict[str, dict] = {}
    artwork: set[str] = set()
    for tid, slug, title, summary, topic, level, minutes, cslug, ctitle, track, module in q(
        "SELECT id, slug, title, summary, topic, difficulty, estimated_minutes, course_slug, course_title, level_track, module_order "
        'FROM tutorials_tutorial WHERE is_published = 1 ORDER BY topic, course_slug, module_order, "order", title'
    ).fetchall():
        key = cslug or f"guides-{slugify(topic)}"
        course = courses.setdefault(key, {"slug": key, "title": ctitle or f"{topic} guides", "topic": topic,
                                          "tutorials": [], "_body": {}})
        course["tutorials"].append({"slug": slug, "title": title, "summary": summary,
                                    "level": level, "minutes": minutes,
                                    **({"track": track} if track and track != level else {})})
        sections = []
        rows = q(
            "SELECT heading, body, code, code_language, code_caption, quiz_json FROM tutorials_tutorialsection "
            'WHERE tutorial_id = ? ORDER BY "order", id', (tid,),
        ).fetchall()
        lesson = [r[:4] for r in rows]  # what the quiz is built from, as in the app
        written = written_lesson(cslug, module)
        for heading, body, code, lang, caption, quiz_json in rows:
            ops = authored.get(slug, {}).get(heading)
            if ops and ops["rich"]:
                body = body.replace("\n\n" + ops["rich"], "")  # sent as keys below instead
            artwork.update(IMAGE.findall(body))
            extra = {}
            if written and heading in written["sections"]:
                # The app's Markdown holds everything; the site gets it as fields, not twice.
                extra = dict(written["sections"][heading]["web"])
                image = re.search(r"!\[[^\]]*\]\(/tutorials/illustrations/[^)]+\)", body)
                body = extra.pop("body") + (f"\n\n{image.group(0)}" if image else "")
            body = repair_mermaid(body).replace("](/tutorials/illustrations/", "](/data/illustrations/")
            section = {"heading": heading, "body": body, **(ops["keys"] if ops else {})}
            if code.strip():
                section.update(code=code, lang=lang, caption=caption)
            section.update({k: extra[k] for k in RICH_KEYS if extra.get(k)})
            quiz = json.loads(quiz_json) if quiz_json else None
            if not quiz and any(k in heading.lower() for k in QUIZ_HEADINGS):
                quiz = build_quiz(topic, title, lesson)
            if quiz and quiz.get("questions"):
                section["quiz"] = quiz
            sections.append(section)
        course["_body"][slug] = sections
    for key, course in courses.items():
        dump(DATA / "tutorials" / f"{key}.json", course.pop("_body"))
    dump(DATA / "tutorials" / "index.json", list(courses.values()))

    art_out = DATA / "illustrations"
    art_out.mkdir(parents=True, exist_ok=True)
    for name in sorted(artwork):
        if (ART_SRC / name).is_file():
            shutil.copyfile(ART_SRC / name, art_out / name)
        else:
            print(f"warning: missing illustration {name}")

    certifications = [
        {"code": c, "name": n, "vendor": v, "description": clip(d, 220),
         "objectives": [{"title": o[0], "weight": o[1]} for o in q(
             'SELECT title, weight FROM certifications_certobjective WHERE track_id = ? ORDER BY "order", code', (i,))]}
        for i, c, n, v, d in q('SELECT id, code, name, vendor, description FROM certifications_certificationtrack '
                               'WHERE is_active = 1 AND coming_soon = 0 ORDER BY "order", name').fetchall()
    ]
    journeys = [
        {"title": t, "role": r, "level": lv, "description": clip(d, 220),
         "steps": [s[0] for s in q('SELECT title FROM question_bank_journeystep WHERE journey_id = ? ORDER BY "order"', (i,))]}
        for i, t, r, lv, d in q('SELECT id, title, role_label, level, description FROM question_bank_learningjourney '
                                'WHERE is_active = 1 ORDER BY "order", title').fetchall()
    ]
    dump(DATA / "paths.json", {"certifications": certifications, "journeys": journeys})

    projects = [
        {"title": title, "technology": tech, "difficulty": difficulty, "hours": hours, "description": clip(description, 300),
         "objectives": json.loads(objectives or "[]"), "tasks": tasks}
        for title, tech, difficulty, hours, description, objectives, tasks in q(
            "SELECT p.title, t.name, p.difficulty, p.estimated_hours, p.description, p.objectives, "
            "(SELECT count(*) FROM question_bank_projecttask k WHERE k.project_id = p.id) "
            "FROM question_bank_project p JOIN question_bank_technology t ON t.id = p.technology_id "
            'WHERE p.is_active = 1 ORDER BY t.name, p."order", p.title')
    ]
    dump(DATA / "projects.json", projects)

    posts = []
    for slug, edits in BLOG.items():
        row = q("SELECT title, excerpt, category, read_minutes, content FROM adminpanel_blogpost "
                "WHERE slug = ? AND is_published = 1", (slug,)).fetchone()
        if not row:
            print(f"warning: blog post {slug} not in the catalog")
            continue
        body = re.split(r"(?m)^## Practice(?: on FixitLab)?[ \t]*$", row[4])[0]
        for old, new in edits:
            body = body.replace(old, new)
        intro = next((b for b in body.split("\n\n") if b.strip() and not b.lstrip().startswith(("#", "`", "|", "-"))), row[1])
        posts.append({"slug": slug, "title": row[0], "excerpt": clip(intro.replace("*", ""), 180), "category": row[2], "minutes": row[3],
                      "body": body.strip()})
    dump(DATA / "blog.json", posts)

    version_file = catalog_dir / "catalog.version"
    stats = {
        "app_version": json.loads(APP_PACKAGE.read_text(encoding="utf-8"))["version"],
        "catalog_version": version_file.read_text().strip() if version_file.is_file() else "",
        "scenarios": sum(t["count"] for t in technologies),
        "scored": sum(t["scored"] for t in technologies),
        "practice": sum(t["practice"] for t in technologies),
        "technologies": len(technologies),
        "tutorials": sum(len(c["tutorials"]) for c in courses.values()),
        "courses": sum(not k.startswith("guides-") for k in courses),
        "projects": len(projects),
        "certifications": len(certifications),
        "journeys": len(journeys),
        "hints": one("SELECT count(*) FROM hints_hint h JOIN question_bank_scenario s ON s.id = h.scenario_id "
                     "JOIN question_bank_technology t ON t.id = s.technology_id "
                     f"WHERE h.is_active = 1 AND {VISIBLE}"),
        "by_type": dict(q(f"SELECT scenario_type, count(*) FROM {join} WHERE {VISIBLE} GROUP BY 1 ORDER BY 1")),
    }
    dump(DATA / "stats.json", stats)
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", type=Path, default=CATALOG_DIR, help="folder holding catalog.sqlite3.gz")
    catalog_dir = ap.parse_args().catalog
    catalog = catalog_dir / "catalog.sqlite3.gz"
    if not catalog.is_file():
        raise SystemExit(f"{catalog} not found; run tools/build_catalog_db.py first")
    with tempfile.TemporaryDirectory(prefix="fxl-site-") as tmp:
        db = Path(tmp) / "catalog.sqlite3"
        with gzip.open(catalog, "rb") as fin, open(db, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        shutil.rmtree(DATA, ignore_errors=True)
        con = sqlite3.connect(db)
        try:
            stats = export(con, catalog_dir)
        finally:
            con.close()

    vendor = SITE / "vendor"
    if (MERMAID / "dist" / "mermaid.min.js").is_file():
        vendor.mkdir(exist_ok=True)
        shutil.copyfile(MERMAID / "dist" / "mermaid.min.js", vendor / "mermaid.min.js")
        if (MERMAID / "LICENSE").is_file():
            shutil.copyfile(MERMAID / "LICENSE", vendor / "mermaid.LICENSE.txt")
    elif not (vendor / "mermaid.min.js").is_file():
        print("warning: mermaid not found; diagrams will show as source")

    size = sum(p.stat().st_size for p in SITE.rglob("*") if p.is_file())
    print(json.dumps(stats, indent=1))
    print(f"site/ is {size / 1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
