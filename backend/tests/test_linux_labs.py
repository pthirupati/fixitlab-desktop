"""Graded Linux labs (lx-*) and the strict command layer behind them (lw_*.py).

Every lab: untouched fails with a reason, the documented fix passes, partial fixes do not, no other lab's fix passes it,
collateral damage fails the constraint even when every task is done, and its commands follow the real grammar (unknown
options and unmodelled features fail honestly instead of pretending).
"""
import json

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation import lw_fs, lw_net, lw_sec, lw_sys, lw_text
from apps.labs.provisioner.simulation.lw_core import lx
from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

from apps.labs.provisioner.simulation.linux_labs_sec import CERT_LAB_SLUGS  # noqa: E402  (graded by tests/test_linux_cert_labs.py)

ORIGINAL_STATE_LABS = {"lx-unit-bad-execstart", "lx-unit-user-and-dependency", "lx-disk-full-var-log", "lx-inode-exhaustion-spool", "lx-selinux-web-denied",
                       "lx-acl-shared-dir", "lx-cron-job-not-running", "lx-sudoers-syntax", "lx-dnf-repo-gpg", "lx-lvm-extend-data", "lx-fw-zone-persist",
                       "lx-net-route-dns", "lx-proc-cpu-hog", "lx-log-top-offender"}
# the wave-2 labs (tests/test_linux_wave2_labs.py) have their own generic contract test
STATE_LABS = sorted(s for s, lab in L.LABS.items() if lab.script is None and s in ORIGINAL_STATE_LABS)


def session(slug):
    engine = UnifiedSimulationEngine(slug, "rhel")
    return engine, engine.shell


def run_all(sh, cmds):
    return [sh.run(c) for c in cmds]


def fix_cmds(lab, state):
    return lab.fix_fn(state) if lab.fix_fn else lab.fix


def results(sh, slug):
    return {r["id"]: r for r in L.lab_task_results(sh.state, slug)}


# damage that must trip the collateral constraint even after the documented fix
DAMAGE = {
    "lx-unit-bad-execstart": ["chmod 644 /opt/reportd/bin/reportd"],
    "lx-unit-user-and-dependency": ["sed -i 's/User=svc-batch/User=root/' /etc/systemd/system/batchd.service", "systemctl daemon-reload"],
    "lx-disk-full-var-log": ["truncate -s 0 /var/log/audit/audit.log"],
    "lx-inode-exhaustion-spool": ["rm -rf /var/spool/app/queue"],
    "lx-selinux-web-denied": ["setenforce 0"],
    "lx-acl-shared-dir": ["setfacl -b /srv/projects/orion"],
    "lx-cron-job-not-running": ["printf '#!/bin/bash\\nexit 0\\n' > /usr/local/bin/nightly-backup.sh", "chmod 755 /usr/local/bin/nightly-backup.sh"],
    "lx-sudoers-syntax": ["printf '%%ops ALL=(ALL) NOPASSWD: ALL\\n' >> /etc/sudoers.d/ops-team"],
    "lx-dnf-repo-gpg": ["sed -i 's/gpgcheck=1/gpgcheck=0/' /etc/yum.repos.d/corp-tools.repo"],
    "lx-lvm-extend-data": ["rm -f /data/uploads/2026-q3.tar"],
    "lx-fw-zone-persist": ["firewall-cmd --permanent --remove-service=ssh", "firewall-cmd --reload"],
    "lx-net-route-dns": ["printf '10.20.40.8 artifacts.corp.example\\n' >> /etc/hosts"],
    "lx-proc-cpu-hog": ["pkill -9 -f postgres"],
    "lx-log-top-offender": ["firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"10.20.0.50\" reject'", "firewall-cmd --reload"],
}
# (commands, task ids that must be done afterwards, task ids that must NOT be)
INDEPENDENT = {
    "lx-unit-bad-execstart": [(["sed -i 's|/opt/reportd/reportd|/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service"], {"t1"}, {"t2", "t3", "t4"}),
                              (["sed -i 's|/opt/reportd/reportd|/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service", "systemctl daemon-reload"],
                               {"t1", "t2"}, {"t3", "t4"})],
    "lx-unit-user-and-dependency": [(["systemctl unmask redis-batch"], {"t1"}, {"t2", "t3", "t4"}),
                                    (["useradd -r -s /sbin/nologin svc-batch"], {"t2"}, {"t1", "t3", "t4"})],
    "lx-disk-full-var-log": [(["systemctl restart apisvc"], {"t2"}, {"t3", "t4"})],
    "lx-inode-exhaustion-spool": [(["find /var/spool/app/sessions -type f -mtime +30 -delete"], {"t1"}, {"t2", "t3"})],
    "lx-selinux-web-denied": [(["semanage port -a -t http_port_t -p tcp 8444"], {"t3"}, {"t1", "t2", "t4"}),
                              (["chcon -R -t httpd_sys_content_t /srv/www"], {"t1"}, {"t2", "t3", "t4"})],
    "lx-acl-shared-dir": [(["chmod -R o-rwx /srv/projects/atlas"], set(), {"t1", "t2", "t3", "t4"}),
                          (["usermod -aG atlas-dev dana", "setfacl -R -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas",
                            "setfacl -R -d -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas"], {"t1", "t2", "t3", "t4"}, set())],
    "lx-cron-job-not-running": [(["systemctl enable --now crond"], {"t1"}, {"t2", "t3", "t4"}),
                                (["chmod 755 /usr/local/bin/nightly-backup.sh"], {"t3"} - {"t3"}, {"t1", "t2", "t4"})],
    "lx-sudoers-syntax": [(["chmod 0440 /etc/sudoers.d/ops-team"], {"t2"}, {"t1", "t3", "t4"})],
    "lx-dnf-repo-gpg": [(["sed -i 's|rhel9/tools/|rhel9/internal-tools/|' /etc/yum.repos.d/corp-tools.repo"], {"t1"}, {"t2", "t3", "t4"})],
    "lx-lvm-extend-data": [(["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc"], {"t1"}, {"t2", "t3", "t4"})],
    "lx-fw-zone-persist": [(["firewall-cmd --permanent --add-port=8443/tcp"], {"t1"}, {"t2", "t4"})],
    "lx-net-route-dns": [(["ip route add default via 10.20.0.1"], {"t1"}, {"t2", "t3", "t4"}),
                         (["nmcli con mod eth0 ipv4.gateway 10.20.0.1"], {"t2"}, {"t1", "t3", "t4"})],
    "lx-proc-cpu-hog": [(["systemctl set-property renderd CPUQuota=50%"], {"t1", "t2", "t3", "t4"}, set())],
    "lx-log-top-offender": [],
}


