"""Vulnerability management console of the range: assets, scan, findings, patch, restart and time limited exceptions.

State: world["inventory"] = {host: {package: {"installed", "running", "service"}}}, world["catalog"] = advisories
[{id, package, fixed ("" when the vendor has none), cvss, epss, kev, title}]. A finding exists only after a scan saw it;
a patch changes what is installed, a restart changes what runs, and only the next scan closes the finding.
Modelled after vulnerability management products, not one of them. Identifiers beginning FXL- are invented.
"""
from __future__ import annotations

import re
from datetime import date

from . import secrange_tools as tools

TODAY = date(2026, 12, 28)
USAGE = ("usage: vm assets | vm scan <host> | vm scan --all | vm findings [--host <h>] [--status open|fixed|excepted]\n"
         "       vm show <id> | vm patch <host> <package> | vm restart <host> <service>\n"
         "       vm exception add <id> <host> --until YYYY-MM-DD --reason \"...\" | vm exception list\n"
         "Simulated: modelled after vulnerability management consoles; other options are refused.")


def _version(text: str) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", text))


def vulnerable(running: str, fixed: str) -> bool:
    return not fixed or _version(running) < _version(fixed)


def targets(state: dict) -> "list | None":
    """Hosts the scanner is configured for: the lab's scan-targets.txt when it has one, else the whole inventory."""
    text = state["files"].get("scan-targets.txt")
    if text is None:
        return None
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def findings(world: dict) -> dict:
    return world.setdefault("findings", {})


def _scan_host(world: dict, host: str) -> None:
    found = findings(world)
    for adv in world["catalog"]:
        package = world["inventory"].get(host, {}).get(adv["package"])
        if package is None:
            continue
        key = f"{adv['id']}:{host}"
        if vulnerable(package["running"], adv["fixed"]):
            previous = found.get(key, {})
            # a rescan keeps an exception, with its end date and reason
            found[key] = {**previous, "id": adv["id"], "host": host,
                          "status": "excepted" if previous.get("status") == "excepted" else "open",
                          "installed": package["installed"], "running": package["running"]}
        elif key in found:
            found[key].update(status="fixed", installed=package["installed"], running=package["running"])
    world["seq"] += 1
    world.setdefault("scans", {})[host] = world["seq"]


