"""ONTAP NVMe over Fabrics (`vserver nvme ...`) and multi-admin verification (`security multi-admin-verify ...`).

NVMe: the service, namespaces, subsystems, host NQNs and the namespace map are kept; no I/O is simulated. MAV: a
protected delete files a request, another administrator of the approval group approves it (`login-as` switches the
signed-in user in this lab), and the requester runs the command again. Changing MAV itself is protected too.
"""
from __future__ import annotations

import re

# Console and CLI actions -> the ONTAP operation a MAV rule names.
OPERATIONS = {"delete_volume": "volume delete", "delete_snapshot": "volume snapshot delete",
              "delete_snapmirror": "snapmirror delete", "mav_disable": "security multi-admin-verify modify",
              "mav_delete_rule": "security multi-admin-verify rule delete"}


def _cfg(state: dict) -> dict:
    return state.setdefault("mav", {"enabled": False, "required": 1, "groups": [], "rules": [], "requests": []})


def gate(state: dict, action: str, payload: dict) -> str | None:
    """None when `action` may run now, else the refusal. Files the request the first time."""
    mav = state.get("mav") or {}
    operation = OPERATIONS.get(action)
    if not mav.get("enabled") or not operation:
        return None
    if action not in ("mav_disable", "mav_delete_rule") and operation not in mav.get("rules", []):
        return None
    detail = " ".join(f"-{k} {v}" for k, v in sorted(payload.items()) if v not in (None, ""))
    user = (state.get("session") or {}).get("user") or "admin"
    for req in mav["requests"]:
        if req["operation"] == operation and req["query"] == detail and req["state"] == "approved":
            req["state"] = "executed"
            return None
    req = next((r for r in mav["requests"] if r["operation"] == operation and r["query"] == detail
                and r["state"] == "pending"), None)
    if req is None:
        req = {"index": len(mav["requests"]) + 1, "operation": operation, "query": detail, "state": "pending",
               "requested_by": user, "approved_by": []}
        mav["requests"].append(req)
    return (f"This operation requires multi-admin verification (request index {req['index']}). "
            "Another administrator of the approval group must approve it with "
            f"\"security multi-admin-verify request approve -index {req['index']}\"; then run the command again.")


def _no(msg: str) -> dict:
    return {"ok": False, "error": msg}


def apply(state: dict, action: str, payload: dict) -> dict | None:
    """The state changes of both features. None when `action` belongs to neither."""
    if action.startswith("mav_"):
        return _mav(state, action, payload)
    if action.startswith("nvme_"):
        return _nvme(state, action, payload)
    return None


