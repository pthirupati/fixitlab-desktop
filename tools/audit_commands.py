#!/usr/bin/env python3
"""Every command a lab tells the learner to type must work in that lab's terminal.

    python tools/audit_commands.py --jobs 4                          # the infrastructure technologies
    python tools/audit_commands.py --tech docker --tech kubernetes
    python tools/audit_commands.py --slug lx-acl-shared-dir
    python tools/audit_commands.py --jobs 4 --part 0 4               # one of four equal parts

For each lab the commands are read from its text (hints, walkthrough, description, tasks, guided steps, solution), the
lab is started through the API and the commands are typed into its terminal websocket, as the lab page does. A command
fails when the terminal answers that it does not know the program, subcommand or option. Errors that depend on the state
of the machine (a missing file, a stopped service) are not failures here; ``tools/verify_labs.py`` covers solutions.

Exit status is non-zero when a failure is not listed in the baseline (``tools/audit_commands_baseline.txt``), so the list
can only shrink. ``--write-baseline`` records the current failures.
"""
from __future__ import annotations

import argparse
import collections
import faulthandler
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_labs  # noqa: E402

ROOT = verify_labs.ROOT
BASELINE = ROOT / "tools" / "audit_commands_baseline.txt"
TECHS = ("linux shell-script rhel-linux docker kubernetes service-mesh gpu amd ai-infra networking netapp dellemc "
         "commvault vmware datacenter baremetal grafana prometheus opentelemetry").split()
# Run with --extended until their failures are fixed or listed in the baseline; then move them into TECHS.
EXTRA_TECHS = ("aws azure gcp openstack terraform ansible devops gitops devsecops-supplychain security soc cybersecurity "
               "windows nmap wireshark peoplesoft database mysql postgresql sqlite").split()

