"""The one change policy and catalogue of major actions, for every console, terminal and CLI (no database here).

A *class* is what an action does to the company (``reboot``, ``delete`` ...). Normal classes need an approved change
before they run; standard classes are pre-approved by a catalogue entry, run at once and are logged with its id.
Two doors apply it: the terminal's line guard (``classify_command``) and the console action route
(``classify_action``). See docs/ITIL.md.
"""
from __future__ import annotations

import re
import shlex

from . import config_changes

# class -> what the learner is told they may not do
NORMAL = {
    "reboot": "reboot or reset this system",
    "poweroff": "power off or shut down this system",
    "patch": "install updates, upgrades or firmware",
    "delete": "delete or destroy infrastructure",
    "firewall": "change firewall or security rules",
    "network": "change the network",
    "access": "change who has access",
    "database": "change a production database",
    "storage": "fail over or reduce storage",
    "config": "edit a configuration file or run a script that changes the system",
}
# class -> (policy id, the pre-approved catalogue entry and its limits)
STANDARD = {
    "restart": ("STD-001", "Restart or stop one service that is not a database"),
    "deploy": ("STD-002", "Release through the pipeline or the orchestrator, which keeps the previous version"),
    "rollback": ("STD-003", "Return to the previous release"),
    "capacity": ("STD-004", "Add capacity: scale out, add or extend a disk or volume"),
    "account": ("STD-005", "Unlock an account or reset its password"),
}
ALL = tuple(NORMAL) + tuple(STANDARD)

_DB_SERVICES = r"(postgresql[\w@.-]*|mysqld?|mariadb|mongod|redis(-server)?)(\.service)?"
_REDIS = r"redis-cli ((-[hpan]|--user|--pass) \S+ |--\S+ )*"
_SQL = r"(drop|truncate|alter)\s+(table|database|schema|index|user|role)\b|delete\s+from\b"

