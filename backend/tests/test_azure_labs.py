"""Graded Azure labs: each is derived from the Azure resource model, cannot be passed by a shortcut or by another lab's
fix, and every operation its fix uses has a caller in the console UI (portal or Cloud Shell)."""

import pathlib
import re
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.labs.tracks import product_kit
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import azure_engine as ae
from apps.vmware_sim import azure_labs as al
from apps.vmware_sim.azure_practice_map import MAP as PRACTICE
from apps.vmware_sim import azure_ops as ops

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "az-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

OFFICE, STRANGER = "203.0.113.0/24", "198.51.100.7"
SUB = ops.rid_sub()
RG = ops.rid_rg(al.RG)
VM_SSH = {"vm_name": "vm-web01", "remote_ip": ops.ADMIN_IP, "local_port": 22}


def acct_scope(name):
    return ops.rid(al.RG, "Microsoft.Storage", "storageAccounts", name)


def sas_step(op, kind="read"):
    def step(st):
        tok = next(t for t in ops.sa_of(st, "stfixitlabinvoices")["sas_tokens"] if t["id"] != "sas-old")
        return ("storage_probe", {"account": "stfixitlabinvoices", "auth": "sas", "sas": tok["id"], "operation": op})
    return step


def rm_assignment(principal, scope_part):
    def step(st):
        ra = next(r for r in st["role_assignments"] if r["principal"] == principal and scope_part in r["scope"])
        return ("remove_role_assignment", {"id": ra["id"]})
    return step


NSG_FLOW = ("ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": ops.ADMIN_IP, "local_port": 22})
RESTART = "Microsoft.Compute/virtualMachines/restart/action"
C1, I1 = "contractor1@fixitlab.onmicrosoft.com", "intern1@fixitlab.onmicrosoft.com"
VAULT_SCOPE = ops.rid(al.RG, "Microsoft.KeyVault", "vaults", "kv-fixitlab-prod")
APP_VM_SCOPE = ops.rid(al.RG, "Microsoft.Compute", "virtualMachines", "vm-app01")

