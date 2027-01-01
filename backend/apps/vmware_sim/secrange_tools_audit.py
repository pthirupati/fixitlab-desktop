"""Password and key audit tools of the range: `john` (wordlist mode, modelled after John the Ripper) and
`ssh-keygen -lf` (key listing). Hashes, words and keys are synthetic; only the lab's own files are read.
"""
from __future__ import annotations

import base64
import hashlib
import struct

FORMATS = {"raw-md5": ("Raw-MD5", "MD5", hashlib.md5), "raw-sha1": ("Raw-SHA1", "SHA1", hashlib.sha1),
           "raw-sha256": ("Raw-SHA256", "SHA256", hashlib.sha256)}
JOHN_USAGE = ("usage: john --format=raw-md5|raw-sha1|raw-sha256 --wordlist=<file> [--rules] <hash-file>\n"
              "       john --show --format=<format> <hash-file>\n"
              "Simulated: modelled after John the Ripper wordlist mode; incremental and mask modes are not modelled.")
RULE_SUFFIXES = ("", "1", "123", "!", "2025", "2026", "2025!", "2026!")


def candidates(word: str, rules: bool):
    """The word, or with --rules a small fixed rule set: as is and capitalised, each with common endings."""
    if not rules:
        yield word
        return
    for base in dict.fromkeys((word, word.capitalize())):
        for suffix in RULE_SUFFIXES:
            yield base + suffix


def _entries(text: str) -> list:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and ":" in line:
            user, _, digest = line.partition(":")
            out.append((user, digest.split(":")[0].lower()))
    return out


def _count(n: int) -> str:
    return f"{n} password hash" + ("" if n == 1 else "es")


def john(state: dict, args: list) -> tuple:
    options, files = {}, []
    for arg in args:
        if arg.startswith("--"):
            name, sep, value = arg[2:].partition("=")
            if name not in ("format", "wordlist", "rules", "show") or bool(sep) != (name in ("format", "wordlist")):
                return 1, f"Unknown option: \"{arg}\"\n{JOHN_USAGE}"
            options[name] = value or True
        else:
            files.append(arg)
    if len(files) != 1:
        return 1, JOHN_USAGE
    text = state["files"].get(files[0])
    if text is None:
        return 1, f"fopen: {files[0]}: No such file or directory"
    chosen = str(options.get("format", "")).lower()
    if chosen not in FORMATS:
        return 1, f"john: give --format=raw-md5, raw-sha1 or raw-sha256 (format detection is not modelled)\n{JOHN_USAGE}"
    label, algorithm, digest = FORMATS[chosen]
    size = digest().digest_size * 2
    entries = [(u, h) for u, h in _entries(text) if len(h) == size and all(c in "0123456789abcdef" for c in h)]
    if not entries:
        return 1, "No password hashes loaded (see FAQ)"
    pot = state["world"].setdefault("pot", {})
    if options.get("show"):
        shown = [f"{u}:{pot[h]}" for u, h in entries if h in pot]
        return 0, "\n".join(shown) + f"\n\n{_count(len(shown))} cracked, {len(entries) - len(shown)} left"
    words = state["files"].get(str(options.get("wordlist", "")))
    if words is None:
        return 1, f"john: give --wordlist=<file> naming a word list of this lab\n{JOHN_USAGE}"
    left = {}
    for user, value in entries:
        if value not in pot:
            left.setdefault(value, []).append(user)
    if not left:
        return 0, "No password hashes left to crack (see FAQ)"
    lines = ["Using default input encoding: UTF-8",
             f"Loaded {_count(len(entries))} with no different salts ({label} [{algorithm}])"]
    remaining = sum(len(v) for v in left.values())
    if remaining != len(entries):
        lines.append(f"Remaining {_count(remaining)} with no different salts")
    found = 0
    for word in [w.strip() for w in words.splitlines() if w.strip()][:2000]:
        for guess in candidates(word, bool(options.get("rules"))):
            value = digest(guess.encode()).hexdigest()
            if value in left and value not in pot:
                pot[value] = guess
                for user in left[value]:
                    found += 1
                    lines.append(f"{guess:<16} ({user})")
    lines.append(f"{found}g 0:00:00:00 DONE")
    if found:
        lines.append(f"Use the \"--show --format={label}\" options to display all of the cracked passwords reliably")
    lines.append("Session completed.")
    return 0, "\n".join(lines)


