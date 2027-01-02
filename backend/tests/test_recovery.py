"""Recovery, persistence, cleanup and failure cases through the HTTP routes.

Every lab console is opened, the app is "restarted" (cache and in-process engines gone) and the console must show the
same environment, read from the database. The rest: the terminal's machine, a damaged saved state, what stopping and
expiry remove, backup and restore on a clean install, and requests that are wrong."""
import json
import re

from celery_app.tasks import cleanup_expired_labs
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Profile
from apps.labs.models import LabSession, SimDocument
from apps.labs.provisioner import get_provisioner
from apps.labs.provisioner.simulation import shell
from apps.labs.provisioner.simulation.sim_persistence import persist_session_snapshot
from apps.progress.models import UserScenarioProgress
from apps.question_bank.models import Scenario, Technology
from apps.tutorials.models import LessonStepProgress
from desktop import backup

from .journey_case import ROOT, JourneyCase, restart

# console route -> a lab that opens it
CONSOLES = {
    "": "vmware/datastore-almost-full",
    "k8s": "kubernetes/k8s-ai-serving-gpu-oom",
    "docker": "docker/dock-bind-mount-shadows-code",
    "gpu": "gpu/nv-xid-log-triage",
    "netlab": "networking/net-subnet-mask-gateway",
    "monitoring": "grafana/graf-alert-comparison-direction",
    "secops": "cybersecurity/cyr-alert-triage",
    "nmap": "nmap/nmap-discover-live-hosts",
    "otel": "opentelemetry/otel-collector-config-yaml-invalid",
    "mesh": "service-mesh/academy-service-mesh-001-learn-sidecar",
    "wireshark": "wireshark/wireshark-capture-analysis",
    "datascience": "data-science/ds-dashboard-revenue-by-region",
    "aiml": "ai-ml/agent-fix-misrouted-escalation",
    "windows": "windows/ad-user-account-locked",
    "peoplesoft": "peoplesoft/peoplesoft-lab-10",
    "awx": "ansible/ans-awx-notification-on-failure",
    "cicd": "devops/ci-flaky-vs-real-failure",
    "terraform": "terraform/aws-vpc-routing-broken",
    "baremetal": "ai-infra/ai-infra-dcops-maas-commission-gpu-node",
    "vyos": "ai-infra/ai-infra-vyos-pxe-helper-dhcp",
    "aws": "aws/aws-alb-502-target",
    "commvault": "commvault/cv-alerts-smtp-failing",
    "netapp": "netapp/na-aggr-full-keep-all-data",
    "dellemc": "dellemc/dellemc-dd-filesys-disabled",
    "datacenter": "datacenter/dc-failed-nic-reseat",
    "soc": "soc/soc-brute-force-block-ip",
    "azure": "azure/az-disk-grow-os",
    "gcp": "gcp/gcp-attach-persistent-disk",
    "openstack": "openstack/openstack-attach-cinder-volume",
}
# Live telemetry that drifts on every read, by design; not state the learner made.
TELEMETRY = {"datacenter": re.compile(r"\.(rx_pps|tx_pps|util_pct|errors|drops|latency_ns|packets_per_s)$")}
# Rebuilt into its own object on load, which drops keys it does not know; its changes are checked below.
REWRITES_ITS_ROW = {"vyos"}
_CLOCK = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d|^\d\d:\d\d:\d\d")
MARKER = "_recovery_marker"


