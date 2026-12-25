"""Topic faults behind the combined-ticket labs (apps/vmware_sim/gpu_topics*.py): each fault is real state that fails
untouched, its reference commands pass it, a runtime-only or unverified fix does not, and every combined-ticket lab of the
bare-metal and GPU engines uses faults of the topic in its slug. Catalog-wide end-to-end proof: tools/verify_labs.py."""
import re

from django.test import SimpleTestCase

from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_topics as T
from apps.vmware_sim import gpu_world as W
from apps.vmware_sim import practice_composites

ACADEMY = re.compile(r"^academy-(ai-infra|gpu|baremetal)-\d+-[a-z]+-(.+?)(?:-\d+)?$")
BM_TOPICS = {"ipmi": {"pass", "address", "manual", "ipmi15", "redfish", "privilege", "userdisabled", "bmclink"},
             "maas": {"locked", "recommission", "kernel", "staticip", "efi", "erase"}}


def world(key):
    S = W.base_world("topic-test")
    part = T.part(key)
    part["setup"](S)
    W.clean_trace(S)
    return S, part


def run(S, lines):
    for line in lines:
        sh.run_line(S, line)


def open_tasks(S, part):
    return [t[0] for t in part["tasks"] if not t[3](S)[0]]


class TopicFaultTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        T.load()

    def test_every_fault_fails_untouched_and_passes_with_its_reference(self):
        for key in T.FAULTS:
            with self.subTest(key):
                S, part = world(key)
                self.assertEqual(open_tasks(S, part), [t[0] for t in part["tasks"]])
                run(S, T.solution(key))
                self.assertEqual(open_tasks(S, part), [])
                for check in part["constraints"]:
                    self.assertEqual(check(S)[0], True)

    def test_runtime_only_fix_does_not_pass(self):
        S, part = world("gpu-persistence-mode-off")
        run(S, ["nvidia-smi -pm 1", "nvidia-smi"])
        self.assertEqual(open_tasks(S, part), ["persist", "verify"])
        run(S, ["reboot"])
        self.assertIn("fix", open_tasks(S, part))

    def test_config_edit_without_restart_does_not_pass(self):
        S, part = world("gpu-mig-profile-wrong")
        run(S, ["sed -i 's|all-3g.40gb|all-1g.10gb|' /etc/nvidia-mig-manager/config.env"])
        self.assertIn("fix", open_tasks(S, part))

    def test_bios_change_needs_a_job_and_a_power_cycle(self):
        S, part = world("baremetal-turbo-disabled")
        run(S, ["racadm set BIOS.ProcSettings.ProcTurboMode Enabled", "racadm serveraction powercycle"])
        self.assertIn("fix", open_tasks(S, part))

    def test_destroying_the_array_fails_the_constraint(self):
        S, part = world("raid-md-failed-member")
        run(S, ["mdadm --stop /dev/md0"])
        self.assertFalse(part["constraints"][0](S)[0])

    def test_topic_commands_leave_other_labs_alone(self):
        world("lxd-autostart")
        S = W.base_world("plain")
        self.assertEqual(sh.run_line(S, "virsh list")["exit"], 127)
        self.assertEqual(sh.run_line(S, "nvidia-smi -L")["exit"], 0)

    def test_every_server_lab_grades_the_topic_of_its_slug(self):
        entries = {s: e for s, e in practice_composites.table().items() if e["engine"] in ("bm_modules", "gpu")}
        self.assertGreater(len(entries), 400)
        for slug, entry in entries.items():
            match = ACADEMY.match(slug)
            if not match:
                continue
            topic = match.group(2)
            with self.subTest(slug):
                for p in entry["parts"]:
                    if entry["engine"] == "bm_modules":
                        self.assertIn(p, BM_TOPICS[topic])
                    else:
                        self.assertIn("nicteam" if topic == "nic-teaming" else topic, T.FAULTS[p.removeprefix("t:")].topic.split())
