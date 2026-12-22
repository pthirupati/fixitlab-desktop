"""Digital-twin hardware layer for the physical datacenter lab.

Motherboard map, RAID controller, BIOS/UEFI, and vendor BMC (iDRAC/iLO/IPMI)
facades. Kept separate from datacenter_engine.py so the facility model stays
readable while servers expose production-grade management surfaces.
"""

from __future__ import annotations

import hashlib
import time


def det_int(seed: str, mod: int = 1 << 32) -> int:
    """Process-stable integer in [0, mod). Replaces ``abs(hash(seed)) % mod``: Python salts ``hash()`` per process,
    so hash()-derived service tags / BMC IPs changed on every restart and differed between workers."""
    digest = hashlib.blake2b(f"dc|{seed}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") % mod


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ── Motherboard (interactive component map) ─────────────────────────────────

def build_motherboard(vendor: str = "Dell") -> dict:
    """Selectable motherboard components with live bus telemetry stubs."""
    v = vendor.upper()
    is_hpe = v in ("HPE", "HP")
    is_lenovo = v == "LENOVO"
    is_sm = v == "SUPERMICRO"
    is_cisco = v == "CISCO"
    if is_hpe:
        model, socket, die, raid_dev = "ProLiant Gen10 System Board", "SP5", "EPYC 7543", "Smart Array P408i"
    elif is_lenovo:
        model, socket, die, raid_dev = "ThinkSystem SR650 System Board", "LGA4677", "Xeon Gold 6338", "ThinkSystem RAID 940-8i"
    elif is_sm:
        model, socket, die, raid_dev = "X13DEG-QT Dual Socket", "LGA4677", "Xeon Gold 6430", "Broadcom 9500-8i"
    elif is_cisco:
        model, socket, die, raid_dev = "UCS C240 M6 System Board", "LGA4189", "Xeon Gold 6338", "Cisco 12G SAS RAID"
    else:
        model, socket, die, raid_dev = "PowerEdge R750 System Board", "LGA4677", "Xeon Gold 6338", "PERC H755"
    return {
        "model": model,
        "form_factor": "OCP 3.0 dual-socket",
        "pcb": {
            "width_mm": 305,
            "depth_mm": 330,
            "layers": 16,
            "color": "#1A5C1A",
            "finish": "ENIG",
        },
        "cpu_sockets": [
            {
                "id": "CPU1",
                "type": socket,
                "populated": True,
                "status": "healthy",
                "die": die,
                "tdp_w": 205,
                "temp_c": 48.2,
                "paste_applied": True,
                "heatsink": "aluminum finstack + heatpipes",
                "vrm_phases": 16,
            },
            {
                "id": "CPU2",
                "type": socket,
                "populated": True,
                "status": "healthy",
                "die": die,
                "tdp_w": 205,
                "temp_c": 51.0,
                "paste_applied": True,
                "heatsink": "aluminum finstack + heatpipes",
                "vrm_phases": 16,
            },
        ],
        "dimm_slots": [
            {
                "id": f"{ch}{n}",
                "channel": ch,
                "cpu": 1 if ch in "ABCD" else 2,
                "populated": True,
                "module": "32GB DDR5-4800 ECC RDIMM",
                "status": "healthy",
                "ecc_corrections_24h": 0,
                "clips_locked": True,
            }
            for ch in "ABCDEFGH"
            for n in (1, 2)
        ][:16],
        "pcie_slots": [
            {"id": "PCIE1", "gen": 5, "lanes": 16, "device": "NVIDIA A40", "status": "healthy", "bw_gbs": 12.4},
            {"id": "PCIE2", "gen": 4, "lanes": 8, "device": raid_dev, "status": "healthy", "bw_gbs": 3.1},
            {"id": "PCIE3", "gen": 4, "lanes": 8, "device": "ConnectX-6 25GbE", "status": "healthy", "bw_gbs": 5.2},
            {"id": "PCIE4", "gen": 3, "lanes": 8, "device": "Emulex LPe32002", "status": "healthy", "bw_gbs": 1.8},
            {"id": "PCIE5", "gen": 4, "lanes": 4, "device": None, "status": "empty", "bw_gbs": 0},
        ],
        "storage_connectors": [
            {"id": "U2-0", "type": "U.2", "gen": 4, "status": "linked"},
            {"id": "U2-1", "type": "U.2", "gen": 4, "status": "linked"},
            {"id": "U3-0", "type": "U.3", "gen": 4, "status": "linked"},
            {"id": "SAS0", "type": "MiniSAS-HD SFF-8643", "status": "linked"},
            {"id": "SLIM0", "type": "SlimSAS SFF-8654", "status": "linked"},
            {"id": "M2-1", "type": "M.2 2280", "status": "empty"},
            {"id": "E1S-0", "type": "E1.S", "status": "empty"},
            {"id": "OCP30", "type": "OCP 3.0", "status": "linked"},
        ],
        "vrm": {
            "phases_per_socket": 16,
            "controller": "Monolithic Power",
            "mosfets_per_phase": 2,
            "heatsink": "aluminum bar",
        },
        "chips": [
            {"id": "BMC", "model": "ASPEED AST2600A3", "role": "BMC", "status": "healthy"},
            {"id": "BIOS1", "model": "SPI-NOR 256Mbit", "role": "BIOS primary", "status": "healthy"},
            {"id": "BIOS2", "model": "SPI-NOR 256Mbit", "role": "BIOS backup", "status": "healthy"},
            {"id": "TPM", "model": "TCG 2.0", "role": "TPM", "status": "healthy"},
            {"id": "CLK", "model": "PCIe refclk", "role": "Clock generator", "status": "healthy"},
            {"id": "CMOS", "model": "CR2032", "role": "CMOS battery", "status": "healthy", "voltage_v": 3.05},
            {"id": "CHIPSET", "model": "C741 / IOD", "role": "Chipset / I/O die", "status": "healthy"},
        ],
        "buses": [
            {"id": "PCIe_Gen5", "util_pct": 38, "errors": 0, "color": "#00FF88", "latency_ns": 120},
            {"id": "DDR5", "util_pct": 31, "errors": 0, "color": "#0088FF", "latency_ns": 75},
            {"id": "UPI_3_0", "util_pct": 15, "errors": 0, "color": "#FF8800", "latency_ns": 40},
            {"id": "Infinity_Fabric", "util_pct": 12, "errors": 0, "color": "#FFAA00", "latency_ns": 35},
            {"id": "NVLink", "util_pct": 0, "errors": 0, "color": "#76B900", "latency_ns": 0},
            {"id": "SMBus", "util_pct": 4, "errors": 0, "color": "#888888", "latency_ns": 5000},
            {"id": "I2C", "util_pct": 3, "errors": 0, "color": "#666666", "latency_ns": 8000},
            {"id": "SPI", "util_pct": 1, "errors": 0, "color": "#AAAAAA", "latency_ns": 200},
            {"id": "LPC", "util_pct": 1, "errors": 0, "color": "#777777", "latency_ns": 1000},
            {"id": "USB3", "util_pct": 6, "errors": 0, "color": "#FF00FF", "latency_ns": 250},
            {"id": "SATA_III", "util_pct": 11, "errors": 0, "color": "#FF4444", "latency_ns": 400},
            {"id": "SAS_24G", "util_pct": 8, "errors": 0, "color": "#FF6600", "latency_ns": 180},
            {"id": "NVMe", "util_pct": 22, "errors": 0, "color": "#00CCFF", "latency_ns": 20},
        ],
        "cover_open": False,
        "maintenance_mode": False,
    }