# Programs a text can tell the learner to run. A backticked span or a walkthrough line is a command when it starts with one.
PROGRAMS = set("""
alias apt apt-cache apt-get arping auditctl ausearch authconfig authselect awk badblocks base64 basename bash blkid bridge
brctl bzip2 cat cd certbot chage chattr chcon chgrp chmod chown chronyc cp crictl cron crontab cryptsetup curl cut date dd
declare df dig dmesg dmidecode dnf docker docker-compose dpkg dracut du e2fsck echo edquota env esxcli esxtop etcdctl
ethtool export exportfs fdisk file find findmnt firewall-cmd free fsck fstrim fuser gdisk getenforce getent getfacl gpasswd
grep groupadd groupdel groupmod groups grub2-install grub2-mkconfig gunzip gzip head helm history host hostname
hostnamectl htop iblinkinfo ibstat ibstatus id ifconfig ifdown ifup iostat iotop ip ipmitool iptables iptables-save
iscsiadm istioctl journalctl jq kill killall kubeadm kubectl kubelet last lastb ldd less linkerd ln localectl locate logger
logrotate lpfc ls lsattr lsblk lscpu lsmod lsof lspci lsscsi lvcreate lvdisplay lvextend lvremove lvs lvscan maas lxc lxd
make man mdadm mkdir mkfs mkfs.ext4 mkfs.xfs mkswap modinfo modprobe more mount mpathconf mstflint multipath mv nc netplan
netstat nfsstat nft nginx nice nmap nmcli nohup nslookup ntpq nvidia-smi nvidia-bug-report.sh nvidia-container-cli
nvidia-ctk nvidia-persistenced dcgmi dcgmproftester dcgmprofrunner nvlink rocm-smi rocminfo amd-smi rvs xpu-smi clinfo
opensm openssl packer parted partprobe passwd perfquery ping pkill printf promtool amtool mimirtool logcli ps pstree pvcreate
pvdisplay pvremove pvs pvscan pwd quota quotacheck quotaon racadm read readlink redfishtool renice repquota resize2fs
restorecon rm rmdir rmmod route rpm rsync rsyslogd scp sed semanage sensors seq service sestatus setenforce setfacl setsebool
sh sha256sum showmount smartctl smbclient sort source ss ssh ssh-copy-id ssh-keygen stat strace su subscription-manager sudo
swapoff swapon sync sysctl systemctl systemd-analyze tail tar tc tcpdump tee test testparm timedatectl top touch tr
traceroute tracepath tune2fs type udevadm ufw ulimit umask umount uname uniq unset unzip update-grub uptime useradd userdel
usermod vgcreate vgdisplay vgextend vgreduce vgremove vgs vgscan vim vi nano view visudo vmstat watch wc wget whereis which
who whoami xargs xfs_growfs xfs_repair xfs_info yum zip ollama vllm torchrun srun sbatch sinfo squeue scontrol scancel
sacct mpirun ceph rados rbd nfsiostat lsinitrd last chkconfig getcap setcap pidof pgrep nproc lshw hwclock wipefs
cifs qos nfs export-policy iscsi fcp vol
otelcol otelcol-contrib grafana-cli prometheus alertmanager node_exporter snapmirror vserver volume aggr lun network
storage security system cluster qtree igroup snapshot event job symcli naviseccli svc esxcfg-nics esxcfg-vswitch vim-cmd
vmkfstools vmkping govc qaoperation qoperation qlogin qlist
az gcloud gsutil bq aws terraform openstack ansible ansible-playbook ansible-lint ansible-inventory ansible-vault argocd flux
pipeline reconcile ci audit detect review tshark mysql psql sqlite3 psadmin pwsh
""".split())
# Words that are ordinary English or YAML keys on their own; a command only with arguments.
AMBIGUOUS = set("""alias cd cron date declare env event export file find free groups head host job kill last less lun
make man more network nice read route security service snapshot sort source stat storage sync system tail test top type
view volume watch who cluster network aggr qtree igroup packer lpfc""".split())
# These leave the terminal inside another program: each is typed last, on a connection of its own.
INTERACTIVE = re.compile(r"^(sudo\s+)?(su(\s|$)|ssh\s+[\w.@-]+$|chroot\s|virsh\s+console|mysql$|psql\b|python3?$|nslookup$|"
                         r"kubectl\s+(exec|run|attach|debug)\b.*\s-[a-z]*i|docker\s+(exec|run|attach)\b.*\s-[a-z]*i[a-z]*t?\b|"
                         r"(docker\s+attach)|fdisk\s+/|parted\s+/\S+$|gdisk\s|passwd\b)")
SKIP = re.compile(r"^(sudo\s+)?(vim?|nano|view|visudo|vipw|exit|logout|reboot|shutdown|poweroff|halt|init\s+[06]|"
                  r"(crontab|kubectl\s+edit|systemctl\s+(--full\s+)?edit)\b.*-?e?|edquota|less|more|man)(\s|$)")
# What the terminal says when it does not understand what was typed.
LOG_LINE = re.compile(r"^[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d .*$", re.M)  # what a daemon logged, not an answer
NOT_UNDERSTOOD = re.compile(
    r"command not found|not recognized as|unknown (command|subcommand|shorthand|flag|option|predicate|resource type)|"
    r"invalid (choice|option|command)|unrecognized (command|subcommand|option|arguments?)|illegal option|is unknown, try|"
    r"unsupported (command|option|flag|subcommand|object)|is not (yet )?(supported|implemented|simulated|modelled|modeled)|"
    r"(not|are not) (yet )?(supported|implemented|simulated|modelled|modeled|available) (in|by) (this|the) |"
    r"is not a \w+ command|is not a docker command|no such (command|subcommand)|syntax error|: OK \(|"
    r"command completed \(lab\)|package \(lab\)|Traceback \(most recent call last\)|^Invalid command '",
    re.IGNORECASE | re.MULTILINE)

