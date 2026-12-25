"""Faults for specific tickets: cron PATH, held log files, runaway jobs, broken service configurations."""
from __future__ import annotations

from apps.labs.provisioner.simulation.rhel_os import SimProcess

from .linux_practice_core import *  # noqa: F401,F403
from .linux_practice_core import F, L, exists, fault, lx, lw_fs, lw_net, lw_sys
from .linux_practice_faults_a import _APPS, _PEOPLE, _TEAMS, _app_unit, _job, _user
from .linux_practice_faults_b import _pkg, _sshd, _sshd_fault
from .linux_practice_faults_c import _daemon, _extra_fs, _fstab_opts, _hook, _running_with


@fault("cronpath")
def c_path(n):
    app = pick(_APPS, n + 1)
    d, cmd, f = f"/opt/{app}/bin", f"{app}-sync", f"/etc/cron.d/{app}-sync"

    def setup(state):
        L.mkdir(state, d, "755")
        appbin(state, f"{d}/{cmd}", "echo sync")
        put(state, f, f"*/10 * * * * root {cmd}\n", "644")

    def resolvable(s):
        text = read(s, f)
        lines = [ln for ln in text.splitlines() if ln.startswith("*/10 ")]
        if not lines:
            return False
        if f"{d}/{cmd}" in lines[0].split():
            return True
        m = re.search(r"^PATH=(.*)$", text, re.M)
        return bool(m and d in m.group(1).strip().strip('"').split(":") and text.index(m.group(0)) < text.index(lines[0]))

    return F(name=f"cron PATH for {cmd}", setup=setup,
             tasks=[(f"cron can find {cmd}: a PATH line with {d} or the full path in {f}", lambda s: yes(resolvable(s), "cron still cannot find the command")),
                    ("The job keeps its ten minute schedule", lambda s: yes(resolvable(s) and "*/10 * * * * root" in read(s, f), "the schedule changed or the command is still not found"))],
             fix=[f"sed -i 's| root {cmd}$| root {d}/{cmd}|' {f}"], symptom=f"The job {cmd} works in your shell and fails from cron with 'command not found'.",
             objective=f"Make the cron entry find {cmd}", look=f"`cat {f}`, `command -v {cmd}`.", concept="cron runs with a minimal PATH; use absolute paths or set PATH in the file.",
             shape="use the full path of the program", keep="the program itself is unchanged", guard=lambda s: yes(exists(s, f"{d}/{cmd}"), "the program was moved"), damage=[f"rm -f {d}/{cmd}"], tags=["cron"])


@fault("heldlog")
def d_deleted(n):
    app = pick(_APPS, n + 3) + "-api"
    log = f"/var/log/{app}/debug.log"

    def setup(state):
        _app_unit(state, app)
        pid = lw_sys.sd(state)["pids"][app][0]
        lx(state).setdefault("deleted_open", []).append({"pid": pid, "path": log, "bytes": 6 * 1024 ** 3, "mount": "/"})

    def freed(s):
        return yes(not any(h["path"] == log for h in lx(s).get("deleted_open", [])), "a process still holds the deleted file, so its blocks stay allocated")

    return F(name=f"deleted log still held by {app}", setup=setup,
             tasks=[(f"The space of the deleted {log} is released", freed),
                    (f"{app}.service is running again", lambda s: yes(is_active(s, app) and freed(s)[0], f"{app} is not running with the space released"))],
             fix=[f"systemctl restart {app}"], symptom=f"df reports a nearly full root filesystem, du finds nothing: a removed log of {app} is still open.",
             objective="Release the space held by the deleted file", look="`lsof +L1`, `df -h /`.", concept="An unlinked file keeps its blocks until the last process closes it.",
             shape="lsof +L1; systemctl restart SERVICE", tags=["disk"])


