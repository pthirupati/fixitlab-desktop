"""Range labs of the vulnerability management console: scan, prioritise, patch, restart, rescan and exceptions."""
from __future__ import annotations

from . import secrange_tools as tools
from . import secrange_tools_vm as vmc
from .secrange_kit import all_of, answers, check, lab, load_yaml
from .secrange_world import hosts, world


def _adv(aid, package, fixed, cvss, epss, kev, title, advice=""):
    return {"id": aid, "package": package, "fixed": fixed, "cvss": cvss, "epss": epss, "kev": kev, "title": title, "advice": advice}


def _pkg(version, service=""):
    return {"installed": version, "running": version, "service": service}


def _world(inventory, catalog):
    def build():
        state_world = world(hosts=hosts(*inventory))
        state_world.update(inventory={h: {p: dict(v) for p, v in pkgs.items()} for h, pkgs in inventory.items()},
                           catalog=[dict(a) for a in catalog], findings={}, scans={})
        return state_world
    return build


def _status(state, advisory, host) -> str:
    return state["world"].get("findings", {}).get(f"{advisory}:{host}", {}).get("status", "")


def _closed(pairs):
    """The scanner itself has confirmed each (advisory, host) fixed."""
    def pred(state):
        for advisory, host in pairs:
            status = _status(state, advisory, host)
            if not status:
                return False, f"no scan has reported {host} yet"
            if status != "fixed":
                return False, f"the last scan of {host} has not confirmed the fix (patch, restart, scan again)"
        return True, ""
    return pred


def _scanned(names):
    def pred(state):
        missing = [h for h in names if h not in state["world"].get("scans", {})]
        return (not missing), f"{len(missing)} host(s) have never been scanned"
    return pred


# ══ first scan ══════════════════════════════════════════════════════════════════════════════════════════════════════

INV1 = {"web-prod-01": {"openssl": _pkg("3.0.7-24", "nginx")}, "api-prod-01": {"jlog-core": _pkg("2.14", "orders-api")},
        "db-prod-01": {"postgresql-server": _pkg("15.6", "postgresql")}, "bastion-01": {"sudo": _pkg("1.9.5")}}
CAT1 = [_adv("FXL-2026-0102", "jlog-core", "2.21", 9.8, 0.94, True, "remote code execution through log messages"),
        _adv("FXL-2026-0101", "openssl", "3.0.7-27", 7.5, 0.61, True, "certificate parsing crash"),
        _adv("FXL-2026-0103", "postgresql-server", "15.6", 8.8, 0.02, False, "privilege escalation by a database user"),
        _adv("FXL-2026-0105", "sudo", "1.9.15", 7.8, 0.04, False, "local privilege escalation")]

lab("cyr-vm-first-scan",
    title="Scan, fix, and let the scanner prove it",
    area="Vulnerability management", difficulty="easy", minutes=25, xp=170,
    summary="Scan four servers, fix what is found and close every finding with a rescan.",
    ticket="These servers have never been scanned. Scan them, remediate every finding and leave no open finding behind. "
           "A finding closes only when a new scan agrees.",
    hints=["`vm assets` shows which hosts were never scanned; `vm scan --all` scans them.",
           "`vm findings` sorts known exploited first, then by EPSS. `vm show <id>` explains one.",
           "`vm patch <host> <package>` installs the fix; a service keeps running the old code until `vm restart <host> <service>`.",
           "After patching and restarting, run `vm scan --all` again and check `vm findings --status open`.",
           "Patch jlog-core, openssl and sudo, restart orders-api and nginx, then rescan. db-prod-01 is already current. Set first_fix in report.yml to FXL-2026-0102."],
    solution="Scan all hosts, record FXL-2026-0102 as first, patch and restart the affected services, then rescan so each finding closes.",
    learn=["Scan, remediate, verify", "Known exploited first", "Installed is not running"],
    tags=["cybersecurity", "vulnerability-management", "scanning"],
    files={"report.yml": tools.report_template([("first_fix", "the finding to fix first")])},
    tools_used=("assets",), extra_commands={"vm": vmc.VM}, world=_world(INV1, CAT1), toolbar=(("Findings", "vm findings"),),
    tasks=[("t1", "Every server has been scanned and the report names the first fix", "Use vm scan.",
            all_of(_scanned(list(INV1)), answers(first_fix="fxl-2026-0102"))),
           ("t2", "The two known exploited findings are confirmed fixed", "Patch, restart, rescan.",
            _closed([("FXL-2026-0102", "api-prod-01"), ("FXL-2026-0101", "web-prod-01")])),
           ("t3", "The local privilege escalation is confirmed fixed as well", "Patch sudo and rescan.",
            _closed([("FXL-2026-0105", "bastion-01"), ("FXL-2026-0102", "api-prod-01"), ("FXL-2026-0101", "web-prod-01")]))],
    fix={"commands": ["vm scan --all", "vm patch api-prod-01 jlog-core", "vm restart api-prod-01 orders-api",
                      "vm patch web-prod-01 openssl", "vm restart web-prod-01 nginx", "vm patch bastion-01 sudo", "vm scan --all"],
         "files": {"report.yml": "first_fix: FXL-2026-0102\n"}},
    shortcuts=({"commands": ["vm scan --all", "vm patch api-prod-01 jlog-core", "vm patch web-prod-01 openssl",
                             "vm patch bastion-01 sudo", "vm scan --all"], "files": {"report.yml": "first_fix: FXL-2026-0102\n"}},))

