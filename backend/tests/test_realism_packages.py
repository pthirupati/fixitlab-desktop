"""One package database: after an install, upgrade or removal every tool must tell the same story (docs/REALISM.md)."""

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


class Probe(SimpleTestCase):
    ubuntu = False

    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug="", simulation_type="rhel")
        self.sh = self.engine.shell
        if self.ubuntu:
            self.sh.state.apply_image_manifest({"os": "ubuntu-22.04"})

    def run_(self, line):
        return str(self.sh.run(line))

    @property
    def rc(self):
        return self.sh.state.last_exit_code

    def restart_app(self):
        self.engine = restore_engine(snapshot_engine(self.engine))
        self.sh = self.engine.shell


class RpmFamily(Probe):
    def present(self):
        self.assertIn("nginx-1", self.run_("rpm -qa"))
        self.assertIn("nginx-1", self.run_("rpm -q nginx"))
        self.assertIn("nginx.x86_64", self.run_("dnf list installed nginx"))
        self.assertEqual(self.run_("which nginx"), "/usr/sbin/nginx")
        self.assertIn("nginx version: nginx/1", self.run_("nginx -v"))
        for path in ("/usr/sbin/nginx", "/usr/lib/systemd/system/nginx.service", "/etc/nginx/nginx.conf"):
            self.assertIn(path, self.run_("rpm -ql nginx"))
            self.assertIn(path, self.run_(f"ls {path}"))
        self.assertIn("nginx", self.run_("rpm -qf /usr/sbin/nginx"))
        self.assertIn("nginx.service", self.run_("systemctl list-unit-files"))
        self.assertIn("nginx:x:", self.run_("cat /etc/passwd"))
        self.assertIn("uid=", self.run_("id nginx"))

    def absent(self):
        self.assertNotIn("nginx-1", self.run_("rpm -qa"))
        self.assertIn("not installed", self.run_("rpm -q nginx"))
        self.assertNotIn("nginx.x86_64", self.run_("dnf list installed"))
        self.run_("which nginx")
        self.assertEqual(self.rc, 1)
        self.assertIn("command not found", self.run_("nginx -v"))
        self.assertEqual(self.rc, 127)
        self.assertIn("No such file", self.run_("ls /usr/sbin/nginx"))
        self.assertNotIn("nginx.service", self.run_("systemctl list-unit-files"))
        self.assertNotIn(":80 ", self.run_("ss -tlnp"))

    def test_install_remove_and_app_restart_agree(self):
        self.run_("dnf install -y nginx")
        self.run_("systemctl enable --now nginx")
        self.present()
        self.assertIn(":80 ", self.run_("ss -tlnp"))
        self.restart_app()
        self.present()
        self.run_("reboot")
        self.present()
        self.run_("dnf remove -y nginx")
        self.absent()
        self.restart_app()
        self.absent()

    def test_rpm_erase_has_the_same_consequences(self):
        self.run_("dnf install -y tree")
        self.assertEqual(self.run_("which tree"), "/usr/bin/tree")
        self.assertIn("tree v", self.run_("tree --version"))
        self.run_("rpm -e tree")
        self.run_("rpm -q tree")
        self.assertEqual(self.rc, 1)
        self.run_("which tree")
        self.assertEqual(self.rc, 1)
        self.assertIn("command not found", self.run_("tree"))

    def test_dnf_history_records_each_transaction(self):
        self.run_("dnf install -y tree")
        self.run_("dnf remove -y tree")
        history = self.run_("dnf history")
        self.assertIn("install -y tree", history)
        self.assertIn("remove -y tree", history)
        self.assertIn("tree", self.run_("dnf history info last"))
        self.assertIn("tree", self.run_("cat /var/log/dnf.rpm.log"))

    def test_apt_and_dpkg_are_not_on_a_red_hat_guest(self):
        for line in ("apt list --installed", "dpkg -l", "apt-get install -y tree"):
            self.assertIn("command not found", self.run_(line), line)
            self.assertEqual(self.rc, 127, line)

    def test_check_update_only_checks(self):
        before = self.run_("rpm -qa")
        self.run_("dnf check-update")
        self.assertIn(self.rc, (0, 100))
        self.assertEqual(before, self.run_("rpm -qa"))

    def test_npm_follows_the_packages_and_keeps_what_it_installs(self):
        self.assertIn("command not found", self.run_("npm --version"))
        self.run_("dnf install -y nodejs npm")
        self.assertRegex(self.run_("node --version"), r"^v\d+\.")
        self.run_("npm install -g pm2")
        self.assertEqual(self.run_("which pm2"), "/usr/local/bin/pm2")
        self.assertIn("pm2@", self.run_("npm list -g"))
        self.restart_app()
        self.assertIn("pm2@", self.run_("npm list -g"))
        self.run_("npm uninstall -g pm2")
        self.run_("which pm2")
        self.assertEqual(self.rc, 1)

    def test_pip_install_and_uninstall_move_the_command(self):
        self.run_("pip3 install flask")
        self.assertEqual(self.run_("which flask"), "/usr/local/bin/flask")
        self.assertIn("Version: 3.0.3", self.run_("pip3 show flask"))
        self.assertIn("python3.9", self.run_("pip3 show flask"))
        self.assertIn("3.9", self.run_("python3 --version"))
        self.run_("pip3 uninstall -y flask")
        self.run_("which flask")
        self.assertEqual(self.rc, 1)


