"""Operations labs for the bare-metal model: BMC protocol and driver, DHCP capacity and ownership, boot NIC, rack services,
boot images, a failed disk, a static address that cannot work, and a locked machine.

Each fault lives in `baremetal_physical` state (power_params vs bmc, vlans/subnets, interfaces, controllers, boot_resources,
hw.disks). Nothing here reads a marker the engine clears.
"""

from __future__ import annotations

from . import baremetal_physical as P
from .baremetal_labs import (LABS, VAULT_MAAS, all_commissioned, bystander, node, power_ok, ready, untouched)

_LIM = [
    "A training model of MAAS 3.x, IPMI and a server rack, not real hardware: commissioning, testing and deployment take seconds and "
    "their outcome is derived from the BMC, network, controller and hardware state in the model.",
]


def _ok(cond: bool, bad: str):
    return (True, "") if cond else (False, bad)


# ── 1. BMC with IPMI over LAN disabled: use Redfish ─────────────────────────

def _redfish_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 2, "edge-02", power_pass=VAULT_MAAS)
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 1, "edge-01", power_pass=VAULT_MAAS,
                       bmc_overrides={"protocols": ["ipmi", "redfish"], "lan_enabled": False, "vendor": "Dell iDRAC"})


def _redfish_power(state: dict):
    m = node(state, "edge-01")
    if m["power_params"]["power_type"] != "redfish":
        return False, "edge-01 still uses the ipmi power type, but IPMI over LAN is disabled on its BMC (security policy): use redfish"
    return power_ok("edge-01", "redfish")(state)


def _redfish_commission(state: dict):
    if not _redfish_power(state)[0]:
        return False, "fix power control first"
    return all_commissioned("edge-01")(state)


LABS.register(
    "bm-bmc-ipmi-lan-disabled",
    title="edge-01 Cannot Be Powered: IPMI over LAN Is Disabled on Its BMC",
    ticket=("edge-01's iDRAC had IPMI over LAN switched off by the security baseline; its Redfish API is enabled. MAAS still has it as an ipmi "
            "machine, so every power query fails with an RMCP+ error and commissioning dies. Do not turn IPMI back on (policy): move MAAS to "
            f"the redfish power type with the existing `maas` account (password `{VAULT_MAAS}`) at the BMC address, then commission."),
    setup=_redfish_setup,
    tasks=[
        ("diagnose", "Check power on edge-01 and read the failure",
         "edge-01 > Configuration > Check power: the message says IPMI over LAN is disabled.",
         lambda s: _ok(bool(node(s, "edge-01")["marks"].get("power_checked")), "run Check power on edge-01 and read what the BMC answers")),
        ("power", "edge-01 uses redfish and Check power succeeds", "Power configuration: type redfish, user maas, the password above, the BMC address.", _redfish_power),
        ("commission", "edge-01 finishes commissioning and is Ready", "Commission it once Check power is green.", _redfish_commission),
    ],
    constraints=[untouched("edge-02"),
                 lambda s: _ok(not node(s, "edge-01")["bmc"].get("lan_enabled", True), "IPMI over LAN was re-enabled on the BMC: policy forbids it")],
    limitations=_LIM,
)


# ── 2. IPMI 1.5 BMC with the 2.0 driver ─────────────────────────────────────

def _ipmi15_setup(state: dict) -> None:
    P.init_world(state)
    P.make_machine(state, 1, "legacy-01", power_pass=VAULT_MAAS, bmc_overrides={"ipmi_version": "1.5", "vendor": "Generic (2012)"})


def _ipmi15_power(state: dict):
    ok, why = power_ok("legacy-01", "ipmi")(state)
    return (ok, why) if ok else (False, why)


def _ipmi15_commission(state: dict):
    if not _ipmi15_power(state)[0]:
        return False, "fix power control first"
    return all_commissioned("legacy-01")(state)


