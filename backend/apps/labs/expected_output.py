"""The "expected output" section added to a terminal lab's solution (LB-16).

Nothing here is written by hand or stored: when a solution is revealed, the lab is started on a throwaway simulator (a
random id, no LabSession row, so no learner's session, progress or score is involved), its read-only commands are run,
the documented fix is typed, and they are run again. The section is only produced when the lab's own grader fails the
fresh host and passes the fixed one; anything else, including any error, produces nothing.
"""
from __future__ import annotations

import functools
import logging
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

logger = logging.getLogger(__name__)

HEADING = "Expected output (recorded on a fresh copy of this lab; times, PIDs and generated names can differ in yours)"
CHECK = "Check Solution"
MAX_COMMANDS = 5
MAX_LINES = 20
MAX_WIDTH = 200

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\r")
_BACKTICKED = re.compile(r"`([^`\n]{2,160})`")

# command -> pattern its arguments must match (None = any). Only commands that look and never change the host.
_LOOKS = {
    **dict.fromkeys(("cat", "ls", "stat", "grep", "head", "df", "du", "free", "lsblk", "blkid", "findmnt", "ps", "ss",
                     "netstat", "id", "getent", "groups", "whoami", "uname", "lsmod", "lspci", "sestatus", "getenforce",
                     "getsebool", "matchpathcon", "getfacl", "lsattr", "namei", "pvs", "vgs", "lvs", "pvdisplay",
                     "vgdisplay", "lvdisplay", "atq", "dig", "nslookup", "host", "showmount", "repquota", "lsof",
                     "vmstat", "iostat", "uptime", "readlink", "file", "wc", "sort", "uniq", "cut", "tr", "column")),
    "tail": r"^(?!.*(?:^|\s)-[a-zA-Z]*[fF])", "find": r"^(?!.*-(?:delete|exec|ok|fprint))",
    "journalctl": r"^(?!.*(?:--vacuum|--rotate|--flush|(?:^|\s)-[a-zA-Z]*f(?:\s|$)))",
    "dmesg": r"^(?!.*(?:^|\s)-[a-zA-Z]*[cC])",
    "systemctl": r"^(?:--\S+\s+)*(?:status|is-active|is-enabled|is-failed|get-default|list-\S+|show|cat|--failed)\b",
    "ip": r"^(?:-\S+\s+)*(?:a|addr|address|r|route|l|link|n|neigh)(?:\s+(?:show|list|get)\b.*)?$",
    "nmcli": r"(?:\bshow\b|\bstatus\b)", "mount": r"^(?:-l)?$", "hostname": r"^(?:-[fiI])?$",
    "swapon": r"^(?:--show|-s)$", "crontab": r"^(?:-u \S+ )?-l\b|^-l\b", "sysctl": r"^(?!.*(?:=|-w|-p|--system))",
    "firewall-cmd": r"^(?:--(?:permanent|zone=\S+)\s+)*--(?:list|get|query|state)",
    "semanage": r"^\S+ (?:-l|--list)\b", "rpm": r"^-q", "dnf": r"^(?:list|info|repolist|provides|module list)\b",
    "yum": r"^(?:list|info|repolist|provides)\b", "kubectl": r"^(?:get|describe|logs|top)\b",
    "docker": r"^(?:ps|images|logs|inspect|info|compose config)\b",
    "lxc": r"^(?:list\b|(?:config|network|profile|storage)(?: device)? (?:get|show|list)\b)",
    "racadm": r"^(?:get\b|supportassist jobstatus)", "ipmitool": r"^(?:sensor get|chassis (?:identify-)?status|sel info|user test)",
    "scontrol": r"^show\b", "sinfo": None, "packer": r"^validate\b", "promtool": r"^check\b", "rocminfo": None,
    "rocm-smi": r"^--show(?!.*--set)", "amd-smi": r"^list\b", "nvidia-ctk": r"^(?:config --dry-run|cdi list)$",
    "nvidia-container-cli": r"^info\b", "lldpcli": r"^show\b", "grubby": r"^--info", "ldconfig": r"^-p$",
    "cpupower": r"^frequency-info\b", "dkms": r"^status\b", "storcli": r"\bshow\b", "smartctl": r"^(?!.*(?:scterc,|\s-s\b|--set))",
    "auditctl": r"^-l$", "needs-restarting": None, "update-alternatives": r"^--display\b", "qemu-img": r"^info\b",
    "virsh": r"^(?:list|dominfo|domblklist|net-list|pool-list|vol-list)\b", "vyos": r"^show\b", "coredumpctl": r"^list\b",
    "tuned-adm": r"^(?:list|active)$", "sudo": r"^-l\b", "modprobe": r"^--show-depends\b",
    # programs of the lab itself: running one changes nothing the grader looks at (it is checked again after them)
    "python3": r"^[\w./-]+\.py$", ".venv/bin/python": r"^[\w./-]+\.py$", "bash": r"^-lc env$", "curl": r"^(?!.*(?:^|\s)(?:-X|-d|-o|-O|-T|-F|--data|--request|--output|--upload))",
    "nvidia-smi": r"^(?:$|-q\b|-L\b|topo\b|--query|nvlink (?:-s|--status))", "nginx": r"^-t$", "sshd": r"^-t$", "visudo": r"^-c",
    "named-checkconf": None, "testparm": None, "exportfs": r"^(?:-v)?$", "mdadm": r"^(?:--detail|-D)\b",
    "chronyc": r"^(?:sources|tracking)\b", "timedatectl": r"^(?:status)?$", "date": r"^(?!.*(?:-s\b|--set))",
    "ping": r"-c ?\d", "nc": r"-[a-zA-Z]*z", "ausearch": None, "quota": None,
    "dcgmi": r"^(?:diag|discovery\b|profile -l\b|health (?:--fetch|-c)\b)", "subscription-manager": r"^(?:status|identity|list)\b",
}