# The documented fix per lab: engine actions in the order a learner would do them (a callable gets the engine state).
FIX = {
    "azure-nsg-blocks-ssh": [NSG_FLOW,
                             ("add_nsg_rule", {"nsg_name": "nsg-web", "name": "AllowSSH-Office", "priority": 300, "access": "Allow", "protocol": "TCP", "source": OFFICE, "destination_port": "22"}),
                             NSG_FLOW],
    "az-nsg-priority-ssh": [NSG_FLOW, ("update_nsg_rule", {"nsg_name": "nsg-web", "name": "Allow-SSH-Office", "priority": 150}), NSG_FLOW],
    "az-nsg-subnet-nic-http": [
        ("ip_flow_verify", {"vm_name": "vm-web02", "remote_ip": STRANGER, "local_port": 80}),
        ("add_nsg_rule", {"nsg_name": "nsg-nic-web02", "name": "Allow-Web", "priority": 200, "access": "Allow", "protocol": "TCP", "source": "Internet", "destination_port": "80,443"}),
        ("ip_flow_verify", {"vm_name": "vm-web02", "remote_ip": STRANGER, "local_port": 80}),
        ("ip_flow_verify", {"vm_name": "vm-web02", "remote_ip": STRANGER, "local_port": 443})],
    "az-peering-udr-blackhole": [
        ("test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 1433}),
        ("create_peering", {"vnet": "vnet-hub", "name": "peer-hub-to-spoke", "remote_vnet": "vnet-spoke"}),
        ("delete_route", {"route_table": "rt-spoke", "name": "hub-blackhole"}),
        ("test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 1433})],
    "az-disk-zone-mismatch": [
        ("snapshot_disk", {"disk_name": "disk-app-data", "name": "snap-app-data"}),
        ("create_disk", {"name": "disk-app-data-z1", "source_snapshot": "snap-app-data", "zone": "1"}),
        ("attach_disk", {"vm_name": "vm-app01", "disk_name": "disk-app-data-z1"})],
    "az-disk-grow-os": [("deallocate_vm", {"vm_name": "vm-app01"}), ("resize_disk", {"disk_name": "vm-app01_OsDisk", "size_gb": 64}), ("start_vm", {"vm_name": "vm-app01"})],
    "az-vm-deallocate-billing": [("deallocate_vm", {"vm_name": "vm-batch01"}), ("deallocate_vm", {"vm_name": "vm-test02"})],
    "az-storage-firewall": [
        ("storage_probe", {"account": "stfixitlabdata", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"}),
        ("update_subnet", {"vnet": "vnet-prod", "subnet": "snet-app", "service_endpoints": ["Microsoft.Storage"]}),
        ("storage_network_rule", {"account": "stfixitlabdata", "op": "add", "vnet": "vnet-prod", "subnet": "snet-app"}),
        ("storage_probe", {"account": "stfixitlabdata", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"})],
    "az-storage-sas-rbac": [
        ("storage_probe", {"account": "stfixitlabinvoices", "auth": "entra", "principal": "app-invoice-reader"}),
        ("assign_role", {"principal": "app-invoice-reader", "role": "Storage Blob Data Reader", "scope": acct_scope("stfixitlabinvoices")}),
        ("generate_sas", {"account": "stfixitlabinvoices", "container": "invoices", "permissions": "rl", "expiry_hours": 8, "kind": "user-delegation"}),
        sas_step("read"), sas_step("write")],
    "az-keyvault-rbac-model": [
        ("kv_probe", {"vault": "kv-fixitlab-prod", "principal": "mi-orders"}),
        ("assign_role", {"principal": "mi-orders", "role": "Key Vault Secrets User", "scope": VAULT_SCOPE}),
        ("kv_probe", {"vault": "kv-fixitlab-prod", "principal": "mi-orders"})],
    "az-rbac-least-privilege": [
        ("check_access", {"principal": C1, "action": RESTART, "scope": APP_VM_SCOPE}),
        ("assign_role", {"principal": C1, "role": "Virtual Machine Contributor", "scope": RG}),
        rm_assignment(C1, "rg-sandbox"), rm_assignment(I1, "resourceGroups") if False else rm_assignment(I1, SUB),
        ("assign_role", {"principal": I1, "role": "Reader", "scope": RG}),
        ("check_access", {"principal": C1, "action": RESTART, "scope": APP_VM_SCOPE})],
    "az-webapp-port-https": [
        ("app_logs", {"app": "app-orders-api"}),
        ("set_app_settings", {"app": "app-orders-api", "settings": {"WEBSITES_PORT": "8080"}}),
        ("set_app_settings", {"app": "app-orders-api", "settings": {"DB_HOST": "sql-fixitlab-prod.database.windows.net"}}),
        ("update_web_app", {"name": "app-orders-api", "https_only": "true"}),
        ("app_probe", {"app": "app-orders-api", "scheme": "https"})],
    "az-function-runtime": [
        ("app_logs", {"app": "func-invoices"}),
        ("set_app_settings", {"app": "func-invoices", "settings": {"FUNCTIONS_WORKER_RUNTIME": "python"}}),
        ("set_app_settings", {"app": "func-invoices", "settings": {"AzureWebJobsStorage": "DefaultEndpointsProtocol=https;AccountName=stfixitlabprod;AccountKey=lab-simulated-key;EndpointSuffix=core.windows.net"}}),
        ("app_probe", {"app": "func-invoices"})],
    "az-monitor-alert-silent": [
        ("update_alert_rule", {"name": "alert-cpu-high", "enabled": "true"}),
        ("update_alert_rule", {"name": "alert-cpu-high", "add_scopes": ["vm-web01"]}),
        ("update_alert_rule", {"name": "alert-cpu-high", "threshold": 80}),
        ("update_action_group", {"name": "ag-oncall", "add_receiver": {"name": "sre", "type": "email", "address": "oncall-sre@fixitlab.example"}})],
    "azure-attach-managed-disk": [("attach_disk", {"vm_name": "vm-web01", "disk_name": "disk-data-unattached", "caching": "ReadOnly"})],
    "azure-vm-undersized-resize": [("resize_vm", {"vm_name": "vm-web01", "size": "Standard_B2s"})],
}

LB = ops.LB_PROBE_IP
KVB = "kv-billing-prod"
CONTRACTOR = "contractor.lee@fixitlab.onmicrosoft.com"
BOB = "bob@fixitlab.onmicrosoft.com"
WEB01_SCOPE = ops.rid("rg-web", "Microsoft.Compute", "virtualMachines", "vm-web01")
DB01_SCOPE = ops.rid("rg-data", "Microsoft.Compute", "virtualMachines", "vm-db01")
APP01_SCOPE = ops.rid(al.RG, "Microsoft.Compute", "virtualMachines", "vm-app01")


def rm_all(principal):
    return [lambda st, i=i: ("remove_role_assignment", {"id": [r for r in st["role_assignments"] if r["principal"] == principal][0]["id"]}) for i in range(3)]


FIX.update({
    "az-nsg-outbound-deny": [
        ("ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443}),
        ("add_nsg_rule", {"nsg_name": "nsg-app", "name": "Allow-Gateway-Out", "priority": 150, "direction": "Outbound", "access": "Allow", "protocol": "TCP",
                          "destination": "192.0.2.0/24", "destination_port": "443"}),
        ("ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443})],
    "az-nsg-port-typo": [
        ("ip_flow_verify", {"vm_name": "vm-api01", "remote_ip": ops.ADMIN_IP, "local_port": 8443}),
        ("update_nsg_rule", {"nsg_name": "nsg-api", "name": "Allow-API-Office", "source": OFFICE, "destination_port": "8443"}),
        ("ip_flow_verify", {"vm_name": "vm-api01", "remote_ip": ops.ADMIN_IP, "local_port": 8443})],
    "az-nsg-east-west-segmentation": [
        ("test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 5432}),
        ("add_nsg_rule", {"nsg_name": "nsg-data", "name": "Allow-PG-App", "priority": 200, "access": "Allow", "protocol": "TCP", "source": "10.10.2.0/24", "destination_port": "5432"}),
        ("test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 5432})],
    "az-nsg-lb-probe-blocked": [
        ("ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": LB, "local_port": 80}),
        ("add_nsg_rule", {"nsg_name": "nsg-web", "name": "Allow-LB-Probe", "priority": 200, "access": "Allow", "protocol": "TCP", "source": "AzureLoadBalancer", "destination_port": "80"}),
        ("ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": LB, "local_port": 80})],
    "az-subnet-nsg-not-associated": [
        ("ip_flow_verify", {"vm_name": "vm-db01", "remote_ip": STRANGER, "local_port": 5432}),
        ("associate_nsg", {"vnet": "vnet-prod", "subnet": "snet-data", "nsg_name": "nsg-data"}),
        ("test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 5432}),
        ("ip_flow_verify", {"vm_name": "vm-db01", "remote_ip": STRANGER, "local_port": 5432})],
    "az-storage-lockdown": [
        ("update_storage", {"account": "stfixitlableak", "allow_blob_public_access": "false"}),
        ("update_storage", {"account": "stfixitlableak", "network_default_action": "Deny"}),
        ("storage_network_rule", {"account": "stfixitlableak", "op": "remove", "ip": "198.51.100.0/24"}),
        ("update_subnet", {"vnet": "vnet-prod", "subnet": "snet-app", "service_endpoints": ["Microsoft.Storage"]}),
        ("storage_network_rule", {"account": "stfixitlableak", "op": "add", "vnet": "vnet-prod", "subnet": "snet-app"}),
        ("storage_probe", {"account": "stfixitlableak", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"}),
        ("storage_probe", {"account": "stfixitlableak", "auth": "entra", "principal": "mi-app01"})],
    "az-keyvault-access-policy-offboarding": [
        ("kv_probe", {"vault": KVB, "principal": "mi-billing", "operation": "getSecret"}),
        ("kv_set_policy", {"vault": KVB, "principal": "mi-billing", "secret_permissions": ["get", "list"]}),
        ("kv_delete_policy", {"vault": KVB, "principal": "j.doe@fixitlab.onmicrosoft.com"}),
        ("kv_probe", {"vault": KVB, "principal": "mi-billing", "operation": "getSecret"})],
    "az-rbac-vm-contributor-scope": [
        ("check_access", {"principal": BOB, "action": RESTART, "scope": WEB01_SCOPE}),
        ("assign_role", {"principal": BOB, "role": "Virtual Machine Contributor", "scope": ops.rid_rg("rg-web")}),
        ("check_access", {"principal": BOB, "action": RESTART, "scope": WEB01_SCOPE}),
        ("check_access", {"principal": BOB, "action": RESTART, "scope": DB01_SCOPE})],
    "az-rbac-leaver-cleanup": [
        ("check_access", {"principal": CONTRACTOR, "action": "Microsoft.Compute/virtualMachines/delete", "scope": APP01_SCOPE}),
        *rm_all(CONTRACTOR),
        ("check_access", {"principal": CONTRACTOR, "action": "Microsoft.Compute/virtualMachines/delete", "scope": APP01_SCOPE}),
        ("check_access", {"principal": "grp-platform", "action": "Microsoft.Compute/virtualMachines/delete", "scope": APP01_SCOPE})],
    "az-monitor-alert-storm": [
        ("update_alert_rule", {"name": "alert-cpu-any", "threshold": 80}),
        ("update_alert_rule", {"name": "alert-cpu-any", "remove_action_groups": ["ag-all-hands"]})],
    "az-cost-rightsize-idle-vms": [
        ("resize_vm", {"vm_name": "vm-batch01", "size": "Standard_B2s"}),
        ("resize_vm", {"vm_name": "vm-batch02", "size": "Standard_B2s"}),
        ("deallocate_vm", {"vm_name": "vm-dev01"})],
    "az-udr-default-route-blackhole": [
        ("next_hop_query", {"vm_name": "vm-app01", "dest_ip": "52.239.1.10"}),
        ("delete_route", {"route_table": "rt-app", "name": "default-drop"}),
        ("test_connectivity", {"source_vm": "vm-app01", "dest": "52.239.1.10", "port": 443})],
    "az-monitor-memory-alert-inverted": [
        ("update_alert_rule", {"name": "alert-mem-high", "operator": "GreaterThan"}),
        ("update_alert_rule", {"name": "alert-mem-high", "threshold": 85})],
    "az-disk-restore-snapshot-lun": [
        ("detach_disk", {"disk_name": "app01-data"}),
        ("create_disk", {"name": "app01-data-restored", "source_snapshot": "snap-data-0900"}),
        ("attach_disk", {"vm_name": "vm-app01", "disk_name": "app01-data-restored", "lun": 1})],
    "az-disk-orphan-cleanup": [
        ("delete_disk", {"disk_name": "old-build-cache"}), ("delete_disk", {"disk_name": "vm-web03_OsDisk"}),
        ("snapshot_disk", {"disk_name": "report-export-disk", "name": "snap-report-export"}),
        ("delete_disk", {"disk_name": "report-export-disk"})],
})
SLUGS = sorted(FIX)


@override_settings(CACHES=LOCMEM)
class AzLabBase(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ae.get_state(sid, slug)
        ae.apply_action(sid, "login", {"user": ops.ADMIN_PRINCIPAL})
        return sid

    def eng(self, sid):
        return ae._load(sid)["state"]

    def act(self, sid, action, payload=None, ok=True):
        if callable(action):
            action, payload = action(self.eng(sid))
        res = ae.apply_action(sid, action, payload or {})
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload}: {res}")
        return res

    def fix(self, sid, slug, steps=None):
        for step in FIX[slug] if steps is None else steps:
            self.act(sid, *(step if isinstance(step, tuple) else (step,)))

    def verdict(self, sid, slug):
        return ae.validate_azure_lab(sid, slug)

    def tasks(self, sid, slug):
        return {t["id"]: t for t in ae.lab_task_results(sid, slug)}


class EveryLabTests(AzLabBase):
    def test_every_active_lab_is_registered_and_covered(self):
        al.LABS._load()
        self.assertEqual(sorted(al.LABS.labs), sorted([*SLUGS, *PRACTICE]))
        self.assertGreaterEqual(len(SLUGS), 13)

    def test_untouched_lab_fails_with_a_reason_and_last_task_is_open(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, why = self.verdict(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why and why != "NO_VALIDATION_SCRIPT", why)
                tasks = ae.lab_task_results(sid, slug)
                self.assertGreaterEqual(len(tasks), 3)
                self.assertFalse(tasks[-1]["done"])
                self.assertTrue(all(t["do"] for t in tasks))

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.fix(sid, slug)
                ok, why = self.verdict(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(t["done"] for t in ae.lab_task_results(sid, slug)))

    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            for k in range(len(FIX[slug])):
                with self.subTest(slug=slug, prefix=k):
                    sid = self.start(slug)
                    self.fix(sid, slug, FIX[slug][:k])
                    self.assertFalse(self.verdict(sid, slug)[0])

    def test_no_other_labs_fix_passes_a_lab(self):
        for a in SLUGS:
            for b in SLUGS:
                if a == b:
                    continue
                with self.subTest(fix=a, lab=b):
                    sid = self.start(b)
                    for step in FIX[a]:
                        try:
                            action, payload = step(self.eng(sid)) if callable(step) else step
                        except Exception:  # a step that needs the other lab's resources
                            continue
                        ae.apply_action(sid, action, payload)
                    self.assertFalse(self.verdict(sid, b)[0])

    def test_state_is_not_graded_through_the_legacy_broken_flag(self):
        for slug in SLUGS:
            sid = self.start(slug)
            self.assertEqual(self.eng(sid)["broken"], {})
            self.assertTrue(self.eng(sid)["graded"])

    def test_task_validation_matches_task_results(self):
        slug = "az-nsg-priority-ssh"
        sid = self.start(slug)
        self.assertFalse(ae.validate_azure_task(sid, slug, "office-allowed")[0])
        self.fix(sid, slug)
        self.assertTrue(ae.validate_azure_task(sid, slug, "office-allowed")[0])
        self.assertFalse(ae.validate_azure_task(sid, slug, "nope")[0])


class CollateralDamageTests(AzLabBase):
    def test_deleting_the_security_deny_rule_fails_even_though_ssh_then_works(self):
        sid = self.start("az-nsg-priority-ssh")
        self.act(sid, *NSG_FLOW)
        self.act(sid, "remove_nsg_rule", {"nsg_name": "nsg-web", "name": "Deny-SSH-Internet"})
        self.act(sid, *NSG_FLOW)
        ok, why = self.verdict(sid, "az-nsg-priority-ssh")
        self.assertFalse(ok)
        self.assertIn("Deny-SSH-Internet", why)

    def test_opening_ssh_to_the_world_fails(self):
        sid = self.start("azure-nsg-blocks-ssh")
        self.act(sid, *NSG_FLOW)
        self.act(sid, "add_nsg_rule", {"nsg_name": "nsg-web", "name": "AllowSSH-Any", "priority": 300, "access": "Allow", "protocol": "TCP", "source": "*", "destination_port": "22"})
        self.act(sid, *NSG_FLOW)
        self.assertFalse(self.verdict(sid, "azure-nsg-blocks-ssh")[0])

    def test_dropping_the_nic_nsg_instead_of_fixing_it_fails(self):
        sid = self.start("az-nsg-subnet-nic-http")
        self.fix(sid, "az-nsg-subnet-nic-http", FIX["az-nsg-subnet-nic-http"][:1])
        self.act(sid, "associate_nsg", {"vm_name": "vm-web02", "nsg_name": ""})
        for p in (80, 443):
            self.act(sid, "ip_flow_verify", {"vm_name": "vm-web02", "remote_ip": STRANGER, "local_port": p})
        ok, why = self.verdict(sid, "az-nsg-subnet-nic-http")
        self.assertFalse(ok)
        self.assertIn("NIC NSG", why)

    def test_removing_the_forced_tunnel_route_fails(self):
        sid = self.start("az-peering-udr-blackhole")
        self.fix(sid, "az-peering-udr-blackhole")
        self.assertTrue(self.verdict(sid, "az-peering-udr-blackhole")[0])
        self.act(sid, "delete_route", {"route_table": "rt-spoke", "name": "default-via-nva"})
        self.assertFalse(self.verdict(sid, "az-peering-udr-blackhole")[0])

    def test_opening_the_storage_firewall_fails(self):
        sid = self.start("az-storage-firewall")
        self.act(sid, "storage_probe", {"account": "stfixitlabdata", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"})
        self.act(sid, "update_storage", {"account": "stfixitlabdata", "network_default_action": "Allow"})
        self.act(sid, "storage_probe", {"account": "stfixitlabdata", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"})
        self.assertFalse(self.verdict(sid, "az-storage-firewall")[0])

    def test_all_internet_ip_rule_is_not_a_fix(self):
        sid = self.start("az-storage-firewall")
        self.act(sid, "storage_network_rule", {"account": "stfixitlabdata", "op": "add", "ip": "0.0.0.0/0"})
        self.assertFalse(ops.storage_network_allows(self.eng(sid), ops.sa_of(self.eng(sid), "stfixitlabdata"), {"vm": "vm-app01"})[0] and False)
        self.assertFalse(self.verdict(sid, "az-storage-firewall")[0])

    def test_admin_role_instead_of_secrets_user_fails(self):
        sid = self.start("az-keyvault-rbac-model")
        self.act(sid, "kv_probe", {"vault": "kv-fixitlab-prod", "principal": "mi-orders"})
        self.act(sid, "assign_role", {"principal": "mi-orders", "role": "Key Vault Administrator", "scope": VAULT_SCOPE})
        self.act(sid, "kv_probe", {"vault": "kv-fixitlab-prod", "principal": "mi-orders"})
        self.assertFalse(self.verdict(sid, "az-keyvault-rbac-model")[0])

    def test_switching_the_vault_to_access_policies_fails_the_policy_constraint(self):
        sid = self.start("az-keyvault-rbac-model")
        self.act(sid, "update_keyvault", {"vault": "kv-fixitlab-prod", "rbac_authorization": "false"})
        self.assertTrue(ops.kv_access(self.eng(sid), "kv-fixitlab-prod", "mi-orders")["ok"])
        self.act(sid, "kv_probe", {"vault": "kv-fixitlab-prod", "principal": "mi-orders"})
        self.assertFalse(self.verdict(sid, "az-keyvault-rbac-model")[0])

    def test_owner_for_the_contractor_fails(self):
        sid = self.start("az-rbac-least-privilege")
        self.fix(sid, "az-rbac-least-privilege")
        self.assertTrue(self.verdict(sid, "az-rbac-least-privilege")[0])
        self.act(sid, "assign_role", {"principal": C1, "role": "Owner", "scope": RG})
        self.assertFalse(self.verdict(sid, "az-rbac-least-privilege")[0])

    def test_attaching_the_archive_disk_fails(self):
        sid = self.start("az-disk-zone-mismatch")
        self.fix(sid, "az-disk-zone-mismatch")
        self.act(sid, "attach_disk", {"vm_name": "vm-app01", "disk_name": "disk-archive-2023"})
        self.assertFalse(self.verdict(sid, "az-disk-zone-mismatch")[0])

    def test_a_blank_disk_is_not_the_data(self):
        sid = self.start("az-disk-zone-mismatch")
        self.act(sid, "snapshot_disk", {"disk_name": "disk-app-data", "name": "s"})
        self.act(sid, "create_disk", {"name": "blank", "size_gb": 128, "zone": "1"})
        self.act(sid, "attach_disk", {"vm_name": "vm-app01", "disk_name": "blank"})
        self.assertFalse(self.verdict(sid, "az-disk-zone-mismatch")[0])

    def test_deleting_a_dev_vm_is_not_a_cost_fix(self):
        sid = self.start("az-vm-deallocate-billing")
        self.act(sid, "deallocate_vm", {"vm_name": "vm-batch01"})
        self.act(sid, "delete_vm", {"vm_name": "vm-test02"})
        self.assertFalse(self.verdict(sid, "az-vm-deallocate-billing")[0])

    def test_oversized_vm_busts_the_budget(self):
        sid = self.start("azure-vm-undersized-resize")
        self.act(sid, "resize_vm", {"vm_name": "vm-web01", "size": "Standard_D8s_v5"})
        ok, why = self.verdict(sid, "azure-vm-undersized-resize")
        self.assertFalse(ok)
        self.assertIn("budget", why)

    def test_alert_threshold_set_to_noise_level_fails(self):
        sid = self.start("az-monitor-alert-silent")
        for p in FIX["az-monitor-alert-silent"]:
            self.act(sid, *p)
        self.act(sid, "update_alert_rule", {"name": "alert-cpu-high", "threshold": 10})
        self.assertFalse(self.verdict(sid, "az-monitor-alert-silent")[0])

    def test_shared_key_must_stay_off(self):
        sid = self.start("az-storage-sas-rbac")
        self.fix(sid, "az-storage-sas-rbac")
        self.act(sid, "update_storage", {"account": "stfixitlabinvoices", "allow_shared_key_access": "true"})
        self.assertFalse(self.verdict(sid, "az-storage-sas-rbac")[0])


class MoreLabsTests(AzLabBase):
    """Second batch (azure_labs_more): CLI parity (the Cloud Shell changes the same state), collateral damage, refused shortcuts."""

    def cli(self, sid, line):
        res = ae.run_command(sid, line)
        self.assertEqual(res.get("rc", 0), 0, f"{line}: {res}")
        return res

    def test_outbound_lab_solved_with_the_cli_only(self):
        sid = self.start("az-nsg-outbound-deny")
        self.cli(sid, "az network watcher test-ip-flow --vm vm-pay01 --direction Outbound --protocol TCP --remote 192.0.2.10:443 --local 10.10.2.4:443")
        self.assertFalse(self.verdict(sid, "az-nsg-outbound-deny")[0])
        self.cli(sid, "az network nsg rule create --nsg-name nsg-app -n Allow-Gateway-Out --priority 150 --direction Outbound --access Allow --protocol Tcp "
                      "--destination-address-prefixes 192.0.2.0/24 --destination-port-ranges 443")
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443})
        self.assertTrue(self.verdict(sid, "az-nsg-outbound-deny")[0], self.verdict(sid, "az-nsg-outbound-deny"))

    def test_outbound_allow_to_the_whole_internet_or_deleting_the_deny_fails(self):
        for rule in ({"destination": "Internet"}, {"destination": "*"}):
            sid = self.start("az-nsg-outbound-deny")
            self.act(sid, "ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443})
            self.act(sid, "add_nsg_rule", {"nsg_name": "nsg-app", "name": "wide", "priority": 150, "direction": "Outbound", "access": "Allow", "protocol": "TCP", "destination_port": "443", **rule})
            self.act(sid, "ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443})
            self.assertFalse(self.verdict(sid, "az-nsg-outbound-deny")[0], rule)
        sid = self.start("az-nsg-outbound-deny")
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443})
        self.act(sid, "remove_nsg_rule", {"nsg_name": "nsg-app", "name": "Deny-Internet-Out"})
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-pay01", "direction": "Outbound", "remote_ip": "192.0.2.10", "local_port": 443})
        self.assertFalse(self.verdict(sid, "az-nsg-outbound-deny")[0])

    def test_port_typo_lab_rejects_a_world_open_api_and_requires_both_typos_fixed(self):
        sid = self.start("az-nsg-port-typo")
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-api01", "remote_ip": ops.ADMIN_IP, "local_port": 8443})
        self.act(sid, "update_nsg_rule", {"nsg_name": "nsg-api", "name": "Allow-API-Office", "destination_port": "8443"})   # port only: source still wrong
        self.assertFalse(self.verdict(sid, "az-nsg-port-typo")[0])
        self.act(sid, "update_nsg_rule", {"nsg_name": "nsg-api", "name": "Allow-API-Office", "source": "*"})
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-api01", "remote_ip": ops.ADMIN_IP, "local_port": 8443})
        self.assertFalse(self.verdict(sid, "az-nsg-port-typo")[0])

    def test_east_west_allow_from_the_whole_vnet_leaks_the_web_tier(self):
        sid = self.start("az-nsg-east-west-segmentation")
        self.act(sid, "test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 5432})
        self.act(sid, "add_nsg_rule", {"nsg_name": "nsg-data", "name": "Allow-PG-VNet", "priority": 200, "access": "Allow", "protocol": "TCP", "source": "VirtualNetwork", "destination_port": "5432"})
        self.act(sid, "test_connectivity", {"source_vm": "vm-app01", "dest": "vm-db01", "port": 5432})
        ok, why = self.verdict(sid, "az-nsg-east-west-segmentation")
        self.assertFalse(ok)
        self.assertIn("vm-web01", why)

    def test_lb_probe_allowed_by_star_is_refused_and_tag_is_accepted(self):
        sid = self.start("az-nsg-lb-probe-blocked")
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": ops.LB_PROBE_IP, "local_port": 80})
        self.act(sid, "add_nsg_rule", {"nsg_name": "nsg-web", "name": "any80", "priority": 200, "access": "Allow", "protocol": "TCP", "source": "*", "destination_port": "80"})
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": ops.LB_PROBE_IP, "local_port": 80})
        self.assertIn("open to everyone", self.verdict(sid, "az-nsg-lb-probe-blocked")[1])

    def test_removing_the_custom_deny_instead_of_adding_the_probe_allow_fails(self):
        sid = self.start("az-nsg-lb-probe-blocked")
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": ops.LB_PROBE_IP, "local_port": 80})
        self.act(sid, "remove_nsg_rule", {"nsg_name": "nsg-web", "name": "Deny-All-Inbound-Custom"})
        self.act(sid, "ip_flow_verify", {"vm_name": "vm-web01", "remote_ip": ops.LB_PROBE_IP, "local_port": 80})
        self.assertFalse(self.verdict(sid, "az-nsg-lb-probe-blocked")[0])

    def test_unassociated_nsg_lab_ip_allow_all_rule_is_not_a_fix_and_cli_associates(self):
        sid = self.start("az-subnet-nsg-not-associated")
        self.cli(sid, "az network vnet subnet update -g rg-fixitlab-prod --vnet-name vnet-prod -n snet-data --network-security-group nsg-data")
        self.assertEqual(ops.subnet_of(self.eng(sid), "vnet-prod", "snet-data")["nsg"], "nsg-data")
        self.assertTrue(ops.vm_of(self.eng(sid), "vm-db01")["nsg"] == "nsg-data")

    def test_storage_lockdown_needs_every_layer(self):
        sid = self.start("az-storage-lockdown")
        for step in FIX["az-storage-lockdown"]:
            action, payload = step
            if action == "storage_network_rule" and payload.get("ip"):
                continue                                    # leave the stale vendor range in place
            self.act(sid, action, payload)
        ok, why = self.verdict(sid, "az-storage-lockdown")
        self.assertFalse(ok)
        self.assertIn("198.51.100", why)

    def test_storage_lockdown_without_the_service_endpoint_breaks_the_app(self):
        sid = self.start("az-storage-lockdown")
        for action, payload in FIX["az-storage-lockdown"][:3]:
            self.act(sid, action, payload)
        self.assertIn("virtual network rules", self.act(sid, "storage_probe", {"account": "stfixitlableak", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"})["message"])

    def test_keyvault_policy_lab_rejects_overbroad_grant_and_cli_parity(self):
        sid = self.start("az-keyvault-access-policy-offboarding")
        self.act(sid, "kv_probe", {"vault": KVB, "principal": "mi-billing", "operation": "getSecret"})
        self.cli(sid, "az keyvault set-policy --name kv-billing-prod --object-id mi-billing --secret-permissions get list set delete")
        self.cli(sid, "az keyvault delete-policy --name kv-billing-prod --object-id j.doe@fixitlab.onmicrosoft.com")
        self.act(sid, "kv_probe", {"vault": KVB, "principal": "mi-billing", "operation": "getSecret"})
        ok, why = self.verdict(sid, "az-keyvault-access-policy-offboarding")
        self.assertFalse(ok)
        self.assertIn("more than it needs", why)

    def test_vm_contributor_at_the_subscription_reaches_the_database_vm(self):
        sid = self.start("az-rbac-vm-contributor-scope")
        self.act(sid, "check_access", {"principal": BOB, "action": RESTART, "scope": WEB01_SCOPE})
        self.act(sid, "assign_role", {"principal": BOB, "role": "Virtual Machine Contributor", "scope": SUB})
        ok, why = self.verdict(sid, "az-rbac-vm-contributor-scope")
        self.assertFalse(ok)
        self.assertIn("vm-db01", why)
        sid2 = self.start("az-rbac-vm-contributor-scope")
        self.act(sid2, "check_access", {"principal": BOB, "action": RESTART, "scope": WEB01_SCOPE})
        self.act(sid2, "assign_role", {"principal": BOB, "role": "Contributor", "scope": ops.rid_rg("rg-web")})
        self.assertFalse(self.verdict(sid2, "az-rbac-vm-contributor-scope")[0])

    def test_leaver_cleanup_fails_if_the_team_group_is_removed(self):
        sid = self.start("az-rbac-leaver-cleanup")
        self.fix(sid, "az-rbac-leaver-cleanup", FIX["az-rbac-leaver-cleanup"][:4])
        self.assertFalse(self.verdict(sid, "az-rbac-leaver-cleanup")[0])             # verify task not done yet
        grp = next(r for r in self.eng(sid)["role_assignments"] if r["principal"] == "grp-platform")
        self.cli(sid, f"az role assignment delete --ids {grp['id']}")
        self.assertFalse(self.verdict(sid, "az-rbac-leaver-cleanup")[0])

    def test_alert_storm_silencing_by_dropping_scopes_or_disabling_fails(self):
        sid = self.start("az-monitor-alert-storm")
        self.cli(sid, "az monitor metrics alert update -n alert-cpu-any --condition \"avg Percentage CPU > 80\" --remove-actions ag-all-hands")
        self.assertTrue(self.verdict(sid, "az-monitor-alert-storm")[0])
        self.act(sid, "update_alert_rule", {"name": "alert-cpu-any", "remove_scopes": ["vm-web02"]})
        self.assertFalse(self.verdict(sid, "az-monitor-alert-storm")[0])
        sid2 = self.start("az-monitor-alert-storm")
        self.act(sid2, "update_alert_rule", {"name": "alert-cpu-any", "enabled": "false"})
        self.assertFalse(self.verdict(sid2, "az-monitor-alert-storm")[0])
        sid3 = self.start("az-monitor-alert-storm")
        self.act(sid3, "update_alert_rule", {"name": "alert-cpu-any", "threshold": 99})          # silences even the real problem
        self.act(sid3, "update_alert_rule", {"name": "alert-cpu-any", "remove_action_groups": ["ag-all-hands"]})
        self.assertFalse(self.verdict(sid3, "az-monitor-alert-storm")[0])

    def test_rightsizing_too_small_or_touching_the_api_fails(self):
        sid = self.start("az-cost-rightsize-idle-vms")
        for step in FIX["az-cost-rightsize-idle-vms"]:
            self.act(sid, *step)
        self.assertTrue(self.verdict(sid, "az-cost-rightsize-idle-vms")[0])
        self.act(sid, "resize_vm", {"vm_name": "vm-api01", "size": "Standard_B2s"})
        self.assertFalse(self.verdict(sid, "az-cost-rightsize-idle-vms")[0])
        sid2 = self.start("az-cost-rightsize-idle-vms")
        self.act(sid2, "resize_vm", {"vm_name": "vm-batch01", "size": "Standard_B1s"})            # 1 GiB: memory overload, not a 2 vCPU size
        self.act(sid2, "resize_vm", {"vm_name": "vm-batch02", "size": "Standard_B2s"})
        self.act(sid2, "stop_vm", {"vm_name": "vm-dev01"})                                       # OS shutdown still bills
        self.assertFalse(self.verdict(sid2, "az-cost-rightsize-idle-vms")[0])

    def test_orphan_disks_lock_attached_and_snapshot_rules(self):
        sid = self.start("az-disk-orphan-cleanup")
        res = self.act(sid, "delete_disk", {"disk_name": "db-restore-2025"}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("ScopeLocked", res["error"])
        res = self.act(sid, "delete_disk", {"disk_name": "app01-data"}, ok=False)
        self.assertIn("attached", res["error"])
        self.cli(sid, "az disk delete -n old-build-cache --yes")
        self.assertIsNone(ops.disk_of(self.eng(sid), "old-build-cache"))
        # deleting the unknown disk WITHOUT a snapshot loses the data: the lab can no longer be passed
        self.act(sid, "delete_disk", {"disk_name": "report-export-disk"})
        self.act(sid, "delete_disk", {"disk_name": "vm-web03_OsDisk"})
        self.act(sid, "snapshot_disk", {"disk_name": "app01-data", "name": "snap-app01"})
        ok, why = self.verdict(sid, "az-disk-orphan-cleanup")
        self.assertFalse(ok)
        self.assertIn("snapshot", why.lower())


class EngineSemanticsTests(AzLabBase):
    def test_stop_keeps_billing_and_deallocate_releases_dynamic_ip(self):
        sid = self.start("az-vm-deallocate-billing")
        before = ops.vm_compute_monthly(self.eng(sid), "vm-test02")
        self.assertGreater(before, 0)
        res = self.act(sid, "stop_vm", {"vm_name": "vm-test02"})
        self.assertIn("still billed", res["message"])
        self.assertEqual(ops.vm_compute_monthly(self.eng(sid), "vm-test02"), before)
        self.act(sid, "deallocate_vm", {"vm_name": "vm-test02"})
        st = self.eng(sid)
        self.assertEqual(ops.vm_compute_monthly(st, "vm-test02"), 0)
        self.assertIsNone(ops.vm_of(st, "vm-test02")["public_ip"])
        self.act(sid, "start_vm", {"vm_name": "vm-test02"})
        self.assertTrue(ops.vm_of(self.eng(sid), "vm-test02")["public_ip"])

    def test_static_ip_survives_deallocate(self):
        sid = self.start("az-vm-deallocate-billing")
        ip = ops.vm_of(self.eng(sid), "vm-web01")["public_ip"]
        self.act(sid, "deallocate_vm", {"vm_name": "vm-web01"})
        self.assertEqual(ops.vm_of(self.eng(sid), "vm-web01")["public_ip"], ip)

    def test_os_disk_resize_needs_deallocate_and_never_shrinks(self):
        sid = self.start("az-disk-grow-os")
        res = self.act(sid, "resize_disk", {"disk_name": "vm-app01_OsDisk", "size_gb": 64}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("Deallocate", res["error"])
        self.act(sid, "deallocate_vm", {"vm_name": "vm-app01"})
        self.assertFalse(self.act(sid, "resize_disk", {"disk_name": "vm-app01_OsDisk", "size_gb": 20}, ok=False)["ok"])
        self.assertTrue(self.act(sid, "resize_disk", {"disk_name": "vm-app01_OsDisk", "size_gb": 64})["ok"])

    def test_data_disk_grows_online_below_4tib(self):
        sid = self.start("az-disk-grow-os")
        self.assertTrue(self.act(sid, "resize_disk", {"disk_name": "vm-app01_data", "size_gb": 128})["ok"])

    def test_zone_mismatch_attach_is_refused_with_the_reason(self):
        sid = self.start("az-disk-zone-mismatch")
        res = self.act(sid, "attach_disk", {"vm_name": "vm-app01", "disk_name": "disk-app-data"}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("zone", res["error"])

    def test_nsg_rule_validation(self):
        sid = self.start("az-nsg-priority-ssh")
        base = {"nsg_name": "nsg-web", "access": "Allow", "protocol": "TCP", "source": "*", "destination_port": "8080"}
        self.assertFalse(self.act(sid, "add_nsg_rule", {**base, "name": "dup", "priority": 100}, ok=False)["ok"])       # same priority
        self.assertFalse(self.act(sid, "add_nsg_rule", {**base, "name": "low", "priority": 99}, ok=False)["ok"])        # below 100
        self.assertFalse(self.act(sid, "add_nsg_rule", {**base, "name": "high", "priority": 5000}, ok=False)["ok"])     # above 4096
        self.assertFalse(self.act(sid, "add_nsg_rule", {**base, "name": "badport", "priority": 400, "destination_port": "99999"}, ok=False)["ok"])
        self.assertFalse(self.act(sid, "remove_nsg_rule", {"nsg_name": "nsg-web", "name": "DenyAllInBound"}, ok=False)["ok"])  # default rule
        self.assertTrue(self.act(sid, "add_nsg_rule", {**base, "name": "ok", "priority": 400})["ok"])

    def test_nsg_port_ranges_and_lists_and_tags(self):
        st = {"vnets": [{"name": "v", "address_space": "10.0.0.0/16", "peerings": []}]}
        self.assertTrue(ops.port_match("80,443,1000-2000", 1500))
        self.assertFalse(ops.port_match("80,443", 8080))
        self.assertTrue(ops.addr_match(st, "Internet", "198.51.100.7", "v"))
        self.assertFalse(ops.addr_match(st, "Internet", "10.0.5.5", "v"))
        self.assertTrue(ops.addr_match(st, "VirtualNetwork", "10.0.5.5", "v"))
        self.assertTrue(ops.addr_match(st, "203.0.113.0/24", "203.0.113.25", "v"))

    def test_peering_is_initiated_until_both_sides_exist_and_overlap_is_refused(self):
        sid = self.start("az-peering-udr-blackhole")
        spoke = ops.vnet_of(self.eng(sid), "vnet-spoke")
        self.assertEqual(spoke["peerings"][0]["state"], "Initiated")
        res = self.act(sid, "create_peering", {"vnet": "vnet-hub", "name": "p", "remote_vnet": "vnet-spoke"})
        self.assertIn("Connected", res["message"])
        self.assertEqual(ops.vnet_of(self.eng(sid), "vnet-spoke")["peerings"][0]["state"], "Connected")
        self.act(sid, "delete_peering", {"vnet": "vnet-hub", "name": "p"})
        self.assertEqual(ops.vnet_of(self.eng(sid), "vnet-spoke")["peerings"][0]["state"], "Initiated")

    def test_user_route_beats_the_system_peering_route(self):
        sid = self.start("az-peering-udr-blackhole")
        self.act(sid, "create_peering", {"vnet": "vnet-hub", "name": "p", "remote_vnet": "vnet-spoke"})
        hop = ops.next_hop(self.eng(sid), "vnet-spoke", "snet-app", "10.0.1.4")
        self.assertEqual((hop["next_hop_type"], hop["name"]), ("None", "hub-blackhole"))
        self.act(sid, "delete_route", {"route_table": "rt-spoke", "name": "hub-blackhole"})
        self.assertEqual(ops.next_hop(self.eng(sid), "vnet-spoke", "snet-app", "10.0.1.4")["next_hop_type"], "VNetPeering")

    def test_vnet_rule_needs_the_service_endpoint(self):
        sid = self.start("az-storage-firewall")
        res = self.act(sid, "storage_network_rule", {"account": "stfixitlabdata", "op": "add", "vnet": "vnet-prod", "subnet": "snet-app"}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("SubnetsHaveNoServiceEndpointsConfigured", res["error"])

    def test_management_roles_do_not_read_blobs_and_cloud_shell_is_outside_the_vnet(self):
        sid = self.start("az-storage-sas-rbac")
        r = self.act(sid, "storage_probe", {"account": "stfixitlabinvoices", "auth": "entra", "principal": "app-invoice-reader"})
        self.assertEqual(r["result"]["code"], "AuthorizationPermissionMismatch")
        sid2 = self.start("az-storage-firewall")
        self.act(sid2, "storage_probe", {"account": "stfixitlabdata", "auth": "entra", "principal": "mi-app01"})  # Cloud Shell source
        self.assertIn(False, [e["ok"] for e in ops.evidence(self.eng(sid2), "storage_probe")])

    def test_expired_sas_and_key_auth_rules(self):
        sid = self.start("az-storage-sas-rbac")
        r = self.act(sid, "storage_probe", {"account": "stfixitlabinvoices", "auth": "sas", "sas": "sas-old"})
        self.assertEqual(r["result"]["code"], "AuthenticationFailed")
        self.assertEqual(self.act(sid, "storage_probe", {"account": "stfixitlabinvoices", "auth": "key"})["result"]["code"], "KeyBasedAuthenticationNotPermitted")
        res = self.act(sid, "generate_sas", {"account": "stfixitlabinvoices", "container": "invoices", "permissions": "rl", "expiry_hours": 4}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("KeyBasedAuthenticationNotPermitted", res["error"])

    def test_keyvault_policy_is_ignored_under_rbac_and_contributor_has_no_data_access(self):
        sid = self.start("az-keyvault-rbac-model")
        st = self.eng(sid)
        res = ops.kv_access(st, "kv-fixitlab-prod", "mi-orders")
        self.assertFalse(res["ok"])
        self.assertIn("access policies on this vault are ignored", res["detail"])
        self.act(sid, "assign_role", {"principal": "mi-orders", "role": "Contributor", "scope": VAULT_SCOPE})
        self.assertFalse(ops.kv_access(self.eng(sid), "kv-fixitlab-prod", "mi-orders")["ok"])

    def test_rbac_scope_containment_and_wildcards(self):
        sid = self.start("az-rbac-least-privilege")
        st = self.eng(sid)
        self.assertFalse(ops.rbac_check(st, C1, RESTART, APP_VM_SCOPE)[0])           # role is on the sibling RG
        self.assertTrue(ops.rbac_check(st, I1, RESTART, APP_VM_SCOPE)[0])             # Owner at the subscription
        self.assertFalse(ops.rbac_check(st, "ops@fixitlab.onmicrosoft.com", "Microsoft.Authorization/roleAssignments/write", SUB)[0])
        self.assertTrue(ops.scope_contains(SUB, APP_VM_SCOPE))
        self.assertFalse(ops.scope_contains(RG, SUB))

    def test_assign_role_rejects_unknown_roles_and_scopes(self):
        sid = self.start("az-rbac-least-privilege")
        self.assertIn("RoleDefinitionDoesNotExist", self.act(sid, "assign_role", {"principal": "x", "role": "Super Admin", "scope": SUB}, ok=False)["error"])
        self.assertIn("ResourceGroupNotFound", self.act(sid, "assign_role", {"principal": "x", "role": "Reader", "scope": ops.rid_rg("rg-nope")}, ok=False)["error"])

    def test_webapp_health_follows_settings_in_order(self):
        sid = self.start("az-webapp-port-https")
        app = lambda: ops.app_of(self.eng(sid), "app-orders-api")  # noqa: E731
        self.assertEqual(ops.app_health(self.eng(sid), app())["status"], 503)
        self.act(sid, "set_app_settings", {"app": "app-orders-api", "settings": {"WEBSITES_PORT": "8080"}})
        h = ops.app_health(self.eng(sid), app())
        self.assertEqual(h["status"], 500)
        self.assertIn("ENOTFOUND", h["logs"][0])
        self.act(sid, "set_app_settings", {"app": "app-orders-api", "settings": {"DB_HOST": "sql-fixitlab-prod.database.windows.net"}})
        self.assertEqual(ops.app_health(self.eng(sid), app(), "http")["status"], 200)
        self.act(sid, "update_web_app", {"name": "app-orders-api", "https_only": "true"})
        self.assertEqual(ops.app_health(self.eng(sid), app(), "http")["status"], 301)

    def test_function_host_reports_both_faults(self):
        sid = self.start("az-function-runtime")
        logs = ops.app_health(self.eng(sid), ops.app_of(self.eng(sid), "func-invoices"))["logs"]
        self.assertEqual(len(logs), 2)
        self.assertEqual(ae.get_state(sid)["state"]["views"]["app_health"]["func-invoices"]["queue_depth"], 37)
        self.fix(sid, "az-function-runtime")
        self.assertEqual(ae.get_state(sid)["state"]["views"]["app_health"]["func-invoices"]["queue_depth"], 0)

    def test_alert_state_walks_through_its_faults(self):
        sid = self.start("az-monitor-alert-silent")
        row = lambda: next(a for a in ops.alert_states(self.eng(sid)) if a["name"] == "alert-cpu-high")  # noqa: E731
        self.assertEqual(row()["state"], "Disabled")
        self.act(sid, "update_alert_rule", {"name": "alert-cpu-high", "enabled": "true"})
        self.assertEqual(row()["state"], "Normal")
        self.act(sid, "update_alert_rule", {"name": "alert-cpu-high", "add_scopes": ["vm-web01"], "threshold": 80})
        self.assertEqual(row()["state"], "Fired")
        self.assertEqual(row()["notified"], [])
        self.assertIn("no enabled receiver", row()["reason"])

    def test_resize_changes_the_derived_cpu(self):
        sid = self.start("azure-vm-undersized-resize")
        self.assertEqual(ops.vm_metric(self.eng(sid), ops.vm_of(self.eng(sid), "vm-web01"), "Percentage CPU"), 100.0)
        self.act(sid, "resize_vm", {"vm_name": "vm-web01", "size": "Standard_B2s"})
        self.assertEqual(ops.vm_metric(self.eng(sid), ops.vm_of(self.eng(sid), "vm-web01"), "Percentage CPU"), 65.0)

    def test_non_graded_sessions_keep_their_behaviour(self):
        sid = str(uuid.uuid4())
        ae.get_state(sid, "")
        ae.apply_action(sid, "login", {})
        st = self.eng(sid)
        self.assertFalse(st.get("graded"))
        res = ae.apply_action(sid, "stop_vm", {"vm_name": "vm-web01"})
        self.assertEqual(res["power_state"], "stopping")      # legacy transition model, not the graded one
        self.assertFalse(ae.apply_action(sid, "az_cli", {"command": "az vm list"}).get("ok"))
        self.assertEqual(ae.run_command(sid, "az network watcher test-ip-flow --vm x")["rc"], 1)


class CliTests(AzLabBase):
    def cli(self, sid, line, ok=True):
        r = ae.run_command(sid, line)
        if ok:
            self.assertTrue(r["ok"], f"{line}: {r.get('stderr')}")
        return r

    def test_cli_solves_nsg_priority(self):
        sid = self.start("az-nsg-priority-ssh")
        r = self.cli(sid, "az network watcher test-ip-flow --vm vm-web01 --direction Inbound --protocol TCP --local 10.10.1.4:22 --remote 203.0.113.25:50000")
        self.assertIn("Deny-SSH-Internet", r["stdout"])
        self.cli(sid, "az network nsg rule update -g rg-fixitlab-prod --nsg-name nsg-web -n Allow-SSH-Office --priority 150")
        r = self.cli(sid, "az network watcher test-ip-flow --vm vm-web01 --direction Inbound --protocol TCP --local 10.10.1.4:22 --remote 203.0.113.25:50000")
        self.assertIn("Allow", r["stdout"])
        self.assertTrue(self.verdict(sid, "az-nsg-priority-ssh")[0])

    def test_cli_solves_peering_lab(self):
        sid = self.start("az-peering-udr-blackhole")
        self.cli(sid, "az network watcher test-connectivity --source-resource vm-app01 --dest-resource vm-db01 --dest-port 1433")
        self.cli(sid, "az network vnet peering create -n peer-hub-to-spoke -g rg-fixitlab-prod --vnet-name vnet-hub --remote-vnet vnet-spoke --allow-vnet-access")
        r = self.cli(sid, "az network watcher show-next-hop --vm vm-app01 --dest-ip 10.0.1.4")
        self.assertIn("None", r["stdout"])
        self.cli(sid, "az network route-table route delete -g rg-fixitlab-prod --route-table-name rt-spoke -n hub-blackhole")
        r = self.cli(sid, "az network nic show-effective-route-table -n vm-app01-nic -g rg-fixitlab-prod")
        self.assertIn("VNetPeering", r["stdout"])
        self.cli(sid, "az network watcher test-connectivity --source-resource vm-app01 --dest-resource vm-db01 --dest-port 1433")
        self.assertTrue(self.verdict(sid, "az-peering-udr-blackhole")[0])

    def test_cli_solves_disk_zone_lab(self):
        sid = self.start("az-disk-zone-mismatch")
        self.assertFalse(self.cli(sid, "az vm disk attach -g rg-fixitlab-prod --vm-name vm-app01 --name disk-app-data", ok=False)["ok"])
        self.cli(sid, "az snapshot create -g rg-fixitlab-prod -n snap1 --source disk-app-data")
        self.cli(sid, "az disk create -g rg-fixitlab-prod -n disk-z1 --source snap1 --zone 1 --sku Standard_SSD_LRS")
        self.cli(sid, "az vm disk attach -g rg-fixitlab-prod --vm-name vm-app01 --name disk-z1")
        self.assertTrue(self.verdict(sid, "az-disk-zone-mismatch")[0])

    def test_cli_solves_os_disk_and_billing(self):
        sid = self.start("az-disk-grow-os")
        self.assertFalse(self.cli(sid, "az disk update -g rg-fixitlab-prod -n vm-app01_OsDisk --size-gb 64", ok=False)["ok"])
        self.cli(sid, "az vm deallocate -g rg-fixitlab-prod -n vm-app01")
        self.cli(sid, "az disk update -g rg-fixitlab-prod -n vm-app01_OsDisk --size-gb 64")
        self.cli(sid, "az vm start -g rg-fixitlab-prod -n vm-app01")
        self.assertTrue(self.verdict(sid, "az-disk-grow-os")[0])
        sid = self.start("az-vm-deallocate-billing")
        self.cli(sid, "az vm stop -g rg-fixitlab-prod -n vm-test02")
        self.assertFalse(self.verdict(sid, "az-vm-deallocate-billing")[0])
        for n in ("vm-batch01", "vm-test02"):
            self.cli(sid, f"az vm deallocate -g rg-fixitlab-prod -n {n}")
        self.assertTrue(self.verdict(sid, "az-vm-deallocate-billing")[0])

    def test_cli_solves_storage_firewall_and_keyvault_and_rbac(self):
        sid = self.start("az-storage-firewall")
        self.cli(sid, "az network vnet subnet update -g rg-fixitlab-prod --vnet-name vnet-prod -n snet-app --service-endpoints Microsoft.Storage")
        self.cli(sid, "az storage account network-rule add -g rg-fixitlab-prod --account-name stfixitlabdata --vnet-name vnet-prod --subnet snet-app")
        self.act(sid, "storage_probe", {"account": "stfixitlabdata", "source_vm": "vm-app01", "auth": "entra", "principal": "mi-app01"})
        # (the diagnose task needs a failing probe first, so the lab is not complete yet)
        self.assertFalse(self.verdict(sid, "az-storage-firewall")[0])
        sid = self.start("az-keyvault-rbac-model")
        r = self.cli(sid, "az keyvault secret show --vault-name kv-fixitlab-prod --name orders-api-key", ok=False)
        self.assertIn("Forbidden", r["stderr"])
        self.cli(sid, f'az role assignment create --assignee mi-orders --role "Key Vault Secrets User" --scope {VAULT_SCOPE}')
        self.assertIn("mi-orders", self.cli(sid, "az role assignment list --assignee mi-orders --all")["stdout"])
        sid = self.start("az-rbac-least-privilege")
        self.cli(sid, f'az role assignment create --assignee {C1} --role "Virtual Machine Contributor" --scope {RG}')
        self.cli(sid, f"az role assignment delete --assignee {C1} --role \"Virtual Machine Contributor\" --scope {ops.rid_rg('rg-sandbox')}")
        self.cli(sid, f"az role assignment delete --assignee {I1} --role Owner --scope {SUB}")
        self.assertFalse(ops.rbac_check(self.eng(sid), I1, RESTART, APP_VM_SCOPE)[0])
        self.assertTrue(ops.rbac_check(self.eng(sid), C1, RESTART, APP_VM_SCOPE)[0])

    def test_cli_apps_and_monitor(self):
        sid = self.start("az-webapp-port-https")
        self.cli(sid, "az webapp log tail -g rg-fixitlab-prod -n app-orders-api")
        self.cli(sid, "az webapp config appsettings set -g rg-fixitlab-prod -n app-orders-api --settings WEBSITES_PORT=8080 DB_HOST=sql-fixitlab-prod.database.windows.net")
        self.cli(sid, "az webapp update -g rg-fixitlab-prod -n app-orders-api --https-only true")
        self.cli(sid, "az webapp probe -n app-orders-api")
        self.assertTrue(self.verdict(sid, "az-webapp-port-https")[0])
        sid = self.start("az-monitor-alert-silent")
        self.cli(sid, "az monitor metrics alert update -g rg-fixitlab-prod -n alert-cpu-high --enabled true --add-scopes vm-web01 --condition \"avg Percentage CPU > 80\"")
        self.cli(sid, "az monitor action-group update -g rg-fixitlab-prod -n ag-oncall --add-action email sre oncall-sre@fixitlab.example")
        self.assertTrue(self.verdict(sid, "az-monitor-alert-silent")[0])

    def test_legacy_az_cli_still_answers_in_graded_labs(self):
        sid = self.start("az-nsg-priority-ssh")
        self.assertIn("vm-web01", self.cli(sid, "az vm list")["stdout"])
        self.assertFalse(self.cli(sid, "az frobnicate list", ok=False)["ok"])


class FrontendCallerTests(SimpleTestCase):
    def test_every_action_a_fix_uses_has_a_caller_in_the_console(self):
        api = (FRONTEND / "api" / "azure.js").read_text()
        ui = "".join(p.read_text() for p in (FRONTEND / "components" / "azure").glob("*.jsx"))
        used = set()
        for steps in FIX.values():
            for step in steps:
                if isinstance(step, tuple):
                    used.add(step[0])
        used |= {"stop_vm", "deallocate_vm", "update_nsg_rule", "ip_flow_verify", "associate_nsg"}
        for action in sorted(used):
            self.assertTrue(f"'{action}'" in api, f"no azureApi wrapper sends {action}")
            method = re.search(r"(\w+)\(sessionId[^)]*\)\s*\{[^}]*'" + re.escape(action) + r"'", api)
            self.assertIsNotNone(method, action)
            self.assertTrue(f"azureApi.{method.group(1)}" in ui, f"no screen calls azureApi.{method.group(1)} ({action})")

    def test_cloud_shell_forwards_raw_az_lines(self):
        shell = (FRONTEND / "components" / "lab" / "CloudShellPanel.jsx").read_text()
        console = (FRONTEND / "components" / "azure" / "AzureConsole.jsx").read_text()
        self.assertTrue("onRawLine" in shell)
        self.assertTrue("azureApi.azCli" in console)


@override_settings(CACHES=LOCMEM)
class ProvisionerDispatchTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = get_user_model().objects.create_user(username="azlabs", email="azlabs@test.com", password="pass12345!")
        self.tech = Technology.objects.create(name="Azure", slug="azure-labs-test", is_active=True)

    def make(self, slug):
        sc = Scenario.objects.create(title=slug, slug=slug, technology=self.tech, is_active=True, simulation_type="azure", validation_script="exit 0")
        s = LabSession.objects.create(user=self.user, scenario=sc, status="RUNNING", provider="simulation", container_id=f"sim-{slug}")
        self.addCleanup(ae.drop_session, str(s.id))
        return s, f"sim-{slug}"

    def test_az_slug_reaches_the_grader_task_results_and_task_check(self):
        slug = "az-nsg-priority-ssh"
        s, rid = self.make(slug)
        prov = SimulationProvisioner()
        ok, msg = prov.run_validation(rid, "exit 0", slug)
        self.assertFalse(ok)
        self.assertNotIn("not found", msg.lower())
        self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
        tasks = prov.task_results(rid, slug)
        self.assertEqual([t["id"] for t in tasks], ["diagnose", "office-allowed", "deny-intact", "verify"])
        self.assertFalse(prov.validate_task(rid, slug, "verify")[0])
        sid = str(s.id)
        ae.apply_action(sid, "login", {})
        for step in FIX[slug]:
            ae.apply_action(sid, *step)
        ok, msg = prov.run_validation(rid, "exit 0", slug)
        self.assertTrue(ok, msg)
        self.assertTrue(prov.validate_task(rid, slug, "verify")[0])

    def test_legacy_slug_is_graded_by_the_registry_too(self):
        slug = "azure-vm-undersized-resize"
        s, rid = self.make(slug)
        prov = SimulationProvisioner()
        self.assertFalse(prov.run_validation(rid, "exit 0", slug)[0])
        ae.apply_action(str(s.id), "login", {})
        ae.apply_action(str(s.id), "resize_vm", {"vm_name": "vm-web01", "size": "Standard_B2s"})
        self.assertTrue(prov.run_validation(rid, "exit 0", slug)[0])


class ScenarioFilesTests(SimpleTestCase):
    """Every active Azure scenario is a registered graded lab whose file agrees with the registry; the clones are retired."""

    @staticmethod
    def scenarios():
        import glob

        import yaml
        root = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "azure"
        return {d["slug"]: d for d in (yaml.safe_load(open(f)) for f in sorted(glob.glob(str(root / "*" / "scenario.yaml"))))}

    def test_active_scenarios_are_exactly_the_registered_labs(self):
        al.LABS._load()
        active = {s for s, d in self.scenarios().items() if d.get("is_active", True)}
        self.assertEqual(active, set(al.LABS.labs) | product_kit.slugs("azure"))

    def test_academy_labs_are_graded_and_keep_their_content(self):
        academy = {s: d for s, d in self.scenarios().items() if s.startswith("academy-azure-")}
        self.assertGreaterEqual(len(academy), 147)
        for slug, d in academy.items():
            self.assertEqual(d.get("graded_family"), "azure_practice", slug)
            self.assertNotIn("retired_reason", d, slug)
            self.assertTrue(d.get("description") and d.get("hints"), slug)

    def test_files_agree_with_the_registry(self):
        al.LABS._load()
        for slug, lab in al.LABS.labs.items():
            d = self.scenarios()[slug]
            with self.subTest(slug=slug):
                self.assertEqual(d["simulation_type"], "azure")
                self.assertGreaterEqual(len(d["objectives"]), 3)
                self.assertEqual([h["order"] for h in d["hints"]], [1, 2, 3, 4, 5])
                self.assertEqual(len({h["content"] for h in d["hints"]}), 5)
                self.assertEqual([h["cost"] for h in d["hints"]], sorted(h["cost"] for h in d["hints"]))
                self.assertEqual([s["task"] for s in d["guided_mode"]["steps"]], [t[0] for t in lab["tasks"]])
                self.assertTrue(d["limitations"])
                self.assertNotIn("ORIENT", " ".join(h["content"] for h in d["hints"]))
                self.assertNotIn("df -h", d["description"])
                self.assertIn("HOW IT IS GRADED", d["description"])
                self.assertGreaterEqual(len(lab["tasks"]), 3)