LABS.register(
    "bm-ipmi-version-driver",
    title="legacy-01 Fails Power Queries: A 2012 BMC Does Not Speak RMCP+",
    ticket=("legacy-01 is an old server whose BMC is IPMI 1.5. MAAS's default power driver is LAN_2_0 (RMCP+), so power checks fail even with the "
            f"right address and credentials (`maas` / `{VAULT_MAAS}`). Make MAAS control it without changing the power type, then commission."),
    setup=_ipmi15_setup,
    tasks=[
        ("read", "Run `ipmitool mc info` against the BMC and see the IPMI version",
         "IPMI console: ipmitool -I lanplus ... mc info is refused on 1.5; try -I lan.",
         lambda s: _ok(any(c["cmd"].lower().startswith("mc info") for c in node(s, "legacy-01")["bmc"].get("cmdlog", [])) or bool(node(s, "legacy-01")["marks"].get("power_checked")),
                       "inspect the BMC or run Check power to see why MAAS fails")),
        ("driver", "Power works with the ipmi type using the LAN driver", "Power configuration: power driver LAN (not LAN_2_0).", _ipmi15_power),
        ("commission", "legacy-01 is commissioned and Ready", "Commission once Check power is OK.", _ipmi15_commission),
    ],
    constraints=[lambda s: _ok(node(s, "legacy-01")["power_params"]["power_type"] == "ipmi", "keep the ipmi power type: this BMC has no Redfish")],
    limitations=_LIM,
)


# ── 3. PXE dynamic range exhausted ──────────────────────────────────────────

def _range_setup(state: dict) -> None:
    P.init_world(state)
    sn = P.subnet_for_vlan(state, "pxe")
    sn["ranges"] = [{"type": "dynamic", "start": "10.10.20.100", "end": "10.10.20.105"}]
    sn["leases"] = 6
    for i, n in enumerate(("batch-01", "batch-02", "batch-03"), start=1):
        P.make_machine(state, i, n, power_pass=VAULT_MAAS)


def _range_cap(state: dict):
    cap = P.dynamic_capacity(P.subnet_for_vlan(state, "pxe"))
    return _ok(cap >= 20, f"the pxe subnet has {cap} free dynamic addresses ({P.subnet_for_vlan(state, 'pxe')['leases']} leases in use): at least 20 are needed")


def _range_commission(state: dict):
    if not _range_cap(state)[0]:
        return False, "DHCP still has no free address on the pxe VLAN"
    return all_commissioned("batch-01", "batch-02", "batch-03")(state)


LABS.register(
    "bm-pxe-range-exhausted",
    title="Batch Servers Get No DHCP Offer: The PXE Dynamic Range Is Full",
    ticket=("Three new servers (batch-01..03) power on fine but their console says `PXE-E51: No DHCP or proxyDHCP offers were received`. DHCP is on and "
            "rack-1 is healthy: the pxe subnet 10.10.20.0/24 has a dynamic range of only six addresses (10.10.20.100-.105) and all six are leased. "
            "Give it room (a range may not overlap an existing one and may not include the gateway), keep static addresses below .100 untouched, and commission all three."),
    setup=_range_setup,
    tasks=[
        ("range", "The pxe subnet has at least 20 free dynamic addresses", "Subnets > 10.10.20.0/24: remove the small range and add a larger one such as 10.10.20.100 - 10.10.20.199.", _range_cap),
        ("commission", "All three machines are commissioned and Ready", "Commission batch-01, batch-02 and batch-03.", _range_commission),
    ],
    constraints=[
        lambda s: _ok(P.vlan(s, "pxe")["dhcp_on"], "DHCP on the pxe VLAN was switched off"),
        lambda s: _ok(all(int(__import__("ipaddress").ip_address(r["start"])) >= int(__import__("ipaddress").ip_address("10.10.20.50")) for r in P.subnet_for_vlan(s, "pxe")["ranges"]),
                      "the dynamic range reaches into the static block below .50"),
    ],
    limitations=_LIM,
)


# ── 4. Boot NIC is not the cabled one ───────────────────────────────────────

def _nic_setup(state: dict) -> None:
    P.init_world(state)
    m = P.make_machine(state, 1, "app-01", power_pass=VAULT_MAAS)
    m["interfaces"][0]["link"] = "down"          # eth0 (the boot NIC) has no cable
    by = P.make_machine(state, 2, "app-02", power_pass=VAULT_MAAS)
    ready(state, by)
    bystander(by)


def _nic_boot(state: dict):
    m = node(state, "app-01")
    nic = next((i for i in m["interfaces"] if i.get("is_boot")), {})
    return _ok(nic.get("name") == "eth1", f"the boot interface is {nic.get('name')}, which has no link: PXE has to happen on the cabled NIC (eth1)")