def _mav(state: dict, action: str, p: dict) -> dict:
    mav = _cfg(state)
    user = (state.get("session") or {}).get("user") or "admin"
    if action == "mav_group":
        approvers = [a.strip() for a in str(p.get("approvers") or "").split(",") if a.strip()]
        if not p.get("name") or not approvers:
            return _no('Missing required parameter "-name" or "-approvers".')
        known = {l.get("name") for l in state.get("logins") or []}
        unknown = [a for a in approvers if known and a not in known]
        if unknown:
            return _no(f"User \"{unknown[0]}\" does not exist.")
        if any(g["name"] == p["name"] for g in mav["groups"]):
            return _no("duplicate entry")
        mav["groups"].append({"name": p["name"], "approvers": approvers})
        return {"ok": True, "message": f"Approval group {p['name']} created"}
    if action == "mav_enable":
        group = next((g for g in mav["groups"] if g["name"] == p.get("group")), None)
        try:
            required = int(p.get("required") or 1)
        except ValueError:
            required = 0
        if group is None:
            return _no("Missing or unknown approval group: create one with \"security multi-admin-verify approval-group create\".")
        if required < 1 or len(group["approvers"]) <= required:
            return _no("The approval group needs more approvers than the number of required approvers.")
        mav.update(enabled=True, required=required, group=group["name"])
        return {"ok": True, "message": "Multi-admin verification is enabled"}
    if action == "mav_disable":
        mav["enabled"] = False
        return {"ok": True, "message": "Multi-admin verification is disabled"}
    if action == "mav_add_rule":
        operation = str(p.get("operation") or "")
        if operation not in OPERATIONS.values():
            return _no(f"\"{operation}\" is not a command this lab can protect: "
                       + ", ".join(sorted(OPERATIONS.values())[1:]))
        if operation in mav["rules"]:
            return _no("duplicate entry")
        mav["rules"].append(operation)
        return {"ok": True, "message": f"Rule for \"{operation}\" created"}
    if action == "mav_delete_rule":
        if p.get("operation") not in mav["rules"]:
            return _no("entry doesn't exist")
        mav["rules"].remove(p["operation"])
        return {"ok": True, "message": "Rule deleted"}
    if action in ("mav_approve", "mav_veto"):
        req = next((r for r in mav["requests"] if str(r["index"]) == str(p.get("index"))), None)
        if req is None or req["state"] != "pending":
            return _no("There is no pending request with that index.")
        group = next((g for g in mav["groups"] if g["name"] == mav.get("group")), {"approvers": []})
        if user == req["requested_by"]:
            return _no("A requester cannot approve or veto their own request.")
        if user not in group["approvers"]:
            return _no(f"User \"{user}\" is not an approver of this request.")
        if action == "mav_veto":
            req["state"] = "vetoed"
            return {"ok": True, "message": f"Request {req['index']} vetoed"}
        if user not in req["approved_by"]:
            req["approved_by"].append(user)
        if len(req["approved_by"]) >= mav["required"]:
            req["state"] = "approved"
        return {"ok": True, "message": f"Request {req['index']} {req['state']}"}
    return _no(f"Unknown action {action}")


def _nvme(state: dict, action: str, p: dict) -> dict:
    nvme = state.setdefault("nvme", {"services": [], "namespaces": [], "subsystems": []})
    svm = str(p.get("svm") or "")
    if not svm:
        return _no('Missing required parameter "-vserver".')
    if action == "nvme_create":
        if svm in nvme["services"]:
            return _no("duplicate entry")
        nvme["services"].append(svm)
        return {"ok": True, "message": f"NVMe service created on Vserver {svm}"}
    if svm not in nvme["services"]:
        return _no(f"NVMe service does not exist on Vserver \"{svm}\": run \"vserver nvme create -vserver {svm}\".")
    if action == "nvme_namespace":
        path, size = str(p.get("path") or ""), str(p.get("size") or "")
        found = re.fullmatch(r"/vol/([^/]+)/[^/]+", path)
        if not found or not size:
            return _no('Missing or invalid parameter: -path /vol/<volume>/<namespace> and -size are required.')
        if not any(v.get("name") == found.group(1) for v in state.get("volumes") or []):
            return _no(f"Volume \"{found.group(1)}\" does not exist.")
        if any(n["path"] == path and n["svm"] == svm for n in nvme["namespaces"]):
            return _no("duplicate entry")
        nvme["namespaces"].append({"svm": svm, "path": path, "size": size, "ostype": p.get("ostype") or "linux", "subsystem": ""})
        return {"ok": True, "message": f"Created a namespace of size {size} at {path}"}
    name = str(p.get("subsystem") or "")
    sub = next((s for s in nvme["subsystems"] if s["svm"] == svm and s["name"] == name), None)
    if action == "nvme_subsystem":
        if not name:
            return _no('Missing required parameter "-subsystem".')
        if sub:
            return _no("duplicate entry")
        nvme["subsystems"].append({"svm": svm, "name": name, "ostype": p.get("ostype") or "linux", "hosts": []})
        return {"ok": True, "message": f"Subsystem {name} created"}
    if sub is None:
        return _no(f"Subsystem \"{name}\" does not exist on Vserver \"{svm}\".")
    if action == "nvme_host_add":
        nqn = str(p.get("host_nqn") or "")
        if not nqn.startswith("nqn."):
            return _no(f"\"{nqn}\" is not a valid NVMe Qualified Name.")
        if nqn not in sub["hosts"]:
            sub["hosts"].append(nqn)
        return {"ok": True, "message": f"Host added to subsystem {name}"}
    if action == "nvme_map_add":
        ns = next((n for n in nvme["namespaces"] if n["svm"] == svm and n["path"] == p.get("path")), None)
        if ns is None:
            return _no("Namespace does not exist.")
        if ns["subsystem"]:
            return _no("Namespace is already mapped to a subsystem.")
        ns["subsystem"] = name
        return {"ok": True, "message": f"Namespace mapped to subsystem {name}"}
    return _no(f"Unknown action {action}")