class DebianFamily(Probe):
    ubuntu = True

    def test_install_remove_purge_agree(self):
        self.run_("apt-get install -y apache2")
        self.assertRegex(self.run_("dpkg -l"), r"(?m)^ii\s+apache2\s")
        self.assertEqual(self.run_("which apache2"), "/usr/sbin/apache2")
        self.assertIn("/usr/sbin/apache2", self.run_("dpkg -L apache2"))
        self.assertIn("install ok installed", self.run_("dpkg -s apache2"))
        self.run_("systemctl start apache2")
        self.assertIn("active", self.run_("systemctl is-active apache2"))
        self.assertIn("apache2", self.run_("cat /var/log/apt/history.log"))
        self.restart_app()
        self.assertRegex(self.run_("dpkg -l"), r"(?m)^ii\s+apache2\s")
        self.run_("apt-get remove -y apache2")
        self.assertRegex(self.run_("dpkg -l"), r"(?m)^rc\s+apache2\s")
        self.run_("which apache2")
        self.assertEqual(self.rc, 1)
        self.run_("apt-get purge -y apache2")
        self.assertNotRegex(self.run_("dpkg -l"), r"(?m)^\w\w\s+apache2\s")

    def test_rpm_and_dnf_are_not_on_a_debian_guest(self):
        for line in ("rpm -qa", "dnf list installed"):
            self.assertIn("command not found", self.run_(line), line)
            self.assertEqual(self.rc, 127, line)


class StateAndColumns(Probe):
    def test_groups_named_at_useradd_are_real(self):
        self.run_("useradd -G wheel ravi")
        self.assertIn("wheel", self.run_("id ravi"))
        self.assertRegex(self.run_("grep wheel /etc/group"), r"wheel:x:10:.*ravi")
        self.run_("useradd -G nosuchgroup mei")
        self.assertEqual(self.rc, 6)
        self.run_("id mei")
        self.assertEqual(self.rc, 1)

    def test_passwd_status_and_lock(self):
        self.run_("useradd ravi")
        self.run_("passwd -l ravi")
        self.assertTrue(self.run_("passwd -S ravi").startswith("ravi LK "))
        self.run_("passwd -u ravi")
        self.assertTrue(self.run_("passwd -S ravi").startswith("ravi PS "))

    def test_ls_d_names_the_directory(self):
        self.assertRegex(self.run_("ls -ld /etc"), r"^d\S+ .* /etc$")

    def test_exit_codes(self):
        self.run_("umount /nowhere")
        self.assertEqual(self.rc, 32)

    def test_ps_ef_has_system_v_columns(self):
        head = self.run_("ps -ef").splitlines()[0].split()
        self.assertEqual(head, ["UID", "PID", "PPID", "C", "STIME", "TTY", "TIME", "CMD"])

    def test_df_variants(self):
        self.assertIn("Type", self.run_("df -hT").splitlines()[0])
        self.assertIn("Inodes", self.run_("df -i").splitlines()[0])
        self.assertIn(" /boot", self.run_("df -h"))

    def test_volume_group_adds_up(self):
        self.assertRegex(self.run_("vgs"), r"rhel\s+1\s+2\s+0\s+\S+\s+48\.00g\s+8\.00g")
        self.assertRegex(self.run_("lvs"), r"root\s+rhel\s+\S+\s+32\.00g")

    def test_tar_old_style_options(self):
        self.run_("tar czf /tmp/etc.tgz /etc/ssh")
        self.assertIn("/etc/ssh/sshd_config", self.run_("tar tzf /tmp/etc.tgz"))

    def test_timezone_changes_the_clock(self):
        self.run_("timedatectl set-timezone Asia/Kolkata")
        self.assertIn("IST", self.run_("date"))
        self.assertIn("Asia/Kolkata", self.run_("timedatectl"))

    def test_modules_follow_modprobe_and_modules_load_d(self):
        self.run_("modprobe br_netfilter")
        self.assertIn("br_netfilter", self.run_("lsmod"))
        self.run_("reboot")
        self.assertNotIn("br_netfilter", self.run_("lsmod"))
        self.run_("echo br_netfilter > /etc/modules-load.d/k8s.conf")
        self.run_("reboot")
        self.assertIn("br_netfilter", self.run_("lsmod"))

    def test_base_files_are_there(self):
        self.assertIn("/dev/mapper/rhel-root", self.run_("cat /etc/fstab"))
        self.assertIn("SELINUX=enforcing", self.run_("cat /etc/selinux/config"))

