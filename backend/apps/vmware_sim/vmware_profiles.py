"""Host profiles that compare real host settings.

A profile holds the settings captured from a reference host (NTP servers, the SSH service, DNS servers and the power
policy). A compliance check reads the same settings from every attached host and lists each difference; remediation
writes the profile's values to one host, which must be in maintenance mode first.

Modelled subset: vSphere host profiles cover far more (storage, networking, firewall, security), and none of that is
compared here.
"""

from __future__ import annotations

from datetime import datetime, timezone

STANDARD_ID = "hp-std"
# The company standard the seeded profile holds.
STANDARD_SETTINGS = {"ntp_servers": ["pool.ntp.org"], "ssh_running": False, "dns_servers": ["8.8.4.4", "8.8.8.8"],
                     "power_policy": "balanced"}
LABELS = {"ntp_servers": "NTP servers", "ssh_running": "SSH service", "dns_servers": "DNS servers", "power_policy": "Power policy"}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def host_settings(host: dict) -> dict:
    """The settings of a host as they are now, normalised so that order and letter case never count as drift."""
    ssh = (host.get("services") or {}).get("TSM-SSH")
    ntp = host.get("ntp_servers") or ([host["ntp_server"]] if host.get("ntp_server") else [])
    return {"ntp_servers": sorted(str(s).lower() for s in ntp),
            "ssh_running": bool(ssh["running"] if ssh else host.get("ssh_enabled")),
            "dns_servers": sorted(str(s) for s in host.get("dns_servers") or []),
            "power_policy": str(host.get("power_policy") or "").lower()}


def apply_settings(host: dict, settings: dict) -> None:
    if "ntp_servers" in settings:
        host["ntp_servers"] = list(settings["ntp_servers"])
        host["ntp_server"] = (settings["ntp_servers"] or [""])[0]
    if "ssh_running" in settings:
        host["ssh_enabled"] = bool(settings["ssh_running"])
        ssh = (host.get("services") or {}).get("TSM-SSH")
        if ssh:
            ssh["running"] = bool(settings["ssh_running"])
    if "dns_servers" in settings:
        host["dns_servers"] = list(settings["dns_servers"])
    if "power_policy" in settings:
        host["power_policy"] = settings["power_policy"].title()


def _show(value) -> str:
    if isinstance(value, bool):
        return "running" if value else "stopped"
    if isinstance(value, list):
        return ", ".join(value) or "none"
    return value or "not set"


def differences(settings: dict, host: dict) -> list[dict]:
    now = host_settings(host)
    return [{"setting": LABELS[key], "expected": _show(want), "actual": _show(now[key])}
            for key, want in settings.items() if key in now and now[key] != want]


def _find_host(state: dict, ref) -> dict | None:
    """By id, full name or short name."""
    ref = str(ref or "")
    if not ref:
        return None
    return next((h for h in state.get("hosts", []) if ref in (h.get("id"), h.get("name"), str(h.get("name", "")).split(".")[0])), None)


def _find_profile(state: dict, payload: dict) -> dict | None:
    wanted = (payload.get("profile_id"), payload.get("name"), payload.get("profile_name"))
    return next((p for p in state.get("host_profiles") or [] if p.get("id") in wanted or p.get("name") in wanted), None)


def _settings_of(state: dict, profile: dict) -> dict:
    """The profile's settings. Profiles saved before settings were recorded take them from their reference host."""
    if not profile.get("settings"):
        if profile.get("id") == STANDARD_ID:
            profile["settings"] = {k: list(v) if isinstance(v, list) else v for k, v in STANDARD_SETTINGS.items()}
        elif ref := _find_host(state, profile.get("reference_host")):
            profile["settings"] = host_settings(ref)
    return profile.get("settings") or {}


def _new_id(profiles: list) -> str:
    n = len(profiles) + 1
    while any(p.get("id") == f"hp-{n}" for p in profiles):
        n += 1
    return f"hp-{n}"


def _extract(state: dict, payload: dict) -> dict:
    ref = payload.get("host_id") or payload.get("host_name") or payload.get("host")
    host = _find_host(state, ref) if ref else next(iter(state.get("hosts", [])), None)
    if not host:
        return {"ok": False, "error": "Host not found"}
    profiles = state.setdefault("host_profiles", [])
    name = str(payload.get("profile_name") or payload.get("name") or f"{host['name'].split('.')[0]}-profile").strip()
    if any(p.get("name") == name for p in profiles):
        return {"ok": False, "error": f"Host profile '{name}' already exists"}
    row = {"id": _new_id(profiles), "name": name, "compliance": "Unknown", "reference_host": host["name"],
           "hosts": [host["name"]], "settings": host_settings(host)}
    profiles.append(row)
    host["host_profile"] = name
    host.pop("host_profile_compliance", None)
    return {"ok": True, "message": f"Extracted host profile {name} from {host['name']}", "profile": row}


