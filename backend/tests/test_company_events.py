"""One failure, followed end to end: event, dependants, alerts, one incident, every view, recovery."""

from django.test import override_settings

from apps.itsm import assets, company, operations, service_mgmt
from apps.itsm.models import ItsmTicket
from apps.labs.provisioner.simulation import company_env, event_bus, hw_faults, hw_shell, sim_store
from apps.labs.provisioner.simulation.rhel_os import RHELOSState
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import monitoring_engine as monitoring

from .test_sim_store import LOCMEM, SimStoreTestCase

# These tests follow a fault from where it happens to every view; change control has its own tests (test_change_policy).
_UNGOVERNED = override_settings(ITSM_CHANGE_CONTROL=False)


def setUpModule():
    _UNGOVERNED.enable()


def tearDownModule():
    _UNGOVERNED.disable()


@override_settings(CACHES=LOCMEM)
class _Case(SimStoreTestCase):
    def items(self, user=None):
        return {i["id"]: i for i in company.snapshot(user or self.user)["items"]}

    def incidents(self, user=None):
        return list(ItsmTicket.objects.filter(user=user or self.user, ticket_type="incident", scenario__isnull=True))


class ConsoleFaultTests(_Case):
    def test_a_machine_powered_off_in_vcenter_travels_everywhere_and_recovers(self):
        sid = str(self._session(lab_hosts=[{"name": "api-prod-01", "ip": "10.20.30.42"}]).id)
        vmw.get_state(sid)
        self.assertEqual(self.incidents(), [])
        seeded = {a["ci"] for a in company.snapshot(self.user)["alerts"]}  # what the console starts with broken
        self.assertTrue(vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})["ok"])

        [ticket] = self.incidents()  # raised by the event itself, before anyone looked
        self.assertEqual((ticket.action_params["ci"], ticket.priority), ("api-prod-01", "1"))
        self.assertIn("svc-web", ticket.action_params["affected"])
        self.assertIsNotNone(ticket.sla_due_at)
        order = ticket.action_params["recovery_order"]
        self.assertLess(order.index("api-prod-01"), order.index("svc-api"))
        self.assertLess(order.index("svc-api"), order.index("svc-web"))

        view = company.snapshot(self.user)
        items = {i["id"]: i for i in view["items"]}
        self.assertEqual([items[i]["status"] for i in ("api-prod-01", "svc-api", "svc-web")],
                         ["down", "degraded", "degraded"])
        alerts = {a["ci"]: a for a in view["alerts"]}
        self.assertEqual((alerts["api-prod-01"]["kind"], alerts["svc-web"]["kind"]), ("cause", "symptom"))
        self.assertEqual(alerts["svc-web"]["incident"], ticket.number)
        target = next(t for t in monitoring.get_state(sid)["prometheus"]["targets"]
                      if t["labels"].get("host") == "api-prod-01")
        self.assertEqual(target["health"], "down")

        self.assertTrue(vmw.apply_action(sid, "power_on", {"vm_name": "api-prod-01"})["ok"])
        ticket.refresh_from_db()
        self.assertEqual({a["ci"] for a in company.snapshot(self.user)["alerts"]} - seeded - {"svc-web"}, set())
        self.assertEqual(ticket.state, "resolved", [n.body for n in ticket.notes.all()])
        self.assertEqual(len(self.incidents()), 1)

    def test_one_users_fault_is_not_another_users(self):
        other = self._user("sam")
        mine, theirs = str(self._session().id), str(self._session(other).id)
        vmw.get_state(mine)
        vmw.get_state(theirs)
        vmw.apply_action(mine, "power_off", {"vm_name": "api-prod-01"})
        self.assertEqual(self.incidents(other), [])
        self.assertEqual(self.items(other)["api-prod-01"]["status"], "up")
        self.assertEqual(company_env.outages(theirs), [])