@fault("rogueio")
def pr_io(n):
    name = pick(["scrub", "rescan", "rehash", "resilver", "defrag"], n)
    app = pick(_APPS, n + 4)
    cmd, f = f"/usr/local/bin/{app}-{name}", f"/etc/cron.d/{app}-{name}"

    def setup(state):
        appbin(state, cmd, "dd if=/dev/sda of=/dev/null")
        put(state, f, f"*/2 * * * * root {cmd}\n", "644")
        for i in range(3):
            pid = 3300 + n % 100 * 3 + i
            state.processes.append(SimProcess(pid, "root", 4.0, 1.0, f"{cmd} --full"))
            lx(state).setdefault("proc", {})[str(pid)] = {"stat": "D"}

    def gone(s):
        return yes(not any(cmd in p.command for p in s.processes), "copies are still running")

    return F(name=f"stacked {name} jobs", setup=setup,
             tasks=[(f"No copy of {app}-{name} is running", gone),
                    (f"Cron no longer starts it every two minutes", lambda s: yes(not any(ln.startswith("*/2 ") and cmd in ln for ln in read(s, f).splitlines()), "the job will pile up again"))],
             fix=[f"pkill -f {app}-{name}", f"rm -f {f}"], symptom=f"Load is high while the CPU is idle: copies of {app}-{name} pile up in uninterruptible I/O wait.",
             objective=f"Stop the stacked {app}-{name} jobs and their schedule", look="`ps -eo pid,stat,cmd | grep ' D'`, `ls /etc/cron.d`.", concept="Processes in state D count towards load without using CPU.",
             shape="pkill -f NAME; disable the cron entry", keep=f"the program {cmd} is kept", guard=lambda s: yes(exists(s, cmd), "the program was deleted"), damage=[f"rm -f {cmd}"], tags=["processes"])


@fault("fstabopt", "fstab")
def b_fstabopt(n):
    mp = pick(["/srv/reports", "/data/cache", "/opt/repo", "/var/lib/images"], n)
    typo = pick(["defaultz", "noatimes", "nosiud", "nodevv"], n)
    dev = "/dev/sdm1"

    def setup(state):
        lw_extra = __import__("apps.labs.provisioner.simulation.lw_mount", fromlist=["x"])
        lw_extra.add_blockdev(state, dev, "xfs", 5 * 1024 ** 2, uuid="12ab34cd-0000-4000-8000-000000000012", label="", files={"/README": "data\n"})
        L.mkdir(state, mp, "755")
        put(state, "/etc/fstab", read(state, "/etc/fstab") + f"{dev} {mp} xfs {typo} 0 0\n", "644")

    def good(s):
        o = _fstab_opts(s, mp)
        return o is not None and typo not in o

    return F(name=f"bad mount option on {mp}", setup=setup,
             tasks=[(f"The fstab entry of {mp} has only valid options", lambda s: yes(good(s), f"the entry is missing or still says {typo}")),
                    (f"{mp} is mounted", lambda s: yes(lw_fs.fs_table(s).get(mp, {}).get("dev") == dev and good(s), f"{mp} is not mounted from a correct entry"))],
             fix=[f"sed -i 's/{typo}/defaults/' /etc/fstab", f"mount {mp}"], symptom=f"`mount {mp}` fails with 'wrong fs type, bad option': the fstab line has a misspelt option.",
             objective=f"Correct the fstab options of {mp} and mount it", look=f"`grep {mp} /etc/fstab`.", concept="One unknown option makes the whole mount fail.", shape="edit fstab; mount DIR",
             keep=f"the {mp} entry stays", guard=lambda s: yes(_fstab_opts(s, mp) is not None, "the entry was deleted"), damage=[f"sed -i '/{dev[5:]}/d' /etc/fstab"], tags=["fstab"])


