"""Name resolution, DHCP and firewall labs: stale DNS records, zone transfer, DHCP exhaustion, DHCP authorisation, RDP blocked."""

from __future__ import annotations

from . import windows_model as m
from .windows_labs import W, WORLD, add_host, give_modules, prep, register, seen, seen_event, yes
from .windows_ps_roles import transfer_allowed

ZONE = m.DOMAIN


def _dyn(name, ip, ts):
    return {"name": name, "type": "A", "data": ip, "ttl": 1200, "ts": ts}


def _static(name, ip):
    return {"name": name, "type": "A", "data": ip, "ttl": 3600, "ts": 0}


# ═════ 3. win-dns-stale-records ══════════════════════════════════════════════════════════════════════════════════════

STALE = {("app01", "10.0.1.55"), ("oldprinter", "10.0.1.80"), ("wks-17", "10.0.2.117")}


def _setup_dns_stale(state):
    world, win = prep(state, "DC01", modules=("DnsServer", "ActiveDirectory", "GroupPolicy"))
    t = win["clock"]
    win["dns"]["zones"][ZONE] = {
        "type": "Primary", "ds": True, "dynamic": "Secure", "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0},
        "serial": 118, "secure_secondaries": "NoTransfer", "secondary_servers": [], "notify": "NoNotify", "notify_servers": [],
        "records": [_static("dc01", "10.0.1.10"), _static("dc02", "10.0.1.11"), _static("fs01", "10.0.1.20"), _static("intranet", "10.0.1.15"),
                    _dyn("app01", "10.0.1.15", t - 2 * 3600), _dyn("app01", "10.0.1.55", t - 45 * 86400), _dyn("oldprinter", "10.0.1.80", t - 60 * 86400),
                    _dyn("wks-17", "10.0.2.117", t - 38 * 86400), _dyn("wks-22", "10.0.2.122", t - 1 * 86400),
                    {"name": "wiki", "type": "CNAME", "data": "app01.corp.fixitlab.local.", "ttl": 3600, "ts": 0}]}
    win["dns"]["cache"]["app01.corp.fixitlab.local"] = {"data": ["10.0.1.55"], "exp": t + 1100}


def _zone(state):
    return m.zone(W(state), ZONE)


def _app01_ips(state):
    return sorted(r["data"] for r in _zone(state)["records"] if r["name"] == "app01" and r["type"] == "A")


def _aging_cfg(state):
    z = _zone(state)
    s = W(state)["dns"]["scavenging"]
    ok = z["aging"]["enabled"] and s["interval_h"] > 0
    return yes(ok, "aging is " + ("on" if z["aging"]["enabled"] else "off") + " for the zone and server scavenging is " + ("on" if s["interval_h"] > 0 else "off"))


def _cache_clean(state):
    c = W(state)["dns"]["cache"].get("app01.corp.fixitlab.local")
    return not c or c["exp"] <= W(state)["clock"] or c["data"] == ["10.0.1.15"]


def _dns_last(state):
    if _app01_ips(state) != ["10.0.1.15"]:
        return False, f"the zone still answers app01 with {', '.join(_app01_ips(state))}"
    return yes(_cache_clean(state), "this server's DNS client cache still holds the old answer for app01 (it ignores the zone until the entry expires or is cleared)")


def _dns_collateral(state):
    for r in W(state).get("dns_removed", []):
        if r["static"] or (r["name"], r["data"]) not in STALE:
            return False, f"record {r['name']} {r['data']} was removed but it was not a stale dynamic record"
    return True, ""


