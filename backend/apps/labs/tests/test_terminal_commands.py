"""Commands added to the lab terminal, and the common-mistakes section of solutions."""
import uuid

from django.test import SimpleTestCase

from apps.labs import common_mistakes
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


def shell(slug: str = "lx-terminal-tools", sim_type: str = "generic"):
    engine = UnifiedSimulationEngine(scenario_slug=slug, simulation_type=sim_type)
    engine.shell.state.session_id = f"t-{uuid.uuid4().hex}"
    return engine.shell


def run(sh, line: str) -> tuple[int, str]:
    out = str(sh.run(line))
    return sh.state.last_exit_code, out


class UtilityTests(SimpleTestCase):
    def test_jq_and_yq_read_and_edit_files(self):
        sh = shell("devops-tools", "devops")
        sh.state.write_file("/root/a.json", '{"items": [{"name": "web", "up": false}, {"name": "db", "up": true}]}')
        self.assertEqual(run(sh, "jq -r '.items[] | select(.up == true) | .name' a.json"), (0, "db"))
        self.assertEqual(run(sh, "cat a.json | jq '.items | length'"), (0, "2"))
        sh.state.write_file("/root/v.yaml", "replicas: 1\nimage:\n  tag: old\n")
        self.assertEqual(run(sh, "yq -i '.image.tag = \"1.2\"' v.yaml")[0], 0)
        self.assertEqual(run(sh, "yq '.image.tag' v.yaml"), (0, "1.2"))
        self.assertNotEqual(run(sh, "jq 'recurse' a.json")[0], 0)

    def test_patch_zip_and_missing_files(self):
        sh = shell()
        sh.state.write_file("/root/c.conf", "a\nport=80\nz\n")
        sh.state.write_file("/root/c.diff", "--- a/c.conf\n+++ b/c.conf\n@@ -1,3 +1,3 @@\n a\n-port=80\n+port=8080\n z\n")
        self.assertEqual(run(sh, "patch -p1 -i c.diff")[0], 0)
        self.assertIn("port=8080", sh.state.read_file("/root/c.conf"))
        self.assertEqual(run(sh, "patch -p1 -i c.diff")[0], 1)
        self.assertEqual(run(sh, "zip out.zip c.conf")[0], 0)
        self.assertEqual(run(sh, "unzip out.zip -d /root/x")[0], 0)
        self.assertEqual(sh.state.read_file("/root/x/c.conf"), sh.state.read_file("/root/c.conf"))
        self.assertNotEqual(run(sh, "xxd nothing-here")[0], 0)

    def test_bc_and_builtins(self):
        sh = shell()
        self.assertEqual(run(sh, "echo '2^10' | bc"), (0, "1024"))
        self.assertEqual(run(sh, "echo 'scale=2; 10/4' | bc"), (0, "2.50"))
        self.assertEqual(run(sh, "trap 'rm -f /tmp/x' EXIT")[0], 0)
        self.assertIn("EXIT", run(sh, "trap")[1])
        self.assertEqual(run(sh, "local x=1")[0], 1)


    def test_expr(self):
        sh = shell()
        self.assertEqual(run(sh, "expr 7 + 3 \\* 2"), (0, "13"))
        self.assertEqual(run(sh, "expr \\( 7 - 10 \\) / 2"), (0, "-1"))
        self.assertEqual(run(sh, "expr length hello"), (0, "5"))
        self.assertEqual(run(sh, "expr web-17 : '.*-\\([0-9]*\\)'"), (0, "17"))
        self.assertEqual(run(sh, "expr 3 '<' 2"), (1, "0"))
        self.assertEqual(run(sh, "expr 1 / 0")[0], 2)
        self.assertEqual(run(sh, "echo $(expr 4 + 1)"), (0, "5"))