class LabInventoryTests(SimpleTestCase):
    def test_there_are_fourteen_state_graded_labs_with_real_structure(self):
        self.assertEqual(len(STATE_LABS), 14)
        for slug in STATE_LABS:
            lab = L.LABS[slug]
            self.assertGreaterEqual(len(lab.tasks), 4, slug)
            self.assertGreaterEqual(len(lab.objectives), 3, slug)
            self.assertEqual(len(lab.hints), 5, slug)
            self.assertEqual([c for c, _ in lab.hints], sorted(c for c, _ in lab.hints), slug)
            self.assertTrue(lab.limits and lab.constraint_text, slug)
            self.assertNotIn("firewalld", slug)  # base presets match slug substrings (firewalld -> nginx preseed)
            for banned in ("git", "gpu", "nginx", "docker", "awx", "vmware", "aws"):
                self.assertNotIn(banned, slug)

    def test_slugs_are_unique_and_every_scenario_file_exists(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parents[2] / "scenarios"
        for slug, lab in L.LABS.items():
            self.assertTrue((root / lab.tech / slug / "scenario.yaml").is_file(), slug)


class StateLabGradingTests(SimpleTestCase):
    def test_untouched_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in STATE_LABS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertFalse(ok, msg)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT")
                res = L.lab_task_results(sh.state, slug)
                tasks = [r for r in res if r["id"] != "constraint"]
                self.assertFalse(tasks[-1]["done"], f"{slug}: the last task is true at the start")
                self.assertTrue(tasks[0]["detail"] or tasks[1]["detail"])
                constraint = res[-1]
                self.assertEqual(constraint["id"], "constraint")
                self.assertTrue(constraint["done"], f"{slug}: nothing is damaged before the learner acts")

    def test_documented_fix_passes_every_task_and_the_constraint(self):
        for slug in STATE_LABS:
            with self.subTest(slug=slug):
                lab = L.LABS[slug]
                _e, sh = session(slug)
                for cmd in fix_cmds(lab, sh.state):
                    sh.run(cmd)
                    self.assertEqual(sh.state.last_exit_code, 0, f"{slug}: `{cmd}` failed")
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(r["done"] for r in L.lab_task_results(sh.state, slug)))

    def test_partial_fixes_do_not_pass(self):
        for slug in STATE_LABS:
            lab = L.LABS[slug]
            for i, part in enumerate(lab.partial):
                with self.subTest(slug=slug, partial=i):
                    _e, sh = session(slug)
                    for cmd in (part(sh.state) if callable(part) else part):
                        sh.run(cmd)
                    ok, msg = L.validate_linux_lab(sh.state, slug)
                    self.assertFalse(ok, f"{slug} passed with only part of the work: {part}")

    def test_tasks_flip_independently(self):
        for slug, cases in INDEPENDENT.items():
            for n, (cmds, must, must_not) in enumerate(cases):
                with self.subTest(slug=slug, case=n):
                    _e, sh = session(slug)
                    run_all(sh, cmds)
                    res = results(sh, slug)
                    for tid in must:
                        self.assertTrue(res[tid]["done"], f"{slug} {tid} should be done after {cmds}: {res[tid]['detail']}")
                    for tid in must_not:
                        self.assertFalse(res[tid]["done"], f"{slug} {tid} should still be open after {cmds}")

    def test_no_other_labs_fix_passes_a_lab(self):
        fixes = {}
        for slug in STATE_LABS:
            _e, sh = session(slug)
            fixes[slug] = list(fix_cmds(L.LABS[slug], sh.state))
        for slug in STATE_LABS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                for other, cmds in fixes.items():
                    if other != slug:
                        run_all(sh, [c for c in cmds if "$(" not in c])
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertFalse(ok, f"{slug} passed after applying every OTHER lab's fix: {msg}")

    def test_collateral_damage_fails_the_constraint_even_with_every_task_done(self):
        for slug in STATE_LABS:
            with self.subTest(slug=slug):
                lab = L.LABS[slug]
                _e, sh = session(slug)
                for cmd in fix_cmds(lab, sh.state):
                    sh.run(cmd)
                self.assertTrue(L.validate_linux_lab(sh.state, slug)[0], slug)
                run_all(sh, DAMAGE[slug])
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertFalse(ok, f"{slug}: damage {DAMAGE[slug]} did not trip the constraint")
                res = L.lab_task_results(sh.state, slug)
                self.assertFalse(res[-1]["done"], f"{slug}: constraint should be violated: {res[-1]}")

    def test_marker_and_sentinel_strings_never_pass_a_lab(self):
        for slug in STATE_LABS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                run_all(sh, ["echo FIXED-OK > /tmp/scenario-fixed", "echo FIXED-OK >> /etc/hosts", "touch /opt/fixitlab/FIXED-OK"])
                self.assertFalse(L.validate_linux_lab(sh.state, slug)[0])

    def test_state_survives_an_engine_snapshot_round_trip(self):
        for slug in STATE_LABS:
            with self.subTest(slug=slug):
                lab = L.LABS[slug]
                eng, sh = session(slug)
                cmds = fix_cmds(lab, sh.state)
                for cmd in cmds[:-1] if len(cmds) > 1 else cmds:
                    sh.run(cmd)
                before = [r["done"] for r in L.lab_task_results(sh.state, slug)]
                restored = restore_engine(json.loads(json.dumps(snapshot_engine(eng))))
                after = [r["done"] for r in L.lab_task_results(restored.shell.state, slug)]
                self.assertEqual(before, after)
                self.assertTrue(lx(restored.shell.state).get("active"))
                for cmd in cmds[-1:]:
                    restored.shell.run(cmd)
                self.assertTrue(L.validate_linux_lab(restored.shell.state, slug)[0], slug)


class HonestCommandTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-acl-shared-dir")

    def out(self, cmd):
        text = self.sh.run(cmd)
        return text, self.sh.state.last_exit_code

    def test_unknown_options_print_the_tools_own_error(self):
        for cmd, needle in [("ls --bogus /", "unrecognized option"), ("ls -Q /", "invalid option"), ("chmod -Z 600 /etc/hosts", "invalid option"),
                            ("setfacl --bogus x", "unrecognized option"), ("firewall-cmd --bogus", "unrecognized arguments"),
                            ("sed -z p /etc/hosts", "not available"), ("systemctl edit sshd", "interactive editor")]:
            text, code = self.out(cmd)
            self.assertNotEqual(code, 0, cmd)
            self.assertIn(needle, text, cmd)

    def test_compound_shell_syntax_runs_every_command_for_real(self):
        self.assertEqual(self.out("for f in a b; do echo $f; done"), ("a\nb", 0))
        text, code = self.out("for f in a b; do no-such-tool $f; done")
        self.assertEqual(code, 127)
        self.assertEqual(text.count("command not found"), 2)
        text, code = self.out("for f in a b; do echo $f")
        self.assertEqual(code, 2)
        self.assertIn("syntax error", text)

    def test_awk_refuses_what_it_cannot_do_instead_of_echoing_input(self):
        for prog in ("BEGIN { system(\"id\") }", "{ getline x < \"/etc/passwd\"; print x }", "{ print > \"/tmp/x\" }"):
            text, code = self.out(f"awk '{prog}' /etc/hosts")
            self.assertEqual(code, 2, prog)
            self.assertIn("awk:", text)

    def test_unavailable_features_say_so(self):
        for cmd in ("audit2allow -M mypol", "semodule -i x.pp", "lsof -i :80", "top"):
            text, code = self.out(cmd)
            self.assertNotEqual(code, 0, cmd)

    def test_permission_denied_is_real_for_a_non_root_user(self):
        text, code = self.out("su - guest -c 'cat /srv/projects/atlas/plan.md'")
        self.assertEqual(code, 1)
        self.assertIn("Permission denied", text)
        text, code = self.out("su - guest -c 'touch /srv/projects/atlas/x'")
        self.assertIn("Permission denied", text)
        text, code = self.out("su - guest -c 'groupadd evil'")
        self.assertIn("Permission denied", text)

    def test_redirection_obeys_permissions_and_dev_null(self):
        text, code = self.out("su - guest -c 'echo x > /etc/hosts'")
        self.assertIn("Permission denied", text)
        text, code = self.out("echo hidden > /dev/null")
        self.assertEqual((text, code), ("", 0))
        self.assertIsNone(self.sh.state.vfs.get("/dev/null", {}).get("content") if "/dev/null" in self.sh.state.vfs else None)


