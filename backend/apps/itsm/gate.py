"""Engine-level backstop for what a scenario or lesson declares as change controlled.

The company-wide policy is applied at the doors the learner uses (the console action route and the terminal), not here:
engines are also driven by faults and by the teams that fulfil tickets."""

from __future__ import annotations

from functools import wraps

_POWER_OFF = {"stop_instance", "stop_vm", "deallocate_vm"}
_REBOOT = {"reboot_instance", "restart_vm", "reboot_vm", "power_cycle"}
# VMware's delete_snapshot, delete_alarm_definition and the like are housekeeping, so it names what it gates.
_EXACT = {"vmware": {"delete_vm": "delete", "remove_datastore": "delete"},
          "terraform": {"terraform_destroy": "delete"},
          "datacenter": {"power_cycle": "reboot", "raid_delete_vd": "delete"}}
_CLOUD = ("aws", "azure", "gcp", "openstack")


def change_word(engine: str, action: str) -> str | None:
    """Which change-controlled word this engine action falls under, or None."""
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
            word = change_word(engine, str(action or ""))
            if word:
                from .change import blocked

                refusal = blocked(session_id, word, declared_only=True)
                if refusal:
                    return {"ok": False, "error": refusal}
            return function(session_id, action, *args, **kwargs)

        return wrapper

    return decorate
