"""Gaps closed together: guest reboots in the cloud consoles, one engine for Cloud Shell and the terminal, change control
on host power actions and on scripts that write live files, the company's workloads on the GPU node, and the Windows
product lab from alert to resolved incident."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.itsm import chg, company, inventory
from apps.itsm import constants as C
from apps.itsm.models import ItsmTicket
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation import platform_power
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import aws_engine, azure_engine, datacenter_engine, gcp_engine, gpu_engine, k8s_engine

from .test_interconnect import EnvironmentCase
from .test_platform_guest import GuestCase
from .test_product_company import shell_for, solution_classes
from .test_sim_store import LOCMEM, SimStoreTestCase

REFUSED = "without an approved change"


class _Refusable(EnvironmentCase):
    """A change-control refusal is a plain JSON response, which has no ``data``."""

    def act(self, console: str, action: str, payload: dict | None = None, ok: bool = True) -> dict:
        if ok:
            return super().act(console, action, payload)
        response = self.client.post(self.url(console) + "action/", {"action": action, "payload": payload or {}},
                                    format="json")
        return response.json()


@override_settings(CACHES=LOCMEM)
class CloudGuestRebootTests(GuestCase):
    CLOUDS = (
        (aws_engine, "instances", "state", "running", "events", "aws cloudtrail lookup-events"),
        (azure_engine, "vms", "power_state", "running", "activity_log", "az monitor activity-log list"),
        (gcp_engine, "instances", "status", "RUNNING", "operations", "gcloud logging read"),
    )

    def _machine(self, engine, listing, field, running):
        engine.get_state(self.sid)
        entry = engine._load(self.sid)  # noqa: SLF001
        entry["state"].setdefault("session", {}).update(logged_in=True, user="admin@fixitlab.io")
        engine._save(self.sid, entry)  # noqa: SLF001
        return next(m for m in entry["state"][listing] if m[field] == running)

    def _saved(self, engine, listing, name):
        state = engine._load(self.sid)["state"]  # noqa: SLF001
        return state, next(m for m in state[listing] if m["name"] == name)

    def test_a_reboot_in_the_guest_is_recorded_once_by_the_cloud_console(self):
        for engine, listing, field, running, log, command in self.CLOUDS:
            with self.subTest(cloud=engine.__name__):
                machine = self._machine(engine, listing, field, running)
                name, before = machine["name"], machine.get("boots", 0)
                shell = self.login(name)
                shell.run("reboot")
                boot = shell.state.boot_time
                state, after = self._saved(engine, listing, name)
                self.assertEqual(after.get("boots", 0), before + 1)
                self.assertEqual(after[field], running)
                self.assertIn(f"Guest OS reboot of {name}", str(state[log][:3]))
                self.assert_same_boot(shell, boot)  # the console's record is not a second boot
                self.assertIn(f"Guest OS reboot of {name}", str(shell.run(command)))

    def test_the_uptime_of_another_shell_on_the_machine_agrees(self):
        machine = self._machine(azure_engine, "vms", "power_state", "running")
        other = self.login(machine["name"])
        other.state.boot_time -= 3600
        self.assertTrue(platform_power.cloud_reboot(self.sid, {machine["name"].lower()}))
        other.run("true")
        self.assertIn(other.run("uptime -p"), ("up 0 minutes", "up 1 minute"))

    def test_a_cloud_that_was_never_opened_is_not_seeded(self):
        self.assertFalse(platform_power.cloud_reboot(self.sid, {"web-vm-01"}))
        self.assertIsNone(azure_engine._load(self.sid))  # noqa: SLF001


@override_settings(CACHES=LOCMEM)
class CloudShellEngineTests(_Refusable):
    def _azure(self, line: str) -> dict:
        return azure_engine.apply_action(self.sid, "cloud_shell", {"command": line})

    def _gcp(self, line: str) -> dict:
        return gcp_engine.apply_action(self.sid, "gcloud_cli", {"command": line})

    def _sign_in(self, engine):
        engine.get_state(self.sid)
        self.assertTrue(engine.apply_action(self.sid, "login", {})["ok"])
        return engine._load(self.sid)["state"]  # noqa: SLF001

    def _known(self, run, lines):
        """Every line is one the engine understands: it runs, or it names what is wrong with the objects."""
        unknown = {}
        for line in lines:
            res = run(line)
            said = f"{res.get('stdout', '')}{res.get('stderr', '')}{res.get('error', '')}"
            if any(x in said for x in ("is not in the", "Invalid choice", "not a recognized", "is misspelled")):
                unknown[line] = said[:200]
        self.assertEqual(unknown, {})

    def test_azure_lines_the_panel_listed_are_engine_commands(self):
        state = self._sign_in(azure_engine)
        vm, group = state["vms"][0]["name"], state["vms"][0]["resource_group"]
        self._known(self._azure, [
            f"az vm stop --name {vm} -g {group}", f"az vm start --name {vm} -g {group}",
            f"az vm restart --name {vm} -g {group}", f"az vm resize --name {vm} -g {group} --size Standard_B2s",
            "az group create --name rg-shell --location eastus",
            f"az storage account create --name stshellcheck01 -g {group}",
            "az role assignment create --assignee dev@fixitlab.onmicrosoft.com --role Reader",
        ])

    def test_gcp_lines_the_panel_listed_are_engine_commands(self):
        state = self._sign_in(gcp_engine)
        vm = state["instances"][0]["name"]
        self._known(self._gcp, [
            f"gcloud compute instances stop {vm}", f"gcloud compute instances start {vm}",
            f"gcloud compute instances reset {vm}",
            f"gcloud compute instances set-machine-type {vm} --machine-type=e2-standard-2",
            "gcloud compute disks create shell-data --size=200GB",
            f"gcloud compute instances attach-disk {vm} --disk=shell-data --device-name=data1 --mode=rw",
            f"gcloud compute instances set-scheduling {vm} --provisioning-model=STANDARD --restart-on-failure --maintenance-policy=MIGRATE",
            f"gcloud compute instances set-service-account {vm} --service-account=app@fixitlab.iam.gserviceaccount.com --scopes=cloud-platform",
            f'gcloud compute ssh {vm} --command="lsblk"',
            "gcloud compute disks snapshot shell-data --snapshot-names=shell-snap",
            "gcloud compute disks resize shell-data --size=300GB",
            "gcloud compute firewall-rules create shell-ssh --allow=tcp:22 --source-ranges=10.0.0.0/8 --target-tags=web --priority=900",
            "gcloud compute firewall-rules update shell-ssh --priority=800",
            "gcloud compute firewall-rules delete shell-ssh",
            "gcloud compute routes delete no-such-route",
            "gcloud compute routers create shell-router --region=us-central1 --network=default",
            "gcloud compute routers nats create shell-nat --router=shell-router --nat-all-subnet-ip-ranges",
            "gcloud storage buckets create gs://fixitlab-shell-check",
            "gcloud storage buckets update gs://fixitlab-shell-check --uniform-bucket-level-access --public-access-prevention",
            "gcloud storage buckets add-iam-policy-binding gs://fixitlab-shell-check --member=user:dev@fixitlab.io --role=roles/storage.objectViewer",
            "gcloud storage buckets remove-iam-policy-binding gs://fixitlab-shell-check --member=user:dev@fixitlab.io --role=roles/storage.objectViewer",
            "gcloud projects add-iam-policy-binding --member=user:dev@fixitlab.io --role=roles/viewer",
            "gcloud projects remove-iam-policy-binding --member=user:dev@fixitlab.io --role=roles/viewer",
        ])

    def test_cloud_shell_answers_what_the_terminal_answers(self):
        self._sign_in(azure_engine)
        self._sign_in(gcp_engine)
        shell = self.shell()
        for run, line in ((self._azure, "az account show -o table"), (self._azure, "az resource list -o table"),
                          (self._azure, "az --version"), (self._gcp, "gcloud config list"),
                          (self._gcp, "gcloud compute machine-types list")):
            with self.subTest(line=line):
                res = run(line)
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["stdout"].strip(), str(shell.run(line)).strip())

    @override_settings(ITSM_CHANGE_CONTROL=True)
    def test_cloud_shell_is_under_change_control(self):
        state = self._sign_in(azure_engine)
        vm, group = state["vms"][0]["name"], state["vms"][0]["resource_group"]
        res = self.act("azure", "cloud_shell", {"command": f"az vm delete --name {vm} -g {group} --yes"}, ok=False)
        self.assertIn(REFUSED, str(res))
        self.assertIn(vm, [v["name"] for v in azure_engine._load(self.sid)["state"]["vms"]])  # noqa: SLF001


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class HostPowerChangeTests(_Refusable, GuestCase):
    def _approve(self, classes: str):
        said = chg.terminal_door(LabSession.objects.get(pk=self.sid), f"chg raise --wait actions={classes}", "", None)
        self.assertIn("implementing", said)

    def _host(self) -> dict:
        return next(h for h in self.open("")["inventory"]["hosts"] if h["name"].startswith("esxi-01"))

    def _server(self) -> dict:
        return next(s for s in self.open("datacenter")["state"]["servers"] if s["hostname"] == "esxi-01")

    def _ready(self):
        self.open("")
        self.open("datacenter")
        self.act("", "enter_maintenance", {"host_id": self._host()["id"]})

    def test_vcenter_reboot_needs_the_change(self):
        self._ready()
        booted = self._server().get("booted_at")
        refused = self.act("", "reboot_host", {"host_id": self._host()["id"]}, ok=False)
        self.assertIn(REFUSED, str(refused))
        self.assertEqual(self._server().get("booted_at"), booted)
        self._approve("reboot")
        self.act("", "reboot_host", {"host_id": self._host()["id"]})
        self.assertNotEqual(self._server().get("booted_at"), booted)

    def test_vcenter_shut_down_needs_the_change(self):
        self._ready()
        refused = self.act("", "shutdown_host", {"host_id": self._host()["id"]}, ok=False)
        self.assertIn(REFUSED, str(refused))
        self.assertEqual(self._server()["power_state"], "on")
        self._approve("poweroff")
        self.act("", "shutdown_host", {"host_id": self._host()["id"]})
        self.assertEqual(self._server()["power_state"], "off")

    def test_the_floor_server_console_needs_the_change(self):
        self._ready()
        payload = {"asset_id": self._server()["id"], "command": "reboot"}
        booted = self._server().get("booted_at")
        self.assertIn(REFUSED, str(self.act("datacenter", "hw_shell", payload, ok=False)))
        self.assertEqual(self._server().get("booted_at"), booted)
        self._approve("reboot")
        self.act("datacenter", "hw_shell", payload)
        self.assertNotEqual(self._server().get("booted_at"), booted)

    def test_esxcli_in_a_terminal_needs_the_change(self):
        self._ready()
        session = LabSession.objects.get(pk=self.sid)
        for command, classes, field in (("esxcli system shutdown reboot --reason patching", "reboot", "booted_at"),
                                        ("esxcli system shutdown poweroff --reason move", "poweroff", "power_state")):
            with self.subTest(classes=classes):
                shell = self.login("api-prod-01")
                shell.run("ssh root@esxi-01")
                before = self._server().get(field)
                self.assertIn(REFUSED, chg.terminal_door(session, command, "", shell))
                self.assertEqual(self._server().get(field), before)
                self._approve(classes)
                self.assertIsNone(chg.terminal_door(session, command, "", shell))
                shell.run(command)
                self.assertNotEqual(self._server().get(field), before)


class _LabCase(SimStoreTestCase):
    SLUG = TECH = ""

    def _start(self):
        tech, _ = Technology.objects.get_or_create(slug=self.TECH, defaults={"name": self.TECH})
        scenario = Scenario.objects.create(slug=self.SLUG, title=self.SLUG, technology=tech, is_active=True, description="x")
        return LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING", provider="simulation")


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class ScriptedLiveFileTests(_LabCase):
    SLUG, TECH = "sec-vault-policy-least-privilege", "security"

    def test_a_script_does_not_change_a_live_file_without_the_change(self):
        session = self._start()
        shell = shell_for(self.SLUG, str(session.id))
        shell.run("cd /root/work")
        before = shell.state.vfs["/root/work/billing.hcl"]["content"]
        for line in ("printf 'echo x > billing.hcl\\n' > /tmp/f.sh; bash /tmp/f.sh",
                     "f=billing.hcl; echo x > $f", "printf x > /tmp/x; cp /tmp/x billing.hcl",
                     "python3 -c \"open('billing.hcl', 'w').write('x')\"", "rm billing.hcl"):
            with self.subTest(line=line):
                said = str(shell.run(line))
                self.assertEqual(shell.state.vfs["/root/work/billing.hcl"]["content"], before, said)
        self.assertIn(REFUSED, str(shell.run("bash /tmp/f.sh")))
        self.assertEqual(shell.run("cat /tmp/x"), "x")  # only the live file is put back
        chg.terminal_door(session, "chg raise --wait actions=access", "", shell)
        shell.run("bash /tmp/f.sh")
        self.assertEqual(shell.state.vfs["/root/work/billing.hcl"]["content"], "x\n")


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class ScriptedDataLoadTests(_LabCase):
    SLUG, TECH = "psft-component-interface-load", "peoplesoft"

    def test_a_script_that_runs_the_load_needs_the_change(self):
        session = self._start()
        shell = shell_for(self.SLUG, str(session.id))
        shell.run("cd /root/work")
        shell.run("printf 'ci-run ci_load.yaml\\n' > /tmp/load.sh")
        self.assertIn(REFUSED, str(shell.run("bash /tmp/load.sh")))
        chg.terminal_door(session, "chg raise --wait actions=database", "", shell)
        self.assertNotIn(REFUSED, str(shell.run("bash /tmp/load.sh")))


@override_settings(CACHES=LOCMEM, ITSM_CHANGE_CONTROL=True)
class WindowsProductIncidentTests(_LabCase, _Refusable):
    SLUG, TECH = "win-failover-cluster-witness", "windows"

    def setUp(self):
        SimStoreTestCase.setUp(self)
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.session = self._start()
        self.sid = str(self.session.id)

    def test_the_fault_is_alerted_held_by_change_control_and_resolved_after_the_fix(self):
        from apps.vmware_sim.windows_product import WLABS

        subject = inventory.lab_subject(self.SLUG)
        ticket = ItsmTicket.objects.get(session=self.session, parent__isnull=True)
        self.assertEqual(ticket.action_params["ci"], subject["id"])
        self.assertEqual([(a["ci"], a["incident"]) for a in company.snapshot(self.user)["alerts"] if a["kind"] == "cause"],
                         [(subject["id"], ticket.number)])
        self.open("windows")
        fix = WLABS[self.SLUG]["fix"]
        refused = [r for r in (self.act("windows", "powershell", {"command": c}, ok=False) for c in fix)
                   if REFUSED in str(r)]
        self.assertTrue(refused, "no step of the fix was held")
        self.assertTrue([a for a in company.snapshot(self.user)["alerts"] if a["ci"] == subject["id"]])

        actions = ",".join(sorted(solution_classes(self.SLUG)))
        self.assertIn("implementing", chg.terminal_door(self.session, f"chg raise --wait actions={actions}", "", None))
        for command in fix:
            self.act("windows", "powershell", {"command": command})
        self.assertEqual([a for a in company.snapshot(self.user)["alerts"] if a["ci"] == subject["id"]], [])
        ticket.refresh_from_db()
        self.assertNotEqual(ticket.state, C.STATE_RESOLVED)  # it waits for the change to be closed
        number = ItsmTicket.objects.get(session=self.session, ticket_type=C.TYPE_CHANGE).number
        chg.terminal_door(self.session, f"chg close {number} 'the witness is online'", "", None)
        self.act("windows", "powershell", {"command": fix[-1]}, ok=False)
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, C.STATE_RESOLVED)


@override_settings(CACHES=LOCMEM)
class CompanyGpuWorkloadTests(SimpleTestCase):
    HOST, SLUG = "gpu-node-07", "gn-xid79-drain-cycle"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        gpu_engine.get_state(self.sid, self.SLUG)

    def node(self, line: str) -> str:
        res = gpu_engine.apply_action(self.sid, "cli", {"line": line})
        self.assertTrue(res["ok"], res)
        return res["output"]

    def console(self, line: str) -> str:
        return k8s_engine.run_command(self.sid, line, self.SLUG)["output"]

    def state(self) -> dict:
        return gpu_engine._load(self.sid)["state"]  # noqa: SLF001

    def rows(self, listing: str) -> list[list[str]]:
        return [line.split() for line in listing.splitlines() if "support-assistant-batch" in line]

    def test_both_sides_list_them_and_the_lab_record_does_not_hold_them(self):
        for listing in (self.node("kubectl get pods -A"), self.console("kubectl get pods -A")):
            self.assertIn("support-assistant-batch", listing)
            self.assertIn("doc-embedding-worker", listing)
        self.assertFalse([p for p in self.state()["k8s"]["pods"] if p["ns"] == "company-ai"])

    def test_a_fault_on_their_card_crashes_them(self):
        servers = datacenter_engine.get_state(self.sid)["state"]["servers"]
        asset = next(s["id"] for s in servers if s["hostname"] == self.HOST)
        self.assertTrue(datacenter_engine.apply_action(self.sid, "bmc_power", {"asset_id": asset, "mode": "cycle"})["ok"])
        self.node("kubectl uncordon gpu-node-07")
        self.node("kubectl get pods -A")
        card = self.state()["company_ai"]["support-assistant-batch"]["card"]
        self.assertIsNotNone(card)
        res = datacenter_engine.apply_action(self.sid, "raise_hw_fault", {"asset_id": asset, "kind": "gpu_missing", "gpu": card})
        self.assertTrue(res["ok"], res)
        for listing in (self.node("kubectl get pods -n company-ai"), self.console("kubectl get pods -n company-ai")):
            self.assertIn("CrashLoopBackOff", " ".join(self.rows(listing)[0]), listing)

    def test_a_drain_evicts_them_and_uncordon_brings_them_back(self):
        self.node("kubectl uncordon gpu-node-07")
        first = self.rows(self.node("kubectl get pods -n company-ai"))[0][0]
        self.assertIn(first, self.node("kubectl drain gpu-node-07 --ignore-daemonsets --force"))
        self.assertIn("Pending", " ".join(self.rows(self.node("kubectl get pods -n company-ai"))[0]))
        self.node("kubectl uncordon gpu-node-07")
        self.assertIn("Running", " ".join(self.rows(self.node("kubectl get pods -n company-ai"))[0]))