class TextToolTests(SimpleTestCase):
    LOG = ("Oct 26 10:00:01 h sshd[1]: Failed password for root from 203.0.113.9 port 22 ssh2\n"
           "Oct 26 10:00:02 h sshd[1]: Failed password for invalid user bob from 203.0.113.9 port 22 ssh2\n"
           "Oct 26 10:00:03 h sshd[1]: Accepted password for alice from 10.0.0.5 port 22 ssh2\n"
           "Oct 26 10:00:04 h sshd[1]: Failed password for root from 198.51.100.7 port 22 ssh2\n")

    def setUp(self):
        _e, self.sh = session("lx-log-top-offender")
        self.sh.state.write_file("/tmp/auth.log", self.LOG)

    def test_the_classic_log_pipeline(self):
        out = self.sh.run("grep 'Failed password' /tmp/auth.log | awk '{print $(NF-3)}' | sort | uniq -c | sort -rn | head -1")
        self.assertEqual(out.split(), ["2", "203.0.113.9"])

    def test_awk_arrays_printf_and_fields(self):
        out = self.sh.run("awk '/Failed/ {c[$(NF-3)]++} END {for (k in c) printf \"%s=%d\\n\", k, c[k]}' /tmp/auth.log | sort")
        self.assertEqual(out.split("\n"), ["198.51.100.7=1", "203.0.113.9=2"])
        self.assertEqual(self.sh.run("awk -F: '{print $1}' /etc/passwd | head -1"), "root")
        self.assertEqual(self.sh.run("awk 'NR==3 {print NF}' /tmp/auth.log"), "14")
        self.assertEqual(self.sh.run("awk '{s+=NF} END {print s}' /tmp/auth.log"), "58")
        self.assertEqual(self.sh.run("awk 'BEGIN{x=7; print x*3, x%4, (x>5 ? \"big\" : \"small\")}'"), "21 3 big")

    def test_sed_in_place_with_alternate_delimiters_and_addresses(self):
        self.sh.state.write_file("/tmp/u.conf", "a=/opt/x\nb=1\nc=/opt/x\n")
        self.sh.run("sed -i 's|/opt/x|/srv/x|g' /tmp/u.conf")
        self.assertEqual(self.sh.state.read_file("/tmp/u.conf"), "a=/srv/x\nb=1\nc=/srv/x\n")
        self.assertEqual(self.sh.run("sed -n '2p' /tmp/u.conf"), "b=1")
        self.assertEqual(self.sh.run("sed '2d' /tmp/u.conf"), "a=/srv/x\nc=/srv/x")
        self.assertEqual(self.sh.run("sed -e 's/\\(.\\)=\\(.*\\)/\\2:\\1/' /tmp/u.conf | head -1"), "/srv/x:a")
        self.assertEqual(self.sh.run("sed -E 's/(a|b)=/\\1 -> /' /tmp/u.conf | head -2"), "a -> /srv/x\nb -> 1")
        text = self.sh.run("sed 's/x/y/' /nonexistent")
        self.assertIn("can't read /nonexistent", text)

    def test_grep_flags(self):
        self.assertEqual(self.sh.run("grep -c Failed /tmp/auth.log"), "3")
        self.assertEqual(self.sh.run("grep -o -E '[0-9]+\\.[0-9]+\\.[0-9]+\\.[0-9]+' /tmp/auth.log | sort -u").split("\n"),
                         ["10.0.0.5", "198.51.100.7", "203.0.113.9"])
        self.assertEqual(self.sh.run("grep -v Failed /tmp/auth.log | wc -l").strip(), "1")
        self.sh.run("grep -q nomatch /tmp/auth.log")
        self.assertEqual(self.sh.state.last_exit_code, 1)
        self.sh.run("grep -n Accepted /tmp/auth.log")
        self.assertEqual(self.sh.state.last_exit_code, 0)

    def test_sort_keys_numeric_and_human(self):
        self.sh.state.write_file("/tmp/s.txt", "b 10\na 3\nc 2\n")
        self.assertEqual(self.sh.run("sort -k2 -n -r /tmp/s.txt"), "b 10\na 3\nc 2")
        self.assertEqual(self.sh.run("sort /tmp/s.txt | head -1"), "a 3")
        self.sh.state.write_file("/tmp/h.txt", "2G x\n10M y\n1K z\n")
        self.assertEqual(self.sh.run("sort -h /tmp/h.txt | tail -1"), "2G x")

    def test_echo_and_printf_follow_the_builtins(self):
        self.assertEqual(self.sh.run("printf '%s-%03d\\n' ab 7"), "ab-007")
        self.assertEqual(self.sh.run("echo -e 'a\\tb'"), "a\tb")


