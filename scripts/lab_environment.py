"""The environment block of a scenario, per technology, for labs whose spec does not name its own machines.

Generators call ``ensure_environment(data)`` before writing; ``python scripts/lab_environment.py`` fills the block into
any committed scenario.yaml that still lacks it (appended at the end of the file, nothing else is touched).
"""
from __future__ import annotations

import copy
import pathlib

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


def ensure_environment(data: dict) -> dict:
    if not data.get("environment"):
        data["environment"] = default_environment(data.get("technology"))
    return data


def main() -> None:
    added = 0
    for path in sorted(SCEN.glob("*/*/scenario.yaml")):
        text = path.read_text(encoding="utf-8")
        if text.startswith("environment:") or "\nenvironment:" in text:
            continue
        block = {"environment": default_environment(path.parent.parent.name)}
        path.write_text(text.rstrip("\n") + "\n" + yaml.safe_dump(block, sort_keys=False), encoding="utf-8")
        added += 1
    print(f"environment block added to {added} labs")


if __name__ == "__main__":
    main()
