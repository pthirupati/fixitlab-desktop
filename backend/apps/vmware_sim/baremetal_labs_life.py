"""Lifecycle labs: enlist -> commission -> test -> deploy -> release, hardware faults, storage and network at deploy."""

from __future__ import annotations

from . import baremetal_physical as P
from .baremetal_labs import (LABS, VAULT_ADMIN, VAULT_MAAS, all_commissioned, bystander, deployed, node, not_overridden,
                             power_ok, ready, seed_fan_sel, untouched)

_LIMITS = [
    "A model of MAAS 3.x and a server rack, not real hardware: tests, commissioning and deployment run in seconds and their "
    "outcomes are derived from a simple hardware model (DIMMs, disks, fans, airflow, storage and network configuration).",
    "Hardware repair is a DC-Ops work order that completes instantly and only on a machine marked Broken and powered off (site policy). "
    "MAAS's real Mark fixed behaviour is simplified: the machine returns to Ready and must be recommissioned before deploy "
    "when its hardware changed.",
]


def _failed_test(m: dict, results: list[dict]) -> None:
    m["status"], m["power"] = "Failed testing", "off"
    m["test_results"] = results
    seq = m["marks"]["seq"]
    m["marks"]["tested"] = seq
    m["marks"]["last_test"] = {"seq": seq, "ok": False, "tests": [r["name"] for r in results],
                               "failed": [r["name"] for r in results if r["status"] == "failed"], "after_repair": False}


def _tested_ok(name: str, *needs: str):
    """True once `name` was commissioned and a later test run passed (and covered `needs`)."""
    def pred(state: dict):
        m = node(state, name)
        mk = m["marks"]
        lt = mk.get("last_test") or {}
        if not mk.get("last_commission_ok"):
            return False, f"{name} has not been commissioned"
        if not lt.get("ok") or lt.get("seq", 0) <= mk.get("commissioned", 0):
            return False, f"{name}: no passing hardware test run since it was commissioned"
        if any(n not in lt.get("tests", []) for n in needs):
            return False, f"{name}: the passing run did not include {', '.join(needs)}"
        return True, ""
    return pred


# ── bm-lifecycle-enlist-to-deploy ────────────────────────────────────────────

def _life_setup(state: dict) -> None:
    P.init_world(state)
    state["maas"]["resource_pools"].append({"name": "web", "description": "Web tier", "machine_count": 0})
    for i, name in enumerate(("web-01", "web-02", "web-03"), start=1):
        m = P.make_machine(state, i, name, power_type="", power_address="", power_user="", power_pass="",
                           privilege_level="ADMIN")
        P.bmc_user(m["bmc"], "maas")["priv"] = 4
        P.bmc_user(m["bmc"], "maas")["pw"] = VAULT_MAAS


def _life_power(state: dict):
    for n in ("web-01", "web-02", "web-03"):
        ok, why = power_ok(n, "ipmi")(state)
        if not ok:
            return False, why
    return True, ""


def _life_tested(state: dict):
    for n in ("web-01", "web-02", "web-03"):
        ok, why = _tested_ok(n, "memtester", "smartctl-validate")(state)
        if not ok:
            return False, why
    return True, ""


def _life_deploy(state: dict):
    if not _life_tested(state)[0]:
        return False, "commission and test all three machines before deploying"
    for n in ("web-01", "web-02"):
        m = node(state, n)
        if m["status"] != "Deployed" or m.get("boot_resource") != "ubuntu/jammy":
            return False, f"{n} is {m['status']}: deploy it with ubuntu/jammy"
        if m["pool"] != "web" or m["owner"] != "admin":
            return False, f"{n} must be in the web pool and allocated to admin"
    return True, ""


def _life_spare(state: dict):
    if not _life_deploy(state)[0]:
        return False, "finish deploying web-01 and web-02 first"
    m = node(state, "web-03")
    if m["status"] != "Ready":
        return False, f"web-03 is the spare and must stay Ready (it is {m['status']})"
    return True, ""