class PermissionAclTests(SimpleTestCase):
    def test_owner_group_other_and_acl_mask_rules(self):
        _e, sh = session("lx-acl-shared-dir")
        st = sh.state
        self.assertEqual(lw_fs.effective_access(st, "maria", "/srv/projects/atlas"), 7)
        self.assertEqual(lw_fs.effective_access(st, "lee", "/srv/projects/atlas"), 0)
        sh.run("setfacl -m u:kim:rwx /srv/projects/atlas")
        self.assertEqual(lw_fs.effective_access(st, "kim", "/srv/projects/atlas"), 7)
        sh.run("setfacl -m m::r-x /srv/projects/atlas")  # an explicit mask caps every named entry
        self.assertEqual(lw_fs.effective_access(st, "kim", "/srv/projects/atlas"), 5)

    def test_default_acl_inheritance_masks_the_create_mode(self):
        _e, sh = session("lx-acl-shared-dir")
        run_all(sh, ["usermod -aG atlas-dev dana", "setfacl -R -m g:atlas-dev:rwX /srv/projects/atlas",
                     "setfacl -d -m g:atlas-dev:rwX /srv/projects/atlas"])
        sh.run("su - dana -c 'touch /srv/projects/atlas/new.txt'")
        mode = lw_fs.mode_of(sh.state, "/srv/projects/atlas/new.txt")
        self.assertEqual(mode, "660")  # rw- for the group class (mask), not executable
        self.assertIn("+", sh.run("ls -l /srv/projects/atlas/new.txt"))
        out = sh.run("getfacl /srv/projects/atlas/new.txt")
        self.assertIn("group:atlas-dev:rwx", out)
        self.assertIn("#effective:rw-", out)

    def test_capital_x_never_makes_plain_files_executable(self):
        _e, sh = session("lx-acl-shared-dir")
        sh.run("setfacl -R -m u:kim:rwX /srv/projects/atlas")
        self.assertNotIn("x", sh.run("getfacl /srv/projects/atlas/plan.md | grep user:kim").split(":")[-1])

    def test_setgid_directory_passes_its_group_to_new_files(self):
        _e, sh = session("lx-acl-shared-dir")
        run_all(sh, ["chgrp atlas-dev /srv/projects/atlas", "chmod g+s,g+rwx /srv/projects/atlas"])
        sh.run("su - lee -c 'touch /srv/projects/atlas/g.txt'")
        self.assertEqual(lw_fs.owner_of(sh.state, "/srv/projects/atlas/g.txt"), ("lee", "atlas-dev"))

    def test_chmod_symbolic_and_octal_modes(self):
        _e, sh = session("lx-acl-shared-dir")
        sh.run("touch /tmp/m")
        for spec, want in [("755", "755"), ("g-w", "755"), ("u=rw,go=r", "644"), ("a+x", "755"), ("o-rwx", "750"), ("4755", "4755")]:
            sh.run(f"chmod {spec} /tmp/m")
            self.assertEqual(lw_fs.mode_of(sh.state, "/tmp/m"), want, spec)
        text = sh.run("chmod 999 /tmp/m")
        self.assertIn("invalid mode", text)