DEVICE_LINE = re.compile(r"^([A-Za-z][\w-]*) \| (\S.*)$")
DEVICE_REFUSAL = re.compile(r"% (Invalid|Unknown|Incomplete|Ambiguous)|command not found")
_FENCE = re.compile(r"```[\w-]*\n(.*?)\n\s*```", re.S)
_TICK = re.compile(r"`([^`\n]+)`")
_ITEM = re.compile(r"^\s*(?:\d+[.)]\s+|[-*]\s+|\$\s+|#\s+(?=$))?(.*)$")
_HEADER = re.compile(r"(full (walkthrough|solution)|commands?( to run)?( \([^)]*\))?)\s*:\s*$", re.I)
_PROSE_STEP = re.compile(r"(?:^|\(\d\)\s+|:\s+)((?:sudo )?(?:kubectl|docker|helm|systemctl|journalctl) [a-z][^;\n]*"
                         r"(?:;\s*(?:sudo )?(?:kubectl|docker|helm|systemctl|journalctl) [a-z][^;\n]*)*)", re.M)


def program(command: str) -> str:
    words = command.split()
    while words and (words[0] == "sudo" or re.match(r"^[A-Z_][A-Z0-9_]*=", words[0])):
        words = words[1:]
    return words[0] if words else ""


def is_command(text: str) -> bool:
    text = text.strip()
    name = program(text)
    if name.startswith("./") or (name.startswith("/") and name.endswith(".sh")):
        return True
    if name not in PROGRAMS:
        return False
    if len(text.split()) == 1:
        return name not in AMBIGUOUS
    return not text.endswith(":")


def clean(command: str) -> str:
    command = command.strip()
    command = re.sub(r"^\$\s+", "", command)
    command = re.sub(r"\s+#\s.*$", "", command) if "'" not in command and '"' not in command else command
    # <pod> and the like: the learner fills these in; any value shows whether the command itself is understood.
    command = re.sub(r"<[A-Za-z][\w .:/|-]*>", "x1", command)
    return command.replace("…", "").strip()


USAGE = re.compile(r"\[-|\w\|\w+\|\w|\.\.\.")                  # "summary|list|info", "[-r|-s]": the syntax, not a command
PROSE = re.compile(r"\b(then|and|the|until|shows?|from|must|should|both|says|without|reports?|accepts?)\b")


def pieces(command: str) -> list[str]:
    """A walkthrough line such as "kubectl get x -n y; fix the ConfigMap (name)" as the commands in it."""
    command = command.strip()
    # "(1) a (2) b" numbers the separate faults of one ticket, quoted arguments or not
    numbered = [x for x in re.split(r"(?:^|\s)\(\d\)\s", command) if x.strip()]
    if "\n" not in command and len(numbered) > 1:
        return [c for part in numbered for c in pieces(part) if is_command(c)]
    if "\n" in command or "'" in command or '"' in command or "$(" in command or "<<" in command:
        return [] if USAGE.search(command) and "\n" not in command else [command]
    if USAGE.search(command):
        return []
    command = re.split(r"\s->|\s→|\.\s+(?=[A-Z])|(?<=[\w-]):\s+(?=[a-z])|\s+(?:shows|lists|names|stops at|then|until|and then)\s", command)[0]
    out = []
    # "a; b", "(1) a (2) b" and "docker x prune, docker y prune" are several commands on one line
    for part in re.split(r"(?<!\\);|\s\(\d\)\s|,\s+(?=(?:docker|kubectl|systemctl) )", command):
        part = re.sub(r"\s+\([^()]*\)\s*\.?$", "", part.strip()).rstrip(",")
        if part.endswith(".") and not part.endswith(" ."):
            part = part[:-1]
        if part and is_command(part) and not PROSE.search(part):
            out.append(part)
    return out