def differences(a, b, path="") -> set:
    """Paths at which two JSON answers differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = set()
        for key in set(a) | set(b):
            out |= differences(a.get(key), b.get(key), f"{path}.{key}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return {path}
        out = set()
        for i, (x, y) in enumerate(zip(a, b)):
            out |= differences(x, y, f"{path}[{i}]")
        return out
    if a == b or (isinstance(a, str) and isinstance(b, str) and _CLOCK.search(a) and _CLOCK.search(b)):
        return set()
    return {path}


class LabRows(JourneyCase):
    def session_for(self, ref: str) -> str:
        """A running lab of a real scenario, without seeding its whole technology."""
        folder, slug = ref.split("/")
        self.assertTrue((ROOT / "scenarios" / folder / slug / "scenario.yaml").is_file(), ref)
        technology, _ = Technology.objects.get_or_create(slug=folder, defaults={"name": folder, "icon": "terminal"})
        scenario, _ = Scenario.objects.get_or_create(
            slug=slug, defaults={"title": slug, "technology": technology, "description": "x", "is_active": True})
        return str(LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING",
                                             provider="simulation").id)


class ConsoleRestartTests(LabRows):
    def test_every_console_shows_the_same_environment_after_a_restart(self):
        for name, ref in CONSOLES.items():
            with self.subTest(console=name or "vmware"):
                restart()
                sid = self.session_for(ref)
                url = self.console(name, sid)
                first = json.loads(json.dumps(self.get(url), default=str))
                second = json.loads(json.dumps(self.get(url), default=str))
                rows = list(SimDocument.objects.filter(env_id=sid))
                self.assertTrue(rows, "nothing was saved for this lab")
                marked = []
                for row in [r for r in rows if r.engine not in REWRITES_ITS_ROW]:
                    data = json.loads(row.data)
                    if isinstance(data, dict):
                        data[MARKER] = True
                        SimDocument.objects.filter(pk=row.pk).update(data=json.dumps(data))
                        marked.append(row.pk)

                restart()
                third = json.loads(json.dumps(self.get(url), default=str))
                changed = differences(second, third) - differences(first, second)
                telemetry = TELEMETRY.get(name)
                self.assertFalse({p for p in changed if MARKER not in p and not (telemetry and telemetry.search(p))},
                                 "differs after the restart")
                for row in SimDocument.objects.filter(pk__in=marked):
                    self.assertIn(MARKER, json.loads(row.data), f"{row.engine}: the saved state was replaced")
                LabSession.objects.filter(pk=sid).update(status="TERMINATED")

    def test_a_committed_router_change_survives_a_restart(self):
        sid = self.session_for(CONSOLES["vyos"])
        for line in ("configure", "set system host-name recovered-router", "commit"):
            self.act("vyos", sid, "cli", {"line": line})
        restart()
        self.assertIn("recovered-router", self.act("vyos", sid, "cli", {"line": "show configuration"})["output"])

    def test_wrong_requests_are_refused_and_never_crash(self):
        stranger = APIClient()
        stranger.force_authenticate(type(self.user).objects.create_user(
            username="someone-else", email="else@example.com", password="pass-word-123"))
        self.client.raise_request_exception = False
        bodies = ({"action": "no-such-action"}, {"action": "no-such-action", "payload": "text"},
                  {"action": ["a"], "payload": {}}, {}, {"action": "login", "payload": [1]})
        crashed, leaked = [], []
        for name, ref in CONSOLES.items():
            sid = self.session_for(ref)
            url = self.console(name, sid)
            self.client.get(url)
            for body in bodies:
                response = self.client.post(url + "action/", body, format="json")
                if response.status_code >= 500:
                    crashed.append((name or "vmware", body, response.status_code))
            if stranger.get(url).status_code not in (403, 404):
                leaked.append((name or "vmware", "read"))
            if stranger.post(url + "action/", {"action": "login"}, format="json").status_code not in (400, 403, 404):
                leaked.append((name or "vmware", "action"))
            LabSession.objects.filter(pk=sid).update(status="TERMINATED")
            after = self.client.post(url + "action/", {"action": "login"}, format="json")
            if after.status_code not in (400, 403, 404):
                crashed.append((name or "vmware", "action on a stopped lab", after.status_code))
        self.assertEqual(crashed, [])
        self.assertEqual(leaked, [])


class DamagedStateTests(LabRows):
    def test_an_unreadable_saved_state_gives_a_fresh_environment_instead_of_a_dead_lab(self):
        for name, ref in (("docker", CONSOLES["docker"]), ("k8s", CONSOLES["k8s"]), ("", CONSOLES[""])):
            with self.subTest(console=name or "vmware"):
                sid = self.session_for(ref)
                self.get(self.console(name, sid))
                self.assertTrue(SimDocument.objects.filter(env_id=sid).update(data='{"state": {'))
                restart()
                self.get(self.console(name, sid))
                for row in SimDocument.objects.filter(env_id=sid):
                    json.loads(row.data)
                LabSession.objects.filter(pk=sid).update(status="TERMINATED")

    def test_an_unreadable_workspace_starts_again(self):
        self.sh("kubectl create namespace mine")
        SimDocument.objects.filter(user=self.user, engine="k8s_workspace").update(data="")
        restart()
        self.assertIn("default", self.sh("kubectl get namespaces"))


class TerminalRecoveryTests(JourneyCase):
    TECHNOLOGIES = "linux"

    def run_on_lab(self, sid: str, command: str) -> str:
        session = LabSession.objects.get(pk=sid)
        code, out = get_provisioner("simulation").execute_command(session.container_id, command)
        self.assertEqual(code, 0, (command, out))
        return out

    def test_files_and_services_on_the_lab_machine_survive_a_restart(self):
        sid = self.start_lab("broken-nginx")
        self.run_on_lab(sid, "mkdir -p /srv/handover")
        self.run_on_lab(sid, "echo 'checked the config at line 3' > /srv/handover/notes.txt")
        persist_session_snapshot(sid)  # what the terminal does after a command
        restart()
        self.assertNotIn(sid, shell._SIM_SESSIONS)
        self.assertIn("checked the config at line 3", self.run_on_lab(sid, "cat /srv/handover/notes.txt"))


class CleanupTests(LabRows):
    def test_stopping_a_lab_removes_its_state_and_leaves_the_learners_own_cluster(self):
        self.sh("kubectl create namespace keepme")
        sid = self.session_for(CONSOLES["docker"])
        self.get(self.console("docker", sid))
        LabSession.objects.filter(pk=sid).update(container_id=f"sim-{sid[:12]}")
        self.assertTrue(SimDocument.objects.filter(env_id=sid).exists())
        self.stop_lab(sid)
        self.assertFalse(SimDocument.objects.filter(env_id=sid).exists())
        self.stop_lab(sid)  # a second click is answered, not an error
        restart()
        self.assertIn("keepme", self.sh("kubectl get namespaces"))

    def test_an_expired_lab_is_closed_and_its_state_removed(self):
        sid = self.session_for(CONSOLES["docker"])
        self.get(self.console("docker", sid))
        LabSession.objects.filter(pk=sid).update(container_id=f"sim-{sid[:12]}", expires_at=timezone.now())
        cleanup_expired_labs()
        self.assertEqual(LabSession.objects.get(pk=sid).status, "EXPIRED")
        self.assertFalse(SimDocument.objects.filter(env_id=sid).exists())
        self.post(f"/api/labs/{sid}/validate/", status=404)


class BackupJourneyTests(JourneyCase):
    TECHNOLOGIES = "cybersecurity"

    def test_progress_lessons_and_the_cluster_come_back_on_a_clean_install(self):
        self.sh("kubectl create namespace from-backup")
        self.workspace("save_manifest", name="notes/plan.txt", text="keep this\n")
        base = "/api/tutorials/lessons/linux-permissions/"
        self.post(base + "run/", {"command": "chmod 750 /opt/deploy/deploy.sh"})
        self.assertTrue(self.post(base + "check/", {"step_id": "exec"})["passed"])
        scenario = Scenario.objects.get(slug="cyr-alert-triage")
        UserScenarioProgress.objects.create(user=self.user, scenario=scenario, completed=True, best_score=80, attempts=2)
        saved = json.loads(json.dumps(backup.export_backup(self.user, "1.3.0"), default=str))

        SimDocument.objects.all().delete()
        LessonStepProgress.objects.all().delete()
        UserScenarioProgress.objects.all().delete()
        Profile.objects.filter(user=self.user).update(xp=0)
        restart()
        self.assertNotIn("from-backup", self.sh("kubectl get namespaces"))
        SimDocument.objects.all().delete()  # a clean install has not opened its cluster yet
        restart()

        counts = backup.restore_backup(self.user, saved)
        self.assertEqual(counts["environments"], 1, counts)
        self.assertIn("from-backup", self.sh("kubectl get namespaces"))
        self.assertEqual(self.workspace("read_manifest", name="notes/plan.txt")["text"], "keep this\n")
        self.assertIn("exec", self.get(base)["passed_steps"])
        self.assertEqual(UserScenarioProgress.objects.get(scenario=scenario).best_score, 80)
