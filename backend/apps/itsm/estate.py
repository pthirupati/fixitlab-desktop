"""The company's physical estate: sites, rooms, rows, racks and what is mounted in them.

Every name, address and serial here is invented and computed, so two reads give the same records. The machines the
consoles hold are added by ``inventory``; this module adds the rest of the fleet around them and gives a rack
position to any physical machine a console holds without one.
"""

from __future__ import annotations

SITES = [
    {"id": "dc1", "name": "DC1 primary datacenter"},
    {"id": "dr", "name": "DR site"},
    {"id": "edge1", "name": "Edge colocation"},
]

RACK_UNITS = 42
# Site -> second octet of its server network; its out-of-band network is the next one.
_NET = {"dc1": 100, "dr": 110, "edge1": 120}

# name code -> (kind, height, owner, role, environment, [(vendor, model, cpu, memory GB, os)], services)
PROFILES = {
    "app": ("server", 1, "Linux", "Application server", "production",
            [("Dell", "PowerEdge R660", 64, 512, "RHEL 9"), ("HPE", "ProLiant DL360 Gen11", 64, 512, "RHEL 9"),
             ("Lenovo", "ThinkSystem SR630 V3", 48, 256, "Ubuntu 22.04")], ["sshd", "nginx", "app"]),
    "k8s": ("server", 1, "Platform", "Container worker", "production",
            [("Dell", "PowerEdge R660", 96, 768, "Ubuntu 22.04"), ("Supermicro", "SYS-121C-TN10R", 96, 768, "Ubuntu 22.04")],
            ["sshd", "containerd", "kubelet"]),
    "kvm": ("hypervisor", 2, "Virtualization", "KVM hypervisor", "production",
            [("HPE", "ProLiant DL380 Gen11", 96, 1024, "RHEL 9"), ("Dell", "PowerEdge R760", 96, 1024, "RHEL 9")],
            ["sshd", "libvirtd"]),
    "db": ("server", 2, "Database", "Database server", "production",
           [("Dell", "PowerEdge R760", 64, 1024, "RHEL 9"), ("Lenovo", "ThinkSystem SR650 V3", 64, 1024, "RHEL 9")],
           ["sshd", "postgresql"]),
    "bat": ("server", 1, "Application", "Batch and CI runner", "staging",
            [("Supermicro", "SYS-121C-TN10R", 48, 256, "Ubuntu 22.04")], ["sshd", "ci-runner"]),
    "obs": ("server", 1, "Monitoring", "Metrics and log server", "production",
            [("HPE", "ProLiant DL360 Gen11", 48, 384, "Ubuntu 22.04")], ["sshd", "prometheus", "loki"]),
    "nv": ("gpu_server", 8, "AI Platform", "NVIDIA GPU server (8x H100)", "production",
           [("NVIDIA", "DGX H100", 112, 2048, "Ubuntu 22.04"), ("Dell", "PowerEdge XE9680 (8x H200)", 104, 2048, "Ubuntu 22.04"),
            ("Supermicro", "AS-8125GS (8x H100)", 128, 1536, "Ubuntu 22.04")],
           ["sshd", "nvidia-fabricmanager", "dcgm", "slurmd"]),
    "amd": ("gpu_server", 8, "AI Platform", "AMD GPU server (8x MI300X)", "production",
            [("AMD", "Instinct MI300X server", 128, 2304, "Ubuntu 22.04"), ("Dell", "PowerEdge XE9680 (8x MI300X)", 112, 2048, "Ubuntu 22.04")],
            ["sshd", "amd-metrics-exporter", "slurmd"]),
    "san": ("storage", 4, "Storage", "Storage controller shelf", "production",
            [("NetApp", "AFF A800", 48, 1280, "ONTAP 9.14.1"), ("Dell", "PowerStore 5200T", 64, 1152, "PowerStoreOS 3.6"),
             ("NetApp", "AFF A400", 40, 256, "ONTAP 9.14.1")], ["nfs", "iscsi"]),
    "obj": ("storage", 2, "Storage", "Object and NAS node", "production",
            [("Dell", "PowerScale F600", 32, 256, "OneFS 9.7")], ["nfs", "s3"]),
    "bkp": ("backup", 2, "Backup", "Backup media agent", "production",
            [("Dell", "PowerEdge R760xd", 48, 256, "RHEL 9"), ("HPE", "ProLiant DL380 Gen11", 48, 256, "Windows Server 2022")],
            ["commvault-media-agent"]),
    "leaf": ("switch", 1, "Network", "Top-of-rack leaf switch", "production",
             [("Arista", "7050CX3-32S", 4, 16, "EOS 4.31"), ("Cisco", "Nexus 93180YC-FX3", 6, 24, "NX-OS 10.3")], []),
    "oob": ("switch", 1, "Network", "Out-of-band management switch", "production",
            [("Dell", "PowerSwitch N3248TE-ON", 4, 8, "OS10")], []),
    "spine": ("switch", 2, "Network", "Spine switch", "production", [("Arista", "7800R3", 8, 64, "EOS 4.31")], []),
    "fw": ("firewall", 1, "Security", "Perimeter firewall", "production", [("Palo Alto", "PA-5440", 32, 128, "PAN-OS 11.1")], []),
    "lb": ("load_balancer", 1, "Network", "Load balancer", "production", [("F5", "BIG-IP i5800", 16, 96, "TMOS 17.1")], []),
    "rtr": ("router", 2, "Network", "Edge router", "production", [("Juniper", "MX204", 8, 64, "Junos 23.2")], []),
}

