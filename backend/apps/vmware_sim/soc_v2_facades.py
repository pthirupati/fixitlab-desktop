"""CyberOps SOC V2 facades: vulnerabilities and IoCs. PAM, firewall, capture and compliance are in soc_surfaces."""

from __future__ import annotations

import random
import time
from typing import Any

from . import soc_surfaces

_HEX = "0123456789abcdef"


def _hex(n: int = 6) -> str:
    return "".join(random.choice(_HEX) for _ in range(n))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def seed_v2() -> dict[str, Any]:
    return {
        "pam_sessions": [],
        "vulnerabilities": [
            {
                "id": f"VUL-{_hex(4)}", "cve": "CVE-2024-4577", "cvss": 9.8,
                "epss": 0.92, "asset": "WIN-WEB-01", "status": "Open",
                "title": "PHP CGI Argument Injection",
            },
            {
                "id": f"VUL-{_hex(4)}", "cve": "CVE-2024-3400", "cvss": 10.0,
                "epss": 0.97, "asset": "FW-EDGE-01", "status": "Open",
                "title": "PAN-OS Command Injection",
            },
        ],
        "packet_captures": [],
        **soc_surfaces.seed(),
    }


def ensure_v2(state: dict) -> None:
    for k, v in seed_v2().items():
        if k not in state or state.get(k) is None:
            state[k] = v


def apply_v2_action(state: dict, action: str, payload: dict) -> dict | None:
    if action == "mark_vuln_fixed":
        vid = payload.get("id") or payload.get("cve") or ""
        vuln = next(
            (v for v in state.get("vulnerabilities") or []
             if v.get("id") == vid or v.get("cve") == vid),
            None,
        )
        if not vuln:
            return {"ok": False, "error": "Vulnerability not found"}
        vuln["status"] = "Fixed"
        return {"ok": True, "message": f"Marked {vuln['cve']} fixed", "vuln": vuln}

    if action == "scan_asset":
        asset = payload.get("asset") or "WIN-WEB-01"
        item = {
            "id": f"VUL-{_hex(4)}",
            "cve": f"CVE-2024-{random.randint(1000, 9999)}",
            "cvss": round(random.uniform(4.0, 9.8), 1),
            "epss": round(random.uniform(0.1, 0.9), 2),
            "asset": asset, "status": "Open",
            "title": "Newly discovered vulnerability",
        }
        state.setdefault("vulnerabilities", []).insert(0, item)
        return {"ok": True, "message": f"Scan complete on {asset}", "vuln": item}

    if action == "add_ioc":
        ioc = {
            "id": f"IOC-{_hex(4)}",
            "type": payload.get("type") or "ip",
            "value": payload.get("value") or "185.220.101.42",
            "tlp": payload.get("tlp") or "AMBER",
            "source": payload.get("source") or "Manual",
            "sightings": 1, "created": _now(),
        }
        state.setdefault("iocs", []).insert(0, ioc)
        return {"ok": True, "message": f"Added IoC {ioc['value']}", "ioc": ioc}

    return None