@fault("nproc", "limitsconf")
def l_nproc(n):
    who = pick(_APPS, n + 7) + "batch"
    want = pick([4096, 8192, 16384], n)
    f = "/etc/security/limits.d/20-nproc.conf"

    def setup(state):
        _user(state, who)
        L.mkdir(state, "/etc/security/limits.d", "755")
        put(state, f, f"{who} soft nproc 20\n{who} hard nproc 40\n", "644")

    def val(s, kind):
        m = re.findall(rf"^{who}\s+{kind}\s+nproc\s+(\d+)", read(s, f), re.M)
        return int(m[-1]) if m else 0

    return F(name=f"process limit of {who}", setup=setup,
             tasks=[(f"{who} has soft and hard nproc {want}", lambda s: yes(val(s, "soft") == want and val(s, "hard") == want, f"soft={val(s, 'soft')} hard={val(s, 'hard')}"))],
             fix=[f"sed -i 's/nproc .*/nproc {want}/' {f}"], symptom=f"Jobs of {who} fail with 'fork: Resource temporarily unavailable'; the limit must be {want}.", objective=f"Raise the process limit of {who}",
             look=f"`cat {f}`.", concept="nproc limits processes per user; limits.d is read at login.", shape="edit the soft and hard lines", keep="the limit stays finite",
             guard=lambda s: yes("unlimited" not in read(s, f), "the limit was removed altogether"), damage=[f"sed -i 's/nproc .*/nproc unlimited/' {f}"], tags=["limits"])


@fault("nginx")
def x_stream(n):
    app = pick(_TEAMS, n)
    port = pick([5432, 6379, 3306, 5672, 9092], n)
    f = f"/etc/nginx/stream.d/{app}.conf"

    def setup(state):
        L.mkdir(state, "/etc/nginx/stream.d", "755")
        put(state, "/etc/nginx/stream.d/README", f"{app}: the backend listens on 127.0.0.1:{port}\n", "644")
        _hook("nginx-stream", [f])
        _daemon(state, "nginx-stream", f, f"server {{\n    listen 13000;\n    proxy_pass 127.0.0.1:{port + 1000};\n}}\n", "644", active=False)
        state.services["nginx-stream"].enabled, state.services["nginx-stream"].active = "disabled", "inactive"

    def good(t):
        return f"proxy_pass 127.0.0.1:{port};" in t

    return F(name=f"TCP proxy for {app}", setup=setup,
             tasks=[(f"The proxy forwards to the backend port named in /etc/nginx/stream.d/README", lambda s: yes(good(read(s, f)), "proxy_pass still points elsewhere")),
                    ("nginx-stream runs with it and starts at boot", lambda s: yes(is_enabled(s, "nginx-stream") and _running_with(s, "nginx-stream", f, good), "the proxy is not running with the right backend"))],
             fix=[f"sed -i 's/proxy_pass .*/proxy_pass 127.0.0.1:{port};/' {f}", "systemctl enable --now nginx-stream"], symptom=f"The TCP proxy for {app} is down and was pointing at the wrong backend port.",
             objective="Repair and start the stream proxy", look="`systemctl status nginx-stream`, `cat /etc/nginx/stream.d/*`.", concept="A stream proxy forwards raw TCP; it needs the right backend and a running service.",
             shape="edit proxy_pass; systemctl enable --now nginx-stream", tags=["nginx"])


@fault("nginx")
def x_nginx(n):
    bad, good = pick([("8O80", "8080"), ("eighty", "80"), ("808O", "8080"), ("44e", "443")], n)
    f = "/etc/nginx/nginx.conf"

    def setup(state):
        _hook("nginx", [f])
        _daemon(state, "nginx", f, f"server {{\n    listen {bad};\n    root /usr/share/nginx/html;\n}}\n", "644", active=False)
        state.services["nginx"].enabled, state.services["nginx"].active = "disabled", "inactive"

    def ok_(t):
        return f"listen {good};" in t

    return F(name="broken web server", setup=setup,
             tasks=[(f"nginx.conf listens on {good}", lambda s: yes(ok_(read(s, f)), "the listen directive is still invalid")),
                    ("nginx runs with the corrected file", lambda s: yes(_running_with(s, "nginx", f, ok_), "nginx is not running")),
                    ("nginx starts at boot", lambda s: yes(is_enabled(s, "nginx") and ok_(read(s, f)), "nginx is not enabled with a valid file"))],
             fix=[f"sed -i 's/listen .*;/listen {good};/' {f}", "systemctl enable --now nginx"], symptom=f"nginx is down: a typo in the listen directive (it should listen on {good}).",
             objective="Repair the configuration and bring nginx back", look="`systemctl status nginx`, `cat /etc/nginx/nginx.conf`.", concept="nginx refuses to start with an invalid directive.",
             shape="edit listen; systemctl enable --now nginx", tags=["nginx"])