# ── RAID ───────────────────────────────────────────────────────────────────

def build_raid(vendor: str = "Dell") -> dict:
    v = vendor.upper()
    if v in ("HPE", "HP"):
        controller = "HPE Smart Array P408i-a"
    elif v == "LENOVO":
        controller = "ThinkSystem RAID 940-8i"
    elif v == "SUPERMICRO":
        controller = "Broadcom 9500-8i"
    elif v == "CISCO":
        controller = "Cisco 12G Modular RAID"
    else:
        controller = "Dell PERC H755"
    disks = [
        {"id": "PD0", "bay": 0, "model": "Samsung PM9A3", "size_gb": 1920, "bus": "NVMe", "status": "online", "smart": "OK", "temp_c": 38, "wear_pct": 4},
        {"id": "PD1", "bay": 1, "model": "Samsung PM9A3", "size_gb": 1920, "bus": "NVMe", "status": "online", "smart": "OK", "temp_c": 39, "wear_pct": 4},
        {"id": "PD2", "bay": 2, "model": "Seagate Exos", "size_gb": 4000, "bus": "SAS", "status": "online", "smart": "OK", "temp_c": 34, "wear_pct": 12},
        {"id": "PD3", "bay": 3, "model": "Seagate Exos", "size_gb": 4000, "bus": "SAS", "status": "hotspare", "smart": "OK", "temp_c": 32, "wear_pct": 8},
    ]
    return {
        "controller": controller,
        "firmware": "51.16.0-4076",
        "cache": {"mode": "WriteBack", "bbu": "present", "bbu_charge_pct": 100, "size_mb": 8192},
        "physical_disks": disks,
        "virtual_disks": [
            {
                "id": "VD0",
                "name": "OS",
                "raid_level": "RAID1",
                "size_gb": 1920,
                "members": ["PD0", "PD1"],
                "status": "optimal",
                "read_policy": "ReadAhead",
                "write_policy": "WriteBack",
                "stripe_kb": 64,
                "rebuild_pct": None,
            },
            {
                "id": "VD1",
                "name": "DATA",
                "raid_level": "RAID5",
                "size_gb": 8000,
                "members": ["PD2"],
                "status": "degraded",
                "read_policy": "NoReadAhead",
                "write_policy": "WriteThrough",
                "stripe_kb": 256,
                "rebuild_pct": None,
                "note": "Awaiting additional member / hotspare promote",
            },
        ],
        "operations": [],
        "patrol_read": {"enabled": True, "last_run": None, "status": "idle"},
        "consistency_check": {"enabled": True, "last_run": None, "status": "idle"},
        "foreign_config": False,
        "supported_levels": ["RAID0", "RAID1", "RAID5", "RAID6", "RAID10", "RAID50", "RAID60"],
        "hot_spares": ["PD3"],
    }