register(
    "win-dns-stale-records", title="app01 resolves to an old address: stale DNS records and no scavenging",
    ticket="Users of app01 get connection timeouts about half the time. nslookup app01 returns two addresses and one of them (10.0.1.55) belongs to a server that was retired weeks ago. "
           "Dynamic DNS records are never cleaned up in corp.fixitlab.local. Remove the stale answer, make sure stale dynamic records are cleaned up automatically from now on "
           "(without risking live records), and prove app01 now resolves only to 10.0.1.15. You are on DC01, the DNS server.",
    setup=_setup_dns_stale,
    tasks=[
        ("look", "Inspect the zone's records and the scavenging/aging settings before changing anything",
         "Get-DnsServerResourceRecord -ZoneName corp.fixitlab.local, then Get-DnsServerScavenging and Get-DnsServerZoneAging.",
         lambda s: yes(seen(s, "dns_records") and (seen(s, "dns_scavenging") or seen(s, "dns_zone_aging")), "look at the zone's records and the scavenging/aging settings first")),
        ("aging_on", "Aging is enabled on the zone and scavenging is enabled on the server, with safe intervals",
         "Set-DnsServerScavenging (interval) and Set-DnsServerZoneAging -Aging $true. Keep refresh plus no-refresh at three days or more or live records would be scavenged.",
         lambda s: _aging_cfg(s) if _zone(s)["aging"]["refresh_h"] + _zone(s)["aging"]["norefresh_h"] >= 72 else (False, "the refresh and no-refresh intervals are too short: live records could be scavenged")),
        ("stale_gone", "The stale app01 record (10.0.1.55) is removed and the live one (10.0.1.15) remains",
         "Newly enabled aging does not scavenge until the zone's AvailForScavengeTime, so remove the one stale record yourself with Remove-DnsServerResourceRecord (specify -RecordData).",
         lambda s: yes(_app01_ips(s) == ["10.0.1.15"], f"app01 currently has: {', '.join(_app01_ips(s)) or 'no A record'}")),
        ("proof", "app01 resolves only to 10.0.1.15, including from this server's resolver cache",
         "Check with Resolve-DnsName app01 and nslookup app01. nslookup asks the server directly; Resolve-DnsName uses the client cache, which keeps the old answer until cleared (Clear-DnsClientCache).",
         lambda s: (False, "remove the stale record and enable aging/scavenging first") if not (_aging_cfg(s)[0] and _app01_ips(s) == ["10.0.1.15"]) else _dns_last(s)),
    ],
    constraints=[
        _dns_collateral,
        lambda s: yes(_zone(s) is not None and {"dc01", "dc02", "fs01", "intranet"} <= {r["name"] for r in _zone(s)["records"]}, "a static record or the zone itself was removed"),
        lambda s: yes(_zone(s)["aging"]["refresh_h"] + _zone(s)["aging"]["norefresh_h"] >= 72, "refresh plus no-refresh interval is under three days"),
    ],
    limitations=["Only A, CNAME, NS and SOA records are modelled; DDNS registration of new clients is not modelled.",
                 "Scavenging respects the zone's AvailForScavengeTime but runs only when you start it (the scheduled run is not modelled)."])


# ═════ 4. dns-zone-transfer-failed ═══════════════════════════════════════════════════════════════════════════════════

PZ = "partners.fixitlab.local"


def _setup_zone_transfer(state):
    world, win = prep(state, "DC01", modules=("DnsServer", "ActiveDirectory", "GroupPolicy"))
    t = win["clock"]
    win["dns"]["zones"][PZ] = {
        "type": "Primary", "ds": False, "dynamic": "None", "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0}, "serial": 42,
        "secure_secondaries": "NoTransfer", "secondary_servers": [], "notify": "NoNotify", "notify_servers": [],
        "records": [_static("@", "10.0.1.30"), _static("sftp", "10.0.1.31"), _static("api", "10.0.1.32"),
                    {"name": "@", "type": "NS", "data": "dc01.corp.fixitlab.local.", "ttl": 3600, "ts": 0}]}
    win["dns"]["secondary"] = {PZ: {"type": "Secondary", "status": "expired", "serial": 38, "masters": ["10.0.1.10"], "records": [], "aging": {"enabled": False, "refresh_h": 168, "norefresh_h": 168, "avail": 0}}}
    for hrs in (30, 20, 10):
        m.add_event(win, "DC02", "DNS Server", 6525, "Warning", "Microsoft-Windows-DNS-Server-Service",
                    f"The DNS server received a zone transfer request for secondary zone {PZ} that was refused by the master DNS server at 10.0.1.10.", ts=t - hrs * 3600)
        m.add_event(win, "DC01", "DNS Server", 6525, "Warning", "Microsoft-Windows-DNS-Server-Service",
                    f"A zone transfer request from 10.0.1.11 for zone {PZ} was refused because zone transfers to this server are not allowed.", ts=t - hrs * 3600)
    m.add_event(win, "DC02", "DNS Server", 6527, "Error", "Microsoft-Windows-DNS-Server-Service",
                f"Zone {PZ} expired before it could obtain a successful zone transfer or update from a master server acting as its source for the zone. The zone has been shut down.", ts=t - 2 * 3600)