# ══ no vendor fix: mitigate and accept for a while ══════════════════════════════════════════════════════════════════

INV2 = {"mail-01": {"mailscan": _pkg("5.2", "mailscan"), "openssl": _pkg("3.0.7-24", "nginx")},
        "monitor-prod-01": {"grafana": _pkg("10.1", "grafana-server")}}
CAT2 = [_adv("FXL-2026-0201", "mailscan", "", 9.0, 0.45, False, "crafted archive runs code in the attachment scanner",
             "No vendor fix before late January. Vendor mitigation: set unpack_archives: false in mailscan.yml."),
        _adv("FXL-2026-0101", "openssl", "3.0.7-27", 7.5, 0.61, True, "certificate parsing crash"),
        _adv("FXL-2026-0104", "grafana", "10.4", 9.1, 0.01, False, "authentication bypass in a plugin that is not enabled")]
MAILSCAN = "engine: on\nunpack_archives: true\nquarantine_unknown: true\n"


def _mitigated(state):
    data, err = load_yaml(state, "mailscan.yml")
    if data is None:
        return False, err
    if data.get("engine") not in (True, "on"):
        return False, "the scanner was switched off; mail would arrive unscanned"
    if data.get("unpack_archives") is not False:
        return False, "the vendor mitigation is not applied"
    return data.get("quarantine_unknown") is True, "unknown attachments are no longer quarantined"


def _excepted(state):
    record = state["world"].get("findings", {}).get("FXL-2026-0201:mail-01", {})
    if record.get("status") != "excepted":
        return False, "the finding without a fix has no exception"
    if record["until"] > "2027-01-31":
        return False, "the exception outlasts the date a fix is expected (by 2027-01-31)"
    if "sec-" not in record["reason"].lower():
        return False, "the reason names no SEC- ticket"
    others = [f for f in state["world"]["findings"].values() if f["status"] == "excepted" and f["id"] != "FXL-2026-0201"]
    return (not others), "a finding that has a fix was excepted instead of fixed"


lab("cyr-vm-exception",
    title="There is no patch yet: mitigate, record it, set an end date",
    area="Vulnerability management", difficulty="hard", minutes=40, xp=300,
    summary="Patch what can be patched, apply the vendor mitigation for what cannot, and record a time limited exception.",
    ticket="The mail gateway has a critical finding with no vendor fix, expected late January, tracked as SEC-3120. Deal with every "
           "finding: fix what can be fixed, and mitigate and except only what cannot, until 2027-01-31 at the latest.",
    hints=["`vm scan --all`, then `vm show` on each id: one of them has no fixed version and says what to do instead.",
           "Edit mailscan.yml: apply the mitigation without switching the scanner off.",
           "The other two findings have fixes; an exception is not the answer for those.",
           "`vm exception add <id> <host> --until 2027-01-31 --reason \"...\"`; the reason should name the ticket.",
           "Set unpack_archives: false, except FXL-2026-0201 on mail-01 with a reason naming SEC-3120, patch and restart openssl and grafana, rescan."],
    solution="Apply unpack_archives: false, record an exception for FXL-2026-0201 ending by 2027-01-31 naming SEC-3120, patch and restart "
             "the other two, and rescan.",
    learn=["Compensating controls", "Time limited risk acceptance", "Exceptions are not fixes"],
    tags=["cybersecurity", "vulnerability-management", "risk"],
    files={"mailscan.yml": MAILSCAN}, open_file="mailscan.yml",
    tools_used=("assets",), extra_commands={"vm": vmc.VM}, world=_world(INV2, CAT2),
    tasks=[("t1", "The vendor mitigation is applied and mail is still scanned", "Edit mailscan.yml.",
            all_of(_scanned(list(INV2)), _mitigated)),
           ("t2", "Only the finding without a fix is excepted, with a ticket and an end date", "Use vm exception add.",
            all_of(_excepted, _mitigated)),
           ("t3", "The fixable findings are confirmed fixed", "Patch, restart, rescan.",
            _closed([("FXL-2026-0101", "mail-01"), ("FXL-2026-0104", "monitor-prod-01")]))],
    fix={"commands": ["vm scan --all", 'vm exception add FXL-2026-0201 mail-01 --until 2027-01-31 --reason "SEC-3120 mitigated, waiting for vendor fix"',
                      "vm patch mail-01 openssl", "vm restart mail-01 nginx", "vm patch monitor-prod-01 grafana",
                      "vm restart monitor-prod-01 grafana-server", "vm scan --all"],
         "files": {"mailscan.yml": MAILSCAN.replace("unpack_archives: true", "unpack_archives: false")}},
    shortcuts=({"commands": ["vm scan --all", 'vm exception add FXL-2026-0201 mail-01 --until 2027-01-31 --reason "SEC-3120"',
                             'vm exception add FXL-2026-0101 mail-01 --until 2027-01-31 --reason "SEC-3120"',
                             'vm exception add FXL-2026-0104 monitor-prod-01 --until 2027-01-31 --reason "SEC-3120"'],
                "files": {"mailscan.yml": MAILSCAN.replace("unpack_archives: true", "unpack_archives: false")}},
               {"files": {"mailscan.yml": MAILSCAN.replace("engine: on", "engine: off").replace("unpack_archives: true", "unpack_archives: false")}}))