class Reboot(Probe):
    def test_a_boot_keeps_the_root_file_system(self):
        from apps.labs.provisioner.simulation import lw_boot

        self.run_("echo before > /root/note")
        self.run_("echo cfg > /boot/note")
        lw_boot.reboot(self.sh)
        self.assertEqual(self.run_("cat /root/note"), "before")
        self.assertEqual(self.run_("cat /boot/note"), "cfg")


class LongOptions(Probe):
    """A long option is a word, not a bundle of the short flags that happen to spell it."""

    def setUp(self):
        super().setUp()
        for line in ("mkdir -p /srv/app/logs", "echo code > /srv/app/main.py", "echo noise > /srv/app/logs/a.log"):
            self.run_(line)

    def test_tar_exclude_leaves_the_files_out(self):
        for line in ("tar -czf /tmp/a.tgz --exclude=logs /srv/app", "tar --create --gzip --file=/tmp/b.tgz --exclude '*.log' /srv/app",
                     "tar czf /tmp/c.tgz --exclude=/srv/app/logs /srv/app"):
            self.run_(line)
        for name in ("a", "b", "c"):
            listed = self.run_(f"tar -tzf /tmp/{name}.tgz")
            self.assertIn("/srv/app/main.py", listed, name)
            self.assertNotIn("a.log", listed, name)
        self.assertIn("/srv/app/main.py", self.run_("tar --list --file /tmp/a.tgz"))
        self.run_("tar --extract --file=/tmp/a.tgz --directory=/opt/restore")
        self.assertEqual(self.run_("cat /opt/restore/srv/app/main.py"), "code")

    def test_tar_rejects_an_option_it_does_not_have(self):
        self.assertIn("unrecognized option", self.run_("tar --nonsense -cf /tmp/a.tar /srv/app"))
        self.assertEqual(self.rc, 64)

    def test_force_is_not_recursive(self):
        self.assertIn("Is a directory", self.run_("rm --force /srv/app"))
        self.assertEqual(self.run_("cat /srv/app/main.py"), "code")
        self.run_("rm --recursive --force /srv/app")
        self.assertIn("No such file", self.run_("cat /srv/app/main.py"))

    def test_other_long_options_mean_what_they_say(self):
        self.assertEqual(self.run_("ls --color=auto /srv/app").split(), ["logs", "main.py"])
        self.assertEqual(self.run_("uname --kernel-release"), self.sh.state.kernel)
        self.run_("printf '1\\n3\\n2\\n' > /tmp/n")
        self.assertEqual(self.run_("sort --numeric-sort /tmp/n").split(), ["1", "2", "3"])
        self.assertEqual(self.run_("head --lines=2 /tmp/n").split(), ["1", "3"])
        self.run_("cp --recursive /srv/app /srv/copy")
        self.assertEqual(self.run_("cat /srv/copy/main.py"), "code")