# ── BIOS / UEFI ────────────────────────────────────────────────────────────

def build_bios(vendor: str = "Dell") -> dict:
    return {
        "vendor": vendor,
        "version": "2.12.0",
        "mode": "UEFI",
        "secure_boot": True,
        "tpm": "2.0 Enabled",
        "password_set": False,
        "password": None,
        "boot_order": ["Hard Disk", "PXE Network", "USB", "CD/DVD", "Virtual Media"],
        "settings": {
            "VirtualizationTechnology": "Enabled",
            "SRIOV": "Enabled",
            "HyperThreading": "Enabled",
            "TurboBoost": "Enabled",
            "NUMA": "Enabled",
            "PowerProfile": "Performance Per Watt Optimized",
            "ThermalProfile": "Default",
            "WakeOnLAN": "Enabled",
            "PXEBoot": "Enabled",
            "FanCurve": "Optimal",
            "MemoryTiming": "Auto",
            "PCIeGeneration": "Auto",
        },
        "post_state": "idle",  # idle | posting | setup | os
        "post_log": [],
        "setup_open": False,
        "cmos_cleared": False,
        "flash_in_progress": False,
    }


# ── BMC / iDRAC / iLO ──────────────────────────────────────────────────────

def build_bmc(hostname: str, vendor: str, power_state: str = "on", *, generation: str | None = None) -> dict:
    is_hpe = vendor.upper() in ("HPE", "HP")
    is_lenovo = vendor.upper() == "LENOVO"
    is_sm = vendor.upper() == "SUPERMICRO"
    is_cisco = vendor.upper() == "CISCO"
    if generation:
        product = generation
    elif is_hpe:
        product = "iLO5"
    elif is_lenovo:
        product = "XClarity Controller"
    elif is_sm:
        product = "Supermicro IPMI"
    elif is_cisco:
        product = "Cisco IMC"
    else:
        product = "iDRAC9"
    # Normalize display aliases (iLO 5 → iLO5)
    if is_hpe and product.replace(" ", "") in ("iLO4", "iLO5", "iLO6"):
        product = product.replace(" ", "")
    chip = (
        "iLO ASIC" if is_hpe
        else "XCC ASIC" if is_lenovo
        else "Cisco IMC SoC" if is_cisco
        else "ASPEED AST2600"
    )
    fw = (
        "2.86.00" if is_hpe
        else "9.1.0" if is_lenovo
        else "4.3.2" if is_cisco
        else "6.10.30.00"
    )
    # Firmware bumps slightly per generation
    if product in ("iLO6", "iDRAC10"):
        fw = "3.00.00" if is_hpe else "7.00.00.00"
    elif product in ("iLO4", "iDRAC8"):
        fw = "2.60.00" if is_hpe else "5.10.00.00"
    on = power_state == "on"
    gens = (
        ["iLO4", "iLO5", "iLO6"] if is_hpe
        else [product] if (is_lenovo or is_sm or is_cisco)
        else ["iDRAC8", "iDRAC9", "iDRAC10"]
    )
    return {
        "product": product,
        "generations_available": gens,
        "chip": chip,
        "firmware": fw,
        "endpoint": f"https://bmc-{hostname}.mgmt.corp.local",
        "protocol": "redfish",
        "protocols_enabled": ["IPMI", "Redfish", "SNMP", "SSH", "HTTPS", "Syslog"],
        "power": "on" if on else "off",
        "network": {
            "mode": "Dedicated",
            "ipv4": f"10.90.{det_int(hostname, 200) + 10}.{(det_int(hostname, 1 << 40) // 200) % 250 + 2}",
            "netmask": "255.255.255.0",
            "gateway": "10.90.0.1",
            "vlan": 90,
            "dns": ["10.90.0.10", "10.90.0.11"],
            "ntp": "ntp.corp.local",
            "ldap": False,
            "active_directory": False,
        },
        "users": [
            {"name": "root", "role": "Administrator", "enabled": True, "mfa": False},
            {"name": "readonly", "role": "ReadOnly", "enabled": True, "mfa": False},
            {"name": "operator", "role": "Operator", "enabled": True, "mfa": True},
        ],
        "sensors": {
            "inlet_c": 22.1,
            "exhaust_c": 34.0 if on else 22.0,
            "cpu1_c": 48.2 if on else 24.0,
            "cpu2_c": 51.0 if on else 24.0,
            "dimm_c": 36.5 if on else 23.0,
            "fans_rpm": 4200 if on else 0,
            "psu1_w": 420 if on else 12,
            "psu2_w": 380 if on else 8,
            "12v": 12.01,
            "5v": 5.02,
            "3v3": 3.31,
            "chassis_intrusion": False,
        },
        "sel": [
            {"time": _now(), "severity": "info", "message": f"{product} self-test passed, sensors nominal"},
        ],
        "lifecycle_log": [
            {"time": _now(), "message": f"{product} firmware {fw} active"},
        ],
        "virtual_media": {"mounted": False, "image": None},
        "console": {"html5": True, "java_legacy": False, "kvm_active": False},
        "firmware_targets": ["BIOS", "BMC", "CPLD", "RAID", "NIC", "PSU", "Backplane"],
        "inventory": {
            "cpus": 2,
            "dimms_populated": 16,
            "drives": 4,
            "nics": 2,
            "gpus": 1,
            "psus": 2,
        },
        "diagnostics": {
            "last_run": None,
            "result": None,
            "suites": ["Memory", "CPU", "Storage", "PCIe", "Network", "Thermal", "Power", "Burn-In"],
        },
        # Web UI session — learners open the BMC IP and authenticate like real iDRAC/iLO.
        "session": {"authenticated": False, "user": None},
        "login_hint": "root / calvin",
    }


