"""Training-model Ansible Vault: a fake cipher with the real envelope, so decryption can genuinely fail.

The envelope matches ansible-vault 1.2 (`$ANSIBLE_VAULT;1.2;AES256;<vault-id>` then hex text). The cipher is NOT AES: the
payload is a key check value derived from the password plus the base64 plaintext, which is enough to model "wrong
password", "wrong vault id" and "no vault credential on the template" without shipping real crypto. It protects nothing.
"""

from __future__ import annotations

import base64
import binascii
import hashlib

HEADER = "$ANSIBLE_VAULT"


class VaultError(Exception):
    pass


class VaultStr(str):
    """A `!vault` scalar from YAML: still encrypted until a task actually references it."""


def _check(password: str) -> str:
    return hashlib.sha256(("fixitlab-vault:" + password).encode()).hexdigest()[:16]


def encrypt(plaintext: str, password: str, vault_id: str = "default") -> str:
    body = f"{_check(password)}${base64.b64encode(plaintext.encode()).decode()}".encode().hex()
    lines = [body[i:i + 80] for i in range(0, len(body), 80)]
    return f"{HEADER};1.2;AES256;{vault_id}\n" + "\n".join(lines)


def header_id(blob: str) -> str | None:
    first = (blob or "").strip().splitlines()[0] if (blob or "").strip() else ""
    parts = first.split(";")
    if parts[0] != HEADER:
        return None
    return parts[3] if len(parts) > 3 else "default"


def decrypt(blob: str, secrets: list[dict]) -> str:
    """`secrets` is a list of {"vault_id": str, "password": str}; matching ids are tried first, like ansible-vault."""
    if header_id(blob) is None:
        raise VaultError("input is not vault encrypted data")
    if not secrets:
        raise VaultError("Attempting to decrypt but no vault secrets found")
    want = header_id(blob)
    ordered = sorted(secrets, key=lambda s: 0 if (s.get("vault_id") or "default") == want else 1)
    raw = "".join((blob or "").strip().splitlines()[1:])
    try:
        text = binascii.unhexlify(raw).decode()
        check, payload = text.split("$", 1)
        data = base64.b64decode(payload).decode()
    except Exception as exc:  # corrupt blob
        raise VaultError("input is not vault encrypted data") from exc
    for s in ordered:
        if _check(s.get("password") or "") == check:
            return data
    raise VaultError("Decryption failed (no vault secrets were found that could decrypt)")
