#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Turn the container-group practice labs into graded labs: write each lab's fault plan, scenario.yaml and check.sh.

The faults live in `apps/vmware_sim/practice_<tech>.py`; everything a learner reads is generated from the same fault
objects that plant and grade the lab, so the text cannot describe a task that is not checked. Idempotent.
"""
from __future__ import annotations

import importlib
import os
import pathlib
import pprint
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
APP = ROOT / "backend" / "apps" / "vmware_sim"

# A series whose name the console cannot fully model says so, instead of letting the lab's identifier imply it.
NOT_MODELLED = {
    ("grafana", "loki"): "Loki is modelled as a datasource connection only: LogQL queries and log panels are not modelled.",
    ("grafana", "provisioning"): "Only data source provisioning files are modelled: dashboard and alerting provisioning files are not.",
}


STUB = """#!/usr/bin/env bash
# Graded lab: validation runs in-process through the {engine} lab registry, on the simulated state.
# This stub only satisfies the scenario file contract.
exit 0
"""


def _academy_topic(slug, data):
    return re.sub(r"-\d+$", "", re.sub(r"^academy-[a-z-]+?-\d{3}-", "", slug))


TECHS = {
    "docker": {
        "prefix": "Docker", "sim": "docker", "consoles": ["docker"], "topic": _academy_topic,
        "env": "A single lab Docker host with a Docker CLI terminal, a project folder in a file editor, and container, image, network "
               "and volume inventories. All commands run in the lab environment; no real containers are started.",
        "limits": "A model of a Docker host, not a real daemon: applications are scripted behaviours and time is a logical clock.",
        "reference": "docker-containers-zero-hero",
    },
    "kubernetes": {
        "prefix": "Kubernetes", "sim": "kubernetes", "consoles": None, "topic": _academy_topic,
        "env": "A training cluster (one control plane, three workers, metrics-server where needed) with a kubectl terminal and a "
               "console showing namespaces, workloads, services and events.",
        "limits": "A training model of Kubernetes v1.30 semantics, not a real cluster: container behaviour comes from a small contract per image and timings are instant.",
        "reference": "kubernetes-platform-zero-hero",
    },
    "service-mesh": {
        "prefix": "Service mesh", "sim": "generic", "consoles": ["mesh"], "topic": _academy_topic,
        "env": "A training mesh on an Istio-like model: namespaces with deployments, services and sidecars, one editable manifest per "
               "namespace, and a terminal with kubectl, istioctl and curl.",
        "limits": "A model of Istio semantics, not Istio or Envoy: requests are synthetic probes and latencies are scripted.",
        "reference": "kubernetes-deep-zero-hero",
    },
    "opentelemetry": {
        "prefix": "OpenTelemetry", "sim": "generic", "consoles": ["otel"], "topic": _academy_topic,
        "env": "A shop of four instrumented services exporting through one OpenTelemetry Collector to Tempo, Prometheus and Loki; "
               "collector.yaml and services.yaml are editable, and a terminal and backend viewers are provided.",
        "limits": "A model of an OpenTelemetry pipeline, not the real Collector or SDKs: telemetry is a deterministic synthetic stream.",
        "reference": "jaeger-tracing-zero-hero",
    },
    "prometheus": {
        "prefix": "Prometheus", "sim": "prometheus", "consoles": None, "topic": _academy_topic,
        "env": "FixitLab's Prometheus stack: a Prometheus server with prometheus.yml and rule files, Alertmanager and exporters, "
               "and a Lab workbench to edit configuration, reload services, query and wait for alert timers.",
        "limits": "A training model of Prometheus and Alertmanager, not the real products: series are authored for the lab, there is no history, "
                  "a virtual clock moves only when you press Wait, and nothing is sent anywhere.",
        "reference": "prometheus-fundamentals",
    },
    "grafana": {
        "prefix": "Grafana", "sim": "grafana", "consoles": None, "topic": _academy_topic,
        "env": "FixitLab's Grafana stack: Grafana over a Prometheus datasource with exporters, dashboards, alert rules, contact points and "
               "a notification policy, plus a Lab workbench to edit their JSON models.",
        "limits": "A training model of Grafana, not the real product: objects are edited as JSON models, the time range is fixed and "
                  "nothing is sent anywhere.",
        "reference": "grafana-fundamentals",
    },
}


def load(tech):
    out = {}
    for path in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
        text = path.read_text(encoding="utf-8")
        if "retired_reason" in text or f"graded_family: {tech}-practice" in text:
            data = yaml.safe_load(text)
            out[data["slug"]] = (path, data)
    return out


def write_plan(tech, labs, mod):
    from apps.vmware_sim.practice_ctr_combo import plan, retopic
    path = APP / f"practice_{tech.replace('-', '_')}_plan.py"
    name = f"apps.vmware_sim.{path.stem}"
    current = importlib.import_module(name).PLAN
    known = {f.key for f in mod.FAULTS}
    cfg = TECHS[tech]
    if set(current) == set(labs) and all(set(v) <= known for v in current.values()):
        new = retopic(current, mod.FAULTS, mod.TOPICS)
        if new == current:
            return current
    else:
        new = retopic(plan([(s, cfg["topic"](s, d), d.get("difficulty", "medium")) for s, (_, d) in labs.items()], mod.FAULTS),
                      mod.FAULTS, mod.TOPICS)
    path.write_text("# Written by scripts/practice_containers_authoring.py: which faults each lab plants.\n"
                    "PLAN: dict[str, list[str]] = " + pprint.pformat(dict(sorted(new.items())), width=140) + "\n", encoding="utf-8")
    return new


def build(tech, slug, old, faults):
    from apps.vmware_sim import practice_ctr_combo as pc
    cfg = TECHS[tech]
    title = pc.title_of(cfg["prefix"], faults)
    symptom = "\n".join(f"{i}. {f.symptom}" for i, f in enumerate(faults, 1))
    summary = "Resolve every reported problem: " + "; ".join(f.task for f in faults) + "."
    d = dict(old)
    for key in ("is_active", "retired_reason", "guided_mode", "verify_hint"):
        d.pop(key, None)
    d["title"] = title
    if tech == "docker" and d.get("category") == "Build":   # these labs repair a fault; "Build" mislabelled them
        d["category"] = "Fix"
    d["scenario_type"] = "fix"
    d["lab_mode"] = "simulation"
    d["simulation_type"] = cfg["sim"]
    if cfg["consoles"]:
        d["consoles"] = cfg["consoles"]
    else:
        d.pop("consoles", None)
    d["graded_family"] = f"{tech}-practice"
    d["description"] = (f"CONTEXT: {len(faults)} problems were reported against this environment.\n\nENVIRONMENT: {cfg['env']}\n\n"
                        f"SYMPTOM:\n{symptom}\n\nOBJECTIVE: {summary}\n\n"
                        "HOW IT IS GRADED: every task in the checklist must be true on the live environment, and the healthy "
                        "workloads must be left undisturbed.\n\n"
                        f"LIMITATIONS: {cfg['limits']}")
    d["initial_state"] = symptom
    d["summary"] = summary
    d["objectives"] = pc.objectives_of(faults)
    d["what_you_will_learn"] = [f.learn for f in faults]
    d["hints"] = [{"order": i + 1, "cost": c, "content": t} for i, (c, t) in enumerate(pc.hints_of(faults))]
    d["tasks"] = [{"id": "task_1", "title": title, "description": summary, "background": symptom,
                   "validation": {"type": "custom_script", "script": "check.sh",
                                  "error_message": "Not every reported problem is resolved yet."}}]
    d["solution"] = {"summary": pc.solution_of(faults), "files_changed": [f[1] for x in faults for f in x.fix if not isinstance(f, str) and f[0] == "edit"],
                     "commands_run": [s for x in faults for s in x.fix if isinstance(s, str)], "reference_docs": cfg["reference"]}
    d["solution_explanation"] = pc.explanation_of(faults)
    extra = NOT_MODELLED.get((tech, importlib.import_module("apps.vmware_sim.practice_kit").series(slug)))
    if extra:
        d["description"] += " " + extra
    d["limitations"] = [cfg["limits"], *([extra] if extra else [])]
    return d


def main(techs):
    import django
    django.setup()
    for tech in techs:
        mod = importlib.import_module(f"apps.vmware_sim.practice_{tech.replace('-', '_')}")
        labs = load(tech)
        plan = write_plan(tech, labs, mod)
        by_key = {f.key: f for f in mod.FAULTS}
        changed = 0
        for slug, (path, old) in labs.items():
            faults = [by_key[k] for k in plan[slug]]
            doc = build(tech, slug, old, faults)
            apply = getattr(mod, "APPLY", None)
            if apply:                                   # the fixes are file edits: show how to apply them
                tail = "\n" + "\n".join(apply)
                doc["solution"]["commands_run"] = apply
                doc["solution"]["files_changed"] = ["collector.yaml", "services.yaml"]
                doc["solution"]["summary"] += tail
                doc["hints"][-1]["content"] += tail
                doc["solution_explanation"] += "\n\nThen:" + tail
            text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=110)
            stub = STUB.format(engine=TECHS[tech]["prefix"])
            check = path.parent / "check.sh"
            if path.read_text(encoding="utf-8") != text or not check.exists() or check.read_text() != stub:
                path.write_text(text, encoding="utf-8")
                check.write_text(stub, encoding="utf-8")
                check.chmod(0o755)
                changed += 1
        print(f"{tech}: {len(labs)} labs, {changed} written")


if __name__ == "__main__":
    main(sys.argv[1:] or list(TECHS))
