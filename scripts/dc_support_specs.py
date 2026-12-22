"""Lab text for the Dell-style field-support labs (dc2-*). See dc_support_lab_authoring.py for the field list.

All wording is original. Hints are progressive: tier 1 says where to look, tier 5 is one step short of the answer.
Everything is a simulated, Dell-style training model: it names the workflow shape, not Dell hardware or process.
"""

_TAGS = ["fix", "hands-on", "datacenter", "hardware", "physical", "support-case", "dell-style", "simulated"]
LIM = [
    "A training model of a Dell-style server and its support workflow, not Dell hardware, firmware or process: service tags, part numbers, "
    "finding codes (SIM-...), firmware versions and update-path rules are model values and were never compared with real Dell systems.",
    "Shipping, field-dispatch timing and warranty entitlement are simplified; a part arrives when the case says it is dispatched.",
]
ENV = ("FixitLab's DCIM floor console with Dell-style servers (service tags, an iDRAC-shaped BMC, a PERC-shaped RAID controller) and a support-case "
       "panel. Everything here is a training model; none of it is a real Dell system. Data Hall A racks R01 to R06, the MDF, and a NOC jump host on the management network.")


def _server(sid, host, rack, u):
    return {"id": sid, "role": "primary", "hostname": host, "persona": "baremetal",
            "physical_location": {"room": "Data Hall A", "rack": rack, "u_position": u}, "appears_in": ["datacenter", "terminal", "bmc"]}


def S(*servers):
    return list(servers)


WEB1 = _server("srv-r01-u12", "web-prod-01", "R01", 12)
WEB2 = _server("srv-r01-u14", "web-prod-02", "R01", 14)
DB = _server("srv-r02-u10", "db-prod-01", "R02", 10)
STORE = _server("srv-r04-u06", "storage-01", "R04", 6)
APP = _server("srv-r05-u10", "app-prod-01", "R05", 10)
EDGE = _server("srv-r06-u08", "edge-cache-01", "R06", 8)

