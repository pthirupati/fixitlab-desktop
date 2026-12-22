"""PXE labs: the machine powers on but never reaches the MAAS ephemeral environment."""

from __future__ import annotations

from . import baremetal_physical as P
from .baremetal_labs import LABS, VAULT_MAAS, all_commissioned, node

_LIMITS = [
    "A model of MAAS 3.x DHCP/TFTP/boot-image behaviour: one rack controller (rack-1), per-VLAN DHCP with a primary rack, "
    "DHCP relay between VLANs, dynamic ranges and synced boot images. No packet-level DHCP (no option 66/67, no secondary rack, "
    "no IPv6, no UEFI vs BIOS boot-file selection).",
    "Commissioning takes seconds and its scripts are simulated; the outcome is decided by the power and PXE path.",
]


def _vlan_row(state: dict, name: str) -> dict:
    return P.vlan(state, name)


def _mgmt_dhcp_intact(state: dict):
    v = _vlan_row(state, "mgmt")
    sn = P.subnet_for_vlan(state, "mgmt")
    if not v["dhcp_on"] or sn["ranges"] != [{"type": "dynamic", "start": "10.20.0.200", "end": "10.20.0.240"}]:
        return False, "DHCP on the mgmt VLAN (it hands out the BMC addresses) was changed: leave it alone"
    return True, ""


# ── bm-pxe-dhcp-vlan ─────────────────────────────────────────────────────────

def _dhcp_setup(state: dict) -> None:
    P.init_world(state)
    pxe = _vlan_row(state, "pxe")
    pxe.update(dhcp_on=False, primary_rack=None)
    P.subnet_for_vlan(state, "pxe")["ranges"] = []
    for i, name in enumerate(("edge-01", "edge-02"), start=1):
        P.make_machine(state, i, name, power_pass=VAULT_MAAS)


def _dhcp_range(state: dict):
    sn = P.subnet_for_vlan(state, "pxe")
    cap = P.dynamic_capacity(sn)
    if cap < 20:
        return False, f"the pxe subnet 10.10.20.0/24 has {cap} free dynamic addresses: give DHCP a range of at least 20"
    return True, ""


def _dhcp_on(state: dict):
    if not _dhcp_range(state)[0]:
        return False, "add the dynamic range first: MAAS refuses to enable DHCP on a VLAN without one"
    v = _vlan_row(state, "pxe")
    if not v["dhcp_on"] or v["primary_rack"] != "rack-1" or v.get("relay_vlan"):
        return False, "DHCP is not enabled on the pxe VLAN (vid 20) served by rack-1"
    return True, ""


def _dhcp_commission(state: dict):
    if not _dhcp_on(state)[0]:
        return False, "the machines still cannot network boot: DHCP is not serving the pxe VLAN"
    return all_commissioned("edge-01", "edge-02")(state)


LABS.register(
    "bm-pxe-dhcp-vlan",
    title="New Servers Never PXE Boot: DHCP Is Not Serving the PXE VLAN",
    ticket=("edge-01 and edge-02 sit on the PXE VLAN (pxe, vid 20, 10.10.20.0/24) with working BMC power control, but their console "
            "shows `PXE-E51: No DHCP or proxyDHCP offers were received` and commissioning times out. Someone removed the dynamic "
            "range and turned DHCP off during a subnet cleanup. Restore DHCP for the PXE VLAN from rack-1 without touching the mgmt "
            "VLAN's DHCP, then commission both machines."),
    setup=_dhcp_setup,
    tasks=[
        ("range", "The pxe subnet has a dynamic range of at least 20 addresses",
         "Subnets > 10.10.20.0/24: add a dynamic range, for example 10.10.20.100 - 10.10.20.199 (not the gateway .1).", _dhcp_range),
        ("dhcp", "DHCP is enabled on the pxe VLAN, served by rack-1",
         "Subnets > VLAN pxe: Configure DHCP, primary rack rack-1. Order matters: MAAS needs the dynamic range first.", _dhcp_on),
        ("commission", "edge-01 and edge-02 finish commissioning and are Ready",
         "Open a machine's Console tab to watch the PXE attempt, then Commission both.", _dhcp_commission),
    ],
    constraints=[_mgmt_dhcp_intact],
    limitations=_LIMITS,
)


