"""`az servicebus` and `az eventgrid topic`: namespaces, queues, topics. Messages themselves are not sent."""
from __future__ import annotations

import re

SKUS = ("Basic", "Standard", "Premium")


def _no(msg: str, rc: int = 1) -> dict:
    return {"ok": False, "rc": rc, "error": msg, "stdout": "", "stderr": f"ERROR: {msg}"}


def _ok(text: str) -> dict:
    return {"ok": True, "rc": 0, "stdout": text, "stderr": "", "message": text}


def _missing(opts: dict, *names: str) -> str:
    gone = [n for n in names if not opts.get(n)]
    return ("the following arguments are required: " + ", ".join("--" + n.replace("_", "-") for n in gone)) if gone else ""


def writes(words: list[str]) -> bool:
    return bool(words) and words[-1] in ("create", "delete")


def run(state: dict, words: list[str], opts: dict) -> tuple[dict, bool]:
    """(result, whether the state changed)."""
    from .azure_engine import _az_table

    command = " ".join(words)
    if command not in ("servicebus namespace create", "servicebus namespace list", "servicebus namespace show",
                       "servicebus namespace delete", "servicebus queue create", "servicebus queue list",
                       "servicebus queue delete", "servicebus topic create", "servicebus topic list",
                       "servicebus topic delete", "eventgrid topic create", "eventgrid topic list",
                       "eventgrid topic delete"):
        return _no(f"'{command}' is not an az command in this lab.", 2), False
    group, kind, verb = words
    if not opts.get("resource_group") and not (kind == "namespace" and verb == "list") and not (group == "eventgrid" and verb == "list"):
        return _no("the following arguments are required: --resource-group/-g", 2), False
    rg = opts.get("resource_group")
    if rg and not any(g.get("name") == rg for g in state.get("resource_groups") or []):
        return _no(f"(ResourceGroupNotFound) Resource group '{rg}' could not be found."), False
    name = opts.get("name") or ""
    key = "servicebus_namespaces" if kind == "namespace" else "eventgrid_topics" if group == "eventgrid" else ""
    if key:
        rows = state.get(key) or []
        if verb == "list":
            shown = [r for r in rows if not rg or r["resource_group"] == rg]
            return _ok(_az_table(["Name", "ResourceGroup", "Location", "Sku"],
                                 [[r["name"], r["resource_group"], r["location"], r.get("sku", "")] for r in shown])), False
        if not name:
            return _no("the following arguments are required: --name/-n", 2), False
        row = next((r for r in rows if r["name"] == name and r["resource_group"] == rg), None)
        if verb == "create":
            if group == "servicebus":
                sku = opts.get("sku") or "Standard"
                if sku not in SKUS:
                    return _no(f"argument --sku: invalid choice: '{sku}' (choose from 'Basic', 'Standard', 'Premium')", 2), False
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{4,48}[A-Za-z0-9]", name):
                    return _no("(BadRequest) The specified service namespace is invalid."), False
            else:
                sku = ""
                if not opts.get("location"):
                    return _no("the following arguments are required: --location/-l", 2), False
            if any(r["name"] == name and r["resource_group"] != rg for r in rows):
                return _no("(Conflict) The specified name is not available."), False
            location = opts.get("location") or next(g.get("location", "eastus") for g in state["resource_groups"] if g["name"] == rg)
            if row is None:
                row = {"name": name, "resource_group": rg, "location": location, "queues": [], "topics": []}
                state.setdefault(key, []).append(row)
            row["sku"] = sku
            return _ok(f"{name} provisioningState: Succeeded"), True
        if row is None:
            return _no(f"(ResourceNotFound) The Resource '{name}' under resource group '{rg}' was not found."), False
        if verb == "show":
            return _ok(f"name: {name}\nsku: {row.get('sku')}\nlocation: {row['location']}\nprovisioningState: Succeeded"), False
        state[key] = [r for r in rows if r is not row]
        return _ok(""), True
    missing = _missing(opts, "namespace_name", *(() if verb == "list" else ("name",)))
    if missing:
        return _no(missing.replace("--name", "--name/-n"), 2), False
    ns = next((r for r in state.get("servicebus_namespaces") or []
               if r["name"] == opts["namespace_name"] and r["resource_group"] == rg), None)
    if ns is None:
        return _no(f"(ResourceNotFound) Namespace '{opts['namespace_name']}' does not exist."), False
    items = ns[kind + "s"]
    if verb == "list":
        return _ok(_az_table(["Name", "Status"], [[i, "Active"] for i in items])), False
    if verb == "create":
        if kind == "topic" and ns["sku"] == "Basic":
            return _no("(MessagingGatewayBadRequest) SubCode=40000. Cannot operate on type Topic because the namespace "
                       f"'{ns['name']}' is using 'Basic' tier."), False
        if name not in items:
            items.append(name)
        return _ok(f"{name} status: Active"), True
    if name not in items:
        return _no(f"(ResourceNotFound) The {kind} '{name}' was not found."), False
    items.remove(name)
    return _ok(""), True
