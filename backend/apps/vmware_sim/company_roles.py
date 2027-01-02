"""Roles on vCenter, the clouds and Kubernetes, derived from the groups of the company directory (Active Directory).

A directory account gets on each platform the highest role any of its groups gives there: Domain Admins and
``<Platform> Admins`` administer, ``<Platform> Operators`` operate but do not delete or manage access, a read-only,
auditors or viewers group only looks, and no role group at all is no more than looking. The platform groups are also
listed where each console keeps its access control (IAM roles, Azure role assignments, IAM bindings, Keystone role
assignments, vCenter permissions). Accounts the directory does not know are the console's own.
"""
from __future__ import annotations

import re

from apps.labs.provisioner.simulation import company_env, sim_store

# console (its name in the URL, "" for vSphere) -> (its name, the words its groups start with)
PLATFORMS = {
    "": ("vCenter", ("vmware", "vcenter", "vsphere")),
    "aws": ("AWS", ("aws", "cloud")),
    "azure": ("Azure", ("azure", "entra", "cloud")),
    "gcp": ("Google Cloud", ("gcp", "google cloud", "cloud")),
    "openstack": ("OpenStack", ("openstack", "keystone", "cloud")),
    "k8s": ("Kubernetes", ("kubernetes", "k8s", "platform")),
}
READ_ONLY_GROUP = re.compile(r"read.?only|auditors?|viewers?|readers?", re.I)
# Actions an operator does not have: removing things and managing who may do what.
_PRIVILEGED = re.compile(
    r"delete|terminate|destroy|remove|purge|deregister|release|wipe|\biam\b|iam_|_iam|role|permission|polic(y|ies)|"
    r"create_(user|group|project)|keystone|access_key", re.I)
_PRIVILEGED_LINE = re.compile(r"\b(delete|terminate-instances|terminate|destroy|remove|purge|iam|role)\b", re.I)


def group_role(console: str, group: str) -> str | None:
    """The role this group gives on the platform behind ``console``, or None."""
    name = re.sub(r"[-_ ]+", " ", group.strip().lower())
    if name in ("domain admins", "enterprise admins"):
        return "admin"
    for word in PLATFORMS.get(console, ("", ()))[1]:
        if re.fullmatch(rf"{word} (admins?|administrators)", name):
            return "admin"
        if re.fullmatch(rf"{word} (operators?|engineers?)", name):
            return "operator"
    return None


def role_of(console: str, groups: list[str]) -> str:
    """"admin", "operator" or "viewer". A read-only group wins over any other."""
    if any(READ_ONLY_GROUP.search(g) for g in groups):
        return "viewer"
    found = {group_role(console, g) for g in groups}
    return "admin" if "admin" in found else "operator" if "operator" in found else "viewer"


def privileged(action: str, payload: dict) -> bool:
    if action in ("cli", "az_cli", "cloud_shell", "aws_cli", "gcloud", "gcloud_cli", "run_command"):
        return bool(_PRIVILEGED_LINE.search(str(payload.get("command") or payload.get("line") or "")))
    return bool(_PRIVILEGED.search(action))


# ── kubectl ──────────────────────────────────────────────────────────────

_VIEW_VERBS = {"get", "describe", "logs", "top", "explain", "api-resources", "api-versions", "events", "version",
               "auth", "config", "wait", "diff", "cluster-info"}
_HELM_VIEW = {"list", "ls", "status", "get", "history", "search", "show", "repo", "template", "lint", "version"}
_ACCESS_KINDS = re.compile(r"\b(role|rolebinding|clusterrole|clusterrolebinding|namespaces?|ns|nodes?)(s\b|\b)", re.I)
_VALUE_FLAGS = {"-n", "--namespace", "--context", "--kubeconfig", "--as", "--as-group", "-s", "--server", "--cluster",
                "--user", "--request-timeout", "-v", "--v"}


def _commands(line: str):
    """(program, verb, rest) of every command of a shell line."""
    for segment in re.split(r"[;|&\n()`]+", line):
        words = segment.split()
        while words and ("=" in words[0] or words[0] in ("sudo", "time")):
            words = words[1:]
        if not words:
            continue
        program, i = words[0], 1
        while i < len(words) and words[i].startswith("-"):
            i += 2 if words[i] in _VALUE_FLAGS else 1
        yield program, words[i] if i < len(words) else "", " ".join(words[i + 1:])


