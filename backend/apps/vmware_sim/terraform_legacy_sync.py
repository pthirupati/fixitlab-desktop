"""Carry modify, replace and destroy from the ungraded Terraform workspace into the cloud consoles.

Creating instances is done by `terraform_engine._mirror_apply_to_clouds`; this module does the rest: it resizes an instance
in place, removes what a plan destroys or replaces, and creates/removes buckets, storage accounts and resource groups. A
console refusal (for example a bucket that still holds objects) is returned to Terraform, which then keeps the resource.
(Graded Terraform labs use `terraform_mirror` instead.)
"""

from __future__ import annotations

from apps.labs.provisioner.simulation import company_env

_VM_TYPES = ("azurerm_linux_virtual_machine", "azurerm_windows_virtual_machine", "azurerm_virtual_machine")
_INSTANCE_TYPES = ("aws_instance", "google_compute_instance", *_VM_TYPES)
# Dependencies first: a resource group exists before what is in it, and is removed after it.
_EXTRA_ORDER = ("azurerm_resource_group", "azurerm_storage_account", "aws_s3_bucket", "google_storage_bucket")
_SESSION = "terraform-apply"


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _cloud_name(entry: dict) -> str:
    attrs = entry.get("attributes") or {}
    key = "bucket" if entry.get("type") == "aws_s3_bucket" else "name"
    return _text(attrs.get(key)) or str(entry.get("name") or "")


def _engine(rtype: str):
    from . import aws_engine, azure_engine, gcp_engine
    return {"aws": aws_engine, "azurerm": azure_engine, "google": gcp_engine}[rtype.split("_")[0]]


def _act(session_id: str, rtype: str, action: str, payload: dict) -> str:
    """Run one console action; return the refusal message, or "" on success."""
    engine = _engine(rtype)
    engine.get_state(session_id, _SESSION)
    result = engine.apply_action(session_id, action, payload)
    return "" if result.get("ok") else str(result.get("error") or "request refused")


def _remove_extra(session_id: str, entry: dict) -> str:
    rtype, name = entry.get("type"), _cloud_name(entry)
    if rtype == "aws_s3_bucket":
        if (entry.get("attributes") or {}).get("force_destroy") is True:
            from . import aws_engine
            state = aws_engine.get_state(session_id, _SESSION).get("state") or {}
            bucket = next((b for b in state.get("s3Buckets") or [] if b.get("name") == name), None)
            for obj in list((bucket or {}).get("objects") or []):
                _act(session_id, rtype, "delete_object", {"bucket": name, "key": obj.get("key")})
        error = _act(session_id, rtype, "delete_bucket", {"name": name})
    elif rtype == "google_storage_bucket":
        from . import gcp_engine
        state = gcp_engine.get_state(session_id, _SESSION).get("state") or {}
        bucket = next((b for b in state.get("buckets") or [] if b.get("name") == name), None)
        if (bucket or {}).get("objects") and (entry.get("attributes") or {}).get("force_destroy") is not True:
            return "The bucket you tried to delete is not empty (set force_destroy = true to delete it with its objects)"
        error = _act(session_id, rtype, "delete_bucket", {"name": name})
    else:
        kind = "storage_account" if rtype == "azurerm_storage_account" else "resource_group"
        error = _act(session_id, rtype, "delete_resource", {"kind": kind, "name": name})
    # Already gone (deleted by hand in the console) is what destroy wanted.
    return "" if "not found" in error.lower() or "does not exist" in error.lower() else error


@company_env.another_machine()
def destroy(session_id: str, entries: dict[str, dict]) -> dict[str, str]:
    """Remove the non-instance resources in `entries` ({address: state entry}). Returns {address: refusal}."""
    failures = {}
    rows = [(a, e) for a, e in entries.items() if e.get("type") in _EXTRA_ORDER]
    for address, entry in sorted(rows, key=lambda r: -_EXTRA_ORDER.index(r[1]["type"])):
        error = _remove_extra(session_id, entry)
        if error:
            failures[address] = error
    return failures


def create(session_id: str, entries: dict[str, dict]) -> None:
    """Make the non-instance resources in `entries` exist in their console (an existing one is left as it is)."""
    rows = [e for e in entries.values() if e.get("type") in _EXTRA_ORDER]
    for entry in sorted(rows, key=lambda e: _EXTRA_ORDER.index(e["type"])):
        rtype, name, attrs = entry["type"], _cloud_name(entry), entry.get("attributes") or {}
        if rtype == "azurerm_resource_group":
            _act(session_id, rtype, "create_resource_group", {"name": name, "location": _text(attrs.get("location"))})
        elif rtype == "azurerm_storage_account":
            _act(session_id, rtype, "create_storage_account", {
                "name": name, "resource_group": _text(attrs.get("resource_group_name")), "location": _text(attrs.get("location"))})
        else:
            _act(session_id, rtype, "create_bucket", {"name": name, "location": _text(attrs.get("location"))})


def resize(session_id: str, entries: dict[str, dict]) -> dict[str, str]:
    """Give each instance in `entries` the size written in the configuration. Returns {address: refusal}."""
    failures = {}
    for address, entry in entries.items():
        rtype, label, attrs = entry.get("type"), str(entry.get("name") or ""), entry.get("attributes") or {}
        if rtype == "aws_instance" and _text(attrs.get("instance_type")):
            host = label if label != "web" else "web-server"
            error = _act(session_id, rtype, "modify_instance_type", {"instance_id": host, "type": attrs["instance_type"]})
        elif rtype in _VM_TYPES and _text(attrs.get("size")):
            error = _act(session_id, rtype, "resize_vm", {"name": label, "size": attrs["size"]})
        elif rtype == "google_compute_instance" and _text(attrs.get("machine_type")):
            error = _act(session_id, rtype, "set_machine_type", {
                "name": label, "machine_type": attrs["machine_type"], "allow_stopping_for_update": True})
        else:
            continue
        if error:
            failures[address] = error
    return failures


def removed(plan: dict, prior: dict) -> dict[str, dict]:
    """State entries the plan destroys, including the old half of a replacement."""
    resources = (prior or {}).get("resources") or {}
    return {a["address"]: resources[a["address"]] for a in plan.get("actions") or []
            if a.get("action") in ("destroy", "replace") and a.get("address") in resources}


def touched(plan: dict, new_state: dict) -> dict[str, dict]:
    """State entries the plan creates, replaces or updates."""
    resources = (new_state or {}).get("resources") or {}
    return {a["address"]: resources[a["address"]] for a in plan.get("actions") or []
            if a.get("action") in ("create", "replace", "update") and a.get("address") in resources}


def error_output(failures: dict[str, str]) -> str:
    return "".join(f"\nError: {message}\n\n  with {address}\n" for address, message in failures.items())


def instances(entries: dict[str, dict]) -> list[dict]:
    return [{"type": e["type"], "name": e.get("name")} for e in entries.values() if e.get("type") in _INSTANCE_TYPES]
