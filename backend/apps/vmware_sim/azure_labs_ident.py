"""Azure data-plane and identity labs: storage firewall, SAS and data-plane RBAC, Key Vault permission model, least privilege."""

from __future__ import annotations

from . import azure_labs as al
from . import azure_ops as ops


def _world(st: dict, vm_name: str = "vm-app01", identity: str = "mi-app01") -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, vm_name, "10.10.2.4", vnet="vnet-prod", subnet="snet-app", identity=identity)


# ── az-storage-firewall ───────────────────────────────────────────────────────────────────────────────────────────
ACCT = "stfixitlabdata"


def _setup_firewall(st: dict) -> None:
    _world(st)
    al.add_storage(st, ACCT, default_action="Deny", containers=["reports"])
    al.assign(st, "mi-app01", "Storage Blob Data Reader", ops.rid(al.RG, "Microsoft.Storage", "storageAccounts", ACCT))


def _probe_ok(st: dict) -> tuple[bool, str]:
    r = ops.storage_access(st, ACCT, source={"vm": "vm-app01"}, auth={"kind": "entra", "principal": "mi-app01"}, op="read")
    return al.ok(r["ok"], (r.get("detail") or r["message"]))


def _firewall_still_closed(st: dict) -> tuple[bool, str]:
    sa = ops.sa_of(st, ACCT)
    if sa["network_default_action"] != "Deny":
        return False, "The firewall default action was set to Allow: the account must stay closed to the Internet"
    ok, _ = ops.storage_network_allows(st, sa, {"ip": "198.51.100.7"})
    return al.ok(not ok, "A random Internet client can now reach the account (an IP rule is too broad)")


