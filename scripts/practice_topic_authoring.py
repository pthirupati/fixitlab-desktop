#!/usr/bin/env python3
"""Make every combined-ticket coding lab grade faults of the topic in its slug.

Parts are (a) existing graded coding labs that are about the topic (EXISTING below) and (b) the topic tickets of
scripts/practice_topic_*.py, each instance with its own data. A lab gets two on-topic parts (the named database-service labs
get one ticket of their own). Every candidate is graded before it is written: the untouched lab must fail and the reference
must pass. Only the ``code`` entries of practice_composites.json are touched, under a lock.

  backend/.venv/bin/python scripts/practice_topic_authoring.py [--dry] [--only SLUG ...]
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import practice_infra_authoring as A  # noqa: E402
import practice_infra_lib as lib  # noqa: E402
import practice_topic_lib as T  # noqa: E402
import practice_topic_ml  # noqa: E402,F401
import practice_topic_services  # noqa: E402,F401
import practice_topic_sql_a  # noqa: E402,F401
import practice_topic_sql_b  # noqa: E402,F401
import practice_topic_sql_c  # noqa: E402,F401

PREFIX = "topic:"
TECHS = ("ai-ml", "database", "mysql", "postgresql", "sqlite")

# Existing graded coding labs, by the topics they are about.
EXISTING = {
    # ai-ml
    "ml-feature-scale": "features", "ml-serving-parity": "features drift inference", "aiml-tokenizer-bow": "features dataset",
    "ml-target-leakage": "features validation dataset", "aiml-cosine-similarity": "features metrics", "aiml-tfidf-scoring": "features",
    "ml-nan-loss": "training", "ml-grad-clip-explode": "training", "ml-lr-schedule-range": "training", "aiml-gradient-step": "training",
    "ml-overfit-underfit": "training validation", "ml-train-val-split": "validation dataset", "ml-label-noise": "validation dataset",
    "ml-eval-harness": "metrics validation", "ml-class-imbalance": "metrics dataset", "ml-canary-rollback": "model-save inference",
    "ml-seeds-reproducible": "model-save training", "ml-inference-deadline": "inference", "ml-microbatch-latency": "inference",
    "ml-eval-mode-layers": "inference model-save", "ml-drift-psi": "drift metrics", "ml-rag-retrieval": "prompting",
    "ml-agent-loop-forever": "agents", "ml-agent-wrong-tool": "agents prompting", "ml-dedupe-normalize": "dataset features",
    "aiml-knn-classifier": "training inference",
    # database (SQLite engine)
    "database-pitr-restore-plan-from-catalogue": "restore backup", "database-backup-retention-gfs-prune": "backup storage",
    "database-connection-pool-budget": "pooling", "database-replica-routing-read-your-writes": "replication",
    "database-replication-lag-incident-windows": "replication monitoring", "database-index-audit-drop-the-dead-weight": "indexes",
    "dbx-minimal-index-set": "indexes query-plan", "dbx-sargable-day-filter": "query-plan indexes",
    "database-capacity-days-until-full": "storage monitoring", "database-retention-rollup-then-purge": "storage",
    "dbx-atomic-transfer-trigger": "locks", "dbx-no-double-booking": "locks", "dbx-audit-history-triggers": "monitoring",
    # mysql
    "my-deadlock-lock-order-audit": "locks innodb", "mysql-transaction-deadlock": "locks innodb",
    "my-mysqld-wont-start-two-config-faults": "innodb", "my-build-gtid-replica-from-scratch": "replication",
    "my-replica-seconds-behind-lies": "replication", "my-replica-stopped-duplicate-key-gtid": "replication",
    "my-promote-replica-drain-relay-log-first": "replication", "mysql-replication-lag": "replication",
    "my-account-host-shadowing": "users-grants", "my-grants-least-privilege-three-accounts": "users-grants",
    "my-app-account-locked-and-expired": "users-grants", "mysql-grant-revoked": "users-grants", "mysql-backup-failed": "backup",
    "my-enable-binlog-restart-config": "backup replication", "my-restore-silently-loses-rows": "restore backup",
    "my-binlog-purge-disk-full-slowest-replica": "replication backup", "mysql-partition-prune": "partitioning",
    "my-slow-log-enable-and-index": "slow-query indexes performance-schema", "my-slow-log-index-candidates": "slow-query performance-schema",
    "my-explain-using-temporary-group-by-index": "indexes slow-query", "my-covering-index-wide-table": "indexes slow-query",
    "mysql-index-missing": "indexes slow-query", "mysql-explain-full-scan": "slow-query indexes",
    "my-tmp-tables-spill-to-disk-min-of-two": "performance-schema innodb", "mysql-charset-mismatch": "charset",
    "my-emoji-rejected-utf8mb3-convert": "charset", "my-lock-wait-kill-the-blocker": "innodb performance-schema",
    "my-too-many-connections-stale-sleepers": "performance-schema", "my-processlist-connection-hogs": "performance-schema",
    "my-duplicate-payments-idempotency-key": "innodb indexes",
    # postgresql
    "pg-role-connection-limit-pool-budget": "roles", "pg-hba-reject": "pg-hba", "pg-hba-first-match-wins-reload": "pg-hba",
    "pg-extension-missing": "extensions", "pg-stat-statements-preload-restart-index": "extensions",
    "pg-replication-slot-abandoned-retains-wal": "replication wal", "pg-replication-slot": "replication wal",
    "pg-promote-standby-replay-paused": "replication wal", "pg-logical-slot-needs-wal-level-logical": "replication wal",
    "pg-wal-archive-command-typo-fills-disk": "wal", "pgx-replica-read-your-writes": "replication",
    "pg-roles-least-privilege-default-privileges": "roles schemas", "pgx-grant-least-privilege-roles": "roles schemas",
    "pg-role-valid-until-expired-password": "roles", "pg-idle-in-transaction-blocks-vacuum": "vacuum",
    "pg-vacuum-bloat": "vacuum", "pgx-autovacuum-trigger-math": "vacuum", "pg-statistics-stale": "query-plan vacuum",
    "pgx-partial-index-job-queue": "indexes query-plan", "pgx-json-expression-index": "indexes query-plan",
    "pg-jsonb-index": "indexes query-plan", "pg-create-index-concurrently-invalid-leftover": "indexes",
    "pg-partition-key": "partitioning",
}
PART_TAGS = {"fix", "hands-on"}


def topic_of(slug: str, tech: str) -> tuple[str, str]:
    """(kind, topic): kind is 'topic', 'generic' (any topic of the technology) or 'service' (its own ticket)."""
    if re.fullmatch(rf"{tech}-lab-\d+", slug):
        return "generic", tech
    named = {"ml-hyperparam-grid": "hyperparam", "ml-pipeline-pickle": "pickle"}
    if slug in named:
        return "topic", named[slug]
    m = re.match(rf"^academy-{tech}-\d{{3}}-[a-z]+-(.+?)(?:-\d+)?$", slug)
    if m:
        return "topic", m.group(1)
    return "service", slug


# Parts that are about one database, whatever dialect their spec declares. A lab of the other database must not use them.
ONE_DATABASE = {
    "postgresql": ("pg-", "pgx-", "topic:vac-", "topic:wal-", "topic:hba-", "topic:ext-preload"),
    "mysql": ("my-", "mysql-", "topic:innodb-", "topic:cs-4byte", "topic:repl-purge", "database-pitr-restore"),
}


def wrong_database(part: str, tech: str) -> bool:
    other = {"mysql": "postgresql", "postgresql": "mysql"}.get(tech)
    return bool(other) and part.startswith(ONE_DATABASE[other])


def mixes_databases(parts) -> bool:
    """True when one lab would hold a MySQL ticket and a PostgreSQL ticket (also in the cross-engine `database` technology)."""
    ids = [PREFIX + p if p in T.FAMILIES else p for p in parts]
    return all(any(i.startswith(prefixes) for i in ids) for prefixes in ONE_DATABASE.values())


def on_topic(part: str, kind: str, topic: str, sc: dict) -> bool:
    if part.startswith(PREFIX):
        fam = T.FAMILIES[part[len(PREFIX):].split("@")[0]]
        return topic in fam["topics"] or kind == "generic"
    if kind == "generic":
        if topic == "sqlite":
            return sc[part]["_tech"] == "sqlite"
        return sc[part]["_tech"] == topic
    return topic in EXISTING.get(part, "").split()


def family_part(pid: str) -> tuple[dict, dict]:
    fid, n = pid[len(PREFIX):].split("@")
    return T.part(fid, int(n))


def load_part(pid: str, sc: dict, refs: dict):
    if pid.startswith(PREFIX):
        d, ref = family_part(pid)
    else:
        d, ref = sc[pid], refs[pid]
    return d, ref


def assemble(parts: list, sc: dict, refs: dict):
    """(part dicts, coding_spec, reference) or None when the two cannot share one workspace."""
    loaded = [load_part(p, sc, refs) for p in parts]
    if len(loaded) == 1:
        d, ref = loaded[0]
        return [d], dict(d["coding_spec"]), dict(ref)
    a, b = (lib.part_info(d, ref) for d, ref in loaded)
    if not lib.compatible(a, b):
        return None
    spec, reference = lib.compose(a, b)
    return [d for d, _ in loaded], spec, reference


def reference(entry: dict, sc: dict, solutions: dict) -> dict:
    """The reference solution of a lab with topic tickets (used by backend/tests/labsim/providers.py)."""
    refs = {p: solutions[p].data for p in entry["parts"] if not p.startswith(PREFIX)}
    return assemble(entry["parts"], sc, refs)[2]


def scenario(lab: dict, parts: list, spec: dict, ref: dict, kind: str, topic: str) -> dict:
    data = A.build(lab, parts, spec)
    tags = [lab["_tech"], "fix", "hands-on", topic if kind == "topic" else None]
    for d in parts:
        tags += [t for t in d.get("tags") or [] if t not in PART_TAGS and t not in tags]
    data["tags"] = list(dict.fromkeys(t for t in tags if t))
    for key in ("environment", "linked_tutorial"):
        if not data.get(key) and lab.get(key):
            data[key] = lab[key]
    if len(parts) == 1:
        d = parts[0]
        h = [x["content"] for x in d["hints"]]
        texts = [f"Where to look. {h[0]}", f"What has to be true when you are done: {d['summary']}.", f"Approach. {h[1]}",
                 f"Read the failing check names: each states one behaviour that {d['title']!r} still gets wrong.", f"Near-solution. {h[2]}"]
        data["title"], data["summary"] = d["title"], d["summary"]
        data["description"] = (f"CONTEXT: One ticket from the on-call queue.\n\nSYMPTOM: {d['initial_state']}\n\nOBJECTIVE: {spec['instructions']}\n\n"
                               f"LIMITATIONS: {d['limitations'][0]}")
        data["initial_state"] = d["initial_state"]
        data["hints"] = [{"order": i + 1, "cost": (0, 10, 25, 40, 60)[i], "content": t} for i, t in enumerate(texts)]
        data["solution_explanation"] = d["solution_explanation"]
        data["solution"]["summary"] = d["solution"]["summary"]
    for path, text in ref.items():
        data["hints"][-1]["content"] += f"\n\nReference solution ({path}):\n{text.rstrip()}\n"
    return data


# ── grading a candidate the way the app does ─────────────────────────────────

def grade(spec: dict, files: dict):
    from apps.labs.code_exec import compose_user_code_from_files, grade_submission
    from apps.public_api.views import sql_lab_inputs
    all_files = {f["path"]: f["content"] for f in spec["files"]}
    all_files.update(files)
    fixture, cfg, cfg0 = "", None, None
    if spec["language"] == "sql" and spec.get("dialect"):
        fixture, code, cfg, cfg0 = sql_lab_inputs(spec, {"files": all_files})
    else:
        code = compose_user_code_from_files(all_files, spec["entrypoint"])
    tests = [{"name": t["name"], "code": t["code"], "hidden": h} for h, k in ((False, "visible_tests"), (True, "hidden_tests")) for t in spec.get(k) or []]
    return grade_submission(spec["language"], code, tests, timeout=spec.get("timeout", 8), dialect=spec.get("dialect"), fixture=fixture,
                            files=cfg, files0=cfg0, authoring_language=spec["language"])


_PROVEN: dict = {}


def proven(spec: dict, ref: dict) -> str:
    key = hashlib.sha256(json.dumps([spec, ref], sort_keys=True).encode()).hexdigest()
    if key not in _PROVEN:
        _PROVEN[key] = _proven(spec, ref)
    return _PROVEN[key]


def _proven(spec: dict, ref: dict) -> str:
    if grade(spec, {}).all_passed:
        return "the untouched lab passes"
    got = grade(spec, ref)
    if not got.all_passed:
        return "the reference fails: " + (got.error or "; ".join(f"{o.name}: {o.message}" for o in got.outcomes if not o.passed))[:240]
    return ""


# ── choosing ─────────────────────────────────────────────────────────────────

def variant(fid: str, uses: collections.Counter, other_domain: int | None) -> int:
    n = uses[fid]
    while other_domain is not None and n % len(T.DOMAINS) == other_domain:
        n += 1
    return n


def candidates(slug: str, kind: str, topic: str, tech: str, sc: dict, used: set, usage: collections.Counter):
    if kind == "service":
        yield [f"svc-{slug}"]
        return
    if kind == "generic":
        fams = [f for f, m in T.FAMILIES.items() if not f.startswith("svc-") and (tech == "ai-ml") == (m["kind"] == "py")]
        old = [s for s in EXISTING if s in sc and sc[s]["_tech"] == tech]
        pairs = [(a, b) for a in old for b in fams if not (wrong_database(a, tech) or wrong_database(PREFIX + b, tech))]
    else:
        fams = [f for f, m in T.FAMILIES.items() if topic in m["topics"]]
        old = [s for s, ts in EXISTING.items() if s in sc and topic in ts.split()]
        pool = old + fams
        pool = [x for x in pool if not wrong_database(x if x in sc else PREFIX + x, tech)]
        fams = [f for f in fams if f in pool]
        pairs = [(a, b) for i, a in enumerate(pool) for b in pool[i + 1:]] or [(a,) for a in fams]   # one family: one ticket

    def key(p):
        new = sum(x in T.FAMILIES for x in p)
        return (frozenset(p) in used, max(usage[x] for x in p), sum(usage[x] for x in p), -min(new, 1),
                hashlib.sha1(f"{slug}{p}".encode()).hexdigest())

    for p in sorted(pairs, key=key):
        if not mixes_databases(p):
            yield list(p)


def select(mine: list, table: dict, sc: dict, refs: dict, check, report: bool = True):
    used, usage, uses, chosen = set(), collections.Counter(), collections.Counter(), {}
    before = after = 0
    kept, rejected, verdicts = [], collections.Counter(), {}

    for slug in mine:
        tech = sc[slug]["_tech"]
        kind, topic = topic_of(slug, tech)
        old = table[slug]["parts"]
        was = any(on_topic(p, kind, topic, sc) for p in old)
        before += was
        if kind == "generic" and was and not mixes_databases(old) and not any(p.startswith(PREFIX) or wrong_database(p, tech) for p in old):
            kept.append(slug)                      # already grades a fault of its technology
            after += 1
            continue
        for pair in candidates(slug, kind, topic, tech, sc, used, usage):
            ids, domain = [], None
            for x in pair:
                if x in T.FAMILIES:
                    n = 0 if x.startswith("svc-") else variant(x, uses, domain)
                    domain = n % len(T.DOMAINS)
                    ids.append(f"{PREFIX}{x}@{n}")
                else:
                    ids.append(x)
            got = assemble(ids, sc, refs)
            if got is None:
                rejected["cannot share a workspace"] += 1
                continue
            parts, spec, ref = got
            why = check(spec, ref)
            if why:
                rejected[f"{' + '.join(pair)}: {why[:120]}"] += 1
                continue
            used.add(frozenset(pair))
            usage.update(pair)
            uses.update(x for x in pair if x in T.FAMILIES)
            chosen[slug] = (kind, topic, ids, parts, spec, ref)
            after += 1
            break
        else:
            if report:
                print("NO PART for", slug, kind, topic)
    return chosen, kept, rejected, before, after


def refresh(slugs: list, table: dict, sc: dict, refs: dict, args) -> int:
    """Same pairs, current text of the two source labs (their hints or data may have been corrected since)."""
    built = {s: assemble(table[s]["parts"], sc, A.references(sc)) for s in slugs}
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        why = dict(zip(built, ex.map(lambda g: "cannot share a workspace" if g is None else proven(g[1], g[2]), built.values())))
    updates, changed = {}, 0
    for slug, got in built.items():
        if why[slug]:
            print("NOT REFRESHED", slug, table[slug]["parts"], why[slug])
            continue
        parts, spec, ref = got
        data = A.build(sc[slug], parts, spec)
        for path, text in ref.items():
            data["hints"][-1]["content"] += f"\n\nReference solution ({path}):\n{text.rstrip()}\n"
        updates[slug] = {**table[slug], "title": data["title"], "ticket": data["summary"]}
        text = yaml.dump(data, Dumper=A.Dumper, sort_keys=False, allow_unicode=True, width=110)
        path = sc[slug]["_path"]
        if path.read_text(encoding="utf-8") != text:
            changed += 1
            if not args.dry:
                path.write_text(text, encoding="utf-8")
    if not args.dry:
        save(updates)
    print(f"refreshed {len(updates)} of {len(slugs)}, files changed {changed}")
    return 0


def save(updates: dict) -> None:
    """Change only our keys of the shared table, under a lock, atomically."""
    import fcntl  # Unix only, and only authoring needs it: the lab checker imports this module on Windows too

    with open(str(A.TABLE) + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = json.loads(A.TABLE.read_text())
        now.update(updates)
        fd, tmp = tempfile.mkstemp(dir=A.TABLE.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(now, indent=1, sort_keys=True) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, A.TABLE)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--only", action="append", help="rewrite just these labs")
    ap.add_argument("--refresh", action="store_true", help="rebuild labs made of two existing labs from those labs' current text")
    args = ap.parse_args()
    A.setup_django()
    import logging
    logging.disable(logging.CRITICAL)
    sc = A.load()
    table = json.loads(A.TABLE.read_text())
    mine = sorted((s for s, e in table.items() if e["engine"] == "code" and (not args.only or s in args.only)),
                  key=lambda s: (topic_of(s, sc[s]["_tech"])[0] == "generic", s))
    parts_scen = {s: sc[s] for s in EXISTING if s in sc}
    missing = [s for s in EXISTING if s not in sc]
    refs = {s: v for s, v in A.references(sc).items() if s in parts_scen}
    refs_missing = sorted(set(parts_scen) - set(refs))
    if missing or refs_missing:
        print("not usable as parts:", missing, refs_missing)
    for s in refs_missing:
        EXISTING.pop(s)
    for s in missing:
        EXISTING.pop(s)

    if args.refresh:
        return refresh([s for s in mine if not any(p.startswith(PREFIX) for p in table[s]["parts"])], table, sc, refs, args)

    # A first pass that assumes every candidate grades gives the likely choices; grade those in parallel, then choose for real.
    likely: list = []
    select(mine, table, sc, refs, lambda spec, ref: likely.append((spec, ref)) or "", report=False)
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        list(ex.map(lambda c: proven(*c), likely))
    chosen, kept, rejected, before, after = select(mine, table, sc, refs, proven)
    print(f"labs {len(mine)}  on topic before {before}  after {after}  rewritten {len(chosen)}  kept {len(kept)}")
    fams = collections.Counter(p[len(PREFIX):].split('@')[0] for c in chosen.values() for p in c[2] if p.startswith(PREFIX))
    olds = {p for c in chosen.values() for p in c[2] if not p.startswith(PREFIX)}
    both = sum(all(on_topic(p, c[0], c[1], sc) for p in c[2]) for c in chosen.values())
    print(f"topic families used {len(fams)}  existing graded labs reused as parts {len(olds)}  rewritten labs with every part on topic {both}")
    print("distinct part sets", len({frozenset(c[2]) for c in chosen.values()}), " distinct part-family sets",
          len({frozenset(p.split('@')[0] for p in c[2]) for c in chosen.values()}))
    for why, n in rejected.most_common(12):
        print("  rejected", n, why)
    if args.dry:
        return 0

    updates, changed = {}, 0
    for slug, (kind, topic, ids, parts, spec, ref) in chosen.items():
        lab = sc[slug]
        data = scenario(lab, parts, spec, ref, kind, topic)
        updates[slug] = {"engine": "code", "parts": ids, "title": data["title"], "ticket": data["summary"]}
        text = yaml.dump(data, Dumper=A.Dumper, sort_keys=False, allow_unicode=True, width=110)
        lab["_path"].write_text(text, encoding="utf-8")
        check = lab["_path"].parent / "check.sh"
        if not check.exists():
            check.write_text("#!/usr/bin/env bash\n# coding_mode lab - graded by hidden_tests via /code-validate/\nexit 0\n", encoding="utf-8")
            check.chmod(0o755)
        changed += 1
    save(updates)
    print("scenario files written:", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