# ── bm-pxe-relay-tftp ────────────────────────────────────────────────────────

def _relay_setup(state: dict) -> None:
    P.init_world(state)
    for i, name in enumerate(("rackb-01", "rackb-02"), start=1):
        P.make_machine(state, i, name, power_pass=VAULT_MAAS, vlan_name="rack-b")
        node(state, name)["hw"]["switch"] = {"eth0": {"port": f"sw-b1 Eth1/{i}", "mode": "access", "vlans": [40]},
                                              "eth1": {"port": f"sw-b2 Eth1/{i}", "mode": "access", "vlans": [40]}}
    P.controller(state, "rack-1")["services"]["tftp"] = "stopped"
    state["maas"]["settings"]["commissioning_distro_series"] = "noble"
    state["maas"]["boot_resources"] = [r for r in state["maas"]["boot_resources"] if r["name"] != "ubuntu/noble"]


def _relay(state: dict):
    v = _vlan_row(state, "rack-b")
    if v.get("relay_vlan") != "pxe":
        return False, "VLAN rack-b has no DHCP relay to the pxe VLAN (rack-1 has no interface on rack-b, so it cannot serve it directly)"
    cap = P.dynamic_capacity(P.subnet_for_vlan(state, "rack-b"))
    if cap < 10:
        return False, f"the rack-b subnet 10.10.40.0/24 has {cap} dynamic addresses: a relayed subnet still needs its own range (at least 10)"
    return True, ""


def _tftp(state: dict):
    if not P.service_ok(P.controller(state, "rack-1"), "tftp"):
        return False, "tftp is not running on rack-1: restart it from Controllers"
    return True, ""


def _image(state: dict):
    ok, why = P.boot_image_ok(state, node(state, "rackb-01"))
    return (True, "") if ok else (False, why + " - sync it under Images or point commissioning at a series you have")


def _relay_commission(state: dict):
    for task in (_relay, _tftp, _image):
        ok, why = task(state)
        if not ok:
            return False, "the machines still cannot boot: " + why
    return all_commissioned("rackb-01", "rackb-02")(state)


def _relay_intact(state: dict):
    pxe, rb = _vlan_row(state, "pxe"), _vlan_row(state, "rack-b")
    if not pxe["dhcp_on"] or pxe["primary_rack"] != "rack-1":
        return False, "DHCP on the pxe VLAN was switched off"
    if rb["dhcp_on"]:
        return False, "a second DHCP server was enabled on rack-b: relay to the existing one instead"
    return True, ""


LABS.register(
    "bm-pxe-relay-tftp",
    title="Remote-Room Servers Cannot PXE: Relay, TFTP and Boot Image",
    ticket=("rackb-01 and rackb-02 live in the remote room on VLAN rack-b (vid 40, 10.10.40.0/24). rack-1 has no leg on that VLAN, so the "
            "PXE VLAN's DHCP never reaches them. Expect more than one fault: fix what the console shows, then retry, because each fix "
            "reveals the next stage. Commission both machines and keep the pxe VLAN's own DHCP serving."),
    setup=_relay_setup,
    tasks=[
        ("relay", "VLAN rack-b relays DHCP to the pxe VLAN and its subnet has a dynamic range of at least 10 addresses",
         "Subnets > VLAN rack-b: relay to pxe; Subnets > 10.10.40.0/24: add a dynamic range such as 10.10.40.100 - 10.10.40.150.", _relay),
        ("tftp", "tftp is running on rack-1",
         "Once DHCP answers, the console shows `PXE-E32: TFTP open timeout`. Controllers > rack-1: restart tftp.", _tftp),
        ("image", "The commissioning image for the configured series is available",
         "The console then shows 404 for the kernel. Settings say commissioning uses noble: sync ubuntu/noble under Images, or set "
         "the commissioning series to one you already have.", _image),
        ("commission", "rackb-01 and rackb-02 finish commissioning and are Ready",
         "Commission both machines.", _relay_commission),
    ],
    constraints=[_relay_intact, _mgmt_dhcp_intact],
    limitations=_LIMITS,
)