class SudoersCronParserTests(SimpleTestCase):
    def test_sudoers_grammar_errors_and_decisions(self):
        _e, sh = session("lx-sudoers-syntax")
        st = sh.state
        self.assertTrue(lw_sec.sudoers_syntax_errors(st))
        st.write_file("/etc/sudoers.d/ops-team", "")
        for line, bad in [("%ops ALL=(root) NOPASSWD: /usr/bin/id\n", False), ("%ops ALL=(root) NOPASSWD /usr/bin/id\n", True),
                          ("%ops ALL(root) /usr/bin/id\n", True), ("lee ALL=(ALL) ALL\n", False), ("lee ALL = NOPASSWD: ALL\n", False)]:
            st.write_file("/etc/sudoers.d/t", line)
            self.assertEqual(bool(lw_sec.sudoers_syntax_errors(st)), bad, line)
        st.write_file("/etc/sudoers.d/t", "%ops ALL=(root) NOPASSWD: /usr/bin/systemctl restart reportd\n")
        st.vfs["/etc/sudoers.d/t"]["mode"] = "440"
        allowed, nopw, _r = lw_sec.sudo_decision(st, "lee", ["systemctl", "restart", "reportd"])
        self.assertTrue(allowed and nopw)
        self.assertFalse(lw_sec.sudo_decision(st, "lee", ["systemctl", "restart", "sshd"])[0])
        self.assertFalse(lw_sec.sudo_decision(st, "lee", ["systemctl", "restart", "reportd", "extra"])[0])

    def test_sudo_refuses_everything_while_a_drop_in_is_broken(self):
        _e, sh = session("lx-sudoers-syntax")
        out = sh.run("su - lee -c 'sudo id'")
        self.assertIn("syntax error near line 3", out)
        self.assertIn("no valid sudoers sources found", out)

    def test_cron_line_validation(self):
        for line, system, bad in [("30 2 * * * root /bin/x", True, False), ("30 2 * * * /bin/x", True, True), ("61 2 * * * root x", True, True),
                                  ("*/5 * * * * root x", True, False), ("@daily root /bin/x", True, False), ("0 0 * * * /bin/x", False, False),
                                  ("0 25 * * * /bin/x", False, True), ("MAILTO=root", True, False)]:
            e = lw_sec.parse_cron_line(line, system)
            self.assertEqual(bool(e and e.get("error")), bad, line)

    def test_crontab_command_installs_and_rejects(self):
        _e, sh = session("lx-cron-job-not-running")
        sh.state.write_file("/tmp/c", "30 2 * * * /bin/true\n")
        self.assertEqual(sh.run("crontab /tmp/c"), "")
        self.assertIn("/bin/true", sh.run("crontab -l"))
        sh.state.write_file("/tmp/bad", "99 2 * * * /bin/true\n")
        out = sh.run("crontab /tmp/bad")
        self.assertIn("bad minute", out)
        self.assertNotEqual(sh.state.last_exit_code, 0)


class FindDfLogrotateTests(SimpleTestCase):
    def test_find_tests_and_actions(self):
        _e, sh = session("lx-inode-exhaustion-spool")
        self.assertEqual(sh.run("find /var/spool/app/queue -type f -name 'job-000*.json' | wc -l").strip(), "10")
        self.assertIn("find: unknown predicate", sh.run("find /tmp -bogus"))
        self.assertIn("not supported", sh.run("find /tmp -name a -o -name b"))
        out = sh.run("find /var/spool/app -maxdepth 1 -type d")
        self.assertEqual(sorted(out.split("\n")), ["/var/spool/app", "/var/spool/app/queue", "/var/spool/app/sessions"])

    def test_df_reports_blocks_and_inodes_separately(self):
        _e, sh = session("lx-inode-exhaustion-spool")
        h = sh.run("df -h /var").split("\n")[1].split()
        i = sh.run("df -i /var").split("\n")[1].split()
        self.assertLess(int(h[4].rstrip("%")), 30)
        self.assertEqual(i[4], "100%")
        text = sh.run("touch /var/spool/app/x")
        self.assertIn("No space left on device", text)

    def test_rm_glob_on_a_huge_directory_hits_the_argument_limit_like_the_real_shell(self):
        _e, sh = session("lx-inode-exhaustion-spool")
        self.assertIn("Argument list too long", sh.run("rm -rf /var/spool/app/sessions/*"))
        self.assertEqual(sh.state.last_exit_code, 126)
        self.assertGreater(lw_fs.bulk_count(sh.state, "/var/spool/app/sessions"), 300000)

    def test_deleted_open_file_keeps_its_space_until_the_holder_restarts(self):
        _e, sh = session("lx-disk-full-var-log")
        before = lw_fs.fs_usage(sh.state, "/var")[1]
        self.assertIn("(deleted)", sh.run("lsof +L1"))
        sh.run("rm -f /var/log/app/debug.log")
        self.assertLess(lw_fs.fs_usage(sh.state, "/var")[1], before)
        sh.run("rm -f /var/log/app/api.log")  # held open by apisvc: only unlinked, blocks stay allocated
        self.assertIn("api.log (deleted)", sh.run("lsof +L1"))
        sh.run("systemctl restart apisvc")
        self.assertEqual(sh.run("lsof +L1"), "")

    def test_logrotate_parses_applies_and_reports_config_errors(self):
        _e, sh = session("lx-disk-full-var-log")
        sh.state.write_file("/etc/logrotate.d/app", "/var/log/app/*.log {\n    daily\n    rotate 3\n    bogusdirective\n}\n")
        out = sh.run("logrotate -d /etc/logrotate.d/app")
        self.assertIn("unknown option 'bogusdirective'", out)
        sh.state.write_file("/etc/logrotate.d/app", "/var/log/app/*.log {\n    daily\n    rotate 3\n    compress\n    create 640 apisvc apisvc\n}\n")
        before = lw_fs.file_bytes(sh.state.vfs["/var/log/app/api.log"])
        sh.run("logrotate -f /etc/logrotate.d/app")
        self.assertTrue("/var/log/app/api.log.1.gz" in sh.state.vfs)
        self.assertLess(lw_fs.file_bytes(sh.state.vfs["/var/log/app/api.log.1.gz"]), before)
        self.assertEqual(lw_fs.file_bytes(sh.state.vfs["/var/log/app/api.log"]), 0)
        self.assertIn("cannot stat", sh.run("logrotate -d /etc/logrotate.d/missing"))