LABS.register(
    "bm-lifecycle-enlist-to-deploy",
    title="Bring Up a New Rack: Enlist, Commission, Test, Deploy",
    ticket=("Three servers (web-01..web-03) PXE-enlisted and sit in New with no power configuration. Their BMCs are 10.20.0.101, .102 and "
            f".103 (IPMI, account `maas`, password `{VAULT_MAAS}`). Bring them through the MAAS lifecycle in order: configure power, "
            "commission, run the default hardware tests, then deploy ubuntu/jammy on web-01 and web-02 into a resource pool named `web`. "
            "web-03 stays tested and Ready as the spare."),
    setup=_life_setup,
    tasks=[
        ("power", "All three machines use the ipmi power type and Check power succeeds",
         "Each machine > Configuration > Power configuration (type ipmi, its own BMC address, user maas, password, driver LAN_2_0). Check power.", _life_power),
        ("test", "All three are commissioned and passed hardware tests (memory and storage included) after commissioning",
         "Commission each machine, wait for Ready, then Tests > Test hardware with the default scripts.", _life_tested),
        ("deploy", "web-01 and web-02 are Deployed from ubuntu/jammy, allocated to admin, in the web pool",
         "Set the pool to web (the pool exists), then Deploy with ubuntu/jammy. A New machine cannot be deployed.", _life_deploy),
        ("spare", "web-03 is still Ready as the spare",
         "Do not deploy web-03.", _life_spare),
    ],
    constraints=[not_overridden("web-01", "web-02", "web-03")],
    limitations=_LIMITS + ["Enlistment is already done: the machines start in New (no PXE enlistment happens in this lab)."],
)


# ── bm-memory-test-failure ───────────────────────────────────────────────────

def _mem_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 6, "gpu-node-06", power_pass=VAULT_MAAS, gpu=True)
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 7, "gpu-node-07", power_pass=VAULT_MAAS, gpu=True)
    next(d for d in m["hw"]["dimms"] if d["slot"] == "B2")["status"] = "failed"
    next(d for d in m["hw"]["dimms"] if d["slot"] == "A1")["status"] = "ecc_corrected"  # noise: corrected errors only
    P.add_sel(m, "Memory DIMM_A1", "Correctable ECC", "Asserted", "warning")
    P.add_sel(m, "Memory DIMM_B2", "Uncorrectable ECC", "Asserted", "critical")
    ready(state, m)
    plan = P.plan_test(m, list(P.DEFAULT_TESTS))
    _failed_test(m, plan["results"])


def _mem_diagnosed(state: dict):
    c = (node(state, "gpu-node-07")["marks"].get("broken_comment") or "").lower()
    if "b2" not in c:
        return False, "mark gpu-node-07 Broken with a comment naming the faulty module (the BMC event log has it)"
    return True, ""


def _mem_repaired(state: dict):
    m = node(state, "gpu-node-07")
    b2 = next(d for d in m["hw"]["dimms"] if d["slot"] == "B2")
    if b2["status"] != "ok" or "DIMM_B2" not in m["hw"]["replaced"]:
        return False, "DIMM_B2 has not been replaced: open a DC-Ops work order on the Broken, powered-off machine"
    return True, ""


def _mem_recommissioned(state: dict):
    if not _mem_repaired(state)[0]:
        return False, "repair the hardware first"
    m = node(state, "gpu-node-07")
    mk = m["marks"]
    if mk.get("hw_changed") or mk.get("commissioned", 0) <= mk.get("repaired", 0) or not mk.get("last_commission_ok"):
        return False, "the hardware changed: Mark fixed, then commission again so MAAS records the new inventory"
    return True, ""