def build_inventory_record(server: dict) -> dict:
    """CMDB-style asset record for a server chassis and key FRUs."""
    vendor = server.get("vendor") or "Dell"
    sid = server.get("id") or "srv"
    tag = server.get("service_tag") or f"AT-{det_int(sid, 10_000_000):07d}"
    purchase = "2023-06-15"
    warranty_by_vendor = {
        "Dell": "ProSupport Plus",
        "HPE": "HPE Foundation Care",
        "HP": "HPE Foundation Care",
        "Lenovo": "Lenovo Premier Support",
        "Supermicro": "Supermicro Standard Warranty",
        "Cisco": "Cisco Smart Net Total Care",
        "Gigabyte": "Gigabyte Server Warranty",
        "ASUS": "ASUS Server Warranty",
        "Inspur": "Inspur Care",
        "Quanta": "QuantaCare",
        "Wiwynn": "Wiwynn Support",
        "Open Compute": "OCP Community Support",
        "NVIDIA": "NVIDIA Enterprise Support",
    }
    return {
        "asset_tag": f"FIX-{det_int(sid, 100_000):05d}",
        "serial": tag,
        "vendor": vendor,
        "model": server.get("model") or "PowerEdge R750",
        "purchase_date": purchase,
        "warranty": {
            "type": warranty_by_vendor.get(vendor, f"{vendor} Support"),
            "expires": "2027-06-15",
            "status": "active",
        },
        "firmware": {
            "bios": (server.get("bios") or {}).get("version") or server.get("firmware_version") or "2.12.0",
            "bmc": (server.get("bmc") or {}).get("firmware") or "6.10.30.00",
            "raid": (server.get("raid") or {}).get("firmware") or "51.16.0",
        },
        "lifecycle": {
            "eos": "2029-12-31",
            "eol": "2031-12-31",
            "stage": "production",
        },
        "replacement_history": server.get("inventory", {}).get("replacement_history") or [],
        "location": {
            "rack": server.get("rack"),
            "u_slot": server.get("u_slot"),
            "room": "data-hall-a",
        },
    }