def _nic_commission(state: dict):
    if not _nic_boot(state)[0]:
        return False, "choose the cabled NIC as the boot interface first"
    return all_commissioned("app-01")(state)


LABS.register(
    "bm-pxe-boot-nic-uncabled",
    title="app-01 Shows 'Media test failure': PXE Is Attempted on the Uncabled NIC",
    ticket=("app-01's console shows `PXE-E61: Media test failure, check cable`. The rack only cabled eth1 to the PXE switch; MAAS thinks eth0 is the boot "
            "interface. Nobody can recable today. Point MAAS at the NIC that has link and commission app-01. app-02 is not part of this."),
    setup=_nic_setup,
    tasks=[
        ("boot", "eth1 is app-01's boot interface", "Machine > Network: set the boot interface (the one with link up).", _nic_boot),
        ("commission", "app-01 finishes commissioning", "Commission app-01.", _nic_commission),
    ],
    constraints=[untouched("app-02"), lambda s: _ok(any(i["name"] == "eth0" and i["link"] == "down" for i in node(s, "app-01")["interfaces"]), "link state is physical: eth0 stays down")],
    limitations=_LIM,
)


# ── 5. Rack services down ───────────────────────────────────────────────────

def _svc_setup(state: dict) -> None:
    P.init_world(state)
    rack = P.controller(state, "rack-1")
    rack["services"]["dhcpd"] = "stopped"
    rack["services"]["tftp"] = "stopped"
    rack["services"]["ntp"] = "stopped"           # unrelated: must not be 'fixed' for no reason is fine, but not required
    for i, n in enumerate(("svc-01", "svc-02"), start=1):
        P.make_machine(state, i, n, power_pass=VAULT_MAAS)


def _svc(name: str):
    return lambda s: _ok(P.service_ok(P.controller(s, "rack-1"), name), f"{name} is not running on rack-1")


def _svc_commission(state: dict):
    for n in ("dhcpd", "tftp"):
        if not _svc(n)(state)[0]:
            return False, f"{n} is still stopped on rack-1"
    return all_commissioned("svc-01", "svc-02")(state)


LABS.register(
    "bm-rack-services-down",
    title="After the Rack Reboot Nothing PXE Boots: dhcpd and tftp Are Stopped",
    ticket=("rack-1 was rebooted for kernel patches and two of its services did not come back: new machines get no DHCP offer, and once DHCP answers "
            "they would time out on TFTP. Bring back exactly what the PXE path needs and commission svc-01 and svc-02. ntp is stopped too but is "
            "not your ticket; leave it for the platform team."),
    setup=_svc_setup,
    tasks=[
        ("dhcpd", "dhcpd runs on rack-1", "Controllers > rack-1 > Services: restart dhcpd.", _svc("dhcpd")),
        ("tftp", "tftp runs on rack-1", "Once DHCP answers the console shows `PXE-E32: TFTP open timeout`: restart tftp.", _svc("tftp")),
        ("commission", "svc-01 and svc-02 are commissioned and Ready", "Commission both.", _svc_commission),
    ],
    constraints=[lambda s: _ok(not P.service_ok(P.controller(s, "rack-1"), "ntp"), "ntp was restarted: it is the platform team's ticket, not this one")],
    limitations=_LIM,
)


# ── 6. Commissioning image not synced ───────────────────────────────────────

def _img_setup(state: dict) -> None:
    P.init_world(state)
    state["maas"]["settings"]["commissioning_distro_series"] = "focal"
    state["maas"]["boot_resources"] = [r for r in state["maas"]["boot_resources"] if r["name"] != "ubuntu/focal"]
    for i, n in enumerate(("img-01", "img-02"), start=1):
        P.make_machine(state, i, n, power_pass=VAULT_MAAS)


def _img_ok(state: dict):
    ok, why = P.boot_image_ok(state, node(state, "img-01"))
    return (True, "") if ok else (False, why)


def _img_commission(state: dict):
    if not _img_ok(state)[0]:
        return False, "the commissioning image is still missing"
    return all_commissioned("img-01", "img-02")(state)


