"""The four hand-made MAAS labs, rebuilt on the physical model under their original slugs.

They used to be graded by a `broken` marker that a one-click button cleared. Each now has its own real fault:
    maas-commission-gpu-node          power address typo (commission, then deploy)
    maas-ipmi-bmc-unreachable         BMC management link down (needs a DC-Ops visit, then recommission)
    maas-pxe-vlan-boot-fail           boot NICs recorded on the wrong VLAN
    maas-gpu-thermal-commission-stuck blocked airflow trips the CPU stress test (not a fan this time)
"""

from __future__ import annotations

from . import baremetal_physical as P
from .baremetal_labs import (LABS, VAULT_ADMIN, VAULT_MAAS, all_commissioned, bystander, failed_commission, node,
                             not_overridden, ready, untouched)
from .baremetal_labs_boot import _mgmt_dhcp_intact
from .baremetal_labs_life import _failed_test, _LIMITS

_PXE_LIMITS = [
    "A model of MAAS 3.x DHCP/TFTP/boot-image behaviour with one rack controller; the NIC's recorded VLAN stands in for what the "
    "switch port really carries.",
    "Commissioning takes seconds and its scripts are simulated; the outcome is decided by the power and PXE path.",
]


# ── maas-commission-gpu-node: power address typo ─────────────────────────────

def _addr_setup(state: dict) -> None:
    P.init_world(state)
    n1 = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, pool="gpu", gpu=True)
    ready(state, n1, pool="gpu")
    bystander(n1)
    n2 = P.make_machine(state, 2, "gpu-node-02", power_pass=VAULT_MAAS, gpu=True, power_address="10.20.0.120")
    failed_commission(n2, "Failed to power on node: power query to 10.20.0.120 failed: connection timed out")


def _addr_power(state: dict):
    m = node(state, "gpu-node-02")
    ok, why = P.power_check(state, m)
    return (True, "") if ok else (False, f"MAAS still cannot control power on gpu-node-02: {why}")


def _addr_commissioned(state: dict):
    if not _addr_power(state)[0]:
        return False, "fix the BMC address first: MAAS must reach the BMC before it can commission"
    return all_commissioned("gpu-node-02")(state)


def _addr_deployed(state: dict):
    ok, why = _addr_commissioned(state)
    if not ok:
        return False, why
    m = node(state, "gpu-node-02")
    if m["status"] != "Deployed" or m.get("boot_resource") != "ubuntu/jammy":
        return False, f"gpu-node-02 is {m['status']}: deploy ubuntu/jammy now that it is commissioned"
    return True, ""


def _addr_user(state: dict):
    pp = node(state, "gpu-node-02")["power_params"]
    if pp["power_user"] != "maas":
        return False, "MAAS must keep using its own maas BMC account"
    return True, ""


LABS.register(
    "maas-commission-gpu-node",
    title="Commission Failed MAAS GPU Node",
    ticket=("gpu-node-02 is in Failed commissioning: MAAS could not power it on. The asset register lists its BMC at 10.20.0.102 (IPMI, "
            f"account `maas`, password `{VAULT_MAAS}`); the machine record points somewhere else. Repair it, commission the node and "
            "deploy Ubuntu 22.04 (ubuntu/jammy)."),
    setup=_addr_setup,
    tasks=[
        ("power", "MAAS reaches gpu-node-02's BMC and Check power succeeds",
         "Machine > Configuration > Power configuration: compare the BMC address with the asset register, save, Check power.", _addr_power),
        ("commission", "gpu-node-02 finishes commissioning and is Ready",
         "Commission the node and wait for it to reach Ready.", _addr_commissioned),
        ("deploy", "gpu-node-02 is Deployed from ubuntu/jammy",
         "Deploy ubuntu/jammy from the machine page.", _addr_deployed),
    ],
    constraints=[_addr_user, untouched("gpu-node-01")],
    limitations=_LIMITS,
)


# ── maas-ipmi-bmc-unreachable: BMC management link down ──────────────────────

def _link_setup(state: dict) -> None:
    P.init_world(state)
    n1 = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, pool="gpu", gpu=True)
    ready(state, n1, pool="gpu")
    bystander(n1)
    n2 = P.make_machine(state, 2, "gpu-node-02", power_pass=VAULT_MAAS, gpu=True, bmc_overrides={"net": "down"})
    failed_commission(n2, "Failed to power on node: BMC 10.20.0.102 unreachable: the management link is down")


def _link_diag(state: dict):
    c = (node(state, "gpu-node-02")["marks"].get("broken_comment") or "").lower()
    if "bmc" not in c:
        return False, "mark gpu-node-02 Broken with a comment saying the BMC is unreachable (the repair is a site visit)"
    return True, ""