# Matched against one simple command: program basename and arguments, quotes removed. First match wins.
_COMMANDS: list[tuple[str, str]] = [(kind, rx) for kind, rx in (
    # power
    ("reboot", r"reboot\b(?!.*--help)"),
    ("reboot", r"(shutdown|systemctl) (\S+ )*(-r\b|--reboot\b)"),
    ("reboot", r"systemctl (-\S+ )*(reboot|kexec)\b"),
    ("reboot", r"(init|telinit) 6\b"),
    ("reboot", r"ipmitool .*power (reset|cycle)\b"),
    ("reboot", r"(restart-computer)\b"),
    ("reboot", r"esxcli (\S+ )*system shutdown reboot\b"),
    ("reboot", r"(kubectl|oc|k) (adm )?drain\b"),
    ("reboot", r"docker node update .*--availability[= ]drain\b"),
    ("reboot", r"reload( in \S+)?$"),
    ("reboot", r"(virsh reboot|govc vm\.power -(r|reset))\b"),
    ("reboot", r"(aws ec2 reboot-instances|az vm restart|gcloud compute instances reset|openstack server reboot)\b"),
    ("poweroff", r"esxcli (\S+ )*system shutdown poweroff\b"),
    ("poweroff", r"(shutdown)\b(?!.* (-c|-r)\b)(?!.*--help)"),
    ("poweroff", r"(poweroff|halt|stop-computer)\b"),
    ("poweroff", r"systemctl (-\S+ )*(poweroff|halt)\b"),
    ("poweroff", r"(init|telinit) 0\b"),
    ("poweroff", r"ipmitool .*power (off|soft)\b"),
    ("poweroff", r"(virsh (shutdown|destroy)|govc vm\.power -(off|s))\b"),
    ("poweroff", r"(aws ec2 stop-instances|az vm (stop|deallocate)|gcloud compute instances stop|openstack server stop)\b"),
    # patching
    ("patch", r"(dnf|yum|microdnf) (-\S+ )*(update|upgrade|update-minimal|upgrade-minimal|distro-sync)\b"),
    ("patch", r"(apt|apt-get) (-\S+ )*(upgrade|dist-upgrade|full-upgrade)\b"),
    ("patch", r"(dnf|yum) (-\S+ )*install (-\S+ )*kernel\b"),
    ("patch", r"kubeadm (-\S+ )*upgrade (apply|node)\b"),
    ("patch", r"(fwupdmgr (update|install)|install-windowsupdate|esxcli software (vib|profile) (update|install))\b"),
    # deletion
    ("delete", r"(lvremove|vgremove|pvremove|wipefs (\S+ )*(-a|--all))\b"),
    ("delete", r"(terraform|tofu) (\S+ )*(destroy\b|apply .*-destroy\b)"),
    ("delete", r"(kubectl|oc|k) delete (namespaces?|ns|nodes?|pv|pvc|persistentvolumes?|persistentvolumeclaims?|crds?|customresourcedefinitions?)\b"),
    ("delete", r"aws (ec2 (terminate-instances|delete-volume)|s3 rb|rds delete-\S+|cloudformation delete-stack|s3api delete-bucket)\b"),
    ("delete", r"(az|gcloud) (?!.*(rule|rules|nsg|role|binding|route|snapshot)).*\bdelete\b"),
    ("delete", r"openstack (server|volume|stack) delete\b"),
    ("delete", r"virsh undefine\b"),
    ("delete", r"docker (volume (rm|remove|prune)|system prune .*--volumes)\b"),
    ("delete", r"(helm (uninstall|delete))\b"),
    ("delete", r"(write erase|erase startup-config|clear-disk|remove-vm)\b"),
    ("delete", r"oc delete (project|projects)\b"),
    ("delete", r"docker (service|stack|node) (rm|remove)\b|docker swarm leave\b"),
    ("delete", r"aiplat deploy delete\b|bq (-\S+ )*rm\b"),
    ("delete", _REDIS + r"(flushall|flushdb)\b"),
    # firewall
    ("firewall", r"az (redis|postgres|sql) .*firewall-rules? (create|delete|update)\b"),
    ("firewall", r"firewall-cmd (?!.*--(list|get|query|info|state|help|reload|check))(.*--(add|remove|set|change|new|delete)-)"),
    ("firewall", r"ufw (--force )?(allow|deny|reject|delete|enable|disable|insert)\b"),
    ("firewall", r"(iptables|ip6tables) (-t \S+ )?(-A|-I|-D|-F|-P|-R|--append|--insert|--delete|--flush|--policy)\b"),
    ("firewall", r"nft (add|delete|flush|insert|replace)\b"),
    ("firewall", r"(new|set|remove|disable|enable)-netfirewall(rule|profile)\b"),
    ("firewall", r"aws ec2 (authorize|revoke|modify)-security-group"),
    ("firewall", r"(az network nsg|gcloud compute firewall-rules|openstack security group)( rule)? (create|delete|update|add|remove)\b"),
    ("firewall", r"(kubectl|oc|k) delete (networkpolicy|netpol|networkpolicies)\b"),
    ("network", r"aiplat gateway route set\b"),
    # network (network devices: entering configuration mode is the change)
    ("network", r"(configure( terminal| private| exclusive)?|conf t\S*|config t\S*)$"),
    ("network", r"config (firewall|router|system|vpn)\b"),
    ("network", r"nmcli (-\S+ )*(con|connection) (mod|modify|add|del|delete|down|edit)\b"),
    ("network", r"ip (-\S+ )*(route|addr|address|a|r) (add|del|delete|replace|change|flush)\b"),
    ("network", r"ip (-\S+ )*link (set|add|del|delete)\b"),
    ("network", r"aws ec2 (create|delete|replace)-(route|subnet|vpc|nat|internet-gateway)"),
    ("network", r"(az network|gcloud compute) (route-table|routes|vnet|networks|vpn)\S*.*\b(create|delete|update)\b"),
    ("network", r"(new|remove|set)-(netroute|netipaddress|dnsclientserveraddress)\b"),
    # access
    ("account", r"(passwd (-u|--unlock)\b|passwd(?! .*(-S|--status))|unlock-adaccount|set-adaccountpassword|enable-adaccount|faillock .*--reset|chage)\b"),
    ("access", r"(usermod .*(-aG|-G|--append)|gpasswd (-a|-d)|visudo|userdel|deluser)\b"),
    ("access", r"aws iam (attach|detach|put|create|delete|add|remove|update)-"),
    ("access", r"(az role assignment (create|delete)|gcloud .*(add|remove)-iam-policy-binding|openstack role (add|remove))\b"),
    ("access", r"(kubectl|oc|k) (create|delete) (rolebinding|clusterrolebinding|role|clusterrole)\b"),
    ("access", r"(add|remove)-adgroupmember|(remove|disable)-ad(user|account)\b"),
    ("access", r"oc adm policy (add|remove)-\S+"),
    ("access", r"aiplat gateway key revoke\b"),
    ("access", _REDIS + r"acl (setuser|deluser|save|load)\b"),
    # database
    ("database", _REDIS + r"(config (set|rewrite)|replicaof|slaveof)\b"),
    ("database", rf"(mysql|mariadb|psql|sqlcmd) .*({_SQL})"),
    ("database", rf"({_SQL})"),
    ("database", rf"(systemctl (-\S+ )*(restart|stop)|service) {_DB_SERVICES}( restart| stop)?$"),
    # storage
    ("storage", r"(storage failover (takeover|giveback)|snapmirror (break|delete)|lvreduce)\b"),
    ("storage", r"az (site-recovery|redis|postgres|sql) .*failover\b"),
    # pre-approved routine work (logged, never refused)
    ("restart", r"(systemctl (-\S+ )*(restart|reload|stop|try-restart|reload-or-restart)|service \S+ (restart|reload|stop)|restart-service|stop-service)\b"),
    ("rollback", r"((kubectl|oc|k) rollout undo|helm rollback|argocd app rollback)\b"),
    ("deploy", r"((kubectl|oc|k) rollout restart|helm (upgrade|install)|argocd app sync|ansible-playbook(?! .*(--check|--syntax-check)))\b"),
    ("deploy", r"docker (stack deploy|service update)\b|aiplat deploy create\b|gcloud (app deploy|deploy releases create)\b"),
    ("capacity", r"((kubectl|oc|k) scale|lvextend|vgextend|docker service scale|aiplat deploy (scale|autoscale))\b"),
)]
_COMPILED = [(kind, re.compile(rx, re.I)) for kind, rx in _COMMANDS]
_SKIP = {"sudo", "nohup", "time", "exec", "command", "then", "do", "else", "if", "while", "!", "{", "}"}
_WRAPPED = {"bash", "sh", "zsh"}


