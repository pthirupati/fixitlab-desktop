"""Node.js server-side coding tasks, one per lab (read by scripts/build_coding_labs.py).

Each lab uses the sandbox's fs, path, events, stream, http and crypto modules; see backend/apps/labs/jsrealm.
"""
from coding_specs import _framework, _node_a, _node_b, _node_c, _node_d, _node_e

LABS = []
_lab = _framework.table("nodejs", LABS)


def _titled(key, title, *rest):
    # "Node HTTP: ..." for the academy series, "Node: ..." otherwise; the older fix/implement labs keep their titles.
    if not (isinstance(key, str) and key.startswith("nodejs-")) or key.startswith("nodejs-lab-"):
        title = ("Node " if ": " in title else "Node: ") + title
    _lab(key, title, *rest)


for _part in (_node_a, _node_b, _node_c, _node_d, _node_e):
    _part.add(_titled)