# ══ the host nobody scans ═══════════════════════════════════════════════════════════════════════════════════════════

INV3 = {"web-prod-01": {"openssl": _pkg("3.0.7-27", "nginx")}, "api-prod-01": {"jlog-core": _pkg("2.21", "orders-api")},
        "commvault": {"backup-agent": _pkg("11.32", "commvault")}, "ws-dev-12": {"devproxy": _pkg("1.4", "devproxy")}}
CAT3 = [_adv("FXL-2026-0301", "backup-agent", "11.36", 8.1, 0.88, True, "unauthenticated file read on the backup service"),
        _adv("FXL-2026-0302", "devproxy", "2.0", 9.6, 0.03, False, "request smuggling in a developer proxy"),
        _adv("FXL-2026-0101", "openssl", "3.0.7-27", 7.5, 0.61, True, "certificate parsing crash")]
TARGETS = "# hosts the scanner covers\nweb-prod-01\napi-prod-01\n"


lab("cyr-vm-coverage-gap",
    title="A clean report is only as good as its scope",
    area="Vulnerability management", difficulty="medium", minutes=30, xp=240,
    summary="Compare the estate with the scanner's targets, add what is missing, rank by exploitation and fix.",
    ticket="The monthly report shows nothing open. The auditors do not believe it. Compare the estate with what is scanned, bring "
           "the missing machines into scope, and fix what appears, most likely to be exploited first.",
    hints=["`assets` lists the estate; `vm assets` lists what the scanner covers. Compare them.",
           "scan-targets.txt holds the scanner's hosts, one per line.",
           "After adding the missing hosts run `vm scan --all`.",
           "A higher CVSS score is not a higher chance of attack: read KEV and EPSS. Put the first one into report.yml as patch_first.",
           "Add commvault and ws-dev-12, patch_first FXL-2026-0301, then patch and restart both and rescan."],
    solution="Add commvault and ws-dev-12 to scan-targets.txt, scan, record FXL-2026-0301 first, patch and restart both hosts and rescan.",
    learn=["Scan coverage", "KEV and EPSS against CVSS", "Evidence for auditors"],
    tags=["cybersecurity", "vulnerability-management", "asset-inventory"],
    files={"scan-targets.txt": TARGETS, "report.yml": tools.report_template([("patch_first", "the finding to fix first")])},
    tools_used=("assets",), extra_commands={"vm": vmc.VM}, world=_world(INV3, CAT3), open_file="scan-targets.txt",
    tasks=[("t1", "Every host of the estate is in scope and scanned", "Edit scan-targets.txt and scan.", _scanned(list(INV3))),
           ("t2", "The report puts the actively exploited finding first", "Fill report.yml.",
            all_of(_scanned(list(INV3)), answers(patch_first="fxl-2026-0301"))),
           ("t3", "Both new findings are confirmed fixed", "Patch, restart, rescan.",
            _closed([("FXL-2026-0301", "commvault"), ("FXL-2026-0302", "ws-dev-12")]))],
    constraints=(check(lambda s: {"web-prod-01", "api-prod-01"} <= set(vmc.targets(s) or []),
                       "hosts that were already scanned were taken out of scope"),),
    fix={"files_first": True,
         "commands": ["vm scan --all", "vm patch commvault backup-agent", "vm restart commvault commvault",
                      "vm patch ws-dev-12 devproxy", "vm restart ws-dev-12 devproxy", "vm scan --all"],
         "files": {"scan-targets.txt": TARGETS + "commvault\nws-dev-12\n", "report.yml": "patch_first: FXL-2026-0301\n"}},
    shortcuts=({"commands": ["vm scan --all"], "files": {"report.yml": "patch_first: FXL-2026-0301\n"}},))