class LintAndRegistryTests(SimpleTestCase):
    def test_ansible_lint_finds_and_clears(self):
        sh = shell("ansible-lint-free", "ansible")
        sh.state.write_file(sh.state.resolve_path("site.yml"), "- hosts: web\n  tasks:\n    - shell: systemctl restart nginx\n")
        code, out = run(sh, "ansible-lint site.yml")
        self.assertEqual(code, 2)
        self.assertIn("no-changed-when", out)
        sh.state.write_file(sh.state.resolve_path("site.yml"), "- name: Web\n  hosts: web\n  tasks:\n    - name: Restart nginx\n"
                            "      ansible.builtin.service:\n        name: nginx\n        state: restarted\n")
        self.assertEqual(run(sh, "ansible-lint site.yml")[0], 0)

    def test_crane_copy_changes_the_registry(self):
        sh = shell("devsecops-registry", "devops")
        digest = run(sh, "crane digest registry.acme.test/checkout:1.8")[1]
        self.assertTrue(digest.startswith("sha256:"))
        self.assertEqual(run(sh, "crane digest checkout:9.9")[0], 1)
        self.assertEqual(run(sh, "crane tag checkout:1.8 stable")[0], 0)
        self.assertEqual(run(sh, "crane digest checkout:stable")[1], digest)
        self.assertIn("stable", run(sh, "crane ls checkout")[1])


class ConsoleCommandTests(SimpleTestCase):
    def test_workbench_command_grades_the_workbench_files(self):
        from apps.vmware_sim import secops_engine
        from apps.vmware_sim.practice_dso_map import MAP

        slug = next(s for s, (tech, _) in MAP.items() if tech == "ansible")
        sh = shell(slug, "ansible")
        code, out = run(sh, "ansible-lint")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL", out)
        state = secops_engine.get_state(sh.state.session_id, slug)
        self.assertIn("ansible-lint", [row["cmd"] for row in state["console"]])

    def test_console_cli_reaches_the_graded_session(self):
        from apps.vmware_sim.netapp_labs import LABS as netapp
        from apps.vmware_sim.openstack_labs import LABS as openstack

        openstack._load()  # noqa: SLF001
        sh = shell(sorted(openstack.labs)[0], "openstack")
        code, out = run(sh, "openstack server list")
        self.assertEqual(code, 0, out)
        sh = shell(next(iter(netapp)), "netapp")
        self.assertNotIn("command not found", run(sh, "volume show")[1])
        sh = shell("academy-netapp-003-operate-luns", "netapp")
        self.assertNotIn("command not found", run(sh, "mount-test")[1])

    def test_other_labs_do_not_get_console_commands(self):
        self.assertIn("command not found", run(shell(), "openstack server list")[1])


class CommonMistakesTests(SimpleTestCase):
    def test_every_technology_has_a_general_entry_and_families_differ(self):
        for tech, families in common_mistakes.catalog().items():
            self.assertEqual(sum(f[1] == "*" for f in families), 1, tech)
            for title, pattern, pairs in families:
                self.assertTrue(pairs, f"{tech}: {title}")
                self.assertTrue(all(m and fix for m, fix in pairs), f"{tech}: {title}")

    def test_family_follows_the_fault(self):
        lvm = common_mistakes.family_for("linux", "linux-lvm-extend-volume")
        ssh = common_mistakes.family_for("linux", "linux-ssh-authorized-keys-mode")
        self.assertTrue(lvm[2] and ssh[2])
        self.assertNotEqual(lvm[0], ssh[0])

    def test_appended_to_the_solution_once(self):
        class Tech:
            slug = "docker"

        class Lab:
            slug, title, technology, solution_explanation = "docker-port-publish", "Port not published", Tech(), "Publish it."

        text = common_mistakes.with_common_mistakes(Lab())
        self.assertTrue(text.startswith("Publish it."))
        self.assertIn(common_mistakes.HEADING, text)
        self.assertEqual(common_mistakes.with_common_mistakes(Lab(), text), text)