LABS.register(
    "bm-boot-image-not-synced",
    title="Commissioning 404s: The Configured Series' Image Was Never Synced",
    ticket=("Settings say commissioning uses Ubuntu focal (20.04), but the rack only has jammy and noble: machines get an address and TFTP works, then "
            "the console shows 404 for the kernel. Policy keeps focal as the commissioning series, so import it (do not change the setting) and "
            "commission img-01 and img-02."),
    setup=_img_setup,
    tasks=[
        ("sync", "ubuntu/focal is available on the rack", "Images: select ubuntu/focal and sync.", _img_ok),
        ("commission", "img-01 and img-02 are commissioned", "Commission both.", _img_commission),
    ],
    constraints=[lambda s: _ok(s["maas"]["settings"]["commissioning_distro_series"] == "focal", "the commissioning series was changed: policy keeps focal")],
    limitations=_LIM,
)


# ── 7. Failed disk: replace, recommission, retest ───────────────────────────

def _disk_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 2, "db-02", power_pass=VAULT_MAAS)
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 1, "db-01", power_pass=VAULT_MAAS)
    next(d for d in m["hw"]["disks"] if d["name"] == "nvme2n1")["smart"] = "FAILED"
    P.add_sel(m, "Drive nvme2n1", "Predictive failure", "Asserted", "critical")
    ready(state, m)
    plan = P.plan_test(m, list(P.DEFAULT_TESTS) + ["fio"])
    m["status"], m["power"] = "Failed testing", "off"
    m["test_results"] = plan["results"]
    seq = m["marks"]["seq"]
    m["marks"]["last_test"] = {"seq": seq, "ok": False, "tests": [r["name"] for r in plan["results"]],
                               "failed": [r["name"] for r in plan["results"] if r["status"] == "failed"], "after_repair": False}


def _disk_diag(state: dict):
    c = (node(state, "db-01")["marks"].get("broken_comment") or "").lower()
    return _ok("nvme2n1" in c, "mark db-01 Broken with a comment naming the failing drive (the SMART result and the BMC log both name it)")


def _disk_repair(state: dict):
    m = node(state, "db-01")
    d = next(x for x in m["hw"]["disks"] if x["name"] == "nvme2n1")
    return _ok(d["smart"] == "PASSED" and "nvme2n1" in m["hw"]["replaced"], "nvme2n1 has not been replaced: open a DC-Ops work order on the Broken, powered-off machine")


def _disk_ready(state: dict):
    if not _disk_repair(state)[0]:
        return False, "replace the drive first"
    m = node(state, "db-01")
    mk = m["marks"]
    lt = mk.get("last_test") or {}
    if mk.get("hw_changed") or mk.get("commissioned", 0) <= mk.get("repaired", 0) or not mk.get("last_commission_ok"):
        return False, "the hardware changed: Mark fixed and commission again so MAAS records the new disk"
    if m["status"] != "Ready" or not lt.get("ok") or "smartctl-validate" not in lt.get("tests", []) or not lt.get("after_repair"):
        return False, "run the storage tests (smartctl-validate) again after the repair"
    return True, ""


LABS.register(
    "bm-disk-smart-replace",
    title="db-01 Failed Hardware Testing: A Drive Is Predicting Failure",
    ticket=("db-01 is in Failed testing: smartctl-validate reports nvme2n1 with reallocated sectors over threshold and the BMC logged a predictive failure. "
            "Follow site process: mark it Broken with a comment naming the drive, have DC-Ops replace only that drive, bring the machine back through "
            "commissioning and a passing storage test. Do not override the failed test."),
    setup=_disk_setup,
    tasks=[
        ("diagnose", "db-01 is marked Broken with a comment that names the failing drive", "Machine > Mark broken (comment: the drive).", _disk_diag),
        ("repair", "DC-Ops replaced the failing drive", "Work order on the Broken, powered-off machine: replace_disk nvme2n1.", _disk_repair),
        ("verify", "db-01 was recommissioned and passed smartctl-validate after the repair", "Mark fixed, Commission, then run Tests (smartctl-validate, fio).", _disk_ready),
    ],
    constraints=[lambda s: _ok(node(s, "db-01")["hw"]["replaced"] == ["nvme2n1"], "only the failing drive should be replaced"),
                 lambda s: _ok(not node(s, "db-01")["marks"].get("overridden"), "the failed test was overridden instead of repairing the hardware"),
                 untouched("db-02")],
    limitations=_LIM + ["Hardware repair is a DC-Ops work order that completes instantly."],
)


