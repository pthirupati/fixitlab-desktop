"""The 50 correlation rules of the SOC console.

A rule is a search (the console's SPL subset) plus an optional aggregation: group the matching rows by one or more
fields and fire when a group reaches `threshold` rows (or distinct values of `distinct`) inside `window` minutes. Rules
only read the indexed logs; they never change an alert or a grade.
"""
from __future__ import annotations

from datetime import datetime, timezone


def _r(rid, severity, technique, name, query, by=(), threshold=1, window=0, distinct=""):
    return {"id": rid, "severity": severity, "technique": technique, "name": name, "query": query,
            "by": list(by), "threshold": threshold, "window": window, "distinct": distinct}


RULES = [
    # authentication
    _r("CR-001", "high", "T1110.001", "SSH brute force from one source", 'event=ssh_login outcome=failure', ("src_ip",), 5, 10),
    _r("CR-002", "critical", "T1110", "SSH success from a source that was failing", 'event=ssh_login outcome=success method=password src_ip!=10.*'),
    _r("CR-003", "high", "T1110.003", "Password spray: one source, many accounts", 'outcome=failure (event=ssh_login OR event=signin OR event=vpn_login OR event=4625)', ("src_ip",), 4, 30, "user"),
    _r("CR-004", "medium", "T1110.001", "Repeated Windows logon failures for one account", 'event=4625', ("user",), 5, 10),
    _r("CR-005", "medium", "T1078", "Root or administrator logon over SSH", 'event=ssh_login outcome=success (user=root OR user=administrator)'),
    _r("CR-006", "high", "T1621", "MFA push bombing", 'event=mfa (outcome=failure OR outcome=denied)', ("user",), 3, 10),
    _r("CR-007", "high", "T1078", "Sign-in for one account from several sources", '(event=signin OR event=vpn_login) outcome=success', ("user",), 2, 60, "src_ip"),
    _r("CR-008", "medium", "T1133", "VPN logon", 'event=vpn_login outcome=success src_ip!=10.*'),
    _r("CR-009", "high", "T1098", "Member added to a privileged group", '(event=4728 OR event=4732 OR event=4756)'),
    _r("CR-010", "medium", "T1136", "Account created", '(event=4720 OR event=create) OR message="*useradd*"'),
    _r("CR-011", "medium", "T1021.002", "Network logon to many hosts by one account", '(event=4624 OR event=5140) user=*', ("user",), 3, 15, "host"),
    _r("CR-012", "high", "T1070.001", "Windows security log cleared", 'event=1102 OR message="*audit log was cleared*"'),
    # endpoint
    _r("CR-013", "high", "T1059.001", "Encoded PowerShell command", '"powershell" ("-enc" OR "-encodedcommand")'),
    _r("CR-014", "critical", "T1566.001", "Office application started a shell", '(process=powershell* OR process=cmd.exe OR process=wscript.exe) (parent=winword.exe OR parent=excel.exe OR parent=outlook.exe)'),
    _r("CR-015", "critical", "T1003.001", "Credential dumping tool or LSASS access", '"mimikatz" OR "lsass" OR "sekurlsa"'),
    _r("CR-016", "medium", "T1543.003", "New Windows service installed", 'event=7045'),
    _r("CR-017", "medium", "T1053.005", "Scheduled task created", 'event=4698 OR message="*schtasks /create*"'),
    _r("CR-018", "critical", "T1490", "Shadow copies or backups deleted", 'event=vss OR "vssadmin delete" OR "wbadmin delete"'),
    _r("CR-019", "critical", "T1486", "Mass file rename", 'event=rename'),
    _r("CR-020", "high", "T1486", "Burst of file writes by one host", 'event=file', ("host",), 20, 5),
    _r("CR-021", "high", "T1218", "Signed binary used to fetch or run code", '"certutil -urlcache" OR "mshta " OR "regsvr32 /i:http" OR "bitsadmin /transfer"'),
    _r("CR-022", "high", "T1105", "Download piped into a shell", '"curl" "| sh" OR "wget" "| sh" OR "| bash"'),
    _r("CR-023", "high", "T1053.003", "Persistence mechanism written", 'event=persistence OR "crontab" "curl" OR "CurrentVersion\\Run"'),
    _r("CR-024", "high", "T1505.003", "Web server process started a shell", '(parent=httpd OR parent=nginx OR parent=w3wp.exe OR parent=php-fpm OR parent=java) (process=sh OR process=bash OR process=cmd.exe OR process=powershell.exe)'),
    _r("CR-025", "medium", "T1091", "Removable media connected", 'event=usb'),
    _r("CR-026", "high", "T1204", "Antivirus detection", 'event=av'),
    _r("CR-027", "high", "T1562.001", "Security tooling stopped or excluded", '"Set-MpPreference" OR "systemctl stop auditd" OR "DisableRealtimeMonitoring"'),
    _r("CR-028", "medium", "T1047", "Remote execution tooling", '"psexec" OR "wmic /node" OR "winrs "'),
    # network and web
    _r("CR-029", "high", "T1046", "Port scan: one source, many ports", '(event=deny OR event=network OR event=allow) dst_port=*', ("src_ip",), 6, 10, "dst_port"),
    _r("CR-030", "medium", "T1595", "Many denied connections from one source", 'event=deny', ("src_ip",), 10, 10),
    _r("CR-031", "high", "T1571", "Outbound connection on an unusual port", 'event=allow (dst_port=4444 OR dst_port=1337 OR dst_port=8081 OR dst_port=9001)'),
    _r("CR-032", "critical", "T1048", "Large outbound transfer", 'bytes_out>=500000000'),
    _r("CR-033", "medium", "T1021.001", "Remote Desktop from outside", 'dst_port=3389 src_ip!=10.* src_ip=*'),
    _r("CR-034", "medium", "T1021.004", "Lateral SSH between internal hosts", 'event=ssh_login outcome=success src_ip=10.*', ("src_ip",), 2, 30, "host"),
    _r("CR-035", "high", "T1071.004", "DNS tunnelling: many names under one domain", 'event=dns', ("host",), 20, 10, "domain"),
    _r("CR-036", "high", "T1071.004", "Very long DNS name", 'event=dns domain="????????????????????????????????*"'),
    _r("CR-037", "medium", "T1071.001", "Beaconing: repeated requests to one destination", 'event=web domain=*', ("host", "domain"), 8, 60),
    _r("CR-038", "high", "T1105", "Executable downloaded through the proxy", 'event=web ("*.exe" OR "*.ps1" OR "*.scr" OR "*.hta")'),
    _r("CR-039", "high", "T1190", "SQL injection in a web request", '"union select" OR "or 1=1" OR "%27+or+" OR "information_schema"'),
    _r("CR-040", "high", "T1190", "Path traversal in a web request", '"../../" OR "..%2f..%2f" OR "/etc/passwd"'),
    _r("CR-041", "medium", "T1190", "Web application firewall block", 'event=waf'),
    _r("CR-042", "medium", "T1595.003", "Web content scanning", '(event=web OR event=waf OR event=POST OR event=api) (" 404" OR " 403")', ("src_ip",), 10, 10),
    _r("CR-043", "medium", "T1048.003", "Intrusion detection signature", 'event=ids'),
    # mail, cloud, data
    _r("CR-044", "medium", "T1566.002", "Same message delivered to several people", '(event=delivered OR event=mail)', ("msgid",), 3, 60),
    _r("CR-045", "high", "T1114.003", "Mailbox forwarding or inbox rule", 'event=mailrule'),
    _r("CR-046", "high", "T1098.001", "Cloud access key or credential created", 'event=api ("CreateAccessKey" OR "CreateLoginProfile" OR "AttachUserPolicy")'),
    _r("CR-047", "critical", "T1562.008", "Cloud logging disabled", '"StopLogging" OR "DeleteTrail" OR "diagnosticSettings/delete"'),
    _r("CR-048", "high", "T1530", "Storage made public", '"PutBucketAcl" "public" OR "PutBucketPolicy" "Principal"'),
    _r("CR-049", "medium", "T1213", "Database bulk export", 'event=db ("COPY " OR "dump" OR "SELECT *")'),
    _r("CR-050", "medium", "T1499", "A service reported unhealthy", 'event=health (outcome=failure OR "down")'),
]


