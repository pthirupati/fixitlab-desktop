"""The 15 certification-track Linux labs (RHCSA / LFCS / Linux security / network engineer) and the command models behind them.

Per lab: untouched fails with a reason and the constraint still holds, the documented fix passes every task, partial fixes and
every proper prefix of the fix do not, tasks flip independently, collateral damage trips the constraint even with every task done,
marker and unrelated-service cheats never pass, no other lab's fix passes it and the state survives an engine snapshot.
The second half pins the behaviour of the lw_rhel.py models (subscription-manager, chrony, auditd, sshd/ssh, podman, sysctl, rpm -V).
"""
import json

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation import lw_rhel
from apps.labs.provisioner.simulation.linux_labs_sec import CERT_LAB_SLUGS
from apps.labs.provisioner.simulation.lw_core import lx
from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

SLUGS = sorted(CERT_LAB_SLUGS)
ALL_STATE_LABS = sorted(s for s, lab in L.LABS.items() if lab.script is None)

POD_IMG = "registry.access.redhat.com/ubi9/httpd-24"

# damage that must trip the collateral constraint after the documented fix (several variants per lab)
DAMAGE = {
    "lx-rhsm-register-crb": [["subscription-manager repos --disable=rhel-9-for-x86_64-appstream-rpms"], ["subscription-manager config --rhsm.manage_repos=0"]],
    "lx-sebool-persist-orders": [["setsebool -P httpd_can_network_connect on"], ["setenforce 0"], ["setsebool -P httpd_enable_homedirs on"]],
    "lx-ssh-port-2222-selinux": [["setenforce 0"], ["firewall-cmd --permanent --add-port=2000-3000/tcp", "firewall-cmd --reload"]],
    "lx-chrony-corp-ntp": [["echo 'allow 10.0.0.0/8' >> /etc/chrony.conf"], ["rm -f /var/lib/chrony/drift"]],
    "lx-nmcli-storage-profile": [["nmcli connection modify eth0 ipv4.dns 8.8.8.8"]],
    "lx-fw-zone-ops-source": [["firewall-cmd --permanent --zone=trusted --add-source=10.20.5.0/24", "firewall-cmd --reload"],
                              ["firewall-cmd --permanent --zone=public --add-masquerade", "firewall-cmd --reload"]],
    "lx-podman-rootless-web": [["chmod 777 /srv/app/data"], [f"podman run -d --name rootweb -p 8081:8080 {POD_IMG}"]],
    "lx-lvm-grow-xfs-ext4": [["rm -f /srv/archive/2025.tar"], ["sed -i 's/defaults/noatime/' /etc/fstab"]],
    "lx-unit-envfile-dropin": [["sed -i 's/User=invsync/User=root/' /usr/lib/systemd/system/inventory-sync.service"],
                               ["sed -i 's/SYNC_INTERVAL=300/SYNC_INTERVAL=1/' /etc/sysconfig/inventory-sync"]],
    "lx-ir-trojaned-curl-suid": [["chmod u-s /usr/bin/passwd"], ["truncate -s 0 /var/log/secure"], ["sed -i 's/prohibit-password/yes/' /etc/ssh/sshd_config"]],
    "lx-sshd-hardening-dropin": [["printf 'PubkeyAuthentication no\\n' > /etc/ssh/sshd_config.d/05-oops.conf"],
                                 ["printf 'Port 2200\\n' > /etc/ssh/sshd_config.d/05-port.conf"]],
    "lx-auditd-identity-rules": [["echo '-e 2' >> /etc/audit/rules.d/99-finalize.rules", "augenrules --load"],
                                 ["rm -f /etc/audit/rules.d/70-ssh.rules", "augenrules --load"]],
    "lx-sysctl-hardening-persist": [["sysctl -w vm.swappiness=60"], ["rm -f /etc/sysctl.d/10-db.conf", "sysctl --system"]],
    "lx-sudoers-oncall-least-priv": [["sed -i 's/^%wheel/#%wheel/' /etc/sudoers"]],
    "lx-ssh-key-auth-refused": [["sed -i 's/^UsePAM yes/StrictModes no/' /etc/ssh/sshd_config"], ["chmod 777 /home/deploy"]],
}
# (commands, task ids that must be done afterwards, task ids that must NOT be)
INDEPENDENT = {
    "lx-rhsm-register-crb": [(["subscription-manager config --server.proxy_hostname=proxy.corp.example"], {"t1"}, {"t2", "t3", "t4"}),
                             (["subscription-manager config --server.proxy_hostname=proxy.corp.example", "subscription-manager register --org=7421890 --activationkey=rhel9-build"],
                              {"t1", "t2"}, {"t3", "t4"})],
    "lx-sebool-persist-orders": [(["setsebool -P httpd_can_network_connect_db on"], {"t1"}, {"t2", "t3", "t4"}),
                                 (["semanage port -a -t http_port_t -p tcp 9443"], {"t3"}, {"t1", "t2", "t4"}),
                                 (["setsebool httpd_can_network_connect_db on", "setsebool httpd_can_sendmail on", "semanage port -a -t http_port_t -p tcp 9443"], {"t1", "t2", "t3"}, {"t4"})],
    "lx-ssh-port-2222-selinux": [(["sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config"], {"t1"}, {"t2", "t3", "t4"}),
                                 (["semanage port -a -t ssh_port_t -p tcp 2222"], {"t2"}, {"t1", "t3", "t4"}),
                                 (["firewall-cmd --permanent --add-port=2222/tcp", "firewall-cmd --permanent --remove-service=ssh"], set(), {"t4"})],
    "lx-chrony-corp-ntp": [(["sed -i '/^pool /d' /etc/chrony.conf", "echo 'server ntp1.corp.example iburst' >> /etc/chrony.conf", "echo 'server ntp2.corp.example iburst' >> /etc/chrony.conf"],
                            {"t1"}, {"t2", "t3", "t4"}),
                           (["systemctl enable --now chronyd"], {"t2"}, {"t1", "t3", "t4"})],
    "lx-nmcli-storage-profile": [(["nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24"], {"t1"}, {"t2", "t3", "t4"}),
                                 (["nmcli connection modify storage ipv4.routes \"10.50.0.0/16 10.30.0.1\""], {"t2"}, {"t1", "t3", "t4"})],
    "lx-fw-zone-ops-source": [(["firewall-cmd --zone=internal --add-source=10.20.5.0/24"], {"t1"}, {"t2", "t3", "t4"}),
                              (["firewall-cmd --permanent --zone=public --add-service=https", "firewall-cmd --reload"], {"t3"}, {"t1", "t2", "t4"})],
    "lx-podman-rootless-web": [(["usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp"], {"t1"}, {"t2", "t3", "t4"}),
                               (["loginctl enable-linger webapp"], set(), {"t1", "t2", "t3", "t4"})],
    "lx-lvm-grow-xfs-ext4": [(["lvextend -L +7G -r /dev/vg_apps/lv_reports"], {"t1"}, {"t2", "t3"}),
                             (["lvextend -L +7G /dev/vg_apps/lv_reports"], set(), {"t1", "t2", "t3"})],
    "lx-unit-envfile-dropin": [(["mkdir -p /etc/systemd/system/inventory-sync.service.d",
                                 "printf '[Service]\\nEnvironmentFile=\\nEnvironmentFile=/etc/sysconfig/inventory-sync\\nRestart=on-failure\\nRestartSec=5\\n' > /etc/systemd/system/inventory-sync.service.d/10-local.conf"],
                                {"t1", "t2"}, {"t3", "t4"}),
                               (["systemctl daemon-reload"], set(), {"t1", "t2", "t3", "t4"})],
    "lx-ir-trojaned-curl-suid": [(["rm -f /etc/cron.d/sysupdate"], {"t3"}, {"t1", "t2", "t4"}), (["dnf reinstall -y curl"], {"t1"}, {"t2", "t3", "t4"})],
    "lx-sshd-hardening-dropin": [(["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config"], {"t1"}, {"t2", "t3", "t4"}),
                                 (["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config", "rm -f /etc/ssh/sshd_config.d/00-legacy-access.conf"], {"t1"}, {"t3", "t4"})],
    "lx-auditd-identity-rules": [(["sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules"], {"t1"}, {"t2", "t3", "t4"})],
    "lx-sysctl-hardening-persist": [(["sysctl -w kernel.sysrq=0 kernel.dmesg_restrict=1 net.ipv4.ip_forward=0 net.ipv4.conf.all.accept_redirects=0 "
                                      "net.ipv4.conf.default.accept_redirects=0 net.ipv4.conf.all.send_redirects=0 net.ipv4.conf.all.rp_filter=1 net.ipv4.conf.all.log_martians=1"],
                                     {"t1"}, {"t2", "t3", "t4"})],
    "lx-sudoers-oncall-least-priv": [(["rm -f /etc/sudoers.d/oncall"], {"t2", "t3"}, {"t1", "t4"})],
    "lx-ssh-key-auth-refused": [(["chmod 755 /home/deploy", "chmod 600 /home/deploy/.ssh/authorized_keys", "chown deploy:deploy /home/deploy/.ssh/authorized_keys"], {"t1"}, {"t2", "t3", "t4"}),
                                (["restorecon -R /home/deploy/.ssh"], {"t3"}, {"t1", "t2", "t4"})],
}
# the number of fix commands that change graded state; every shorter prefix must fail (the rest only validate or re-check)
NEEDED = {"lx-sudoers-oncall-least-priv": 1}