# ── 8. Static address that cannot work ──────────────────────────────────────

def _ip_setup(state: dict) -> None:
    P.init_world(state)
    sn = P.subnet_for_vlan(state, "storage")
    sn["ranges"] = [{"type": "dynamic", "start": "10.30.0.100", "end": "10.30.0.199"}]
    sw = {"eth0": {"port": "sw-a1 Eth1/31", "mode": "access", "vlans": [20, 30]}, "eth1": {"port": "sw-a2 Eth1/31", "mode": "access", "vlans": [20, 30]}}
    m = P.make_machine(state, 1, "store-01", power_pass=VAULT_MAAS, switch=sw)
    ready(state, m)
    m["interfaces"][1].update(vlan="storage", subnet="10.30.0.0/24", ip_mode="static", ip="10.30.0.1", vid=30)


def _ip_net(state: dict):
    m = node(state, "store-01")
    row = next((r for r in P.deployed_network(state, m) if r["iface"] == "eth1"), None)
    if not row:
        return False, "eth1 has no static address on the storage network"
    return _ok(row["reachable"] and row["ip"] != "10.30.0.1", "eth1 would not work: " + row["reason"])


def _ip_deploy(state: dict):
    if not _ip_net(state)[0]:
        return False, "fix the storage address first"
    m = node(state, "store-01")
    return _ok(m["status"] == "Deployed" and (m.get("deployed") or {}).get("image") == "ubuntu/jammy", f"store-01 is {m['status']}: deploy ubuntu/jammy")


LABS.register(
    "bm-static-ip-conflict",
    title="store-01 Deploys but Its Storage NIC Is Dead: The Static Address Is the Gateway",
    ticket=("store-01's second NIC must sit on the storage VLAN with a static address. Someone set 10.30.0.1, which is the gateway. Pick a valid free "
            "address (outside the dynamic range 10.30.0.100-.199, not the gateway), then deploy ubuntu/jammy and confirm the NIC would work."),
    setup=_ip_setup,
    tasks=[
        ("address", "eth1 has a valid static address on the storage subnet", "Machine > Network > eth1: static, an address like 10.30.0.21.", _ip_net),
        ("deploy", "store-01 is deployed from ubuntu/jammy", "Deploy ubuntu/jammy.", _ip_deploy),
    ],
    constraints=[lambda s: _ok(P.subnet_for_vlan(s, "storage")["ranges"] == [{"type": "dynamic", "start": "10.30.0.100", "end": "10.30.0.199"}], "do not shrink the dynamic range to dodge the conflict")],
    limitations=_LIM,
)


# ── 9. Locked machine and wrong pool ────────────────────────────────────────

def _lock_setup(state: dict) -> None:
    P.init_world(state)
    state["maas"]["resource_pools"].append({"name": "web", "description": "Web tier", "machine_count": 0})
    for i, n in enumerate(("pool-01", "pool-02"), start=1):
        m = P.make_machine(state, i, n, power_pass=VAULT_MAAS)
        ready(state, m)
    node(state, "pool-01")["locked"] = True
    node(state, "pool-02")["locked"] = True
    bystander(node(state, "pool-02"))


def _lock_ready(state: dict):
    m = node(state, "pool-01")
    return _ok(not m.get("locked") and m["pool"] == "web", "pool-01 must be unlocked and in the web pool")


def _lock_deployed(state: dict):
    if not _lock_ready(state)[0]:
        return False, "unlock pool-01 and set its pool first"
    m = node(state, "pool-01")
    return _ok(m["status"] == "Deployed" and m.get("boot_resource") == "ubuntu/jammy", f"pool-01 is {m['status']}: deploy ubuntu/jammy")


LABS.register(
    "bm-locked-machine-pool",
    title="Deploy Refused: pool-01 Is Locked and Still in the default Pool",
    ticket=("The web team asked for pool-01 in the `web` pool with Ubuntu jammy. Deploys are refused with `Machine is locked`. Someone locked both machines "
            "during an audit: pool-01's audit is closed, pool-02's is still open and must stay locked and untouched."),
    setup=_lock_setup,
    tasks=[
        ("unlock", "pool-01 is unlocked and in the web pool", "Machine > Take action > Unlock; then Set pool to web.", _lock_ready),
        ("deploy", "pool-01 is Deployed from ubuntu/jammy", "Deploy.", _lock_deployed),
    ],
    constraints=[lambda s: _ok(node(s, "pool-02").get("locked") and node(s, "pool-02")["pool"] == "default", "pool-02 is under an open audit: leave it locked in the default pool")],
    limitations=_LIM,
)


