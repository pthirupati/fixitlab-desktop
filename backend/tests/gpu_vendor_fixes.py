"""The documented fix of every NVIDIA (nv-*) and AMD (amd-*) lifecycle lab, as the lines a learner would type."""
from apps.vmware_sim.gpu_vendor_specs import SPECS

FIXES = {slug: spec["solution"] for slug, spec in SPECS.items()}