def from_text(text: str, split_commands) -> list[str]:
    found = []
    text = re.sub(r"\.?\s+Press Check this task[^\n]*", "", str(text or ""))
    for block in _FENCE.findall(text):
        found += [c for c in split_commands(block) if is_command(program(c) and c.split("\n")[0])]
    text = _FENCE.sub("\n", text)
    listing = False
    for line in text.split("\n"):
        if _HEADER.search(line):
            listing = True
            continue
        body = _ITEM.match(line)[1].strip()
        if listing and body:
            if is_command(body) and not body.endswith(".") and "`" not in body:
                found.append(body)
    # "there is no `docker rollout`" names a command to say it does not exist; "`kubectl describe` of the pod" names a verb
    # ... and "the `audit` service" names a workload that happens to share a program's name
    found += [t for t in _TICK.findall(re.sub(r"\bno `[^`\n]+`|`[\w.-]+`(?= (?:service|workload|deployment|namespace)\b)", "", text))
              if is_command(t) and not re.fullmatch(r"kubectl (describe|get|logs|apply|delete)", t.strip())]
    # "... CLI: volume modify ...; snapmirror initialize." after the GUI way of doing the same thing
    for tail in re.findall(r"\bCLI:[ \t]+([^\n]+)", _TICK.sub(" ", text)):
        found += [p for p in (x.strip().rstrip(".") for x in tail.split(";")) if is_command(p)]
    # "R1 | show ip route": a line for the console of one network device
    found += [line.strip() for line in text.split("\n") if DEVICE_LINE.match(line.strip())]
    for run in _PROSE_STEP.findall(_TICK.sub(" ", text)):
        for part in run.split(";"):
            part = re.sub(r"\s+\([^()]*\)\s*\.?$", "", part.strip()).rstrip(".,")
            if not re.search(r"\b(and|then|to|the|shows?|reports?|is|are)\b", part) and "`" not in part:
                found.append(part)
    return found


def lab_commands(data: dict, split_commands) -> list[str]:
    """Every command the lab's text shows, in the order a learner meets them."""
    found = []
    for field in ("description", "initial_state"):
        found += from_text(data.get(field), split_commands)
    for task in data.get("tasks") or []:
        found += from_text(task.get("description"), split_commands) + from_text(task.get("background"), split_commands)
    for hint in data.get("hints") or []:
        found += from_text(hint.get("content") if isinstance(hint, dict) else hint, split_commands)
    for step in ((data.get("guided_mode") or {}).get("steps") or []):
        if isinstance(step, dict):
            found += from_text(step.get("instruction"), split_commands) + from_text(step.get("explanation"), split_commands)
            found.append(str(step.get("command") or ""))
    found += from_text(data.get("solution_explanation"), split_commands)
    # Not shown as written, but lab checks and "expected output" are built from them; instructions among them are skipped.
    for line in [str(c) for c in ((data.get("solution") or {}).get("commands_run") or [])]:
        found += [line] if is_command(line) or DEVICE_LINE.match(line) else from_text(line, split_commands)
    skip = {"", "check.sh", "open playground", "draft prompt", "submit"}
    out = []
    for command in found:
        command = clean(command)
        if command in skip or command.startswith("#"):
            continue
        # A step command that is neither a shell line nor a device line stays as written: the page offers it to type.
        out += [command] if DEVICE_LINE.match(command) or not is_command(command) else pieces(command)
    return [c for c in dict.fromkeys(out) if c not in skip]


def device_lines(data: dict, names: list[str], commands: list[str]) -> list[tuple[str, str, str]]:
    """(text, device, line) of the console lines of a network lab, in the order of the walkthrough, repeats included."""
    def parse(line):
        found = DEVICE_LINE.match(line.strip())
        return (line.strip(), *found.groups()) if found and found[1] in names else None

    written = [p for p in map(parse, map(str, (data.get("solution") or {}).get("commands_run") or [])) if p]
    known = {p[0] for p in written}
    return written + [p for p in map(parse, commands) if p and p[0] not in known]


# The consoles with a command line of their own: console -> (action, payload key)
CONSOLE_CLI = {"nmap": ("scan", "command"), "docker": ("cli", "line"), "k8s": ("kubectl", "line"), "mesh": ("run_command", "command"),
               "otel": ("run_command", "command"), "gpu": ("cli", "line")}