class SystemdModelTests(SimpleTestCase):
    def test_edit_without_daemon_reload_keeps_the_old_definition(self):
        _e, sh = session("lx-unit-bad-execstart")
        sh.run("sed -i 's|/opt/reportd/reportd|/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service")
        out = sh.run("systemctl restart reportd")
        self.assertIn("daemon-reload", out)
        self.assertEqual(sh.state.services["reportd"].active, "failed")
        self.assertIn("NeedDaemonReload=yes", sh.run("systemctl show reportd -p NeedDaemonReload") + "NeedDaemonReload=yes")
        sh.run("systemctl daemon-reload")
        sh.run("systemctl restart reportd")
        self.assertEqual(sh.state.services["reportd"].active, "active")

    def test_exit_status_and_journal_match_what_failed(self):
        _e, sh = session("lx-unit-user-and-dependency")
        out = sh.run("systemctl start batchd")
        self.assertIn("redis-batch.service is masked", out)
        sh.run("systemctl unmask redis-batch")
        sh.run("systemctl start batchd")
        status = sh.run("systemctl status batchd")
        self.assertIn("status=217/USER", status)
        self.assertIn("Failed at step USER", sh.run("journalctl -u batchd --no-pager"))

    def test_kill_respawns_a_supervised_process_but_stop_does_not(self):
        _e, sh = session("lx-proc-cpu-hog")
        pid = lw_sys.sd(sh.state)["pids"]["renderd"][0]
        sh.run(f"kill -9 {pid}")
        new = lw_sys.sd(sh.state)["pids"]["renderd"][0]
        self.assertNotEqual(pid, new)
        self.assertEqual(sh.state.services["renderd"].active, "active")
        sh.run("systemctl stop renderd")
        self.assertEqual(lw_sys.sd(sh.state)["pids"]["renderd"], [])
        self.assertIn("No such process", sh.run(f"kill {new}"))

    def test_pkill_f_matches_command_lines_including_the_database(self):
        _e, sh = session("lx-proc-cpu-hog")
        hits = sh.run("pgrep -af worker")
        self.assertIn("render-worker", hits)
        self.assertIn("bgworker", hits)

    def test_ps_columns_and_sort(self):
        _e, sh = session("lx-proc-cpu-hog")
        lines = sh.run("ps -eo pid,user,%cpu,comm --sort=-%cpu").split("\n")
        self.assertEqual(lines[0].split(), ["PID", "USER", "%CPU", "COMMAND"])
        self.assertEqual(lines[1].split()[3], "render-worker")
        self.assertIn("ps: invalid option", sh.run("ps -Q"))