al.LABS.register(
    "az-storage-firewall",
    title="App Gets 403 From Storage: Firewall and Service Endpoint",
    ticket="vm-app01 (managed identity mi-app01, already a Storage Blob Data Reader) gets 403 AuthorizationFailure from stfixitlabdata. The account must stay closed to the Internet.",
    setup=_setup_firewall,
    tasks=[
        ("diagnose", "Test blob access from vm-app01 as mi-app01 and read the failure",
         "Storage account > Test access: source vm-app01, Microsoft Entra, read. It says the error is network, not permission.",
         lambda st: al.ok(any(e.get("source") == "vm-app01" and e.get("ok") is False for e in ops.evidence(st, "storage_probe", account=ACCT)),
                          "Run an access test from vm-app01 first and read the error")),
        ("endpoint", "Enable the Microsoft.Storage service endpoint on subnet snet-app",
         "Virtual network > Subnets > snet-app > Service endpoints (az network vnet subnet update --service-endpoints Microsoft.Storage).",
         lambda st: al.ok("Microsoft.Storage" in ops.subnet_of(st, "vnet-prod", "snet-app")["service_endpoints"], "snet-app has no Microsoft.Storage service endpoint")),
        ("vnet-rule", "Add snet-app to the storage account's virtual network rules",
         "Storage account > Networking > Add existing virtual network (az storage account network-rule add). The rule needs the endpoint first.",
         lambda st: al.ok({"vnet": "vnet-prod", "subnet": "snet-app"} in ops.sa_of(st, ACCT)["vnet_rules"], "snet-app is not in the account's virtual network rules")),
        ("verify", "Test access again from vm-app01 and see it succeed while the account stays closed to the Internet",
         "Run the access test again and leave the default action on Deny.",
         lambda st: al.ok(_probe_ok(st)[0] and _firewall_still_closed(st)[0]
                          and any(e.get("source") == "vm-app01" and e.get("ok") is True for e in ops.evidence(st, "storage_probe", account=ACCT)),
                          _probe_ok(st)[1] if not _probe_ok(st)[0] else (_firewall_still_closed(st)[1] or "Run the access test again from vm-app01 to confirm")))
    ],
    constraints=[_firewall_still_closed,
                 lambda st: al.ok(ops.sa_of(st, ACCT)["allow_blob_public_access"] is False, "Anonymous blob access was enabled"),
                 lambda st: al.ok(not any(r["principal"] == "mi-app01" and r["role"] in ops.PRIVILEGED_ROLES for r in st["role_assignments"]), "mi-app01 was given a privileged role"),
                 al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Only service endpoints and IP rules are modelled (no private endpoints); a request from a VM counts as coming from its subnet."],
)


# ── az-storage-sas-rbac ───────────────────────────────────────────────────────────────────────────────────────────
INV = "stfixitlabinvoices"


def _setup_sas(st: dict) -> None:
    _world(st, "vm-app01", "mi-app01")
    sa = al.add_storage(st, INV, default_action="Allow", containers=["invoices"], shared_key=False)
    sa["sas_tokens"].append({"id": "sas-old", "container": "invoices", "permissions": "racwdl", "start": ops.now_iso(-9 * 86400),
                             "expiry": ops.now_iso(-86400), "protocol": "https", "kind": "service", "token": "sv=2022-11-02&sr=c&sp=racwdl&sig=SIMULATED-expired"})
    al.assign(st, "app-invoice-reader", "Contributor", ops.rid_rg(al.RG))


def _entra_ok(st: dict) -> dict:
    return ops.storage_access(st, INV, source={"ip": ops.CLOUD_SHELL_IP}, auth={"kind": "entra", "principal": "app-invoice-reader"}, op="read")


def _data_role_ok(st: dict) -> tuple[bool, str]:
    acct_scope = ops.rid(al.RG, "Microsoft.Storage", "storageAccounts", INV)
    for ra in st["role_assignments"]:
        if (ra["principal"] == "app-invoice-reader" and ops.role_grants(ra["role"], ops.BLOB_DATA["read"], True) and ra["role"] not in ops.PRIVILEGED_ROLES
                and ops.scope_contains(ra["scope"], acct_scope) and ops.scope_contains(ops.rid_rg(al.RG), ra["scope"])):
            return True, ""
    return False, "app-invoice-reader has no blob DATA role (Contributor and Owner manage the account but do not read blobs); grant one at the account scope or the resource group, not the subscription"


def _good_sas(st: dict) -> dict | None:
    sa = ops.sa_of(st, INV)
    now = ops.now_iso()
    for t in sa.get("sas_tokens") or []:
        if (t["container"] == "invoices" and t["permissions"] and set(t["permissions"]) <= set("rl") and t["start"] <= now < t["expiry"] <= ops.now_iso(25 * 3600)
                and t["protocol"] == "https"):
            return t
    return None


def _sas_evidence(st: dict, tok: dict | None, op: str, ok: bool) -> bool:
    return bool(tok) and any(e.get("token") == tok["id"] and e.get("op") == op and e.get("ok") is ok for e in ops.evidence(st, "storage_probe", account=INV))


al.LABS.register(
    "az-storage-sas-rbac",
    title="Invoices Container: Entra 403 and an Expired Vendor SAS",
    ticket="The invoice service (app-invoice-reader, Contributor on the resource group) gets 403 AuthorizationPermissionMismatch reading blobs, and vendor Acme's SAS has expired. Shared key access is disabled by policy.",
    setup=_setup_sas,
    tasks=[
        ("diagnose", "Test blob read as app-invoice-reader with Microsoft Entra and read the error",
         "Storage account > Test access: auth Microsoft Entra, principal app-invoice-reader, read. Management roles do not grant blob data.",
         lambda st: al.ok(any(e.get("principal") == "app-invoice-reader" and e.get("ok") is False for e in ops.evidence(st, "storage_probe", account=INV)),
                          "Run the Entra access test for app-invoice-reader first")),
        ("data-role", "Give app-invoice-reader a least-privilege blob data role scoped to this storage account",
         "Storage Blob Data Reader at the account (not Owner, not subscription-wide).", _data_role_ok),
        ("sas", "Issue Acme a new read/list-only SAS for the invoices container that expires within 24 hours",
         "Shared keys are disabled, so create a user delegation SAS (az storage container generate-sas --as-user --auth-mode login). Permissions r and l only.",
         lambda st: al.ok(_good_sas(st) is not None, "No valid SAS exists: it must be https, limited to r/l, for invoices, not expired, expiring within 24 hours")),
        ("verify", "Prove it: the SAS reads but cannot write, and app-invoice-reader now reads with Entra",
         "Test access with the new SAS for read and for write (the write must fail), and as app-invoice-reader.",
         lambda st: al.ok(_data_role_ok(st)[0] and _entra_ok(st)["ok"] and _sas_evidence(st, _good_sas(st), "read", True) and _sas_evidence(st, _good_sas(st), "write", False),
                          "Test the new SAS: a read must succeed and a write must be denied, then re-test app-invoice-reader")),
    ],
    constraints=[lambda st: al.ok(ops.sa_of(st, INV)["allow_shared_key_access"] is False, "Shared key access was re-enabled: policy requires it off"),
                 lambda st: al.ok(not any(r["principal"] == "app-invoice-reader" and r["role"] in ("Owner", "User Access Administrator", "Storage Blob Data Owner") for r in st["role_assignments"]),
                                  "app-invoice-reader was given an owner-level role"),
                 lambda st: al.ok(ops.sa_of(st, INV)["allow_blob_public_access"] is False, "Anonymous blob access was enabled")],
    limitations=al.LIMITS + ["Only blob data actions, account-level RBAC and container SAS are modelled; stored access policies and SAS revocation are not."],
)


# ── az-keyvault-rbac-model ────────────────────────────────────────────────────────────────────────────────────────
VAULT = "kv-fixitlab-prod"


def _setup_kv(st: dict) -> None:
    _world(st, "vm-orders01", "mi-orders")
    kv = al.add_keyvault(st, VAULT, rbac=True, secrets=["orders-db-password", "orders-api-key"])
    kv["access_policies"] = [{"principal": "mi-orders", "secret_permissions": ["get", "list"]}]
    al.assign(st, "mi-orders", "Reader", ops.rid_rg(al.RG))


def _kv_scope() -> str:
    return ops.rid(al.RG, "Microsoft.KeyVault", "vaults", VAULT)


def _kv_role(st: dict) -> tuple[bool, str]:
    for ra in st["role_assignments"]:
        if (ra["principal"] == "mi-orders" and ra["role"] not in ops.PRIVILEGED_ROLES and ops.role_grants(ra["role"], ops.KV_OPS["getSecret"][0], True)
                and ops.scope_contains(_kv_scope(), ra["scope"])):
            return True, ""
    return False, "mi-orders has no secrets data role at the vault (or a secret in it): the vault ignores access policies in the RBAC model, and Reader is a management role"


al.LABS.register(
    "az-keyvault-rbac-model",
    title="Key Vault 403 Despite an Access Policy: RBAC Permission Model",
    ticket="The orders app (managed identity mi-orders) gets 403 Forbidden reading secrets from kv-fixitlab-prod although it has an access policy with get/list. Company policy: the vault stays on Azure RBAC and no identity gets admin-level roles.",
    setup=_setup_kv,
    tasks=[
        ("diagnose", "Test reading a secret as mi-orders and read what the 403 says about the permission model",
         "Key vault > Test access: principal mi-orders, get secret. The detail names the permission model.",
         lambda st: al.ok(any(e.get("principal") == "mi-orders" and e.get("ok") is False for e in ops.evidence(st, "kv_probe", vault=VAULT)),
                          "Test the secret read as mi-orders first")),
        ("role", "Grant mi-orders a least-privilege secrets role at the vault scope (or on one secret)",
         "Key Vault Secrets User at the vault, not Key Vault Administrator, not Contributor, not the resource group.", _kv_role),
        ("verify", "Test again: mi-orders reads the secret while another identity (mi-batch) is still denied",
         "Run the access test for mi-orders again, and for mi-batch to prove nobody else gained access.",
         lambda st: al.ok(_kv_role(st)[0] and ops.kv_access(st, VAULT, "mi-orders")["ok"] and not ops.kv_access(st, VAULT, "mi-batch")["ok"]
                          and any(e.get("principal") == "mi-orders" and e.get("ok") is True for e in ops.evidence(st, "kv_probe", vault=VAULT)),
                          _kv_role(st)[1] or "Re-run the access test for mi-orders (must succeed) and confirm mi-batch is still denied")),
    ],
    constraints=[lambda st: al.ok(ops.kv_of(st, VAULT)["rbac_authorization"] is True, "The vault was switched off Azure RBAC: policy requires the RBAC model"),
                 lambda st: al.ok(ops.kv_of(st, VAULT)["purge_protection"] and ops.kv_of(st, VAULT)["soft_delete"], "Soft delete or purge protection was disabled"),
                 lambda st: al.ok(not any(r["principal"] == "mi-orders" and r["role"] in ops.PRIVILEGED_ROLES for r in st["role_assignments"]), "mi-orders was given a privileged role")],
    limitations=al.LIMITS + ["Only secret get/list/set are modelled; the Key Vault firewall, keys and certificates are not."],
)


# ── az-rbac-least-privilege ───────────────────────────────────────────────────────────────────────────────────────
SB = "rg-sandbox"
RESTART = "Microsoft.Compute/virtualMachines/restart/action"
RA_WRITE = "Microsoft.Authorization/roleAssignments/write"
C1, I1 = "contractor1@fixitlab.onmicrosoft.com", "intern1@fixitlab.onmicrosoft.com"


def _setup_rbac(st: dict) -> None:
    _world(st, "vm-app01", "mi-app01")
    st["resource_groups"].append({"name": SB, "location": al.REGION, "resources": 0})
    al.assign(st, "ops@fixitlab.onmicrosoft.com", "Contributor", ops.rid_rg(al.RG))
    al.assign(st, C1, "Virtual Machine Contributor", ops.rid_rg(SB))
    al.assign(st, I1, "Owner", ops.rid_sub())


def _c1_restart(st: dict) -> tuple[bool, str]:
    vm = ops.vm_of(st, "vm-app01")
    ok, ra = ops.rbac_check(st, C1, RESTART, ops.vm_scope(st, vm))
    if not ok:
        return False, "contractor1 cannot restart vm-app01: the VM Contributor assignment is on the wrong resource group"
    if ra["role"] in ops.PRIVILEGED_ROLES:
        return False, f"contractor1 can restart it only through {ra['role']}: use Virtual Machine Contributor"
    return True, ""


def _only_admin_writes_roles(st: dict) -> tuple[bool, str]:
    for ra in st["role_assignments"]:
        if ra["principal"] != ops.ADMIN_PRINCIPAL and ops.rbac_check(st, ra["principal"], RA_WRITE, ops.rid_sub())[0]:
            return False, f"{ra['principal']} can still change role assignments through {ra['role']} at {ra['scope']}"
    return True, ""


al.LABS.register(
    "az-rbac-least-privilege",
    title="Contractor Cannot Restart the VM: Wrong Role Scope and Owner Left Behind",
    ticket="contractor1 must be able to restart vm-app01 in rg-fixitlab-prod. Their role was assigned on rg-sandbox by mistake, and an audit found intern1 holding Owner on the subscription. Apply least privilege.",
    setup=_setup_rbac,
    tasks=[
        ("diagnose", "Check access for contractor1 to restart vm-app01 and see why it is denied",
         "Access control (IAM) > Check access: contractor1, action Microsoft.Compute/virtualMachines/restart/action, scope the VM or its resource group.",
         lambda st: al.ok(any(e.get("principal") == C1 and e.get("allowed") is False for e in ops.evidence(st, "check_access")), "Run Check access for contractor1 first")),
        ("contractor", "Let contractor1 restart vm-app01 with Virtual Machine Contributor at the right scope, and remove the mistaken rg-sandbox assignment",
         "Assign VM Contributor on rg-fixitlab-prod (or the VM itself); remove the assignment on rg-sandbox.",
         lambda st: al.ok(_c1_restart(st)[0] and not any(r["principal"] == C1 and ops.scope_contains(ops.rid_rg(SB), r["scope"]) for r in st["role_assignments"]),
                          _c1_restart(st)[1] or "contractor1 still has the mistaken assignment on rg-sandbox")),
        ("intern", "Remove intern1's Owner role but keep read access to rg-fixitlab-prod",
         "Delete the subscription Owner assignment; give Reader on the production resource group.",
         lambda st: al.ok(not any(r["principal"] == I1 and r["role"] in ops.PRIVILEGED_ROLES for r in st["role_assignments"])
                          and ops.rbac_check(st, I1, "Microsoft.Compute/virtualMachines/read", ops.rid_rg(al.RG))[0],
                          "intern1 must have no Owner/Contributor-level role and must still read the production resource group")),
        ("verify", "Audit: only the admin can change role assignments, and Check access shows contractor1 allowed",
         "Run Check access for contractor1 again, and make sure nobody else can write role assignments.",
         lambda st: al.ok(_c1_restart(st)[0] and _only_admin_writes_roles(st)[0]
                          and any(e.get("principal") == C1 and e.get("allowed") is True for e in ops.evidence(st, "check_access")),
                          _only_admin_writes_roles(st)[1] or "Re-run Check access for contractor1 after the fix")),
    ],
    constraints=[lambda st: al.ok(any(r["principal"] == ops.ADMIN_PRINCIPAL and r["role"] == "Owner" and r["scope"] == ops.rid_sub() for r in st["role_assignments"]), "The administrator's Owner assignment was removed"),
                 lambda st: al.ok(any(r["principal"] == "ops@fixitlab.onmicrosoft.com" and r["role"] == "Contributor" for r in st["role_assignments"]), "The operations team's Contributor assignment was removed"),
                 lambda st: al.ok(not any(r["principal"] == C1 and r["role"] in ops.PRIVILEGED_ROLES for r in st["role_assignments"]), "contractor1 was given a privileged role"),
                 al.not_deleted("vm-app01")],
    limitations=al.LIMITS + ["Roles are evaluated by action wildcards and scope containment only: deny assignments, conditions, PIM and management groups are not modelled."],
)