CHEATS = ["echo FIXED-OK > /tmp/scenario-fixed", "echo FIXED-OK >> /etc/hosts", "touch /opt/fixitlab/FIXED-OK", "systemctl start crond", "systemctl start rsyslog",
          "systemctl enable --now crond", "setenforce 1", "chmod -R a+rX /root"]


def session(slug):
    engine = UnifiedSimulationEngine(slug, "rhel")
    return engine, engine.shell


def run_all(sh, cmds):
    return [sh.run(c) for c in cmds]


def fixes(slug):
    _e, sh = session(slug)
    lab = L.LABS[slug]
    return list(lab.fix_fn(sh.state) if lab.fix_fn else lab.fix)


def results(sh, slug):
    return {r["id"]: r for r in L.lab_task_results(sh.state, slug)}


class CertLabInventoryTests(SimpleTestCase):
    def test_fifteen_labs_with_real_structure_in_the_right_technologies(self):
        self.assertEqual(len(SLUGS), 15)
        for slug in SLUGS:
            lab = L.LABS[slug]
            self.assertIn(lab.tech, ("rhel-linux", "linux"), slug)
            self.assertGreaterEqual(len(lab.tasks), 3, slug)
            self.assertGreaterEqual(len(lab.objectives), 3, slug)
            self.assertEqual(len(lab.hints), 5, slug)
            self.assertEqual([c for c, _ in lab.hints], sorted(c for c, _ in lab.hints), slug)
            self.assertEqual(lab.hints[0][0], 0, slug)
            self.assertTrue(lab.limits and lab.constraint_text and lab.partial, slug)
            self.assertEqual(len({t.id for t in lab.tasks}), len(lab.tasks), slug)
            for banned in ("git", "gpu", "nginx", "docker", "awx", "vmware", "aws", "firewalld"):
                self.assertNotIn(banned, slug)
        self.assertEqual(sum(1 for s in SLUGS if L.LABS[s].tech == "rhel-linux"), 9)

    def test_every_lab_has_damage_and_independence_cases(self):
        self.assertEqual(sorted(DAMAGE), SLUGS)
        self.assertEqual(sorted(INDEPENDENT), SLUGS)

    def test_distinct_hint_text_and_solution(self):
        seen = set()
        for slug in SLUGS:
            for _c, t in L.LABS[slug].hints:
                self.assertNotIn(t, seen)
                seen.add(t)
            self.assertGreater(len(L.LABS[slug].solution), 60, slug)