def _link_fixed(state: dict):
    m = node(state, "gpu-node-02")
    if m["bmc"]["net"] != "up":
        return False, "the BMC management port is still down: DC-Ops has to re-seat the cable (work order on a Broken, powered-off machine)"
    return True, ""


def _link_power(state: dict):
    if not _link_fixed(state)[0]:
        return False, "restore the BMC link first"
    ok, why = P.power_check(state, node(state, "gpu-node-02"))
    return (True, "") if ok else (False, f"Check power still fails: {why}")


def _link_commissioned(state: dict):
    if not _link_power(state)[0]:
        return False, "MAAS cannot power the node yet"
    return all_commissioned("gpu-node-02")(state)


LABS.register(
    "maas-ipmi-bmc-unreachable",
    title="MAAS IPMI BMC Unreachable",
    ticket=("gpu-node-02 fails commissioning because its BMC does not answer at 10.20.0.102: nothing is wrong in MAAS's power "
            "parameters. Follow the real procedure for an unreachable out-of-band port: take the machine out of the pool as Broken "
            "(say why), have DC-Ops restore the BMC management cable, mark the machine fixed, confirm MAAS can power it and commission it."),
    setup=_link_setup,
    tasks=[
        ("diagnose", "gpu-node-02 is marked Broken with a comment that blames the BMC",
         "Check power shows `management link is down`. Configuration > Mark broken with a comment such as `BMC unreachable, mgmt cable`.", _link_diag),
        ("link", "The BMC management link is restored",
         "Hardware tab: work order restore_bmc_link (the machine must be Broken and powered off).", _link_fixed),
        ("power", "MAAS can control power on gpu-node-02 again",
         "Mark fixed, then Configuration > Check power.", _link_power),
        ("commission", "gpu-node-02 finishes commissioning and is Ready",
         "Commission the node.", _link_commissioned),
    ],
    constraints=[untouched("gpu-node-01")],
    limitations=_LIMITS + ["The DC-Ops visit is a work order that completes instantly."],
)


# ── maas-pxe-vlan-boot-fail: boot NICs recorded on the wrong VLAN ────────────

def _nicvlan_setup(state: dict) -> None:
    P.init_world(state)
    for mid, name in ((2, "gpu-node-02"), (3, "gpu-node-03")):
        m = P.make_machine(state, mid, name, power_pass=VAULT_MAAS, gpu=True, vlan_name="storage")
        m["interfaces"][1]["vlan"] = "storage"  # eth1 is meant to be there; only eth0 is wrong


def _nic_on_pxe(name: str):
    def pred(state: dict):
        boot = next(i for i in node(state, name)["interfaces"] if i["is_boot"])
        if boot["vlan"] != "pxe" or boot["ip_mode"] != "auto":
            return False, (f"{name}: the boot NIC {boot['name']} is on VLAN {boot['vlan']} ({boot['ip_mode']}), "
                           "the provisioning network is VLAN pxe (vid 20) with automatic addressing")
        return True, ""
    return pred


def _nicvlan_commissioned(state: dict):
    for n in ("gpu-node-02", "gpu-node-03"):
        if not _nic_on_pxe(n)(state)[0]:
            return False, f"{n}'s boot NIC is still on the wrong VLAN"
    return all_commissioned("gpu-node-02", "gpu-node-03")(state)


def _nicvlan_scope(state: dict):
    for n in ("gpu-node-02", "gpu-node-03"):
        e1 = next(i for i in node(state, n)["interfaces"] if i["name"] == "eth1")
        if e1["vlan"] != "storage":
            return False, f"{n}: eth1 (the storage NIC) was moved; only the boot NIC was misrecorded"
    return True, ""


LABS.register(
    "maas-pxe-vlan-boot-fail",
    title="MAAS PXE VLAN Boot Failure",
    ticket=("After a recabling, gpu-node-02 and gpu-node-03 cannot network boot: PXE gets no DHCP offer. MAAS records their boot NIC (eth0) "
            "on VLAN storage (vid 30); the provisioning network is VLAN pxe (vid 20), which already has DHCP. eth1 really is on storage. "
            "Correct the boot interfaces and commission both nodes."),
    setup=_nicvlan_setup,
    tasks=[
        ("vlan02", "gpu-node-02's eth0 is on the pxe VLAN",
         "Machine > Network > Edit interface: eth0, VLAN pxe, IP mode auto.", _nic_on_pxe("gpu-node-02")),
        ("vlan03", "gpu-node-03's eth0 is on the pxe VLAN",
         "Same edit on gpu-node-03: its boot NIC was misrecorded too.", _nic_on_pxe("gpu-node-03")),
        ("commission", "gpu-node-02 and gpu-node-03 finish commissioning and are Ready",
         "Commission both once the boot NICs are on the right VLAN; the Console tab shows the PXE attempt.", _nicvlan_commissioned),
    ],
    constraints=[_nicvlan_scope, _mgmt_dhcp_intact],
    limitations=_PXE_LIMITS,
)