def _segments(line: str) -> list[list[str]]:
    """The simple commands of a typed line. Here-document bodies are data, not commands."""
    from apps.labs import shown_solution

    out: list[list[str]] = []
    for command in shown_solution.split_commands(str(line or "")):
        if "<<" in command:
            command = command.split("\n", 1)[0]
        for part in command.replace("\\\n", " ").split("\n"):
            try:
                lex = shlex.shlex(part, posix=True, punctuation_chars=";&|()")
                lex.whitespace_split = True
                tokens = list(lex)
            except ValueError:
                tokens = part.split()
            current: list[str] = []
            for token in [*tokens, ";"]:
                if token and set(token) <= set(";&|()"):
                    if current:
                        out.append(current)
                    current = []
                else:
                    current.append(token)
    return out


def _normalise(tokens: list[str], depth: int) -> list[str]:
    """The commands one segment runs: without sudo and variable prefixes; ``ssh host cmd`` and ``sh -c cmd`` opened."""
    while tokens and (tokens[0] in _SKIP or re.match(r"^[A-Za-z_]\w*=", tokens[0])):
        tokens = tokens[1:]
        while tokens and tokens[0].startswith("-"):
            tokens = tokens[2:] if tokens[0] in ("-u", "-g") else tokens[1:]
    if not tokens:
        return []
    program = tokens[0].rsplit("/", 1)[-1]
    rest = tokens[1:]
    if depth < 2 and program in _WRAPPED and "-c" in rest and rest.index("-c") + 1 < len(rest):
        return [c for s in _segments(rest[rest.index("-c") + 1]) for c in _normalise(s, depth + 1)]
    if depth < 2 and program == "ssh":
        words = list(rest)
        while words and words[0].startswith("-"):
            words = words[2:] if words[0] in ("-i", "-p", "-o", "-l") else words[1:]
        return [c for s in _segments(" ".join(words[1:])) for c in _normalise(s, depth + 1)]
    if program in ("kubectl", "oc", "k"):
        cleaned, skip = [], False
        for word in rest:
            if skip:
                skip = False
            elif word in ("-n", "--namespace", "--context", "--kubeconfig"):
                skip = True
            elif not word.startswith(("--namespace=", "--context=", "--kubeconfig=")):
                cleaned.append(word)
        rest = cleaned
    return [" ".join([program, *rest])]


