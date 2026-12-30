"""Change control for the simulator consoles: a destructive or service-affecting engine action is refused while the
lab's scenario requires an approved change for it. Labs that do not opt in are never affected (there is no gate to
read), and the check is a cache lookup."""

from __future__ import annotations

from functools import wraps

_POWER_OFF = {"stop_instance", "stop_vm", "deallocate_vm"}
_REBOOT = {"reboot_instance", "restart_vm", "reboot_vm", "power_cycle"}
# VMware's delete_snapshot, delete_alarm_definition and the like are housekeeping, so it names what it gates.
_EXACT = {"vmware": {"delete_vm": "delete", "remove_datastore": "delete"},
          "terraform": {"terraform_destroy": "delete"},
          "datacenter": {"power_cycle": "reboot", "raid_delete_vd": "delete"}}
_CLOUD = ("aws", "azure", "gcp", "openstack")


# The data center's BMC power control: what each mode does to the server.
_BMC_MODES = {"off": "poweroff", "reset": "reboot", "cycle": "reboot"}


def change_word(engine: str, action: str, payload: dict | None = None) -> str | None:
    """Which change-controlled word this engine action falls under, or None."""
    if engine == "datacenter" and action == "bmc_power":
        return _BMC_MODES.get(str((payload or {}).get("mode") or "on").lower())
    if engine in _EXACT:
        return _EXACT[engine].get(action)
    if engine not in _CLOUD:
        return None
    if action.startswith(("delete_", "terminate_")):
        return "delete"
    if action in _POWER_OFF:
        return "poweroff"
    return "reboot" if action in _REBOOT else None


def gated(engine: str):
    """Decorate an engine's ``apply_action(session_id, action, payload)``."""

    def decorate(function):
        @wraps(function)
        def wrapper(session_id, action, *args, **kwargs):
            payload = args[0] if args else kwargs.get("payload")
            word = change_word(engine, str(action or ""), payload)
            if word:
                from .change import blocked

                refusal = blocked(session_id, word)
                if refusal:
                    return {"ok": False, "error": refusal}
            return function(session_id, action, *args, **kwargs)

        return wrapper

    return decorate