def _pz(state):
    return m.zone(W(state), PZ)


def _sec(state):
    return W(state)["dns"]["secondary"][PZ]


def _transfer_secure(state):
    z = _pz(state)
    ok = transfer_allowed(W(state), PZ, "10.0.1.11") and z["secure_secondaries"] != "TransferAnyServer"
    return yes(ok, "the primary zone does not allow a transfer to DC02 (10.0.1.11) -- or it allows any server, which is not acceptable")


def _notify_ok(state):
    z = _pz(state)
    return yes(z["notify"] == "Notify" or (z["notify"] == "NotifyServers" and "10.0.1.11" in z["notify_servers"]), "the primary does not notify DC02 when the zone changes, so it would drift again")


register(
    "dns-zone-transfer-failed", title="The secondary copy of partners.fixitlab.local expired",
    ticket="DC02 stopped answering for partners.fixitlab.local: its secondary copy expired. DC02's DNS Server log shows the zone transfer was refused by the master DC01. Find out why DC01 "
           "refuses, fix it on the primary without opening transfers to every server, make the primary notify DC02 of changes, and get DC02's copy loaded and current. You are on DC01.",
    setup=_setup_zone_transfer,
    tasks=[
        ("read_logs", "Read the DNS Server logs and the zone's transfer settings",
         "Get-WinEvent on the DNS Server log (events 6525 refused, 6527 expired) on DC01 and DC02, and Get-DnsServerZone partners.fixitlab.local | Format-List *.",
         lambda s: yes(any(e["kind"] == "event" and "dns server" in str(e.get("log", "")).lower() for e in W(s)["evidence"]) or seen(s, "dns_zone"), "check the DNS Server event log or the zone's settings first")),
        ("allow_secure", "The primary allows zone transfers to DC02 only (not to any server)",
         "Set-DnsServerPrimaryZone -SecureSecondaries TransferToSecureServers -SecondaryServers 10.0.1.11 (or transfer to the NS servers if DC02 has an NS record).", _transfer_secure),
        ("notify", "The primary notifies DC02 of changes", "Set-DnsServerPrimaryZone -Notify (Notify or NotifyServers with DC02's address).", _notify_ok),
        ("secondary_loaded", "DC02's secondary zone is running and has the primary's current serial",
         "Ask DC02 to pull the zone: Start-DnsServerZoneTransfer -Name partners.fixitlab.local -ComputerName DC02 -FullTransfer.",
         lambda s: (False, "the primary still refuses DC02") if not _transfer_secure(s)[0] else yes(
             _sec(s)["status"] == "running" and _sec(s)["serial"] == _pz(s)["serial"] and len(_sec(s)["records"]) == len(_pz(s)["records"]),
             "DC02's secondary zone has not loaded the primary's data yet")),
    ],
    constraints=[
        lambda s: yes(_pz(s)["secure_secondaries"] != "TransferAnyServer", "zone transfers were opened to any server"),
        lambda s: yes(len(_pz(s)["records"]) == 4 and _pz(s)["dynamic"] == "None", "the primary zone's data or dynamic-update setting was changed"),
    ],
    limitations=["One primary and one secondary server are modelled; IXFR, zone signing and AD-integrated replication are not.",
                 "Event IDs 6525 and 6527 follow Microsoft documentation; message wording is shortened."])


# ═════ 5. dhcp-scope-exhausted ═══════════════════════════════════════════════════════════════════════════════════════

GUEST = "10.0.5.0"
STAFF = "10.0.6.0"


def _dhcp_services(world):
    world["services"].append({"name": "DHCPServer", "display": "DHCP Server", "status": "running", "startup": "automatic", "depends_on": ["RpcSs"], "logon": "NT AUTHORITY\\LocalService"})