def _mem_retested(state: dict):
    if not _mem_recommissioned(state)[0]:
        return False, "recommission after the repair first"
    m = node(state, "gpu-node-07")
    lt = m["marks"].get("last_test") or {}
    if m["status"] != "Ready" or not lt.get("ok") or "memtester" not in lt.get("tests", []) or not lt.get("after_repair"):
        return False, "run the memory test (memtester) again after the repair; the machine is Ready only when it passes"
    return True, ""


def _only_b2(state: dict):
    rep = node(state, "gpu-node-07")["hw"]["replaced"]
    if rep != ["DIMM_B2"]:
        return False, f"parts replaced: {', '.join(rep) or 'none'}; only the failed DIMM_B2 should be swapped"
    return True, ""


LABS.register(
    "bm-memory-test-failure",
    title="gpu-node-07 Fails the Memory Test: Do Not Deploy It",
    ticket=("gpu-node-07 finished commissioning but its hardware test run failed (Failed testing). It is the next node to go into the "
            "training pool, so it must not be deployed or have its failure overridden. Find which module failed from the BMC event log "
            f"(admin / `{VAULT_ADMIN}`, BMC 10.20.0.107), record it, get DC-Ops to replace only that module, and return the node to Ready "
            "with a clean memory test."),
    setup=_mem_setup,
    tasks=[
        ("diagnose", "gpu-node-07 was marked Broken with a comment that names the faulty DIMM",
         "Tests tab: memtester failed. Run ipmitool ... sel list in the IPMI console to find the uncorrectable ECC DIMM, then Mark broken "
         "with a comment like `DIMM_B2 uncorrectable ECC`. (The A1 entry is only a corrected error.)", _mem_diagnosed),
        ("replace", "The faulty DIMM_B2 is replaced",
         "Machine > Hardware: open a DC-Ops work order, replace_dimm, component B2 (the machine must be Broken and powered off).", _mem_repaired),
        ("recommission", "The machine is marked fixed and commissioned again after the repair",
         "Mark fixed, then Commission: MAAS must see the new inventory before the machine can be deployed.", _mem_recommissioned),
        ("retest", "A memory test run after the repair passes and the machine is Ready",
         "Tests > Test hardware with memtester selected.", _mem_retested),
    ],
    constraints=[_only_b2, not_overridden("gpu-node-07"), untouched("gpu-node-06")],
    limitations=_LIMITS + ["memtester here fails on any module in the failed state and ignores corrected-error modules; real memtester "
                           "needs enough free RAM and only finds some faults, which is why the BMC event log is the second source."],
)


# ── bm-deploy-storage-raid ───────────────────────────────────────────────────

_NVME = {"nvme0n1", "nvme1n1", "nvme2n1", "nvme3n1"}


def _raid_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 2, "db-node-02", power_pass=VAULT_MAAS)
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 1, "db-node-01", power_pass=VAULT_MAAS)
    ready(state, m)
    P.apply_layout(m, "blank")  # the previous tenant's layout was wiped: nothing mounted, no EFI partition


def _raid_boot(state: dict):
    issues = P.storage_issues(node(state, "db-node-01"))
    if issues:
        return False, "the boot disk layout is not deployable: " + issues[0]
    return True, ""


def _raid_array(state: dict):
    cfg = node(state, "db-node-01")["storage_cfg"]
    for r in cfg["raids"]:
        if r["level"] == 10 and set(r["devices"]) == _NVME:
            return True, ""
    return False, "no RAID 10 across exactly nvme0n1, nvme1n1, nvme2n1 and nvme3n1 (keep the OS disks out of it)"


def _raid_data(state: dict):
    if not _raid_array(state)[0]:
        return False, "create the RAID 10 first"
    cfg = node(state, "db-node-01")["storage_cfg"]
    dev = cfg["mounts"].get("/data")
    r = next((x for x in cfg["raids"] if x["name"] == dev), None)
    if not r or (cfg.get("fs") or {}).get(dev) != "xfs":
        return False, "format the RAID device as xfs and mount it at /data"
    return True, ""