@fault("sshd")
def h_maxstart(n):
    good = pick(["10:30:100", "20:30:100", "30:30:200"], n)
    return _sshd_fault(n, "maxstartups", "MaxStartups", "1:100:1", good, "parallel SSH logins",
                       f"Automation gets 'Connection reset' under load: only one unauthenticated connection is allowed; use {good}.", "MaxStartups throttles concurrent unauthenticated connections.")


@fault("sshd")
def h_down(n):
    def setup(state):
        _sshd(state, "")
        state.services["sshd"].enabled = "disabled"
        lw_sys.stop_unit(state, "sshd") if hasattr(lw_sys, "stop_unit") else None
        state.services["sshd"].active, state.services["sshd"].sub_state = "inactive", "dead"

    return F(name="SSH service down", setup=setup,
             tasks=[("sshd is running", lambda s: yes(is_active(s, "sshd"), "sshd is stopped")), ("sshd starts at boot", lambda s: yes(is_enabled(s, "sshd"), "sshd is disabled"))],
             fix=["systemctl enable --now sshd"], symptom="SSH answers 'Connection refused'.", objective="Restore the SSH service", look="`systemctl status sshd`, `ss -tlnp`.",
             concept="A refused connection means nothing is listening.", shape="systemctl enable --now sshd", tags=["ssh"])


@fault("sshd")
def h_badconf(n):
    bad, good = pick([("PermitRootLogn no", "PermitRootLogin no"), ("PasswordAuthentification yes", "PasswordAuthentication yes"), ("MaxAuthTrys 4", "MaxAuthTries 4"),
                      ("X11Forwardng no", "X11Forwarding no")], n)

    def setup(state):
        _sshd(state, "")
        put(state, "/etc/ssh/sshd_config", read(state, "/etc/ssh/sshd_config") + bad + "\n", "600")
        state.services["sshd"].active, state.services["sshd"].sub_state = "failed", "failed"

    def clean(s):
        return good in read(s, "/etc/ssh/sshd_config") and bad not in read(s, "/etc/ssh/sshd_config")

    return F(name="SSH configuration lockout", setup=setup,
             tasks=[(f"sshd_config contains the intended directive `{good}`", lambda s: yes(clean(s), "the misspelt directive is still there or was just deleted")),
                    ("sshd is running again", lambda s: yes(is_active(s, "sshd") and clean(s), "sshd is not running with a valid configuration"))],
             fix=[f"sed -i 's/^{bad}$/{good}/' /etc/ssh/sshd_config", "systemctl restart sshd"], symptom="sshd died after an edit and nobody can log in remotely.",
             objective="Correct the configuration and restart sshd", look="`sshd -t`, `journalctl -u sshd`.", concept="sshd -t names the file and line of a bad option.", shape="sshd -t; fix the line; systemctl restart sshd", tags=["ssh"])