def _setup_dhcp_exhausted(state):
    world, win = prep(state, "DHCP01", modules=("DhcpServer", "DnsServer"), roles=("DHCP",), ip="10.0.1.12")
    _dhcp_services(world)
    t = win["clock"]
    d = win["dhcp"]
    d.update(authorized=True, service_aware=True, dc_list=[{"ip": "10.0.1.12", "dns": "dhcp01.corp.fixitlab.local"}])
    leases = [{"ip": f"10.0.5.{n}", "name": f"guest-{n}", "mac": f"aa:bb:cc:00:{n:02x}:01", "expires": t + 6 * 86400} for n in list(range(50, 55)) + list(range(61, 81))]
    d["scopes"][GUEST] = {"name": "Guest-WiFi", "mask": "255.255.255.0", "start": "10.0.5.50", "end": "10.0.5.80", "state": "Active", "lease_h": 192, "exclusions": [],
                          "leases": leases, "reservations": [{"ip": f"10.0.5.{n}", "mac": f"de:ad:be:ef:00:{n:02x}", "name": f"printer-{n}"} for n in range(55, 61)]}
    d["scopes"][STAFF] = {"name": "Staff-WiFi", "mask": "255.255.255.0", "start": "10.0.6.20", "end": "10.0.6.200", "state": "Active", "lease_h": 8, "exclusions": [],
                          "leases": [{"ip": f"10.0.6.{n}", "name": f"staff-{n}", "mac": f"cc:00:00:00:{n:02x}:02", "expires": t + 3 * 3600} for n in range(20, 80)], "reservations": []}
    d["waiting"] = [{"scope": GUEST, "name": f"visitor-{i}", "mac": f"f0:f0:f0:00:{i:02x}:09"} for i in range(1, 9)]
    m.add_event(win, "DHCP01", "System", 1376, "Warning", "Microsoft-Windows-DHCP-Server", "Scope Guest-WiFi (10.0.5.0) has no free addresses left to lease.", ts=t - 3600)


def _gs(state):
    return W(state)["dhcp"]["scopes"][GUEST]


def _free_pct(state):
    st = m.scope_stats(_gs(state))
    return 100.0 * st["free"] / max(1, st["total"] - st["excluded"]), st


def _dhcp_serves_all(state):
    return yes(not W(state)["dhcp"]["waiting"], f"{len(W(state)['dhcp']['waiting'])} client(s) are still waiting for an address")


register(
    "dhcp-scope-exhausted", title="The guest Wi-Fi DHCP scope has no free addresses",
    ticket="Visitors cannot get an address on the guest Wi-Fi (they self-assign 169.254.x.x). The Guest-WiFi scope 10.0.5.0/24 is 100% in use: its range is only 10.0.5.50-10.0.5.80 and "
           "each lease is held for 8 days, so every visitor device ties up an address for a week. Addresses 10.0.5.1-10.0.5.29 and 10.0.5.251-254 are static infrastructure, and printers "
           "have reservations in the scope. Fix the scope properly and make sure the waiting visitors get leases. You are on DHCP01.",
    setup=_setup_dhcp_exhausted,
    tasks=[
        ("measure", "Look at the scope's statistics and leases before changing anything",
         "Get-DhcpServerv4ScopeStatistics, Get-DhcpServerv4Lease -ScopeId 10.0.5.0 and the reservations.",
         lambda s: yes(seen(s, "dhcp_stats") or seen(s, "dhcp_leases"), "look at the scope's statistics first")),
        ("short_lease", "Guest leases are short (one day or less)",
         "Set-DhcpServerv4Scope -ScopeId 10.0.5.0 -LeaseDuration with a short value such as 04:00:00.", lambda s: yes(_gs(s)["lease_h"] <= 24, f"the lease duration is still {_gs(s)['lease_h']:.0f} hours")),
        ("room", "At least 25% of the scope's usable addresses are free, inside the allowed range",
         "Widen the range with Set-DhcpServerv4Scope -StartRange/-EndRange: stay out of the static infrastructure addresses.",
         lambda s: yes(_free_pct(s)[0] >= 25, f"only {_free_pct(s)[0]:.0f}% of the scope is free")),
        ("served", "The waiting visitor devices all get an address", "Once the scope has free addresses the DHCP server leases to waiting clients; confirm no client is left waiting.",
         lambda s: (False, "shorten the lease and widen the range first") if not (_gs(s)["lease_h"] <= 24 and _free_pct(s)[0] >= 25) else _dhcp_serves_all(s)),
    ],
    constraints=[
        lambda s: yes(m.ip_to_int(_gs(s)["start"]) >= m.ip_to_int("10.0.5.30") and m.ip_to_int(_gs(s)["end"]) <= m.ip_to_int("10.0.5.250"), "the scope now includes static infrastructure addresses"),
        lambda s: yes(_gs(s)["state"] == "Active", "the scope was deactivated"),
        lambda s: yes(len(_gs(s)["reservations"]) == 6 and W(s)["dhcp"]["scopes"][STAFF]["end"] == "10.0.6.200" and W(s)["dhcp"]["scopes"][STAFF]["lease_h"] == 8, "reservations or the Staff-WiFi scope were changed"),
        lambda s: yes(not W(s).get("dhcp_leases_purged"), "all leases were purged: that disconnects every visitor instead of fixing the scope"),
    ],
    limitations=["Leases are held for the lease duration over the lab clock; lease renewals and conflict detection are not modelled.",
                 "One DHCP server (no failover) is modelled."])