def console_refusal(runner, sid, console: str, line: str) -> str | None:
    """What the lab console's own terminal says against ``line``; "" when it takes it, None when there is no such one."""
    from tests.labsim.harness import console_url
    if console not in CONSOLE_CLI or "\n" in line:
        return None
    action, field = CONSOLE_CLI[console]
    runner.client.call("get", console_url(console, sid))
    code, body = runner.client.call("post", console_url(console, sid) + "action/", {"action": action, "payload": {field: line}})
    said = str(body.get("output") or body.get("error") or body.get("message") or "")
    if code != 200 or (body.get("ok") is False and not said):
        return None
    bad = NOT_UNDERSTOOD.search(said)
    return " ".join(said[bad.start():].split())[:200] if bad else ""


class Devices:
    """The per-device consoles of a network lab."""

    def __init__(self, runner, sid):
        from tests.labsim.harness import console_url
        self.client, self.url = runner.client, console_url("netlab", sid)
        code, state = self.client.call("get", self.url)
        devices = state.get("devices") if code == 200 else None
        self.names = list(devices) if isinstance(devices, dict) else [d.get("name") for d in devices or []]

    def refusal(self, device: str, line: str) -> str:
        code, body = self.client.call("post", self.url + "action/", {"action": "cli", "payload": {"device": device, "line": line}})
        if code != 200 or body.get("ok") is False:
            return f"{device}: {body.get('error') or code}"[:200]
        said = str(body.get("output") or "")
        return " ".join(said.split())[:200] if DEVICE_REFUSAL.search(said) else ""

    def accepts(self, line: str) -> bool:
        """Whether some device takes it, at the exec prompt or inside the configuration mode it belongs to."""
        for name in self.names:
            for context in ((), ("configure terminal",), ("configure terminal", "router ospf 1")):
                for step in context:
                    self.refusal(name, step)
                refused = self.refusal(name, line)
                if context:
                    self.refusal(name, "end")
                if not refused:
                    return True
        return False


def server_shell_takes(runner, sid, data, line: str) -> bool:
    """The data-center site labs type in the "server shell" of an asset; the walkthrough names the asset."""
    from tests.labsim.harness import console_url
    written = " ".join(str(c) for c in (data.get("solution") or {}).get("commands_run") or [])
    for asset in dict.fromkeys(re.findall(r"site_shell asset=([\w.-]+)", written)):
        url = console_url("datacenter", sid)
        runner.client.call("get", url)
        code, body = runner.client.call("post", url + "action/", {"action": "site_shell", "payload": {"asset": asset, "command": line}})
        said = str(body.get("output") or body.get("message") or "")
        if code == 200 and body.get("ok") is not False and not NOT_UNDERSTOOD.search(said):
            return True
    return False


def guest_takes(runner, sid, data, line: str) -> bool:
    """vSphere labs run guest commands in the VM's console, not in the lab terminal."""
    from tests.labsim.harness import console_url
    if data.get("_tech") != "vmware":
        return False
    url = console_url("", sid)
    runner.client.call("get", url)
    code, body = runner.client.call("post", url + "action/", {"action": "guest_exec", "payload": {"vm_name": "web-prod-01", "command": line}})
    said = " ".join(map(str, body.get("lines") or []))
    return code == 200 and bool(body.get("handled")) and not NOT_UNDERSTOOD.search(said)


LAB_SECONDS = 600