def is_read_only(line: str) -> bool:
    """Every command of the line only reads."""
    bare = re.sub(r"'[^']*'|\"[^\"]*\"", "Q", line)
    bare = re.sub(r"[12]?>\s*/dev/null|2>&1", "", bare)
    if re.search(r"[><`]|\$\(|\.\.\.|…", bare) or re.search(r"(?<!&)&(?!&)", bare):
        return False
    parts = [p.strip() for p in re.split(r"\|\||&&|[|;]", bare)]
    for part in parts:
        name, _, args = part.partition(" ")
        if name not in _LOOKS or (_LOOKS[name] and not re.search(_LOOKS[name], args.strip())):
            return False
    return bool(parts)


def _written_fix(scenario) -> list[str]:
    """``solution.commands_run`` of the lab's own scenario.yaml (the catalogue rows do not keep it)."""
    import yaml
    from django.conf import settings

    from .scenario_files import pack_lab

    root = Path(getattr(settings, "SCENARIOS_DIR", "") or Path(__file__).resolve().parents[3] / "scenarios")
    tech = getattr(scenario.technology, "slug", "")
    path = pack_lab(scenario.slug) or root / tech / scenario.slug / "scenario.yaml"
    if not path.is_file():
        path = next(root.glob(f"*/{scenario.slug}/scenario.yaml"), None)
    if path is None:
        return []
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}
    lines = [str(c) for c in ((data.get("solution") or {}).get("commands_run") or []) if str(c).strip()]
    if len(lines) == 1 and lines[0].startswith("systemctl is-active "):       # only the verification is written down
        lines = [f"systemctl restart {lines[0].split()[-1]}", lines[0]]
    return [x for x in lines if not x.strip().endswith("check.sh")]


def _fix_lines(scenario, engine) -> list[str]:
    from apps.labs.provisioner.simulation import linux_labs

    lab = linux_labs.LABS.get(scenario.slug)
    if lab is None:
        return _written_fix(scenario)
    if lab.script:
        from apps.labs.provisioner.simulation import linux_script_labs as scripts

        spec = lab.script
        return [f"cat > {scripts.LAB_DIR}/{spec.script} <<'FXL_EOF'\n{spec.solution.rstrip(chr(10))}\nFXL_EOF"]
    return list(lab.fix_fn(engine.shell.state)) if lab.fix_fn else list(lab.fix)


def _candidates(scenario, fix: list[str]) -> list[str]:
    """Read-only commands the lab's own hints and solution name, in that order."""
    texts = list(scenario.hints.filter(is_active=True).order_by("order").values_list("content", flat=True))
    named = [c.strip() for t in texts for c in _BACKTICKED.findall(t)]
    out = []
    for cmd in named + [x.strip() for x in fix if "\n" not in x]:
        already = {part.strip() for line in out for part in [line, *line.split(";")]}
        if cmd not in already and is_read_only(cmd):
            out.append(cmd)
    return out


