"""Depth added to the cloud and platform simulators: delete refusals, locks, objects, finalizers, captures and more."""
import base64
import struct
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.labs.provisioner.simulation.networking_state import NetworkingState
from apps.vmware_sim import aws_engine, azure_engine, docker_engine, gcp_engine, netlab_linux, netlab_model as nm
from apps.vmware_sim import terraform_lang
from apps.vmware_sim.vyos_views import apply_cli_line

from .test_interconnect import EnvironmentCase
from .test_netapp_labs import _Lab

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "cloud-depth"}}


@override_settings(CACHES=LOCMEM)
class Base(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())


class AwsIamDeleteTests(Base):
    def setUp(self):
        super().setUp()
        aws_engine.get_state(self.sid)
        aws_engine.apply_action(self.sid, "login", {})
        self.shell = RHELShell(hostname="rhel-app01")
        self.shell.state.session_id = self.sid

    def test_a_user_with_policies_or_groups_cannot_be_deleted_from_the_cli(self):
        run = self.shell.run
        self.assertIn("must detach all policies first", run("aws iam delete-user --user-name readonly-user"))
        run("aws iam detach-user-policy --user-name readonly-user --policy-arn arn:aws:iam::aws:policy/ReadOnlyAccess")
        self.assertIn("must remove users from group first", run("aws iam delete-user --user-name readonly-user"))
        run("aws iam remove-user-from-group --user-name readonly-user --group-name ReadOnly")
        self.assertIn("must delete login profile first", run("aws iam delete-user --user-name readonly-user"))
        run("aws iam delete-login-profile --user-name readonly-user")
        self.assertNotIn("error", run("aws iam delete-user --user-name readonly-user").lower())
        self.assertIn("NoSuchEntity", run("aws iam get-user --user-name readonly-user"))

    def test_the_console_removes_what_the_user_holds(self):
        res = aws_engine.apply_action(self.sid, "delete_iam_user", {"name": "admin-user"})
        self.assertTrue(res["ok"], res)
        groups = aws_engine.get_state(self.sid)["state"]["iamGroups"]
        self.assertNotIn("admin-user", [u for g in groups for u in g["users"]])

    def test_inventory_only_pages_are_named(self):
        self.assertIn("guardduty", aws_engine.get_state(self.sid)["state"]["view_only_services"])


class AzureTests(Base):
    def setUp(self):
        super().setUp()
        azure_engine.get_state(self.sid)
        azure_engine.apply_action(self.sid, "login", {})
        state = azure_engine.get_state(self.sid)["state"]
        self.group = state["resource_groups"][0]["name"]
        self.account = state["storage_accounts"][0]["name"]
        self.container = state["storage_accounts"][0]["blob_containers"][0]["name"]

    def az(self, line):
        return azure_engine.run_command(self.sid, line)

    def test_a_readonly_lock_stops_writes_and_deletes_until_removed(self):
        vm = azure_engine.get_state(self.sid)["state"]["vms"][0]
        group = vm["resource_group"]
        self.assertEqual(self.az(f"az lock create -n keep -g {group} --lock-type ReadOnly")["rc"], 0)
        stopped = self.az(f"az vm stop -g {group} -n {vm['name']}")
        self.assertIn("ScopeLocked", stopped["stderr"])
        self.assertEqual(self.az("az vm list")["rc"], 0)
        self.assertEqual(self.az(f"az lock delete -n keep -g {group}")["rc"], 0)
        self.assertEqual(self.az(f"az vm stop -g {group} -n {vm['name']}")["rc"], 0)

    def test_blob_upload_lease_and_delete(self):
        where = f"--account-name {self.account} -c {self.container}"
        self.assertEqual(self.az(f"az storage blob upload {where} -n a.txt --data hello")["rc"], 0)
        self.assertIn("BlobAlreadyExists", self.az(f"az storage blob upload {where} -n a.txt --data again")["stderr"])
        lease = self.az(f"az storage blob lease acquire {where} -b a.txt --lease-duration -1")["stdout"].strip('"')
        self.assertIn("LeaseIdMissing", self.az(f"az storage blob delete {where} -n a.txt")["stderr"])
        self.assertIn("LeaseAlreadyPresent", self.az(f"az storage blob lease acquire {where} -b a.txt")["stderr"])
        self.assertEqual(self.az(f"az storage blob delete {where} -n a.txt --lease-id {lease}")["rc"], 0)
        self.assertNotIn("a.txt", self.az(f"az storage blob list {where}")["stdout"])

    def test_service_bus_basic_has_no_topics(self):
        self.assertEqual(self.az(f"az servicebus namespace create -g {self.group} -n fx-orders-bus --sku Basic")["rc"], 0)
        ns = f"-g {self.group} --namespace-name fx-orders-bus"
        self.assertEqual(self.az(f"az servicebus queue create {ns} -n orders")["rc"], 0)
        self.assertIn("orders", self.az(f"az servicebus queue list {ns}")["stdout"])
        self.assertIn("Basic", self.az(f"az servicebus topic create {ns} -n t1")["stderr"])