@fault("coredump")
def x_coredump(n):
    who = pick(_APPS, n + 2) + "run"
    conf, lim = "/etc/systemd/coredump.conf", "/etc/security/limits.d/50-core.conf"

    def setup(state):
        _user(state, who)
        L.mkdir(state, "/etc/security/limits.d", "755")
        put(state, conf, "[Coredump]\nStorage=none\nProcessSizeMax=0\n", "644")
        put(state, lim, f"{who} soft core 0\n", "644")

    return F(name="core dumps", setup=setup,
             tasks=[("systemd-coredump stores dumps externally", lambda s: yes(conf_value(s, conf, "Storage") == "external", f"Storage={conf_value(s, conf, 'Storage')}")),
                    ("Dumps of up to 2G are processed", lambda s: yes(conf_value(s, conf, "ProcessSizeMax") == "2G", f"ProcessSizeMax={conf_value(s, conf, 'ProcessSizeMax')}")),
                    (f"{who} may write core files of unlimited size", lambda s: yes(re.search(rf"^{who}\s+(soft|-)\s+core\s+unlimited", read(s, lim), re.M), "the core limit is still 0"))],
             fix=[f"sed -i 's/^Storage=.*/Storage=external/; s/^ProcessSizeMax=.*/ProcessSizeMax=2G/' {conf}", f"sed -i 's/core 0/core unlimited/' {lim}"],
             symptom=f"Crashes of {who} leave no core dump: coredump.conf discards them and the user limit is zero.", objective="Enable core dumps",
             look=f"`cat {conf} {lim}`, `coredumpctl list`.", concept="Both the kernel limit and the systemd-coredump storage policy must allow the dump.", shape="Storage=external, ProcessSizeMax=2G, core unlimited", tags=["coredump"])


def _firewalld_hook(state, shell):
    if "fwbroken" not in lx(state):
        return None
    text = state.read_file("/etc/firewalld/firewalld.conf") or ""
    m = re.search(r"^FirewallBackend=(.*)$", text, re.M)
    if m and m.group(1) not in ("nftables", "iptables"):
        return {"status": "1/FAILURE", "ident": "firewalld", "journal": [f"ERROR: INVALID_BACKEND: '{m.group(1)}' is not a valid FirewallBackend"]}
    return None


lw_sys.START_HOOKS["firewalld"] = _firewalld_hook


