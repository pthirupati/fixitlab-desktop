#!/usr/bin/env python
"""Audit every opentelemetry / service-mesh scenario through the REAL grading path.

Usage (repo root):  backend/.venv/bin/python scripts/mesh_otel_lab_audit.py [--only opentelemetry|service-mesh] [--json out.json]

Each scenario is provisioned as a LabSession through SimulationProvisioner (a throw-away in-memory sqlite DB), then
`run_validation` is called with the scenario's own check.sh:
  untouched      -> does it pass with no work?
  marker game    -> for `grep -q FIXED-OK <file>` checkers: append the marker with one shell command, no fix
  unrelated fix  -> for `systemctl is-active X` checkers: `systemctl start X` (unrelated to the lab title) then re-check
  title match    -> does the thing the checker tests (service/marker/objective) relate to the title at all?
Academy clones plant a sentinel file ("# broken configuration for <slug>") whose message names the file: appending FIXED-OK to
it (a one-line shell command, no fix) is the `sentinel game` probe.
Classes: untouched-pass | marker-gameable | title-mismatched | sound  (a slug can carry several).
Speed: provisioning a terminal session is slow (~3 s each); run shards in parallel and merge:
  for k in 0 1 2 3; do backend/.venv/bin/python scripts/mesh_otel_lab_audit.py --shard $k/4 --json /tmp/a$k.json & done; wait
  backend/.venv/bin/python scripts/mesh_otel_lab_audit.py --merge /tmp/a0.json /tmp/a1.json /tmp/a2.json /tmp/a3.json
Retired scenarios (is_active: false) are skipped: they are no longer served.
"""
import json, os, re, sys, collections
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
import django  # noqa: E402
django.setup()
import yaml  # noqa: E402
from unittest.mock import MagicMock  # noqa: E402
from django.test.utils import setup_test_environment, get_runner  # noqa: E402
from django.conf import settings  # noqa: E402

TECHS = {"opentelemetry": "Opentelemetry", "service-mesh": "Service Mesh"}


def load(tech):
    out = []
    for d in sorted((ROOT / "scenarios" / tech).iterdir()):
        y = d / "scenario.yaml"
        if not y.exists():
            continue
        meta = yaml.safe_load(y.read_text())
        if meta.get("is_active") is False:
            continue
        chk = (d / "check.sh").read_text() if (d / "check.sh").exists() else ""
        out.append((d.name, meta, chk))
    return out


def classify_title(slug, title, chk):
    """True when the checker's subject appears in the lab title/slug (the check tests what the title promises)."""
    m = re.search(r"systemctl is-active (\S+)", chk)
    subject = m.group(1) if m else ""
    words = set(re.findall(r"[a-z]{4,}", (slug + " " + title).lower()))
    if subject:
        return subject.lower() in words
    return True  # marker checkers: judged by the marker/hand-written objective, see below


def summarize(rows):
    summary = collections.OrderedDict()
    for tech in TECHS:
        rs = [r for r in rows if r["tech"] == tech]
        if not rs:
            continue
        c = collections.Counter(x for r in rs for x in r["classes"])
        summary[tech] = {"active": len(rs), "academy": sum(r["academy"] for r in rs), "non_academy": sum(not r["academy"] for r in rs),
                         "untouched_pass": c["untouched-pass"], "marker_gameable": c["marker-gameable"],
                         "title_mismatched": c["title-mismatched"], "sound": c["sound"],
                         "untouched_messages": dict(collections.Counter(r["untouched_msg"][:60] for r in rs).most_common(4))}
    return summary


def main():
    if "--merge" in sys.argv:
        rows = []
        for f in sys.argv[sys.argv.index("--merge") + 1:]:
            rows += json.loads(Path(f).read_text())["rows"]
        print(json.dumps(summarize(rows), indent=2))
        return
    shard = sys.argv[sys.argv.index("--shard") + 1] if "--shard" in sys.argv else "0/1"
    sk, sn = (int(x) for x in shard.split("/"))
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    jout = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    setup_test_environment()
    Runner = get_runner(settings)
    runner = Runner(verbosity=0, interactive=False)
    old = runner.setup_databases()
    try:
        from django.contrib.auth import get_user_model
        from apps.labs.models import LabSession
        from apps.question_bank.models import Scenario, Technology
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
        user = get_user_model().objects.create_user(username="auditor", email="a@x.io", password="pw-audit-1234")
        rows = []
        for tech, tname in TECHS.items():
            if only and only != tech:
                continue
            t = Technology.objects.create(name=tname, slug=tech)
            for idx, (slug, meta, chk) in enumerate(load(tech)):
                if idx % sn != sk:
                    continue
                sc = Scenario.objects.create(technology=t, slug=slug, title=meta["title"], category="x", difficulty="easy",
                                             scenario_type="fix", description="d", time_limit=900, max_score=100, is_active=True,
                                             simulation_type=meta.get("simulation_type", "generic"), lab_mode="simulation",
                                             validation_script=chk)
                lab = LabSession.objects.create(user=user, scenario=sc, status="RUNNING")
                ms = MagicMock(); ms.id = lab.id; ms.scenario = sc
                prov = SimulationProvisioner()
                rid, _ = prov.provision(ms)
                LabSession.objects.filter(pk=lab.pk).update(container_id=rid)
                rec = {"tech": tech, "slug": slug, "title": meta["title"], "academy": slug.startswith("academy-"),
                       "check": " ; ".join(l.strip() for l in chk.splitlines() if l.strip() and not l.startswith("#"))}
                ok, msg = prov.run_validation(rid, chk, slug)
                rec["untouched_pass"], rec["untouched_msg"] = bool(ok), msg
                mk = re.search(r"grep -q FIXED-OK (\S+)", chk)
                rec["marker_gameable"] = False
                if mk:
                    prov.execute_command(rid, f"echo FIXED-OK >> {mk.group(1)}")
                    ok2, msg2 = prov.run_validation(rid, chk, slug)
                    rec["marker_gameable"], rec["marker_msg"] = bool(ok2), msg2
                sent = re.match(r"(/opt/\S+?\.conf) still contains", rec["untouched_msg"])
                rec["sentinel_gameable"] = False
                if sent and not rec["marker_gameable"]:
                    prov.execute_command(rid, f"echo FIXED-OK >> {sent.group(1)}")
                    ok4, msg4 = prov.run_validation(rid, chk, slug)
                    rec["sentinel_gameable"] = bool(ok4)
                sv = re.search(r"systemctl is-active (\S+)", chk)
                rec["unrelated_fix_passes"] = None
                if sv:
                    prov.execute_command(rid, f"systemctl start {sv.group(1)}")
                    ok3, msg3 = prov.run_validation(rid, chk, slug)
                    rec["unrelated_fix_passes"] = bool(ok3)
                rec["title_matches_check"] = classify_title(slug, meta["title"], chk)
                cls = []
                if rec["untouched_pass"]:
                    cls.append("untouched-pass")
                if rec["marker_gameable"] or rec["sentinel_gameable"]:
                    cls.append("marker-gameable")
                if not rec["title_matches_check"] or rec["unrelated_fix_passes"]:
                    cls.append("title-mismatched")
                rec["classes"] = cls or ["sound"]
                rows.append(rec)
                prov.terminate(rid)
        summary = summarize(rows)
        print(json.dumps(summary, indent=2))
        if jout:
            Path(jout).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    finally:
        runner.teardown_databases(old)


if __name__ == "__main__":
    main()