# ── maas-gpu-thermal-commission-stuck: blocked airflow ───────────────────────

def _air_setup(state: dict) -> None:
    P.init_world(state)
    n1 = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, pool="gpu", gpu=True)
    ready(state, n1, pool="gpu")
    bystander(n1)
    m = P.make_machine(state, 2, "gpu-node-02", power_pass=VAULT_MAAS, gpu=True)
    m["hw"]["airflow_blocked"] = True  # missing blanking panels let hot exhaust recirculate into the inlet
    P.add_sel(m, "Temperature #0x01", "Upper Critical going high", "Asserted", "critical")
    ready(state, m)
    _failed_test(m, P.plan_test(m, list(P.DEFAULT_TESTS))["results"])


def _air_diag(state: dict):
    c = (node(state, "gpu-node-02")["marks"].get("broken_comment") or "").lower()
    if not any(w in c for w in ("airflow", "inlet", "blanking", "recirc")):
        return False, "mark gpu-node-02 Broken with a comment naming the cause: the inlet is hot but every fan is fine (sdr type Temperature)"
    return True, ""


def _air_cleared(state: dict):
    m = node(state, "gpu-node-02")
    if m["hw"]["airflow_blocked"]:
        return False, "the airflow obstruction is still there: DC-Ops work order clear_airflow (Broken, powered-off machine)"
    return True, ""


def _air_sel(state: dict):
    if not _air_cleared(state)[0]:
        return False, "fix the airflow first"
    m = node(state, "gpu-node-02")
    if P.critical_sel(m) or m["marks"].get("sel_cleared", 0) <= m["marks"].get("repaired", 0):
        return False, "clear the BMC event log after the repair (ipmitool ... sel clear)"
    return True, ""


def _air_retest(state: dict):
    if not _air_sel(state)[0]:
        return False, "fix the airflow and clear the stale event first"
    m = node(state, "gpu-node-02")
    lt = m["marks"].get("last_test") or {}
    if m["status"] != "Ready" or not lt.get("ok") or "stress-ng-cpu-short" not in lt.get("tests", []) or not lt.get("after_repair"):
        return False, "re-run the CPU stress test after the repair; it must pass and leave the machine Ready"
    return True, ""


def _air_only(state: dict):
    rep = node(state, "gpu-node-02")["hw"]["replaced"]
    if rep != ["airflow obstruction"]:
        return False, f"work done: {', '.join(rep) or 'none'}; the fans are healthy, only the airflow obstruction needs clearing"
    return True, ""


LABS.register(
    "maas-gpu-thermal-commission-stuck",
    title="GPU Node Thermal Alert — Commission Stuck",
    ticket=("gpu-node-02's CPU stress test keeps aborting with thermal throttling and the BMC logged a critical temperature event, but "
            f"no fan is reported failed. Read the BMC sensors (admin / `{VAULT_ADMIN}`, BMC 10.20.0.102), find the real cause, take the node "
            "out of the pool as Broken, have DC-Ops fix it, clear the stale event only afterwards and prove the node holds temperature "
            "under stress before it returns to Ready."),
    setup=_air_setup,
    tasks=[
        ("diagnose", "gpu-node-02 is marked Broken with a comment naming blocked airflow",
         "ipmitool -I lanplus -H 10.20.0.102 -U admin -P <password> -L OPERATOR sdr type Temperature: the inlet reading is hot while sdr type Fan is healthy. Mark broken with a comment like `inlet hot, airflow blocked`.", _air_diag),
        ("airflow", "The airflow obstruction is cleared (and no part was replaced)",
         "Hardware tab: work order clear_airflow (machine Broken and powered off).", _air_cleared),
        ("sel", "The BMC event log has no critical entries, cleared after the repair",
         "ipmitool ... sel clear (OPERATOR session).", _air_sel),
        ("retest", "The CPU stress test passes after the repair and the node is Ready",
         "Mark fixed, then Tests > Test hardware with stress-ng-cpu-short.", _air_retest),
    ],
    constraints=[_air_only, not_overridden("gpu-node-02"), untouched("gpu-node-01")],
    limitations=_LIMITS + ["Temperatures come from a simple formula; a blocked airflow adds 14 C at the inlet."],
)