class DrillTests(_Case):
    def test_an_array_failure_is_one_incident_and_leaves_labs_alone(self):
        sid = str(self._session().id)
        operations.drill(self.user, "netapp-01", "down")
        items = self.items()
        for ident in ("ds-01", "esxi-01", "web-prod-01", "svc-db", "svc-web"):
            self.assertEqual(items[ident]["status"], "degraded", ident)
        [ticket] = self.incidents()
        self.assertEqual((ticket.action_params["ci"], ticket.priority), ("netapp-01", "1"))
        self.assertIsNone(company_env.outage(sid, "netapp-01"))

        operations.drill(self.user, "netapp-01", "up")
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, "resolved")
        self.assertEqual({i["status"] for i in self.items().values()}, {"up"})

    def test_a_lost_cluster_node_degrades_the_cluster_and_all_of_them_take_it_down(self):
        operations.drill(self.user, "node2", "down")
        self.assertEqual(self.items()["fixitlab-prod"]["status"], "degraded")
        self.assertEqual(self.items()["node3"]["status"], "up")
        for node in ("node1", "node3"):
            operations.drill(self.user, node, "down")
        self.assertEqual(self.items()["fixitlab-prod"]["status"], "down")

    def test_a_cause_reported_late_takes_over_its_symptom(self):
        operations.drill(self.user, "api-prod-01", "down")
        operations.drill(self.user, "esxi-01", "down")
        states = {t.action_params["ci"]: t.state for t in self.incidents()}
        self.assertEqual(states["api-prod-01"], "cancelled")
        self.assertEqual(states["esxi-01"], "new")


class TerminalTests(_Case):
    def shell(self, sid, hostname):
        state = RHELOSState(hostname=hostname)
        state.session_id = sid
        return RHELShell(state=state)

    def test_a_service_stopped_in_the_terminal_takes_the_business_service_down(self):
        sid = str(self._session().id)
        shell = self.shell(sid, "web01")
        shell.run("dnf install -y nginx")  # a stock server has no web server until one is installed
        started = shell.run("systemctl start nginx")
        self.assertEqual(shell.run("systemctl is-active nginx").strip(), "active", started)
        self.assertEqual(self.incidents(), [])
        shell.run("systemctl stop nginx")
        items = self.items()
        self.assertEqual((items["svc-web"]["status"], items["web-prod-01"]["status"]), ("down", "up"))
        [ticket] = self.incidents()
        self.assertEqual(ticket.action_params["ci"], "svc-web")
        shell.run("systemctl start nginx")
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, "resolved")

    def test_powering_off_in_the_terminal_is_an_outage(self):
        sid = str(self._session().id)
        self.shell(sid, "db-prod-01").run("poweroff")
        self.assertIsNotNone(company_env.outage(sid, "db-prod-01"))
        self.assertEqual(self.items()["svc-db"]["status"], "degraded")
        self.assertEqual([t.action_params["ci"] for t in self.incidents()], ["db-prod-01"])

    def test_a_scratch_server_reports_nothing(self):
        sid = str(self._session().id)
        shell = self.shell(sid, "rhel-sim")
        shell.run("systemctl start nginx")
        shell.run("systemctl stop nginx")
        self.assertEqual(event_bus.faults(sid), [])
        self.assertEqual(self.incidents(), [])


class HardwareAndSeedTests(_Case):
    def test_a_failed_part_reported_by_a_console_save_raises_an_alert(self):
        sid = str(self._session().id)
        floor = {"servers": [{"id": "s1", "hostname": "db-bm-01", "power_state": "on", "components": {}}]}
        sim_store.save(sid, "datacenter", {"state": floor}, user=self.user)
        floor["servers"][0]["components"] = {"psu": "failed"}
        sim_store.save(sid, "datacenter", {"state": floor})
        self.assertIn(("db-bm-01", "degraded"), {(f["name"], f["status"]) for f in event_bus.faults(sid)})
        self.assertTrue([a for a in company.snapshot(self.user)["alerts"] if a["ci"] == "db-bm-01"])

    def test_a_machine_a_lab_starts_broken_opens_no_incident(self):
        sid = str(self._session().id)
        floor = {"servers": [{"id": "s1", "hostname": "db-bm-01", "power_state": "off", "components": {}}]}
        sim_store.save(sid, "datacenter", {"state": floor}, user=self.user)
        operations.reconcile(self.user)
        self.assertEqual(self.incidents(), [])