def audit(runner, scenario, data) -> dict:
    from apps.labs.shown_solution import split_commands
    from tests.labsim import practice
    from tests.labsim.harness import POWERED_OFF

    result = {"slug": scenario.slug, "tech": data["_tech"], "commands": 0, "failures": {}, "skipped": [], "console_only": [], "error": ""}
    lines = lab_commands(data, split_commands)
    if scenario.coding_mode or not lines:
        return result
    sid = None
    try:
        sid = runner.start(scenario, {"failures": []})
        if not sid:
            result["error"] = "lab did not start"
            return result
        hello = practice.printed(runner.terminal(sid, ["echo fxl-alive"])[1][1], "echo fxl-alive")
        if POWERED_OFF in hello:
            practice.power_on(runner, sid)
            runner.terminal(sid, ["echo wake"])
        from apps.vmware_sim.netlab_labs import LABS as netlabs
        network = netlabs.has_lab(scenario.slug)
        devices = Devices(runner, sid) if network or any(DEVICE_LINE.match(c) for c in lines) else None
        if devices and devices.names:
            typed = device_lines(data, devices.names, lines)
            for text, device, command in typed:
                result["commands"] += 1
                refused = devices.refusal(device, command)
                if refused:
                    result["failures"][text] = refused
            taken = {t[0] for t in typed}
            lines = [c for c in lines if c not in taken]
        result["skipped"] = [c for c in lines if SKIP.match(c)]
        lines = [c for c in lines if not SKIP.match(c)]
        last = [c for c in lines if INTERACTIVE.match(c)]
        runs = [[c for c in lines if c not in last]] + [[c] for c in last]
        for batch in runs:
            if not batch:
                continue
            for line, output in runner.terminal(sid, batch)[1:]:
                text = practice.printed(output, line)
                result["commands"] += 1
                text = LOG_LINE.sub("", text)
                if "\n" in line:                                     # the echo of a here-document is not an answer
                    text = "\n".join(t for t in text.split("\n") if not t.startswith("> "))
                bad = NOT_UNDERSTOOD.search(text)
                if bad and devices and devices.accepts(line):
                    bad = None
                if bad and (console_refusal(runner, sid, practice.console_for(scenario, data), line) == ""
                            or server_shell_takes(runner, sid, data, line) or guest_takes(runner, sid, data, line)):
                    result["console_only"].append(line)
                    bad = None
                if bad:
                    at = text.rfind("\n", 0, bad.start()) + 1
                    result["failures"][line] = " ".join(text[at:].split())[:200]
    except Exception as exc:  # noqa: BLE001 - report it against the lab and go on
        result["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        if sid:
            runner.stop(sid)
    return result


def worker(args) -> int:
    data_dir = args.work / f"shard{args.shard[0]}"
    shutil.rmtree(data_dir, ignore_errors=True)
    shutil.copytree(args.work / "template", data_dir)
    os.environ.update(verify_labs.settings_env(data_dir))
    sys.path.insert(0, str(verify_labs.BACKEND))
    import django
    django.setup()
    import logging
    logging.disable(logging.CRITICAL)
    from apps.question_bank.models import Scenario
    from desktop.views import ensure_local_user
    from tests.labsim import harness

    harness.prepare()
    harness.record_changes()  # this audit asks whether commands exist, not whether change control lets them run
    scenarios = verify_labs.load_yaml()
    wanted = json.loads((args.work / "wanted.json").read_text())
    mine = wanted[args.shard[0]::args.shard[1]]
    runner = harness.Runner(ensure_local_user())
    rows = {r.slug: r for r in Scenario.objects.filter(slug__in=mine).select_related("technology")}
    with (args.work / f"result{args.shard[0]}.jsonl").open("w") as fh:
        for slug in mine:
            if slug not in rows:
                continue
            # a command that never returns must name its lab and line, not run the job into its time limit
            print("lab", slug, flush=True)
            faulthandler.dump_traceback_later(LAB_SECONDS, exit=True)
            began = time.monotonic()
            row = audit(runner, rows[slug], scenarios[slug])
            faulthandler.cancel_dump_traceback_later()
            row["seconds"] = round(time.monotonic() - began, 1)
            fh.write(json.dumps(row) + "\n")
            fh.flush()
    return 0


def key(slug: str, command: str) -> str:
    return f"{slug}\t{command.split(chr(10))[0]}"


def report(results: list[dict]) -> str:
    out = []
    by_tech = collections.defaultdict(collections.Counter)
    by_answer: dict = collections.defaultdict(list)
    for r in results:
        c = by_tech[r["tech"]]
        c["labs"] += 1
        c["commands"] += r["commands"]
        c["failing"] += len(r["failures"])
        c["affected"] += bool(r["failures"])
        c["errors"] += bool(r["error"])
        for command, said in r["failures"].items():
            by_answer[(program(command), re.sub(r"\S*x1\S*|\d+", "N", said)[:120])].append((r["slug"], command))
    total = collections.Counter()
    for tech, c in sorted(by_tech.items()):
        total.update(c)
        out.append(f"{tech:16} labs {c['labs']:5}  commands {c['commands']:6}  failing {c['failing']:5}  "
                   f"labs affected {c['affected']:5}  lab errors {c['errors']}")
    out.append(f"TOTAL labs {total['labs']} commands {total['commands']} failing {total['failing']} "
               f"labs affected {total['affected']} lab errors {total['errors']}")
    out.append(f"taken only by the console's own command line: {sum(len(r['console_only']) for r in results)}")
    out.append("")
    for (_name, _said), uses in sorted(by_answer.items(), key=lambda kv: -len(kv[1])):
        slug, command = uses[0]
        said = next(r for r in results if r["slug"] == slug)["failures"][command]
        out.append(f"{len(uses):4}x {command.split(chr(10))[0][:140]!r}  [{slug}] -> {said[:160]}")
    out += [f"LABERROR {r['slug']}: {r['error']}" for r in results if r["error"]]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tech", action="append")
    ap.add_argument("--extended", action="store_true", help="also the technologies in EXTRA_TECHS")
    ap.add_argument("--slug", action="append")
    ap.add_argument("--part", type=int, nargs=2, metavar=("I", "N"))
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--work", type=Path, default=ROOT / "build" / "cmdaudit")
    ap.add_argument("--write-baseline", action="store_true")
    ap.add_argument("--shard", type=int, nargs=2, help=argparse.SUPPRESS)
    args = ap.parse_args()
    args.work = args.work.resolve()
    if args.shard:
        return worker(args)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    scenarios = verify_labs.load_yaml()
    techs = args.tech or TECHS + (EXTRA_TECHS if args.extended else [])
    wanted = args.slug or sorted(s for s, d in scenarios.items() if d["_tech"] in techs)
    if args.part:
        wanted = wanted[args.part[0]::args.part[1]]
    args.work.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(args.work / "template", ignore_errors=True)
    verify_labs.build_template(args.work)
    (args.work / "wanted.json").write_text(json.dumps(wanted))
    jobs = min(args.jobs, len(wanted)) or 1
    began = time.time()
    procs = []
    for i in range(jobs):
        log = (args.work / f"worker{i}.log").open("w")
        procs.append(subprocess.Popen([sys.executable, __file__, "--work", str(args.work), "--shard", str(i), str(jobs)],
                                      stdout=log, stderr=subprocess.STDOUT))
    codes = [p.wait() for p in procs]
    results = []
    for i in range(jobs):
        path = args.work / f"result{i}.jsonl"
        if path.exists():
            results += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        shutil.rmtree(args.work / f"shard{i}", ignore_errors=True)
    results.sort(key=lambda r: r["slug"])
    (args.work / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(report(results))
    print(f"done in {time.time() - began:.0f}s; full results: {args.work / 'results.json'}")
    if any(codes) or len(results) != len(wanted):
        print("some workers did not finish; see", args.work / "worker*.log")
        for i, code in enumerate(codes):
            if code:
                lines = (args.work / f"worker{i}.log").read_text(encoding="utf-8", errors="replace").splitlines()
                print(f"--- worker {i} (exit {code})", *lines[-60:], sep="\n")
        return 2
    now = {key(r["slug"], c) for r in results for c in r["failures"]}
    if args.write_baseline:
        BASELINE.write_text("".join(f"{k}\n" for k in sorted(now)), encoding="utf-8")
        return 0
    known = set(BASELINE.read_text(encoding="utf-8").splitlines()) if BASELINE.exists() else set()
    new = sorted(now - known)
    for k in new[:100]:
        print("NEW", k)
    print(f"failures not in the baseline: {len(new)}")
    return 1 if new or any(r["error"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