def kubectl_refusal(role: str, user: str, line: str) -> str:
    """What the API server answers when ``role`` may not run ``line``, or ""."""
    if role == "admin":
        return ""
    # A here-document is the input of its command, not more commands.
    head = line.split("\n", 1)[0] if "<<" in line.split("\n", 1)[0] else line
    for program, verb, rest in _commands(head):
        if program in ("kubectl", "k"):
            allowed = verb in _VIEW_VERBS or not verb
            if role == "operator":
                allowed = allowed or not (verb in ("delete", "create", "apply", "patch", "edit", "replace", "label",
                                                   "taint", "drain", "cordon", "uncordon") and _ACCESS_KINDS.search(rest))
        elif program == "helm":
            allowed = verb in _HELM_VIEW or role == "operator" and verb not in ("uninstall", "delete")
        elif program in ("ssh", "kubeadm", "etcdctl", "docker"):
            allowed = False
        else:
            continue
        if not allowed:
            return (f'Error from server (Forbidden): User "{user}" cannot {verb or program} in this cluster: '
                    f"the directory groups of {user} give the {role} role")
    return ""


# ── the consoles' own access lists ───────────────────────────────────────

_AWS = {"admin": "AdministratorAccess", "operator": "PowerUserAccess"}
_AZURE = {"admin": "Owner", "operator": "Contributor"}
_GCP = {"admin": "roles/owner", "operator": "roles/editor"}
_KEYSTONE = {"admin": "admin", "operator": "member"}
_VSPHERE = {"admin": "Administrator", "operator": "Virtual Machine Power User"}


def _row(console: str, state: dict, group: str, role: str) -> tuple[str, dict]:
    slug = re.sub(r"[^a-z0-9]+", "-", group.lower()).strip("-")
    if console == "aws":
        return "iamRoles", {"id": f"AROADIR{slug.upper()}", "name": group, "created": "",
                            "trustedEntity": "saml-provider/corp.fixitlab.local", "policies": [_AWS[role]]}
    if console == "azure":
        from .azure_engine import SUBSCRIPTION_ID

        return "role_assignments", {"id": f"ra-dir-{slug}", "principal": group, "role": _AZURE[role],
                                    "scope": f"/subscriptions/{SUBSCRIPTION_ID}"}
    if console == "gcp":
        return "iam_bindings", {"member": f"group:{slug}@fixitlab.local", "role": _GCP[role]}
    if console == "openstack":
        project = next((p["name"] for p in state.get("projects") or []), "admin")
        return "role_assignments", {"user": group, "project": project, "role": _KEYSTONE[role]}
    return "permissions", {"id": f"perm-dir-{slug}", "entity": "vCenter", "entity_id": "vcenter",
                           "entity_type": "vcenter", "principal": f"CORP\\{group}", "role": _VSPHERE[role],
                           "propagate": True}


def project(env_id, console: str) -> bool:
    """List the directory's platform groups in the console's access control. True when something changed."""
    if console not in PLATFORMS or console == "k8s":
        return False
    world = company_env._state(env_id, "windows").get("world") or {}  # noqa: SLF001
    groups = [str(g.get("name") or "") for g in (world.get("ad") or {}).get("groups") or []]
    mine = {g: group_role(console, g) for g in groups if g.lower() not in ("domain admins", "enterprise admins")}
    engine = console or "vmware"
    sim_store._load_engines()  # noqa: SLF001
    entry = sim_store.load(str(env_id), engine)
    state = (entry or {}).get("state")
    if not isinstance(state, dict) or state.get("graded"):
        return False
    wanted = [_row(console, state, g, r) for g, r in mine.items() if r]
    changed = False
    for key in {k for k, _ in wanted} | {k for k in ("iamRoles", "role_assignments", "iam_bindings", "permissions")
                                          if any(r.get("source") == "directory" for r in state.get(k) or [])}:
        rows = state.get(key) or []
        kept = [r for r in rows if r.get("source") != "directory"]
        new = kept + [{**row, "source": "directory"} for k, row in wanted if k == key]
        if new != rows:
            state[key], changed = new, True
    if changed:
        sim_store.save(str(env_id), engine, entry)
    return changed