class ServiceManagementTests(_Case):
    def test_service_levels_assets_releases_and_improvements_come_from_the_records(self):
        operations.drill(self.user, "db-prod-01", "down")
        operations.drill(self.user, "db-prod-01", "up")
        operations.drill(self.user, "db-prod-01", "down")
        operations.drill(self.user, "db-prod-01", "up")
        page = service_mgmt.overview(self.user)
        db = next(s for s in page["service_levels"]["services"] if s["id"] == "svc-db")
        self.assertEqual(db["incidents"], 2)
        self.assertIn("repeat:db-prod-01", {s["key"] for s in page["suggestions"]})

        with self.assertRaisesMessage(ValueError, "still carries"):
            assets.set_lifecycle(self.user, "esxi-01", "retired", "End of support reached.")
        assets.set_lifecycle(self.user, "esxi-01", "repair", "Fan replacement booked.")
        self.assertEqual(self.items()["esxi-01"]["lifecycle"], "repair")

        release = service_mgmt.create_release(self.user, {
            "name": "Orders API 2.4", "cis": ["svc-api"], "plan": "Deploy the new image through CI/CD.",
            "backout": "Redeploy the previous image tag."})
        service_mgmt.step_release(release, {"op": "test", "notes": "Smoke tests passed in staging."}, user=self.user)
        with self.assertRaisesMessage(ValueError, "needs a change"):
            service_mgmt.step_release(release, {"op": "deploy", "notes": "Rolled out the new image."}, user=self.user)

        item = service_mgmt.create_improvement(self.user, {"title": "Add a standby database"})
        service_mgmt.step_improvement(item, {"op": "start"}, user=self.user)
        service_mgmt.step_improvement(item, {"op": "complete", "notes": "Standby built and tested."}, user=self.user)
        self.assertEqual(item.state, "resolved")

    def test_the_operations_page_is_served_and_refusals_are_explained(self):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(self.user)
        self.assertTrue(client.get("/api/itsm/company/operations/").json()["simulated"])
        page = client.post("/api/itsm/company/drills/", {"ci": "esxi-02", "status": "down"}, format="json").json()
        self.assertEqual(page["incidents"][0]["ci"], "esxi-02")
        refused = client.post("/api/itsm/company/drills/", {"ci": "nothing", "status": "down"}, format="json")
        self.assertEqual((refused.status_code, refused.json()["error"]), (400, "No such configuration item."))


class HardwareFaultBusTests(_Case):
    def test_a_hardware_fault_opens_one_incident_and_the_repair_closes_it(self):
        sid = str(self._session().id)
        ok, message, _fault = hw_faults.raise_fault(sid, "esxi-01", "psu")
        self.assertTrue(ok, message)
        self.assertEqual(self.items()["esxi-01"]["status"], "degraded")
        [ticket] = self.incidents()
        self.assertEqual(ticket.action_params["ci"], "esxi-01")
        self.assertEqual(self.items()["svc-web"]["status"], "degraded")
        hw_faults.part_replaced(sid, "esxi-01", "power")
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, "resolved")
        self.assertEqual(event_bus.faults(sid), [])