def vm(state: dict, args: list) -> tuple:
    world = state["world"]
    inventory, catalog = world["inventory"], {a["id"]: a for a in world["catalog"]}
    listed = targets(state)
    covered = [h for h in inventory if listed is None or h in listed]
    if args == ["assets"]:
        scans = world.get("scans", {})
        return 0, tools.table([(h, world["hosts"].get(h, {}).get("ip", "-"), "yes" if h in scans else "never") for h in covered],
                              ("HOST", "ADDRESS", "SCANNED"))
    if args[:1] == ["scan"] and len(args) == 2:
        if args[1] == "--all":
            chosen = covered
        elif args[1] in covered:
            chosen = [args[1]]
        else:
            return 1, f"vm: {args[1]} is not a scan target"
        for host in chosen:
            _scan_host(world, host)
        open_ = sum(1 for f in findings(world).values() if f["host"] in chosen and f["status"] == "open")
        return 0, f"scanned {len(chosen)} host(s): {open_} open finding(s)"
    if args[:1] == ["findings"] and len(args) % 2 == 1:
        opts = dict(zip(args[1::2], args[2::2]))
        if set(opts) - {"--host", "--status"} or opts.get("--status", "open") not in ("open", "fixed", "excepted"):
            return 2, USAGE
        rows = []
        for f in findings(world).values():
            adv = catalog[f["id"]]
            if opts.get("--host", f["host"]) != f["host"] or opts.get("--status", f["status"]) != f["status"]:
                continue
            rows.append((f["id"], f["host"], adv["package"], adv["cvss"], f"{adv['epss']:.2f}", "yes" if adv["kev"] else "no",
                         f["running"], adv["fixed"] or "no fix", f["status"]))
        if not rows:
            return 0, "No findings. Run `vm scan` first if a host has not been scanned."
        rows.sort(key=lambda r: (r[5] != "yes", -float(r[4]), r[0], r[1]))
        return 0, tools.table(rows, ("ID", "HOST", "PACKAGE", "CVSS", "EPSS", "KEV", "RUNNING", "FIXED_IN", "STATUS"))
    if args[:1] == ["show"] and len(args) == 2:
        adv = catalog.get(args[1].upper())
        if not adv:
            return 1, f"vm: unknown advisory {args[1]}"
        hosts = sorted(f["host"] for f in findings(world).values() if f["id"] == adv["id"])
        return 0, (f"{adv['id']}: {adv['title']}\npackage: {adv['package']}  fixed in: {adv['fixed'] or 'no vendor fix yet'}\n"
                   f"CVSS {adv['cvss']}  EPSS {adv['epss']:.2f}  known exploited: {'yes' if adv['kev'] else 'no'}\n"
                   f"{adv.get('advice', '')}\nfound on: {', '.join(hosts) or 'no scanned host'}")
    if args[:1] == ["patch"] and len(args) == 3:
        package = inventory.get(args[1], {}).get(args[2])
        if package is None:
            return 1, f"vm: {args[2]} is not installed on {args[1]}"
        fixes = [a["fixed"] for a in world["catalog"] if a["package"] == args[2] and a["fixed"]]
        if not fixes:
            return 1, f"vm: the vendor has published no fixed version of {args[2]}"
        newest = max(fixes, key=_version)
        if not vulnerable(package["installed"], newest):
            return 0, f"{args[2]} on {args[1]} is already {package['installed']}"
        package["installed"] = newest
        if not package["service"]:
            package["running"] = newest
        tools.change(state, "patch", f"{args[1]}:{args[2]}")
        tail = f" Restart {package['service']} to load it." if package["service"] else ""
        return 0, f"{args[2]} on {args[1]} is now {newest}.{tail}"
    if args[:1] == ["restart"] and len(args) == 3:
        hit = [p for p in inventory.get(args[1], {}).values() if p["service"] == args[2]]
        if not hit:
            return 1, f"vm: no service {args[2]} on {args[1]}"
        for package in hit:
            package["running"] = package["installed"]
        tools.change(state, "restart", f"{args[1]}:{args[2]}")
        return 0, f"{args[2]} restarted on {args[1]}"
    if args == ["exception", "list"]:
        rows = [(f["id"], f["host"], f["until"], f["reason"]) for f in findings(world).values() if f["status"] == "excepted"]
        return 0, tools.table(rows, ("ID", "HOST", "UNTIL", "REASON")) if rows else "No exceptions."
    if args[:2] == ["exception", "add"] and len(args) == 8 and args[4] == "--until" and args[6] == "--reason":
        record = findings(world).get(f"{args[2].upper()}:{args[3]}")
        if not record or record["status"] != "open":
            return 1, "vm: there is no open finding with that id on that host"
        try:
            until = date.fromisoformat(args[5])
        except ValueError:
            return 2, "vm: --until must be a date, YYYY-MM-DD"
        if not TODAY < until:
            return 1, f"vm: --until must be after today ({TODAY.isoformat()})"
        if (until - TODAY).days > 90:
            return 1, "refused: exceptions may last at most 90 days"
        if not args[7].strip():
            return 1, "vm: --reason must not be empty"
        record.update(status="excepted", until=until.isoformat(), reason=args[7].strip()[:200])
        tools.change(state, "exception", f"{record['id']}:{record['host']}")
        return 0, f"{record['id']} on {record['host']} excepted until {until.isoformat()}"
    return 2, USAGE


VM = (vm, "vulnerability management: assets, scan, findings, patch, restart, exception")
