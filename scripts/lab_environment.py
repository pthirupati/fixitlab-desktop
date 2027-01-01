"""The environment block of a scenario, per technology, for labs whose spec does not name its own machines.

Generators call ``ensure_environment(data)`` before writing; ``python scripts/lab_environment.py`` fills the block into
any committed scenario.yaml that still lacks it (appended at the end of the file, nothing else is touched).
"""
from __future__ import annotations

import copy
import pathlib
import re

import yaml

SCEN = pathlib.Path(__file__).resolve().parent.parent / "scenarios"


def _env(os_name: str, hostname: str, ip: str, specs: str, tools: list[str], user: str = "root") -> dict:
    return {"nodes": [{"role": "primary", "os": os_name, "hostname": hostname, "ip": ip, "specs": specs}],
            "pre_installed": tools, "credentials": [{"user": user, "password": "lab123"}] if user else []}


_LOCAL = ("127.0.0.1", "local offline lab environment")
DEFAULTS = {
    "ai-infra": _env("Ubuntu 22.04 GPU node (modelled)", "gpu-node-01", *_LOCAL, ["nvidia-smi", "kubectl", "systemctl"]),
    "amd": _env("Ubuntu 22.04 GPU node (modelled)", "gpu-node-07", *_LOCAL, ["amd-smi", "rocm-smi"]),
    "ansible": _env("FixitLab workbench", "workbench", "10.10.10.10", "editor and console over the project", [], ""),
    "azure": _env("Azure subscription (FixitLab)", "lab-primary", *_LOCAL, ["azure-portal", "az"], "admin@fixitlab.onmicrosoft.com"),
    "gcp": _env("Google Cloud project (FixitLab)", "lab-primary", *_LOCAL, ["gcp-console", "gcloud"], "admin@fixitlab.io"),
    "openstack": _env("OpenStack cloud (FixitLab)", "lab-primary", *_LOCAL, ["horizon", "openstack"], "admin"),
    "opentelemetry": _env("FixitLab OpenTelemetry observability lab", "lab-primary", *_LOCAL, ["otelcol", "curl", "jq"]),
    "service-mesh": _env("FixitLab service mesh cluster", "lab-primary", *_LOCAL, ["kubectl", "istioctl", "linkerd"]),
}


def default_environment(technology: str) -> dict:
    tech = technology or ""
    return copy.deepcopy(DEFAULTS.get(tech) or _env("FixitLab lab environment", "lab-primary", *_LOCAL, ["bash", "coreutils"]))


def ticket_sections(data: dict) -> str:
    """The description with the three ticket sections (CONTEXT, ENVIRONMENT, OBJECTIVE); existing text is kept."""
    text = str(data.get("description") or "").strip()
    if not text:
        return text
    if "CONTEXT:" not in text:
        text = "CONTEXT: " + text.removeprefix("TICKET:").strip()
    if "ENVIRONMENT:" not in text:
        nodes = (data.get("environment") or default_environment(data.get("technology"))).get("nodes") or [{}]
        where = f"{nodes[0].get('os') or 'Lab environment'}, host {nodes[0].get('hostname') or 'lab-primary'}."
        head, sep, tail = text.partition("OBJECTIVE:")
        text = f"{head.rstrip()}\n\nENVIRONMENT: {where}" + (f"\n\n{sep}{tail}" if sep else "")
    goals = [str(o).strip().rstrip(".") for o in data.get("objectives") or [] if str(o).strip()]
    if "OBJECTIVE:" not in text and goals:
        # before the closing notes, where a ticket states its goal
        cut = min((i for i in (text.find("HOW IT IS GRADED:"), text.find("LIMITATIONS:")) if i >= 0), default=len(text))
        tail = text[cut:]
        text = f"{text[:cut].rstrip()}\n\nOBJECTIVE: " + "; ".join(goals) + "." + (f"\n\n{tail}" if tail else "")
    return text


def ensure_environment(data: dict) -> dict:
    if not data.get("environment"):
        data["environment"] = default_environment(data.get("technology"))
    if data.get("description"):
        data["description"] = ticket_sections(data)
    return data


def _replace_field(text: str, key: str, value: str) -> str:
    """Rewrite one top-level field in place, leaving the rest of the file as it was written."""
    block = yaml.safe_dump({key: value}, sort_keys=False, allow_unicode=True, width=110)
    pattern = re.compile(rf"^{key}:.*\n(?:(?:[ \t].*)?\n)*", re.M)
    return pattern.sub(lambda _m: block, text, count=1)


def main() -> None:
    added = sectioned = 0
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    for path in sorted(SCEN.glob("*/*/scenario.yaml")):
        text = path.read_text(encoding="utf-8").rstrip("\n") + "\n"
        before = text
        data = yaml.load(text, Loader=loader) or {}
        if not data.get("environment"):
            data["environment"] = default_environment(path.parent.parent.name)
            text += yaml.safe_dump({"environment": data["environment"]}, sort_keys=False)
            added += 1
        description = ticket_sections(data)
        if description and description != str(data.get("description") or "").strip():
            text = _replace_field(text, "description", description)
            sectioned += 1
        if text != before:
            path.write_text(text, encoding="utf-8")
    print(f"environment block added to {added} labs, ticket sections completed in {sectioned}")


if __name__ == "__main__":
    main()