def build_service_mode(vendor: str = "Dell") -> dict:
    return {
        "rails_extended": False,
        "cover_open": False,
        "air_shroud_removed": False,
        "power_cables_disconnected": False,
        "network_cables_disconnected": False,
        "cpu_removed": [],
        "heatsink_removed": [],
        "cmos_battery_ok": True,
        "tpm_present": True,
        "psu_hotswap_allowed": True,
        "notes": f"{vendor} field service checklist",
    }


def enrich_server(server: dict) -> dict:
    """Attach motherboard / RAID / BIOS / rich BMC if missing (idempotent)."""
    from apps.vmware_sim.datacenter_network_storage import enrich_cables, build_storage_stack

    vendor = server.get("vendor") or "Dell"
    hostname = server.get("hostname") or server.get("id") or "host"
    power = server.get("power_state") or "on"
    if not server.get("motherboard"):
        server["motherboard"] = build_motherboard(vendor)
    if not server.get("raid"):
        server["raid"] = build_raid(vendor)
    if not server.get("bios"):
        server["bios"] = build_bios(vendor)
    bmc = server.get("bmc") or {}
    if not bmc.get("product"):
        rich = build_bmc(hostname, vendor, power)
        # preserve existing endpoint/sel if present
        rich["endpoint"] = bmc.get("endpoint") or rich["endpoint"]
        rich["power"] = "on" if power == "on" else "off"
        if bmc.get("sel"):
            rich["sel"] = bmc["sel"]
        if bmc.get("sensors"):
            rich["sensors"].update({k: v for k, v in bmc["sensors"].items() if v is not None})
        server["bmc"] = rich
    if not server.get("inventory") or not server["inventory"].get("asset_tag"):
        prev_hist = (server.get("inventory") or {}).get("replacement_history") or []
        inv = build_inventory_record(server)
        inv["replacement_history"] = prev_hist
        server["inventory"] = inv
    if not server.get("service_mode"):
        server["service_mode"] = build_service_mode(vendor)
    # Keep motherboard cover in sync with service mode
    sm = server.get("service_mode") or {}
    mb = server.get("motherboard") or {}
    if sm.get("cover_open") and not mb.get("cover_open"):
        mb["cover_open"] = True
        mb["maintenance_mode"] = True
        server["motherboard"] = mb
    # Cables: enrich with catalog metadata
    hw = server.setdefault("hardware", {})
    if hw.get("cables"):
        hw["cables"] = enrich_cables(hw["cables"])
    if not server.get("storage_stack"):
        server["storage_stack"] = build_storage_stack(server.get("role"))
    from apps.vmware_sim.datacenter_plant_provision import densify_server_labels
    densify_server_labels(server)
    return server