class _Host:
    """A started lab that no learner owns."""

    def __init__(self, scenario):
        from apps.labs.provisioner.simulation.shell import get_sim_session
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner

        self.scenario, self.sid = scenario, str(uuid.uuid4())
        self.provisioner = SimulationProvisioner()
        ticket = SimpleNamespace(id=self.sid, scenario=scenario, lab_hosts=[], save=lambda **kwargs: None)
        self.resource_id, _ = self.provisioner.provision(ticket)
        self.engine = get_sim_session(self.sid)["state"]["engine"]
        _, self.stream = self.provisioner.create_exec_stream(self.resource_id, session_key=self.sid)

    def run(self, line: str) -> str:
        out = self.stream._handler(line)                       # what the terminal calls for one entered line
        lines = getattr(out, "lines", None)
        text = "\n".join(lines) if lines is not None else str(out or "")
        rows = [r.rstrip()[:MAX_WIDTH] for r in _ANSI.sub("", text).strip("\n").split("\n")]
        if len(rows) > MAX_LINES:
            rows = rows[:MAX_LINES] + [f"[{len(rows) - MAX_LINES} more lines]"]
        return "\n".join(rows)

    def check(self) -> tuple[bool, str]:
        """The verdict of the Check Solution button (`check.sh` prints the same), without completing anything."""
        from apps.vmware_sim.dcgpu_labs import LABS as hall_labs
        from apps.vmware_sim.gpu_labs import LABS as gpu_labs

        slug = self.scenario.slug
        # run_validation finds these two by their LabSession row; their graders only need the id.
        if hall_labs.has_lab(slug.lower()):
            from apps.vmware_sim.dcgpu_engine import validate_dcgpu_lab

            passed, message = validate_dcgpu_lab(self.sid, slug)
        elif gpu_labs.has_lab(slug.lower()):
            from apps.vmware_sim.gpu_engine import validate_gpu_lab

            passed, message = validate_gpu_lab(self.sid, slug)
        else:
            passed, message = self.provisioner.run_validation(
                self.resource_id, self.scenario.validation_script, slug)
        return bool(passed), _ANSI.sub("", f"{'PASS' if passed else 'FAIL'}: {message}").strip()

    def close(self) -> None:
        from apps.labs.provisioner.simulation.shell import drop_sim_session

        drop_sim_session(self.sid)


def record(scenario) -> tuple[list[tuple[str, str]], list[tuple[str, str]]] | None:
    """([(command, output)] on the fresh lab, the same after the documented fix), or None if it cannot be shown."""
    host = _Host(scenario)
    try:
        fix = _fix_lines(scenario, host.engine)
        if not fix:
            return None
        passed, verdict = host.check()
        if passed:
            return None
        looked = []
        for cmd in _candidates(scenario, fix):
            looked.append((cmd, host.run(cmd)))
        before = [(CHECK, verdict)]
        for line in fix:
            host.run(line)
        passed, verdict = host.check()
        if not passed:
            return None
        after, shown = [], 0
        for cmd, old in looked:
            new = host.run(cmd)
            if shown >= MAX_COMMANDS or not new or "command not found" in new:
                continue
            shown += 1
            after.append((cmd, new))
            if old and old != new and "command not found" not in old:
                before.append((cmd, old))
        after.append((CHECK, verdict))
        return before, after
    finally:
        host.close()


@functools.lru_cache(maxsize=256)
def _section(scenario_id: int, slug: str) -> str:
    from apps.question_bank.models import Scenario

    scenario = Scenario.objects.select_related("technology").get(pk=scenario_id)
    found = record(scenario)
    if not found:
        return ""
    block = lambda pairs: "\n".join(f"[{cmd}]\n{out}" if cmd == CHECK else f"$ {cmd}\n{out}" for cmd, out in pairs)
    return f"{HEADING}\n\nBefore the fix:\n{block(found[0])}\n\nAfter the fix:\n{block(found[1])}"


def section(scenario) -> str:
    """The section for a terminal lab, or "" (other lab types, practice labs, no documented fix, any failure)."""
    try:
        if getattr(scenario, "lab_mode", "") != "simulation" or scenario.coding_mode or scenario.is_practice:
            return ""
        return _section(scenario.pk, scenario.slug)
    except Exception:  # noqa: BLE001 - a solution must be shown even if this cannot be
        logger.warning("expected output not recorded for %s", getattr(scenario, "slug", "?"), exc_info=True)
        return ""