def _attach(state: dict, payload: dict) -> dict:
    profile = _find_profile(state, payload)
    if not profile:
        return {"ok": False, "error": "Host profile not found"}
    ref = payload.get("host_id") or payload.get("host_name") or payload.get("host")
    hosts = [_find_host(state, ref)] if ref else list(state.get("hosts", []))
    if not hosts or not all(hosts):
        return {"ok": False, "error": "Host not found"}
    for host in hosts:
        host["host_profile"] = profile["name"]
        host.pop("host_profile_compliance", None)
        if host["name"] not in profile.setdefault("hosts", []):
            profile["hosts"].append(host["name"])
    profile["compliance"] = "Unknown"
    profile.pop("results", None)
    return {"ok": True, "message": f"Host profile {profile['name']} attached to {', '.join(h['name'] for h in hosts)}",
            "profile": profile}


def check(state: dict, profile: dict) -> dict:
    """Compare every attached host with the profile and record the result on the profile and the hosts."""
    settings = _settings_of(state, profile)
    results = []
    for name in profile.get("hosts") or []:
        host = _find_host(state, name)
        if host is None:
            results.append({"host": name, "status": "Unknown", "differences": []})
            continue
        diff = differences(settings, host) if settings else []
        status = "Unknown" if not settings else "Non-compliant" if diff else "Compliant"
        host["host_profile_compliance"] = status
        results.append({"host": host["name"], "status": status, "differences": diff})
    bad = sum(r["status"] == "Non-compliant" for r in results)
    unknown = sum(r["status"] == "Unknown" for r in results)
    profile["results"] = results
    profile["last_check"] = _now()
    profile["compliance"] = "Non-compliant" if bad else "Unknown" if unknown or not results else "Compliant"
    return profile


def _check(state: dict, payload: dict) -> dict:
    profile = _find_profile(state, payload)
    if not profile:
        return {"ok": False, "error": "Host profile not found"}
    check(state, profile)
    rows = profile["results"]
    if profile["compliance"] == "Compliant":
        message = f"All {len(rows)} host(s) comply with {profile['name']}"
    elif profile["compliance"] == "Non-compliant":
        detail = "; ".join(f"{r['host']}: {', '.join(d['setting'] for d in r['differences'])}" for r in rows if r["differences"])
        message = f"{profile['name']}: not compliant ({detail})"
    else:
        message = f"{profile['name']}: compliance is unknown (no attached host in the inventory, or no recorded settings)"
    return {"ok": True, "message": message, "profile": profile}


def _update(state: dict, payload: dict) -> dict:
    """"Copy settings from host": the profile takes the settings that host has now."""
    ref = payload.get("host_id") or payload.get("host_name") or payload.get("host")
    host = _find_host(state, ref)
    profile = _find_profile(state, payload) or (host and _find_profile(state, {"name": host.get("host_profile")}))
    if not host or not profile:
        return {"ok": False, "error": "Choose a host and a host profile"}
    profile["settings"] = host_settings(host)
    profile["reference_host"] = host["name"]
    profile["compliance"] = "Unknown"
    profile.pop("results", None)
    for other in state.get("hosts", []):
        if other.get("host_profile") == profile["name"]:
            other.pop("host_profile_compliance", None)
    return {"ok": True, "message": f"{profile['name']} now holds the settings of {host['name']}", "profile": profile}


def _remediate(state: dict, payload: dict) -> dict:
    ref = payload.get("host_id") or payload.get("host_name") or payload.get("host")
    host = _find_host(state, ref)
    if not host:
        return {"ok": False, "error": "Choose the host to remediate"}
    profile = _find_profile(state, payload) or _find_profile(state, {"name": host.get("host_profile")})
    if not profile or host["name"] not in (profile.get("hosts") or []):
        return {"ok": False, "error": f"No host profile is attached to {host['name']}"}
    if not host.get("maintenance"):
        return {"ok": False, "error": f"{host['name']} must be in maintenance mode before it can be remediated"}
    settings = _settings_of(state, profile)
    if not settings:
        return {"ok": False, "error": f"{profile['name']} holds no settings; extract it again"}
    apply_settings(host, settings)
    check(state, profile)
    return {"ok": True, "message": f"{host['name']} remediated to {profile['name']}", "profile": profile}


ACTIONS = {"extract_host_profile": _extract, "attach_host_profile": _attach, "check_host_profile_compliance": _check,
           "remediate_host_profile": _remediate,
           "update_host_profile": _update}
