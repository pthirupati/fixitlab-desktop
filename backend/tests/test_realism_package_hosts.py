"""The shared package model on the GPU node, the AI hall hosts and inside containers, and the Linux command formats
that go with it (docs/REALISM.md)."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import container_pkgs, datacenter_engine as dc, gpu_shell
from tests.test_gpu_vendor_labs import fresh

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "pkg-hosts"}}


class GpuNodePackages(SimpleTestCase):
    def test_apt_dpkg_and_the_files_agree(self):
        S = fresh("nv-driver-upgrade")
        run = lambda line: gpu_shell.run_line(S, line)["out"]
        self.assertIn("Setting up nginx", run("apt-get install -y nginx"))
        self.assertIn("/usr/sbin/nginx", run("which nginx"))
        self.assertRegex(run("dpkg -l nginx"), r"ii +nginx ")
        self.assertIn("nginx/jammy", run("apt list --installed"))
        self.assertIn("/usr/sbin/nginx", run("dpkg -L nginx"))
        self.assertIn("Removing nginx", run("apt-get remove -y nginx"))
        self.assertNotRegex(run("dpkg -l"), r"ii +nginx ")
        self.assertNotIn("/usr/sbin/nginx", run("which nginx"))


@override_settings(CACHES=LOCMEM)
class HallHostPackages(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, "dc-dimm-ecc-replace")

    def run_on(self, line, host="dgx-02"):
        res = dc.apply_action(self.sid, "aihall_exec", {"line": line, "host": host})
        self.assertTrue(res.get("ok"), res)
        return res["output"]

    def test_install_needs_root_and_survives_a_reboot(self):
        self.run_on("useradd -m -s /bin/bash alice; echo alice:s3cret | chpasswd; usermod -aG sudo alice")
        res = dc.apply_action(self.sid, "aihall_exec", {"line": "ssh alice@10.40.0.15", "host": ""})
        alice = res["host"]
        self.assertIn("Permission denied", self.run_on("apt install -y htop", alice))
        self.assertIn("Setting up htop", self.run_on("sudo apt install -y htop", alice))
        self.assertIn("/usr/bin/htop", self.run_on("which htop"))
        self.run_on("reboot")
        self.assertRegex(self.run_on("dpkg -l htop"), r"ii +htop ")
        self.assertIn("Removing htop", self.run_on("apt remove -y htop"))
        self.assertIn("command not found", self.run_on("htop --version"))


class ContainerPackages(SimpleTestCase):
    def test_lists_then_confirmation_then_root(self):
        layer = {}
        run = lambda *a, root=True: container_pkgs.run(layer, a[0], list(a[1:]), root=root)
        self.assertEqual(run("apt-get", "install", "-y", "curl")[0], 100)
        self.assertEqual(run("apt-get", "update", root=False)[0], 100)
        self.assertEqual(run("apt-get", "update")[0], 0)
        self.assertEqual(run("apt-get", "install", "curl")[0], 1)
        code, _text, new, _gone = run("apt-get", "install", "-y", "curl")
        self.assertEqual((code, new), (0, ["curl"]))
        self.assertIn("curl", run("dpkg", "-l")[1])
        self.assertEqual(run("apk", "add", "curl", root=False)[0], 99)


class LinuxFormats(SimpleTestCase):
    def setUp(self):
        self.sh = UnifiedSimulationEngine(scenario_slug="", simulation_type="rhel").shell

    def test_columns_dates_mounts_and_exit_codes(self):
        run = lambda line: str(self.sh.run(line))
        self.assertIn("FSVER", run("lsblk -f"))
        self.assertIn("FSUSE%", run("lsblk -f"))
        self.assertIn("proc on /proc type proc", run("mount"))
        run("touch /root/new.txt")
        self.assertNotIn("Jun 14 10:00", run("ls -l /etc/hosts"))
        for name in ("git", "vim"):
            self.assertIn(f"{name}-", run(f"rpm -q {name}"))
        self.assertIn("No such file", run("grep x /no/such"))
        self.assertEqual(self.sh.state.last_exit_code, 2)
        run("rm /no/such")
        self.assertEqual(self.sh.state.last_exit_code, 1)


class PodPackages(SimpleTestCase):
    def test_what_a_pod_installs_stays_in_that_pod(self):
        sh = UnifiedSimulationEngine(scenario_slug="", simulation_type="kubernetes").shell
        run = lambda line: str(sh.run(line))
        run("kubectl run web --image=nginx")
        run("kubectl run other --image=nginx")
        self.assertIn("Unable to locate package htop", run("kubectl exec web -- apt-get install -y htop"))
        run("kubectl exec web -- apt-get update")
        self.assertIn("Setting up htop", run("kubectl exec web -- apt-get install -y htop"))
        self.assertIn("htop", run("kubectl exec web -- dpkg -l"))
        self.assertNotIn("htop", run("kubectl exec other -- dpkg -l"))


class ExitCodes(SimpleTestCase):
    def test_nothing_to_show_is_not_success(self):
        sh = UnifiedSimulationEngine(scenario_slug="", simulation_type="rhel").shell
        for line, code in (("df /no/such", 1), ("ps -p 99999", 1), ("uname -Q", 1), ("ls /no/such", 2), ("findmnt /no/such", 1)):
            sh.run(line)
            self.assertEqual(sh.state.last_exit_code, code, line)
        self.assertEqual(str(sh.run("tar -czf /tmp/h.tgz /etc/hosts 2>/dev/null")), "")


class LinksOwnersAndArchives(SimpleTestCase):
    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug="", simulation_type="rhel")
        self.sh = self.engine.shell

    def run_(self, line):
        return str(self.sh.run(line))

    def test_symbolic_links(self):
        self.run_("mkdir -p /srv/v1; echo one > /srv/v1/app.conf; ln -s /srv/v1 /srv/current")
        self.assertIn("/srv/current -> /srv/v1", self.run_("ls -l /srv/current"))
        self.assertIn("symbolic link", self.run_("stat /srv/current"))
        self.assertEqual(self.run_("readlink /srv/current"), "/srv/v1")
        self.run_("echo two > /srv/current/app.conf")
        self.assertEqual(self.run_("cat /srv/v1/app.conf"), "two")
        self.assertIn("File exists", self.run_("ln -s /tmp /srv/current/app.conf"))
        self.run_("rm /srv/current")
        self.assertEqual(self.run_("cat /srv/v1/app.conf"), "two")

    def test_ls_d_and_recursive_chown(self):
        self.run_("mkdir -p /srv/site/a; echo x > /srv/site/a/f")
        self.assertEqual(self.run_("ls -d /srv/site"), "/srv/site")
        self.assertEqual(self.run_("ls -d /srv/site /etc").split(), ["/srv/site", "/etc"])
        self.run_("chown -R nginx:nginx /srv/site")
        for path in ("/srv/site", "/srv/site/a", "/srv/site/a/f"):
            self.assertEqual(self.run_(f"stat -c %U:%G {path}"), "nginx:nginx", path)

    def test_tar_keeps_relative_names_and_unpacks_under_c(self):
        self.run_("mkdir -p /srv/app/conf /tmp/out; echo port=1 > /srv/app/conf/a.ini")
        self.assertEqual(self.run_("tar -czf /tmp/a.tgz -C /srv app"), "")
        self.assertEqual(self.run_("tar -tzf /tmp/a.tgz").split(), ["app/", "app/conf/", "app/conf/a.ini"])
        self.run_("tar -xzf /tmp/a.tgz -C /tmp/out")
        self.assertEqual(self.run_("cat /tmp/out/app/conf/a.ini"), "port=1")
        self.run_("cd /srv/app; tar -czf /tmp/b.tgz conf")
        self.assertEqual(self.run_("tar -tzf /tmp/b.tgz").split(), ["conf/", "conf/a.ini"])