@fault("fwsvc", "fwport", "fwrm", "fwrun", "fwzone", "fwrich", "fwiface", "fwdaemon")
def f_broken(n):
    bad = pick(["nftable", "nft", "iptable", "netfilter"], n)
    f = "/etc/firewalld/firewalld.conf"

    def setup(state):
        lx(state)["fwbroken"] = True
        put(state, "/usr/sbin/firewalld", "bin", "755")
        L.mkdir(state, "/etc/firewalld", "755")
        put(state, f, f"DefaultZone=public\nFirewallBackend={bad}\n", "644")
        L.add_unit(state, "firewalld", "[Unit]\nDescription=firewalld - dynamic firewall daemon\n\n[Service]\nType=simple\nExecStart=/usr/sbin/firewalld --nofork\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
        state.services["firewalld"].active, state.services["firewalld"].sub_state = "failed", "failed"

    def good(s):
        return conf_value(s, f, "FirewallBackend") == "nftables"

    return F(name="firewalld will not start", setup=setup,
             tasks=[("firewalld.conf names the nftables backend", lambda s: yes(good(s), f"FirewallBackend={conf_value(s, f, 'FirewallBackend')}")),
                    ("firewalld is running", lambda s: yes(is_active(s, "firewalld") and good(s), "firewalld is not running")),
                    ("firewalld is still enabled at boot", lambda s: yes(is_enabled(s, "firewalld") and good(s), "firewalld is not enabled with a working configuration"))],
             fix=[f"sed -i 's/^FirewallBackend=.*/FirewallBackend=nftables/' {f}", "systemctl restart firewalld"], symptom="firewalld fails to start after an edit of its configuration.",
             objective="Repair firewalld.conf and start the firewall", look="`journalctl -u firewalld`, `cat /etc/firewalld/firewalld.conf`.", concept="The backend must be nftables on this release.",
             shape="edit FirewallBackend; systemctl restart firewalld", tags=["firewalld"])


@fault("fwiface")
def f_iface(n):
    wrong = pick(["drop", "block", "dmz", "work"], n)
    want = pick(["public", "internal"], n // 4)

    def setup(state):
        d = lw_net.fw(state)
        d["ifaces_run"]["eth0"] = d["ifaces_perm"]["eth0"] = wrong

    return F(name=f"eth0 in zone {wrong}", setup=setup,
             tasks=[(f"eth0 is in the {want} zone now", lambda s: yes(lw_net.fw(s)["ifaces_run"].get("eth0") == want, f"eth0 is in {lw_net.fw(s)['ifaces_run'].get('eth0')}")),
                    (f"eth0 stays in {want} after a reload", lambda s: yes(lw_net.fw(s)["ifaces_perm"].get("eth0") == want, "the permanent configuration is unchanged"))],
             fix=[f"firewall-cmd --permanent --zone={want} --change-interface=eth0", "firewall-cmd --reload"], symptom=f"eth0 sits in the {wrong} firewall zone and behaves accordingly; it belongs in {want}.",
             objective=f"Move eth0 to the {want} zone permanently", look="`firewall-cmd --get-active-zones`.", concept="The zone of the interface decides which rules apply to its traffic.",
             shape="firewall-cmd --permanent --zone=Z --change-interface=IF; --reload", tags=["firewalld"])


@fault("dnfproxy")
def k_proxy(n):
    good = f"http://proxy{n % 9 + 1}.corp.example:3128"
    pkg = pick(["lsof", "tree", "jq", "strace"], n)

    def setup(state):
        _pkg(pkg)
        state.installed_packages.pop(pkg, None)
        put(state, "/root/PROXY.txt", f"The current corporate proxy is {good}\n", "644")
        put(state, "/etc/dnf/dnf.conf", "[main]\ngpgcheck=1\nproxy=http://proxy-old.corp.example:8080\n", "644")

    return F(name="dnf proxy", setup=setup,
             tasks=[("dnf.conf uses the current proxy (see /root/PROXY.txt)", lambda s: yes(conf_value(s, "/etc/dnf/dnf.conf", "proxy") == good, "dnf still uses another proxy")),
                    (f"{pkg} is installed", lambda s: yes(s.is_package_installed(pkg) and conf_value(s, "/etc/dnf/dnf.conf", "proxy") == good, f"{pkg} is not installed through the right proxy"))],
             fix=[f"sed -i 's|^proxy=.*|proxy={good}|' /etc/dnf/dnf.conf", f"dnf install -y {pkg}"], symptom=f"dnf cannot download: it points at a retired proxy. {pkg} is needed.",
             objective="Point dnf at the current proxy", look="`cat /etc/dnf/dnf.conf /root/PROXY.txt`.", concept="The proxy= line in dnf.conf applies to every repository.", shape="edit proxy=; dnf install",
             keep="gpgcheck stays on", guard=lambda s: yes(conf_value(s, "/etc/dnf/dnf.conf", "gpgcheck") == "1", "signature checking was disabled"), damage=["sed -i 's/^gpgcheck=1/gpgcheck=0/' /etc/dnf/dnf.conf"], tags=["dnf"])


@fault("rsyslog")
def j_remote(n):
    host = pick(["siem.corp.example", "logs.corp.example", "collector.corp.example"], n)
    f = "/etc/rsyslog.d/90-forward.conf"

    def setup(state):
        L.mkdir(state, "/etc/rsyslog.d", "755")
        _hook("rsyslog", [f])
        _daemon(state, "rsyslog", f, "*.* @siem-old.corp.example:514\n", "644")

    def good(t):
        return any(ln.strip() == f"*.* @@{host}:514" for ln in t.splitlines())

    return F(name=f"log forwarding to {host}", setup=setup,
             tasks=[(f"All messages are forwarded over TCP to {host}:514", lambda s: yes(good(read(s, f)), "the forwarding rule is not as required")),
                    ("rsyslog was restarted with the rule", lambda s: yes(_running_with(s, "rsyslog", f, good), "rsyslog still runs the old rule"))],
             fix=[f"echo '*.* @@{host}:514' > {f}", "systemctl restart rsyslog"], symptom=f"The SIEM receives nothing: logs must go to {host} port 514 over TCP.",
             objective=f"Forward logs to {host}", look=f"`cat {f}`.", concept="@ forwards with UDP, @@ with TCP.", shape="edit the rule; systemctl restart rsyslog", tags=["rsyslog"])