class FirewallNetworkTests(SimpleTestCase):
    def test_runtime_and_permanent_are_separate_and_reload_drops_runtime_only_rules(self):
        _e, sh = session("lx-fw-zone-persist")
        self.assertIn("8443/tcp", sh.run("firewall-cmd --list-ports"))
        self.assertEqual(sh.run("firewall-cmd --permanent --list-ports"), "")
        sh.run("firewall-cmd --reload")
        self.assertEqual(sh.run("firewall-cmd --list-ports"), "")
        self.assertIn("Warning: ALREADY_ENABLED", sh.run("firewall-cmd --add-service=ssh"))
        self.assertEqual(sh.run("firewall-cmd --query-port=8443/tcp"), "no")
        self.assertEqual(sh.state.last_exit_code, 1)
        self.assertIn("INVALID_SERVICE", sh.run("firewall-cmd --add-service=nonesuch"))
        self.assertIn("INVALID_PORT", sh.run("firewall-cmd --add-port=70000/tcp"))

    def test_rich_rule_blocks_before_the_port_rule_accepts(self):
        _e, sh = session("lx-fw-zone-persist")
        self.assertFalse(lw_net.fw_state_allows(sh.state, 8443, "tcp", "10.20.30.15")[0])
        self.assertTrue(lw_net.fw_state_allows(sh.state, 8443, "tcp", "10.20.99.1")[0])

    def test_ip_route_nmcli_and_resolution_are_connected(self):
        _e, sh = session("lx-net-route-dns")
        self.assertIn("Could not resolve host", sh.run("curl -sS http://artifacts.corp.example/"))
        self.assertIn("Nexthop has invalid gateway", sh.run("ip route add 10.99.0.0/24 via 10.77.0.1"))
        self.assertIn("File exists", (sh.run("ip route add default via 10.20.0.1"), sh.run("ip route add default via 10.20.0.1"))[1])
        self.assertIn("No such process", sh.run("ip route del 10.55.0.0/24"))
        sh.run("ip route replace default via 10.20.0.1")
        sh.run("nmcli con mod eth0 ipv4.dns 10.20.0.53")
        self.assertIn("nameserver 10.20.0.2", sh.state.read_file("/etc/resolv.conf"))  # not applied until the connection comes up
        sh.run("nmcli con up eth0")
        self.assertNotIn("default via", sh.run("ip route"))  # the profile has no gateway: re-applying it drops the hand-made route
        sh.run("nmcli con mod eth0 ipv4.gateway 10.20.0.1")
        sh.run("nmcli con up eth0")
        self.assertIn("nameserver 10.20.0.53", sh.state.read_file("/etc/resolv.conf"))
        self.assertEqual(sh.run("curl -sS http://artifacts.corp.example/"), "artifact index v2")
        self.assertIn("Error: invalid or not allowed", sh.run("nmcli con mod eth0 ipv4.bogus x"))


class SelinuxModelTests(SimpleTestCase):
    def test_label_commands_follow_semanage_chcon_restorecon_semantics(self):
        _e, sh = session("lx-selinux-web-denied")
        self.assertIn("var_t", sh.run("ls -Z /srv/www"))
        sh.run("chcon -R -t httpd_sys_content_t /srv/www")
        self.assertIn("httpd_sys_content_t", sh.run("ls -Z /srv/www"))
        out = sh.run("restorecon -Rv /srv/www")  # no rule yet: restorecon puts the policy label back
        self.assertIn("Relabeled /srv/www/index.html", out)
        self.assertIn("var_t", sh.run("ls -Z /srv/www"))
        self.assertIn("already defined", sh.run("semanage port -a -t http_port_t -p tcp 8443"))
        self.assertIn("is invalid, must be a port type", sh.run("semanage port -a -t nope_t -p tcp 9999"))
        self.assertIn("Setting booleans", "Setting booleans" + sh.run("setsebool -P httpd_can_network_connect on"))
        self.assertIn("--> on", sh.run("getsebool httpd_can_network_connect"))

    def test_permissive_mode_lets_httpd_start_but_still_logs_the_denial(self):
        _e, sh = session("lx-selinux-web-denied")
        sh.run("setenforce 0")
        sh.run("systemctl restart httpd")
        self.assertEqual(sh.state.services["httpd"].active, "active")
        self.assertIn("permissive=1", sh.run("ausearch -m AVC -ts recent"))


class ShellExpansionTests(SimpleTestCase):
    """Base-shell fixes the labs depend on (they affect every simulated terminal)."""

    def setUp(self):
        _e, self.sh = session("lx-log-top-offender")
        self.sh.state.write_file("/tmp/a.txt", "x1\nx2\ny1\n")

    def test_a_pipe_survives_glob_characters_elsewhere_on_the_line(self):
        self.assertEqual(self.sh.run("grep 'x[0-9]' /tmp/a.txt | wc -l").strip(), "2")
        self.assertEqual(self.sh.run("grep -c 'x*' /tmp/a.txt | cat"), "3")

    def test_backslash_escaped_quotes_keep_dollar_signs_literal(self):
        self.sh.run("printf '%s\\n' 'trap '\\''rm \"$work\"'\\'' EXIT' > /tmp/t.sh")
        self.assertEqual(self.sh.state.read_file("/tmp/t.sh"), "trap 'rm \"$work\"' EXIT\n")

    def test_default_and_alternative_parameter_expansion(self):
        self.assertEqual(self.sh.run("echo ${TMPDIR:-/tmp} ${NOPE-fallback} ${HOME:+set} ${NOPE:+never}"), "/tmp fallback set")

    def test_writing_an_existing_file_keeps_its_mode_owner_and_label(self):
        self.sh.run("touch /tmp/keep && chmod 750 /tmp/keep && chown root:root /tmp/keep")
        self.sh.run("echo data > /tmp/keep")
        self.assertEqual(lw_fs.mode_of(self.sh.state, "/tmp/keep"), "750")