# ── 10. DHCP primary rack points at a rack that is not there ────────────────

def _rack_setup(state: dict) -> None:
    P.init_world(state)
    P.vlan(state, "pxe")["primary_rack"] = "rack-2"
    for i, n in enumerate(("rk-01", "rk-02"), start=1):
        P.make_machine(state, i, n, power_pass=VAULT_MAAS)


def _rack_dhcp(state: dict):
    v = P.vlan(state, "pxe")
    return _ok(v["dhcp_on"] and v["primary_rack"] == "rack-1", f"the pxe VLAN's DHCP is served by {v.get('primary_rack')}, which does not answer: serve it from rack-1")


def _rack_commission(state: dict):
    if not _rack_dhcp(state)[0]:
        return False, "DHCP is not served by a working rack yet"
    return all_commissioned("rk-01", "rk-02")(state)


LABS.register(
    "bm-dhcp-primary-rack-wrong",
    title="PXE Died After a Rack Migration: DHCP Still Names rack-2 as Primary",
    ticket=("rack-2 was decommissioned last week. The pxe VLAN's DHCP still lists it as the primary rack, so no offers go out. Re-point DHCP to rack-1 "
            "(do not turn it off and do not touch the mgmt VLAN) and commission rk-01 and rk-02."),
    setup=_rack_setup,
    tasks=[
        ("dhcp", "DHCP on the pxe VLAN is served by rack-1", "Subnets > VLAN pxe > Configure DHCP: primary rack rack-1.", _rack_dhcp),
        ("commission", "rk-01 and rk-02 are commissioned", "Commission both.", _rack_commission),
    ],
    constraints=[lambda s: _ok(P.vlan(s, "mgmt")["dhcp_on"] and P.vlan(s, "mgmt")["primary_rack"] == "rack-1", "the mgmt VLAN's DHCP (BMC addresses) must not change")],
    limitations=_LIM,
)


# ── 11. Hardware changed since commissioning ────────────────────────────────

def _hw_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 2, "mem-02", power_pass=VAULT_MAAS)
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 1, "mem-01", power_pass=VAULT_MAAS)
    ready(state, m)
    seq = P.next_seq(state)
    m["hw"]["replaced"].append("DIMM_A1")
    m["marks"].update(repaired=seq, hw_changed=True)


def _hw_recommissioned(state: dict):
    m = node(state, "mem-01")
    mk = m["marks"]
    return _ok(not mk.get("hw_changed") and mk.get("commissioned", 0) > mk.get("repaired", 0) and mk.get("last_commission_ok"),
               "DC-Ops swapped a DIMM after the last commissioning: MAAS refuses to deploy until the new inventory is recorded (commission again)")


def _hw_deployed(state: dict):
    if not _hw_recommissioned(state)[0]:
        return False, "recommission mem-01 first"
    m = node(state, "mem-01")
    return _ok(m["status"] == "Deployed" and m.get("boot_resource") == "ubuntu/jammy", f"mem-01 is {m['status']}: deploy ubuntu/jammy")


LABS.register(
    "bm-recommission-after-hw-change",
    title="Deploy Refused: DC-Ops Swapped a DIMM After mem-01 Was Commissioned",
    ticket=("mem-01 is Ready and the web team wants it deployed with ubuntu/jammy, but MAAS refuses: the hardware changed since commissioning (a DIMM was "
            "swapped yesterday). Record the new inventory the proper way, then deploy. mem-02 is a spare and is not part of this."),
    setup=_hw_setup,
    tasks=[
        ("recommission", "mem-01 was commissioned again after the hardware change", "Commission mem-01 and wait for Ready.", _hw_recommissioned),
        ("deploy", "mem-01 is Deployed from ubuntu/jammy", "Deploy ubuntu/jammy.", _hw_deployed),
    ],
    constraints=[untouched("mem-02")],
    limitations=_LIM,
)


# ── 12. Failed deployment with an empty storage layout ──────────────────────