class GcpTests(Base):
    def setUp(self):
        super().setUp()
        gcp_engine.get_state(self.sid)
        gcp_engine.apply_action(self.sid, "login", {})

    def gc(self, line):
        return gcp_engine.run_command(self.sid, line)

    def test_versioned_objects_keep_old_generations_and_preconditions_hold(self):
        url = "gs://fixitlab-prod-assets/app/config.json"
        copy = "gs://fixitlab-prod-assets/app/config.bak"
        self.assertEqual(self.gc("gcloud storage buckets update gs://fixitlab-prod-assets --versioning")["rc"], 0)
        self.assertEqual(self.gc(f"gcloud storage cp {url} {copy} --if-generation-match=0")["rc"], 0)
        self.assertIn("412", self.gc(f"gcloud storage cp {url} {copy} --if-generation-match=0")["stderr"])
        self.assertEqual(self.gc(f"gcloud storage rm {copy}")["rc"], 0)
        self.assertNotIn("config.bak", self.gc("gcloud storage ls gs://fixitlab-prod-assets")["stdout"])
        old = next(l for l in self.gc("gsutil ls -a gs://fixitlab-prod-assets")["stdout"].splitlines() if "config.bak#" in l)
        self.assertEqual(self.gc(f"gsutil cp {old} {copy}")["rc"], 0)
        self.assertIn("config.bak", self.gc("gsutil ls gs://fixitlab-prod-assets")["stdout"])

    def test_kms_versions_are_scheduled_for_destruction_and_restored(self):
        where = "--location=global --keyring=app"
        self.assertEqual(self.gc("gcloud kms keyrings create app --location=global")["rc"], 0)
        self.assertEqual(self.gc(f"gcloud kms keys create db {where} --purpose=encryption")["rc"], 0)
        self.assertIn("ENCRYPT_DECRYPT", self.gc(f"gcloud kms keys list {where}")["stdout"])
        self.assertIn("DESTROY_SCHEDULED", self.gc(f"gcloud kms keys versions destroy 1 --key=db {where}")["stdout"])
        self.assertIn("DISABLED", self.gc(f"gcloud kms keys versions restore 1 --key=db {where}")["stdout"])
        self.assertIn("ALREADY_EXISTS", self.gc("gcloud kms keyrings create app --location=global")["stderr"])


class DockerCopyTests(Base):
    def test_a_directory_is_copied_into_and_out_of_a_container(self):
        docker_engine.get_state(self.sid, "dock-bind-mount-shadows-code")

        def cli(line):
            res = docker_engine.apply_action(self.sid, "cli", {"line": line})
            self.assertTrue(res["ok"], f"{line}: {res}")
            return res["output"]

        cli("docker run -d --name web nginx")
        cli("mkdir -p /tmp/conf/sub")
        cli("echo one > /tmp/conf/a.txt")
        cli("echo two > /tmp/conf/sub/b.txt")
        cli("docker cp /tmp/conf web:/tmp")
        self.assertIn("two", cli("docker exec web cat /tmp/conf/sub/b.txt"))
        cli("docker cp web:/tmp/conf /tmp/back")
        self.assertIn("one", cli("cat /tmp/back/a.txt"))
        self.assertIn("two", cli("cat /tmp/back/sub/b.txt"))


