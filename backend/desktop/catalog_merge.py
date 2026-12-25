"""Bring the user's database up to the shipped catalog in one transaction.

After an app update, re-running the seeders took minutes and lab lists were incomplete
while they ran. The installer already ships a fully seeded database, so copy from that:
readers keep seeing the old lists until the single commit, then see all of the new ones.

Rows are matched by their natural key (slug, or parent + position), so the ids that
progress, bookmarks and history point at never change. Rows that only exist on this
computer (installed content packs, removed labs someone has progress on) are kept.
"""
from __future__ import annotations

import gzip
import shutil
import tempfile
from pathlib import Path

from django.db import connection, transaction

TECH = "question_bank_technology"
SCENARIO = "question_bank_scenario"
TASK = "question_bank_projecttask"

# (table, natural key, {foreign key column: table it points at}, parent column whose stale children are removed)
TABLES: list[tuple[str, tuple, dict, str | None]] = [
    (TECH, ("slug",), {}, None),
    (SCENARIO, ("slug",), {"technology_id": TECH}, None),
    ("hints_hint", ("scenario_id", "order"), {"scenario_id": SCENARIO}, "scenario_id"),
    ("tutorials_tutorial", ("slug",), {}, None),
    ("tutorials_tutorialsection", ("tutorial_id", "order"), {"tutorial_id": "tutorials_tutorial"}, "tutorial_id"),
    ("certifications_certificationtrack", ("slug",), {"technology_id": TECH}, None),
    ("certifications_certobjective", ("track_id", "code"),
     {"track_id": "certifications_certificationtrack"}, "track_id"),
    ("certifications_trackscenario", ("objective_id", "scenario_id"),
     {"objective_id": "certifications_certobjective", "scenario_id": SCENARIO}, "objective_id"),
    ("interviews_interviewplantier", ("code",), {}, None),
    ("interviews_interviewquestion", ("slug",), {"technology_id": TECH}, None),
    ("interviews_interviewvoiceoption", ("code",), {}, None),
    ("question_bank_learningjourney", ("slug",), {"primary_technology_id": TECH}, None),
    ("question_bank_journeystep", ("journey_id", "order"),
     {"journey_id": "question_bank_learningjourney"}, "journey_id"),
    ("question_bank_project", ("slug",), {"technology_id": TECH, "lab_scenario_id": SCENARIO}, None),
    ("question_bank_projectstage", ("project_id", "order"),
     {"project_id": "question_bank_project", "stage_technology_id": TECH, "lab_scenario_id": SCENARIO}, "project_id"),
    (TASK, ("project_id", "jira_key"),
     {"project_id": "question_bank_project", "stage_id": "question_bank_projectstage",
      "validation_scenario_id": SCENARIO, "depends_on_id": TASK}, "project_id"),
]
# What this computer's learner produced, never taken from the shipped catalog.
LEARNER_COLUMNS = {"attempts_count", "completions_count", "avg_completion_time", "times_asked", "avg_score"}
# Differ on every catalog build; alone they do not make a row "changed".
TIMESTAMPS = {"created_at", "updated_at"}
# Learner rows that point at catalog child rows: a referenced row is never removed.
REFERENCED_BY = {"hints_hint": ("hints_hintfeedback", "hint_id"),
                 TASK: ("question_bank_usertaskprogress", "task_id")}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _columns(cur, schema: str, table: str) -> list[str]:
    cur.execute(f"PRAGMA {schema}.table_info({_q(table)})")
    return [row[1] for row in cur.fetchall()]


