"""Faults: service configuration files, RHEL subsystems (tuned, kdump, auditd, sssd, chrony, sysctl, boot) and specifics."""
from __future__ import annotations

import json

from apps.labs.provisioner.simulation import lw_boot, lw_misc, lw_mount, lw_rhel, lw_rhel2
from apps.labs.provisioner.simulation.rhel_os import SimProcess
from apps.labs.provisioner.simulation.rhel_os import RHELOSState as SimState

from .linux_practice_core import *  # noqa: F401,F403
from .linux_practice_core import GIB, F, L, exists, fault, lx, lw_fs, lw_net, lw_pkg, lw_sec, lw_sys
from .linux_practice_faults_a import _APPS, _PEOPLE, _TEAMS, _app_unit, _lvm_world, _user
from .linux_practice_faults_b import _net_setup, _sshd
from .linux_practice_tools import bond_ports, px

RH = lw_rhel.rh
lw_rhel._SSHD_KNOWN.update({"chrootdirectory", "forcecommand"})  # real directives the config test must accept


# =========================================================================== services that read a configuration file
def _applied(state, unit_name):
    return lx(state).get("applied", {}).get(unit_name)


_HOOKED = set()


def _hook(unit_name, paths):
    """Remember what the daemon read when it last (re)started."""
    if unit_name in _HOOKED:
        return
    _HOOKED.add(unit_name)
    prev = lw_sys.START_HOOKS.get(unit_name)

    def hook(state, shell, _u=unit_name):
        res = prev(state, shell) if prev else None
        watch = lx(state).get("watch", {}).get(_u)
        if watch and not res:
            lx(state).setdefault("applied", {})[_u] = {p: state.read_file(p) or "" for p in watch}
        return res
    lw_sys.START_HOOKS[unit_name] = hook


