#!/usr/bin/env python3
"""Turn a one-line reference solution ("az x; az y; check Z.") into commands a learner can type and a note beside them.

Used by the Azure and Google Cloud lab builders, and on the written scenario.yaml files:

    python scripts/solution_text.py          # rewrite scenarios/azure and scenarios/gcp (needs only pyyaml)
"""
from __future__ import annotations

import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
_CLI = re.compile(r"^(az|gcloud|gsutil|kubectl) ")

_SUB = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
_AZ_RG = f"/subscriptions/{_SUB}/resourceGroups/rg-fixitlab-prod"
_WRITER = "serviceAccount:o2471903-0001@gcp-sa-logging.iam.gserviceaccount.com"
_PUBSUB = "serviceAccount:service-2471903@gcp-sa-pubsub.iam.gserviceaccount.com"

# Placeholders whose value is fixed in the lab, so it can be written out.
_VALUES = {
    "az-keyvault-rbac-model": {"<vault>": f"{_AZ_RG}/providers/Microsoft.KeyVault/vaults/kv-fixitlab-prod"},
    "az-rbac-vm-contributor-scope": {"<id>": _SUB},
    "az-storage-sas-rbac": {"<account>": f"{_AZ_RG}/providers/Microsoft.Storage/storageAccounts/stfixitlabinvoices"},
    "gcp-logging-sink-writer-identity": {"<audit-export writer identity>": _WRITER},
    "gcp-pubsub-poison-dead-letter": {"<service agent>": _PUBSUB},
}

# Solutions whose one line cannot be split by rule: (commands, note).
_WRITTEN = {
    "az-function-runtime": (
        ["az storage account show-connection-string -n stfixitlabprod",
         "az functionapp config appsettings set -n func-invoices --settings FUNCTIONS_WORKER_RUNTIME=python "
         "'AzureWebJobsStorage=<connection string printed above>'"],
        ""),
    "az-rbac-leaver-cleanup": (
        ["az role assignment list --assignee contractor.lee@fixitlab.onmicrosoft.com --all",
         "az role assignment delete --ids <id from the list>"],
        "Run the delete once for each of the three assignments, then use Check access: the contractor is denied and "
        "grp-platform is still allowed."),
    "gcp-iam-offboard-contractor": (
        ["gcloud projects remove-iam-policy-binding fixitlab-prod-247319 --member=user:contractor@vendor.example --role=roles/editor",
         "gcloud projects remove-iam-policy-binding fixitlab-prod-247319 --member=user:contractor@vendor.example --role=roles/cloudsql.client",
         "gcloud storage buckets get-iam-policy gs://fixitlab-prod-assets",
         "gcloud storage buckets get-iam-policy gs://fixitlab-customer-exports"],
        "Then remove each contractor binding the two bucket policies show (gcloud storage buckets remove-iam-policy-binding, "
        "with --member and --role)."),
    "gcp-logging-sink-writer-identity": (
        [f"gcloud storage buckets add-iam-policy-binding gs://fixitlab-audit-archive --member={_WRITER} --role=roles/storage.objectCreator",
         "gcloud logging write test-log probe --severity=ERROR"],
        "The test entry is now delivered to the bucket."),
}

# Words after a command on the same segment that are not part of it.
_TRAILING = re.compile(r"\s+(\((?:fails|three times|or [^()]*)\)|connects|returns [^-]*|shows [^-]*)$")


def split(slug: str, text: str) -> tuple[list[str], str]:
    """(commands, note); ([], "") when the solution is not written as command lines."""
    if slug in _WRITTEN:
        return _WRITTEN[slug]
    for old, new in _VALUES.get(slug, {}).items():
        text = text.replace(old, new)
    parts = [p.strip() for p in re.split(r";\s+", text.strip()) if p.strip()]
    commands, notes = [], []
    for part in parts:
        part = part[:-1] if part.endswith(".") else part
        if _CLI.match(part):
            if (m := _TRAILING.search(part)):
                notes.append(f"{part[:m.start()].split()[0]} {m[1].strip('()')}")
                part = part[:m.start()]
            commands.append(part)
        else:
            notes.append(part[:1].upper() + part[1:])
    if not commands:
        return [], ""
    return commands, "".join(f"{n}. " for n in notes).strip()


def explanation(slug: str, text: str) -> str:
    """The "Reference solution" part of ``solution_explanation``."""
    commands, note = split(slug, text)
    if not commands:
        return f"Reference solution: {text}"
    block = "Reference solution (type these in the lab terminal, in order):\n```\n" + "\n".join(commands) + "\n```"
    return f"{block}\n{note}" if note else block


def replace_block(text: str, key: str, value, indent: str = "") -> str:
    """``text`` with the one YAML key ``key`` (at ``indent``) rewritten; every other line stays as it is."""
    new = yaml.safe_dump({key: value}, allow_unicode=True, width=110, sort_keys=False)
    new = "".join(f"{indent}{row}\n" if row else "\n" for row in new.rstrip("\n").split("\n"))
    old = re.compile(rf"^{indent}{key}:.*\n(?:(?:{indent}[ -].*)?\n)*?(?=^ {{0,{len(indent)}}}[^ \n-]|\Z)", re.M)
    return old.sub(lambda _m: new, text, count=1)


def main() -> int:
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    changed = 0
    for tech in ("azure", "gcp"):
        for path in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
            written = str(data.get("solution_explanation") or "")
            at = written.find("Reference solution: ")
            summary = str((data.get("solution") or {}).get("summary") or "")
            commands, _note = split(data["slug"], summary)
            if at < 0 or not commands or "\n\nCommands:\n1. " not in written:
                continue
            data["solution_explanation"] = written[:at] + explanation(data["slug"], summary)
            data["solution"]["commands_run"] = commands
            text = path.read_text(encoding="utf-8")
            text = replace_block(text, "solution_explanation", data["solution_explanation"])
            text = replace_block(text, "commands_run", commands, "  ")
            if yaml.load(text, Loader=loader) != data:
                print("could not rewrite", path.relative_to(ROOT))
                return 2
            path.write_text(text, encoding="utf-8")
            changed += 1
    print(f"{changed} file(s) rewritten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