class TerraformFunctionTests(SimpleTestCase):
    def test_fileset_filebase64_and_matchkeys(self):
        token = terraform_lang.WORKSPACE_FILES.set({"main.tf": "x", "files/a.conf": "A", "files/deep/b.conf": "B"})
        self.addCleanup(terraform_lang.WORKSPACE_FILES.reset, token)
        fn = terraform_lang.FUNCTIONS
        self.assertEqual(list(fn["fileset"](".", "files/*.conf")), ["files/a.conf"])
        self.assertEqual(list(fn["fileset"]("files", "**/*.conf")), ["a.conf", "deep/b.conf"])
        self.assertEqual(list(fn["fileset"](".", "files/{a,z}.conf")), ["files/a.conf"])
        self.assertEqual(fn["filebase64"]("files/a.conf"), "QQ==")
        self.assertEqual(fn["matchkeys"](["i-1", "i-2"], ["a", "b"], ["b"]), ["i-2"])


class VyosTests(SimpleTestCase):
    def cli(self, *lines):
        return [apply_cli_line(self.net, line) for line in lines][-1]

    def setUp(self):
        self.net = NetworkingState("")

    def test_commit_refuses_a_shaper_without_a_default_class(self):
        out = self.cli("configure", "set qos policy shaper WAN bandwidth 50mbit", "set qos interface eth0 egress WAN", "commit")
        self.assertIn("default", out)
        self.assertIn("Commit failed", out)
        self.assertNotIn("Commit failed", self.cli("set qos policy shaper WAN default bandwidth 100%", "commit"))

    def test_a_complete_ipsec_peer_shows_in_show_vpn_ipsec_sa(self):
        peer = "set vpn ipsec site-to-site peer HQ"
        out = self.cli("configure", f"{peer} remote-address 192.0.2.10", "commit")
        self.assertIn("Missing ike-group", out)
        self.cli("set vpn ipsec ike-group IKE proposal 1 hash sha256", "set vpn ipsec esp-group ESP proposal 1 hash sha256",
                 f"{peer} ike-group IKE", f"{peer} default-esp-group ESP",
                 f"{peer} authentication mode pre-shared-secret", f"{peer} tunnel 1 local prefix 10.0.0.0/24", "commit", "exit")
        self.assertIn("HQ-tunnel-1", self.cli("show vpn ipsec sa"))
        self.cli("configure", "delete vpn ipsec site-to-site peer HQ", "commit", "exit")
        self.assertIn("not configured", self.cli("show vpn ipsec sa"))


class CaptureTests(SimpleTestCase):
    def setUp(self):
        self.state = nm.new_state()
        nm.add_host(self.state, "A", "10.0.0.1")
        nm.add_host(self.state, "B", "10.0.0.2")
        nm.link(self.state, "A", "eth0", "B", "eth0")

    def run_on(self, line, dev="A"):
        return netlab_linux.run(self.state, dev, line)["out"]

    def test_a_background_capture_records_pings_and_exports_pcap(self):
        self.assertIn("listening on eth0", self.run_on("tcpdump -i eth0 -w /tmp/a.pcap icmp &"))
        self.run_on("ping -c 2 10.0.0.2")
        self.assertIn("4 packets captured", self.run_on("kill %1"))
        read = self.run_on("tcpdump -r /tmp/a.pcap")
        self.assertIn("10.0.0.1 > 10.0.0.2: ICMP echo request", read)
        data = base64.b64decode(self.run_on("base64 /tmp/a.pcap"))
        self.assertEqual(struct.unpack("<I", data[:4])[0], 0xA1B2C3D4)
        self.assertEqual(len(data), 24 + 4 * (16 + 14 + 20 + 8 + 56))


