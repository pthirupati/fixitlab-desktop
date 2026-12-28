"""State of an 8 x MI300X host, as a plain JSON-able dict, and what derives from it. Everything here is modelled."""
from __future__ import annotations

from ..catalog import AMD

SKU = AMD["mi300x"]


def sku(node: dict) -> dict:
    return AMD[node.get("sku") or "mi300x"]

BDFS = ["0000:0c:00.0", "0000:22:00.0", "0000:38:00.0", "0000:5c:00.0",
        "0000:9f:00.0", "0000:af:00.0", "0000:c1:00.0", "0000:df:00.0"]


def new_node(part: str = "mi300x") -> dict:
    return {"vendor": "amd", "sku": part, "driver_loaded": True, "driver_release": "6.2", "rocm_release": "6.2",
            "kfd_groups": True, "rocm_in_path": True, "hsa_override": "",
            "gpus": [{"idx": i, "bdf": b, "present": True, "perf": "auto", "power_cap": AMD[part]["tbp_w"], "partition": "SPX",
                      "mem_partition": "NPS1", "xgmi_down": False} for i, b in enumerate(BDFS)]}


def present(node: dict) -> list[dict]:
    return [g for g in node["gpus"] if g["present"]]


def logical(node: dict) -> list[tuple[dict, int]]:
    """(physical card, partition index) for every device the tools enumerate: CPX shows 8 per MI300X."""
    return [(g, p) for g in present(node) for p in range(sku(node)["compute_partitions"][g["partition"]])]


def dmesg(node: dict) -> list[str]:
    out = ["[    8.201334] [drm] amdgpu kernel modesetting enabled."] if node["driver_loaded"] else []
    for g in node["gpus"]:
        if not g["present"]:
            out.append(f"[  912.114020] amdgpu {g['bdf']}: amdgpu: device lost from bus! (modelled)")
        elif g["xgmi_down"]:
            out.append(f"[  913.004511] amdgpu {g['bdf']}: amdgpu: xGMI link error reported (modelled)")
    return out