def _raid_deployed(state: dict):
    if not (_raid_boot(state)[0] and _raid_data(state)[0]):
        return False, "configure the boot layout, the RAID and /data before deploying"
    m = node(state, "db-node-01")
    dep = m.get("deployed") or {}
    snap = dep.get("storage") or {}
    ok = (m["status"] == "Deployed" and m.get("boot_resource") == "ubuntu/jammy" and snap.get("efi")
          and "/data" in (snap.get("mounts") or {}) and any(r["level"] == 10 for r in snap.get("raids", [])))
    if not ok:
        return False, f"db-node-01 is {m['status']}: deploy ubuntu/jammy with this storage configuration"
    return True, ""


def _raid_scope(state: dict):
    cfg = node(state, "db-node-01")["storage_cfg"]
    if cfg["boot_disk"] in {d for r in cfg["raids"] for d in r["devices"]}:
        return False, "the boot disk is a RAID member"
    return True, ""


LABS.register(
    "bm-deploy-storage-raid",
    title="db-node-01 Needs an OS Disk and a RAID 10 Data Volume Before Deploy",
    ticket=("db-node-01 (UEFI) is Ready but its storage layout was blanked by the previous tenant: deploying fails with a Curtin error. "
            "Build the layout the DBAs asked for: Ubuntu jammy on the first SSD (with its EFI partition), and /data as xfs on a RAID 10 "
            "over the four NVMe drives (nvme0n1 to nvme3n1). Then deploy ubuntu/jammy."),
    setup=_raid_setup,
    tasks=[
        ("boot", "The boot disk has a root filesystem and an EFI system partition",
         "Machine > Storage: apply the flat layout (it resets everything else, so do it before building the RAID).", _raid_boot),
        ("raid", "A RAID 10 across the four NVMe drives exists",
         "Storage > Create RAID: level 10, select nvme0n1 to nvme3n1 only.", _raid_array),
        ("data", "The RAID is formatted xfs and mounted at /data",
         "Storage: format the RAID device as xfs and mount it at /data.", _raid_data),
        ("deploy", "db-node-01 is Deployed from ubuntu/jammy with that storage layout",
         "Deploy. If it fails, the Logs tab names the Curtin error.", _raid_deployed),
    ],
    constraints=[_raid_scope, untouched("db-node-02")],
    limitations=_LIMITS + ["MAAS's built-in layouts are flat, LVM, bcache and VMFS; custom RAID is built by hand as here. Filesystem "
                           "tuning, bcache and LVM volumes are not modelled."],
)


# ── bm-deploy-bond-vlan ──────────────────────────────────────────────────────

def _bond_setup(state: dict) -> None:
    P.init_world(state)
    lacp = lambda n: {"eth0": {"port": f"sw-a1 Eth1/{n}", "mode": "lacp", "vlans": [20, 30]},  # noqa: E731
                      "eth1": {"port": f"sw-a2 Eth1/{n}", "mode": "lacp", "vlans": [20, 30]}}
    by = P.make_machine(state, 2, "store-node-02", power_pass=VAULT_MAAS, switch=lacp(22), nic_kernel="hwe-22.04")
    ready(state, by)
    bystander(by)
    m = P.make_machine(state, 1, "store-node-01", power_pass=VAULT_MAAS, switch=lacp(21), nic_kernel="hwe-22.04")
    ready(state, m)


def _bond_cfg(state: dict):
    m = node(state, "store-node-01")
    b = next((i for i in m["interfaces"] if i["name"] == "bond0"), None)
    if not b or set(b.get("bond_members", [])) != {"eth0", "eth1"}:
        return False, "no bond0 over eth0 and eth1"
    if b.get("bond_mode") != "802.3ad" or b.get("bond_lacp_rate") != "fast" or b.get("bond_xmit_hash") != "layer3+4":
        return False, ("the switch ports are in an LACP port-channel (active, fast, layer3+4 hash): bond0 must be 802.3ad, "
                       f"LACP rate fast, hash layer3+4 (now {b.get('bond_mode')}/{b.get('bond_lacp_rate')}/{b.get('bond_xmit_hash')})")
    return True, ""


