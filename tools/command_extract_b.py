"""Find the commands a lab tells the learner to type (command audit, work package 12, half b).

Sources: hints, the revealed solution, guided steps, the description and ``solution.commands_run``. A candidate is text
in backticks or a fenced block, a ``Commands:`` list, a parenthesised or flagged CLI call in prose, or a written-down
command of the solution. It counts when its first word is a program name (``PROGRAMS``); everything else (code tokens,
file fragments, menu paths) is left alone. Commands with a placeholder such as ``<ID>`` cannot be typed as they stand
and are reported separately.
"""
from __future__ import annotations

import re

TECHNOLOGIES = (
    "ai-infra", "ai-ml", "ansible", "aws", "azure", "cybersecurity", "data-science", "database", "devops",
    "devsecops-supplychain", "docker", "fde", "gcp", "gitops", "kubernetes", "html", "java", "javascript", "mysql", "nodejs", "openstack",
    "nmap", "peoplesoft", "postgresql", "prompt-engineering", "python", "react", "security", "soc", "sqlite", "terraform",
    "windows", "wireshark",
)

# The console commands of the simulated workbenches, then ordinary programs.
PROGRAMS = frozenset("""
pipeline reconcile ci audit detect review siem edr iam fw cloud evidence http kube vuln scan findings netflow winaudit
openstack aws az gcloud gsutil bq terraform tofu ansible ansible-playbook ansible-lint ansible-vault ansible-galaxy
ansible-inventory ansible-doc ansible-config ansible-console ansible-pull awx molecule kubectl helm kustomize argocd flux
sops age vault docker podman git gh npm npx node yarn pip pip3 python python3 java javac mvn gradle pytest make
psql mysql mysqldump mysqladmin mysqlbinlog sqlite3 pg_dump pg_dumpall pg_restore pg_isready pg_basebackup redis-cli
mongosh systemctl journalctl sed grep cat ls awk curl wget ssh scp cp mv rm mkdir chmod chown useradd usermod groupadd
printf tail head find du df ps ss ip firewall-cmd logrotate crontab openssl trivy checkov hadolint pip-audit
pip-licenses kube-linter cosign syft grype semgrep bandit gitleaks pre-commit conftest opa zap-baseline.py
psadmin tmadmin racadm lxc lxd packer vyos nvidia-smi amd-smi rocm-smi dcgmi ipmitool nvidia_gpu_tools guestfish
dcops-ticket ticket-sim merge-sim audit-sim augenrules ssh-sim admit check.sh export dig nc ping mount
""".split())
# Words that are ordinary English or code unless something follows them.
NEEDS_ARGUMENT = frozenset("cloud evidence http kube scan findings age make find export mount admit cp mv rm ip ping "
                           "cat head tail grep sed awk ssh node java vault flux".split())
# Command blocks that run a program of the lab's own directory.
OWN_PROGRAM = re.compile(r"^(\./|/(usr|opt|root|srv)/|\.venv/bin/)")

_BACKTICK = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
_FENCE = re.compile(r"^```[\w-]*\n(.*?)\n```$", re.M | re.S)
_LIST = re.compile(r"Commands(?:, in order)?:[ \t]*(.+?)(?=\s+Ticket [A-Z]\b|\n|$)")
_CLOUD = r"(?:openstack|az|gcloud|gsutil|aws)"
_PAREN = re.compile(rf"\(({_CLOUD}|kubectl|helm|terraform|docker) ([^()\n]*)\)")
_FLAGGED = re.compile(rf"(?<![\w`/.(-]){_CLOUD}(?: [a-z][a-z0-9-]*)+(?: [\w.:/=@-]+)*? --[a-z][\w-]*(?:[= ][^\s,;]+)?"
                      r"(?: --[a-z][\w-]*(?:[= ][^\s,;]+)?)*")
_PLACEHOLDER = re.compile(r"<[A-Za-z_][\w .|/-]*>|\.\.\.|…|\b[A-Z]+_(?:ID|NAME)\b|\$\{\{|\{\{")


