"""`az`, `gcloud` and `gsutil` in lab terminals: the command engines behind the Azure and Google Cloud consoles."""
from __future__ import annotations

import json
import shlex
import uuid

from apps.vmware_sim.azure_engine import VM_SIZES
from apps.vmware_sim.gcp_engine import MACHINE_TYPES

from .lw_core import CmdOut


def _session(shell, engine) -> str:
    sid = str(getattr(shell.state, "session_id", "") or "") or shell.__dict__.setdefault("_cloud_sid", f"cli-{uuid.uuid4().hex}")
    entry = engine._ensure(sid, getattr(shell.state, "scenario_slug", "") or "")
    if not entry["state"].get("cli_signed_in"):
        # The lab machine is handed over already signed in (console sign-in is a separate step there).
        engine.apply_action(sid, "login", {})
        entry = engine._load(sid)
        entry["state"]["cli_signed_in"] = True
        engine._save(sid, entry)
    return sid


def _table(rows: list[dict], columns: list[tuple[str, str]]) -> str:
    cells = [[head for head, _ in columns]] + [[str(r.get(key, "")) for _, key in columns] for r in rows]
    width = [max(len(c[i]) for c in cells) for i in range(len(columns))]
    lines = ["  ".join(v.ljust(w) for v, w in zip(c, width)).rstrip() for c in cells]
    lines.insert(1, "  ".join("-" * w for w in width))
    return "\n".join(lines)


def _flag(parts: list[str], *names: str) -> str:
    for i, tok in enumerate(parts):
        head, eq, value = tok.partition("=")
        if head in names:
            return value if eq else (parts[i + 1] if i + 1 < len(parts) else "")
    return ""


_NAMED = [("Name", "name"), ("ResourceGroup", "resource_group"), ("Location", "location")]
_APIS = [{"name": f"{n}.googleapis.com", "title": t} for n, t in (("compute", "Compute Engine API"), ("storage", "Cloud Storage API"),
         ("iam", "Identity and Access Management (IAM) API"), ("logging", "Cloud Logging API"), ("monitoring", "Cloud Monitoring API"))]


def _az_sizes() -> list[dict]:
    """The sizes the portal offers, so that the terminal and the console cannot list different ones."""
    return [{"name": n, "cores": v["vcpus"], "mem": v["ram_gb"] * 1024} for n, v in VM_SIZES.items()]


def _gce_types() -> list[dict]:
    return [{"name": n, "zone": "us-central1-a", "cpus": v["vcpus"], "mem": v["ram_gb"]} for n, v in MACHINE_TYPES.items()]


def _az_read(state: dict, words: list[str], parts: list[str]):
    """Read commands over the portal's state that the portal engine's own parser does not cover: (rows, columns)."""
    sub = state.get("subscription") or {}
    if words == ["account", "show"]:
        return [{"name": sub.get("name"), "id": sub.get("id"), "state": "Enabled", "isDefault": True,
                 "user": (state.get("session") or {}).get("user")}], [("Name", "name"), ("SubscriptionId", "id"), ("State", "state")]
    if words == ["account", "list"]:
        return [{"name": sub.get("name"), "id": sub.get("id"), "isDefault": True}], [("Name", "name"), ("SubscriptionId", "id"), ("IsDefault", "isDefault")]
    if words == ["resource", "list"]:
        kinds = (("vms", "Microsoft.Compute/virtualMachines"), ("disks", "Microsoft.Compute/disks"), ("vnets", "Microsoft.Network/virtualNetworks"),
                 ("nsgs", "Microsoft.Network/networkSecurityGroups"), ("public_ips", "Microsoft.Network/publicIPAddresses"),
                 ("load_balancers", "Microsoft.Network/loadBalancers"), ("storage_accounts", "Microsoft.Storage/storageAccounts"),
                 ("key_vaults", "Microsoft.KeyVault/vaults"))
        return [{**r, "type": kind} for key, kind in kinds for r in state.get(key) or []], _NAMED + [("Type", "type")]
    if words == ["network", "nic", "list"]:
        return [{"name": f"{v['name']}-nic", "resource_group": v.get("resource_group"), "location": v.get("location"),
                 "vm": v["name"]} for v in state.get("vms") or []], _NAMED + [("VM", "vm")]
    if words == ["network", "lb", "list"]:
        return list(state.get("load_balancers") or []), _NAMED + [("Sku", "sku"), ("FrontendIP", "frontend_ip")]
    if words == ["vm", "list-sizes"]:
        if not _flag(parts, "--location", "-l"):
            return "ERROR: the following arguments are required: --location/-l"
        return _az_sizes(), [("Name", "name"), ("NumberOfCores", "cores"), ("MemoryInMB", "mem")]
    if words == ["ad", "user", "list"]:
        return list((state.get("entra") or {}).get("users") or []), [("DisplayName", "display_name"), ("UserPrincipalName", "upn")]
    if words == ["monitor", "activity-log", "list"]:
        return list(state.get("activity_log") or []), [("Time", "time"), ("Operation", "message")]
    if words == ["monitor", "metrics", "alert", "list"]:
        return list(state.get("metric_alerts") or []), _NAMED
    if words == ["backup", "vault", "list"]:
        return list(state.get("recovery_vaults") or []), _NAMED
    return None


