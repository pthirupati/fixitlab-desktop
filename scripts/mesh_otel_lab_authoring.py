#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the rebuilt OpenTelemetry and service-mesh labs and retire their template clones.

Specs: `scripts/mesh_otel_specs.py`. Title, ticket text and the task list (and therefore the guided steps) always come from the lab
registries (`apps.vmware_sim.otel_labs*` / `mesh_labs*`), so the text the learner reads can never describe a task the grader does not check.

Retires every other active scenario of both technologies (marker graders `grep -q FIXED-OK ...`, `systemctl is-active nginx; exit 0`,
see scripts/mesh_otel_lab_audit.py): `is_active: false` + `retired_reason` are appended, content is kept.

Usage: backend/.venv/bin/python scripts/mesh_otel_lab_authoring.py [slug ...]
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

from lab_environment import ensure_environment

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

TECHS = {
    "opentelemetry": {"console": "otel", "template": "academy-opentelemetry-001-learn-traces", "prefix": "academy-opentelemetry-", "label": "OpenTelemetry",
                      "env": ("FixitLab's OpenTelemetry console: a Collector configuration (collector.yaml), the per-service SDK environment (services.yaml) and "
                              "read-only backends (traces, metrics, logs) fed by a deterministic synthetic workload of 60 shop requests."),
                      "stub": ("# OpenTelemetry configuration lab: validation runs in-process through apps.vmware_sim.otel_labs (validate_otel_lab), graded on what\n"
                               "# ARRIVES at the backends after the applied Collector and SDK configuration processed the synthetic telemetry. This stub only satisfies\n"
                               "# the scenario file contract.\nexit 0\n"),
                      "ref": "opentelemetry-collector"},
    "service-mesh": {"console": "mesh", "template": "academy-service-mesh-001-learn-sidecar", "prefix": "academy-service-mesh-", "label": "service mesh",
                     "env": ("FixitLab's service-mesh console: Istio-style manifests you edit and apply, kubectl/istioctl/curl equivalents and a deterministic model "
                             "of sidecar and gateway routing, mTLS and authorization over a small shop cluster."),
                     "stub": ("# Service-mesh configuration lab: validation runs in-process through apps.vmware_sim.mesh_labs (validate_mesh_lab), graded by probes sent\n"
                              "# through the model of the APPLIED objects and cluster state. This stub only satisfies the scenario file contract.\nexit 0\n"),
                     "ref": "istio-traffic-management"},
}
RETIRED = ("Template clone graded by a marker file or an unrelated service check (see scripts/mesh_otel_lab_audit.py and docs/implementation-progress.md); "
           "replaced by the graded otel-* / mesh-* configuration labs")


def guided_steps(tasks: list[dict]) -> list[dict]:
    steps = []
    for i, t in enumerate(tasks, 1):
        title = t["text"] if len(t["text"]) <= 80 else t["text"][:79] + "…"
        steps.append({"step": i, "task": t["id"], "command": f"# task:{t['id']}", "next_on": "task_check", "title": title,
                      "instruction": f"{t['do']} Press Check this task when you are done; the check reads the live state of the environment.",
                      "expected_output": t["text"]})
    return steps


def build(tech: str, slug: str, spec: dict, old: dict, lab: dict, tasks: list[dict], limits: list[str]) -> dict:
    cfg = TECHS[tech]
    d = dict(old)
    d.update(title=lab["title"], difficulty=spec["difficulty"], jira_priority=spec["priority"], time_limit=spec["minutes"] * 60,
             estimated_minutes=spec["minutes"], xp_reward=spec["xp"], summary=spec["summary"], tags=spec["tags"], what_you_will_learn=spec["learn"])
    d["is_free"] = old.get("is_free", False)
    d["simulation_type"] = "generic"
    d["consoles"] = [cfg["console"]]
    d["description"] = (
        f"CONTEXT: {lab['ticket']}\n\nENVIRONMENT: {cfg['env']}\n\nSYMPTOM: {spec['symptom']}\n\nOBJECTIVE: {spec['summary']}\n\n"
        "HOW IT IS GRADED: every task in the checklist must be true on the live state of the environment, derived from what the applied configuration "
        "does with the workload (data that arrives, requests that succeed or are refused). Strings in the files never pass a task and there is no "
        "one-click fix. The checklist updates as you work and each task can be checked on its own.\n\n"
        "LIMITATIONS: " + " ".join(limits))
    d["initial_state"] = spec["symptom"]
    d["objectives"] = spec["objectives"]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(spec["hints"])]
    d["guided_mode"] = {"authored": True, "enabled": True, "steps": guided_steps(tasks)}
    d["tasks"] = [{"id": "task_1", "title": lab["title"], "description": spec["summary"], "background": spec["symptom"],
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": spec["fail"]}}]
    d["solution"] = {"summary": spec["solution"], "files_changed": [], "commands_run": [spec["solution"]], "reference_docs": cfg["ref"]}
    d["limitations"] = limits
    for k in ("is_active", "retired_reason", "scenario_type"):
        d.pop(k, None)
    d["scenario_type"] = "fix"
    return d


def retire(path: pathlib.Path) -> bool:
    text = path.read_text(encoding="utf-8")
    if "\nis_active: false" in text:
        return False
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text + f"is_active: false\nretired_reason: {RETIRED}\n", encoding="utf-8")
    return True


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import mesh_labs as ml
    from apps.vmware_sim import otel_labs as ol
    from mesh_otel_specs import MESH, OTEL

    ol.LABS._load()
    ml.LABS._load()
    wrote = 0
    for tech, specs, reg in (("opentelemetry", OTEL, ol.LABS), ("service-mesh", MESH, ml.LABS)):
        scen = ROOT / "scenarios" / tech
        by_slug = {}
        for f in glob.glob(str(scen / "*" / "scenario.yaml")):
            d = yaml.safe_load(open(f))
            by_slug[d["slug"]] = (pathlib.Path(f), d)
        for slug, spec in specs.items():
            if only and slug not in only:
                continue
            if slug not in reg.labs:
                print("skip (no registered lab):", slug)
                continue
            lab = reg.labs[slug]
            if slug in by_slug:
                path, old = by_slug[slug]
            else:
                new_dir = scen / slug
                new_dir.mkdir(exist_ok=True)
                old = dict(by_slug[TECHS[tech]["template"]][1], slug=slug)
                path = new_dir / "scenario.yaml"
            tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in lab["tasks"]]
            path.write_text(yaml.safe_dump(ensure_environment(build(tech, slug, spec, old, lab, tasks, lab["limitations"])), sort_keys=False, allow_unicode=True, width=110),
                            encoding="utf-8")
            (path.parent / "check.sh").write_text("#!/usr/bin/env bash\n" + TECHS[tech]["stub"], encoding="utf-8")
            (path.parent / "check.sh").chmod(0o755)
            wrote += 1
            print("wrote", slug)
        if not only:
            n = sum(retire(p) for s, (p, _) in sorted(by_slug.items()) if s not in specs)
            print(f"{tech}: retired {n}")
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