def _bond_vlan(state: dict):
    if not _bond_cfg(state)[0]:
        return False, "create the bond first"
    m = node(state, "store-node-01")
    row = next((r for r in P.deployed_network(state, m) if r["ip"] == "10.30.0.21" and r["iface"] == "bond0.30"), None)
    if not row:
        return False, "no static 10.30.0.21 on a VLAN 30 interface bond0.30"
    if not row["reachable"]:
        return False, "bond0.30 would not work on this network: " + row["reason"]
    return True, ""


def _bond_deployed(state: dict):
    if not _bond_vlan(state)[0]:
        return False, "finish the bond and VLAN interface before deploying"
    m = node(state, "store-node-01")
    dep = m.get("deployed") or {}
    if m["status"] != "Deployed" or dep.get("kernel") != "hwe-22.04" or dep.get("image") != "ubuntu/jammy":
        return False, (f"store-node-01 is {m['status']}: deploy ubuntu/jammy with the hwe-22.04 kernel "
                       "(the NIC driver is not in the GA kernel)")
    return True, ""


def _bond_verified(state: dict):
    if not _bond_deployed(state)[0]:
        return False, "deploy the machine first"
    m = node(state, "store-node-01")
    after = [p for p in m.get("probes", []) if p["ip"] == "10.30.0.21" and p["seq"] > m["marks"].get("deployed", 0)]
    if not any(p["reachable"] for p in after):
        return False, "verify from MAAS that 10.30.0.21 answers (Verify network on the machine page) after the deployment"
    return True, ""


LABS.register(
    "bm-deploy-bond-vlan",
    title="store-node-01 Must Deploy With an LACP Bond and a Storage VLAN",
    ticket=("store-node-01 gets its storage network from two 25G ports (eth0, eth1) wired to a switch port-channel in LACP active mode "
            "(fast, hash layer3+4) carrying VLANs 20 and 30. Required: bond0 over eth0+eth1 in 802.3ad, a VLAN 30 interface on it with the "
            "static address 10.30.0.21 (subnet 10.30.0.0/24, not the gateway .1), Ubuntu jammy. The NIC driver (bnxt_en) needs the "
            "hwe-22.04 kernel. Deploy it and prove the storage address answers."),
    setup=_bond_setup,
    tasks=[
        ("bond", "bond0 over eth0 and eth1 uses 802.3ad, LACP rate fast, hash layer3+4",
         "Machine > Network > Create bond: members eth0 and eth1, mode 802.3ad, LACP rate fast, hash layer3+4.", _bond_cfg),
        ("vlan", "bond0.30 carries static 10.30.0.21 and would work on the switch",
         "Network: add a VLAN interface on bond0, VLAN storage (30), mode static, 10.30.0.21.", _bond_vlan),
        ("deploy", "store-node-01 is Deployed from ubuntu/jammy with the hwe-22.04 kernel",
         "Deploy with kernel hwe-22.04. Network settings cannot be changed on a deployed machine: release first if you must.", _bond_deployed),
        ("verify", "The storage address answers a check from MAAS after deployment",
         "On the deployed machine page press Verify network (ping 10.30.0.21).", _bond_verified),
    ],
    constraints=[untouched("store-node-02")],
    limitations=_LIMITS + ["The switch is a fixed model (port mode and allowed VLANs per member); only the bond mode/port-channel match, "
                           "VLAN carriage, address range and kernel/driver pairing are checked. LACP timers, MTU and routing are not."],
)


# ── bm-release-secure-erase ──────────────────────────────────────────────────