def classify_command(line: str, cwd: str = "/root", read=None) -> list[str]:
    """The classes of every major action in a typed line, in the order they would run.

    ``cwd`` resolves the paths the line writes; ``read(path)`` gives a script's text (None when there is none), so that
    running a script is judged by what it would change."""
    return _classify(line, cwd, read, 0)[0]


def _classify(line: str, cwd: str, read, depth: int) -> tuple[list[str], bool]:
    """(classes, whether the line changes anything at all)."""
    found: list[str] = []
    changed = False

    def add(kinds):
        found.extend(k for k in kinds if k not in found)

    for segment in _segments(line):
        for command in _normalise(segment, 0):
            if re.search(r"(^| )--(help|dry-run(=\S+)?)\b", command):
                continue
            words = command.split(" ")
            if words[0] == "cd" and len(words) > 1:
                cwd = config_changes.resolve(words[1], cwd)
                continue
            kind = next((k for k, rx in _COMPILED if rx.match(command)), None)
            if kind:
                add([kind])
                changed = True
            if config_changes.edits_config(command, words, cwd):
                add(["config"])
                changed = True
            changed = changed or config_changes.changes_something(command, words, cwd)
            # `sudo ./fix.sh` and `./fix.sh` name the script by path; _normalise keeps only the program's name.
            raw = next((segment[i:] for i, w in enumerate(segment) if w.rsplit("/", 1)[-1] == words[0]), words)
            _path, content = config_changes.script_of(raw, cwd, read)
            if not content or depth >= 2:
                continue
            if content.startswith("#!") and "python" in content.split("\n", 1)[0] or _path.endswith(".py"):
                wrote, runs = config_changes.python_writes(content)
                inner, did = _classify("\n".join(runs), cwd, read, depth + 1)
                did = did or wrote
            else:
                body = "\n".join(x for x in content.split("\n") if not x.lstrip().startswith("#"))
                inner, did = _classify(body, cwd, read, depth + 1)
            if inner or did:
                add([*inner, "config"])
                changed = True
    return found, changed


# Console action routes whose payload carries a command line.
_CLI_ACTIONS = {"cli", "kubectl", "gke_kubectl", "gcloud_cli", "az_cli", "cloud_shell", "aws_cli", "kms_cli", "powershell",
                "run_command", "guest_exec", "switch_cli", "hw_shell"}
_CLI_PREFIX = {"gke_kubectl": "kubectl", "gcloud_cli": "gcloud", "az_cli": "az", "cloud_shell": "az", "aws_cli": "aws"}
# Consoles that analyse or practise and change no company system.
_TOOLS = {"wireshark", "datascience", "aiml", "otel", "secops", "soc", "monitoring"}
# Housekeeping that reads like a major action and is not one.
_MINOR = re.compile(
    r"^(delete_(all_)?snapshots?|delete_(alarm_definition|file|object|schedule|scrape_target|pod|key_pair)|remove_("
    r"panel|cdrom|finding|container|image|node|secret|container_env)|reset|reset_file|.*(check|list|get|describe|"
    r"analyze|simulate|preview|query).*)$")