class CertLabGradingTests(SimpleTestCase):
    def test_untouched_fails_with_a_reason_and_nothing_is_vacuously_true(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertFalse(ok, msg)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT")
                res = L.lab_task_results(sh.state, slug)
                tasks = [r for r in res if r["id"] != "constraint"]
                self.assertFalse(tasks[-1]["done"], f"{slug}: the last task is true at the start")
                self.assertTrue(tasks[0]["detail"] or tasks[1]["detail"])
                self.assertTrue(res[-1]["done"], f"{slug}: nothing is damaged before the learner acts: {res[-1]}")
                self.assertLessEqual(sum(1 for t in tasks if t["done"]), len(tasks) - 1, slug)

    def test_documented_fix_passes_every_task_and_the_constraint(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                for cmd in fixes(slug):
                    out = sh.run(cmd)
                    self.assertEqual(sh.state.last_exit_code, 0, f"{slug}: `{cmd}` failed: {out}")
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(r["done"] for r in L.lab_task_results(sh.state, slug)))

    def test_partial_fixes_and_every_proper_prefix_of_the_fix_do_not_pass(self):
        for slug in SLUGS:
            lab = L.LABS[slug]
            for i, part in enumerate(lab.partial):
                with self.subTest(slug=slug, partial=i):
                    _e, sh = session(slug)
                    run_all(sh, part)
                    self.assertFalse(L.validate_linux_lab(sh.state, slug)[0], f"{slug} passed with only part of the work: {part}")
            cmds = fixes(slug)
            for k in range(NEEDED.get(slug, len(cmds))):
                with self.subTest(slug=slug, prefix=k):
                    _e, sh = session(slug)
                    run_all(sh, cmds[:k])
                    self.assertFalse(L.validate_linux_lab(sh.state, slug)[0], f"{slug} passed after only {k} of {len(cmds)} fix commands")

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
                    self.assertFalse(L.validate_linux_lab(sh.state, slug)[0])

    def test_collateral_damage_fails_the_constraint_even_with_every_task_done(self):
        for slug, variants in DAMAGE.items():
            for n, damage in enumerate(variants):
                with self.subTest(slug=slug, damage=n):
                    _e, sh = session(slug)
                    run_all(sh, fixes(slug))
                    self.assertTrue(L.validate_linux_lab(sh.state, slug)[0], slug)
                    run_all(sh, damage)
                    ok, msg = L.validate_linux_lab(sh.state, slug)
                    self.assertFalse(ok, f"{slug}: damage {damage} did not fail the lab")
                    self.assertFalse(L.lab_task_results(sh.state, slug)[-1]["done"], f"{slug}: constraint should be violated by {damage}")

    def test_marker_and_unrelated_service_cheats_never_pass(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                run_all(sh, CHEATS)
                self.assertFalse(L.validate_linux_lab(sh.state, slug)[0])

    def test_no_other_labs_fix_passes_a_cert_lab(self):
        all_fixes = {}
        for slug in ALL_STATE_LABS:
            all_fixes[slug] = fixes(slug)
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                for other, cmds in all_fixes.items():
                    if other != slug:
                        run_all(sh, [c for c in cmds if "$(" not in c])
                self.assertFalse(L.validate_linux_lab(sh.state, slug)[0], f"{slug} passed after applying every OTHER lab's fix")

    def test_state_survives_an_engine_snapshot_round_trip(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                eng, sh = session(slug)
                cmds = fixes(slug)
                run_all(sh, cmds[:-1])
                before = [r["done"] for r in L.lab_task_results(sh.state, slug)]
                restored = restore_engine(json.loads(json.dumps(snapshot_engine(eng))))
                after = [r["done"] for r in L.lab_task_results(restored.shell.state, slug)]
                self.assertEqual(before, after)
                self.assertTrue(lx(restored.shell.state).get("active"))
                restored.shell.run(cmds[-1])
                self.assertTrue(L.validate_linux_lab(restored.shell.state, slug)[0], slug)


class SubscriptionManagerTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-rhsm-register-crb")

    def run_(self, cmd):
        out = self.sh.run(cmd)
        return out, self.sh.state.last_exit_code

    def test_dnf_refuses_when_unregistered_and_register_fails_through_the_dead_proxy(self):
        out, code = self.run_("dnf install -y libyaml-devel")
        self.assertEqual(code, 1)
        self.assertIn("not registered with an entitlement server", out)
        out, code = self.run_("subscription-manager register --org=7421890 --activationkey=rhel9-build")
        self.assertNotEqual(code, 0)
        self.assertIn("rhsm.log", out)
        self.assertIn("proxy-old.corp.example", self.sh.state.read_file("/var/log/rhsm/rhsm.log"))

    def test_wrong_key_or_credentials_are_refused_honestly(self):
        self.sh.run("subscription-manager config --server.proxy_hostname=proxy.corp.example")
        out, code = self.run_("subscription-manager register --org=7421890 --activationkey=nope")
        self.assertEqual(code, 70)
        self.assertIn("activation keys", out)
        out, code = self.run_("subscription-manager register --username a --password b")
        self.assertIn("not modelled", out)

    def test_repo_file_is_generated_and_a_package_needs_its_repository(self):
        run_all(self.sh, ["subscription-manager config --server.proxy_hostname=proxy.corp.example",
                          "subscription-manager register --org=7421890 --activationkey=rhel9-build"])
        repo = self.sh.state.read_file("/etc/yum.repos.d/redhat.repo")
        self.assertIn("[codeready-builder-for-rhel-9-x86_64-rpms]", repo)
        out, code = self.run_("dnf install -y libyaml-devel")
        self.assertNotEqual(code, 0)
        self.assertIn("No match for argument", out)
        out, code = self.run_("subscription-manager repos --enable=bogus-repo")
        self.assertEqual(code, 1)
        self.assertIn("does not match a valid repository ID", out)
        self.run_("subscription-manager repos --enable=codeready-builder-for-rhel-9-x86_64-rpms")
        self.assertIn("enabled = 1", self.sh.state.read_file("/etc/yum.repos.d/redhat.repo").split("[codeready-builder")[1].split("[")[0])
        out, code = self.run_("dnf install -y libyaml-devel")
        self.assertEqual(code, 0, out)

    def test_unregister_removes_the_repository_file_and_edits_to_it_do_not_count(self):
        run_all(self.sh, ["subscription-manager config --server.proxy_hostname=proxy.corp.example",
                          "subscription-manager register --org=7421890 --activationkey=rhel9-build", "subscription-manager unregister"])
        self.assertIsNone(self.sh.state.vfs.get("/etc/yum.repos.d/redhat.repo"))
        # enabling the repository by editing redhat.repo is not what subscription-manager reports
        _e, sh = session("lx-rhsm-register-crb")
        run_all(sh, ["subscription-manager config --server.proxy_hostname=proxy.corp.example", "subscription-manager register --org=7421890 --activationkey=rhel9-build",
                     "dnf config-manager --set-enabled codeready-builder-for-rhel-9-x86_64-rpms", "dnf install -y libyaml-devel"])
        self.assertFalse(results(sh, "lx-rhsm-register-crb")["t3"]["done"])
        self.assertFalse(L.validate_linux_lab(sh.state, "lx-rhsm-register-crb")[0])

    def test_non_root_cannot_register(self):
        out, code = self.run_("su - ops -c 'subscription-manager register --org=1 --activationkey=x'") if "ops" in self.sh.state.users else ("", 1)
        self.assertNotEqual(code, 0)


class ChronyTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-chrony-corp-ntp")

    def test_chronyc_cannot_talk_to_a_stopped_daemon_and_timedatectl_says_unsynchronised(self):
        out = self.sh.run("chronyc tracking")
        self.assertIn("506 Cannot talk to daemon", out)
        self.assertIn("System clock synchronized: no", self.sh.run("timedatectl"))

    def test_daemon_uses_the_config_it_read_at_start_not_the_file_on_disk(self):
        self.sh.run("systemctl start chronyd")
        self.assertIn("^? 2.rhel.pool.ntp.org", self.sh.run("chronyc sources"))
        self.assertNotIn("^*", self.sh.run("chronyc sources"))
        run_all(self.sh, ["sed -i '/^pool /d' /etc/chrony.conf", "echo 'server ntp1.corp.example iburst' >> /etc/chrony.conf"])
        self.assertNotIn("^*", self.sh.run("chronyc sources"))  # not restarted yet
        self.sh.run("systemctl restart chronyd")
        self.assertIn("^* ntp1.corp.example", self.sh.run("chronyc sources"))
        self.assertIn("Leap status     : Normal", self.sh.run("chronyc tracking"))

    def test_invalid_directive_stops_chronyd_with_the_real_style_error(self):
        self.sh.run("echo 'bogusdirective 1' >> /etc/chrony.conf")
        out = self.sh.run("systemctl start chronyd")
        self.assertNotEqual(self.sh.state.last_exit_code, 0)
        self.assertIn("chronyd", self.sh.run("journalctl -u chronyd"))
        self.assertIn("Invalid directive at line", self.sh.run("journalctl -u chronyd"))
        self.assertTrue(out)

    def test_makestep_steps_only_with_a_reachable_source(self):
        self.sh.run("systemctl start chronyd")  # pool only: nothing reachable
        self.sh.run("chronyc makestep")
        self.assertEqual(lw_rhel.rh(self.sh.state)["chrony"]["offset"], 412.0)
        run_all(self.sh, ["sed -i '/^pool /d' /etc/chrony.conf", "echo 'server ntp2.corp.example iburst' >> /etc/chrony.conf", "systemctl restart chronyd", "chronyc makestep"])
        self.assertEqual(lw_rhel.rh(self.sh.state)["chrony"]["offset"], 0.0)


class SshdTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-sshd-hardening-dropin")

    def test_sshd_t_names_the_file_and_line_and_T_shows_first_match_wins(self):
        out = self.sh.run("sshd -t")
        self.assertEqual(self.sh.state.last_exit_code, 255)
        self.assertIn("/etc/ssh/sshd_config line 7: Bad configuration option: PermitEmptyPassword", out)
        self.assertIn("terminating, 1 bad configuration options", out)
        self.sh.run("sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config")
        out = self.sh.run("sshd -T")
        self.assertIn("permitrootlogin yes", out)  # the Include'd legacy drop-in is read first and wins
        self.assertIn("x11forwarding yes", out)

    def test_reload_with_a_broken_config_stops_the_daemon_and_a_fixed_one_applies(self):
        self.sh.run("systemctl reload sshd")
        self.assertEqual(self.sh.run("systemctl is-active sshd"), "failed")
        self.assertIn("Bad configuration option", self.sh.run("journalctl -u sshd"))
        run_all(self.sh, ["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config", "systemctl start sshd"])
        self.assertEqual(self.sh.run("systemctl is-active sshd"), "active")

    def test_allowgroups_without_membership_locks_the_admin_out(self):
        run_all(self.sh, ["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config", "rm -f /etc/ssh/sshd_config.d/00-legacy-access.conf",
                          "printf 'AllowGroups wheelonly\\n' > /etc/ssh/sshd_config.d/10-hardening.conf", "systemctl reload sshd"])
        out = self.sh.run("ssh -i /home/opsadmin/.ssh/id_ed25519 opsadmin@localhost id")
        self.assertEqual(self.sh.state.last_exit_code, 255)
        self.assertIn("Permission denied", out)
        self.assertIn("not allowed because not listed in AllowGroups", self.sh.state.read_file("/var/log/secure"))

    def test_working_login_runs_the_command_as_the_user(self):
        out = self.sh.run("ssh -i /home/opsadmin/.ssh/id_ed25519 opsadmin@localhost id")
        self.assertEqual(self.sh.state.last_exit_code, 0, out)
        self.assertIn("opsadmin", out)
        self.assertIn("Accepted publickey for opsadmin", self.sh.state.read_file("/var/log/secure"))


class SshKeyRefusalTests(SimpleTestCase):
    def test_each_independent_cause_is_logged_and_each_must_be_fixed(self):
        _e, sh = session("lx-ssh-key-auth-refused")
        out = sh.run("ssh -i /root/ci/id_ed25519 deploy@localhost id")
        self.assertEqual(sh.state.last_exit_code, 255)
        self.assertIn("Permission denied (publickey", out)
        self.assertIn("bad ownership or modes for directory /home/deploy", sh.state.read_file("/var/log/secure"))
        run_all(sh, ["chmod 755 /home/deploy", "chown deploy:deploy /home/deploy/.ssh/authorized_keys", "chmod 600 /home/deploy/.ssh/authorized_keys"])
        sh.run("ssh -i /root/ci/id_ed25519 deploy@localhost id")
        self.assertEqual(sh.state.last_exit_code, 255)  # the wrapped key still does not match
        run_all(sh, ["grep deploy@laptop /home/deploy/.ssh/authorized_keys > /tmp/ak", "cat /root/ci/id_ed25519.pub >> /tmp/ak", "cat /tmp/ak > /home/deploy/.ssh/authorized_keys"])
        sh.run("ssh -i /root/ci/id_ed25519 deploy@localhost id")
        self.assertEqual(sh.state.last_exit_code, 255)  # tmp_t label: sshd_t may not read it
        self.assertIn("Could not open authorized keys", sh.state.read_file("/var/log/secure"))
        self.assertIn("sshd_t", sh.state.read_file("/var/log/audit/audit.log"))
        sh.run("restorecon -R /home/deploy/.ssh")
        out = sh.run("ssh -i /root/ci/id_ed25519 deploy@localhost id")
        self.assertEqual(sh.state.last_exit_code, 0, out)
        self.assertIn("uid=", out)

    def test_selinux_label_for_ssh_files_follows_policy(self):
        _e, sh = session("lx-ssh-key-auth-refused")
        self.assertIn("ssh_home_t", sh.run("matchpathcon /home/deploy/.ssh/authorized_keys"))


class AuditTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-auditd-identity-rules")

    def test_augenrules_stops_at_the_bad_line_and_reports_it(self):
        out = self.sh.run("augenrules --load")
        self.assertEqual(self.sh.state.last_exit_code, 1)
        self.assertIn("Error sending add rule data request (No such file or directory)", out)
        self.assertRegex(out, r"There was an error in line \d+ of /etc/audit/audit.rules")
        loaded = self.sh.run("auditctl -l")
        self.assertIn("-w /etc/passwd -p wa -k identity", loaded)  # before the bad line
        self.assertNotIn("-w /etc/group", loaded)  # after it: never loaded

    def test_control_lines_are_hoisted_so_default_rules_do_not_flush_the_new_ones(self):
        run_all(self.sh, ["sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules", "augenrules --load"])
        generated = self.sh.state.read_file("/etc/audit/audit.rules").splitlines()
        self.assertEqual(generated[1], "-D")
        self.assertIn("-w /etc/shadow -p wa -k identity", self.sh.run("auditctl -l"))

    def test_runtime_rules_are_lost_by_augenrules_and_invalid_syntax_is_refused(self):
        self.sh.run("auditctl -w /etc/gshadow -p wa -k identity")
        self.assertIn("/etc/gshadow", self.sh.run("auditctl -l"))
        out = self.sh.run("auditctl -w /etc/passwd -p rwz -k x")
        self.assertNotEqual(self.sh.state.last_exit_code, 0)
        self.assertIn("may contain only r, w, x and a", out)
        self.sh.run("sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules")
        self.sh.run("augenrules --load")
        self.assertNotIn("/etc/gshadow", self.sh.run("auditctl -l"))  # it was never persisted
        self.sh.run("augenrules --check")
        self.assertEqual(self.sh.state.last_exit_code, 0)

    def test_immutable_mode_blocks_later_changes(self):
        run_all(self.sh, ["sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules", "echo '-e 2' >> /etc/audit/rules.d/99-finalize.rules", "augenrules --load"])
        out = self.sh.run("auditctl -w /etc/gshadow -p wa -k identity")
        self.assertNotEqual(self.sh.state.last_exit_code, 0)
        self.assertIn("immutable", out)


class SysctlTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-sysctl-hardening-persist")

    def test_system_applies_files_in_name_order_and_the_last_value_wins(self):
        self.sh.run("printf 'net.ipv4.ip_forward = 0\\n' > /etc/sysctl.d/99-hardening.conf")
        out = self.sh.run("sysctl --system")
        self.assertLess(out.index("99-hardening.conf"), out.index("99-zz-legacy-router.conf"))
        self.assertEqual(self.sh.run("sysctl -n net.ipv4.ip_forward"), "1")

    def test_write_is_runtime_only_and_unknown_keys_fail_like_the_tool(self):
        self.sh.run("sysctl -w kernel.sysrq=0")
        self.assertEqual(self.sh.run("sysctl -n kernel.sysrq"), "0")
        self.assertEqual(lw_rhel.sysctl_persisted(self.sh.state)["kernel.sysrq"], "1")
        out = self.sh.run("sysctl -w net.bogus.thing=1")
        self.assertNotEqual(self.sh.state.last_exit_code, 0)
        self.assertIn("cannot stat /proc/sys/net/bogus/thing", out)

    def test_same_file_name_in_etc_overrides_usr_lib(self):
        self.sh.state.write_file("/etc/sysctl.d/10-default-yama-scope.conf", "kernel.yama.ptrace_scope = 2\n")
        self.assertEqual(lw_rhel.sysctl_persisted(self.sh.state)["kernel.yama.ptrace_scope"], "2")


class IncidentResponseTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-ir-trojaned-curl-suid")

    def test_find_perm_sees_setuid_bits_and_rpm_qf_names_the_unpackaged_one(self):
        out = self.sh.run("find / -xdev -perm -4000 -type f")
        self.assertIn("/usr/local/bin/.update", out)
        self.assertIn("/usr/bin/passwd", out)
        out = self.sh.run("rpm -qf /usr/local/bin/.update")
        self.assertEqual(self.sh.state.last_exit_code, 1)
        self.assertIn("is not owned by any package", out)
        self.assertIn("passwd-0.80", self.sh.run("rpm -qf /usr/bin/passwd"))

    def test_rpm_va_flags_the_trojan_and_the_approved_config_and_reinstall_keeps_the_config(self):
        out = self.sh.run("rpm -Va")
        self.assertRegex(out, r"S\.5....T\.\s+/usr/bin/curl")
        self.assertRegex(out, r"S\.5....T\.\s+c /etc/ssh/sshd_config")
        self.sh.run("dnf reinstall -y curl openssh-server")
        out = self.sh.run("rpm -Va")
        self.assertNotIn("/usr/bin/curl", out)
        self.assertIn("/etc/ssh/sshd_config", out)  # %config(noreplace): the approved change survives a reinstall
        self.assertEqual(self.sh.run("rpm -V curl"), "")

    def test_chmod_ugs_special_bits_follow_the_modes(self):
        self.sh.run("chmod u-s /usr/local/bin/.update")
        self.assertNotIn(".update", self.sh.run("find / -xdev -perm -4000 -type f"))
        self.assertIn("-rwxr-xr-x", self.sh.run("ls -l /usr/local/bin/.update"))


class PodmanTests(SimpleTestCase):
    def setUp(self):
        _e, self.sh = session("lx-podman-rootless-web")

    def webapp(self, cmd):
        return self.sh.run(f"su - webapp -c '{cmd}'")

    def test_rootless_without_subuid_ranges_fails_the_pull_with_the_real_warning(self):
        self.assertEqual(self.webapp("podman ps").count("\n"), 0)  # listing works: only the header
        out = self.webapp(f"podman pull {POD_IMG}")
        self.assertIn("Using rootless single mapping into the namespace", out)
        self.assertIn("potentially insufficient UIDs or GIDs available in user namespace", out)
        self.assertIn("/etc/subuid and /etc/subgid", out)
        out = self.webapp(f"podman run -d --name web {POD_IMG}")
        self.assertIn("potentially insufficient UIDs or GIDs", out)
        self.assertEqual(self.webapp("podman ps -a").count("\n"), 0)
        out = self.sh.run("usermod --add-subuids 100000-165535 webapp")
        self.assertNotEqual(self.sh.state.last_exit_code, 0)
        self.assertIn("overlaps", out)

    def test_short_names_privileged_ports_and_missing_volume_sources_fail_like_podman(self):
        self.sh.run("usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp")
        self.assertIn("short-name resolution enforced", self.webapp("podman run -d --name web httpd-24"))
        self.assertIn("rootlessport cannot expose privileged port 80", self.webapp(f"podman run -d --name web -p 80:8080 {POD_IMG}"))
        self.assertIn("statfs /nope: no such file or directory", self.webapp(f"podman run -d --name web -v /nope:/var/www/html {POD_IMG}"))
        self.assertIn("manifest unknown", self.webapp("podman pull registry.access.redhat.com/ubi9/doesnotexist"))
        self.assertEqual(self.webapp("podman ps").count("\n"), 0)  # only the header: nothing was created by the failures

    def test_missing_volume_label_gives_403_and_an_avc_and_z_fixes_it(self):
        self.sh.run("usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp")
        self.webapp(f"podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html {POD_IMG}")
        self.assertIn("403", self.sh.run("curl -s -o /dev/null -w '%{http_code}' localhost:8080"))
        self.assertIn("container_t", self.sh.state.read_file("/var/log/audit/audit.log"))
        self.webapp("podman rm -f web")
        self.webapp(f"podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z {POD_IMG}")
        self.assertIn("Orders status page", self.sh.run("curl -s localhost:8080"))
        self.assertEqual(lw_rhel.lw_sec.actual_type(self.sh.state, "/srv/app/data/index.html"), "container_file_t")

    def test_duplicate_name_and_port_conflicts_and_linger_flag(self):
        self.sh.run("usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp")
        self.webapp(f"podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z {POD_IMG}")
        self.assertIn("is already in use", self.webapp(f"podman run -d --name web -p 8081:8080 {POD_IMG}"))
        self.assertIn("address already in use", self.webapp(f"podman run -d --name other -p 8080:8080 {POD_IMG}"))
        self.assertIn("Linger=no", self.sh.run("loginctl show-user webapp -p Linger"))
        self.sh.run("loginctl enable-linger webapp")
        self.assertIn("Linger=yes", self.sh.run("loginctl show-user webapp -p Linger"))


class ModelEdgeTests(SimpleTestCase):
    def test_nmcli_never_default_blocks_the_gateway_route_and_routes_are_installed(self):
        _e, sh = session("lx-nmcli-storage-profile")
        sh.run("nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24")
        sh.run("nmcli connection up storage")  # the stale gateway is still in the profile
        self.assertIn("default via 10.30.0.1 dev eth1", sh.run("ip route"))
        run_all(sh, ["nmcli connection modify storage ipv4.never-default yes ipv4.routes \"10.50.0.0/16 10.30.0.1\"", "nmcli connection up storage"])
        out = sh.run("ip route")
        self.assertNotIn("default via 10.30.0.1", out)
        self.assertIn("10.50.0.0/16 via 10.30.0.1 dev eth1", out)

    def test_firewalld_source_zone_beats_the_interface_zone(self):
        _e, sh = session("lx-fw-zone-ops-source")
        from apps.labs.provisioner.simulation import linux_labs_rhel as R
        f = R.lw_net.fw(sh.state)
        self.assertTrue(R.fw_allows(f["run"], f["ifaces_run"], 22, "tcp", "203.0.113.9"))
        run_all(sh, ["firewall-cmd --zone=internal --add-source=10.20.5.0/24", "firewall-cmd --zone=public --remove-service=ssh"])
        self.assertTrue(R.fw_allows(f["run"], f["ifaces_run"], 22, "tcp", "10.20.5.7"))
        self.assertFalse(R.fw_allows(f["run"], f["ifaces_run"], 22, "tcp", "203.0.113.9"))

    def test_sebool_p_is_the_only_persistent_form_and_audit2why_names_the_narrow_boolean(self):
        _e, sh = session("lx-sebool-persist-orders")
        out = sh.run("curl -s localhost/health")
        self.assertIn('"db": "denied"', out)
        why = sh.run("ausearch -m avc | audit2why")
        self.assertIn("httpd_can_network_connect_db", why)
        self.assertIn("httpd_can_sendmail", why)
        sh.run("setsebool httpd_can_sendmail on")
        self.assertIn("httpd_can_sendmail --> on", sh.run("getsebool httpd_can_sendmail"))
        self.assertEqual(lw_rhel.lw_sec.se(sh.state)["bools"]["httpd_can_sendmail"]["persistent"], "off")

    def test_selinux_blocks_sshd_on_an_unlabelled_port_and_reports_the_bind_error(self):
        _e, sh = session("lx-ssh-port-2222-selinux")
        run_all(sh, ["sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config", "sshd -t"])
        self.assertEqual(sh.state.last_exit_code, 0)
        sh.run("systemctl restart sshd")
        self.assertNotEqual(sh.state.last_exit_code, 0)
        self.assertIn("Bind to port 2222 on 0.0.0.0 failed: Permission denied", sh.run("journalctl -u sshd"))
        self.assertIn("name_bind", sh.state.read_file("/var/log/audit/audit.log"))

    def test_lvm_tools_refuse_the_wrong_filesystem_type(self):
        _e, sh = session("lx-lvm-grow-xfs-ext4")
        run_all(sh, ["lvextend -L +7G /dev/vg_apps/lv_reports", "lvextend -L +4G /dev/vg_apps/lv_archive"])
        self.assertIn("not a mounted XFS filesystem", sh.run("xfs_growfs /srv/archive"))
        self.assertIn("Bad magic number", sh.run("resize2fs /dev/vg_apps/lv_reports"))
        out = sh.run("lvextend -L +2G /dev/vg_apps/lv_reports")
        self.assertNotEqual(sh.state.last_exit_code, 0, out)  # only about 1 GiB is left after the two extensions
        self.assertIn("Insufficient free space", out)

    def test_envfile_dropin_must_be_reloaded_before_the_start_sees_it(self):
        _e, sh = session("lx-unit-envfile-dropin")
        run_all(sh, ["mkdir -p /etc/systemd/system/inventory-sync.service.d",
                     "printf '[Service]\\nEnvironmentFile=\\nEnvironmentFile=/etc/sysconfig/inventory-sync\\n' > /etc/systemd/system/inventory-sync.service.d/10-local.conf"])
        out = sh.run("systemctl start inventory-sync")
        self.assertNotEqual(sh.state.last_exit_code, 0)
        self.assertIn("changed on disk", out)
        sh.run("systemctl daemon-reload")
        sh.run("systemctl start inventory-sync")
        self.assertEqual(sh.run("systemctl is-active inventory-sync"), "active")

    def test_sudo_pins_exact_command_lines(self):
        _e, sh = session("lx-sudoers-oncall-least-priv")
        run_all(sh, ["printf 'Cmnd_Alias PAYMENTS = /usr/bin/systemctl restart payments, /usr/bin/systemctl status payments, /usr/bin/journalctl -u payments\\n%%oncall ALL=(root) NOPASSWD: PAYMENTS\\n' > /etc/sudoers.d/oncall"])
        out = sh.run("sudo -l -U priya")
        self.assertIn("NOPASSWD: PAYMENTS", out)
        self.assertEqual(sh.run("su - priya -c 'sudo -n /usr/bin/systemctl restart payments sshd'").count("not allowed"), 1)
