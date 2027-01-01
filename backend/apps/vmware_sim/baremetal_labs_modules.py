"""Independent bare-metal fault modules. A lab is a set of them: each owns its own machine(s), all share one rack.

``scripts/practice_infra_authoring.py`` picks a unique set per lab and records it in ``practice_composites.json``;
``register_modules`` (called from there) seeds one clean world and then plants every chosen fault in it. Each module
carries its own tasks (predicates over MAAS / BMC state), constraint, hints and reference steps.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import baremetal_physical as P
from .baremetal_labs import VAULT_ADMIN, VAULT_MAAS, all_commissioned, bystander, node, power_ok, ready, untouched
from .baremetal_labs import deployed as make_deployed

LIMITS = ["A training model of MAAS 3.x, IPMI and a server rack, not real hardware: commissioning, testing and deployment "
          "take seconds and their outcome is derived from the BMC, network and hardware state in the model."]
WAIT = ("__wait__", {})


def _ok(cond, bad: str):
    return (True, "") if cond else (False, bad)


@dataclass
class Module:
    key: str
    host: str
    title: str                     # short name used in the lab title
    symptom: str
    setup: Callable[[dict, int, str], None]
    tasks: list                    # [(id, outcome, hint, predicate factory(host))]
    fix: Callable[[int], list]     # reference steps for the machine id
    look: str                      # first hint: where to look
    approach: str
    solution: str
    learn: str
    check: Callable[[str], Callable] | None = None   # extra constraint factory(host)
    tags: tuple = field(default_factory=tuple)


MODULES: dict[str, Module] = {}


def module(**kw) -> None:
    m = Module(**kw)
    MODULES[m.key] = m


def _make(state, mid, host, **kw):
    kw.setdefault("power_pass", VAULT_MAAS)
    return P.make_machine(state, mid, host, **kw)


def commissioned_after(pre):
    def factory(host):
        def pred(state):
            ok, why = pre(host)(state)
            if not ok:
                return False, why
            return all_commissioned(host)(state)
        return pred
    return factory


def powered(ptype=None):
    return lambda host: power_ok(host, ptype)


def _commission(mid):
    return [("maas_commission", {"machine_ids": [mid]}), WAIT]


def _params(mid, ptype="ipmi", **kw):
    return ("bm_set_power_params", {"machine_id": mid, "power_type": ptype, **kw})


def _ipmi(mid, sub, user="maas", pw=VAULT_MAAS, level="OPERATOR"):
    return ("bm_ipmitool", {"machine_id": mid, "command": f"ipmitool -I lanplus -H 10.20.0.{100 + mid} -U {user} -P {pw} -L {level} {sub}"})


def _power_module(key, host, title, symptom, seed, params, look, approach, solution, learn, ptype="ipmi", fixsteps=None, check=None):
    module(key=key, host=host, title=title, symptom=symptom, setup=seed, look=look, approach=approach, solution=solution, learn=learn,
           tasks=[("power", f"MAAS can control power on {host}", approach, powered(ptype)),
                  ("commission", f"{host} is commissioned and Ready", "Commission it once Check power succeeds.", commissioned_after(powered(ptype)))],
           fix=lambda mid: [*(fixsteps(mid) if fixsteps else [_params(mid, **params(mid))]), *_commission(mid)], check=check)


_power_module("pass", "db-07", "stale BMC password",
              f"db-07 fails commissioning with 'unauthorized password'. The `maas` BMC account was rotated to `{VAULT_MAAS}`.",
              lambda s, mid, h: _make(s, mid, h)["power_params"].update(power_pass="Summer2023!"),
              lambda mid: {"power_pass": VAULT_MAAS},
              "db-07 > Configuration > Check power and read the RMCP+ status.",
              "MAAS still stores the old password: update the power configuration of db-07 with the rotated one.",
              f"db-07 power configuration: password {VAULT_MAAS}; then commission.", "Updating stored BMC credentials after a rotation")

_power_module("address", "web-11", "wrong BMC address",
              "web-11's power queries time out. Its BMC is on the management VLAN at 10.20.0.<100 + machine id>.",
              lambda s, mid, h: _make(s, mid, h, power_address="10.20.0.199") and None,
              lambda mid: {"power_address": f"10.20.0.{100 + mid}"},
              "Compare web-11's power address with the BMC address rule in the statement (the machine id is in the Machines list).",
              "The stored power address points at nobody: set it to 10.20.0.(100 + the machine id of web-11).",
              "web-11 power configuration: address 10.20.0.(100 + id); then commission.", "Telling a timeout (wrong address) from an authentication error")

_power_module("manual", "gpu-12", "power type manual",
              f"gpu-12 was enlisted by hand with power type 'manual', so MAAS cannot switch it on. Its BMC speaks IPMI 2.0, account `maas` / `{VAULT_MAAS}`.",
              lambda s, mid, h: _make(s, mid, h, power_type="manual", gpu=True, power_address="") and None,
              lambda mid: {"power_address": f"10.20.0.{100 + mid}", "power_user": "maas", "power_pass": VAULT_MAAS},
              "gpu-12 > Configuration: look at the power type.",
              "Change gpu-12 to the ipmi power type and give MAAS the BMC address 10.20.0.(100 + id), user maas and its password.",
              "gpu-12 power configuration: ipmi, address, user maas, password; then commission.", "Onboarding a manually enlisted node to IPMI power control")

_power_module("ipmi15", "legacy-04", "IPMI 1.5 BMC",
              f"legacy-04 has a 2012 BMC that only speaks IPMI 1.5; MAAS uses the LAN_2_0 driver. Credentials are correct (`maas` / `{VAULT_MAAS}`).",
              lambda s, mid, h: _make(s, mid, h, bmc_overrides={"ipmi_version": "1.5", "vendor": "Generic (2012)"}) and None,
              lambda mid: {"power_driver": "LAN"},
              "Check power on legacy-04; then ipmitool -I lan ... mc info shows the IPMI version.",
              "Keep the ipmi power type but switch the power driver from LAN_2_0 to LAN.",
              "legacy-04 power configuration: driver LAN; then commission.", "IPMI 1.5 versus 2.0 (RMCP+) drivers")

_power_module("redfish", "edge-21", "IPMI over LAN disabled",
              f"edge-21's security baseline disabled IPMI over LAN; its Redfish API is on. Do not re-enable IPMI (policy). Account `maas` / `{VAULT_MAAS}`.",
              lambda s, mid, h: _make(s, mid, h, bmc_overrides={"protocols": ["ipmi", "redfish"], "lan_enabled": False, "vendor": "Dell iDRAC"}) and None,
              None, "Check power on edge-21 and read what the BMC refuses.",
              "Move edge-21 to the redfish power type with the same address and account.",
              "edge-21 power configuration: redfish; then commission.", "Using Redfish where IPMI is disabled by policy", ptype="redfish",
              fixsteps=lambda mid: [_params(mid, "redfish")],
              check=lambda h: lambda s: _ok(not node(s, h)["bmc"].get("lan_enabled", True), f"{h}: IPMI over LAN was re-enabled; policy forbids it"))

_power_module("privilege", "cache-02", "privilege level too high",
              "cache-02 fails with 'Insufficient privilege level'. Security gives the `maas` BMC account OPERATOR rights only; MAAS asks for ADMIN.",
              lambda s, mid, h: _make(s, mid, h, privilege_level="ADMIN") and None,
              lambda mid: {"privilege_level": "OPERATOR"},
              "Check power on cache-02: the message names the account's maximum privilege.",
              "Least privilege: lower the privilege level MAAS requests to OPERATOR instead of raising the account.",
              "cache-02 power configuration: privilege level OPERATOR; then commission.", "Requesting only the IPMI privilege the account has",
              check=lambda h: lambda s: _ok(next(u for u in node(s, h)["bmc"]["users"] if u["name"] == "maas")["priv"] <= 3, f"{h}: the maas account was promoted on the BMC"))


def _disabled_user(state, mid, host):
    m = _make(state, mid, host)
    next(u for u in m["bmc"]["users"] if u["name"] == "maas")["enabled"] = False


_power_module("userdisabled", "kafka-03", "disabled BMC account",
              f"kafka-03 rejects MAAS with 'unauthorized name': an audit disabled the `maas` BMC user (user id 3). The BMC administrator is `admin` / `{VAULT_ADMIN}`.",
              _disabled_user, None,
              "Run ipmitool user list against kafka-03's BMC as admin and look at the Callin / enabled columns.",
              "Enable user id 3 on the BMC with the admin account (ipmitool ... -L ADMINISTRATOR user enable 3).",
              "As the BMC admin account: user enable 3; then commission kafka-03.", "Managing BMC users with ipmitool",
              fixsteps=lambda mid: [_ipmi(mid, "user enable 3", "admin", VAULT_ADMIN, "ADMINISTRATOR")])


def _nic(state, mid, host):
    _make(state, mid, host)["interfaces"][0]["link"] = "down"


def _boot_eth1(host):
    def pred(state):
        nic = next((i for i in node(state, host)["interfaces"] if i.get("is_boot")), {})
        return _ok(nic.get("name") == "eth1", f"{host} still tries to PXE boot from {nic.get('name')}, which has no link")
    return pred


module(key="nic", host="app-31", title="PXE on the uncabled NIC",
       symptom="app-31 shows 'PXE-E61: Media test failure': only eth1 is cabled to the PXE switch, MAAS boots from eth0 and nobody can recable today.",
       setup=_nic, look="Open app-31 > Network and compare link state with the boot flag.",
       approach="Make eth1 (the NIC with link) the boot interface of app-31.", solution="Set app-31's boot interface to eth1, then commission.",
       learn="Reading a PXE media test failure",
       tasks=[("boot", "eth1 is app-31's boot interface", "Machine > Network: set the boot interface.", _boot_eth1),
              ("commission", "app-31 is commissioned and Ready", "Commission app-31.", commissioned_after(_boot_eth1))],
       fix=lambda mid: [("maas_set_boot_interface", {"machine_id": mid, "interface": "eth1"}), *_commission(mid)])


def _oldos(state, mid, host):
    m = _make(state, mid, host)
    m["hw"]["has_os"], m["bmc"]["boot_flag"] = True, "disk"


module(key="bootorder", host="ci-08", title="old OS boots instead of PXE",
       symptom=f"ci-08 comes back with the previous tenant's login prompt instead of commissioning. BMC account `maas` / `{VAULT_MAAS}`.",
       setup=_oldos, look="Watch ci-08's serial console while it boots.",
       approach="Set the next boot device to pxe through the BMC (ipmitool chassis bootdev pxe).",
       solution="ipmitool -L OPERATOR chassis bootdev pxe against ci-08, then commission.", learn="Forcing a network boot through the BMC",
       tasks=[("bootdev", "ci-08 will network boot next", "ipmitool chassis bootdev pxe",
               lambda h: lambda s: _ok(node(s, h)["bmc"].get("boot_flag") == "pxe", f"{h} will still boot its local disk")),
              ("commission", "ci-08 is commissioned and Ready", "Commission ci-08.",
               commissioned_after(lambda h: lambda s: _ok(node(s, h)["bmc"].get("boot_flag") == "pxe", "set the boot device first")))],
       fix=lambda mid: [_ipmi(mid, "chassis bootdev pxe"), *_commission(mid)])


def _hardware(kind: str, component: str, sensor: str, event: str):
    def seed(state, mid, host):
        m = _make(state, mid, host)
        ready(state, m)
        hw = m["hw"]
        if kind == "replace_disk":
            next(d for d in hw["disks"] if d["name"] == component)["smart"] = "FAILED"
        elif kind == "replace_dimm":
            next(d for d in hw["dimms"] if d["slot"] == component)["status"] = "failed"
        elif kind == "replace_fan":
            next(f for f in hw["fans"] if f["id"] == component).update(status="failed", rpm=0)
        elif kind == "clear_airflow":
            hw["airflow_blocked"] = True
        P.add_sel(m, sensor, event)
        P.sync_views(m)
    return seed


def _replaced(what: str):
    def factory(host):
        def pred(state):
            return _ok(what in node(state, host)["hw"]["replaced"], f"{host}: DC-Ops has not repaired the faulty part ({'read its event log'})")
        return pred
    return factory


def _tested_after_repair(name: str, what: str):
    def factory(host):
        def pred(state):
            ok, why = _replaced(what)(host)(state)
            if not ok:
                return False, why
            m = node(state, host)
            last = (m.get("marks") or {}).get("last_test") or {}
            return _ok(m["status"] == "Ready" and last.get("ok") and last.get("after_repair") and name in last.get("tests", []),
                       f"{host}: after the repair, run the {name} hardware test and finish Ready")
        return pred
    return factory


def _repair_module(key, host, title, symptom, kind, component, what, test, sensor, event, look, learn):
    module(key=key, host=host, title=title, symptom=symptom, setup=_hardware(kind, component, sensor, event), look=look,
           approach=f"Mark {host} Broken, power it off, raise a DC-Ops work order for exactly the failed part, mark it fixed and re-test.",
           solution=f"{host}: mark broken, power off, work order {kind} {component}, mark fixed, run {test}.", learn=learn,
           tasks=[("repair", f"The failed part in {host} is repaired by DC-Ops", "Broken, powered off, then a work order naming the part.", _replaced(what)),
                  ("test", f"{host} passes {test} after the repair and is Ready", "Mark fixed, then run the hardware test.", _tested_after_repair(test, what))],
           fix=lambda mid, k=kind, c=component, t=test: [
               ("maas_mark_broken", {"machine_id": mid, "comment": f"{c} failed"}), ("bm_work_order", {"machine_id": mid, "kind": k, "component": c}),
               ("maas_mark_fixed", {"machine_id": mid}), ("maas_test", {"machine_id": mid, "tests": [t]}), WAIT],
           check=lambda h, w=what: lambda s: _ok(all(x == w for x in node(s, h)["hw"]["replaced"]), f"{h}: a healthy part was replaced"))


_repair_module("disk", "ceph-05", "failing data disk", "Monitoring flags ceph-05: a drive is predicting failure. Find which one before anyone pulls a disk.",
               "replace_disk", "nvme2n1", "nvme2n1", "smartctl-validate", "Drive Slot nvme2n1", "Predictive Failure",
               "ceph-05's BMC event log (ipmitool sel elist) names the drive.", "Replacing the right disk and proving it with SMART")
_repair_module("dimm", "ml-02", "uncorrectable DIMM", "ml-02's jobs die with machine check errors. One memory module is bad.",
               "replace_dimm", "C1", "DIMM_C1", "memtester", "Memory DIMM_C1", "Uncorrectable ECC",
               "ml-02's BMC event log names the DIMM slot.", "Locating a failed DIMM from the SEL")
_repair_module("fan", "hpc-09", "dead fan", "hpc-09 throttles under load and its chassis LED is amber.",
               "replace_fan", "FAN3", "FAN3", "stress-ng-cpu-short", "Fan #0x32", "Lower Critical going low",
               "hpc-09's fan sensors: ipmitool sdr type Fan.", "Fan failure, thermals and a CPU burn-in")
_repair_module("airflow", "render-06", "blocked airflow", "render-06 runs 14 degrees hotter than its neighbours although every fan spins.",
               "clear_airflow", "", "airflow obstruction", "stress-ng-cpu-short", "Inlet Temp", "Upper Critical going high",
               "Read render-06's inlet temperature sensor: ipmitool sdr type Temperature.", "Separating an airflow problem from a fan failure")


def _bmclink(state, mid, host):
    m = _make(state, mid, host)
    m["bmc"]["net"] = "down"
    m["status"], m["power"] = "Broken", "off"


def _linkup(host):
    return lambda s: _ok(node(s, host)["bmc"]["net"] == "up", f"{host}: the BMC management link is still down")


module(key="bmclink", host="mon-13", title="BMC cable out",
       symptom="mon-13 is already marked Broken: its BMC answers nothing ('no route to host'). DC-Ops must reseat the management cable.",
       setup=_bmclink, look="Check power on mon-13 and read the error.",
       approach="Raise the restore_bmc_link work order (the machine is already Broken and off), mark it fixed and commission it.",
       solution="mon-13: work order restore_bmc_link, mark fixed, commission.", learn="Getting a lost BMC back under management",
       tasks=[("link", "mon-13's BMC link is restored", "DC-Ops work order: restore_bmc_link.", _linkup),
              ("commission", "mon-13 is commissioned and Ready", "Mark it fixed, then commission.", commissioned_after(_linkup))],
       fix=lambda mid: [("bm_work_order", {"machine_id": mid, "kind": "restore_bmc_link"}), ("maas_mark_fixed", {"machine_id": mid}), *_commission(mid)])


def _is_deployed(host):
    def pred(state):
        m = node(state, host)
        return _ok(m["status"] == "Deployed", f"{host} is {m['status']}, not Deployed")
    return pred


def _deploy(mid, **kw):
    return [("maas_deploy", {"machine_ids": [mid], "boot_resource": "ubuntu/jammy", **kw}), WAIT]


def _noefi(state, mid, host):
    m = _make(state, mid, host)
    ready(state, m)
    m["storage_cfg"]["efi"] = False
    m["storage_cfg"]["mounts"].pop("/boot/efi", None)
    P.sync_views(m)


module(key="efi", host="api-14", title="missing EFI partition",
       symptom="api-14 is Ready but its UEFI deployment fails in curtin: someone edited the storage layout by hand.",
       setup=_noefi, look="api-14 > Storage: check which partitions the layout creates.",
       approach="Apply a standard storage layout (flat) again so the boot disk gets an EFI system partition, then deploy.",
       solution="api-14: apply the flat storage layout, deploy Ubuntu 22.04.", learn="UEFI needs an EFI system partition",
       tasks=[("layout", "api-14's boot disk has an EFI system partition", "Storage > apply a layout.",
               lambda h: lambda s: _ok(node(s, h)["storage_cfg"].get("efi") and not P.storage_issues(node(s, h)), f"{h}: the storage layout still cannot boot UEFI")),
              ("deploy", "api-14 is Deployed", "Deploy it.", _is_deployed)],
       fix=lambda mid: [("maas_apply_storage_layout", {"machine_id": mid, "layout": "flat"}), *_deploy(mid)])


def _hwe(state, mid, host):
    m = _make(state, mid, host, nic_kernel="hwe-22.04")
    ready(state, m)


def _kernel(host):
    def pred(state):
        dep = node(state, host).get("deployed") or {}
        return _ok(node(state, host)["status"] == "Deployed" and dep.get("kernel") == "hwe-22.04",
                   f"{host} is not Deployed with the hwe-22.04 kernel its NIC needs")
    return pred


module(key="kernel", host="lb-15", title="NIC needs the HWE kernel",
       symptom="lb-15 has a newer NIC whose driver is only in the hwe-22.04 kernel. A deployment with the default kernel never reports back.",
       setup=_hwe, look="lb-15 > Network: read the NIC driver note.",
       approach="Deploy lb-15 choosing the hwe-22.04 kernel.", solution="Deploy lb-15 with kernel hwe-22.04.", learn="Choosing a kernel for new hardware",
       tasks=[("ready", "lb-15 is deployed", "Deploy lb-15.", _is_deployed),
              ("kernel", "lb-15 runs the hwe-22.04 kernel", "Pick the kernel at deploy time.", _kernel)],
       fix=lambda mid: _deploy(mid, hwe_kernel="hwe-22.04"))


def _static(state, mid, host):
    m = _make(state, mid, host)
    ready(state, m)
    peer = _make(state, mid + 40, f"{host}-peer")
    make_deployed(state, peer)
    peer["interfaces"][1].update(ip_mode="static", ip="10.30.0.20", vlan="storage", subnet="10.30.0.0/24")
    bystander(peer)
    m["interfaces"][1].update(ip_mode="static", ip="10.30.0.20", vlan="storage", subnet="10.30.0.0/24")


def _unique_ip(host):
    def pred(state):
        eth1 = node(state, host)["interfaces"][1]
        others = [i.get("ip") for m in state["maas"]["machines"] if m["hostname"] != host for i in m["interfaces"] if i.get("ip_mode") == "static"]
        ip = eth1.get("ip") or ""
        return _ok(eth1.get("ip_mode") == "static" and ip.startswith("10.30.0.") and ip not in others and ip != "10.30.0.1",
                   f"{host}: eth1 needs a static 10.30.0.0/24 address nobody else uses")
    return pred


module(key="staticip", host="nfs-16", title="duplicate storage address",
       symptom="nfs-16 is about to be deployed with storage address 10.30.0.20, which the running nfs-16-peer already uses.",
       setup=_static, look="Compare the static addresses of nfs-16 and nfs-16-peer.",
       approach="Give nfs-16's eth1 a free static address in 10.30.0.0/24, then deploy. Leave the peer alone.",
       solution="nfs-16 eth1 static 10.30.0.21 (free); deploy.", learn="Avoiding duplicate static addresses before deployment",
       tasks=[("ip", "nfs-16 has a unique static storage address", "Network > eth1: static, a free 10.30.0.x.", _unique_ip),
              ("deploy", "nfs-16 is Deployed with that address", "Deploy it.",
               lambda h: lambda s: _is_deployed(h)(s) if _unique_ip(h)(s)[0] else (False, "fix the address first"))],
       fix=lambda mid: [("bm_iface_edit", {"machine_id": mid, "iface": "eth1", "ip_mode": "static", "ip": f"10.30.0.{60 + mid}"}), *_deploy(mid)],
       check=lambda h: untouched(f"{h}-peer"))


def _locked(state, mid, host):
    m = _make(state, mid, host)
    ready(state, m, pool="quarantine")
    m["locked"] = True


def _pool_web(host):
    return lambda s: _ok(node(s, host)["pool"] == "web" and not node(s, host).get("locked"), f"{host} must be unlocked and in the web pool")


module(key="locked", host="web-17", title="locked in the quarantine pool",
       symptom="web-17 passed its quarantine review and must go to the web pool and be deployed, but it is still locked in the quarantine pool.",
       setup=_locked, look="web-17's summary shows the lock and the pool.",
       approach="Unlock web-17, move it to the web pool, deploy it.", solution="Unlock web-17, set pool web, deploy.", learn="Locks and resource pools in MAAS",
       tasks=[("pool", "web-17 is unlocked and in the web pool", "Unlock, then set the pool.", _pool_web),
              ("deploy", "web-17 is Deployed", "Deploy it.", _is_deployed)],
       fix=lambda mid: [("maas_unlock", {"machine_id": mid}), ("maas_set_pool", {"machine_id": mid, "pool": "web"}), *_deploy(mid)])


def _hwchanged(state, mid, host):
    m = _make(state, mid, host)
    ready(state, m)
    m["marks"]["hw_changed"] = True


module(key="recommission", host="etl-18", title="hardware changed since commissioning",
       symptom="DC-Ops added parts to etl-18 last night. MAAS refuses to deploy it.",
       setup=_hwchanged, look="Try to deploy etl-18 and read the refusal.",
       approach="Recommission etl-18 so MAAS re-reads its inventory, then deploy it.", solution="Commission etl-18, then deploy.",
       learn="Recommissioning after a hardware change",
       tasks=[("recommission", "etl-18's inventory is current", "Commission it again.",
               lambda h: lambda s: _ok(not node(s, h)["marks"].get("hw_changed"), f"{h} has not been recommissioned")),
              ("deploy", "etl-18 is Deployed", "Deploy it.", _is_deployed)],
       fix=lambda mid: [*_commission(mid), *_deploy(mid)])


def _decom(state, mid, host):
    m = _make(state, mid, host)
    make_deployed(state, m)
    m["tenant_data"] = "customer records"


def _erased(host):
    def pred(state):
        m = node(state, host)
        return _ok(m["status"] == "Ready" and m["marks"].get("last_erase") in ("secure", "full"),
                   f"{host} must be released with a secure (or full) disk erase")
    return pred


module(key="erase", host="crm-19", title="tenant hand-back with erase",
       symptom="crm-19's tenant has left. It holds customer records: policy requires a secure erase when it is released. A quick erase is not enough.",
       setup=_decom, look="crm-19 is Deployed and the release dialog has erase options that are off by default.",
       approach="Release crm-19 with disk erase and secure erase ticked.", solution="Release crm-19 with secure erase.",
       learn="Secure erase on release",
       tasks=[("release", "crm-19 is released back to Ready", "Release it.",
               lambda h: lambda s: _ok(node(s, h)["status"] == "Ready" and node(s, h)["marks"].get("released"), f"{h} has not been released")),
              ("erase", "crm-19's disks were securely erased", "Choose secure erase when releasing.", _erased)],
       fix=lambda mid: [("maas_release", {"machine_ids": [mid], "erase": True, "secure_erase": True}), WAIT])


def keys() -> list[str]:
    return list(MODULES)


def register_modules(register, slug: str, title: str, ticket: str, parts: list[str]) -> None:
    mods = [MODULES[k] for k in parts]

    def setup(state):
        P.init_world(state)
        by = _make(state, 30, "keep-01")
        ready(state, by)
        bystander(by)
        for mid, mod in enumerate(mods, start=1):
            mod.setup(state, mid, mod.host)

    tasks = [(f"{mod.key}_{tid}", text, hint, pred(mod.host)) for mod in mods for tid, text, hint, pred in mod.tasks]

    def not_overridden(state):
        bad = [m["hostname"] for m in state["maas"]["machines"] if (m.get("marks") or {}).get("overridden")]
        return _ok(not bad, f"{', '.join(bad)}: failed testing was overridden instead of repairing the hardware")

    constraints = [untouched("keep-01"), not_overridden] + [mod.check(mod.host) for mod in mods if mod.check]
    register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=LIMITS)


def steps(parts: list[str]) -> list:
    """Reference solution: (action, payload) steps; ``__wait__`` lets the running phase finish."""
    return [step for mid, key in enumerate(parts, start=1) for step in MODULES[key].fix(mid)]