_ACTIONS: list[tuple[str, re.Pattern]] = [(kind, re.compile(rx)) for kind, rx in (
    ("reboot", r"^(reboot(_\w+)?|restart_vm|reset_(instance|vm)|power_cycle|drain_node|reset_guest)$"),
    ("poweroff", r"^(power_off(_\w+)?|(stop|deallocate)_(instance|vm)|shutdown(_\w+)?)$"),
    ("patch", r"^(install_updates|vami_install_patches|apply_upgrade|update_firmware|bios_flash|bmc_flash_target|upgrade_(cluster|node|host)\w*|upgrade_ontap)$"),
    ("firewall", r"(security_group|sg_rule|nsg|firewall|nacl|_acl\b|network_acl|^(open|close)_port$)"),
    ("delete", r"^(delete_\w+|terminate_\w+|destroy|terraform_destroy|remove_(datastore|disk|volume|resource_pool|vapp)|raid_delete_vd|maas_(delete_machine|delete|release)|prune_volumes)$"),
    ("access", r"(iam_|_iam|access_key|assign_(user_)?role|role_assignment|user_policy|_permission|(add|remove)_user_(to|from)_group|set_vcenter_role|create_role|set_org_policy|_policy_binding|tighten_policy|migrate_user_to_irsa)"),
    ("network", r"(route|subnet|vswitch|portgroup|_vlan|vlan_|dvs|dv_switch|internet_gateway|nat_gateway|vpc|bmc_update_network|change_network|connect_network|disconnect_network|create_network|remove_network|host_uplink|fix_pxe_vlan|maas_add_dns_record|configure_dns)"),
    ("storage", r"(failover|takeover|giveback|break_mirror|resync_mirror)"),
    ("account", r"(reset_user_password|set_user_enabled|enable_user)"),
    ("rollback", r"^(revert_snapshot|rollback\w*)$"),
    ("restart", r"^(restart_\w+|docker_compose_restart|stop_container|stop_service)$"),
    ("deploy", r"^(deploy_\w+|apply_deployment|create_deployment|run_pipeline|launch_(template|workflow)|maas_deploy|rolling_update_mig)$"),
    ("capacity", r"^(add_disk|scale_deployment|expand_\w+|resize_\w+)$"),
)]
_POWER_MODES = {"off": "poweroff", "soft": "poweroff", "reset": "reboot", "cycle": "reboot"}


def classify_action(console: str, action: str, payload: dict | None = None) -> list[str]:
    """The classes of a console action. ``console`` is its name in the URL ("" for vSphere)."""
    payload = payload or {}
    action = str(action or "")
    if action in ("write_file", "edit_file") and (console in ("otel", "mesh") or config_changes.is_config(
            str(payload.get("path") or payload.get("file") or payload.get("name") or ""), "/")):
        return ["config"]
    if action == "apply_configmap":
        return ["config"]
    if action == "panos_cli":  # the candidate configuration changes nothing until it is committed
        return ["firewall"] if str(payload.get("line") or "").strip().lower().startswith("commit") else []
    if console in _TOOLS:
        return []
    if action in _CLI_ACTIONS:
        line = str(payload.get("command") or payload.get("line") or payload.get("cmd") or "").strip()
        prefix = _CLI_PREFIX.get(action)
        if prefix and line and line.split()[0] != prefix:
            line = f"{prefix} {line}"
        return classify_command(line)
    if action in ("bmc_power", "ipmi_power", "maas_power", "power_state", "vapp_power"):
        word = _POWER_MODES.get(str(payload.get("mode") or payload.get("state") or payload.get("op")
                                    or payload.get("power") or "").lower())
        return [word] if word else []
    if _MINOR.match(action):
        return []
    if console == "docker":  # containers and their networks are disposable; volumes hold data
        return ["delete"] if action in ("remove_volume", "prune_volumes") else (
            ["restart"] if action in ("restart_container", "stop_container", "docker_compose_restart") else [])
    if console == "commvault" and "policy" in action:
        return []
    kind = next((k for k, rx in _ACTIONS if rx.search(action)), None)
    return [kind] if kind else []
