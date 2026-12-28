"""Graded vulnerability-remediation labs: scan with `dnf updateinfo`, patch only what the advisory covers, finish the
job (restart or reboot) and leave evidence.  Same contract as linux_labs.py; the advisory model is lw_vuln.py.

In the app these labs also run under change control (scripts/linux_lab_authoring.py CHANGE_ACTIONS).
"""
from __future__ import annotations

from . import lw_vuln
from .linux_labs import Lab, Task, add_unit, mkdir, mkfile, register, start_unit

NODE_OLD = "nodejs-16.20.2-2.el9.x86_64"
NODE_NEW = "nodejs-18.19.0-1.el9.x86_64"
REPORT = "/root/security/scan-report.txt"

_LIMITS = [
    "Advisories come from a fixed errata feed for this host: `dnf updateinfo summary|list|info`, `dnf check-update` and "
    "`dnf needs-restarting [-r|-s]` read it.",
    "`dnf update` supports --security, --advisory, --cve, --exclude, package names and -y; without -y the transaction is "
    "shown and aborted.",
]


def _service(state, unit: str, desc: str, *, enabled: str) -> None:
    mkfile(state, f"/usr/local/bin/{unit}", f"#!/bin/bash\n# {desc} (stub)\nexec sleep infinity\n", "755", "root")
    add_unit(state, unit, f"[Unit]\nDescription={desc}\n\n[Service]\nType=simple\nExecStart=/usr/local/bin/{unit}\n\n"
                          "[Install]\nWantedBy=multi-user.target\n", enabled=enabled)
    start_unit(state, unit)


def _active(state, unit: str) -> bool:
    svc = state.services.get(unit)
    return bool(svc and svc.active == "active")


def _enabled(state, unit: str) -> bool:
    svc = state.services.get(unit)
    return bool(svc and svc.enabled == "enabled")


def _installed(state, pkg: str, nevra: str) -> tuple:
    have = state.installed_packages.get(pkg, "not installed")
    return have == nevra, f"{pkg} installed is {have}"


def _mentions(state, path: str, *needles: str) -> tuple:
    text = state.read_file(path) or ""
    return any(n in text for n in needles), f"{path} is missing or does not name {needles[0]}"


def _unchanged(state, pins: dict) -> tuple:
    for pkg, nevra in pins.items():
        ok_, detail = _installed(state, pkg, nevra)
        if not ok_:
            return False, f"{detail}; it must stay at {nevra}"
    return True, ""


# =========================================================================== CVE 1: library update + service restart
SSL_ADV = {"id": "RHSA-2026:1001", "cve": "CVE-2026-21417", "severity": "Important", "pkg": "openssl-libs",
           "fixed": "openssl-libs-3.0.7-27.el9_3.x86_64", "title": "openssl security update (TLS certificate parsing)",
           "restart": "payments-api"}


def _ssl_setup(state):
    state.installed_packages.update({"openssl-libs": "openssl-libs-3.0.7-24.el9.x86_64", "nodejs": NODE_OLD})
    lw_vuln.seed(state, [SSL_ADV], {"nodejs": NODE_NEW})
    mkdir(state, "/root/security", "700", "root")
    mkfile(state, "/root/SECURITY-TICKET.txt", "The weekly scan flagged a TLS library on this host. Patch the security errata, "
           "keep payments-api running (it is pinned to nodejs 16, do not upgrade it) and save the scan result to "
           f"{REPORT}.\n", "644")
    _service(state, "payments-api", "Payments API", enabled="enabled")


def _ssl_t3(state):
    done, detail = _installed(state, "openssl-libs", SSL_ADV["fixed"])
    if not done:
        return False, detail
    if not _active(state, "payments-api"):
        return False, "payments-api is not running"
    return not lw_vuln.is_stale(state, "payments-api"), "payments-api still has the old library loaded; restart it"


