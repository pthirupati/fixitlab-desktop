"""`gcloud kms`: key rings, keys and key versions.

As in Cloud KMS, a key ring or a key cannot be deleted; a version is scheduled for destruction and can be restored
until that happens (it comes back disabled). Nothing is really encrypted here.
"""
from __future__ import annotations

PURPOSES = ("encryption", "asymmetric-signing", "asymmetric-encryption", "mac", "raw-encryption")


def _no(msg: str) -> dict:
    return {"ok": False, "rc": 1, "error": msg, "stdout": "", "stderr": f"ERROR: (gcloud.kms) {msg}"}


def _ok(text: str = "") -> dict:
    return {"ok": True, "rc": 0, "stdout": text, "stderr": "", "message": text}


def _table(headers: list[str], rows: list[list]) -> dict:
    widths = [max(len(str(r[i])) for r in [headers] + rows) for i in range(len(headers))]
    return _ok("\n".join("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in [headers] + rows))


def run(state: dict, project: str, args: list[str], opts: dict) -> tuple[dict, bool]:
    """(result, whether the state changed)."""
    location, ring_name = opts.get("location") or "", opts.get("keyring") or ""
    words = args[:2]
    target = args[2] if len(args) > 2 else ""
    if not location:
        return _no("The required property --location was not provided."), False
    rings = state.get("kms_keyrings") or []
    parent = f"projects/{project}/locations/{location}/keyRings"
    if words == ["keyrings", "list"]:
        return _table(["NAME"], [[f"{parent}/{r['name']}"] for r in rings if r["location"] == location]), False
    if words == ["keyrings", "create"]:
        if not target:
            return _no("argument KEYRING: Must be specified."), False
        if any(r["name"] == target and r["location"] == location for r in rings):
            return _no(f"ALREADY_EXISTS: KeyRing {parent}/{target} already exists."), False
        state.setdefault("kms_keyrings", []).append({"name": target, "location": location, "keys": []})
        return _ok(), True
    if not ring_name:
        return _no("The required property --keyring was not provided."), False
    ring = next((r for r in rings if r["name"] == ring_name and r["location"] == location), None)
    if ring is None:
        return _no(f"NOT_FOUND: KeyRing {parent}/{ring_name} not found."), False
    base = f"{parent}/{ring_name}/cryptoKeys"
    if words == ["keys", "list"]:
        return _table(["NAME", "PURPOSE", "PRIMARY_ID", "PRIMARY_STATE"], [
            [f"{base}/{k['name']}", k["purpose"], k["primary"], k["versions"][k["primary"] - 1]["state"]]
            for k in ring["keys"]]), False
    if words == ["keys", "create"]:
        purpose = opts.get("purpose") or ""
        if not target or not purpose:
            return _no("argument KEY and --purpose: Must be specified."), False
        if purpose not in PURPOSES:
            return _no(f"argument --purpose: Invalid choice: '{purpose}'."), False
        if any(k["name"] == target for k in ring["keys"]):
            return _no(f"ALREADY_EXISTS: CryptoKey {base}/{target} already exists."), False
        shown = "ENCRYPT_DECRYPT" if purpose == "encryption" else purpose.upper().replace("-", "_")
        ring["keys"].append({"name": target, "purpose": shown, "primary": 1,
                             "rotation_period": opts.get("rotation_period") or "", "versions": [{"state": "ENABLED"}]})
        return _ok(), True
    if words == ["keys", "versions"] and len(args) > 2:
        key = next((k for k in ring["keys"] if k["name"] == opts.get("key")), None)
        if key is None:
            return _no(f"NOT_FOUND: CryptoKey {base}/{opts.get('key') or ''} not found."), False
        verb = args[2]
        name = f"{base}/{key['name']}/cryptoKeyVersions"
        if verb == "list":
            return _table(["NAME", "STATE"], [[f"{name}/{i}", v["state"]] for i, v in enumerate(key["versions"], 1)]), False
        if verb == "create":
            key["versions"].append({"state": "ENABLED"})
            if "primary" in opts:
                key["primary"] = len(key["versions"])
            return _ok(f"name: {name}/{len(key['versions'])}\nstate: ENABLED"), True
        number = args[3] if len(args) > 3 else ""
        if not number.isdigit() or not 1 <= int(number) <= len(key["versions"]):
            return _no(f"NOT_FOUND: CryptoKeyVersion {name}/{number} not found."), False
        version = key["versions"][int(number) - 1]
        moves = {"disable": ("ENABLED", "DISABLED"), "enable": ("DISABLED", "ENABLED"),
                 "destroy": (("ENABLED", "DISABLED"), "DESTROY_SCHEDULED"), "restore": ("DESTROY_SCHEDULED", "DISABLED")}
        if verb not in moves:
            return _no(f"Invalid choice: '{verb}'."), False
        allowed, new = moves[verb]
        if version["state"] not in ((allowed,) if isinstance(allowed, str) else allowed):
            return _no(f"FAILED_PRECONDITION: CryptoKeyVersion {name}/{number} is in state {version['state']}."), False
        version["state"] = new
        return _ok(f"name: {name}/{number}\nstate: {new}"), True
    return _no(f"Invalid choice: '{' '.join(args)}'."), False