def campus_rooms() -> list[dict]:
    """Full campus zones beyond the data hall (navigable room list).

    ``exits`` lists adjacent room ids for Steam-class walkable stubs (Go to …).
    """
    return [
        {"id": "campus", "name": "Campus Overview", "type": "campus", "racks": [], "zone": "exterior",
         "exits": ["security-gate", "loading-dock", "generator-yard"]},
        {"id": "security-gate", "name": "Security Gate", "type": "security", "racks": [], "zone": "exterior",
         "exits": ["campus", "reception"]},
        {"id": "reception", "name": "Reception", "type": "office", "racks": [], "zone": "building",
         "exits": ["security-gate", "staging", "noc", "soc"]},
        {"id": "noc", "name": "NOC", "type": "ops", "racks": [], "zone": "building",
         "exits": ["reception", "soc", "data-hall-a"]},
        {"id": "soc", "name": "SOC", "type": "ops", "racks": [], "zone": "building",
         "exits": ["reception", "noc"]},
        {"id": "loading-dock", "name": "Loading Dock", "type": "logistics", "racks": [], "zone": "building",
         "exits": ["campus", "warehouse", "staging", "repair"]},
        {"id": "staging", "name": "Staging Room", "type": "ops", "racks": [], "zone": "building",
         "exits": ["reception", "burn-in", "data-hall-a", "repair"]},
        {"id": "burn-in", "name": "Burn-in Room", "type": "ops", "racks": [], "zone": "building",
         "exits": ["staging", "repair", "data-hall-a"]},
        {"id": "spares", "name": "Spare Inventory", "type": "ops", "racks": [], "zone": "building",
         "exits": ["warehouse", "repair", "loading-dock"]},
        {"id": "warehouse", "name": "Parts Warehouse", "type": "ops", "racks": [], "zone": "building",
         "exits": ["spares", "loading-dock", "repair"]},
        {"id": "repair", "name": "Repair Bench", "type": "ops", "racks": [], "zone": "building",
         "exits": ["spares", "warehouse", "staging", "burn-in", "loading-dock"]},
        {"id": "data-hall-a", "name": "Data Hall A", "type": "data_hall", "aisle": "hot_cold", "racks": None, "zone": "white_space",
         "exits": ["staging", "mdf", "noc", "mechanical"]},
        {"id": "mdf", "name": "Network / MDF", "type": "network", "racks": None, "zone": "white_space",
         "exits": ["data-hall-a", "idf", "mmr"]},
        {"id": "idf", "name": "IDF Closet", "type": "network", "racks": [], "zone": "white_space",
         "exits": ["mdf", "data-hall-a"]},
        {"id": "mmr", "name": "Meet-Me Room", "type": "network", "racks": [], "zone": "white_space",
         "exits": ["mdf", "fef"]},
        {"id": "fef", "name": "Fiber Entrance", "type": "network", "racks": [], "zone": "white_space",
         "exits": ["mmr", "cable-room"]},
        {"id": "cable-room", "name": "Cable Room", "type": "network", "racks": [], "zone": "white_space",
         "exits": ["fef", "mdf"]},
        {"id": "mechanical", "name": "Mechanical / Cooling", "type": "mechanical", "racks": [], "zone": "plant",
         "exits": ["data-hall-a", "chillers", "electrical"]},
        {"id": "chillers", "name": "Chillers / Towers", "type": "mechanical", "racks": [], "zone": "exterior",
         "exits": ["mechanical", "campus"]},
        {"id": "electrical", "name": "Electrical", "type": "electrical", "racks": [], "zone": "plant",
         "exits": ["mechanical", "battery", "substation"]},
        {"id": "battery", "name": "Battery Room", "type": "electrical", "racks": [], "zone": "plant",
         "exits": ["electrical", "generator-yard"]},
        {"id": "generator-yard", "name": "Generator Yard", "type": "electrical", "racks": [], "zone": "exterior",
         "exits": ["campus", "battery", "substation"]},
        {"id": "substation", "name": "Substation / Transformers", "type": "electrical", "racks": [], "zone": "exterior",
         "exits": ["electrical", "generator-yard"]},
        {"id": "fire-suppression", "name": "Fire Suppression", "type": "safety", "racks": [], "zone": "plant",
         "exits": ["data-hall-a", "mechanical"]},
    ]