register(Lab(
    slug="lx-cve-openssl-restart", tech="linux", title="Patch a TLS Library Vulnerability and Restart What Uses It",
    difficulty="medium", minutes=30, xp=300, priority="High",
    summary="Scan the host, apply the security update and restart the service that still has the old library loaded.",
    ticket="SEC-4821: the weekly scan reports a vulnerable TLS library on the payments host. /root/SECURITY-TICKET.txt has the rules.",
    symptom="`dnf updateinfo list --security` reports a pending Important advisory for openssl-libs.",
    objectives=["Scan the host for security advisories and save the result",
                "Apply the security update without upgrading the pinned runtime",
                "Restart the service that still uses the old library"],
    hints=[(0, "`dnf updateinfo summary` counts the notices; `dnf updateinfo list` names them."),
           (10, f"Save the scan as evidence: redirect the list into {REPORT}."),
           (25, "`dnf update --security` limits the transaction to security errata."),
           (40, "A patched library is only used by processes started after the update: see `dnf needs-restarting -s`."),
           (60, "dnf update --security -y; systemctl restart payments-api.")],
    solution="Record the advisory, run dnf update --security -y, then restart payments-api so it loads the fixed library.",
    tags=["security", "vulnerability", "cve", "dnf updateinfo", "openssl", "patching"],
    learn=["Reading security errata", "Security-only updates", "Why services need a restart after a library update"],
    setup=_ssl_setup,
    tasks=[
        Task("t1", f"The scan result naming the advisory is saved in {REPORT}",
             lambda s: _mentions(s, REPORT, SSL_ADV["id"], SSL_ADV["cve"])),
        Task("t2", "openssl-libs is at the fixed version", lambda s: _installed(s, "openssl-libs", SSL_ADV["fixed"])),
        Task("t3", "payments-api is running with the fixed library", _ssl_t3),
    ],
    constraint_text="The pinned nodejs runtime is unchanged and payments-api still starts at boot",
    constraint=lambda s: _unchanged(s, {"nodejs": NODE_OLD}) if _enabled(s, "payments-api")
    else (False, "payments-api is no longer enabled"),
    fix=[f"dnf updateinfo list --security > {REPORT}", "dnf update --security -y", "systemctl restart payments-api"],
    partial=[["dnf update --security -y"], [f"dnf updateinfo list --security > {REPORT}", "systemctl restart payments-api"]],
    damage=[["dnf update -y"], ["systemctl disable payments-api"]],
    limits=_LIMITS,
))


# =========================================================================== CVE 2: core update + reboot
OLD_CORE = "5.14.0-362.el9.x86_64"
NEW_CORE = "5.14.0-362.24.1.el9_3.x86_64"
CORE_ADV = {"id": "RHSA-2026:1120", "cve": "CVE-2026-30871", "severity": "Important", "pkg": "kernel",
            "fixed": f"kernel-{NEW_CORE}", "title": "kernel security update (local privilege escalation)"}


def _core_setup(state):
    state.kernel = OLD_CORE
    state.installed_packages.update({"kernel": f"kernel-{OLD_CORE}", "nodejs": NODE_OLD})
    lw_vuln.seed(state, [CORE_ADV], {"nodejs": NODE_NEW})
    mkfile(state, "/root/SECURITY-TICKET.txt", "Patch the kernel advisory in this window. order-proxy must come back by itself "
           "after the restart of the host. Do not upgrade nodejs.\n", "644")
    _service(state, "order-proxy", "Order proxy", enabled="disabled")


def _core_t2(state):
    return state.kernel == NEW_CORE, f"the running kernel is {state.kernel}"


def _core_t3(state):
    done, detail = _core_t2(state)
    if not done:
        return False, detail
    if not _enabled(state, "order-proxy"):
        return False, "order-proxy is not enabled, so it will not start by itself"
    return _active(state, "order-proxy"), "order-proxy is not running"


register(Lab(
    slug="lx-cve-core-update", tech="rhel-linux", title="Patch a Kernel Vulnerability Through a Planned Reboot",
    difficulty="hard", minutes=40, xp=400, priority="High",
    summary="Install the fixed kernel, reboot into it and make sure the service returns on its own.",
    ticket="SEC-4907: a local privilege escalation affects the running kernel on the order host. Patch it inside the change window.",
    symptom="`uname -r` shows the old kernel and `dnf updateinfo info` reports a pending kernel advisory.",
    objectives=["Install the fixed kernel from the security errata", "Run the host on the fixed kernel",
                "Make order-proxy come back after the reboot", "Leave the pinned runtime alone"],
    hints=[(0, "`dnf updateinfo info` describes the advisory; `uname -r` shows what is running."),
           (10, "Installing a kernel does not switch to it: `dnf needs-restarting -r` says whether a reboot is pending."),
           (25, "Before rebooting check `systemctl is-enabled order-proxy`."),
           (40, "systemctl enable order-proxy, then dnf update --security -y."),
           (60, "systemctl enable order-proxy; dnf update --security -y; reboot; uname -r.")],
    solution="Enable order-proxy, apply the security update and reboot so the host runs the fixed kernel.",
    tags=["security", "vulnerability", "cve", "patching", "reboot", "change control"],
    learn=["Installed versus running kernel", "Planning a reboot", "Checking what survives a reboot"],
    setup=_core_setup,
    tasks=[
        Task("t1", "The fixed kernel package is installed", lambda s: _installed(s, "kernel", CORE_ADV["fixed"])),
        Task("t2", "The host is running the fixed kernel", _core_t2),
        Task("t3", "order-proxy is enabled and running on the fixed kernel", _core_t3),
    ],
    constraint_text="The pinned nodejs runtime is unchanged",
    constraint=lambda s: _unchanged(s, {"nodejs": NODE_OLD}),
    fix=["systemctl enable order-proxy", "dnf update --security -y", "reboot"],
    partial=[["dnf update --security -y"], ["dnf update --security -y", "reboot"], ["systemctl enable order-proxy", "reboot"]],
    damage=[["dnf update -y"]],
    limits=_LIMITS,
))