# ═════ 6. win-dhcp-server-not-authorized ═════════════════════════════════════════════════════════════════════════════

BR = "10.0.7.0"


def _setup_dhcp_unauth(state):
    world, win = prep(state, "DHCP01", modules=("DhcpServer", "DnsServer", "ActiveDirectory"), roles=("DHCP",), ip="10.0.1.12")
    _dhcp_services(world)
    t = win["clock"]
    d = win["dhcp"]
    d.update(authorized=False, service_aware=False, dc_list=[])
    d["scopes"][BR] = {"name": "Branch-Office", "mask": "255.255.255.0", "start": "10.0.7.50", "end": "10.0.7.150", "state": "InActive", "lease_h": 24, "exclusions": [], "leases": [], "reservations": []}
    d["waiting"] = [{"scope": BR, "name": f"branch-pc-{i}", "mac": f"0a:0b:0c:00:{i:02x}:07"} for i in range(1, 6)]
    for hrs in (6, 3, 1):
        m.add_event(win, "DHCP01", "System", 1046, "Error", "Microsoft-Windows-DHCP-Server",
                    "The DHCP/BINL service on the local machine, belonging to the Windows Administrative domain corp.fixitlab.local, has determined that it is not authorized to start. "
                    "It has stopped servicing clients. The following are some possible reasons for this: the machine is a domain member that is not authorized in Active Directory.", ts=t - hrs * 3600)


def _bs(state):
    return W(state)["dhcp"]["scopes"][BR]


def _authorized(state):
    d = W(state)["dhcp"]
    return yes(d["authorized"] and any(x["ip"] == "10.0.1.12" for x in d["dc_list"]), "DHCP01 is not in the list of authorized DHCP servers in Active Directory")