def campus_assets() -> dict:
    return {
        "generators": [
            {"id": "GEN-1", "kw": 2000, "fuel_pct": 92, "status": "standby"},
            {"id": "GEN-2", "kw": 2000, "fuel_pct": 88, "status": "standby"},
        ],
        "diesel_tanks": [
            {"id": "TANK-A", "liters": 40000, "level_pct": 78},
            {"id": "TANK-B", "liters": 40000, "level_pct": 81},
        ],
        "cooling_towers": [
            {"id": "CT-1", "status": "running", "approach_c": 4.2},
            {"id": "CT-2", "status": "running", "approach_c": 4.0},
        ],
        "chillers": [
            {"id": "CH-1", "tons": 500, "status": "running", "cop": 5.8},
            {"id": "CH-2", "tons": 500, "status": "standby", "cop": None},
        ],
        "transformers": [
            {"id": "XFMR-A", "kva": 2500, "status": "online", "load_pct": 54},
            {"id": "XFMR-B", "kva": 2500, "status": "online", "load_pct": 51},
        ],
        "battery_strings": [
            {"id": "STR-A", "chemistry": "VRLA", "cells": 40, "soc_pct": 100, "temp_c": 22.0, "status": "float"},
            {"id": "STR-B", "chemistry": "VRLA", "cells": 40, "soc_pct": 100, "temp_c": 21.8, "status": "float"},
        ],
        "loading_dock": {
            "bays": 2,
            "occupied_bays": 1,
            "queue": [
                {"id": "ASN-1042", "carrier": "Dell Logistics", "contents": "2× R760 PSU FRU", "status": "at_bay"},
                {"id": "ASN-1048", "carrier": "HPE", "contents": "DIMM kit 128GB", "status": "inbound"},
            ],
            "received_today": 3,
        },
        "spares": {
            "bins": [
                {"id": "BIN-PSU", "sku": "PSU-R760", "label": "R760 PSU FRU", "qty": 4, "min_qty": 2, "location": "A-1"},
                {"id": "BIN-DIMM", "sku": "DIMM-128GB", "label": "DIMM kit 128GB", "qty": 6, "min_qty": 2, "location": "A-2"},
                {"id": "BIN-SSD", "sku": "SSD-1.92TB", "label": "NVMe 1.92TB", "qty": 5, "min_qty": 2, "location": "B-1"},
                {"id": "BIN-DAC", "sku": "DAC-25G", "label": "25G DAC 3m", "qty": 12, "min_qty": 4, "location": "C-1"},
            ],
            "issued_today": 0,
            "quarantine": [],
            "kits_staged": [],
        },
        "parking": {"spaces": 48, "occupied": 12},
        "access": {"gate": "secured", "biometrics": "online", "cameras": 24},
        "events": [{"time": _now(), "message": "Campus plant telemetry online"}],
    }