def _erase_setup(state: dict) -> None:
    P.init_world(state)
    state["maas"]["resource_pools"].append({"name": "tenant-x", "description": "Tenant X", "machine_count": 1})
    y = P.make_machine(state, 2, "tenant-y-01", power_pass=VAULT_MAAS, pool="default")
    deployed(state, y, owner="tenant-y")
    y["tenant_data"], y["locked"] = "tenant-y", True
    bystander(y)
    x = P.make_machine(state, 1, "tenant-x-01", power_pass=VAULT_MAAS, pool="tenant-x")
    deployed(state, x, owner="tenant-x")
    x["tenant_data"], x["locked"] = "tenant-x", True  # change-freeze lock set when the contract ended


def _erase_released(state: dict):
    m = node(state, "tenant-x-01")
    if m["status"] != "Ready":
        return False, f"tenant-x-01 is {m['status']}: it is locked, so unlock it and then release it"
    return True, ""


def _erase_secure(state: dict):
    if not _erase_released(state)[0]:
        return False, "release the machine first"
    m = node(state, "tenant-x-01")
    modes = {d.get("wiped") for d in m["hw"]["disks"]}
    if modes != {"secure"} or m.get("tenant_data"):
        return False, ("tenant X's data is still on the disks: they were " + ("not erased" if modes == {None} else
                       f"erased with {', '.join(sorted(str(x) for x in modes))}") + "; the contract requires a secure erase")
    return True, ""


def _erase_policy(state: dict):
    s = state["maas"]["settings"]
    if not s.get("enable_disk_erasing_on_release") or not s.get("disk_erase_with_secure_erase"):
        return False, "MAAS does not yet enforce secure erase on every release (Settings > Storage)"
    return True, ""


def _erase_recycled(state: dict):
    if not _erase_secure(state)[0]:
        return False, "release and securely erase the machine first"
    m = node(state, "tenant-x-01")
    if m["pool"] != "default" or m["owner"] or m["power"] != "off":
        return False, "return the node to the default pool, unowned and powered off, for the next tenant"
    return True, ""


LABS.register(
    "bm-release-secure-erase",
    title="Offboard Tenant X: Release the Node With a Secure Erase",
    ticket=("Tenant X's contract ended. tenant-x-01 is Deployed, owned by tenant-x and locked (change freeze). Its data must be securely erased "
            "(quick erase only wipes the first and last MiB and is not acceptable) before the node returns to the default pool. Also make "
            "MAAS enforce secure erase on every future release. tenant-y-01 is another customer's live machine: leave it alone."),
    setup=_erase_setup,
    tasks=[
        ("release", "tenant-x-01 is released and back to Ready",
         "A locked machine cannot be released: Configuration > Unlock, then Release.", _erase_released),
        ("erase", "Every disk of tenant-x-01 was securely erased",
         "Release with Erase disks and Use secure erase ticked (or enforce it in Settings first).", _erase_secure),
        ("policy", "MAAS enforces secure erase on release",
         "Settings > Storage: enable erasing on release and choose secure erase.", _erase_policy),
        ("recycle", "tenant-x-01 is in the default pool, unowned and powered off",
         "Set the pool to default.", _erase_recycled),
    ],
    constraints=[untouched("tenant-y-01")],
    limitations=_LIMITS + ["Erase takes seconds; whether a real SSD or NVMe supports ATA/NVMe secure erase is not modelled (MAAS falls "
                           "back to a full overwrite on drives that do not)."],
)


# ── bm-thermal-fan-burnin ────────────────────────────────────────────────────

def _fan_setup(state: dict) -> None:
    P.init_world(state)
    for i, name in ((1, "burnin-01"), (2, "burnin-02")):
        m = P.make_machine(state, i, name, power_pass=VAULT_MAAS)
        deployed(state, m, owner="admin")
        bystander(m)
    m = P.make_machine(state, 3, "burnin-03", power_pass=VAULT_MAAS)
    next(f for f in m["hw"]["fans"] if f["id"] == "FAN3").update(status="failed", rpm=0)
    seed_fan_sel(m, "FAN3")
    ready(state, m)
    plan = P.plan_test(m, list(P.DEFAULT_TESTS))
    _failed_test(m, plan["results"])