class CrossConsoleTests(_Case):
    def test_consoles_publish_resource_rows(self):
        from apps.vmware_sim import aiml_engine, awx_engine, datascience_engine, otel_engine, peoplesoft_engine
        from apps.vmware_sim import vyos_views, windows_engine, wireshark_engine

        sid = str(self._session().id)
        for module in (aiml_engine, awx_engine, datascience_engine, otel_engine, peoplesoft_engine, windows_engine,
                       wireshark_engine):
            module.get_state(sid)
        vyos_views.load_networking(sid)
        published = {r["engine"] for r in sim_store.resources(sid)}
        self.assertEqual({"aiml", "awx", "datascience", "otel", "peoplesoft", "windows", "wireshark", "vyos"}
                         - published, set())

    def test_containers_stop_with_their_host_and_return_by_restart_policy(self):
        from apps.vmware_sim import docker_engine

        sid = str(self._session().id)
        def containers():
            return docker_engine.get_state(sid)["daemon"]["containers"]

        before = {c["shortName"]: c for c in containers() if c["state"] == "running"}
        event_bus.emit(sid, "app-prod-01", "down", source="injected", kind="power")
        rows = [r for r in sim_store.resources(sid) if r["engine"] == "docker" and r["kind"] == "container"]
        self.assertEqual({r["status"] for r in rows}, {"down"})
        event_bus.emit(sid, "app-prod-01", "up", source="injected", kind="power")
        after = {c["shortName"]: c["state"] for c in containers()}
        for name, container in before.items():
            expected = "running" if container["restartPolicy"] in ("always", "unless-stopped") else "exited"
            self.assertEqual(after[name], expected, name)

    def test_scaling_in_the_cluster_console_reaches_the_console_that_deployed(self):
        from apps.vmware_sim import fabric_k8s, k8s_engine, mesh_engine

        sid = str(self._session().id)
        k8s_engine.get_state(sid)
        mesh_engine.get_state(sid)
        fabric_k8s.note_deploy(sid, "mesh")
        fabric_k8s.mirror(sid)
        entry = sim_store.load(sid, "kubernetes")
        dep = next(d for d in entry["state"]["objs"]["Deployment"].values()
                   if (d["metadata"].get("annotations") or {}).get(fabric_k8s.SOURCE_KEY) == "mesh")
        key = f"{dep['metadata']['namespace']}/{dep['metadata']['name']}"
        replicas = dep["spec"]["replicas"] + 1
        res = k8s_engine.run_command(sid, f"kubectl scale deployment/{dep['metadata']['name']} "
                                          f"-n {dep['metadata']['namespace']} --replicas={replicas}")
        self.assertEqual(res["exit_code"], 0, res)
        fabric_k8s.mirror(sid)
        world = sim_store.load(sid, "mesh")["state"]["world"]
        self.assertEqual(world["deploys"][key]["replicas"], replicas)


class HardwareEndToEndTests(_Case):
    def test_a_hardware_lab_opens_its_incident_raises_its_alert_and_clears_after_repair(self):
        from apps.vmware_sim import datacenter_engine as dc

        self.scenario.slug = "xt-hw-esxi-dimm"
        self.scenario.save(update_fields=["slug"])
        sid = str(self._session().id)
        dc.get_state(sid, self.scenario.slug)

        [ticket] = self.incidents()
        self.assertEqual(ticket.action_params["ci"], "esxi-01")
        rules = monitoring.get_state(sid)["prometheus"]["alerting_rules"]
        self.assertIn("MemoryErrors", [r["name"] for r in rules])

        hw_faults.part_replaced(sid, "esxi-01", "dimm")
        hw_faults.reset_done(sid, "esxi-01")
        rules = monitoring.get_state(sid)["prometheus"]["alerting_rules"]
        self.assertNotIn("MemoryErrors", [r["name"] for r in rules])
        self.assertEqual(self.items()["esxi-01"]["faults"], [])

    def test_the_lab_terminal_reads_the_same_fault_record(self):
        sid = str(self._session().id)
        hw_faults.raise_fault(sid, "gpu-node-01", "gpu_missing", gpu=3)
        state = RHELOSState(hostname="gpu-node-01")
        state.session_id = sid
        self.assertEqual(RHELShell(state=state).run("nvidia-smi"),
                         hw_shell.run(sid, "gpu-node-01", ["nvidia-smi"])[0])