def _gc_read(state: dict, words: list[str], parts: list[str]):
    project = state.get("project") or {}
    account = (state.get("session") or {}).get("user") or "admin@fixitlab.io"
    if words == ["config", "list"]:
        return f"[core]\naccount = {account}\nproject = {project.get('id')}\n\nYour active configuration is: [default]"
    if words[:3] == ["config", "get-value", "project"] or words[:3] == ["config", "get", "project"]:
        return str(project.get("id"))
    if words == ["auth", "list"]:
        return f"       Credentialed Accounts\nACTIVE  ACCOUNT\n*       {account}\n\nTo set the active account, run:\n    $ gcloud config set account `ACCOUNT`"
    if words == ["projects", "list"]:
        return [{"id": project.get("id"), "name": project.get("name"), "number": "247319000000"}], [("PROJECT_ID", "id"), ("NAME", "name"), ("PROJECT_NUMBER", "number")]
    if words[:2] == ["projects", "get-iam-policy"]:
        if len(words) < 3 or words[2] != project.get("id"):
            return f"ERROR: (gcloud.projects.get-iam-policy) PERMISSION_DENIED: project {words[2] if len(words) > 2 else ''} not found"
        roles: dict[str, list[str]] = {}
        for b in state.get("iam_bindings") or []:
            roles.setdefault(b["role"], []).append(b["member"])
        return "bindings:\n" + "\n".join("- members:\n" + "".join(f"  - {m}\n" for m in ms) + f"  role: {r}" for r, ms in roles.items())
    if words == ["services", "list"]:
        return _APIS, [("NAME", "name"), ("TITLE", "title")]
    if words == ["compute", "machine-types", "list"]:
        return _gce_types(), [("NAME", "name"), ("ZONE", "zone"), ("CPUS", "cpus"), ("MEMORY_GB", "mem")]
    if words == ["compute", "backend-services", "list"]:
        rows = [{"name": lb.get("backend_service"), "protocol": lb.get("protocol"),
                 "backends": ",".join(b.get("instance_group", "") for b in lb.get("backends") or [])} for lb in state.get("http_load_balancers") or []]
        return rows, [("NAME", "name"), ("BACKENDS", "backends"), ("PROTOCOL", "protocol")]
    return None


def _fallback(state: dict, parts: list[str]) -> CmdOut | None:
    words = []
    for tok in parts[1:]:
        if tok.startswith("-"):
            break
        words.append(tok)
    found = (_az_read if parts[0] == "az" else _gc_read)(state, words, parts) if parts[0] in ("az", "gcloud") else None
    if found is None:
        return None
    if isinstance(found, str):
        return CmdOut(found, 1 if found.startswith("ERROR") else 0)
    rows, columns = found
    fmt = _flag(parts, "-o", "--output", "--format") or ("json" if parts[0] == "az" else "table")
    if fmt.startswith("json"):
        single = parts[1:3] == ["account", "show"]
        return CmdOut(json.dumps(rows[0] if single else rows, indent=2, default=str), 0)
    if not rows:
        return CmdOut("" if parts[0] == "az" else "Listed 0 items.", 0)
    return CmdOut(_table(rows, columns), 0)


def console_line(engine, session_id: str, line: str) -> dict:
    """One `az`, `gcloud` or `gsutil` line as every door answers it (the lab terminal and the console's Cloud Shell):
    the engine's parser, then the read commands over its state that the parser does not cover."""
    try:
        parts = shlex.split(line or "")
    except ValueError:
        parts = []
    if parts[:1] in (["az"], ["gcloud"]) and parts[1:2] in (["--version"], ["version"]):
        text = "azure-cli                         2.58.0" if parts[0] == "az" else "Google Cloud SDK 460.0.0"
        return {"ok": True, "rc": 0, "stdout": text, "stderr": ""}
    res = engine.run_command(session_id, line)
    if int(res.get("rc", 0 if res.get("ok") else 1)) and parts:
        entry = engine._load(session_id)
        other = _fallback(entry["state"], parts) if entry else None
        if other is not None:
            return {"ok": not other.code, "rc": other.code, "stdout": str(other), "stderr": ""}
    return res


def _run(shell, engine, parts: list[str]) -> CmdOut:
    res = console_line(engine, _session(shell, engine), shlex.join(parts))
    rc = int(res.get("rc", 0 if res.get("ok") else 1))
    out = CmdOut("\n".join(x for x in (res.get("stdout"), res.get("stderr")) if x), rc)
    shell.state.last_exit_code = rc
    return out


def azure(shell, parts: list[str]) -> CmdOut:
    from apps.vmware_sim import azure_engine

    if parts[1:2] in (["--version"], ["version"]):  # answered without opening a cloud account
        return CmdOut("azure-cli                         2.58.0", 0)
    return _run(shell, azure_engine, parts)


def gcloud(shell, parts: list[str]) -> CmdOut:
    from apps.vmware_sim import gcp_engine

    if parts[0] == "gcloud" and parts[1:2] in (["--version"], ["version"]):
        return CmdOut("Google Cloud SDK 460.0.0", 0)
    return _run(shell, gcp_engine, parts)