register(
    "win-dhcp-server-not-authorized", title="The new DHCP server will not hand out addresses",
    ticket="The DHCP role on DHCP01 was installed and a Branch-Office scope created, but branch clients get no addresses. The System log is full of DHCP errors. Work out why the server "
           "is not serving clients, fix both causes (server and scope) properly, and confirm that the waiting branch PCs get leases. You are on DHCP01.",
    setup=_setup_dhcp_unauth,
    tasks=[
        ("read_event", "Read the DHCP Server events in the System log (and the authorised server list)",
         "Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-DHCP-Server'} and Get-DhcpServerInDC.",
         lambda s: yes(seen_event(s, "DHCP01", 1046) or seen(s, "dhcp_in_dc"), "read the DHCP events (1046) or the authorised server list first")),
        ("authorized", "DHCP01 is authorised in Active Directory",
         "Add-DhcpServerInDC (with DHCP01's own name and address; you cannot authorise a different name).", _authorized),
        ("scope_active", "The Branch-Office scope is Active", "Set-DhcpServerv4Scope -ScopeId 10.0.7.0 -State Active.",
         lambda s: yes(_bs(s)["state"] == "Active", "the scope is still InActive")),
        ("served", "Every waiting branch PC has a lease", "With the server authorised and the scope active the DHCP service leases to the waiting clients.",
         lambda s: (False, "authorise the server and activate the scope first") if not (_authorized(s)[0] and _bs(s)["state"] == "Active") else yes(
             not W(s)["dhcp"]["waiting"], f"{len(W(s)['dhcp']['waiting'])} PCs are still waiting")),
    ],
    constraints=[
        lambda s: yes(len(W(s)["dhcp"]["dc_list"]) == 1 and W(s)["dhcp"]["dc_list"][0]["ip"] == "10.0.1.12", "an unexpected entry exists in the authorised server list"),
        lambda s: yes((m.find_service(WORLD(s), "DHCP01", "DHCPServer") or {}).get("status") == "running" and m.find_service(WORLD(s), "DHCP01", "DHCPServer")["startup"] != "disabled", "the DHCP Server service was stopped or disabled"),
        lambda s: yes(set(W(s)["dhcp"]["scopes"]) == {BR}, "scopes were added or removed"),
    ],
    limitations=["AD replication of the authorisation is instant; the one-minute authorisation check is not modelled. Event IDs 1046/1047 follow Microsoft documentation and "
                 "which ID follows authorisation varies by Windows version."])


# ═════ 12. win-firewall-rdp-blocked ══════════════════════════════════════════════════════════════════════════════════

MGMT = "10.0.2.0/24"


def _rule(name, display, group, enabled, action, port="3389", remote="Any", proto="TCP", profiles=("Domain", "Private", "Public"), direction="Inbound"):
    return {"name": name, "display": display, "group": group, "enabled": enabled, "action": action, "local_port": port, "remote": remote, "protocol": proto, "profiles": list(profiles),
            "direction": direction}


def _setup_firewall_rdp(state):
    world, win = prep(state, "WIN-SRV-APP01", modules=("NetSecurity",), ip="10.0.1.15")
    world["services"].append({"name": "TermService", "display": "Remote Desktop Services", "status": "running", "startup": "manual", "depends_on": ["RpcSs"], "logon": "NT AUTHORITY\\NetworkService"})
    add_host(win, "GUEST-WS09", "10.0.7.9", "client")
    t = win["clock"]
    win["registry"]["HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\fDenyTSConnections"] = 1
    win["firewall"]["rules"] = [
        _rule("RemoteDesktop-UserMode-In-TCP", "Remote Desktop - User Mode (TCP-In)", "Remote Desktop", False, "Allow"),
        _rule("RemoteDesktop-UserMode-In-UDP", "Remote Desktop - User Mode (UDP-In)", "Remote Desktop", False, "Allow", proto="UDP"),
        _rule("RemoteDesktop-Shadow-In-TCP", "Remote Desktop - Shadow (TCP-In)", "Remote Desktop", False, "Allow", port="Any"),
        _rule("TEMP-PENTEST-BLOCK-3389", "TEMP pentest - block RDP from management", "", True, "Block", remote=MGMT),
        _rule("CoreNet-ICMP4-In", "Core Networking - Echo Request (ICMPv4-In)", "Core Networking", True, "Allow", port="Any", proto="ICMPv4"),
        _rule("WINRM-HTTP-In-TCP", "Windows Remote Management (HTTP-In)", "Windows Remote Management", True, "Allow", port="5985", remote=MGMT, profiles=("Domain", "Private")),
    ]
    m.add_event(win, "WIN-SRV-APP01", "System", 7036, "Information", "Service Control Manager", "The Remote Desktop Services service entered the running state.", ts=t - 3 * 3600)


def _fw(state):
    return W(state)["firewall"]["rules"]


def _rdp_enabled(state):
    return yes(int(W(state)["registry"].get("HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server\\fDenyTSConnections", 1)) == 0, "Remote Desktop is not enabled (fDenyTSConnections is 1)")


