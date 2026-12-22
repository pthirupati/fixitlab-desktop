"""Malformed input must be refused with a readable error and must never corrupt the cluster model (production safety)."""
import math
import random
import re
import uuid
from pathlib import Path

from django.test import SimpleTestCase

from apps.vmware_sim import netapp_engine as na

APPS = Path(__file__).resolve().parent.parent / "apps" / "vmware_sim"


def _all_actions() -> list[str]:
    src = "".join(f.read_text() for f in APPS.glob("netapp_*.py")) + (APPS / "fabric.py").read_text()
    acts: set[str] = set()
    for m in re.finditer(r'action (?:==|in) (\(?[^:\n]*)\:', src):
        acts |= set(re.findall(r'"([a-z_0-9]+)"', m.group(1)))
    return sorted(acts - {"login", "switch_user", "lock_login"})


def _invariants(st: dict) -> list[str]:
    out = []
    for v in st.get("volumes", []):
        if not (isinstance(v.get("size_gb"), (int, float)) and v["size_gb"] > 0 and math.isfinite(v["size_gb"])):
            out.append(f"volume {v['name']} has size {v.get('size_gb')}")
        if v.get("used_gb", 0) < 0:
            out.append(f"volume {v['name']} has negative usage")
    for a in st.get("aggregates", []):
        if a.get("used_gb", 0) < -0.01 or a.get("used_gb", 0) > a["size_gb"] + 0.01:
            out.append(f"aggregate {a['name']} used {a.get('used_gb')} of {a['size_gb']}")
    names = [v["name"] for v in st.get("volumes", [])]
    if len(names) != len(set(names)):
        out.append("duplicate volume names")
    return out


class MalformedInputTests(SimpleTestCase):
    def setUp(self):
        self.sid = str(uuid.uuid4())
        na.get_state(self.sid, "ontap-volume-offline")
        na.apply_action(self.sid, "login", {})

    def tearDown(self):
        na.drop_session(self.sid)

    def test_wrong_types_are_refused_not_raised(self):
        for action, payload in [
            ("create_volume", {"name": True, "svm": {"a": 1}}),
            ("resize_volume", {"name": "vol_web_data", "size_gb": "abc"}),
            ("add_export_rule", {"policy": "default", "clientmatch": -5}),
            ("delete_export_rule", {"policy": "default", "index": "abc"}),
            ("create_igroup", {"name": 3.5}),
            ("add_disks", {"node": "node-01", "count": ["x"]}),
            ("create_snapmirror", {"source": 7, "destination": None}),
        ]:
            res = na.apply_action(self.sid, action, payload)
            self.assertFalse(res["ok"], action)
            self.assertTrue(res["error"], action)

    def test_bad_envelope_is_refused(self):
        self.assertIn("payload", na.apply_action(self.sid, "resize_volume", ["x"])["error"])
        self.assertIn("Missing action", na.apply_action(self.sid, None, {})["error"])
        self.assertIn("Unknown action", na.apply_action(self.sid, "no_such_action", {})["error"])

    def test_a_refused_call_leaves_the_cluster_unchanged(self):
        before = na._load(self.sid)["state"]["volumes"]
        na.apply_action(self.sid, "create_volume", {"name": "newvol", "svm": "svm-prod", "aggregate": "aggr1", "size_gb": "abc"})
        self.assertEqual(na._load(self.sid)["state"]["volumes"], before)

    def test_random_mutations_never_crash_or_break_invariants(self):
        rng = random.Random(11)
        actions = _all_actions()
        sizes = [-5, 0, 1, 3.7, 10, 10 ** 9, 10 ** 30, "7", "abc", None, float("inf")]
        names = ["vol_web_data", "vol_db_data", "vol_dr_copy", "x", "", "a" * 70, "vol new", "💥", ["aggr1"], ["10.0.0.1"]]
        keys = ["name", "volume", "svm", "aggregate", "size_gb", "gb", "path", "igroup", "initiator", "policy", "id", "clients",
                "index", "host", "limit_gb", "hours", "qtree", "node", "aggregates", "source", "destination", "capacity_gb", "count"]
        for i in range(1500):
            payload = {k: rng.choice(sizes + names) for k in rng.sample(keys, rng.randint(1, 8))}
            na.apply_action(self.sid, rng.choice(actions), payload)  # must not raise
            if i % 50 == 0:
                self.assertEqual(_invariants(na._load(self.sid)["state"]), [])
        self.assertEqual(_invariants(na._load(self.sid)["state"]), [])

    def test_random_cli_never_crashes(self):
        rng = random.Random(5)
        objs = "volume lun snapmirror aggr storage vserver snapshot export-policy network cluster system qos cifs qtree quota igroup mount-test sim help".split()
        verbs = "show create delete modify resize online offline move rule map add remove initialize break resync start enable".split()
        flags = "-vserver -volume -size -new-size -path -igroup -policy -clientmatch -aggregate -name -host".split()
        vals = ["svm-prod", "vol_web_data", "aggr1", "10GB", "-5GB", "abc", "", "99999999999999999999", "💥", "\"q", "a;b", "--"]
        for _ in range(1500):
            toks = [rng.choice(objs)] + [rng.choice(verbs) for _ in range(rng.randint(0, 2))]
            for _ in range(rng.randint(0, 4)):
                toks += [rng.choice(flags), rng.choice(vals)]
            res = na.run_command(self.sid, " ".join(toks))
            self.assertIn("rc", res)