# =========================================================================== CVE 3: one advisory only
SUDO_ADV = {"id": "RHSA-2026:0711", "cve": "CVE-2026-11852", "severity": "Critical", "pkg": "sudo",
            "fixed": "sudo-1.9.5p2-10.el9_3.x86_64", "title": "sudo security update (privilege escalation)"}
SSH_ADV = {"id": "RHSA-2026:0744", "cve": "CVE-2026-12990", "severity": "Moderate", "pkg": "openssh-server",
           "fixed": "openssh-server-8.7p1-38.el9.x86_64", "title": "openssh security update (login banner handling)"}
SUDO_PINS = {"openssh-server": "openssh-server-8.7p1-34.el9.x86_64", "nodejs": NODE_OLD}
EVIDENCE = "/root/security/evidence.txt"


def _sudo_setup(state):
    state.installed_packages.update({"sudo": "sudo-1.9.5p2-9.el9.x86_64", **SUDO_PINS})
    lw_vuln.seed(state, [SUDO_ADV, SSH_ADV], {"nodejs": NODE_NEW})
    mkdir(state, "/root/security", "700", "root")
    mkfile(state, "/root/SECURITY-TICKET.txt", f"Emergency fix for {SUDO_ADV['cve']} only. Every other update waits for the "
           f"monthly window. Save the advisory details to {REPORT} and the patched package version to {EVIDENCE}.\n", "644")


def _sudo_t3(state):
    done, detail = _installed(state, "sudo", SUDO_ADV["fixed"])
    if not done:
        return False, detail
    return _mentions(state, EVIDENCE, "1.9.5p2-10")


register(Lab(
    slug="lx-cve-sudo-advisory", tech="rhel-linux", title="Emergency Fix: Apply One Critical Advisory and Nothing Else",
    difficulty="medium", minutes=25, xp=300, priority="Highest",
    summary="Patch only the critical sudo advisory and leave evidence, without taking the other pending updates.",
    ticket="SEC-4955: a critical sudo flaw is being exploited. Only that fix is approved today.",
    symptom="`dnf updateinfo list` shows two advisories; only the critical one is approved.",
    objectives=["Record the details of the critical advisory", "Apply that advisory only",
                "Save the patched package version as evidence"],
    hints=[(0, "`dnf updateinfo info` shows the advisory ID and CVE of each notice."),
           (10, f"Redirect the details into {REPORT}."),
           (25, "`dnf update --advisory=ID` limits the transaction to one advisory."),
           (40, f"`rpm -q sudo` prints the installed version; save it in {EVIDENCE}."),
           (60, f"dnf update --advisory={SUDO_ADV['id']} -y; rpm -q sudo > {EVIDENCE}.")],
    solution="Record the advisory, apply it by ID and save the output of rpm -q sudo as evidence.",
    tags=["security", "vulnerability", "cve", "sudo", "advisory", "patching"],
    learn=["Targeted remediation", "Advisory IDs and CVE IDs", "Keeping audit evidence"],
    setup=_sudo_setup,
    tasks=[
        Task("t1", f"The details of the critical advisory are saved in {REPORT}",
             lambda s: _mentions(s, REPORT, SUDO_ADV["id"])),
        Task("t2", "sudo is at the fixed version", lambda s: _installed(s, "sudo", SUDO_ADV["fixed"])),
        Task("t3", f"The patched version is recorded in {EVIDENCE}", _sudo_t3),
    ],
    constraint_text="No other package was upgraded",
    constraint=lambda s: _unchanged(s, SUDO_PINS),
    fix=[f"dnf updateinfo info > {REPORT}", f"dnf update --advisory={SUDO_ADV['id']} -y", f"rpm -q sudo > {EVIDENCE}"],
    partial=[[f"dnf update --advisory={SUDO_ADV['id']} -y"], [f"dnf updateinfo info > {REPORT}", f"rpm -q sudo > {EVIDENCE}"]],
    damage=[["dnf update -y"], ["dnf update --security -y"]],
    limits=_LIMITS,
))