# ── SSH public keys ──────────────────────────────────────────────────────────

def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _mpint(value: int) -> bytes:
    raw = value.to_bytes(value.bit_length() // 8 + 1, "big")
    return _string(raw)


def public_key(kind: str, bits: int, comment: str) -> str:
    """A synthetic public key line in the real wire format (the numbers are not usable key material)."""
    def number(label: str, size: int) -> int:
        stream = b""
        counter = 0
        while len(stream) * 8 < size:
            stream += hashlib.sha256(f"{comment}:{label}:{counter}".encode()).digest()
            counter += 1
        return (int.from_bytes(stream, "big") >> (len(stream) * 8 - size)) | (1 << (size - 1)) | 1

    if kind == "ssh-rsa":
        blob = _string(b"ssh-rsa") + _mpint(65537) + _mpint(number("n", bits))
    elif kind == "ssh-dss":
        blob = _string(b"ssh-dss") + b"".join(_mpint(number(p, s)) for p, s in (("p", bits), ("q", 160), ("g", bits), ("y", bits)))
    else:
        blob = _string(b"ssh-ed25519") + _string(hashlib.sha256(comment.encode()).digest())
    return f"{kind} {base64.b64encode(blob).decode()} {comment}"


def parse_key(line: str) -> "tuple[int, str, str, str] | None":
    """(bits, fingerprint, comment, TYPE) of an authorized_keys line, None when it is not a key."""
    parts = line.split(None, 2)
    if len(parts) < 2 or parts[0] not in ("ssh-rsa", "ssh-dss", "ssh-ed25519"):
        return None
    try:
        blob = base64.b64decode(parts[1], validate=True)
        fields, pos = [], 0
        while pos < len(blob):
            size = struct.unpack(">I", blob[pos:pos + 4])[0]
            fields.append(blob[pos + 4:pos + 4 + size])
            pos += 4 + size
        if fields[0].decode() != parts[0]:
            return None
        bits = 256 if parts[0] == "ssh-ed25519" else int.from_bytes(fields[2 if parts[0] == "ssh-rsa" else 1], "big").bit_length()
    except (ValueError, IndexError, struct.error):
        return None
    fingerprint = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    kind = {"ssh-rsa": "RSA", "ssh-dss": "DSA", "ssh-ed25519": "ED25519"}[parts[0]]
    return bits, f"SHA256:{fingerprint}", parts[2].strip() if len(parts) > 2 else "no comment", kind


def ssh_keygen(state: dict, args: list) -> tuple:
    if len(args) != 2 or args[0] != "-lf":
        return 1, "usage: ssh-keygen -lf <file>   (only key listing is modelled)"
    text = state["files"].get(args[1])
    if text is None:
        return 255, f"ssh-keygen: {args[1]}: No such file or directory"
    keys = [parse_key(line) for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    keys = [k for k in keys if k]
    if not keys:
        return 255, f"{args[1]} is not a public key file."
    state["world"].setdefault("listed_keys", [])
    if args[1] not in state["world"]["listed_keys"]:
        state["world"]["listed_keys"].append(args[1])
    return 0, "\n".join(f"{bits} {fp} {comment} ({kind})" for bits, fp, comment, kind in keys)


JOHN = (john, "audit synthetic password hashes against a word list")
SSH_KEYGEN = (ssh_keygen, "list key types, sizes and fingerprints: ssh-keygen -lf <file>")
