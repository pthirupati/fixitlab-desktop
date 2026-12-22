#!/usr/bin/env python3  # run with backend/.venv/bin/python (needs Django, Python 3.10+)
"""Write scenario.yaml + check.sh for the dc2-* field-support labs from `dc_support_specs.SPECS` and the lab registry.

Reuses the builder of `datacenter_lab_authoring` (same scenario layout as the other physical-data-centre labs). The task
list, and therefore the guided "Check this task" steps, always comes from `apps/vmware_sim/datacenter_labs.LABS`.
"""
from __future__ import annotations

import glob
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

import datacenter_lab_authoring as base  # noqa: E402

SCEN = base.SCEN


def main(only: set[str] | None = None) -> int:
    import django
    django.setup()
    from apps.vmware_sim import datacenter_labs as vl
    import dc_support_specs
    vl._load_families()
    by_slug = {}
    for f in glob.glob(str(SCEN / "*" / "scenario.yaml")):
        d = yaml.safe_load(open(f))
        by_slug[d["slug"]] = (pathlib.Path(f), d)
    wrote = 0
    for slug, spec in dc_support_specs.SPECS.items():
        if only and slug not in only:
            continue
        if slug not in vl.LABS:
            print("skip (no registered lab):", slug)
            continue
        if slug in by_slug:
            path, old = by_slug[slug]
        else:
            _, tpl = by_slug[base.TEMPLATE_SLUG]
            (SCEN / slug).mkdir(exist_ok=True)
            old, path = dict(tpl, slug=slug), SCEN / slug / "scenario.yaml"
        tasks = [{"id": t[0], "text": t[1], "do": t[2]} for t in vl.LABS[slug]["tasks"]]
        doc = base.build(slug, spec, old, tasks)
        doc["is_active"] = True
        path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        (path.parent / "check.sh").write_text(base.STUB, encoding="utf-8")
        (path.parent / "check.sh").chmod(0o755)
        wrote += 1
        print("wrote", slug)
    return wrote


if __name__ == "__main__":
    main(set(sys.argv[1:]) or None)
