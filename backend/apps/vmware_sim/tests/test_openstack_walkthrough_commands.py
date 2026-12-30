"""The command lines a composed OpenStack lab shows must do the work when typed in its cloud shell."""

from django.core.cache import cache
from django.test import TestCase

from apps.vmware_sim import openstack_engine as oe
from apps.vmware_sim import openstack_labs_practice as practice
from apps.vmware_sim.openstack_practice_faults import BY_KEY
from apps.vmware_sim.openstack_practice_map import MAP

RULE_ID = "<ID of the 0.0.0.0/0 rule>"
NEW_FIP = "<the address the previous command printed>"


class WalkthroughCommandTests(TestCase):
    def test_every_fault_is_fixed_by_its_shown_commands(self):
        for key, fault in BY_KEY.items():
            with self.subTest(fault=key):
                cache.clear()
                slug = next(s for s, keys in MAP.items() if key in keys)
                sid = f"walk-{key}"
                oe.drop_session(sid)
                oe.get_state(sid, slug)
                practice.start(sid, slug)
                self.assertFalse(fault.pred(oe._load(sid)["state"])[0], "passes before the work")
                for line in fault.cli:
                    if RULE_ID in line:
                        group = next(g for g in oe._load(sid)["state"]["security_groups"] if g["name"] == "jump-sg")
                        rule = next(r for r in group["rules"] if r["direction"] == "ingress" and r["port_min"] == 22)
                        line = line.replace(RULE_ID, rule["id"])
                    if NEW_FIP in line:
                        line = line.replace(NEW_FIP, oe._load(sid)["state"]["floating_ips"][-1]["address"])
                    result = oe.run_command(sid, line)
                    self.assertTrue(result["ok"], f"{line}: {result.get('stderr') or result.get('error')}")
                    practice.settle(sid)
                passed, why = fault.pred(oe._load(sid)["state"])
                self.assertTrue(passed, why)
                if fault.keep:
                    self.assertTrue(*fault.keep(oe._load(sid)["state"]))