def _fw_rules_ok(state):
    allow = [r for r in _fw(state) if r["enabled"] and r["action"] == "Allow" and r["direction"] == "Inbound" and r["protocol"] == "TCP" and str(r["local_port"]) in ("3389", "Any") and r["name"] != "WINRM-HTTP-In-TCP"]
    block = [r for r in _fw(state) if r["enabled"] and r["action"] == "Block" and str(r["local_port"]) in ("3389", "Any")]
    if block:
        return False, f"an enabled Block rule still covers RDP ('{block[0]['display']}'); Block beats Allow"
    if not any(r["remote"] == MGMT or r["remote"] in ("10.0.2.0/255.255.255.0",) for r in allow):
        return False, "no enabled Allow rule opens TCP 3389 to the management subnet"
    return True, ""


def _tcp(state, src):
    return m.tcp_test(WORLD(state), src, "WIN-SRV-APP01", 3389)


register(
    "win-firewall-rdp-blocked", title="Nobody can RDP to WIN-SRV-APP01 from the admin workstation",
    ticket="Admins cannot connect to WIN-SRV-APP01 over Remote Desktop from ADMIN-WS01 (10.0.2.10). Security's rules: RDP must be reachable only from the management subnet 10.0.2.0/24, "
           "the Windows Defender Firewall must stay on for every profile, and nothing outside the management subnet may reach port 3389. Find every reason the connection fails and fix "
           "them properly. You are on WIN-SRV-APP01; ADMIN-WS01 and GUEST-WS09 are reachable with Invoke-Command to test from.",
    setup=_setup_firewall_rdp,
    tasks=[
        ("test_from_client", "Reproduce the failure from ADMIN-WS01 and look at the firewall rules",
         "Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-NetConnection -ComputerName WIN-SRV-APP01 -Port 3389 }, then Get-NetFirewallRule -DisplayGroup 'Remote Desktop'.",
         lambda s: yes(any(e["kind"] == "tcp_test" and str(e.get("dst", "")).lower() == "win-srv-app01" and str(e.get("port")) == "3389" for e in W(s)["evidence"]) or seen(s, "fw_rules"), "test the port from the admin workstation or read the firewall rules first")),
        ("rdp_on", "Remote Desktop is enabled on the server", "The setting is the fDenyTSConnections value under HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server (0 allows connections).", _rdp_enabled),
        ("fw_rules", "Firewall: an Allow rule for RDP scoped to the management subnet, and no Block rule in the way",
         "Enable-NetFirewallRule -DisplayGroup 'Remote Desktop' opens it to Any: also scope it with Set-NetFirewallRule -RemoteAddress 10.0.2.0/24. A Block rule overrides Allow: remove or disable it.", _fw_rules_ok),
        ("end_to_end", "ADMIN-WS01 can connect, and a computer outside the management subnet cannot",
         "Re-run Test-NetConnection from ADMIN-WS01 (should succeed) and from GUEST-WS09 (should fail).",
         lambda s: (False, "fix the setting and the firewall rules first") if not (_rdp_enabled(s)[0] and _fw_rules_ok(s)[0]) else (
             (False, "ADMIN-WS01 still cannot connect: " + _tcp(s, "ADMIN-WS01")[1]) if not _tcp(s, "ADMIN-WS01")[0] else yes(not _tcp(s, "GUEST-WS09")[0], "GUEST-WS09 (outside the management subnet) can also reach RDP: scope the rule"))),
    ],
    constraints=[
        lambda s: yes(all(W(s)["firewall"]["profiles"].values()), "a firewall profile was turned off"),
        lambda s: yes((m.find_service(WORLD(s), "WIN-SRV-APP01", "TermService") or {}).get("status") == "running", "the Remote Desktop Services service was stopped"),
        lambda s: yes(any(r["name"] == "WINRM-HTTP-In-TCP" and r["enabled"] for r in _fw(s)), "an unrelated firewall rule (WinRM) was removed or disabled"),
    ],
    limitations=["Only inbound TCP rules on the Domain profile are evaluated; IPsec rules, program rules and per-profile network location detection are not modelled.",
                 "The remote hosts are reachable only for Test-NetConnection style probes."])
