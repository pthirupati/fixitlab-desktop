"""Users, files and the editor on the Linux hosts of the AI hall (DC-17, DC-28) and the change record (DC-25)."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-host-os"}}


@override_settings(CACHES=LOCMEM)
class HostOsTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, "dc-dimm-ecc-replace")

    def act(self, action, ok=True, **payload):
        res = dc.apply_action(self.sid, action, payload)
        self.assertEqual(res.get("ok"), ok, f"{action} {payload}: {res}")
        return res

    def run_on(self, line, host="dgx-02"):
        res = self.act("aihall_exec", line=line, host=host)
        return res["output"], res["host"]

    def out(self, line, host="dgx-02"):
        return self.run_on(line, host)[0]

    def test_files_directories_pipes_and_redirects(self):
        self.assertEqual(self.out("mkdir -p /opt/app/conf && cd /opt/app && echo port=80 > conf/app.ini"), "")
        self.assertEqual(self.out("cat /opt/app/conf/app.ini"), "port=80")
        self.out("echo debug=1 >> /opt/app/conf/app.ini; sed -i 's/80/8080/' /opt/app/conf/app.ini")
        self.assertEqual(self.out("cat /opt/app/conf/app.ini | grep port"), "port=8080")
        self.out("cp -r /opt/app /opt/copy && mv /opt/copy/conf/app.ini /opt/copy/app.ini")
        self.assertIn("/opt/copy/app.ini", self.out("find /opt -name '*.ini'"))
        self.assertIn("-rw-r--r--", self.out("ls -l /opt/copy/app.ini"))
        self.out("rm -r /opt/copy")
        self.assertIn("No such file", self.out("ls /opt/copy"))
        self.assertIn("refusing", self.out("rm -rf /"))
        self.assertEqual(self.out("cat /nope || echo missing").splitlines()[-1], "missing")

    def test_users_permissions_sudo_and_ssh(self):
        self.assertIn("Permission denied", self.out("ssh alice@10.40.0.15", ""))
        self.out("useradd -m -s /bin/bash alice")
        self.assertIn("uid=1000(alice)", self.out("id alice"))
        self.assertIn("Permission denied", self.out("ssh alice@10.40.0.15", ""))  # no password yet
        self.out("echo alice:s3cret | chpasswd")
        banner, host = self.run_on("ssh alice@10.40.0.15", "")
        self.assertEqual(host, "dgx-02(alice:/home/alice)")
        self.assertIn("Welcome", banner)
        self.assertEqual(self.out("whoami", host), "alice")
        self.assertIn("Permission denied", self.out("cat /etc/shadow", host))
        self.assertIn("Permission denied", self.out("echo x > /etc/motd", host))
        self.assertIn("Permission denied", self.out("systemctl stop slurmd", host))
        self.assertIn("not in the sudoers", self.out("sudo whoami", host))
        self.out("usermod -aG sudo alice")
        self.assertEqual(self.out("sudo whoami", host), "root")
        self.assertEqual(self.out("whoami", host), "alice")
        self.assertEqual(self.run_on("exit", host)[1], "workstation")

    def test_su_and_exit_return_to_root(self):
        self.out("useradd -m bob")
        host = self.run_on("su - bob")[1]
        self.assertEqual(host, "dgx-02(bob:/home/bob:root)")
        self.assertEqual(self.run_on("exit", host)[1], "dgx-02")

    def test_packages_and_hostname(self):
        self.assertIn("Setting up nginx", self.out("apt-get install -y nginx vim"))
        self.assertIn("active (running)", self.out("systemctl status nginx"))
        self.out("apt-get remove nginx")
        self.assertIn("could not be found", self.out("systemctl status nginx"))
        self.out("echo gpu-node-a > /etc/hostname")
        self.assertEqual(self.out("hostname"), "gpu-node-a")

    def test_the_editor_opens_and_saves_a_file_on_the_host(self):
        res = self.act("aihall_exec", line="vi /etc/motd", host="dgx-02")
        self.assertEqual(res["editor"]["path"], "/etc/motd")
        self.assertEqual(res["editor"]["content"], "")
        self.act("aihall_write", host="dgx-02", path="/etc/motd", content="maintenance at 22:00")
        self.assertEqual(self.out("cat /etc/motd"), "maintenance at 22:00")
        self.out("useradd -m carol")
        self.act("aihall_write", ok=False, host="dgx-02(carol:/home/carol)", path="/etc/motd", content="no")
        self.act("aihall_write", ok=False, host="leaf-eth-01", path="/etc/motd", content="no")

    def test_a_part_is_not_pulled_without_a_change_record(self):
        payload = {"server": "xe-01", "part": "drive3", "op": "remove"}
        self.assertIn("change record", self.act("aihall_part", ok=False, **payload)["error"])
        self.act("aihall_change", server="xe-01", op="open")
        self.act("aihall_part", **payload)