def _when(row: dict) -> float:
    try:
        return datetime.strptime(str(row.get("time", ""))[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def _reaches(rows: list, rule: dict) -> bool:
    """Is there a window of `rule['window']` minutes holding `threshold` rows (or distinct values)?"""
    rows = sorted(rows, key=_when)
    span = rule["window"] * 60
    start = 0
    for end in range(len(rows)):
        while span and _when(rows[end]) - _when(rows[start]) > span:
            start += 1
        part = rows[start:end + 1]
        size = len({str(r.get(rule["distinct"])) for r in part}) if rule["distinct"] else len(part)
        if size >= rule["threshold"]:
            return True
    return False


def evaluate(rule: dict, logs: list, matcher) -> list:
    """Hits of one rule: [{key, count, ids, first, last, hosts}]. `matcher(rows, query)` is the console's search."""
    rows = matcher(logs, rule["query"])
    needed = list(rule["by"]) + ([rule["distinct"]] if rule["distinct"] else [])
    rows = [r for r in rows if all(r.get(f) not in (None, "") for f in needed)]
    if not rows:
        return []
    groups: dict = {}
    for r in rows:
        groups.setdefault(tuple(str(r.get(f)) for f in rule["by"]), []).append(r)
    hits = []
    for key, members in sorted(groups.items()):
        if (rule["by"] or rule["threshold"] > 1) and not _reaches(members, rule):
            continue
        times = sorted(str(r.get("time", "")) for r in members)
        hits.append({"key": ", ".join(f"{f}={v}" for f, v in zip(rule["by"], key)), "count": len(members),
                     "ids": [r.get("id") for r in members if r.get("id")][:50], "first": times[0], "last": times[-1],
                     "hosts": sorted({str(r.get("host")) for r in members if r.get("host")})[:10]})
    return hits
