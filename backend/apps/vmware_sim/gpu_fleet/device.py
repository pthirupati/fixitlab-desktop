"""The NVIDIA device record of the node model and the per-part behaviour derived from the catalog."""
from __future__ import annotations

from .catalog import NVIDIA


def spec(g: dict) -> dict:
    return NVIDIA[g["sku"]]


def row_remapping(g: dict) -> bool:
    """Ampere and later remap rows; Volta and earlier retire pages."""
    return spec(g)["arch"] != "Volta"


def mig_table(g: dict) -> dict:
    return spec(g)["mig"] or {}


def all_links_up(S: dict) -> bool:
    return all(g["links_up"] == spec(g)["nvlinks"] for g in S["gpus"])


def set_link_down(g: dict, link: int | None) -> None:
    """One NVLink lane down (None clears it)."""
    down = [] if link is None else [link]
    g["links_down"] = down
    g["links_up"] = spec(g)["nvlinks"] - len(down)


def set_sku(S: dict, sku: str) -> None:
    """Turn the node's cards into another part, keeping whatever faults and settings are already on them."""
    new = NVIDIA[sku]
    for g in S["gpus"]:
        if g["sku"] == sku:
            continue
        if g["pl"] == NVIDIA[g["sku"]]["pl_def"]:
            g["pl"] = new["pl_def"]
        g["sku"] = sku
        g["pcie"]["gen_max"] = {"Volta": 3, "Ampere": 4, "Blackwell Ultra": 6}.get(new["arch"], 5)
        g["links_up"] = new["nvlinks"]
        g.pop("links_down", None)
    fabric = bool(new["nvswitch"])
    if "nvidia-fabricmanager" in S.get("services", {}) and S.get("nvswitch") != fabric:
        S["services"]["nvidia-fabricmanager"].update(enabled=fabric, active="active" if fabric else "inactive")
    S["nvswitch"] = fabric