def program_of(command: str) -> str:
    words = command.split()
    while words and (words[0] in ("sudo", "$", "#") or re.match(r"^[A-Z_]+=\S*$", words[0])):
        words = words[1:]
    return words[0] if words else ""


def is_command(text: str) -> bool:
    program = program_of(text)
    if OWN_PROGRAM.match(program):
        return " " in text or program.endswith(".sh")
    if program not in PROGRAMS:
        return False
    rest = text.split()
    if program in NEEDS_ARGUMENT and len(rest) < 2:
        return False
    # "flux Kustomization", "kubectl in the pipeline": prose, not a call
    if len(rest) > 1 and (rest[1] in ("is", "are", "and", "or", "to", "the", "in", "a", "->", "=", "|", ">", "→")
                          or rest[1][0] in "(="):
        return False
    return True


def is_placeholder(command: str) -> bool:
    return bool(_PLACEHOLDER.search(command))


def _split(line: str) -> list[str]:
    """``a; b ; c`` as three; a semicolon inside quotes (or escaped, as in ``find -exec``) stays where it is."""
    from apps.labs.shown_solution import _scan

    out, start = [], 0
    for m in re.finditer(r" ?; ", line):
        quote, _ends, escaped = _scan(line[start:m.start() + 1], None)
        if not quote and not escaped:
            out.append(line[start:m.start()])
            start = m.end()
    out.append(line[start:])
    return [re.sub(r"(?<=[\w'])\.$", "", c.strip()) for c in out if c.strip()]  # the sentence's full stop


# A written-down "command" that goes on in English describes a step, it is not something to type.
_DESCRIBES = re.compile(r" (as a plain|without |with no |returns \d{3}|shows only)")


def from_text(text: str) -> list[str]:
    from apps.labs.shown_solution import split_commands

    out: list[str] = []
    for block in _FENCE.findall(text):
        out += [c.strip() for c in split_commands(block) if not c.lstrip().startswith("#")]
    prose = _FENCE.sub(" ", text)
    out += [m.strip() for m in _BACKTICK.findall(prose)]
    prose = _BACKTICK.sub(" ", prose)
    for line in _LIST.findall(prose):
        out += [c.rstrip(".") if c.endswith(". ") else c for c in _split(line)]
    prose = _LIST.sub(" ", prose)
    out += [f"{a} {b}".strip().rstrip(".,") for a, b in _PAREN.findall(prose)]
    out += [m.group(0).rstrip(".,:") for m in _FLAGGED.finditer(_PAREN.sub(" ", prose))]
    return out


def texts(data: dict) -> list[tuple[str, str]]:
    """(where the learner reads it, the text)."""
    out = [("description", str(data.get("description") or ""))]
    out += [(f"hint {h.get('order', '?')}" if isinstance(h, dict) else "hint",
             str(h.get("content") or "") if isinstance(h, dict) else str(h)) for h in data.get("hints") or []]
    out.append(("solution", str(data.get("solution_explanation") or "")))
    for step in (data.get("guided_mode") or {}).get("steps") or []:
        if isinstance(step, dict):
            out.append(("guided", str(step.get("instruction") or "")))
    return out


def commands(data: dict, shown: str | None = None) -> list[tuple[str, str]]:
    """[(command, where)] in the order a learner meets them, each once."""
    found: dict[str, str] = {}

    def add(command: str, where: str):
        command = command.strip()
        if command.startswith("$ "):
            command = command[2:]
        if command and is_command(command):
            found.setdefault(command, where)

    for where, text in texts(data):
        if where == "solution" and shown:
            text = shown
        for command in from_text(text):
            add(command, where)
    for step in (data.get("guided_mode") or {}).get("steps") or []:
        if isinstance(step, dict) and not str(step.get("command") or "").startswith("#"):
            add(str(step.get("command") or ""), "guided command")
    for line in (data.get("solution") or {}).get("commands_run") or []:
        for command in _split(str(line)) if "\n" not in str(line) else [str(line)]:
            if not _DESCRIBES.search(command):
                add(command, "solution command")
    return list(found.items())
