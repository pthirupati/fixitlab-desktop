"""NetApp labs about node boot, HA and LIF placement after a reboot (graded on the node and LIF state).

The model: a reboot of a node in an HA pair makes the partner take over, the node boots (new boot epoch, uptime restarts,
flash cache cold), and automatic giveback returns its aggregates; LIFs return home only when auto-revert is on.
"""

from __future__ import annotations

from .netapp_labs import HOST, _mount_ok, _node, _prep_nfs_access
from .netapp_storage import refresh_uptime


def _yes(cond: bool, missing: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, missing)


def _lif(s: dict, name: str = "svm-prod-data") -> dict:
    return next((l for l in s.get("network_interfaces", []) if l["name"] == name), {})


def _home(s: dict) -> bool:
    lif = _lif(s)
    return lif.get("current_node") == lif.get("home_node") and lif.get("current_port") == lif.get("home_port", "e0a")


# ── na-lif-revert-after-reboot ──────────────────────────────────────────────

def _setup_revert(state: dict) -> None:
    state["broken"] = {}
    _prep_nfs_access(state)
    lif = _lif(state)
    n1 = _node(state, "node-01")
    n1["boot_epoch"] = 2
    n1["boot_at_h"] = state.get("sim_hours", 0) - 2
    n1["cache_hit_pct"] = 40
    refresh_uptime(state, n1)
    lif.update(auto_revert=False, current_node="node-02", current_port="e0a")
    state["goal"] = {"title": "svm-prod-data stayed on node-02 after node-01's patch reboot",
                     "objective": "node-01 was rebooted for patching two hours ago and svm-prod-data never went home, so node-02 carries "
                                  "all client traffic. Move it home, make sure it comes back by itself after the next reboot, and prove that "
                                  "with a controlled reboot of node-01."}


def _validate_revert(state: dict) -> tuple[bool, str]:
    ok, why = _tasks_revert(state)[-1][2](state)
    return (ok, why)


def _tasks_revert(state: dict):
    return TASKS["na-lif-revert-after-reboot"]


# ── na-giveback-after-patch ─────────────────────────────────────────────────

def _setup_giveback(state: dict) -> None:
    state["broken"] = {}
    _prep_nfs_access(state)
    n1, n2 = _node(state, "node-01"), _node(state, "node-02")
    n2.update(state="waiting-for-giveback", taken_over_by="node-01", boot_epoch=2)
    n2["boot_at_h"] = state.get("sim_hours", 0) - 1
    refresh_uptime(state, n2)
    for lif in state["network_interfaces"]:
        lif["current_node"], lif["current_port"] = "node-01", "e0a"
    n1["cache_hit_pct"] = 91
    state["goal"] = {"title": "HA is degraded: node-02 booted after patching and nobody gave it back",
                     "objective": "node-02 finished its patch reboot an hour ago and waits for giveback while node-01 carries both nodes' "
                                  "LIFs and aggregates. Restore a normal HA pair without rebooting node-01 (its customers are mid-batch)."}


def _validate_giveback(state: dict) -> tuple[bool, str]:
    return TASKS["na-giveback-after-patch"][-1][2](state)


def _giveback_done(s):
    n2 = _node(s, "node-02")
    return _yes(n2.get("state") == "up" and not n2.get("taken_over_by"), "node-02 is still waiting for giveback")


def _lifs_home(s):
    bad = [l["name"] for l in s["network_interfaces"] if l["current_node"] != l["home_node"]]
    return _yes(not bad, f"LIF(s) not on their home node: {', '.join(bad)}")


TASKS = {
    "na-lif-revert-after-reboot": [
        ("revert", "Move svm-prod-data back to its home port",
         lambda s: _yes(_home(s), f"svm-prod-data is on {_lif(s).get('current_node')}:{_lif(s).get('current_port')}")),
        ("auto", "Turn auto-revert on for svm-prod-data",
         lambda s: _yes(_lif(s).get("auto_revert") is True, "auto-revert is off, so the LIF will stay on the partner after every reboot")),
        ("proof", "Prove it: reboot node-01 and see the LIF come home by itself",
         lambda s: _yes(_node(s, "node-01").get("boot_epoch", 1) >= 3 and _home(s) and _lif(s).get("auto_revert") is True and _node(s, "node-01").get("state") == "up",
                        "node-01 has not been rebooted since the fix, or the LIF is not home after it")),
    ],
    "na-giveback-after-patch": [
        ("giveback", "Give node-02's aggregates and LIFs back to it", lambda s: _giveback_done(s)),
        ("lifs", "Every LIF is on its home node", lambda s: (lambda a, b: (a[0] and b[0], a[1] or b[1]))(_giveback_done(s), _lifs_home(s))),
        ("proof", f"Prove it: {HOST} mounts vol_db_data and node-01 was not rebooted",
         lambda s: (lambda g, l, m: (g[0] and l[0] and m[0] and _node(s, "node-01").get("boot_epoch", 1) == 1,
                                     g[1] or l[1] or m[1] or "node-01 was rebooted: its customers lost their sessions"))(_giveback_done(s), _lifs_home(s), _mount_ok(s, "vol_db_data"))),
    ],
}

OUTCOMES = {
    "na-lif-revert-after-reboot": {"revert": "svm-prod-data is on its home node and port", "auto": "svm-prod-data has auto-revert on",
                                   "proof": "node-01 was rebooted after the fix and the LIF came home by itself"},
    "na-giveback-after-patch": {"giveback": "node-02 is up and no longer taken over", "lifs": "Every LIF is on its home node",
                                "proof": "app01 mounts vol_db_data and node-01 was never rebooted"},
}

BOOT_LABS = {
    "na-lif-revert-after-reboot": (_setup_revert, _validate_revert),
    "na-giveback-after-patch": (_setup_giveback, _validate_giveback),
}