def _fan_diag(state: dict):
    c = (node(state, "burnin-03")["marks"].get("broken_comment") or "").lower().replace(" ", "")
    if "fan3" not in c:
        return False, "mark burnin-03 Broken with a comment that names the failed fan (sdr type Fan shows it)"
    return True, ""


def _fan_repaired(state: dict):
    m = node(state, "burnin-03")
    if any(f["status"] != "ok" for f in m["hw"]["fans"]) or "FAN3" not in m["hw"]["replaced"]:
        return False, "FAN3 has not been replaced: a DC-Ops work order on the Broken, powered-off machine"
    return True, ""


def _fan_sel(state: dict):
    if not _fan_repaired(state)[0]:
        return False, "replace the fan first"
    m = node(state, "burnin-03")
    if P.critical_sel(m) or m["marks"].get("sel_cleared", 0) <= m["marks"].get("repaired", 0):
        return False, ("clear the BMC event log after the repair (ipmitool ... sel clear); clearing it before the fix "
                       "only makes the failed fan assert again")
    return True, ""


def _fan_retest(state: dict):
    if not _fan_sel(state)[0]:
        return False, "repair the fan and clear the stale critical events first"
    m = node(state, "burnin-03")
    lt = m["marks"].get("last_test") or {}
    if m["status"] != "Ready" or not lt.get("ok") or "stress-ng-cpu-short" not in lt.get("tests", []) or not lt.get("after_repair"):
        return False, "re-run the CPU stress test after the repair: it must pass and leave the machine Ready"
    return True, ""


def _fan_only(state: dict):
    rep = node(state, "burnin-03")["hw"]["replaced"]
    if rep != ["FAN3"]:
        return False, f"parts replaced: {', '.join(rep) or 'none'}; only FAN3 failed"
    return True, ""


LABS.register(
    "bm-thermal-fan-burnin",
    title="burnin-03 Throttles Under Stress: Respond to the Fan Alert",
    ticket=("burnin-03's CPU stress test failed with thermal throttling and the BMC logged a fan alarm. burnin-01 and burnin-02 are "
            "Deployed in the same rack and must keep running. Identify the failed fan from the BMC (admin / "
            f"`{VAULT_ADMIN}`, BMC 10.20.0.103), take the node out of service as Broken, get the fan replaced, clear the stale "
            "event log only after the repair, and prove the node holds temperature under stress before it returns to Ready."),
    setup=_fan_setup,
    tasks=[
        ("diagnose", "burnin-03 was marked Broken with a comment naming the failed fan",
         "IPMI console: ipmitool -I lanplus -H 10.20.0.103 -U admin -P <password> -L OPERATOR sdr type Fan (and sel list). Then Mark broken with a comment like `FAN3 failed`.", _fan_diag),
        ("replace", "FAN3 is replaced (and nothing else)",
         "Machine > Hardware: DC-Ops work order, replace_fan, FAN3. The machine must be Broken and powered off.", _fan_repaired),
        ("sel", "The BMC event log has no critical entries, cleared after the repair",
         "ipmitool ... sel clear (needs OPERATOR). Before the fan is replaced the alarm just asserts again.", _fan_sel),
        ("retest", "The CPU stress test passes after the repair and burnin-03 is Ready",
         "Mark fixed, then Tests > Test hardware with stress-ng-cpu-short.", _fan_retest),
    ],
    constraints=[_fan_only, not_overridden("burnin-03"), untouched("burnin-01", "burnin-02")],
    limitations=_LIMITS + ["Temperatures come from a simple formula (inlet + 16 C idle, +14 C per failed fan, +38 C under load, throttle at 90 C), "
                           "not a thermal simulation."],
)