def cli(state: dict, obj: str, args: list[str], opts: dict) -> tuple[str, dict] | list | None:
    """A command line -> (action, payload) for a write, [headers, rows] for a show, or None for another command."""
    words = [obj, *args]
    nvme = state.get("nvme") or {"services": [], "namespaces": [], "subsystems": []}
    mav = state.get("mav") or {"enabled": False, "required": 1, "groups": [], "rules": [], "requests": []}
    svm = opts.get("vserver") or ""
    if words[:2] == ["vserver", "nvme"]:
        rest = " ".join(words[2:]) or "show"
        if rest == "create":
            return "nvme_create", {"svm": svm}
        if rest == "show":
            return [["Vserver", "Admin Status"], [[s, "up"] for s in nvme["services"]]]
        if rest == "namespace create":
            return "nvme_namespace", {"svm": svm, "path": opts.get("path"), "size": opts.get("size"), "ostype": opts.get("ostype")}
        if rest == "namespace show":
            return [["Vserver", "Path", "Size", "Subsystem"],
                    [[n["svm"], n["path"], n["size"], n["subsystem"] or "-"] for n in nvme["namespaces"]]]
        if rest == "subsystem create":
            return "nvme_subsystem", {"svm": svm, "subsystem": opts.get("subsystem"), "ostype": opts.get("ostype")}
        if rest == "subsystem show":
            return [["Vserver", "Subsystem", "OS Type"], [[s["svm"], s["name"], s["ostype"]] for s in nvme["subsystems"]]]
        if rest == "subsystem host add":
            return "nvme_host_add", {"svm": svm, "subsystem": opts.get("subsystem"), "host_nqn": opts.get("host_nqn")}
        if rest == "subsystem host show":
            return [["Vserver", "Subsystem", "Host NQN"],
                    [[s["svm"], s["name"], h] for s in nvme["subsystems"] for h in s["hosts"]]]
        if rest == "subsystem map add":
            return "nvme_map_add", {"svm": svm, "subsystem": opts.get("subsystem"), "path": opts.get("path")}
        return None
    if words[:2] == ["security", "multi-admin-verify"]:
        rest = " ".join(words[2:]) or "show"
        if rest == "approval-group create":
            return "mav_group", {"name": opts.get("name"), "approvers": opts.get("approvers")}
        if rest == "approval-group show":
            return [["Name", "Approvers"], [[g["name"], ",".join(g["approvers"])] for g in mav["groups"]]]
        if rest == "modify":
            if opts.get("enabled") == "false":
                return "mav_disable", {}
            return "mav_enable", {"group": opts.get("approval_groups"), "required": opts.get("required_approvers")}
        if rest == "show":
            return [["Enabled", "Required Approvers", "Approval Groups"],
                    [["true" if mav["enabled"] else "false", str(mav["required"]), mav.get("group") or "-"]]]
        if rest in ("rule create", "rule delete"):
            return ("mav_add_rule" if rest == "rule create" else "mav_delete_rule"), {"operation": opts.get("operation")}
        if rest == "rule show":
            return [["Operation"], [[r] for r in mav["rules"]]]
        if rest in ("request approve", "request veto"):
            return "mav_" + words[-1], {"index": opts.get("index") or "1"}
        if rest == "request show":
            return [["Index", "Operation", "Query", "State", "Requested By"],
                    [[str(r["index"]), r["operation"], r["query"], r["state"], r["requested_by"]] for r in mav["requests"]]]
        return None
    return None