def _fd_setup(state: dict) -> None:
    P.init_world(state)
    m = P.make_machine(state, 1, "fd-01", power_pass=VAULT_MAAS)
    ready(state, m)
    P.apply_layout(m, "blank")
    m["status"], m["power"], m["owner"] = "Failed deployment", "on", "admin"
    m["boot_resource"] = "ubuntu/jammy"


def _fd_released(state: dict):
    m = node(state, "fd-01")
    return _ok(m["status"] != "Failed deployment" and bool(m["marks"].get("released")), "fd-01 is still stuck in Failed deployment: release it so it can be redeployed")


def _fd_storage(state: dict):
    if not _fd_released(state)[0]:
        return False, "release the failed machine first (storage cannot change while it is in use)"
    issues = P.storage_issues(node(state, "fd-01"))
    return _ok(not issues, "the storage layout still cannot deploy: " + (issues[0] if issues else ""))


def _fd_deployed(state: dict):
    if not _fd_storage(state)[0]:
        return False, "fix the storage layout first"
    m = node(state, "fd-01")
    return _ok(m["status"] == "Deployed" and m.get("boot_resource") == "ubuntu/jammy", f"fd-01 is {m['status']}: deploy ubuntu/jammy again")


LABS.register(
    "bm-failed-deployment-recover",
    title="fd-01 Is Stuck in Failed Deployment: Curtin Found No Root Filesystem",
    ticket=("fd-01's deployment failed: its storage layout was blanked (nothing is mounted at /, no EFI partition). Recover it: release the machine, give it a "
            "bootable layout, and deploy ubuntu/jammy again. No need to recommission."),
    setup=_fd_setup,
    tasks=[
        ("release", "fd-01 was released from the failed deployment", "Take action > Release (no disk erase needed).", _fd_released),
        ("storage", "fd-01 has a root filesystem and an EFI partition", "Storage: apply the flat layout.", _fd_storage),
        ("deploy", "fd-01 is Deployed from ubuntu/jammy", "Deploy.", _fd_deployed),
    ],
    constraints=[lambda s: _ok(node(s, "fd-01")["marks"].get("last_erase") in (None, False), "disks were erased for no reason: the release did not need it")],
    limitations=_LIM,
)


# ── 13. Previous tenant's OS boots instead of PXE ───────────────────────────

def _bo_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 2, "recy-02", power_pass=VAULT_MAAS)
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 1, "recy-01", power_pass=VAULT_MAAS)
    m["hw"]["has_os"] = True
    m["bmc"]["boot_flag"] = "disk"


def _bo_flag(state: dict):
    return _ok(node(state, "recy-01")["bmc"].get("boot_flag") == "pxe", "the BMC's next boot device is still the local disk: set it to pxe (ipmitool chassis bootdev pxe, OPERATOR or higher)")


def _bo_commission(state: dict):
    if not _bo_flag(state)[0]:
        return False, "set the boot device to pxe first"
    return all_commissioned("recy-01")(state)


LABS.register(
    "bm-boot-order-previous-os",
    title="recy-01 Boots the Old Tenant's Ubuntu Instead of PXE",
    ticket=("recy-01 came back from another team with a full OS on its disk and a disk-first boot order. Commissioning times out because the machine boots its local "
            f"Ubuntu instead of PXE. Using the IPMI console (BMC address 10.20.0.101, account `maas` / `{VAULT_MAAS}`), make the next boot network boot, then "
            "commission. Do not wipe the disk: the previous team may still want it. recy-02 is not part of this."),
    setup=_bo_setup,
    tasks=[
        ("bootdev", "recy-01's next boot device is pxe", "IPMI console: ipmitool -I lanplus -H 10.20.0.101 -U maas -P <password> -L OPERATOR chassis bootdev pxe (the maas account tops out at OPERATOR).", _bo_flag),
        ("commission", "recy-01 is commissioned and Ready", "Commission.", _bo_commission),
    ],
    constraints=[untouched("recy-02"),
                 lambda s: _ok(all(d.get("wiped") is None for d in node(s, "recy-01")["hw"]["disks"]), "the disks were erased: they were not to be touched")],
    limitations=_LIM + ["The BIOS boot order is reduced to the BMC's persistent boot flag; real firmware has per-boot overrides and UEFI boot entries."],
)