SPECS = {
    "dc2-support-psu-case": {
        "lab_servers": S(WEB2), "environment": ENV, "limits": LIM, "tags": _TAGS + ["psu", "power"],
        "title": "web-prod-02: Lost Power-Supply Redundancy, Run the Support Case",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "High",
        "summary": "Run a support case end to end for a failed power supply: open it with the service tag, attach diagnostics, get the part dispatched, hot-swap it, pass the post-checks and close with the CMDB updated.",
        "symptom": "web-prod-02 (R01-U14) is still serving but runs on one power supply: its iDRAC logged PSU2 input lost. Support will only dispatch a part that diagnostics condemn, and the case must be closed with the new serial in the CMDB.",
        "objectives": [
            "Read the chassis service tag and open a case with the right symptom",
            "Run the matching ePSA suite and attach the report that condemns PSU2",
            "Dispatch the part, receive it against the packing slip and pass the field-visit prechecks",
            "Hot-swap PSU2 without taking the server down, recording the serial of the part you pulled",
            "Pass the post-checks, reconcile the CMDB and close the case",
        ],
        "hints": [
            (0, "A support case has a fixed order. Nothing later works until the earlier steps are on record, and the refusals tell you which step is missing."),
            (10, "Diagnostics come first and they must cover the symptom: a memory suite says nothing about a power supply. Run it from the BMC diagnostics panel while the host is up."),
            (25, "The case needs the chassis service tag, not the hostname. The dispatch only goes out for a part with a FAIL finding, and you receive it by typing the serial on the packing slip."),
            (40, "The prechecks read the live server: they want the tag you read off the chassis and a healthy second supply carrying the load. Replace PSU2 and record the serial listed for the part you pulled."),
            (60, "After the swap the post-checks list what is left: run the diagnostics again, sign in to the iDRAC (root / calvin) and clear the System Event Log, then run the post-checks. Sync the CMDB before you close, or the close is refused."),
        ],
        "solution": "ePSA Power on web-prod-02, open case psu_failure with its service tag, attach, dispatch PSU2, receive with the slip serial, prechecks, replace PSU2 with the pulled serial, ePSA Power again, iDRAC login + clear SEL, post-checks, CMDB sync, close.",
        "fail": "The case is not closed, PSU2 still carries its old serial, the server was disturbed, or another part was touched.",
        "learn": ["The support-case order: diagnostics, dispatch, receive, prechecks, replace, post-checks, close",
                  "Why a part is only dispatched on a FAIL finding and identified by serial",
                  "Keeping the CMDB in step with a part swap"],
    },
    "dc2-support-dimm-case": {
        "lab_servers": S(DB), "environment": ENV, "limits": LIM, "tags": _TAGS + ["dimm", "memory", "ecc"],
        "title": "db-prod-01: Failing DIMM C2, Support Case With a Planned Outage",
        "difficulty": "hard", "minutes": 25, "xp": 200, "priority": "High",
        "summary": "Open a support case for a DIMM with climbing ECC errors, prove the fault with diagnostics while the host is up, take the planned outage, replace the module under the case and close it with the CMDB updated.",
        "symptom": "db-prod-01 (R02-U10) logs thousands of correctable ECC errors a day on DIMM C2 and the iDRAC asserted predictive failure. A DIMM is not hot-swappable, so the visit needs a controlled shutdown.",
        "objectives": [
            "Run the memory diagnostics while the host is still up and attach the report to a memory case",
            "Dispatch the module the report names and receive it against the packing slip",
            "Shut the host down for the visit and pass the prechecks",
            "Open the chassis, replace C2 recording the serial you pulled, close up, power on and reach the OS",
            "Pass the post-checks, reconcile the CMDB and close the case",
        ],
        "hints": [
            (0, "The diagnostics need a running host, but the repair needs a stopped one. The order of those two matters."),
            (10, "Run the Memory (or Quick) suite first, open the case with the service tag and attach the report, then dispatch the module the report condemns."),
            (25, "The prechecks for an internal part want the host shut down. Power it off from the BMC tab before you run them; they fail with the reason if you forgot."),
            (40, "The replacement is refused with the host running or the cover shut. Service mode: extend the rails, open the cover; then replace C2 with the serial of the module you pulled."),
            (60, "Afterwards close the cover and retract the rails, power on, run POST so it reaches the OS, then repeat diagnostics, clear the SEL from an iDRAC session and run the post-checks. Sync the CMDB before closing."),
        ],
        "solution": "ePSA Memory, open memory_ecc case, attach, dispatch C2, receive, BMC power off, prechecks, rails + cover open, replace C2, close cover, retract rails, power on, POST, ePSA Memory, iDRAC login + clear SEL, post-checks, CMDB sync, close.",
        "fail": "The case is not closed, the DIMM was not replaced under the case, the host did not reach the OS, or another part was touched.",
        "learn": ["Hot-swap versus cold-swap parts and why the host must be down for a DIMM",
                  "Using diagnostics before a planned outage and again after it",
                  "POST as a post-repair verification"],
    },
    "dc2-support-drive-case": {
        "lab_servers": S(STORE), "environment": ENV, "limits": LIM, "tags": _TAGS + ["raid", "disk", "rebuild"],
        "title": "storage-01: Failed Drive PD3, Replace Under a Support Case and Rebuild",
        "difficulty": "hard", "minutes": 25, "xp": 210, "priority": "High",
        "summary": "Replace a failed drive under a support case without stopping the server, let the RAID5 set rebuild onto it, pass the post-checks (RAID must be optimal) and close with the CMDB updated.",
        "symptom": "storage-01 (R04-U06) is up but its DATA volume VD1 (RAID5) is degraded: drive PD3 failed with an uncorrectable media error. The OS volume is healthy and two other drives are fine.",
        "objectives": [
            "Run the Storage diagnostics and attach the report that condemns PD3",
            "Dispatch and receive the drive, then pass prechecks that confirm the rest of the set is online",
            "Hot-swap PD3 recording the serial of the drive you pulled, and watch the rebuild start",
            "Keep the RAID tab open until VD1 is optimal, then pass the post-checks",
            "Reconcile the CMDB with the new drive serial and close the case",
        ],
        "hints": [
            (0, "The RAID tab shows which member failed. The case wants the same fact from diagnostics, not from your reading of the tab."),
            (10, "Run the Storage suite, open the case with symptom drive_failure and attach the report. Only the failed drive qualifies for dispatch."),
            (25, "Drives are hot-swap, so the server stays up. The prechecks refuse if another member of the set is not online: that would be a double fault."),
            (40, "Replace PD3 with the serial of the drive you pulled. The controller starts rebuilding VD1 onto the new drive; it advances with the live scrape."),
            (60, "The post-checks refuse until VD1 is optimal. Wait for the rebuild, run the Storage diagnostics again, clear the SEL from an iDRAC session, then sync the CMDB and close."),
        ],
        "solution": "ePSA Storage, open drive_failure case, attach, dispatch PD3, receive, prechecks, replace PD3, wait for VD1 optimal, ePSA Storage, iDRAC login + clear SEL, post-checks, CMDB sync, close.",
        "fail": "The case is not closed, VD1 is not optimal on the new drive, the server was disturbed, or a destructive RAID operation was run.",
        "learn": ["Hot-swapping a RAID member and how the controller rebuilds onto it",
                  "Why RAID health is a post-check, not an assumption",
                  "Reading diagnostics to pick the right drive"],
    },
    "dc2-support-fan-case": {
        "lab_servers": S(APP), "environment": ENV, "limits": LIM, "tags": _TAGS + ["fan", "thermal"],
        "title": "app-prod-01: Dead Fan FAN3 Beside a Memory Warning",
        "difficulty": "medium", "minutes": 20, "xp": 170, "priority": "High",
        "summary": "Dispatch only what the diagnostics condemn: hot-swap the dead fan under a support case, confirm the thermals recover, pass the post-checks and close with the CMDB updated.",
        "symptom": "app-prod-01 (R05-U10) runs hot. The quick ePSA run shows a failed fan and, separately, a memory warning on DIMM A1. Only one of those is a failure.",
        "objectives": [
            "Run diagnostics and tell a FAIL finding from a WARN",
            "Open a fan case and dispatch the fan that failed, not the module that merely warns",
            "Hot-swap the fan, recording the serial of the one you pulled",
            "Confirm CPU and exhaust temperatures recover",
            "Pass the post-checks with a Thermal run that passes, reconcile the CMDB and close",
        ],
        "hints": [
            (0, "Not every finding is a reason to order a part. FAIL and WARN mean different things to support."),
            (10, "A Quick run shows everything; the Thermal suite shows only airflow and temperature. Open the case with the fan symptom and attach a report that covers it."),
            (25, "Dispatch refuses a part that is not a fan on a fan case, and refuses a WARN. Read the finding that says FAIL."),
            (40, "The prechecks check airflow margin and the chassis tag. Replace the fan with the serial of the one you pulled; temperatures settle at the next live scrape."),
            (60, "For the post-check use the Thermal suite: the Quick suite still reports the memory warning, which is a different ticket. Then clear the SEL from an iDRAC session, run the post-checks, sync the CMDB and close."),
        ],
        "solution": "ePSA Thermal, open fan_failure case, attach, dispatch FAN3, receive, prechecks, replace FAN3, temperatures recover, ePSA Thermal PASS, iDRAC login + clear SEL, post-checks, CMDB sync, close.",
        "fail": "The case is not closed, FAN3 was not replaced under the case, the CPUs still run hot, or another part was touched.",
        "learn": ["Separating FAIL from WARN findings", "Matching a diagnostic suite to the symptom", "Verifying thermals after a fan swap"],
    },
    "dc2-fw-bios-prereq-chain": {
        "lab_servers": S(EDGE), "environment": ENV, "limits": LIM, "tags": _TAGS + ["firmware", "bios", "idrac"],
        "title": "edge-cache-01: BIOS Security Advisory Needs the iDRAC Updated First",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "Medium",
        "summary": "Update BIOS and iDRAC in a supported order through the iDRAC, confirm the host boots, and leave everything else alone.",
        "symptom": "A security advisory requires BIOS 2.14.0 on edge-cache-01 (R06-U08). The iDRAC is at 5.10.50.00 and the BIOS image states a minimum iDRAC level. Updating in the wrong order is refused with the reason.",
        "objectives": [
            "Sign in to the iDRAC and attempt the BIOS update to read what it requires",
            "Update the iDRAC to the validated 6.10.30.00 release, not further",
            "Sign in again after the iDRAC restart and update the BIOS to 2.14.0",
            "Run POST after the reboot and confirm the inventory shows both new levels",
        ],
        "hints": [
            (0, "A refused update is information: it names the prerequisite instead of just saying no."),
            (10, "The iDRAC web method needs an authenticated session (root / calvin). The BIOS image needs a minimum iDRAC level."),
            (25, "Jumping the iDRAC to 7.x from an old release is also refused: it must be reached through 6.10.30.00. The advisory only asks for 6.10.30.00."),
            (40, "Updating the iDRAC restarts it and ends your session. Sign in again before the BIOS update."),
            (60, "After the BIOS update the host (edge-cache-01) rebooted: update the BMC to 6.10.30.00 first, then the BIOS to 2.14.0; open the BIOS tab and run POST. Do not clear CMOS and do not touch RAID or NIC firmware."),
        ],
        "solution": "iDRAC login on edge-cache-01, update BMC to 6.10.30.00 (method idrac), login again, update BIOS to 2.14.0, run POST.",
        "fail": "The iDRAC is below 6.10.30.00, the BIOS is not 2.14.0, POST did not reach the OS, or other firmware was changed.",
        "learn": ["Firmware prerequisite chains and update paths", "Why a controller restart ends sessions", "Verifying firmware through inventory and POST"],
    },
    "dc2-fw-nic-after-swap": {
        "lab_servers": S(WEB1), "environment": ENV, "limits": LIM, "tags": _TAGS + ["firmware", "nic", "cmdb"],
        "title": "web-prod-01: Link Flaps After a NIC Swap, the New Adapter Ships Old Firmware",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "Medium",
        "summary": "Find why a freshly replaced NIC still flaps, update its firmware through the iDRAC, prove the diagnostics now pass and leave the CMDB matching the inventory.",
        "symptom": "The previous shift replaced the NIC in web-prod-01 (R01-U12) and the port still flaps. The swap was recorded in the CMDB. The diagnostics, not the cable, hold the answer.",
        "objectives": [
            "Run the Network diagnostics and read the finding on NIC1",
            "Update the NIC firmware to the supported baseline or newer through the iDRAC",
            "Re-run the Network diagnostics and get a PASS",
            "Leave the CMDB firmware record matching the iDRAC inventory",
        ],
        "hints": [
            (0, "A new part is not automatically a current part. Look at what the Network diagnostics say about the adapter, not about the cable."),
            (10, "The finding names the firmware level the adapter ships with and the level the fleet needs."),
            (25, "Sign in to the iDRAC of web-prod-01 (root / calvin) and use the firmware update with component NIC and method idrac."),
            (40, "The newest NIC image has a BIOS prerequisite and will be refused; the baseline version (22.31.6) does not. Either order works, but only one needs no other change."),
            (60, "An old diagnostic report does not count: run the Network suite again after the update. Then sync the CMDB for web-prod-01, which still records the old firmware."),
        ],
        "solution": "ePSA Network on web-prod-01, iDRAC login, update NIC to 22.31.6 (method idrac), ePSA Network again (PASS), CMDB sync.",
        "fail": "The NIC firmware is below baseline, there is no passing diagnostic after the update, or the CMDB still differs from the inventory.",
        "learn": ["Replacement parts and firmware baselines", "Update prerequisites between components", "Reconciling firmware records in the CMDB"],
    },
    "dc2-epsa-triage": {
        "lab_servers": S(WEB1, APP, EDGE), "environment": ENV, "limits": LIM, "tags": _TAGS + ["diagnostics", "triage"],
        "title": "Three Servers Alert 'Degraded': Only One Has a Failed Part",
        "difficulty": "medium", "minutes": 20, "xp": 150, "priority": "Medium",
        "summary": "Run diagnostics on three servers raising the same generic alert, open a case only for the one whose report shows a failed part, and have the right module dispatched.",
        "symptom": "Monitoring flagged web-prod-01, app-prod-01 and edge-cache-01 as degraded with the same alert text. One has a failing DIMM, one has a slow fan that is only a warning, and one is healthy.",
        "objectives": [
            "Run the Quick suite on all three servers",
            "Read each report and decide which server has a FAIL finding",
            "Open a case for that server only and attach its report",
            "Have the failing module dispatched",
        ],
        "hints": [
            (0, "The alert text is identical, so it cannot tell you which server to open a case for. Diagnostics can."),
            (10, "Run the Quick suite on each server from its BMC diagnostics panel. The host has to be on."),
            (25, "Compare the results: one PASS, one WARN and one FAIL. Only a FAIL is a reason to open a case."),
            (40, "Open a memory_ecc case with the failing server's service tag and attach its Quick report."),
            (60, "Dispatch the part named in the FAIL finding; support refuses a part the report does not condemn. Do not replace anything: this lab ends at the dispatch."),
        ],
        "solution": "ePSA Quick on web-prod-01, app-prod-01 and edge-cache-01; open a memory_ecc case on app-prod-01, attach the Quick report, dispatch DIMM A1.",
        "fail": "A server was not diagnosed, a case was opened for the wrong server, the wrong part was dispatched, or a part was replaced.",
        "learn": ["Triage from diagnostics instead of alert text", "FAIL versus WARN versus PASS", "Not opening cases for healthy hardware"],
    },
    "dc2-idrac-crash-cart-ip": {
        "lab_servers": S(STORE), "environment": ENV, "limits": LIM, "tags": _TAGS + ["idrac", "crash-cart", "network"],
        "title": "storage-01: iDRAC Unreachable After a Motherboard Swap, Fix It at the Crash Cart",
        "difficulty": "medium", "minutes": 15, "xp": 130, "priority": "Medium",
        "summary": "Set the iDRAC address at the crash cart from the IPAM reservation and prove the NOC jump host can reach it.",
        "symptom": "storage-01 (R04-U06) lost its iDRAC settings with the motherboard and came back on factory defaults. IPAM reserves 10.90.0.57/24, gateway 10.90.0.1, VLAN 90 for it. The iDRAC is not on the network.",
        "objectives": [
            "Probe the iDRAC and read which checks fail",
            "Connect the crash cart to storage-01",
            "Set IP, netmask, gateway and VLAN from the IPAM reservation",
            "Probe again from the jump host and confirm it is reachable",
        ],
        "hints": [
            (0, "Probe first: each failed check names a setting that is wrong. A dead network path also tells you the fix cannot be done remotely."),
            (10, "With the iDRAC off the network the only way in is physical: the crash cart on the server."),
            (25, "The settings screen takes address, netmask, gateway and VLAN together; invalid values are rejected whole, nothing is half applied."),
            (40, "Use exactly the IPAM values: 10.90.0.57, 255.255.255.0, gateway 10.90.0.1, VLAN 90, dedicated NIC."),
            (60, "A probe from before the change does not prove anything. Probe again after you apply the settings on storage-01."),
        ],
        "solution": "Crash cart on storage-01, set iDRAC IP 10.90.0.57 / 255.255.255.0 / gateway 10.90.0.1 / VLAN 90, probe reachability.",
        "fail": "The iDRAC does not match the IPAM reservation, was not probed after the change, or another iDRAC or the host was disturbed.",
        "learn": ["Configuring an out-of-band controller at the crash cart", "What makes a management interface reachable: VLAN, subnet, gateway, uniqueness", "Verifying reachability from the right place"],
    },
    "dc2-idrac-mgmt-audit": {
        "lab_servers": S(WEB1, DB, APP, EDGE), "environment": ENV, "limits": LIM, "tags": _TAGS + ["idrac", "network", "audit"],
        "title": "Four iDRACs Silent on the Management Network: VLAN, Duplicate IP, Hung Controller",
        "difficulty": "hard", "minutes": 30, "xp": 220, "priority": "High",
        "summary": "Use the reachability probe to find three different causes across four iDRACs, fix each at the crash cart and prove all four answer.",
        "symptom": "The NOC lost four iDRACs. IPAM: web-prod-01 10.90.0.31 VLAN 90, app-prod-01 10.90.0.42, edge-cache-01 10.90.0.41, db-prod-01 10.90.0.35. The failing checks differ per server.",
        "objectives": [
            "Probe all four iDRACs and note which check fails on each",
            "Correct the VLAN on the server that tags the wrong one",
            "Resolve the duplicate address by moving the server IPAM does not assign it to",
            "Reset the hung iDRAC without stopping its host, then probe all four",
        ],
        "hints": [
            (0, "Probe each iDRAC: the failed check differs and tells you which of the three problems you are looking at."),
            (10, "One crash cart serves one server at a time. Work through the servers one after another."),
            (25, "Two iDRACs claim the same address; only one of them is the rightful owner according to IPAM. Move the other one."),
            (40, "A hung controller answers nothing, so its VLAN and address do not matter yet. Reset the iDRAC from the cart; the host keeps running."),
            (60, "After the fixes probe all four again (web-prod-01, app-prod-01, db-prod-01 and the fourth host): the server whose address you left alone recovers by itself once the duplicate is gone."),
        ],
        "solution": "Crash cart: web-prod-01 VLAN 90; app-prod-01 IP 10.90.0.42; db-prod-01 iDRAC reset; probe all four.",
        "fail": "One of the three faults is still present, an iDRAC was not probed after its fix, the rightful owner of an address was moved, or a host was stopped.",
        "learn": ["Diagnosing management-network faults from per-check results", "Resolving duplicate IPs against an IPAM record", "Resetting a hung BMC without an outage"],
    },
    "dc2-cmdb-swap-reconcile": {
        "lab_servers": S(WEB1, WEB2, APP, EDGE), "environment": ENV, "limits": LIM, "tags": _TAGS + ["cmdb", "inventory"],
        "title": "CMDB Out of Step With the Floor After Field Part Swaps",
        "difficulty": "hard", "minutes": 25, "xp": 200, "priority": "Medium",
        "summary": "Audit the CMDB against the iDRAC inventories, make every iDRAC reachable so inventory can be collected, reconcile the differences and make sure every swapped part has a history entry.",
        "symptom": "Three parts were swapped in the field and one disk was retired, but the CMDB was not fully updated. One of the servers cannot be inventoried because its iDRAC is off the management network.",
        "objectives": [
            "Run the CMDB audit and read each kind of difference",
            "Fix the iDRAC that blocks inventory collection",
            "Reconcile every drifted server, retiring the stale record only with confirmation",
            "Confirm each swapped part has a replacement-history entry with its new serial",
        ],
        "hints": [
            (0, "Audit first: it separates a changed serial from a record the iDRAC no longer sees."),
            (10, "An inventory collection from an unreachable iDRAC is refused. Probe the server that refuses and read the failing check."),
            (25, "That iDRAC needs a physical fix. Connect the crash cart and correct the VLAN to the one the switch port carries."),
            (40, "Sync per server. A record for a part the iDRAC does not see is only retired when you explicitly confirm the removal."),
            (60, "Two swaps were already logged by the field tech; one was not. The sync records the missing one as reconciled. Servers to sync are web-prod-02, app-prod-01 and edge-cache-01 (edge-cache-01 also needs its VLAN fixed from the crash cart first). Run the audit again to confirm nothing is left."),
        ],
        "solution": "CMDB audit; crash cart on edge-cache-01 and set VLAN 90; sync web-prod-02, app-prod-01, edge-cache-01; sync web-prod-01 with confirm_removed.",
        "fail": "The CMDB still differs from an iDRAC inventory, a swapped part lacks a history entry, or a part was physically replaced instead.",
        "learn": ["CMDB drift: serial mismatches versus stale records", "Why inventory collection depends on out-of-band reachability", "Recording undocumented swaps"],
    },
}