# (site, room, row letter, racks in the row, what each rack holds, name code -> count)
_LAYOUT = [
    *[("dc1", "Data Hall B", row, 6, {"app": 8, "k8s": 4, "kvm": 2, "db": 1, "bat": 2, "obs": 1}) for row in "ABCD"],
    ("dc1", "Data Hall C", "A", 5, {"nv": 4}),
    ("dc1", "Data Hall C", "B", 4, {"amd": 4}),
    ("dc1", "Storage Room", "A", 4, {"san": 6, "obj": 4}),
    ("dc1", "Storage Room", "B", 2, {"bkp": 8}),
    ("dc1", "Network Room", "A", 2, {"spine": 4, "fw": 2, "lb": 2, "rtr": 2}),
    ("dr", "DR Hall 1", "A", 6, {"app": 8, "kvm": 3, "db": 2}),
    ("dr", "DR Hall 1", "B", 2, {"san": 4, "bkp": 4}),
    ("dr", "DR Hall 1", "C", 1, {"spine": 2, "fw": 2, "lb": 2, "rtr": 2}),
    ("edge1", "Cage 1", "A", 3, {"app": 6, "fw": 1, "lb": 1}),
]


def _room_code(room: str) -> str:
    return {"Data Hall B": "B", "Data Hall C": "C", "Storage Room": "S", "Network Room": "N", "DR Hall 1": "H",
            "Cage 1": "E", "Systems Room": "Y"}[room]


class Racks:
    """Free units per rack, and the racks and PDUs made as the fleet is laid out."""

    def __init__(self):
        self.count = 0
        self._spill: list[dict] = []

    def new(self, reg, site: str, room: str, row: str, number: int) -> dict:
        self.count += 1
        rack = f"{site.upper()}-{_room_code(room)}{row}{number:02d}"
        record = {"site": site, "room": room, "row": row, "rack": rack, "index": self.count, "next_u": 1,
                  "top": RACK_UNITS}
        for feed in "AB":
            reg.add(f"pdu-{rack.lower()}-{feed.lower()}", "pdu", "estate", site=site, physical=True,
                    owner="Datacenter Operations", role=f"Rack PDU, feed {feed}", vendor="APC", model="AP8959EU3",
                    location={"room": room, "row": row, "rack": rack, "u": None, "height": 0},
                    mgmt_ip=self.address(site, record["index"], 240 + "AB".index(feed), oob=True))
        return record

    @staticmethod
    def address(site: str, index: int, last: int, oob: bool = False) -> str:
        return f"10.{_NET[site] + (1 if oob else 0)}.{index}.{last}"

    def mount(self, reg, rack: dict, code: str, name: str, u: int, **extra) -> str:
        kind, height, owner, role, env, models, services = PROFILES[code]
        vendor, model, cpu, memory, os = models[(rack["index"] + u) % len(models)]
        lifecycle = "spare" if (rack["index"] * 7 + u) % 41 == 0 and kind == "server" else "in service"
        return reg.add(
            name, kind, "estate", site=rack["site"], physical=True, owner=owner, role=role, environment="dr" if rack["site"] == "dr" else env,
            vendor=vendor, model=model, cores=cpu, memory_gb=memory, os=os, services=list(services), lifecycle=lifecycle,
            ip=self.address(rack["site"], rack["index"], 10 + u), mgmt_ip=self.address(rack["site"], rack["index"], 10 + u, oob=True),
            location={"room": rack["room"], "row": rack["row"], "rack": rack["rack"], "u": u, "height": height}, **extra)

    def fleet(self, reg) -> None:
        serials: dict[tuple[str, str], int] = {}
        for site, room, row, racks, contents in _LAYOUT:
            for number in range(1, racks + 1):
                rack = self.new(reg, site, room, row, number)
                short = rack["rack"].split("-", 1)[1].lower()
                tor = self.mount(reg, rack, "leaf", f"{site}-leaf-{short}", RACK_UNITS)
                oob = self.mount(reg, rack, "oob", f"{site}-oob-{short}", RACK_UNITS - 1)
                powered = [f"pdu-{rack['rack'].lower()}-a", f"pdu-{rack['rack'].lower()}-b"]
                u = 1
                for code, count in contents.items():
                    for _ in range(count):
                        serials[site, code] = serials.get((site, code), 0) + 1
                        self.mount(reg, rack, code, f"{site}-{code}-{serials[site, code]:03d}", u,
                                   depends_on=[tor], powered_by=powered, managed_via=oob)
                        u += PROFILES[code][1]

    def place(self, reg, record: dict) -> None:
        """A rack position for a physical machine that a console holds but gives no position for."""
        height = {"gpu_server": 8, "storage": 4, "backup": 2, "tape": 4}.get(record["kind"], 2)
        site = record.get("site") or "dc1"
        rack = next((r for r in self._spill if r["site"] == site and r["next_u"] + height - 1 <= r["top"]), None)
        if rack is None:
            rack = self.new(reg, site, "Systems Room", "A", 1 + sum(1 for r in self._spill if r["site"] == site))
            self._spill.append(rack)
        record["location"] = {"room": rack["room"], "row": rack["row"], "rack": rack["rack"], "u": rack["next_u"],
                              "height": height}
        rack["next_u"] += height