class NetappTests(Base):
    def setUp(self):
        super().setUp()
        self.lab = _Lab("plain-cluster")
        self.addCleanup(self.lab.close)

    def cli(self, line):
        from apps.vmware_sim import netapp_engine
        return netapp_engine.run_command(self.lab.sid, line)

    def test_nvme_namespace_is_mapped_to_a_subsystem(self):
        volume = self.lab.state()["volumes"][0]["name"]
        for line in (f"vserver nvme create -vserver svm-prod",
                     f"vserver nvme namespace create -vserver svm-prod -path /vol/{volume}/ns1 -size 10GB -ostype linux",
                     "vserver nvme subsystem create -vserver svm-prod -subsystem ss1 -ostype linux",
                     f"vserver nvme subsystem map add -vserver svm-prod -subsystem ss1 -path /vol/{volume}/ns1"):
            self.assertEqual(self.cli(line)["rc"], 0, line)
        self.assertIn("ss1", self.cli("vserver nvme namespace show")["stdout"])

    def test_multi_admin_verify_needs_another_approver(self):
        for name in ("appr1", "appr2"):
            self.assertEqual(self.cli(f"security login create -user-or-group-name {name} -application ssh -role admin")["rc"], 0)
        self.assertEqual(self.cli("security multi-admin-verify approval-group create -name g1 -approvers appr1,appr2")["rc"], 0)
        self.assertEqual(self.cli("security multi-admin-verify modify -approval-groups g1 -enabled true")["rc"], 0)
        self.assertEqual(self.cli('security multi-admin-verify rule create -operation "volume snapshot delete"')["rc"], 0)
        snap = self.lab.state()["snapshots"][0]
        delete = f"snapshot delete -volume {snap['volume']} -snapshot {snap['name']}"
        self.assertIn("multi-admin verification", self.cli(delete)["stderr"])
        self.assertNotEqual(self.cli("security multi-admin-verify request approve -index 1")["rc"], 0)
        self.cli("login-as -user appr1")
        self.assertEqual(self.cli("security multi-admin-verify request approve -index 1")["rc"], 0)
        self.cli("login-as -user admin")
        self.assertEqual(self.cli(delete)["rc"], 0)


class FinalizerTests(Base):
    def test_an_object_with_a_finalizer_stays_until_it_is_removed(self):
        from apps.vmware_sim import k8s_engine as ke
        ke.get_state(self.sid, "k8s-psa-restricted-rollout")

        def kubectl(line, ok=True):
            res = ke.run_command(self.sid, line)
            if ok:
                self.assertEqual(res["exit_code"], 0, f"{line}: {res['output']}")
            return res["output"]

        kubectl("kubectl create namespace hold")
        kubectl("kubectl create configmap keep -n hold --from-literal=a=1")
        kubectl("""kubectl patch configmap keep -n hold --type=merge -p '{"metadata":{"finalizers":["example.com/wait"]}}'""")
        kubectl("kubectl delete configmap keep -n hold")
        self.assertIn("keep", kubectl("kubectl get configmap -n hold"))
        kubectl("kubectl delete namespace hold")
        self.assertIn("Terminating", kubectl("kubectl get namespace hold"))
        kubectl("""kubectl patch configmap keep -n hold --type=merge -p '{"metadata":{"finalizers":null}}'""")
        self.assertIn("NotFound", kubectl("kubectl get namespace hold", ok=False))


class SocFloorTests(EnvironmentCase):
    def alerts(self):
        return [a for a in self.open("soc")["state"]["alerts"] if a["id"].startswith("AL-DC-")]

    def test_a_server_going_down_on_the_floor_opens_and_closes_a_soc_incident(self):
        self.open("datacenter")
        self.open("soc")
        self.assertEqual(self.alerts(), [])  # seeded floor faults are not carried over
        server = next(s for s in self.open("datacenter")["state"]["servers"] if s.get("power_state") == "on")
        self.floor_power(server["id"], "off")
        [alert] = self.alerts()
        self.assertEqual(alert["asset"], server["hostname"])
        self.assertTrue(any(i["alert_id"] == alert["id"] for i in self.open("soc")["state"]["incidents"]))
        self.floor_power(server["id"], "on")
        self.assertEqual(self.alerts()[0]["status"], "closed")
