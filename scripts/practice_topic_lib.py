"""Framework for the topic tickets of the combined-ticket coding labs (scripts/practice_topic_authoring.py).

A *family* is one kind of fault. ``family(v)`` builds one instance of it with the data of variant ``v``: a fixture, a broken
start, a reference fix and behaviour tests (real SQLite / Python execution, never a look at the learner's text).
"""
from __future__ import annotations

import random

from database_lab_common import test

FAMILIES: dict = {}

# (plural table noun, singular, team that owns it, actor column noun, four group values)
DOMAINS = [
    ("shipments", "shipment", "logistics", "carrier", ("north", "south", "east", "west")),
    ("invoices", "invoice", "finance", "customer", ("retail", "wholesale", "partner", "public")),
    ("bookings", "booking", "travel", "traveller", ("rail", "air", "coach", "ferry")),
    ("tickets", "ticket", "support", "agent", ("billing", "network", "storage", "login")),
    ("readings", "reading", "facilities", "sensor", ("boiler", "chiller", "lift", "pump")),
    ("orders", "order", "commerce", "buyer", ("web", "store", "phone", "market")),
    ("payments", "payment", "treasury", "payer", ("card", "bank", "wallet", "cash")),
    ("visits", "visit", "clinic", "patient", ("cardio", "ortho", "derma", "neuro")),
    ("loans", "loan", "library", "member", ("central", "harbour", "campus", "mobile")),
    ("claims", "claim", "insurance", "holder", ("motor", "home", "travel", "health")),
    ("sessions", "session", "platform", "account", ("ios", "android", "desktop", "tv")),
    ("parcels", "parcel", "post", "sender", ("express", "standard", "bulk", "return")),
    ("trips", "trip", "mobility", "driver", ("airport", "city", "suburb", "night")),
    ("alerts", "alert", "operations", "host", ("disk", "memory", "cpu", "tls")),
    ("enrolments", "enrolment", "academy", "student", ("maths", "physics", "history", "design")),
    ("refunds", "refund", "billing", "merchant", ("eu", "us", "apac", "latam")),
    ("builds", "build", "release", "pipeline", ("api", "web", "mobile", "etl")),
    ("meters", "meter", "utility", "premise", ("gas", "water", "power", "heat")),
    ("reservations", "reservation", "hotel", "guest", ("suite", "double", "single", "family")),
    ("samples", "sample", "laboratory", "batch", ("blood", "soil", "water_q", "tissue")),
    ("listings", "listing", "property", "owner", ("flat", "house", "studio", "office")),
    ("streams", "stream", "media", "viewer", ("drama", "sport", "news", "kids")),
    ("donations", "donation", "charity", "donor", ("spring", "summer", "autumn", "winter")),
]


class V:
    """One variant: a business domain plus a private random stream."""

    def __init__(self, family: str, n: int):
        self.n = n
        t, one, team, who, groups = DOMAINS[n % len(DOMAINS)]
        self.t, self.one, self.team, self.who, self.groups = t, one, team, who, groups
        self.r = random.Random(f"{family}:{n}")

    def num(self, a: int, b: int) -> int:
        return self.r.randint(a, b)

    def pick(self, seq, k=None):
        return self.r.choice(list(seq)) if k is None else self.r.sample(list(seq), k)


def rows_sql(table: str, cols: str, rows: list) -> str:
    def lit(x):
        if x is None:
            return "NULL"
        if isinstance(x, str):
            return "'" + x.replace("'", "''") + "'"
        return str(x)

    body = ",\n  ".join("(" + ", ".join(lit(c) for c in r) + ")" for r in rows)
    return f"INSERT INTO {table} ({cols}) VALUES\n  {body};"


def sql_family(fid: str, topics: str, dialect: str | None = None):
    def wrap(fn):
        FAMILIES[fid] = {"id": fid, "topics": topics.split(), "kind": "sql", "dialect": dialect, "fn": fn}
        return fn
    return wrap


def py_family(fid: str, topics: str):
    def wrap(fn):
        FAMILIES[fid] = {"id": fid, "topics": topics.split(), "kind": "py", "dialect": None, "fn": fn}
        return fn
    return wrap


_STUB_SQL = "-- {title}\n-- Write the SQL that fixes this ticket below. Use Run to inspect the data first.\n"


def part(fid: str, n: int) -> tuple[dict, dict]:
    """(scenario-shaped part, {path: reference}) for one instance of a family."""
    fam = FAMILIES[fid]
    f = fam["fn"](V(fid, n))
    title, symptom, ask = f["title"], f["symptom"], f["ask"]
    sql = fam["kind"] == "sql"
    entry = "solution.sql" if sql else "solution.py"
    files, ref = [], {}
    extra = f.get("files") or {}
    if sql:
        schema = f"schema_{fid.replace('-', '_')}_{n}.sql"
        files.append({"path": schema, "content": f["schema"].strip() + "\n", "readonly": True})
    for path, (start, fixed) in extra.items():
        files.append({"path": path, "content": start, "readonly": False})
        ref[path] = fixed
    start = f.get("start") or (_STUB_SQL.format(title=title))
    files.append({"path": entry, "content": start.rstrip() + "\n", "readonly": False})
    ref[entry] = (f.get("ref") or start).rstrip() + "\n"
    wrap = (lambda c: test(c, f["schema"].strip() + "\n")) if sql else (lambda c: c.strip("\n") + "\n")
    spec = {
        "language": "sql" if sql else "python", "entrypoint": entry, "kind": "fix",
        **({"dialect": fam["dialect"]} if fam["dialect"] else {}),
        "instructions": ask,
        "files": files,
        "visible_tests": [{"name": a, "code": wrap(b)} for a, b in f["visible"]],
        "hidden_tests": [{"name": a, "code": wrap(b)} for a, b in f["hidden"]],
        "timeout": 12,
    }
    limits = f.get("limits") or (
        "The server in this ticket is modelled: its state is held in ordinary tables (and, where shown, a configuration file) "
        "in a real SQLite engine." if sql else
        "Standard-library Python only; the data and the services around your code are small deterministic stand-ins.")
    hints = list(f["hints"])
    d = {
        "slug": f"topic:{fid}@{n}", "_tech": "topic", "title": title,
        "summary": f["goal"], "difficulty": f.get("level", "medium"), "time_limit": 900, "estimated_minutes": 15,
        "category": "Fix", "scenario_type": "fix", "lab_mode": "simulation",
        "simulation_type": "database" if sql else "python", "max_score": 100, "infrastructure_type": "docker",
        "description": f"SYMPTOM: {symptom} OBJECTIVE: {ask} LIMITATIONS: {limits}",
        "objectives": [f["goal"], "Pass Check Solution: hidden tests cover rows and cases you have not seen"],
        "initial_state": symptom,
        "hints": [{"content": h} for h in hints],
        "what_you_will_learn": [f["learn"]],
        "prerequisites": ["Basic SQL" if sql else "Basic Python"],
        "solution": {"summary": f["goal"], "files_changed": list(ref), "commands_run": [], "reference_docs": ""},
        "solution_explanation": f["why"],
        "limitations": [limits],
        "tasks": [{"id": "task_1", "title": title, "description": f["goal"],
                   "background": "Graded by running your work and testing the resulting behaviour.",
                   "validation": {"type": "script", "script": "hidden_tests", "error_message": f["goal"]}}],
        "coding_mode": True, "coding_spec": spec,
    }
    return d, ref