def _daemon(state, name, path, content, mode_="644", active=True):
    exe = f"/usr/sbin/{name}"
    put(state, exe, "bin", "755")
    put(state, path, content, mode_)
    lx(state).setdefault("watch", {}).setdefault(name, []).append(path)
    L.add_unit(state, name, f"[Unit]\nDescription={name}\n\n[Service]\nType=simple\nExecStart={exe}\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    if active:
        L.start_unit(state, name)
        lx(state).setdefault("applied", {})[name] = {path: content}


def _running_with(state, unit_name, path, want):
    text = (_applied(state, unit_name) or {}).get(path, "")
    return is_active(state, unit_name) and want(text)


def _text_value(text, key):
    val = None
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith(("#", ";")):
            continue
        m = re.match(rf"{re.escape(key)}(?:\s*=\s*|\s+)(.*)$", ln)
        if m:
            val = m.group(1).strip().strip('"')
    return val


def cfg(*, daemon, path, header, key, bad, good, name, symptom, concept, sep="=", tags=(), mode_="644"):
    """One wrong directive in a daemon's configuration: fix it, then make the daemon re-read it."""
    _hook(daemon, [path])

    def setup(state):
        _daemon(state, daemon, path, f"{header}{key}{sep}{bad}\n", mode_)

    def t_file(st):
        got = _text_value(read(st, path), key)
        return yes(got == good, f"{path} has {key} = {got}")

    def t_run(st):
        return yes(_running_with(st, daemon, path, lambda t: _text_value(t, key) == good), f"{daemon} is not running with the corrected setting")

    pattern = f"s|^{key}{re.escape(sep) if sep != ' ' else ' '}.*|{key}{sep}{good}|"
    return F(name=name, setup=setup, tasks=[(f"{path} sets {key} to {good}", t_file), (f"{daemon} has been restarted with {key}={good}", t_run)],
             fix=[f"sed -i '{pattern}' {path}", f"systemctl restart {daemon}"], symptom=symptom, objective=f"Set {key}={good} and apply it",
             look=f"`cat {path}`, `systemctl status {daemon}`.", concept=concept, shape=f"edit {path}; systemctl restart {daemon}", tags=list(tags) or [daemon])


@fault("logind")
def cfg_logind(n):
    return cfg(daemon="systemd-logind", path="/etc/systemd/logind.conf", header="[Login]\n", key="KillUserProcesses", bad="yes", good="no", name="keep user sessions",
               symptom="tmux sessions are killed when users log out.", concept="KillUserProcesses in logind.conf decides what survives logout.", tags=("logind",))


@fault("resolved")
def cfg_resolved(n):
    k, bad, good = pick([("DNSStubListener", "no", "yes"), ("Cache", "no", "yes"), ("DNSSEC", "yes", "allow-downgrade")], n)
    return cfg(daemon="systemd-resolved", path="/etc/systemd/resolved.conf", header="[Resolve]\n", key=k, bad=bad, good=good, name=f"resolved {k}",
               symptom=f"DNS behaves badly: resolved.conf sets {k}={bad}; the standard is {good}.", concept="systemd-resolved reads resolved.conf when it starts.", tags=("dns",))


@fault("oomd")
def cfg_oomd(n):
    limit = pick(["80%", "85%", "90%", "75%"], n)
    return cfg(daemon="systemd-oomd", path="/etc/systemd/oomd.conf", header="[OOM]\n", key="DefaultMemoryPressureLimit", bad="20%", good=limit, name="oomd threshold",
               symptom=f"systemd-oomd kills healthy services at 20% memory pressure; the limit must be {limit}.", concept="The pressure limit decides when oomd acts.", tags=("oomd",))


@fault("dnfauto")
def cfg_dnfauto(n):
    k, bad, good = pick([("upgrade_type", "default", "security"), ("apply_updates", "no", "yes"), ("download_updates", "no", "yes")], n)
    return cfg(daemon="dnf-automatic", path="/etc/dnf/automatic.conf", header="[commands]\n", key=k, bad=bad, good=good, name=f"unattended updates ({k})",
               symptom=f"Automatic updates are misconfigured: {k} is {bad}, policy says {good}.", concept="dnf-automatic reads /etc/dnf/automatic.conf.", sep=" = ", tags=("dnf",))


@fault("kdump")
def kd_path(n):
    good = pick(["/var/crash", "/srv/crash", "/var/lib/kdump"], n)
    return cfg(daemon="kdump", path="/etc/kdump.conf", header="# kdump configuration\ncore_collector makedumpfile -l --message-level 7 -d 31\n", key="path", bad="/tmp/dumps",
               good=good, name="crash dump location", symptom=f"Crash dumps are written to /tmp and disappear; they belong in {good}.",
               concept="kdump.conf `path` says where vmcores go; kdump must reload it.", sep=" ", tags=("kdump",))


@fault("kdumpsvc", "kdump")
def kd_service(n):
    def setup(state):
        put(state, "/usr/sbin/kdumpctl", "bin", "755")
        L.add_unit(state, "kdump", "[Unit]\nDescription=Crash recovery kernel arming\n\n[Service]\nType=simple\nExecStart=/usr/sbin/kdumpctl start\n\n[Install]\nWantedBy=multi-user.target\n")

    return F(name="arm kdump", setup=setup, tasks=[("kdump.service is active", lambda s: yes(is_active(s, "kdump"), "kdump is not running")),
             ("kdump.service is enabled at boot", lambda s: yes(is_enabled(s, "kdump"), "kdump is disabled"))],
             fix=["systemctl enable --now kdump"], symptom="A kernel crash left no vmcore: kdump is not running.", objective="Start and enable kdump",
             look="`systemctl status kdump`.", concept="Without the kdump service no capture kernel is loaded.", shape="systemctl enable --now kdump", tags=["kdump"])


@fault("auditconf")
def a_conf(n):
    k, bad, good = pick([("max_log_file_action", "IGNORE", "ROTATE"), ("space_left_action", "ignore", "syslog"), ("max_log_file", "1", "32"), ("num_logs", "1", "10")], n)
    return cfg(daemon="auditd-conf", path="/etc/audit/auditd.conf", header="log_file = /var/log/audit/audit.log\n", key=k, bad=bad, good=good, name=f"audit log policy ({k})",
               symptom=f"auditd.conf has {k} = {bad}; the logging policy requires {good}.", concept="auditd.conf controls log rotation and disk-full behaviour.", sep=" = ", mode_="640", tags=("auditd",))


@fault("sssd")
def ss_conf(n):
    k, bad, good = pick([("cache_credentials", "false", "true"), ("access_provider", "deny", "simple"), ("default_shell", "/sbin/nologin", "/bin/bash"),
                         ("enumerate", "true", "false"), ("fallback_homedir", "/tmp/%u", "/home/%u")], n)
    return cfg(daemon="sssd", path="/etc/sssd/sssd.conf", header="[sssd]\nservices = nss, pam\ndomains = corp\n\n[domain/corp]\nid_provider = ldap\n", key=k, bad=bad, good=good,
               name=f"directory login setting {k}", symptom=f"Directory logins misbehave: sssd.conf has {k} = {bad} and must have {good}.",
               concept="sssd reads sssd.conf at start; it refuses files readable by others.", sep=" = ", mode_="600", tags=("sssd",))


@fault("sssdperm")
def ss_perm(n):
    f = "/etc/sssd/conf.d/10-" + pick(_TEAMS, n) + ".conf"

    def setup(state):
        put(state, f, "[domain/corp]\ncache_credentials = true\n", "664")

    return F(name="sssd file permissions", setup=setup,
             tasks=[(f"{f} is mode 600 and owned by root", lambda s: yes(exists(s, f) and mode(s, f) == 0o600 and owner(s, f)[0] == "root", "sssd ignores configuration others can read"))],
             fix=[f"chmod 600 {f}"], symptom=f"sssd ignores the snippet {f} because of its permissions.", objective="Protect the sssd snippet", look=f"`ls -l {f}`.",
             concept="SSSD requires root-owned 0600 configuration.", shape="chmod 600 FILE", keep=f"{f} keeps its settings",
             guard=lambda s: yes("cache_credentials" in read(s, f), f"{f} was emptied"), damage=[f"truncate -s 0 {f}"], tags=["sssd"])


@fault("nsswitch")
def ss_nss(n):
    db, want = pick([("passwd", "files sss"), ("group", "files sss"), ("shadow", "files sss"), ("sudoers", "files sss")], n)

    def setup(state):
        text = read(state, "/etc/nsswitch.conf")
        text = "\n".join(ln for ln in text.splitlines() if not ln.startswith(db + ":")) + f"\n{db}:      files\n"
        put(state, "/etc/nsswitch.conf", text, "644")

    def cur(s):
        return " ".join((conf_value(s, "/etc/nsswitch.conf", db + ":", sep=r"\s*") or "").split())

    return F(name=f"directory lookups for {db}", setup=setup, tasks=[(f"nsswitch.conf resolves {db} from files then sss", lambda s: yes(cur(s).split()[:2] == ["files", "sss"], f"{db}: {cur(s)}"))],
             fix=[f"sed -i 's/^{db}:.*/{db}:      {want}/' /etc/nsswitch.conf"], symptom=f"Directory users are unknown because the {db} database only consults local files.",
             objective=f"Add sss to the {db} lookup order", look="`cat /etc/nsswitch.conf`.", concept="NSS asks the sources of each database from left to right.",
             shape="edit the database line", keep="local files stay first", guard=lambda s: yes("files" in cur(s), "local accounts were cut off"),
             damage=[f"sed -i 's/^{db}:.*/{db}: sss/' /etc/nsswitch.conf"], tags=["nsswitch"])


@fault("nsshosts")
def nss_hosts(n):
    def setup(state):
        text = "\n".join(ln for ln in read(state, "/etc/nsswitch.conf").splitlines() if not ln.startswith("hosts:")) + "\nhosts:      ldap dns files\n"
        put(state, "/etc/nsswitch.conf", text, "644")

    def cur(s):
        return (conf_value(s, "/etc/nsswitch.conf", "hosts:", sep=r"\s*") or "").split()

    return F(name="name resolution order", setup=setup,
             tasks=[("Host lookups try /etc/hosts first, then DNS", lambda s: yes(cur(s)[:2] == ["files", "dns"], f"hosts: {' '.join(cur(s))}")),
                    ("The dead ldap source is no longer consulted for hosts", lambda s: yes(cur(s) and "ldap" not in cur(s), "ldap is still listed"))],
             fix=["sed -i 's/^hosts:.*/hosts:      files dns myhostname/' /etc/nsswitch.conf"], symptom="Logins and lookups are slow: hosts are looked up in a dead LDAP server before files and DNS.",
             objective="Correct the hosts lookup order", look="`grep hosts /etc/nsswitch.conf`.", concept="Each unreachable source adds a timeout before the next one is tried.",
             shape="edit the hosts: line", keep="the passwd line is untouched", guard=lambda s: yes("files" in (conf_value(s, "/etc/nsswitch.conf", "passwd:", sep=r"\s*") or ""), "passwd lookups were changed"),
             damage=["sed -i '/^passwd:/d' /etc/nsswitch.conf"], tags=["nsswitch"])


# =========================================================================== chrony / time
CHRONY_BAD = "pool 2.pool.ntp.org iburst\ndriftfile /var/lib/chrony/drift\nrtcsync\n"


def _chrony(state, conf, running=True):
    RH(state)["chrony"] = {"reach": ["ntp1.corp.example", "ntp2.corp.example", "time.corp.example"], "offset": 3.0, "applied": None}
    put(state, "/etc/chrony.conf", conf, "644")
    put(state, "/usr/sbin/chronyd", "bin", "755")
    L.add_unit(state, "chronyd", "[Unit]\nDescription=NTP client/server\n\n[Service]\nType=simple\nExecStart=/usr/sbin/chronyd\n\n[Install]\nWantedBy=multi-user.target\n",
               enabled="enabled" if running else "disabled")
    if running:
        L.start_unit(state, "chronyd")


@fault("chrony")
def ch_server(n):
    host = pick(["ntp1.corp.example", "ntp2.corp.example", "time.corp.example"], n)

    def setup(state):
        _chrony(state, CHRONY_BAD)

    def t1(s):
        lines = [ln.split() for ln in read(s, "/etc/chrony.conf").splitlines()]
        return yes(any(x[:2] == ["server", host] and "iburst" in x for x in lines), f"there is no `server {host} iburst` line")

    return F(name=f"time source {host}", setup=setup,
             tasks=[(f"chrony.conf uses `server {host} iburst`", t1), ("chronyd is synchronised to that server", lambda s: yes(t1(s)[0] and lw_rhel.chrony_selected(s) == host, "chronyd has not synchronised to it"))],
             fix=[f"sed -i 's/^pool .*/server {host} iburst/' /etc/chrony.conf", "systemctl restart chronyd"], symptom=f"The clock drifts: the public pool is blocked; use {host} with fast initial sync.",
             objective=f"Synchronise to {host}", look="`chronyc sources`, `cat /etc/chrony.conf`.", concept="A server line with iburst syncs quickly; chronyd reads it at start.",
             shape="edit chrony.conf; systemctl restart chronyd; chronyc sources", tags=["chrony", "ntp"])


@fault("chronysvc", "chrony")
def ch_service(n):
    def setup(state):
        _chrony(state, "server ntp1.corp.example iburst\ndriftfile /var/lib/chrony/drift\n", running=False)

    return F(name="start time sync", setup=setup, tasks=[("chronyd is running", lambda s: yes(is_active(s, "chronyd"), "chronyd is stopped")),
             ("chronyd starts at boot", lambda s: yes(is_enabled(s, "chronyd"), "chronyd is disabled"))],
             fix=["systemctl enable --now chronyd"], symptom="NTP is not synchronising: the daemon is off.", objective="Start and enable chronyd", look="`timedatectl`, `systemctl status chronyd`.",
             concept="Without chronyd nothing disciplines the clock.", shape="systemctl enable --now chronyd", tags=["chrony"])


@fault("chronyconf", "chrony")
def ch_allow(n):
    net_ = f"10.{20 + n % 60}.0.0/16"

    def setup(state):
        _chrony(state, "server ntp1.corp.example iburst\ndriftfile /var/lib/chrony/drift\n")

    def t1(s):
        return yes(net_ in lw_rhel.chrony_parse(s)[0]["allow"], f"chrony.conf does not allow {net_}")

    return F(name=f"serve time to {net_}", setup=setup, tasks=[(f"chronyd allows NTP clients from {net_}", t1),
             ("chronyd was restarted and is running", lambda s: yes(t1(s)[0] and is_active(s, "chronyd"), "chronyd is not running with the new line"))],
             fix=[f"echo 'allow {net_}' >> /etc/chrony.conf", "systemctl restart chronyd"], symptom=f"Lab machines in {net_} cannot get time from this host.",
             objective=f"Serve NTP to {net_}", look="`grep allow /etc/chrony.conf`.", concept="chronyd answers clients only when an allow line matches them.",
             shape="add an allow line; restart chronyd", keep="the upstream server line stays", guard=lambda s: yes("server ntp1.corp.example" in read(s, "/etc/chrony.conf"), "the upstream server was removed"),
             damage=["sed -i '/^server/d' /etc/chrony.conf"], tags=["chrony"])


@fault("tz")
def ch_tz(n):
    zone = pick(["Europe/Berlin", "Asia/Kolkata", "America/New_York", "Asia/Tokyo", "Europe/London", "Australia/Sydney", "America/Chicago"], n)
    return F(name=f"time zone {zone}", setup=lambda s: None, tasks=[(f"The system time zone is {zone}", lambda s: yes(lw_misc.tz_name(s) == zone, f"the zone is {lw_misc.tz_name(s)}"))],
             fix=[f"timedatectl set-timezone {zone}"], symptom=f"Log timestamps are in UTC; this site runs on {zone}.", objective=f"Set the time zone to {zone}",
             look="`timedatectl`.", concept="timedatectl links /etc/localtime to the chosen zone.", shape="timedatectl set-timezone AREA/CITY", tags=["time"])


# =========================================================================== audit rules
def _audit(state):
    RH(state).setdefault("audit", {"loaded": [], "enabled": 1})
    L.mkdir(state, "/etc/audit/rules.d", "750")
    if "/etc/audit/rules.d/audit.rules" not in state.vfs:
        put(state, "/etc/audit/rules.d/audit.rules", "-D\n-b 8192\n-f 1\n", "640")


def _audit_persisted(state):
    return [ln for _f, ln in lw_rhel.audit_file_rules(state)]


def _norm(state, rule):
    return lw_rhel.audit_parse_rule(state, rule)[1]


def _audit_fault(rule, key, name, symptom, what):
    def setup(state):
        _audit(state)

    def saved(s):
        return yes(_norm(s, rule) in {_norm(s, x) for x in _audit_persisted(s)}, f"no file in /etc/audit/rules.d records {what}")

    def loaded(s):
        return yes(_norm(s, rule) in RH(s)["audit"]["loaded"], "the rule is not loaded in the running audit system")

    return F(name=name, setup=setup, tasks=[(f"A rules.d file watches {what} with key {key}", saved), ("The rule is loaded now", loaded)],
             fix=[f"echo '{rule}' > /etc/audit/rules.d/50-{key}.rules", "augenrules --load"], symptom=symptom, objective=f"Audit {what} persistently",
             look="`auditctl -l`, `ls /etc/audit/rules.d`.", concept="Rules in rules.d survive reboots; augenrules --load compiles and loads them.",
             shape="write -w PATH -p PERMS -k KEY (or -a ... -S ...) into rules.d; augenrules --load", tags=["auditd"])


@fault("audit_w")
def a_watch(n):
    path, key = pick([("/etc/passwd", "identity"), ("/etc/shadow", "shadowfile"), ("/etc/sudoers", "sudo-changes"), ("/etc/group", "groups"), ("/etc/hosts", "hostsfile"),
                      ("/etc/fstab", "mounts"), ("/etc/crontab", "cronchange")], n)
    return _audit_fault(f"-w {path} -p wa -k {key}", key, f"audit {path}", f"Changes to {path} are not audited (key {key} required).", f"writes and attribute changes of {path}")


@fault("audit_s")
def a_syscall(n):
    call, key = pick([("unlinkat", "deletions"), ("execve", "commands"), ("mount", "mounting"), ("init_module", "modules"), ("sethostname", "hostnaming"), ("settimeofday", "timechange")], n)
    return _audit_fault(f"-a always,exit -F arch=b64 -S {call} -k {key}", key, f"audit {call} calls", f"The {call} system call must be audited with key {key}.", f"the {call} system call")


@fault("auditsvc")
def a_service(n):
    def setup(state):
        put(state, "/usr/sbin/auditd", "bin", "755")
        L.add_unit(state, "auditd", "[Unit]\nDescription=Security Auditing Service\n\n[Service]\nType=simple\nExecStart=/usr/sbin/auditd\n\n[Install]\nWantedBy=multi-user.target\n")

    return F(name="start auditd", setup=setup, tasks=[("auditd is running", lambda s: yes(is_active(s, "auditd"), "auditd is stopped")),
             ("auditd starts at boot", lambda s: yes(is_enabled(s, "auditd"), "auditd is disabled"))],
             fix=["systemctl enable --now auditd"], symptom="No audit events are being recorded.", objective="Start and enable auditd", look="`systemctl status auditd`.",
             concept="The audit daemon writes the kernel's events to disk.", shape="systemctl enable --now auditd", tags=["auditd"])


# =========================================================================== sysctl
_SYSCTL = [("vm.swappiness", "60", "10"), ("net.core.somaxconn", "128", "4096"), ("net.ipv4.ip_forward", "0", "1"), ("fs.file-max", "8192", "2097152"),
           ("vm.nr_hugepages", "0", "512"), ("kernel.panic", "0", "10"), ("vm.max_map_count", "65530", "262144"), ("net.ipv4.tcp_syncookies", "0", "1"),
           ("kernel.sysrq", "1", "0"), ("vm.overcommit_memory", "0", "2")]


def _sysctl_world(state):
    d = RH(state).setdefault("sysctl", {"boot": {k: b for k, b, _g in _SYSCTL}, "runtime": {}})
    if not d["runtime"]:
        d["runtime"] = dict(d["boot"])
    L.mkdir(state, "/etc/sysctl.d", "755")


def _sysctl(i):
    key, bad, good = _SYSCTL[i % len(_SYSCTL)]
    f = f"/etc/sysctl.d/90-{key.split('.')[-1].replace('_', '-')}.conf"
    return F(name=f"kernel parameter {key}", setup=_sysctl_world,
             tasks=[(f"{key} is {good} in the running kernel", lambda s: yes(lw_rhel.sysctl_rt(s).get(key) == good, f"{key} = {lw_rhel.sysctl_rt(s).get(key)}")),
                    (f"{key}={good} is persisted for the next boot", lambda s: yes(lw_rhel.sysctl_persisted(s).get(key) == good, "no sysctl configuration file sets it"))],
             fix=[f"echo '{key} = {good}' > {f}", "sysctl --system"], symptom=f"The kernel parameter {key} is {bad}; this workload needs {good}, also after reboot.",
             objective=f"Set {key} to {good} now and persistently", look=f"`sysctl {key}`, `ls /etc/sysctl.d`.", concept="sysctl -w is temporary; a file in /etc/sysctl.d is applied at boot.",
             shape="write key = value into /etc/sysctl.d/NAME.conf; sysctl --system", tags=["sysctl"])


for _i, (_k, _b, _g) in enumerate(_SYSCTL):
    def _mk(n, _i=_i):
        return _sysctl(_i)
    _mk.__name__ = "y_" + _k.split(".")[-1].replace("-", "_")
    fault("sysctl_" + _k)(_mk)


# =========================================================================== tuned
def _tuned(state, active_profile, running=True):
    lx(state)["tuned"] = {"active": active_profile, "recommend": "virtual-guest"}
    put(state, "/etc/tuned/active_profile", active_profile + "\n", "644")
    put(state, "/usr/sbin/tuned", "bin", "755")
    L.add_unit(state, "tuned", "[Unit]\nDescription=Dynamic System Tuning Daemon\n\n[Service]\nType=simple\nExecStart=/usr/sbin/tuned\n\n[Install]\nWantedBy=multi-user.target\n",
               enabled="enabled" if running else "disabled")
    if running:
        L.start_unit(state, "tuned")
    else:
        state.services["tuned"].active, state.services["tuned"].sub_state = "inactive", "dead"


_PROFILES = ["throughput-performance", "virtual-guest", "latency-performance", "network-latency", "network-throughput", "virtual-host", "balanced", "accelerator-performance", "hpc-compute"]


@fault("tuned")
def t_profile(n):
    want = pick(_PROFILES, n)
    cur = "powersave" if want != "powersave" else "balanced"

    def setup(state):
        _tuned(state, cur)

    return F(name=f"tuned profile {want}", setup=setup, tasks=[(f"The active tuned profile is {want}", lambda s: yes(lw_rhel2.tuned_active(s) == want, f"active profile: {lw_rhel2.tuned_active(s)}"))],
             fix=[f"tuned-adm profile {want}"], symptom=f"The server runs the {cur} profile; this role requires {want}.", objective=f"Activate the {want} profile",
             look="`tuned-adm active`, `tuned-adm list`.", concept="tuned applies one profile and remembers it in /etc/tuned/active_profile.", shape="tuned-adm profile NAME", tags=["tuned"])


@fault("tunedsvc", "tuned")
def t_service(n):
    want = pick(_PROFILES, n + 3)

    def setup(state):
        _tuned(state, "", running=False)

    return F(name="enable tuned", setup=setup, tasks=[("tuned is running and enabled", lambda s: yes(is_active(s, "tuned") and is_enabled(s, "tuned"), "tuned is not both active and enabled")),
             (f"The profile {want} is active", lambda s: yes(lw_rhel2.tuned_active(s) == want, f"active profile: {lw_rhel2.tuned_active(s) or 'none'}"))],
             fix=["systemctl enable --now tuned", f"tuned-adm profile {want}"], symptom=f"Tuning is off: tuned is not running; the role needs profile {want}.",
             objective=f"Run tuned with profile {want}", look="`systemctl status tuned`, `tuned-adm active`.", concept="tuned-adm talks to the daemon, so start it first.",
             shape="systemctl enable --now tuned; tuned-adm profile NAME", tags=["tuned"])


# =========================================================================== boot loader and default kernel
def _grub(state):
    lx(state)["grub_lab"] = True
    return lw_rhel2.grub(state)


def _default_args(state):
    g = lw_rhel2.grub(state)
    return g["kernels"][g["default"]]["args"].split()


def _all_args(state):
    return [k["args"].split() for k in lw_rhel2.grub(state)["kernels"]]


@fault("grubargs")
def b_argadd(n):
    arg = pick(["transparent_hugepage=never", "audit=1", "audit_backlog_limit=8192", "intel_iommu=on", "elevator=none", "nmi_watchdog=1", "slub_debug=P", "page_poison=1"], n)

    def setup(state):
        _grub(state)

    return F(name=f"kernel argument {arg}", setup=setup, tasks=[(f"Every installed kernel boots with {arg}", lambda s: yes(all(arg in a for a in _all_args(s)), f"{arg} is missing from a boot entry"))],
             fix=[f"grubby --update-kernel=ALL --args={arg}"], symptom=f"The kernel command line lacks {arg}, required by the platform team.", objective=f"Add {arg} to all boot entries",
             look="`grubby --info=ALL`, `cat /proc/cmdline`.", concept="grubby edits boot entries; the change applies at the next boot.", shape="grubby --update-kernel=ALL --args=ARG",
             keep="root and LVM arguments stay", guard=lambda s: yes(all("rd.lvm.lv=rhel/root" in a for a in _all_args(s)), "the LVM root argument was removed"),
             damage=["grubby --update-kernel=ALL --remove-args=rd.lvm.lv"], tags=["grubby", "kernel"])


@fault("grubargs2")
def b_argrm(n):
    arg = pick(["selinux=0", "enforcing=0", "single", "nomodeset", "mem=1G", "maxcpus=1", "systemd.unit=rescue.target", "panic=1"], n)

    def setup(state):
        g = _grub(state)
        for k in g["kernels"]:
            k["args"] += " " + arg

    return F(name=f"remove {arg} from boot", setup=setup, tasks=[(f"No boot entry passes {arg} any more", lambda s: yes(all(arg not in a for a in _all_args(s)), f"{arg} is still on a kernel command line"))],
             fix=[f"grubby --update-kernel=ALL --remove-args={arg}"], symptom=f"Someone left {arg} on the kernel command line.", objective=f"Remove {arg} from all boot entries",
             look="`grubby --info=ALL`.", concept="A debugging argument left behind changes how every boot behaves.", shape="grubby --update-kernel=ALL --remove-args=ARG",
             keep="the other boot arguments stay", guard=lambda s: yes(all("rd.lvm.lv=rhel/root" in a for a in _all_args(s)), "the LVM root argument was removed"),
             damage=["grubby --update-kernel=ALL --remove-args=rd.lvm.lv"], tags=["grubby", "kernel"])


@fault("crashkernel")
def b_crash(n):
    size = pick(["256M", "384M", "512M", "192M"], n)

    def setup(state):
        g = _grub(state)
        for k in g["kernels"]:
            k["args"] = " ".join(a for a in k["args"].split() if not a.startswith("crashkernel="))

    return F(name=f"reserve crash kernel memory", setup=setup, tasks=[(f"Every kernel reserves crashkernel={size}", lambda s: yes(all(f"crashkernel={size}" in a for a in _all_args(s)), "no crashkernel reservation"))],
             fix=[f"grubby --update-kernel=ALL --args=crashkernel={size}"], symptom=f"kdump cannot start: no memory is reserved; reserve {size}.", objective=f"Reserve {size} for the capture kernel",
             look="`grubby --info=ALL`, `grep crashkernel /proc/cmdline`.", concept="kdump needs a crashkernel= reservation made at boot.", shape="grubby --update-kernel=ALL --args=crashkernel=SIZE", tags=["kdump", "grubby"])


@fault("grubdefault")
def b_default(n):
    def setup(state):
        _grub(state)["default"] = 1

    return F(name="default kernel", setup=setup, tasks=[("The newest kernel (5.14.0-362.8.1) is the default boot entry", lambda s: yes(lw_rhel2.grub(s)["default"] == 0, "an older kernel is the default"))],
             fix=[f"grubby --set-default=/boot/vmlinuz-{lw_rhel2.KERNELS[0]}"], symptom="After patching the host still boots the previous kernel.", objective="Make the newest kernel the default",
             look="`grubby --default-kernel`, `uname -r`, `grubby --info=ALL`.", concept="The boot default is independent of which kernels are installed.", shape="grubby --set-default=/boot/vmlinuz-VERSION",
             keep="the older kernel stays installed as a fallback", guard=lambda s: yes(len(lw_rhel2.grub(s)["kernels"]) == 2, "a kernel was removed"), tags=["grubby", "kernel"])


@fault("fstabboot")
def b_fstabline(n):
    mp = pick(["/mnt/oldsan", "/mnt/tapecache", "/mnt/legacy", "/mnt/usb-archive"], n)

    def setup(state):
        put(state, "/etc/fstab", read(state, "/etc/fstab") + f"/dev/sdz1 {mp} xfs defaults 0 0\n", "644")
        lw_mount.fstab_reloaded(state)

    def t(s):
        probs = [p for p in lw_boot.fstab_problems(s) if mp in p]
        return yes(not probs, probs[0].split("\n")[0] if probs else "")

    return F(name=f"dead fstab entry {mp}", setup=setup, tasks=[(f"/etc/fstab no longer holds a mandatory mount of the removed device on {mp}", t)],
             fix=[f"sed -i '/{mp.rsplit('/', 1)[1]}/d' /etc/fstab"], symptom=f"The next reboot would stop in emergency mode: fstab still mounts the removed disk on {mp}.",
             objective=f"Make the fstab entry for {mp} harmless", look="`cat /etc/fstab`, `lsblk`.", concept="A mandatory entry whose device is gone blocks the boot; delete it or mark it nofail.",
             shape="edit /etc/fstab", keep="the root and /boot entries stay", guard=lambda s: yes("/dev/mapper/rhel-root" in read(s, "/etc/fstab") and "/boot" in read(s, "/etc/fstab"), "a system entry was removed"),
             damage=["sed -i '/rhel-root/d' /etc/fstab"], tags=["fstab", "boot"])


@fault("nfsstale")
def b_nfsstale(n):
    srv = f"nas-old{n % 9}.corp.example"
    mp = pick(["/mnt/share", "/mnt/media", "/mnt/homes"], n)

    def setup(state):
        L.mkdir(state, mp, "755")
        put(state, "/etc/fstab", read(state, "/etc/fstab") + f"{srv}:/export {mp} nfs defaults 0 0\n", "644")

    def t(s):
        for ln in read(s, "/etc/fstab").splitlines():
            t_ = ln.split()
            if len(t_) >= 4 and not ln.startswith("#") and srv in t_[0] and "nofail" not in t_[3]:
                return False, f"fstab still waits for the retired server {srv}"
        return True, ""

    return F(name=f"retired NFS server", setup=setup, tasks=[(f"Boot and `mount -a` no longer depend on {srv}", t)], fix=[f"sed -i '/{srv}/d' /etc/fstab"],
             symptom=f"`df` and boot hang: fstab mounts {mp} from the retired server {srv}.", objective=f"Remove the dependency on {srv}", look="`cat /etc/fstab`.",
             concept="A hard NFS entry to a dead server hangs; remove it or add nofail,soft.", shape="edit /etc/fstab", keep="the local root entry stays",
             guard=lambda s: yes("/dev/mapper/rhel-root" in read(s, "/etc/fstab"), "the root entry was removed"), damage=["sed -i '/rhel-root/d' /etc/fstab"], tags=["nfs", "fstab"])


@fault("overmount")
def d_overmount(n):
    mp = f"/var/www-{pick(_APPS, n)}"

    def setup(state):
        L.mkdir(state, mp, "755")
        put(state, mp + "/index.html", "<h1>production</h1>\n", "644")
        lw_mount.add_blockdev(state, "/dev/sde1", "xfs", GIB // 1024, uuid="5f0e1d2c-aaaa-bbbb-cccc-000000000009", label="tmp", files={})
        lw_mount.do_mount(state, "/dev/sde1", mp, [])
        put(state, "/etc/fstab", read(state, "/etc/fstab") + f"/dev/sde1 {mp} xfs defaults 0 0\n", "644")

    return F(name=f"data hidden under {mp}", setup=setup,
             tasks=[(f"The files of {mp} are visible again", lambda s: yes(mp not in lw_fs.fs_table(s) and exists(s, mp + "/index.html"), f"{mp} is still covered by another filesystem")),
                    ("The stray mount will not come back at boot", lambda s: yes(not any(mp in ln.split() for ln in read(s, "/etc/fstab").splitlines() if not ln.startswith("#")), f"/etc/fstab still mounts over {mp}"))],
             fix=[f"umount {mp}", f"sed -i '/{mp.rsplit('/', 1)[1]}/d' /etc/fstab"], symptom=f"The web root {mp} looks empty after a change: an empty volume is mounted on top of it.",
             objective=f"Uncover {mp} permanently", look=f"`findmnt {mp}`, `cat /etc/fstab`.", concept="A mount hides what the directory contained; unmount it and drop its fstab line.",
             shape="umount DIR; edit /etc/fstab", keep="root stays in fstab", guard=lambda s: yes("/dev/mapper/rhel-root" in read(s, "/etc/fstab"), "the root entry was removed"),
             damage=["sed -i '/rhel-root/d' /etc/fstab"], tags=["mount"])


def _extra_fs(state, mp, dev, opts, fstab_opts):
    lw_mount.add_blockdev(state, dev, "xfs", 5 * GIB // 1024, uuid=f"aa11bb22-0000-4000-8000-{abs(sum(map(ord, mp))):012d}", label="x", files={"/README": "data\n"})
    L.mkdir(state, mp, "755")
    lw_mount.do_mount(state, dev, mp, opts)
    put(state, "/etc/fstab", read(state, "/etc/fstab") + f"{dev} {mp} xfs {fstab_opts} 0 0\n", "644")


def _mount_opts(state, mp):
    return str(lw_fs.fs_table(state).get(mp, {}).get("opts", "")).split(",")


def _fstab_opts(state, mp):
    for ln in read(state, "/etc/fstab").splitlines():
        t = ln.split()
        if len(t) >= 4 and not ln.startswith("#") and t[1] == mp:
            return t[3].split(",")
    return None


def _mountopt(mp, dev, bad, symptom, name):
    def setup(state):
        _extra_fs(state, mp, dev, [bad], f"defaults,{bad}")

    return F(name=name, setup=setup,
             tasks=[(f"{mp} is mounted without {bad}", lambda s: yes(mp in lw_fs.fs_table(s) and bad not in _mount_opts(s, mp), f"{mp} is mounted with {','.join(_mount_opts(s, mp))}")),
                    (f"/etc/fstab mounts {mp} without {bad}", lambda s: yes(_fstab_opts(s, mp) is not None and bad not in _fstab_opts(s, mp), f"the fstab entry of {mp} still says {bad}"))],
             fix=[f"sed -i '/{mp.rsplit('/', 1)[1]}/s/,{bad}//' /etc/fstab", f"umount {mp}", f"mount {mp}"], symptom=symptom, objective=f"Remount {mp} without {bad}, permanently",
             look=f"`findmnt {mp}`, `grep {mp} /etc/fstab`.", concept="Mount options come from fstab; change them there and remount.", shape="edit fstab; umount; mount",
             keep=f"the {mp} entry stays in fstab", guard=lambda s: yes(_fstab_opts(s, mp) is not None, f"the fstab entry for {mp} was deleted"), damage=[f"sed -i '/{mp.rsplit('/', 1)[1]}/d' /etc/fstab"], tags=["mount", "fstab"])


@fault("noexec")
def d_noexec(n):
    mp = pick(["/opt/installers", "/var/build", "/srv/tools", "/tmp"], n)
    return _mountopt(mp, "/dev/sdf1", "noexec", f"Installers in {mp} fail with 'Permission denied' although they are executable: the volume is mounted noexec.", f"exec on {mp}")


@fault("readonly")
def d_ro(n):
    mp = pick(["/srv/uploads", "/var/spool/orders", "/data/app"], n)
    return _mountopt(mp, "/dev/sdg1", "ro", f"Writes to {mp} fail: the filesystem is mounted read-only.", f"writable {mp}")


@fault("fsrepair")
def d_repair(n):
    fstype = "xfs" if n % 2 == 0 else "ext4"
    mp, dev = pick(["/var/db", "/srv/mail", "/data/archive"], n), "/dev/sdh1"
    tool = "xfs_repair" if fstype == "xfs" else "e2fsck"

    def setup(state):
        lw_mount.add_blockdev(state, dev, fstype, 8 * GIB // 1024, uuid="0badf00d-1111-4222-8333-444455556666", label="db", files={"/table.dat": "rows\n"})
        L.mkdir(state, mp, "755")
        put(state, "/etc/fstab", read(state, "/etc/fstab") + f"{dev} {mp} {fstype} defaults,nofail 0 0\n", "644")
        px(state)["fsrepair"] = {"dev": dev, "mount": mp, "fstype": fstype, "clean": False}

    return F(name=f"repair {mp}", setup=setup,
             tasks=[(f"The {fstype} filesystem on {dev} has been repaired", lambda s: yes(px(s)["fsrepair"]["clean"], "the filesystem still needs repair")),
                    (f"{mp} is mounted again", lambda s: yes(lw_fs.fs_table(s).get(mp, {}).get("dev") == dev, f"{mp} is not mounted"))],
             fix=[f"{tool} {'' if fstype == 'xfs' else '-y '}{dev}".replace("  ", " "), f"mount {mp}"], symptom=f"{mp} will not mount: the {fstype} filesystem on {dev} reports 'structure needs cleaning'.",
             objective=f"Repair and mount {mp}", look=f"`mount {mp}`, `blkid {dev}`.", concept=f"Repair an unmounted {fstype} filesystem with {tool}; never reformat it.",
             shape=f"{tool} DEVICE; mount DIR", keep="the data is not lost to mkfs", guard=lambda s: yes(px(s)["fsrepair"]["clean"] is not None and exists(s, "/etc/fstab") and mp in read(s, "/etc/fstab"), "the fstab entry was removed"),
             damage=[f"sed -i '/{mp.rsplit('/', 1)[1]}/d' /etc/fstab"], tags=["filesystem"])


@fault("mkfs")
def d_mkfs(n):
    dev, mp = "/dev/sdi1", pick(["/var/lib/containers", "/srv/scratch", "/opt/data"], n)
    fstype = pick(["xfs", "ext4"], n)

    def setup(state):
        lw_mount.add_blockdev(state, dev, "", 10 * GIB // 1024, uuid="", label="", files={})
        L.mkdir(state, mp, "755")

    def fsok(s):
        d = lw_mount.devices(s).get(dev, {})
        return yes(d.get("fstype") == fstype, f"{dev} has no {fstype} filesystem")

    return F(name=f"new filesystem on {dev}", setup=setup,
             tasks=[(f"{dev} carries an {fstype} filesystem", fsok), (f"It is mounted on {mp}", lambda s: yes(lw_fs.fs_table(s).get(mp, {}).get("dev") == dev, f"{mp} is not mounted from {dev}")),
                    (f"/etc/fstab mounts it on {mp}", lambda s: yes(_fstab_opts(s, mp) is not None, "there is no fstab entry"))],
             fix=[f"mkfs.{fstype} {dev}", f"mount {dev} {mp}", f"echo '{dev} {mp} {fstype} defaults 0 0' >> /etc/fstab"], symptom=f"A new disk partition {dev} must hold {mp} as {fstype}, permanently.",
             objective=f"Format {dev} and mount it on {mp}", look="`lsblk -f`, `blkid`.", concept="A raw partition needs a filesystem, a mount and an fstab entry.",
             shape="mkfs.TYPE DEV; mount DEV DIR; append to fstab", tags=["filesystem", "fstab"])


@fault("rescan")
def d_rescan(n):
    host = f"host{n % 3}"
    scan = f"/sys/class/scsi_host/{host}/scan"

    def setup(state):
        L.mkdir(state, f"/sys/class/scsi_host/{host}", "755")
        put(state, scan, "", "200")
        px(state)["rescan"] = {"path": scan, "dev": "/dev/sdj", "found": False}

    return F(name="find the new disk", setup=setup,
             tasks=[("The new LUN /dev/sdj is visible to the system", lambda s: yes("/dev/sdj" in lw_mount.devices(s), "the disk has not been detected"))],
             fix=[f"echo '- - -' > {scan}"], symptom=f"A new 20 GiB LUN was presented on SCSI {host} but does not appear in lsblk.", objective="Rescan the SCSI bus",
             look="`lsblk`, `ls /sys/class/scsi_host`.", concept="Writing '- - -' to a host's scan file rescans all channels, targets and LUNs.", shape="echo '- - -' > /sys/class/scsi_host/hostN/scan", tags=["storage"])


_State = SimState
_prev_reveal = _State.reveal_hidden_disks


def _reveal(state, after_reboot=False):
    """A SCSI bus rescan also surfaces the LUN a lab presented."""
    found = _prev_reveal(state, after_reboot=after_reboot)
    job = lx(state).get("px", {}).get("rescan")
    if job and not job["found"]:
        job["found"] = True
        lw_mount.add_blockdev(state, job["dev"], "", 20 * GIB // 1024, uuid="", label="", files={})
        found.append(job["dev"])
    return found


_State.reveal_hidden_disks = _reveal


# =========================================================================== specific subsystems with their own commands
@fault("immutable")
def x_chattr(n):
    f = f"/etc/{pick(_APPS, n)}.conf"

    def setup(state):
        put(state, f, "max_clients=10\n", "644")
        px(state)["immutable"] = [f]

    return F(name=f"locked file {f}", setup=setup,
             tasks=[(f"{f} sets max_clients=200", lambda s: yes(conf_value(s, f, "max_clients") == "200", f"max_clients is {conf_value(s, f, 'max_clients')}")),
                    (f"{f} is immutable again", lambda s: yes(f in px(s)["immutable"] and conf_value(s, f, "max_clients") == "200", "the protection was not restored after the edit"))],
             fix=[f"chattr -i {f}", f"sed -i 's/^max_clients=.*/max_clients=200/' {f}", f"chattr +i {f}"], symptom=f"Root cannot edit {f} ('Operation not permitted'); max_clients must become 200 and the file stay protected.",
             objective=f"Change the protected file and lock it again", look=f"`lsattr {f}`.", concept="The immutable attribute blocks even root until it is removed.", shape="chattr -i; edit; chattr +i",
             keep=f"{f} stays in place", guard=lambda s: yes(exists(s, f), f"{f} was removed"), tags=["chattr"])


@fault("caps")
def x_caps(n):
    cmd, cap = pick([("/usr/bin/ping", "cap_net_raw"), ("/usr/local/bin/netprobe", "cap_net_raw"), ("/usr/local/bin/webd", "cap_net_bind_service"), ("/usr/local/bin/pcapd", "cap_net_admin")], n)

    def setup(state):
        put(state, cmd, "bin", "755")
        px(state)["caps"] = {}

    return F(name=f"capability for {cmd.rsplit('/', 1)[1]}", setup=setup,
             tasks=[(f"{cmd} has the file capability {cap}+ep", lambda s: yes(px(s)["caps"].get(cmd, "").replace("=", "+") == f"{cap}+ep", f"getcap shows {px(s)['caps'].get(cmd, 'nothing')}")),
                    (f"{cmd} is not SUID root", lambda s: yes(px(s)["caps"].get(cmd) and not mode(s, cmd) & 0o4000, "grant the capability rather than SUID"))],
             fix=[f"setcap {cap}+ep {cmd}"], symptom=f"Unprivileged users get 'Operation not permitted' from {cmd}; it needs exactly {cap}.", objective=f"Give {cmd} only {cap}",
             look=f"`getcap {cmd}`, `ls -l {cmd}`.", concept="A file capability grants one privilege without making the program SUID root.", shape="setcap cap_name+ep FILE",
             keep=f"{cmd} is not made SUID", guard=lambda s: yes(not mode(s, cmd) & 0o4000, f"{cmd} was made SUID root"), damage=[f"chmod 4755 {cmd}"], tags=["capabilities"])


@fault("modules")
def x_module(n):
    mod_ = pick(["br_netfilter", "nf_conntrack", "8021q", "bonding", "vxlan", "nbd", "dm_multipath", "tun"], n)
    f = f"/etc/modules-load.d/{mod_}.conf"

    def setup(state):
        L.mkdir(state, "/etc/modules-load.d", "755")
        px(state)["modules"] = {"loaded": [], "known": [mod_]}

    return F(name=f"kernel module {mod_}", setup=setup,
             tasks=[(f"The module {mod_} is loaded", lambda s: yes(mod_ in px(s)["modules"]["loaded"], f"{mod_} is not loaded")),
                    (f"{mod_} is loaded again at every boot", lambda s: yes(any(mod_ in read(s, p).split() for p in s.vfs if p.startswith("/etc/modules-load.d/") and p.endswith(".conf")), "no modules-load.d file names it"))],
             fix=[f"modprobe {mod_}", f"echo '{mod_}' > {f}"], symptom=f"The kernel module {mod_} is needed by the platform and is not loaded.", objective=f"Load {mod_} now and at boot",
             look=f"`lsmod | grep {mod_}`, `ls /etc/modules-load.d`.", concept="modprobe loads it now; modules-load.d makes it permanent.", shape="modprobe NAME; echo NAME > /etc/modules-load.d/NAME.conf", tags=["modules"])


@fault("raid")
def x_raid(n):
    bad, spare = "/dev/sdc", "/dev/sdd"

    def setup(state):
        px(state)["raid"] = {"want": 2, "members": ["/dev/sdb"], "failed": [bad], "spare": [spare]}
        for dev in ("/dev/sdb", bad, spare):
            state.add_block_device(dev, "10G", "disk")
        put(state, "/root/DISKS.txt", f"md0 is RAID1. {bad} failed with I/O errors; the replacement disk is {spare}.\n", "644")
        put(state, "/proc/mdstat", "Personalities : [raid1]\nmd0 : active raid1 sdb[0]\n      10476544 blocks super 1.2 [2/1] [U_]\n", "444")

    return F(name="degraded RAID1", setup=setup,
             tasks=[("md0 has two active members again", lambda s: yes(len(px(s)["raid"]["members"]) == 2, "md0 is still degraded")),
                    (f"The replacement {spare} is the new member", lambda s: yes(spare in px(s)["raid"]["members"], f"{spare} is not part of md0"))],
             fix=[f"mdadm --manage /dev/md0 --add {spare}"], symptom="The software mirror md0 is degraded after a disk failure (see /root/DISKS.txt).", objective="Rebuild the mirror with the replacement disk",
             look="`cat /proc/mdstat`, `mdadm --detail /dev/md0`.", concept="Add the healthy replacement to the array; the failed disk must not be re-added.", shape="mdadm --manage /dev/mdX --add /dev/sdY", tags=["raid"])


@fault("mpath")
def x_mpath(n):
    def setup(state):
        px(state)["mpath"] = {}
        for dev in ("/dev/sdb", "/dev/sdc"):  # the two paths to the one LUN
            if dev not in state.block_devices:
                state.add_block_device(dev, "100G", "disk")
        put(state, "/usr/sbin/multipathd", "bin", "755")
        L.add_unit(state, "multipathd", "[Unit]\nDescription=Device-Mapper Multipath\n\n[Service]\nType=simple\nExecStart=/usr/sbin/multipathd -d\n\n[Install]\nWantedBy=multi-user.target\n")

    return F(name="multipath for the SAN LUN", setup=setup,
             tasks=[("/etc/multipath.conf exists", lambda s: yes(read(s, "/etc/multipath.conf"), "multipath is not configured")),
                    ("multipathd is running and enabled", lambda s: yes(is_active(s, "multipathd") and is_enabled(s, "multipathd") and read(s, "/etc/multipath.conf"), "multipathd is not active and enabled with a configuration"))],
             fix=["mpathconf --enable", "systemctl enable --now multipathd"], symptom="A SAN LUN shows up twice (sdb and sdc): multipathing is not configured.",
             objective="Enable device-mapper multipath", look="`multipath -ll`, `lsblk`.", concept="mpathconf writes the configuration; multipathd assembles the paths.", shape="mpathconf --enable; systemctl enable --now multipathd", tags=["multipath"])


@fault("quota", "fstab")
def x_quota(n):
    who, mp = pick(_PEOPLE, n), "/home"
    soft, hard = pick([(500000, 600000), (1000000, 1200000), (2000000, 2500000)], n)

    def setup(state):
        _user(state, who)
        put(state, "/etc/fstab", read(state, "/etc/fstab") + "/dev/mapper/rhel-home /home xfs defaults 0 0\n", "644")
        px(state)["quota"] = {"mount": mp, "on": False, "limits": {}}

    return F(name=f"quota for {who}", setup=setup,
             tasks=[("/home is mounted with usrquota according to fstab", lambda s: yes("usrquota" in (_fstab_opts(s, mp) or []) or "uquota" in (_fstab_opts(s, mp) or []), "fstab does not request user quotas")),
                    ("Quota accounting is on", lambda s: yes(px(s)["quota"]["on"], "quotas are off")),
                    (f"{who} is limited to {soft}/{hard} blocks", lambda s: yes(px(s)["quota"]["limits"].get(who) == [soft, hard], f"{who} has no such limit"))],
             fix=["sed -i '/rhel-home/s/defaults/defaults,usrquota/' /etc/fstab", "quotacheck -cum /home", "quotaon /home", f"setquota -u {who} {soft} {hard} 0 0 /home"],
             symptom=f"One user can fill /home: enforce user quotas, {who} limited to {soft} soft / {hard} hard blocks.", objective=f"Enforce quotas and set the limits of {who}",
             look="`grep home /etc/fstab`, `repquota /home`.", concept="Enable usrquota in fstab, turn quotas on, then set per-user limits.", shape="fstab usrquota; quotacheck; quotaon; setquota -u USER soft hard 0 0 /home", tags=["quota"])


@fault("atd")
def x_at(n):
    job = f"/usr/local/bin/{pick(_APPS, n)}-migrate.sh"
    when = pick(["23:00", "02:30", "04:00", "22:15"], n)

    def setup(state):
        appbin(state, job, "echo migrate")
        px(state)["atjobs"] = {"jobs": [], "n": 0}
        put(state, "/usr/sbin/atd", "bin", "755")
        L.add_unit(state, "atd", "[Unit]\nDescription=Deferred execution scheduler\n\n[Service]\nType=simple\nExecStart=/usr/sbin/atd -f\n\n[Install]\nWantedBy=multi-user.target\n")

    return F(name=f"one-off job at {when}", setup=setup,
             tasks=[("atd is running and enabled", lambda s: yes(is_active(s, "atd") and is_enabled(s, "atd"), "atd is not active and enabled")),
                    (f"{job} is queued once for {when}", lambda s: yes([(j["file"], j["when"]) for j in px(s)["atjobs"]["jobs"]] == [(job, when)], f"the queue does not hold exactly that job: {len(px(s)['atjobs']['jobs'])} entries"))],
             fix=["systemctl enable --now atd", f"at -f {job} {when}"], symptom=f"{job} must run once tonight at {when}, but at jobs cannot be queued.", objective=f"Queue {job} with at",
             look="`atq`, `systemctl status atd`.", concept="at queues a one-off job; atd executes the queue.", shape="systemctl enable --now atd; at -f SCRIPT TIME", tags=["at"])


@fault("ld")
def x_ld(n):
    app = pick(_APPS, n)
    lib, d = f"lib{app}.so.1", f"/opt/{app}/lib"

    def setup(state):
        L.mkdir(state, "/etc/ld.so.conf.d", "755")
        L.mkdir(state, d, "755")
        put(state, f"{d}/{lib}", "ELF", "755")
        px(state)["ld"] = {"cache": {"libc.so.6": "/usr/lib64"}}

    return F(name=f"shared library {lib}", setup=setup,
             tasks=[(f"A file in /etc/ld.so.conf.d lists {d}", lambda s: yes(any(d in read(s, p).split() for p in s.vfs if p.startswith("/etc/ld.so.conf.d/") and p.endswith(".conf")), "the directory is not configured")),
                    (f"{lib} is in the linker cache", lambda s: yes(px(s)["ld"]["cache"].get(lib) == d, f"ldconfig -p does not list {lib}"))],
             fix=[f"echo '{d}' > /etc/ld.so.conf.d/{app}.conf", "ldconfig"], symptom=f"{app} fails with 'error while loading shared libraries: {lib}'; the library is in {d}.",
             objective=f"Register {d} with the dynamic linker", look=f"`ldconfig -p | grep {app}`, `ls {d}`.", concept="The linker searches configured directories and a cache rebuilt by ldconfig.",
             shape="echo DIR > /etc/ld.so.conf.d/x.conf; ldconfig", keep="the library file is not moved", guard=lambda s: yes(exists(s, f"{d}/{lib}"), "the library was moved"), damage=[f"rm -f {d}/{lib}"], tags=["libraries"])


@fault("crypto")
def x_crypto(n):
    want = pick(["DEFAULT", "FUTURE", "FIPS"], n)

    def setup(state):
        px(state)["crypto"] = {"policy": "LEGACY"}
        put(state, "/etc/crypto-policies/config", "LEGACY\n", "644")

    return F(name=f"crypto policy {want}", setup=setup, tasks=[(f"The system-wide crypto policy is {want}", lambda s: yes(px(s)["crypto"]["policy"] == want, f"the policy is {px(s)['crypto']['policy']}"))],
             fix=[f"update-crypto-policies --set {want}"], symptom=f"The host still allows legacy ciphers; policy requires {want}.", objective=f"Set the crypto policy to {want}",
             look="`update-crypto-policies --show`.", concept="One command changes the algorithms of all system libraries.", shape="update-crypto-policies --set NAME", tags=["crypto"])


@fault("fapolicy")
def x_fapolicy(n):
    f = f"/usr/local/bin/{pick(_APPS, n)}-collector"

    def setup(state):
        appbin(state, f, "echo collect")
        px(state)["fapolicy"] = {"trusted": [], "applied": []}

    return F(name=f"trust {f.rsplit('/', 1)[1]}", setup=setup,
             tasks=[(f"{f} is in the fapolicyd trust file", lambda s: yes(f in px(s)["fapolicy"]["trusted"], "it is not trusted")),
                    ("fapolicyd has reloaded the trust list", lambda s: yes(f in px(s)["fapolicy"]["applied"], "the daemon was not told to reload"))],
             fix=[f"fapolicyd-cli --file add {f}", "fapolicyd-cli --update"], symptom=f"{f} is denied execution by application allow-listing.", objective=f"Trust {f} without disabling fapolicyd",
             look="`fapolicyd-cli --list`.", concept="Add the binary to the trust file and update the daemon.", shape="fapolicyd-cli --file add PATH; fapolicyd-cli --update", tags=["fapolicyd"])


@fault("stale")
def x_stale(n):
    units = [pick(_APPS, n) + "-svc", pick(_APPS, n + 5) + "-svc"]

    def setup(state):
        for u in units:
            _app_unit(state, u)
        px(state)["stale"] = {"units": units, "restarted": []}

    return F(name="restart services using old libraries", setup=setup,
             tasks=[(f"{u}.service was restarted and is active", lambda s, u=u: yes(u in px(s)["stale"]["restarted"] and is_active(s, u), f"{u} still maps the old library")) for u in units],
             fix=[f"systemctl restart {units[0]} {units[1]}"] if False else [f"systemctl restart {units[0]}", f"systemctl restart {units[1]}"],
             symptom="A library was patched, and some services still run the old copy.", objective="Restart exactly the services that need it", look="`needs-restarting -s`.",
             concept="Processes keep the deleted library mapped until restarted.", shape="needs-restarting -s; systemctl restart UNIT", tags=["patching"])


@fault("samba")
def x_samba(n):
    share, who = pick(_TEAMS, n), pick(_PEOPLE, n + 1)
    f = "/etc/samba/smb.conf"
    _hook("smb", [f])

    def setup(state):
        _user(state, who)
        L.mkdir(state, f"/srv/samba/{share}", "775")
        _daemon(state, "smb", f, "[global]\n  workgroup = CORP\n", "644")
        px(state)["samba"] = {"users": []}

    def block(t):
        m = re.search(rf"^\[{share}\]\s*$(.*?)(?=^\[|\Z)", t, re.M | re.S)
        return dict((k.strip(), v.strip()) for k, _e, v in (ln.partition("=") for ln in m.group(1).splitlines() if "=" in ln)) if m else {}

    def shares(t):
        b = block(t)
        return b.get("path") == f"/srv/samba/{share}" and b.get("valid users") == who

    return F(name=f"SMB share {share}", setup=setup,
             tasks=[(f"smb.conf defines [{share}] for /srv/samba/{share} with valid users = {who}", lambda s: yes(shares(read(s, f)), "the share is not defined as required")),
                    (f"{who} has a Samba password entry", lambda s: yes(who in px(s)["samba"]["users"], f"{who} is not a Samba user")),
                    ("smb was restarted with the share", lambda s: yes(_running_with(s, "smb", f, shares), "smb has not loaded it"))],
             fix=[f"printf '[{share}]\\n  path = /srv/samba/{share}\\n  valid users = {who}\\n' >> {f}", f"smbpasswd -a {who}", "systemctl restart smb"],
             symptom=f"Windows users need the folder /srv/samba/{share} as share [{share}], accessible to {who} only.", objective=f"Publish the share [{share}]",
             look=f"`testparm -s`, `cat {f}`.", concept="A share needs a section, a Samba password for the user, and a restart.", shape="append [name] path/valid users; smbpasswd -a; systemctl restart smb", tags=["samba"])


@fault("nfsd")
def x_nfs(n):
    d, net_ = f"/srv/nfs/{pick(_TEAMS, n)}", f"10.{40 + n % 50}.0.0/24"

    def setup(state):
        L.mkdir(state, d, "755")
        put(state, "/etc/exports", "", "644")
        px(state)["nfsd"] = {"exports": ""}
        put(state, "/usr/sbin/rpc.nfsd", "bin", "755")
        L.add_unit(state, "nfs-server", "[Unit]\nDescription=NFS server and services\n\n[Service]\nType=simple\nExecStart=/usr/sbin/rpc.nfsd\n\n[Install]\nWantedBy=multi-user.target\n")

    def line(t):
        return any(x.split()[:1] == [d] and f"{net_}(rw" in x for x in t.splitlines())

    return F(name=f"NFS export {d}", setup=setup,
             tasks=[(f"/etc/exports exports {d} read-write to {net_}", lambda s: yes(line(read(s, "/etc/exports")), "the export line is missing")),
                    ("The export table is active", lambda s: yes(line(px(s)["nfsd"]["exports"]), "exportfs has not loaded it")),
                    ("nfs-server runs and starts at boot", lambda s: yes(is_active(s, "nfs-server") and is_enabled(s, "nfs-server") and line(read(s, "/etc/exports")), "nfs-server is not active and enabled with the export"))],
             fix=[f"echo '{d} {net_}(rw,sync)' >> /etc/exports", "systemctl enable --now nfs-server", "exportfs -ra"], symptom=f"Clients in {net_} need read-write NFS access to {d}.",
             objective=f"Export {d} to {net_}", look="`exportfs -v`, `cat /etc/exports`.", concept="The export line names directory, client network and options; no space before the parenthesis.",
             shape="edit /etc/exports; systemctl enable --now nfs-server; exportfs -ra", tags=["nfs"])


@fault("autofs")
def x_autofs(n):
    base, srv = pick(["/shares", "/remote", "/mnt/auto", "/data"], n), "nas1.corp.example"
    key = pick(["docs", "tools", "media"], n)
    f, mapf = "/etc/auto.master.d/direct.autofs", f"/etc/auto.{key}"
    _hook("automount", [f, mapf])

    def setup(state):
        L.mkdir(state, "/etc/auto.master.d", "755")
        put(state, mapf, "", "644")
        _daemon(state, "automount", f, "# autofs master entries\n", "644", active=False)
        lx(state)["watch"]["automount"].append(mapf)
        state.services["automount"].enabled = "disabled"
        state.services["automount"].active = "inactive"

    def master(t):
        return any(x.split()[:2] == [base, mapf] for x in t.splitlines())

    def mapping(t):
        return any(x.split()[:1] == [key] and f"{srv}:/export/{key}" in x for x in t.splitlines())

    return F(name=f"automount {base}/{key}", setup=setup,
             tasks=[(f"{f} delegates {base} to {mapf}", lambda s: yes(master(read(s, f)), "the master entry is missing")),
                    (f"{mapf} maps '{key}' to {srv}:/export/{key}", lambda s: yes(mapping(read(s, mapf)), "the map entry is missing")),
                    ("The automounter runs with both and starts at boot", lambda s: yes(is_enabled(s, "automount") and _running_with(s, "automount", f, master) and _running_with(s, "automount", mapf, mapping), "automount is not running with the maps"))],
             fix=[f"echo '{base} {mapf}' >> {f}", f"echo '{key} -rw {srv}:/export/{key}' > {mapf}", "systemctl enable --now automount"],
             symptom=f"{base}/{key} must be mounted on demand from {srv}:/export/{key} by the automounter (unit `automount`).", objective=f"Configure autofs for {base}/{key}",
             look="`cat /etc/auto.master.d/direct.autofs`.", concept="A master entry points a directory at a map; each map line is key, options, location.",
             shape="write the master and map lines; systemctl enable --now automount", tags=["autofs"])


@fault("named")
def x_named(n):
    zone = f"{pick(_TEAMS, n)}.corp.example"
    f = "/etc/named.conf"
    bad = pick(["maybe", "ja", "enabled", "yess"], n)

    def setup(state):
        _hook("named", [f])
        _daemon(state, "named", f, f"// zone {zone} is served from this host\nrecursion {bad};\n", "640", active=False)
        state.services["named"].enabled, state.services["named"].active = "disabled", "inactive"

    def good(t):
        return "recursion yes;" in t

    return F(name="DNS server down", setup=setup,
             tasks=[("named.conf has a valid recursion statement (yes)", lambda s: yes(good(read(s, f)), "the invalid value is still there")),
                    ("named runs with it", lambda s: yes(_running_with(s, "named", f, good), "named is not running")),
                    ("named starts at boot", lambda s: yes(is_enabled(s, "named") and good(read(s, f)), "named is not enabled with a valid file"))],
             fix=[f"sed -i 's/^recursion .*/recursion yes;/' {f}", "systemctl enable --now named"], symptom=f"DNS for {zone} is down: named is stopped and named.conf has an invalid recursion value.",
             objective="Repair named.conf and bring named up", look="`systemctl status named`, `cat /etc/named.conf`.", concept="named refuses to load a configuration with an invalid value.",
             shape="edit the statement; systemctl enable --now named", tags=["dns"])


@fault("grubpw")
def x_grubpw(n):
    who = pick(_TEAMS, n)

    def setup(state):
        px(state)["grubpw"] = {}
        L.mkdir(state, "/boot/grub2", "755")
        put(state, "/root/GRUB-POLICY.txt", f"Set a boot loader password on this {who} server so kernel entries cannot be edited at the console.\n", "644")

    return F(name="boot loader password", setup=setup,
             tasks=[("A hashed GRUB password is stored in /boot/grub2/user.cfg", lambda s: yes("GRUB2_PASSWORD=grub.pbkdf2" in read(s, "/boot/grub2/user.cfg"), "no password hash is configured")),
                    ("user.cfg is readable by root only", lambda s: yes(exists(s, "/boot/grub2/user.cfg") and mode(s, "/boot/grub2/user.cfg") & 0o077 == 0, "the hash is missing or world readable"))],
             fix=["printf 'S3curePass\\nS3curePass\\n' | grub2-setpassword"], symptom="Anyone at the console can edit boot entries; the policy requires a GRUB password.",
             objective="Protect the boot menu with a password", look="`cat /root/GRUB-POLICY.txt`.", concept="grub2-setpassword stores a PBKDF2 hash, never clear text.",
             shape="printf 'pw\\npw\\n' | grub2-setpassword", tags=["grub"])


@fault("initramfs")
def x_initramfs(n):
    drv = pick(["megaraid_sas", "mpt3sas", "nvme", "virtio_blk", "vmw_pvscsi", "hpsa"], n)
    conf = "/etc/dracut.conf.d/10-storage.conf"
    img = f"/boot/initramfs-{lw_rhel2.KERNELS[0]}.img"

    def setup(state):
        L.mkdir(state, "/etc/dracut.conf.d", "755")
        L.mkdir(state, "/boot", "755")
        put(state, img, "initramfs", "600")
        px(state)["initramfs"] = {"needed": [drv], "drivers": [], "built": False, "image": img}

    return F(name=f"initramfs driver {drv}", setup=setup,
             tasks=[(f"dracut is configured to include {drv}", lambda s: yes(any(drv in read(s, p) and "add_drivers" in read(s, p) for p in s.vfs if p.startswith("/etc/dracut.conf.d/")), "no add_drivers line names it")),
                    ("The initramfs was rebuilt with the driver", lambda s: yes(drv in px(s)["initramfs"]["drivers"], "the image does not contain it"))],
             fix=[f"echo 'add_drivers+=\" {drv} \"' > {conf}", "dracut -f"], symptom=f"A storage controller swap needs the driver {drv} in the initramfs or the next boot cannot find the root disk.",
             objective=f"Rebuild the initramfs with {drv}", look="`ls /etc/dracut.conf.d`, `ls -l /boot`.", concept="Drivers needed to reach the root disk must be inside the initramfs.",
             shape="write add_drivers+=\" name \" to a dracut.conf.d file; dracut -f", tags=["dracut"])


@fault("mbr")
def x_mbr(n):
    disk = pick(["/dev/sda", "/dev/vda", "/dev/nvme0n1"], n)

    def setup(state):
        px(state)["mbr"] = {"disk": disk, "mbr_ok": False, "cfg_ok": False}
        if disk not in state.block_devices:
            state.add_block_device(disk, "50G", "disk")
        L.mkdir(state, "/boot/grub2", "755")
        put(state, "/root/RECOVERY.txt", f"Booted from rescue media and chrooted. The boot loader on {disk} was overwritten; grub.cfg is missing.\n", "644")

    return F(name="boot loader repair", setup=setup,
             tasks=[(f"GRUB is reinstalled on the disk {disk}", lambda s: yes(px(s)["mbr"]["mbr_ok"], "the boot sector is still damaged")),
                    ("/boot/grub2/grub.cfg is regenerated", lambda s: yes(px(s)["mbr"]["cfg_ok"] and "menuentry" in read(s, "/boot/grub2/grub.cfg"), "grub.cfg is missing"))],
             fix=[f"grub2-install {disk}", "grub2-mkconfig -o /boot/grub2/grub.cfg"], symptom="The server does not boot past the BIOS screen (see /root/RECOVERY.txt).",
             objective="Reinstall the boot loader", look="`cat /root/RECOVERY.txt`, `lsblk`.", concept="The boot code belongs on the whole disk, and the menu file must exist.",
             shape="grub2-install DISK; grub2-mkconfig -o /boot/grub2/grub.cfg", tags=["grub", "mbr"])


@fault("links")
def x_links(n):
    app = pick(_APPS, n)
    base = f"/opt/{app}"
    ver = f"{2 + n % 3}.{n % 10}"

    def setup(state):
        px(state)["links"] = {f"{base}/current": f"{base}/releases/{ver}-rc", f"{base}/app.conf": f"{base}/current/app.conf"}
        L.mkdir(state, f"{base}/releases/{ver}", "755")
        put(state, f"{base}/releases/{ver}/app.conf", "ready=1\n", "644")
        for p in (f"{base}/current", f"{base}/app.conf"):
            put(state, p, "", "777")

    def res(s, p):
        links = px(s)["links"]
        for _ in range(6):
            head = next((k for k in sorted(links, key=len, reverse=True) if p == k or p.startswith(k + "/")), None)
            if head is None:
                return p
            p = links[head] + p[len(head):]
        return ""

    return F(name=f"broken link chain of {app}", setup=setup,
             tasks=[(f"{base}/current points at the installed release {ver}", lambda s: yes(res(s, f"{base}/current") == f"{base}/releases/{ver}", f"it leads to {res(s, base + '/current')}")),
                    (f"{base}/app.conf resolves through the chain to a real file", lambda s: yes(f"{base}/app.conf" in px(s)["links"] and res(s, f"{base}/app.conf") == f"{base}/releases/{ver}/app.conf", "the chain is broken or was replaced by a copy"))],
             fix=[f"ln -sfn {base}/releases/{ver} {base}/current"], symptom=f"{app} cannot read {base}/app.conf: the symbolic link chain ends nowhere.", objective="Repair the link chain",
             look=f"`ls -l {base}/app.conf {base}/current`, `ls {base}/releases`.", concept="Each link in the chain must point at something that exists; fix the broken one only.",
             shape="ln -sfn TARGET LINK", keep="the release files are untouched", guard=lambda s: yes(read(s, f"{base}/releases/{ver}/app.conf") == "ready=1\n", "the release was changed"),
             damage=[f"rm -f {base}/releases/{ver}/app.conf"], tags=["symlinks"])


@fault("rpmdb", "repo1", "repo2", "repo3", "pkgadd", "pkgrm", "dnfconf", "dnfproxy", "mod_node", "mod_pg", "mod_nginx", "mod_py")
def x_rpmdb(n):
    pkg = pick(["tmux", "lsof", "strace", "tree"], n)

    def setup(state):
        px(state)["rpmdb"] = {"ok": False}
        L.mkdir(state, "/var/lib/rpm", "755")
        for i in (1, 2, 3):
            put(state, f"/var/lib/rpm/__db.00{i}", "lock", "644")
        put(state, "/var/lib/rpm/Packages", "database", "644")
        state.installed_packages.pop(pkg, None)

    return F(name="package database recovery", setup=setup,
             tasks=[("The RPM database has been rebuilt", lambda s: yes(px(s)["rpmdb"]["ok"], "rpm still reports DB_RUNRECOVERY")),
                    (f"dnf works again: {pkg} is installed", lambda s: yes(s.is_package_installed(pkg) and px(s)["rpmdb"]["ok"], f"{pkg} is not installed"))],
             fix=["rm -f /var/lib/rpm/__db.001 /var/lib/rpm/__db.002 /var/lib/rpm/__db.003", "rpm --rebuilddb", f"dnf install -y {pkg}"],
             symptom=f"Every rpm and dnf command fails with DB_RUNRECOVERY, and {pkg} has to be installed.", objective="Recover the RPM database and install the package",
             look="`rpm -qa`, `ls /var/lib/rpm`.", concept="Stale __db files hold broken locks; remove them and rebuild, never delete Packages.", shape="rm __db.*; rpm --rebuilddb",
             keep="/var/lib/rpm/Packages is kept", guard=lambda s: yes(exists(s, "/var/lib/rpm/Packages"), "the package database itself was deleted"), damage=["rm -f /var/lib/rpm/Packages"], tags=["rpm"])


@fault("dnfint", "repo1", "repo2", "repo3", "pkgadd", "pkgrm", "dnfconf", "dnfproxy", "rpmdb", "mod_node", "mod_pg", "mod_nginx", "mod_py")
def x_dnfint(n):
    pkg = pick(["nginx", "postgresql", "openssh-server", "redis"], n)
    tool = pick(["tmux", "lsof", "strace", "tree"], n)
    lock = "/var/cache/dnf/metadata_lock.pid"

    def setup(state):
        px(state)["dnfint"] = {"dupes": [pkg], "lock": lock}
        L.mkdir(state, "/var/cache/dnf", "755")
        put(state, lock, "41822\n", "644")
        state.installed_packages.pop(tool, None)

    return F(name="interrupted package transaction", setup=setup,
             tasks=[(f"The duplicate {pkg} packages left by the killed update are removed", lambda s: yes(not px(s)["dnfint"]["dupes"], "the duplicate packages are still recorded")),
                    (f"{tool} is installed", lambda s: yes(s.is_package_installed(tool) and not px(s)["dnfint"]["dupes"], f"{tool} is not installed on a clean package database"))],
             fix=[f"rm -f {lock}", "dnf remove -y --duplicates", f"dnf install -y {tool}"],
             symptom=f"An update was killed half way: dnf waits for a process that no longer exists, {pkg} is now installed twice, and {tool} is needed.",
             objective=f"Recover dnf after the interrupted update and install {tool}", look=f"`dnf install {tool}`, `cat {lock}`, `ps -p PID`.",
             concept="A lock left by a dead process can be removed; an interrupted update leaves duplicate packages that must be cleaned up.",
             shape=f"rm {lock}; dnf remove --duplicates; dnf install", keep="the RPM database is kept", guard=lambda s: yes("/var/cache/dnf" in s.vfs, "the dnf cache directory was deleted"), tags=["dnf", "rpm"])


@fault("sos")
def x_sos(n):
    case = f"0{3000000 + n * 137}"

    def setup(state):
        px(state)["sos"] = {"reports": []}
        put(state, "/root/SUPPORT-CASE.txt", f"Red Hat case {case}: attach an sosreport generated with that case id.\n", "644")

    return F(name="support report", setup=setup,
             tasks=[(f"An sosreport for case {case} exists in /var/tmp", lambda s: yes(any(r["case"] == case and exists(s, r["path"]) for r in px(s)["sos"]["reports"]), "no report with that case id"))],
             fix=[f"sos report --batch --case-id {case}"], symptom="Support asked for an sosreport (details in /root/SUPPORT-CASE.txt).", objective="Generate the sosreport with the case id",
             look="`cat /root/SUPPORT-CASE.txt`.", concept="sos report collects configuration and logs; --batch skips the questions.", shape="sos report --batch --case-id N", tags=["sos"])


# =========================================================================== processes, logins, LVM specials
@fault("zombie")
def pr_zombie(n):
    app = pick(_APPS, n) + "-pool"

    def setup(state):
        _app_unit(state, app)
        ppid = lw_sys.sd(state)["pids"][app][0]
        for i in range(3):
            pid = 3000 + n % 300 * 3 + i
            state.processes.append(SimProcess(pid, "nobody", 0.0, 0.0, "[worker] <defunct>"))
            lx(state).setdefault("proc", {})[str(pid)] = {"ppid": ppid, "stat": "Z"}
        L.remember(state, f"zombie:{app}", ppid)

    def gone(s):
        ppid = L.recall(s, f"zombie:{app}")
        live = {p.pid for p in s.processes}
        left = [p for p in s.processes if "defunct" in p.command and ppid in live]
        return yes(ppid not in live or not left, "the defunct children are still there; their parent has not reaped them")

    return F(name=f"zombie workers of {app}", setup=setup, tasks=[("The defunct workers are reaped (their parent was restarted)", gone),
             (f"{app}.service is active again", lambda s: yes(is_active(s, app) and gone(s)[0], f"{app} is not running cleanly"))],
             fix=[f"systemctl restart {app}"], symptom=f"Zombie processes pile up under the service {app}.", objective="Clear the zombies by dealing with their parent",
             look="`ps -eo pid,ppid,stat,cmd`.", concept="A zombie cannot be killed; its parent must wait for it or exit.", shape="ps -ef; systemctl restart PARENT-SERVICE", tags=["processes"])


@fault("nice")
def pr_nice(n):
    name = pick(["reindex", "transcode", "compress-logs", "report-build", "vacuum-job"], n)
    nice = pick([10, 15, 19], n)

    def setup(state):
        state.processes.append(SimProcess(2600 + n % 200, "batch", 91.0, 3.0, f"/usr/local/bin/{name}"))

    def t(s):
        p = next((p for p in s.processes if p.command.endswith(name)), None)
        return yes(p and lx(s).get("proc", {}).get(str(p.pid), {}).get("nice") == nice, f"{name} must keep running at nice {nice}")

    return F(name=f"lower priority of {name}", setup=setup, tasks=[(f"{name} is still running, at nice value {nice}", t)],
             fix=[f"renice -n {nice} -p {2600 + n % 200}"], symptom=f"The batch job {name} starves the other services; it must finish, at nice {nice}.", objective=f"Renice {name} to {nice}",
             look="`ps -eo pid,ni,pcpu,cmd --sort=-pcpu`.", concept="A higher nice value means lower priority; the job keeps running.", shape="renice -n N -p PID", tags=["processes"])


@fault("faillock")
def h_faillock(n):
    who = pick(_PEOPLE, n + 4) + "-db"
    deny = pick(["5", "6", "10"], n)
    f = "/etc/security/faillock.conf"

    def setup(state):
        _user(state, who)
        lw_misc.acct(state, who)["fail"] = 7
        put(state, f, "deny = 1\nunlock_time = 0\n", "644")

    return F(name=f"locked account {who}", setup=setup,
             tasks=[(f"The failed-login counter of {who} is cleared", lambda s: yes(not lw_misc.acct(s, who)["fail"], f"{who} is still locked out")),
                    (f"faillock allows {deny} attempts before locking", lambda s: yes(conf_value(s, f, "deny") == deny, f"deny = {conf_value(s, f, 'deny')}"))],
             fix=[f"faillock --user {who} --reset", f"sed -i 's/^deny.*/deny = {deny}/' {f}"], symptom=f"{who} is locked after one typo; unlock the account and allow {deny} attempts.",
             objective=f"Unlock {who} and relax the lockout threshold", look=f"`faillock --user {who}`, `cat {f}`.", concept="pam_faillock counts failures; deny sets the threshold.",
             shape="faillock --user NAME --reset; edit faillock.conf", keep="locking stays enabled", guard=lambda s: yes(conf_value(s, f, "deny") not in (None, "0"), "account locking was disabled"),
             damage=[f"sed -i 's/^deny.*/deny = 0/' {f}"], tags=["pam"])


@fault("pamaccess")
def h_access(n):
    who = pick(_PEOPLE, n + 6) + "-op"
    f = "/etc/security/access.conf"

    def setup(state):
        _user(state, who)
        put(state, f, "+ : root : ALL\n- : ALL : ALL\n", "644")

    def t(s):
        for ln in read(s, f).splitlines():
            p = [x.strip() for x in ln.split("#")[0].split(":")]
            if len(p) == 3 and (who in p[1].split() or p[1] == "ALL"):
                return yes(p[0] == "+", f"access.conf denies {who}")
        return True, ""

    return F(name=f"console access for {who}", setup=setup,
             tasks=[(f"access.conf permits {who} before the deny-all line", t),
                    ("Other accounts are still denied by default", lambda s: yes(any(ln.replace(' ', '') == "-:ALL:ALL" for ln in read(s, f).splitlines()) and t(s)[0], "the deny-all line must remain"))],
             fix=[f"sed -i 's/^- : ALL : ALL/+ : {who} : ALL\\n- : ALL : ALL/' {f}"], symptom=f"{who} is refused at login by PAM access rules.", objective=f"Allow {who} only",
             look=f"`cat {f}`.", concept="pam_access uses the first matching line.", shape="add `+ : user : ALL` above the deny line", keep="root keeps access",
             guard=lambda s: yes("+ : root : ALL" in read(s, f), "the root rule was removed"), damage=[f"sed -i '/root/d' {f}"], tags=["pam"])


@fault("hostsdeny")
def h_hostsdeny(n):
    net_ = f"10.20.{n % 200}."

    def setup(state):
        put(state, "/etc/hosts.deny", "sshd: ALL\n", "644")
        put(state, "/etc/hosts.allow", "# allowed clients\n", "644")

    return F(name=f"TCP wrappers for {net_}0/24", setup=setup,
             tasks=[(f"hosts.allow admits sshd clients from {net_}", lambda s: yes(any(x.replace(" ", "") == f"sshd:{net_}" for x in read(s, "/etc/hosts.allow").splitlines()), "no matching allow line")),
                    ("The blanket sshd deny stays for everyone else", lambda s: yes("sshd: ALL" in read(s, "/etc/hosts.deny") and net_ in read(s, "/etc/hosts.allow"), "hosts.deny was removed instead"))],
             fix=[f"echo 'sshd: {net_}' >> /etc/hosts.allow"], symptom=f"SSH from the admin network {net_}0/24 is rejected by TCP wrappers.", objective="Allow the admin network without opening SSH to all",
             look="`cat /etc/hosts.allow /etc/hosts.deny`.", concept="hosts.allow is read first; a trailing dot matches a network prefix.", shape="echo 'sshd: PREFIX.' >> /etc/hosts.allow", tags=["tcpwrappers"])


@fault("vgname", "lvm")
def d_vgcreate(n):
    vg, lv, size = pick(["vgapp", "vgdata", "vglogs"], n), pick(["lvweb", "lvdb", "lvspool"], n), pick([5, 8, 10], n)

    def setup(state):
        _lvm_world(state, {})

    def l(s):
        return lw_pkg.lvm(s)

    return F(name=f"volume group {vg}", setup=setup,
             tasks=[(f"Volume group {vg} exists on /dev/sdc", lambda s: yes(l(s)["pvs"].get("/dev/sdc", {}).get("vg") == vg, f"{vg} does not contain /dev/sdc")),
                    (f"It holds a {size} GiB logical volume {lv}", lambda s: yes(abs(l(s)["lvs"].get(f"{vg}/{lv}", {}).get("size", 0) - size * GIB) < GIB // 2, f"{vg}/{lv} is missing"))],
             fix=["pvcreate /dev/sdc", f"vgcreate {vg} /dev/sdc", f"lvcreate -L {size}G -n {lv} {vg}"], symptom=f"A script failed to create the volume group; create {vg} (no hyphen) on /dev/sdc with a {size} GiB volume {lv}.",
             objective=f"Create {vg}/{lv}", look="`vgs`, `lsblk`.", concept="Initialise the disk as a PV, build the group, then the volume.", shape="pvcreate DEV; vgcreate VG DEV; lvcreate -L nG -n LV VG", tags=["lvm"])


# =========================================================================== web server, mirrors, hardening, sudo
@fault("web")
def w_site(n):
    app = pick(_APPS, n)
    root, f = f"/var/www/{app}", "/etc/nginx/nginx.conf"
    _hook("nginx", [f])

    def setup(state):
        put(state, f"/var/www/staging/{app}.html", f"<h1>{app}</h1>\n", "644")
        _daemon(state, "nginx", f, "server {\n    listen 80;\n    root /usr/share/nginx/html;\n}\n", "644", active=False)

    def served(t):
        return f"root {root};" in t

    return F(name=f"deploy the {app} site", setup=setup,
             tasks=[(f"{root}/index.html holds the page from /var/www/staging/{app}.html", lambda s: yes(read(s, root + "/index.html") == f"<h1>{app}</h1>\n", "the page is not deployed")),
                    (f"nginx serves {root}", lambda s: yes(served(read(s, f)) and _running_with(s, "nginx", f, served), "nginx is not running with that document root")),
                    ("http is allowed permanently", lambda s: yes("http" in lw_net.fw(s)["perm"]["public"]["services"] and "http" in lw_net.fw(s)["run"]["public"]["services"], "the firewall does not allow http"))],
             fix=[f"mkdir -p {root}", f"cp /var/www/staging/{app}.html {root}/index.html", f"sed -i 's|root .*;|root {root};|' {f}", "systemctl enable --now nginx", "systemctl restart nginx",
                  "firewall-cmd --permanent --add-service=http", "firewall-cmd --reload"],
             symptom=f"The {app} site must go live from {root} on port 80.", objective=f"Deploy and publish the {app} site", look=f"`cat {f}`, `ls /var/www/staging`.",
             concept="Content, document root, a running service and an open firewall are all needed.", shape="cp; edit root; systemctl enable --now nginx; firewall-cmd", tags=["nginx"])


@fault("mirror")
def w_rsync(n):
    src = f"/srv/{pick(_APPS, n)}-data"
    dst = f"/backup/{pick(_APPS, n)}-mirror"

    def setup(state):
        px(state)["rsyncdel"] = True
        L.mkdir(state, src, "755")
        for i in (1, 2, 3):
            put(state, f"{src}/file{i}.dat", f"record {i} {n}\n", "640")
        L.mkdir(state, dst, "755")
        put(state, f"{dst}/obsolete.tmp", "old\n", "644")

    def t(s):
        return yes(all(read(s, f"{dst}/file{i}.dat") == f"record {i} {n}\n" for i in (1, 2, 3)), "the mirror does not hold the current files")

    return F(name=f"mirror {src}", setup=setup, tasks=[(f"{dst} holds every file of {src}", t), (f"Files that no longer exist in {src} are gone from {dst}", lambda s: yes(not exists(s, f"{dst}/obsolete.tmp") and t(s)[0], "stale files remain"))],
             fix=[f"rsync -a --delete {src}/ {dst}/"], symptom=f"The backup copy {dst} is out of date; it must mirror {src} exactly.", objective=f"Synchronise {dst} with rsync",
             look=f"`ls {src} {dst}`.", concept="A trailing slash copies the contents; --delete removes extras in the destination only.", shape="rsync -a --delete SRC/ DST/",
             keep=f"{src} is not changed", guard=lambda s: yes(all(exists(s, f"{src}/file{i}.dat") for i in (1, 2, 3)), "the source lost files"), damage=[f"rm -f {src}/file1.dat"], tags=["rsync"])


@fault("sftp", "sshd")
def h_sftp(n):
    who = pick(["partner", "vendor", "courier", "auditor"], n) + "sftp"
    jail = f"/srv/sftp/{who}"

    def setup(state):
        _user(state, who)
        _sshd(state, "")

    def block(s):
        m = re.search(rf"^Match User {who}\s*$(.*?)(?=^Match |\Z)", read(s, "/etc/ssh/sshd_config"), re.M | re.S)
        return dict(ln.split(None, 1) for ln in m.group(1).splitlines() if len(ln.split()) > 1) if m else {}

    return F(name=f"SFTP-only account {who}", setup=setup,
             tasks=[(f"{jail} is owned by root and not writable by others", lambda s: yes(exists(s, jail) and owner(s, jail)[0] == "root" and not mode(s, jail) & 0o022, "ChrootDirectory must be root-owned and 755")),
                    (f"A Match block forces internal-sftp and chroots {who}", lambda s: yes(block(s).get("ChrootDirectory", "").strip() == jail and block(s).get("ForceCommand", "").strip() == "internal-sftp", "the Match block is incomplete")),
                    (f"{who} has no shell", lambda s: yes(s.users[who].shell in ("/sbin/nologin", "/usr/sbin/nologin"), f"{who} still has a shell"))],
             fix=[f"mkdir -p {jail}", f"printf 'Match User {who}\\n  ChrootDirectory {jail}\\n  ForceCommand internal-sftp\\n' >> /etc/ssh/sshd_config", f"usermod -s /sbin/nologin {who}", "systemctl restart sshd"],
             symptom=f"{who} must be able to transfer files only, jailed in {jail}, with no shell.", objective=f"Confine {who} to SFTP", look="`man`-free: read /etc/ssh/sshd_config.",
             concept="A Match User block with ChrootDirectory and ForceCommand internal-sftp; the jail is root-owned.", shape="mkdir jail; append Match block; usermod -s /sbin/nologin; restart sshd", tags=["sftp", "ssh"])


@fault("sshcopy")
def h_copyid(n):
    who = pick(["deploy", "mirror", "runner", "syncer"], n) + str(n % 30)
    key = f"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI{n:06d} build@ci"

    def setup(state):
        _user(state, who)
        put(state, "/root/ci-key.pub", key + "\n", "644")

    h = f"/home/{who}"
    return F(name=f"install the CI key for {who}", setup=setup,
             tasks=[(f"The key in /root/ci-key.pub is in {h}/.ssh/authorized_keys", lambda s: yes(key in read(s, h + "/.ssh/authorized_keys"), "the key is not authorised")),
                    (f"{h}/.ssh is 700, authorized_keys 600, both owned by {who}", lambda s: yes(exists(s, h + "/.ssh/authorized_keys") and mode(s, h + "/.ssh") == 0o700 and mode(s, h + "/.ssh/authorized_keys") == 0o600
                                                                                                  and owner(s, h + "/.ssh")[0] == who and owner(s, h + "/.ssh/authorized_keys")[0] == who, "permissions or ownership are wrong"))],
             fix=[f"mkdir -p {h}/.ssh", f"cp /root/ci-key.pub {h}/.ssh/authorized_keys", f"chown -R {who}:{who} {h}/.ssh", f"chmod 700 {h}/.ssh", f"chmod 600 {h}/.ssh/authorized_keys"],
             symptom=f"The CI system must log in as {who} with its public key (/root/ci-key.pub).", objective=f"Authorise the CI key for {who}", look=f"`ls -la {h}`.",
             concept="authorized_keys must belong to the user with tight modes.", shape="mkdir ~user/.ssh; cp key; chown -R; chmod 700/600", tags=["ssh"])


@fault("sudoers")
def s_sudo(n):
    who = pick(_PEOPLE, n + 1) + "-web"
    app = pick(_APPS, n)
    cmd = f"/usr/bin/systemctl restart {app}"
    f = f"/etc/sudoers.d/{who}"

    def setup(state):
        _user(state, who)

    def allowed(s, argv):
        return bool(lw_sec.sudo_decision(s, who, argv)[0])

    return F(name=f"limited sudo for {who}", setup=setup,
             tasks=[(f"{who} may run `{cmd}` with sudo", lambda s: yes(allowed(s, cmd.split()) and not lw_sec.sudoers_syntax_errors(s), "sudo refuses the command")),
                    ("That is all: no other commands as root", lambda s: yes(allowed(s, cmd.split()) and not allowed(s, ["/bin/bash"]) and not allowed(s, ["/usr/bin/systemctl", "stop", "sshd"]), "the rule is missing or too broad"))],
             fix=[f"echo '{who} ALL=(root) NOPASSWD: {cmd}' > {f}", f"chmod 440 {f}"], symptom=f"{who} must restart {app} but must not get a root shell.", objective=f"Grant {who} exactly one command",
             look="`sudo -l -U " + who + "`, `ls /etc/sudoers.d`.", concept="A drop-in with the full command path limits sudo to it.", shape="echo 'user ALL=(root) NOPASSWD: /full/command args' > /etc/sudoers.d/name",
             keep="sudoers parses without errors", guard=lambda s: yes(not lw_sec.sudoers_syntax_errors(s), "sudoers now has syntax errors"), damage=["echo 'broken rule (' > /etc/sudoers.d/zz"], tags=["sudo"])


@fault("sudofix", "sudoers")
def s_sudofix(n):
    team = pick(_TEAMS, n) + "adm"
    f = f"/etc/sudoers.d/{team}"

    def setup(state):
        L.add_group(state, team)
        put(state, f, f"%{team} ALL=(ALL ALL\n", "440")

    return F(name=f"broken sudoers drop-in", setup=setup,
             tasks=[("sudoers parses cleanly", lambda s: yes(not lw_sec.sudoers_syntax_errors(s), "visudo -c still reports an error")),
                    (f"Group {team} keeps its full sudo rights", lambda s: yes(not lw_sec.sudoers_syntax_errors(s) and any(ln.split()[:1] == [f"%{team}"] and "ALL=(ALL)" in ln.replace("(ALL:ALL)", "(ALL)") for ln in read(s, f).splitlines()), "the rule for the group is gone"))],
             fix=[f"sed -i 's/(ALL ALL$/(ALL) ALL/' {f}"], symptom=f"sudo prints a parse error for {f} and {team} lost its rights.", objective="Repair the sudoers drop-in",
             look="`visudo -c`.", concept="One syntax error disables sudo rules; correct the line rather than delete the file.", shape="visudo -c; edit the file", tags=["sudo"])


@fault("securepath", "sudoers")
def s_securepath(n):
    d = f"/opt/{pick(_APPS, n)}/sbin"

    def setup(state):
        put(state, "/etc/sudoers.d/00-path", "Defaults secure_path = /usr/bin\n", "440")
        put(state, d + "/adminctl", "#!/bin/bash\necho ok\n", "755")

    def path(s):
        v = None
        for p in ["/etc/sudoers"] + sorted(x for x in s.vfs if x.startswith("/etc/sudoers.d/")):
            m = re.findall(r"^Defaults\s+secure_path\s*=\s*\"?([^\"\n]+)", read(s, p), re.M)
            v = m[-1] if m else v
        return (v or "").split(":")

    return F(name="sudo secure_path", setup=setup,
             tasks=[(f"secure_path contains /usr/sbin, /usr/bin and {d}", lambda s: yes({"/usr/sbin", "/usr/bin", d} <= set(path(s)) and not lw_sec.sudoers_syntax_errors(s), f"secure_path is {':'.join(path(s))}"))],
             fix=[f"sed -i 's|^Defaults secure_path.*|Defaults secure_path = /usr/sbin:/usr/bin:{d}|' /etc/sudoers.d/00-path"], symptom=f"Under sudo, admin commands (including {d}/adminctl) are 'command not found'.",
             objective="Restore a usable secure_path", look="`grep -r secure_path /etc/sudoers /etc/sudoers.d`.", concept="sudo replaces PATH with secure_path.", shape="edit the Defaults secure_path line", tags=["sudo"])


@fault("passwdperm")
def s_passwd(n):
    tool = pick(["/usr/bin/passwd", "/usr/bin/su", "/usr/bin/newgrp", "/usr/bin/chage"], n)

    def setup(state):
        put(state, tool, "bin", "755")
        put(state, "/etc/shadow", read(state, "/etc/shadow") or "root:!!:::::::\n", "644")

    return F(name=f"password tooling ({tool.rsplit('/', 1)[1]})", setup=setup,
             tasks=[(f"{tool} has its SUID bit again (mode 4755)", lambda s: yes(mode(s, tool) == 0o4755, f"mode is {oct(mode(s, tool))[2:]}")),
                    ("/etc/shadow is readable by root only", lambda s: yes(exists(s, "/etc/shadow") and mode(s, "/etc/shadow") & 0o077 == 0, "shadow is exposed"))],
             fix=[f"chmod 4755 {tool}", "chmod 000 /etc/shadow"], symptom=f"Ordinary users get 'Authentication failure' from {tool}: its SUID bit is gone, and /etc/shadow became world-readable.",
             objective=f"Restore the permissions of {tool} and /etc/shadow", look=f"`ls -l {tool} /etc/shadow`.", concept="Password tools need SUID root; shadow must stay private.",
             shape="chmod 4755 tool; chmod 000 /etc/shadow", keep="/etc/shadow is not edited", guard=lambda s: yes(exists(s, "/etc/shadow"), "shadow was removed"), tags=["suid", "permissions"])


@fault("primarygroup")
def u_gid(n):
    who = pick(_PEOPLE, n + 8) + "-qa"
    group = "staff" + pick(_TEAMS, n)[:3]

    def setup(state):
        L.add_group(state, group)
        _user(state, who)
        px(state)["usermodids"] = True
        state.users[who].gid = 4999
        state.sync_passwd_files()

    return F(name=f"primary group of {who}", setup=setup,
             tasks=[(f"The primary group of {who} is {group}", lambda s: yes(who in s.users and s.users[who].gid == s.groups[group][0], f"{who} still has a GID that no group owns"))],
             fix=[f"usermod -g {group} {who}"], symptom=f"`id {who}` shows a primary GID that does not exist; it must be group {group}.", objective=f"Repair the primary group of {who}",
             look=f"`id {who}`, `getent group {group}`.", concept="usermod -g changes the primary group.", shape="usermod -g GROUP USER", tags=["users"])


@fault("skel")
def u_skel(n):
    who = pick(_PEOPLE, n + 9) + str(n % 20)

    def setup(state):
        L.mkdir(state, "/etc/default", "755")
        put(state, "/etc/default/useradd", "GROUP=100\nHOME=/nonexistent\nSHELL=/sbin/nologin\nSKEL=/etc/skel\n", "644")

    return F(name=f"account creation defaults", setup=setup,
             tasks=[("useradd defaults use HOME=/home and SHELL=/bin/bash", lambda s: yes(conf_value(s, "/etc/default/useradd", "HOME") == "/home" and conf_value(s, "/etc/default/useradd", "SHELL") == "/bin/bash", "the defaults are still wrong")),
                    (f"{who} exists with a bash shell and a home under /home", lambda s: yes(who in s.users and s.users[who].shell == "/bin/bash" and s.users[who].home == f"/home/{who}", f"{who} is missing or misconfigured"))],
             fix=["sed -i 's|^HOME=.*|HOME=/home|; s|^SHELL=.*|SHELL=/bin/bash|' /etc/default/useradd", f"useradd -d /home/{who} -s /bin/bash {who}"],
             symptom=f"New accounts get no usable shell or home; fix the useradd defaults and create {who}.", objective="Repair the useradd defaults and create the account",
             look="`cat /etc/default/useradd`.", concept="/etc/default/useradd provides HOME and SHELL for new users.", shape="edit the file; useradd -d DIR -s SHELL NAME", tags=["users"])


@fault("uidmap")
def u_uidmap(n):
    who = pick(_APPS, n) + "data"
    want = 5000 + n % 800

    def setup(state):
        _user(state, who)
        px(state)["usermodids"] = True
        L.mkdir(state, f"/srv/exports/{who}", "750", "root", "root")
        put(state, f"/srv/exports/{who}/data.bin", "x\n", "640")
        for p in (f"/srv/exports/{who}", f"/srv/exports/{who}/data.bin"):
            state.vfs[p]["owner"] = state.vfs[p]["group"] = str(want)

    def t(s):
        return yes(who in s.users and s.users[who].uid == want, f"{who} does not have UID {want}")

    return F(name=f"UID mapping of {who}", setup=setup,
             tasks=[(f"{who} has UID {want}, the same as on the file server", t),
                    (f"The files under /srv/exports/{who} belong to {who}", lambda s: yes(t(s)[0] and all(owner(s, p)[0] in (who, str(want)) for p in (f"/srv/exports/{who}", f"/srv/exports/{who}/data.bin")), "ownership no longer matches"))],
             fix=[f"usermod -u {want} {who}"], symptom=f"Files from the server show a bare number: {who} has a different UID here than there (server UID {want}).", objective=f"Align the UID of {who}",
             look=f"`ls -ln /srv/exports/{who}`, `id {who}`.", concept="NFS identifies owners by number, so UIDs must match.", shape="usermod -u N USER", tags=["nfs", "users"])


@fault("mtu")
def n_mtu(n):
    mtu = pick([1500, 1450, 9000, 1400], n)
    f = "/etc/NetworkManager/system-connections/eth1.nmconnection"
    _hook("netprofile", [f])

    def setup(state):
        L.mkdir(state, "/etc/NetworkManager/system-connections", "755")
        _daemon(state, "netprofile", f, f"[connection]\nid=eth1\n[ethernet]\nmtu={576 if mtu != 576 else 600}\n", "600")

    return F(name=f"MTU {mtu}", setup=setup,
             tasks=[(f"The eth1 profile sets mtu={mtu}", lambda s: yes(conf_value(s, f, "mtu") == str(mtu), f"mtu={conf_value(s, f, 'mtu')}")),
                    ("The profile was re-activated (netprofile service)", lambda s: yes(_running_with(s, "netprofile", f, lambda t: f"mtu={mtu}" in t), "the running interface still has the old MTU"))],
             fix=[f"sed -i 's/^mtu=.*/mtu={mtu}/' {f}", "systemctl restart netprofile"], symptom=f"Large transfers over eth1 stall: the MTU is wrong, the path needs {mtu}.", objective=f"Set the MTU of eth1 to {mtu}",
             look=f"`cat {f}`.", concept="An MTU mismatch drops large frames while small ones pass.", shape="edit mtu= in the profile; systemctl restart netprofile", keep="the profile stays mode 600",
             guard=lambda s: yes(mode(s, f) == 0o600, "the profile permissions were loosened"), damage=[f"chmod 644 {f}"], tags=["network"])


@fault("bond")
def n_bond(n):
    mode_ = pick(["active-backup", "802.3ad", "balance-xor"], n)
    f = "/etc/NetworkManager/system-connections/bond0.nmconnection"
    _hook("bondprofile", [f])

    def setup(state):
        L.mkdir(state, "/etc/NetworkManager/system-connections", "755")
        _daemon(state, "bondprofile", f, "[connection]\nid=bond0\ntype=bond\n[bond]\nmode=balance-rr\nmiimon=0\n", "600")
        lx(state).setdefault("px", {})["bond"] = {"profile": f, "ports": ["eth1", "eth2"]}

    return F(name=f"bond mode {mode_}", setup=setup,
             tasks=[(f"bond0 uses mode={mode_}", lambda s: yes(conf_value(s, f, "mode") == mode_, f"mode={conf_value(s, f, 'mode')}")),
                    ("Link monitoring is enabled (miimon=100)", lambda s: yes(conf_value(s, f, "miimon") == "100", "miimon is off, so a dead link is never noticed")),
                    ("eth1 and eth2 are ports of bond0", lambda s: yes(bond_ports(s, lx(s)["px"]["bond"]) == ["eth1", "eth2"], f"ports of bond0: {', '.join(bond_ports(s, lx(s)['px']['bond'])) or 'none'}")),
                    ("The bond was re-activated (bondprofile service)", lambda s: yes(_running_with(s, "bondprofile", f, lambda t: f"mode={mode_}" in t and "miimon=100" in t), "the running bond still has the old settings"))],
             fix=["nmcli con add type bond-slave ifname eth1 master bond0", "nmcli con add type bond-slave ifname eth2 master bond0",
                  f"sed -i 's/^mode=.*/mode={mode_}/; s/^miimon=.*/miimon=100/' {f}", "systemctl restart bondprofile"], symptom=f"The bond does not fail over; it must run {mode_} with link monitoring over eth1 and eth2.",
             objective=f"Configure bond0 as {mode_} with ports eth1 and eth2", look=f"`cat {f}`; list the other profiles in the same directory.", concept="The mode sets how links are used; miimon detects failures.", shape="nmcli con add type bond-slave ifname <nic> master bond0 for each port; edit mode= and miimon=; restart bondprofile", tags=["bonding"])


@fault("nic2")
def n_nic(n):
    ip = f"10.{60 + n % 60}.0.{10 + n % 200}/24"

    def setup(state):
        nt = _net_setup(state)
        nt["nm"]["eth1"] = {"connection.interface-name": "eth1", "ipv4.method": "auto", "ipv4.addresses": "", "ipv4.gateway": "", "connection.autoconnect": "no"}
        nt["addrs"].setdefault("eth1", [])

    def p(s):
        return lw_net.net(s)["nm"]["eth1"]

    return F(name=f"second interface {ip}", setup=setup,
             tasks=[(f"The eth1 profile is static with address {ip}", lambda s: yes(p(s).get("ipv4.method") == "manual" and p(s).get("ipv4.addresses") == ip, "eth1 is not configured as required")),
                    ("eth1 connects automatically at boot", lambda s: yes(p(s).get("connection.autoconnect") == "yes", "autoconnect is off")),
                    ("The address is live on eth1", lambda s: yes(ip in lw_net.net(s)["addrs"].get("eth1", []), "the connection has not been brought up"))],
             fix=[f"nmcli connection modify eth1 ipv4.method manual ipv4.addresses {ip} connection.autoconnect yes", "nmcli connection up eth1"],
             symptom=f"The new storage interface eth1 has no address; it needs {ip}, permanently.", objective="Configure the second interface", look="`nmcli connection show eth1`, `ip addr`.",
             concept="A static profile needs method manual and an address, and autoconnect for boot.", shape="nmcli connection modify NAME ...; nmcli connection up NAME", tags=["network", "nmcli"])


@fault("inventory")
def w_inventory(n):
    hosts = {f"web{i}": f"10.20.{n % 200}.{10 + i}" for i in (1, 2, 3)}
    f = "/opt/handoff/hosts.ini"

    def setup(state):
        put(state, "/opt/handoff/terraform-output.json", json.dumps({"web_ips": {"value": hosts}}, indent=1) + "\n", "644")
        put(state, f, "[web]\nweb1 ansible_host=0.0.0.0\n", "644")

    def t(s):
        lines = read(s, f).split()
        return yes("[web]" in lines and all(f"ansible_host={ip}" in lines and name in lines for name, ip in hosts.items()), "the inventory does not list all web hosts with their addresses")

    body = "[web]\\n" + "".join(f"{k} ansible_host={v}\\n" for k, v in hosts.items())
    return F(name="Ansible inventory from Terraform output", setup=setup, tasks=[("hosts.ini lists every web host from terraform-output.json with its address", t),
             ("The placeholder address is gone", lambda s: yes("0.0.0.0" not in read(s, f) and t(s)[0], "the placeholder remains or hosts are missing"))],
             fix=[f"printf '{body}' > {f}"], symptom="The Ansible inventory in /opt/handoff does not match the Terraform output next to it.", objective="Rebuild the inventory from the Terraform output",
             look="`cat /opt/handoff/terraform-output.json /opt/handoff/hosts.ini`.", concept="One inventory line per host: name ansible_host=IP under [web].", shape="write the [web] group", tags=["terraform", "ansible"])


@fault("lvrestore", "lvm")
def d_lvrestore(n):
    name, mp, size = pick(["lv_mail", "lv_wiki", "lv_git"], n), pick(["/srv/mail", "/srv/wiki", "/srv/git"], n), pick([8, 10, 12], n)
    arch = f"/etc/lvm/archive/vg_data_{n % 90000:05d}.vg"

    def setup(state):
        _lvm_world(state, {})
        put(state, arch, f"# Generated before executing 'lvremove vg_data/{name}'\n{name} {size}G xfs {mp}\n", "600")
        px(state)["vgrestore"] = {"file": arch, "name": name, "size": size, "mount": mp}
        L.mkdir(state, mp, "755")
        put(state, "/etc/fstab", read(state, "/etc/fstab") + f"/dev/vg_data/{name} {mp} xfs defaults,nofail 0 0\n", "644")

    def lv(s):
        return lw_pkg.lvm(s)["lvs"].get(f"vg_data/{name}")

    return F(name=f"restore deleted volume {name}", setup=setup,
             tasks=[(f"Logical volume vg_data/{name} exists again with its filesystem", lambda s: yes(lv(s) and lv(s).get("restored"), "the volume has not been restored from the metadata archive")),
                    (f"It is mounted on {mp}", lambda s: yes(name in str(lw_fs.fs_table(s).get(mp, {}).get("dev")), f"{mp} is not mounted"))],
             fix=[f"vgcfgrestore -f {arch} vg_data", f"mount {mp}"], symptom=f"Someone removed the volume {name} ({mp}); LVM metadata archives are in /etc/lvm/archive. Do not create a new filesystem.",
             objective=f"Restore {name} from the metadata archive", look="`ls /etc/lvm/archive`, `lvs`.", concept="vgcfgrestore brings back the volume definition; data is intact if nothing was written.",
             shape="vgcfgrestore -f ARCHIVE VG; mount DIR", tags=["lvm"])


@fault("pvmove", "lvm")
def d_pvmove(n):
    name, mp = pick(["lv_media", "lv_docs", "lv_build"], n), pick(["/srv/media", "/srv/docs", "/srv/build"], n)

    def setup(state):
        _lvm_world(state, {name: (10, mp)})
        px(state)["pvmove"] = {"moved": []}
        put(state, "/root/DISK-ALERT.txt", "SMART predicts failure of /dev/sdb. Move vg_data to the new disk /dev/sdc and take /dev/sdb out of the group.\n", "644")

    def l(s):
        return lw_pkg.lvm(s)

    return F(name="evacuate a failing disk", setup=setup,
             tasks=[("The data extents have moved off /dev/sdb", lambda s: yes("/dev/sdb" in px(s)["pvmove"]["moved"], "data is still on /dev/sdb")),
                    ("/dev/sdc is in vg_data and /dev/sdb is not", lambda s: yes(l(s)["pvs"].get("/dev/sdc", {}).get("vg") == "vg_data" and l(s)["pvs"].get("/dev/sdb", {}).get("vg") != "vg_data", "the group membership is not as required"))],
             fix=["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc", "pvmove /dev/sdb /dev/sdc", "vgreduce vg_data /dev/sdb"], symptom="A disk in vg_data is about to fail (see /root/DISK-ALERT.txt).",
             objective="Migrate the volume group to the new disk online", look="`pvs`, `vgs`, `cat /root/DISK-ALERT.txt`.", concept="Add the new PV, pvmove the extents, then remove the old PV.",
             shape="pvcreate; vgextend; pvmove OLD NEW; vgreduce", keep=f"the volume {name} keeps existing", guard=lambda s: yes(f"vg_data/{name}" in l(s)["lvs"], "the logical volume was removed"),
             damage=[f"umount {mp}; lvremove -y vg_data/{name}"], tags=["lvm"])


@fault("hugepages")
def y_huge(n):
    return _sysctl(4)


@fault("vmreset")
def pr_hung(n):
    app = pick(_APPS, n) + "-io"

    def setup(state):
        _app_unit(state, app)
        state.processes.append(SimProcess(2900 + n % 90, "root", 99.0, 40.0, "/usr/local/bin/fork-storm"))

    return F(name="hung server recovery", setup=setup,
             tasks=[("The runaway fork-storm process is gone", lambda s: yes(not any("fork-storm" in p.command for p in s.processes), "it still hogs the host")),
                    (f"{app}.service is still running", lambda s: yes(is_active(s, app) and not any("fork-storm" in p.command for p in s.processes), "the application is not healthy"))],
             fix=["pkill -f fork-storm"], symptom="The server barely responds because a runaway process consumes CPU and memory.", objective="Recover the host without stopping the application",
             look="`ps aux --sort=-%mem`, `free -h`.", concept="Kill the culprit; a reset would hide the cause.", shape="pkill -f NAME", tags=["processes"])


# vgcfgrestore / pvmove / vgreduce: small LVM verbs the base shell did not have
from .linux_practice_tools import command  # noqa: E402
from apps.labs.provisioner.simulation.lw_core import fail, ok  # noqa: E402


@command("vgcfgrestore", key="vgrestore")
def _vgrestore(shell, args, data, name):
    st = shell.state
    if "-f" not in args or args[args.index("-f") + 1] != data["file"] or args[-1] != "vg_data":
        return fail("vgcfgrestore: usage: vgcfgrestore -f <archive file> vg_data", 3)
    lw_pkg.lvm(st)["lvs"][f"vg_data/{data['name']}"] = {"size": data["size"] * GIB, "mount": data["mount"], "fstype": "xfs", "fs_size": data["size"] * GIB, "restored": True}
    lw_mount.add_blockdev(st, f"/dev/vg_data/{data['name']}", "xfs", data["size"] * GIB // 1024, uuid="1a2b3c4d-5e6f-4a1b-9c2d-3e4f5a6b7c8d", label="", files={"/KEEP": "restored data\n"})
    return ok("  Restored volume group vg_data.")


@command("pvmove", key="pvmove")
def _pvmove(shell, args, data, name):
    ops = [a for a in args if a.startswith("/dev/")]
    pvs = lw_pkg.lvm(shell.state)["pvs"]
    if len(ops) != 2 or any(pvs.get(o, {}).get("vg") != "vg_data" for o in ops):
        return fail("pvmove: both devices must be physical volumes of the same volume group", 5)
    data["moved"].append(ops[0])
    return ok(f"  {ops[0]}: Moved: 100.00%")


@command("vgreduce", key="pvmove")
def _vgreduce(shell, args, data, name):
    ops = [a for a in args if not a.startswith("-")]
    pvs = lw_pkg.lvm(shell.state)["pvs"]
    if len(ops) != 2 or pvs.get(ops[1], {}).get("vg") != ops[0]:
        return fail("vgreduce: physical volume is not in that volume group", 5)
    if ops[1] not in data["moved"]:
        return fail(f"  Physical volume \"{ops[1]}\" still in use", 5)
    pvs[ops[1]]["vg"] = ""
    return ok(f"  Removed \"{ops[1]}\" from volume group \"{ops[0]}\"")