def _merge_table(cur, table: str, key: tuple, fks: dict) -> None:
    theirs = set(_columns(cur, "cat", table))
    cols = [c for c in _columns(cur, "main", table) if c != "id" and c in theirs]
    select, joins, later = ["c.id AS cat_id"], [], []
    for col in cols:
        parent = fks.get(col)
        if parent == table:  # points at its own table: filled in once every row has an id
            later.append(col)
        elif parent:
            alias = f"m_{col}"
            joins.append(f"LEFT JOIN temp.{_q('map_' + parent)} {alias} ON {alias}.cat_id = c.{_q(col)}")
            select.append(f"{alias}.user_id AS {_q(col)}")
        else:
            select.append(f"c.{_q(col)} AS {_q(col)}")
    cols = [c for c in cols if c not in later]
    cur.execute(f"CREATE TEMP TABLE src AS SELECT {', '.join(select)} FROM cat.{_q(table)} c {' '.join(joins)}")
    cur.execute(f"CREATE INDEX temp.src_key ON src ({', '.join(map(_q, key))})")

    target = f"main.{_q(table)}"
    same_key = " AND ".join(f"t.{_q(k)} = s.{_q(k)}" for k in key)
    update = [c for c in cols if c not in key and c not in LEARNER_COLUMNS]
    compare = [c for c in update if c not in TIMESTAMPS]
    if compare:
        cur.execute(
            f"UPDATE {target} AS t SET {', '.join(f'{_q(c)} = s.{_q(c)}' for c in update)} FROM temp.src AS s "
            f"WHERE {same_key} AND ({' OR '.join(f't.{_q(c)} IS NOT s.{_q(c)}' for c in compare)})")
    names = ", ".join(map(_q, cols))
    cur.execute(f"INSERT INTO {target} ({names}) SELECT {', '.join(f's.{_q(c)}' for c in cols)} FROM temp.src s "
                f"WHERE NOT EXISTS (SELECT 1 FROM {target} t WHERE {same_key})")
    cur.execute(f"CREATE TEMP TABLE {_q('map_' + table)} AS "
                f"SELECT s.cat_id AS cat_id, t.id AS user_id FROM temp.src s JOIN {target} t ON {same_key}")
    cur.execute(f"CREATE INDEX temp.{_q('map_' + table + '_i')} ON {_q('map_' + table)} (cat_id)")
    for col in later:
        cur.execute(
            f"UPDATE {target} AS t SET {_q(col)} = ("
            f" SELECT p.user_id FROM temp.{_q('map_' + table)} me"
            f" JOIN cat.{_q(table)} c ON c.id = me.cat_id"
            f" JOIN temp.{_q('map_' + table)} p ON p.cat_id = c.{_q(col)}"
            f" WHERE me.user_id = t.id) "
            f"WHERE t.id IN (SELECT user_id FROM temp.{_q('map_' + table)})")
    cur.execute("DROP TABLE temp.src")


def _prune(cur, table: str, parent_col: str, parent: str) -> None:
    keep = ""
    if table in REFERENCED_BY:
        ref_table, ref_col = REFERENCED_BY[table]
        keep = f" AND id NOT IN (SELECT {_q(ref_col)} FROM main.{_q(ref_table)} WHERE {_q(ref_col)} IS NOT NULL)"
    cur.execute(f"DELETE FROM main.{_q(table)} WHERE {_q(parent_col)} IN "
                f"(SELECT user_id FROM temp.{_q('map_' + parent)}) AND id NOT IN "
                f"(SELECT user_id FROM temp.{_q('map_' + table)}){keep}")


def merge(catalog_gz: Path, progress=None) -> None:
    """Merge the shipped catalog into the default database. All or nothing."""
    with tempfile.TemporaryDirectory(prefix="fxl-merge-") as tmp:
        source = Path(tmp) / "catalog.sqlite3"
        with gzip.open(catalog_gz, "rb") as fin, open(source, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        with connection.cursor() as cur:
            cur.execute("ATTACH DATABASE %s AS cat", [str(source)])
            try:
                with transaction.atomic():
                    # Take the write lock now, so a lab saving progress waits for us rather than
                    # invalidating our snapshot halfway through.
                    cur.execute("UPDATE django_migrations SET id = id WHERE 0")
                    for i, (table, key, fks, _) in enumerate(TABLES):
                        _merge_table(cur, table, key, fks)
                        if progress:
                            progress(i + 1, len(TABLES))
                    for table, _, fks, parent_col in reversed(TABLES):
                        if parent_col:
                            _prune(cur, table, parent_col, fks[parent_col])
                    for table, *_ in TABLES:
                        cur.execute(f"DROP TABLE temp.{_q('map_' + table)}")
            finally:
                cur.execute("DETACH DATABASE cat")
