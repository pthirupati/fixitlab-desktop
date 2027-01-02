"""Faults: firewalld, network, SELinux, SSH, packages and repositories, dnf modules, subscription."""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_labs_rhel, lw_rhel, pkgsys
from apps.labs.provisioner.simulation.rhel_os import PACKAGE_CATALOG, PackageSpec

from .linux_practice_core import *  # noqa: F401,F403
from .linux_practice_core import F, L, fault, lw_net, lw_pkg, lw_sec, lw_sys, lx
from .linux_practice_faults_a import _APPS, _TEAMS, _user

RH = lw_rhel.rh


# =========================================================================== firewalld
def _fw(state):
    return lw_net.fw(state)


def _both(state, zone, kind, item) -> tuple:
    f = _fw(state)
    if item not in f["run"][zone][kind]:
        return False, f"{item} is not in the running {zone} zone"
    if item not in f["perm"][zone][kind]:
        return False, f"{item} is missing from the permanent configuration (lost at the next reload)"
    return True, ""


def _neither(state, zone, kind, item) -> tuple:
    f = _fw(state)
    if item in f["run"][zone][kind]:
        return False, f"{item} is still open in the running {zone} zone"
    if item in f["perm"][zone][kind]:
        return False, f"{item} would return at the next reload (permanent configuration)"
    return True, ""


def _ssh_kept(state):
    f = _fw(state)
    return yes("ssh" in f["run"]["public"]["services"] and "ssh" in f["perm"]["public"]["services"], "ssh was removed from the public zone")


def _fwfault(**kw):
    kw.setdefault("guard", _ssh_kept)
    kw.setdefault("keep", "ssh stays allowed in the public zone")
    kw.setdefault("damage", ["firewall-cmd --remove-service=ssh"])
    kw.setdefault("tags", ["firewalld"])
    return F(**kw)


@fault("fwsvc")
def f_service(n):
    s = pick(["http", "https", "nfs", "dns", "ntp", "imap", "smtp", "postgresql", "mysql"], n)
    return _fwfault(name=f"publish {s}", setup=lambda st: _fw(st),
                    tasks=[(f"The {s} service is allowed now and after a reload (public zone)", lambda st: _both(st, "public", "services", s))],
                    fix=[f"firewall-cmd --permanent --add-service={s}", "firewall-cmd --reload"],
                    symptom=f"Clients cannot reach the {s} service on this host.", objective=f"Allow the {s} firewalld service permanently and now",
                    look="`firewall-cmd --list-all`.", concept="--permanent changes the saved rules; --reload applies them to the running firewall.",
                    shape="firewall-cmd --permanent --add-service=NAME; firewall-cmd --reload")


@fault("fwport")
def f_port(n):
    port = f"{8100 + (n * 7) % 800}/{pick(['tcp', 'tcp', 'udp'], n)}"
    return _fwfault(name=f"open {port}", setup=lambda st: _fw(st),
                    tasks=[(f"Port {port} is open now and after a reload (public zone)", lambda st: _both(st, "public", "ports", port))],
                    fix=[f"firewall-cmd --permanent --add-port={port}", "firewall-cmd --reload"], symptom=f"A new application listens on {port} and is unreachable.",
                    objective=f"Open {port} permanently", look="`firewall-cmd --list-ports`.", concept="Ports need the protocol (tcp or udp); save them with --permanent.",
                    shape="firewall-cmd --permanent --add-port=N/proto; --reload")


@fault("fwrm")
def f_remove(n):
    kind, item = pick([("services", "cockpit"), ("services", "snmp"), ("ports", "3306/tcp"), ("services", "samba"), ("ports", "6379/tcp"), ("services", "nfs"), ("ports", "11211/tcp"), ("services", "imap")], n)
    flag = "service" if kind == "services" else "port"

    def setup(st):
        f = _fw(st)
        for store in ("run", "perm"):
            f[store]["public"][kind].append(item)

    return _fwfault(name=f"close {item}", setup=setup, tasks=[(f"{item} is closed now and stays closed after a reload", lambda st: _neither(st, "public", kind, item))],
                    fix=[f"firewall-cmd --permanent --remove-{flag}={item}", "firewall-cmd --reload"], symptom=f"A scan shows {item} exposed in the public zone.",
                    objective=f"Stop exposing {item}", look="`firewall-cmd --list-all` and `--permanent --list-all`.", concept="Remove the rule from both the saved and the running configuration.",
                    shape=f"firewall-cmd --permanent --remove-{flag}=X; --reload")


@fault("fwrun")
def f_runtime(n):
    port = f"{9100 + (n * 3) % 700}/tcp"

    def setup(st):
        _fw(st)["run"]["public"]["ports"].append(port)

    return _fwfault(name=f"keep {port} across reloads", setup=setup, tasks=[(f"The hand-opened port {port} survives a reload", lambda st: _both(st, "public", "ports", port))],
                    fix=[f"firewall-cmd --permanent --add-port={port}"], symptom=f"Port {port} was opened by hand during an incident and will vanish at the next reload.",
                    objective="Persist the runtime-only rule", look="compare `firewall-cmd --list-all` with `--permanent --list-all`.",
                    concept="Runtime rules are not saved unless added with --permanent.", shape="firewall-cmd --permanent --add-port=N/tcp")


@fault("fwzone")
def f_source(n):
    zone = pick(["internal", "trusted", "work", "home"], n)
    zone = zone if zone in ("internal", "trusted") else "internal"
    net_ = f"10.{30 + n % 60}.{n % 250}.0/24"

    def setup(st):
        _fw(st)

    return _fwfault(name=f"zone for {net_}", setup=setup, tasks=[(f"{net_} is assigned to the {zone} zone, now and permanently", lambda st: _both(st, zone, "sources", net_))],
                    fix=[f"firewall-cmd --permanent --zone={zone} --add-source={net_}", "firewall-cmd --reload"], symptom=f"Hosts from the management subnet {net_} must be handled by the {zone} zone.",
                    objective=f"Bind the subnet {net_} to zone {zone}", look="`firewall-cmd --get-active-zones`.", concept="A source binding overrides the interface's zone for that address range.",
                    shape="firewall-cmd --permanent --zone=Z --add-source=CIDR; --reload")


@fault("fwrich")
def f_rich(n):
    src = f"198.51.{n % 200}.{10 + n % 200}"
    rule = f'rule family="ipv4" source address="{src}" reject'

    def t(st):
        f = _fw(st)
        for store in ("run", "perm"):
            if not any(src in r and ("reject" in r or "drop" in r) for r in f[store]["public"]["rich"]):
                return False, f"no {'running' if store == 'run' else 'permanent'} rich rule blocks {src}"
        return True, ""

    return _fwfault(name=f"block {src}", setup=lambda st: _fw(st), tasks=[(f"Traffic from {src} is rejected, now and after a reload", t)],
                    fix=[f"firewall-cmd --permanent --add-rich-rule='{rule}'", "firewall-cmd --reload"], symptom=f"{src} is hammering this host and must be blocked without affecting anyone else.",
                    objective=f"Reject {src} with a rich rule", look="`firewall-cmd --list-rich-rules`.", concept="A rich rule matches one source address and takes an action.",
                    shape="firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"IP\" reject'; --reload")


# =========================================================================== network
def _net_setup(state):
    n = lw_net.net(state)
    n.setdefault("nm", {})
    if "eth0" not in n["nm"]:
        n["nm"]["eth0"] = {"connection.interface-name": "eth0", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24", "ipv4.gateway": "10.20.0.1",
                           "ipv4.dns": "10.20.0.53", "ipv4.ignore-auto-dns": "yes"}
        n["active"] = "eth0"
    n.setdefault("dns", {}).setdefault("10.20.0.53", {"up": True, "records": {}})
    if "10.20.0." not in read(state, "/etc/resolv.conf"):
        put(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.0.53\n", "644")
    return n


@fault("dns")
def n_dns(n):
    dead = f"10.20.0.{200 + n % 50}"
    name = f"{pick(_APPS, n)}.corp.example"
    ip = f"10.20.70.{10 + n % 200}"

    def setup(st):
        nt = _net_setup(st)
        nt["nm"]["eth0"]["ipv4.dns"] = dead
        nt["dns"]["10.20.0.53"]["records"][name] = ip
        put(st, "/etc/resolv.conf", f"# Generated by NetworkManager\nnameserver {dead}\n", "644")

    def t1(st):
        got, why = lw_net.resolve(st, name)
        return yes(got == ip and "10.20.0.53" in read(st, "/etc/resolv.conf"), f"{name} does not resolve ({why or got})")

    def t2(st):
        p = lw_net.net(st)["nm"]["eth0"].get("ipv4.dns", "")
        return yes(p.split() == ["10.20.0.53"] or p == "10.20.0.53", f"the NetworkManager profile still says ipv4.dns={p}")

    return F(name="name resolution", setup=setup, tasks=[(f"{name} resolves through the corporate resolver 10.20.0.53", t1), ("The eth0 profile keeps that resolver (survives a reconnect)", t2)],
             fix=["nmcli connection modify eth0 ipv4.dns 10.20.0.53", "nmcli connection up eth0"],
             symptom=f"Names such as {name} do not resolve: eth0 points at the retired server {dead}; the correct resolver is 10.20.0.53.",
             objective="Fix DNS permanently in NetworkManager", look=f"`cat /etc/resolv.conf`, `dig {name}`, `nmcli connection show eth0`.",
             concept="resolv.conf is generated by NetworkManager; change the profile, then re-activate it.", shape="nmcli connection modify NAME ipv4.dns IP; nmcli connection up NAME",
             keep="the address of eth0 is unchanged", guard=lambda st: yes(lw_net.net(st)["nm"]["eth0"].get("ipv4.addresses") == "10.20.0.15/24", "the address of eth0 changed"),
             damage=["nmcli connection modify eth0 ipv4.addresses 10.20.0.99/24"], tags=["dns", "nmcli"])


@fault("hosts", "dns")
def n_hosts(n):
    name = f"{pick(_APPS, n + 4)}-db.corp.example"
    old, new = f"10.20.9.{n % 200 + 2}", f"10.20.80.{n % 200 + 2}"

    def setup(st):
        nt = _net_setup(st)
        nt["dns"]["10.20.0.53"]["records"][name] = new
        cur = read(st, "/etc/hosts") or "127.0.0.1 localhost localhost.localdomain\n::1 localhost\n"
        put(st, "/etc/hosts", cur + f"{old} {name}\n", "644")

    return F(name=f"stale host entry", setup=setup,
             tasks=[(f"{name} resolves to its current address from DNS", lambda st: yes(lw_net.resolve(st, name)[0] == new, f"{name} resolves to {lw_net.resolve(st, name)[0]}"))],
             fix=[f"sed -i '/{name}/d' /etc/hosts"], symptom=f"The application still connects to the decommissioned server for {name}.",
             objective=f"Remove the stale override for {name}", look=f"`getent hosts {name}` and `cat /etc/hosts`.", concept="/etc/hosts is consulted before DNS.",
             shape="delete the line from /etc/hosts", keep="the localhost entries stay", guard=lambda st: yes("localhost" in read(st, "/etc/hosts"), "the localhost entry was removed"),
             damage=["truncate -s 0 /etc/hosts"], tags=["dns", "hosts"])


@fault("hostname")
def n_hostname(n):
    name = f"{pick(_APPS, n + 2)}{n % 90:02d}.corp.example"

    def setup(st):
        put(st, "/etc/hostname", "localhost.localdomain\n", "644")

    return F(name="host name", setup=setup, tasks=[(f"The persistent host name is {name}", lambda st: yes(read(st, "/etc/hostname").strip() == name, f"/etc/hostname says {read(st, '/etc/hostname').strip()}"))],
             fix=[f"hostnamectl set-hostname {name}"], symptom=f"The host still answers as localhost.localdomain; it must be named {name}.", objective=f"Set the host name to {name}",
             look="`hostnamectl`.", concept="hostnamectl writes /etc/hostname; the hostname command alone does not survive a reboot.", shape="hostnamectl set-hostname NAME", tags=["hostname"])


@fault("route")
def n_route(n):
    net_ = f"10.{50 + n % 40}.0.0/16"
    via = f"10.20.0.{2 + n % 5}"

    def setup(st):
        _net_setup(st)

    def t1(st):
        r = lw_net.net(st)["routes"]
        return yes(any(x["dst"] == net_ and x.get("via") == via for x in r), f"there is no route to {net_} via {via}")

    def t2(st):
        return yes(net_ in (lw_net.net(st)["nm"]["eth0"].get("ipv4.routes") or "") and via in (lw_net.net(st)["nm"]["eth0"].get("ipv4.routes") or ""), "the route is not saved in the connection profile")

    return F(name=f"route to {net_}", setup=setup, tasks=[(f"Traffic for {net_} goes via {via} now", t1), ("The route is stored in the eth0 connection profile", t2)],
             fix=[f"nmcli connection modify eth0 +ipv4.routes '{net_} {via}'", "nmcli connection up eth0"], symptom=f"The storage network {net_} is only reachable through {via}, and the route is missing.",
             objective=f"Add a persistent static route to {net_}", look="`ip route`, `nmcli connection show eth0`.", concept="`ip route add` is lost at reboot; put the route in the profile.",
             shape="nmcli connection modify NAME +ipv4.routes 'CIDR GW'; nmcli connection up NAME", keep="the default gateway 10.20.0.1 stays",
             guard=lambda st: yes(any(x["dst"] == "default" and x.get("via") == "10.20.0.1" for x in lw_net.net(st)["routes"]), "the default route was lost"),
             damage=["ip route del default"], tags=["routing", "nmcli"])


# =========================================================================== SELinux
_BOOLS = ["httpd_can_network_connect_db", "httpd_can_sendmail", "httpd_can_network_connect", "httpd_enable_homedirs", "ftpd_full_access", "nis_enabled",
          "httpd_use_nfs", "samba_enable_home_dirs", "httpd_can_network_relay"]


@fault("sebool")
def se_bool(n):
    avail = sorted(lw_sec.BOOLEANS)
    name = avail[n % len(avail)]

    def setup(st):
        lw_sec.se(st)["bools"][name] = {"runtime": "off", "persistent": "off"}

    return F(name=f"boolean {name}", setup=setup,
             tasks=[(f"SELinux boolean {name} is on now", lambda st: yes(lw_sec.se(st)["bools"][name]["runtime"] == "on", f"{name} is off")),
                    (f"{name} stays on after a reboot", lambda st: yes(lw_sec.se(st)["bools"][name]["persistent"] == "on", "the change is not persistent"))],
             fix=[f"setsebool -P {name} on"], symptom=f"AVC denials show an application needs the policy boolean {name}.", objective=f"Enable {name} persistently",
             look=f"`ausearch -m AVC -ts recent`, `getsebool {name}`.", concept="setsebool without -P is lost at reboot.", shape="setsebool -P NAME on", tags=["selinux", "boolean"])


@fault("seport")
def se_port(n):
    port = 8200 + (n * 11) % 700
    typ = pick(["http_port_t", "ssh_port_t", "smtp_port_t", "postgresql_port_t"], n)

    def setup(st):
        lw_sec.se(st)

    return F(name=f"port label {port}", setup=setup,
             tasks=[(f"tcp/{port} is labelled {typ}", lambda st: yes(lw_sec.port_type(st, port) == typ, f"tcp/{port} is {lw_sec.port_type(st, port)}"))],
             fix=[f"semanage port -a -t {typ} -p tcp {port}"], symptom=f"A service must bind tcp/{port} and SELinux only allows it for ports of type {typ}.",
             objective=f"Label tcp/{port} as {typ}", look="`semanage port -l`.", concept="Port types are policy data; add the port to the type instead of disabling SELinux.",
             shape="semanage port -a -t TYPE -p tcp PORT", tags=["selinux", "semanage"])


@fault("sefile")
def se_file(n):
    d = f"/srv/{pick(_APPS, n)}-site"
    typ = pick(["httpd_sys_content_t", "httpd_sys_rw_content_t", "public_content_t", "samba_share_t"], n)
    f = d + "/index.html"

    def setup(st):
        L.mkdir(st, "/srv", "755")
        L.mkdir(st, d, "755")
        put(st, f, "<h1>site</h1>\n", "644")
        for p in (d, f):
            st.vfs[p]["selinux_type"] = "default_t"

    def t_rule(st):
        return yes(lw_sec.policy_type(st, f) == typ and lw_sec.policy_type(st, d) == typ, f"the policy does not map {d} to {typ} (a relabel would undo a chcon)")

    def t_label(st):
        return yes(lw_sec.actual_type(st, f) == typ and lw_sec.actual_type(st, d) == typ, f"{f} is labelled {lw_sec.actual_type(st, f)}")

    return F(name=f"file context of {d}", setup=setup, tasks=[(f"A persistent file-context rule maps {d} to {typ}", t_rule), (f"The files under {d} carry that label", t_label)],
             fix=[f"semanage fcontext -a -t {typ} '{d}(/.*)?'", f"restorecon -Rv {d}"], symptom=f"Content under {d} is refused because it is labelled default_t; it must be {typ}.",
             objective=f"Give {d} the type {typ} permanently", look=f"`ls -Z {d}`.", concept="semanage fcontext records the rule; restorecon applies it. chcon alone is temporary.",
             shape="semanage fcontext -a -t TYPE '/dir(/.*)?'; restorecon -R /dir", tags=["selinux", "fcontext"])


@fault("selabel")
def se_restore(n):
    who = pick(["shadow-backup", "sshd-banner", "rsyncd", "chrony-extra", "logrotate-extra"], n)
    f = f"/etc/{who}.conf"

    def setup(st):
        put(st, f, "option = 1\n", "644")
        st.vfs[f]["selinux_type"] = pick(["user_tmp_t", "user_home_t", "tmp_t"], n)

    return F(name=f"label of {f}", setup=setup, tasks=[(f"{f} has its default SELinux type again", lambda st: yes(lw_sec.actual_type(st, f) == lw_sec.policy_type(st, f), f"{f} is labelled {lw_sec.actual_type(st, f)}"))],
             fix=[f"restorecon -v {f}"], symptom=f"A service gets AVC denials reading {f}: it was moved from a home directory and kept that label.",
             objective=f"Restore the default context of {f}", look=f"`ls -Z {f}`, `matchpathcon {f}`.", concept="mv keeps the source label; restorecon applies the policy default.",
             shape="restorecon -v FILE", keep=f"{f} keeps its content", guard=lambda st: yes(read(st, f) == "option = 1\n", f"{f} was edited"), damage=[f"rm -f {f}"], tags=["selinux", "restorecon"])


@fault("semode")
def se_mode(n):
    note = pick(["/root/AUDIT.txt", "/root/COMPLIANCE.txt", "/root/HARDENING.txt"], n)

    def setup(st):
        st.selinux_mode = "Permissive"
        put(st, "/etc/selinux/config", "SELINUX=permissive\nSELINUXTYPE=targeted\n", "644")
        put(st, note, "SELinux must be enforcing, now and after every reboot.\n", "644")

    return F(name="SELinux enforcing", setup=setup,
             tasks=[("SELinux is enforcing right now", lambda st: yes(st.selinux_mode == "Enforcing", f"mode is {st.selinux_mode}")),
                    ("/etc/selinux/config keeps it enforcing after a reboot", lambda st: yes(conf_value(st, "/etc/selinux/config", "SELINUX") == "enforcing", "the config file says permissive"))],
             fix=["setenforce 1", "sed -i 's/^SELINUX=.*/SELINUX=enforcing/' /etc/selinux/config"], symptom="The host was left in permissive mode after a debugging session.",
             objective="Return SELinux to enforcing, now and at boot", keep="the policy type stays targeted",
             guard=lambda st: yes(conf_value(st, "/etc/selinux/config", "SELINUXTYPE") == "targeted", "SELINUXTYPE was changed"), damage=["sed -i '/^SELINUXTYPE/d' /etc/selinux/config"], look="`getenforce`, `cat /etc/selinux/config`.", concept="setenforce changes the running mode only; the config file sets the boot mode.",
             shape="setenforce 1; edit SELINUX= in /etc/selinux/config", tags=["selinux"])


# =========================================================================== SSH
def _sshd(st, lines):
    lw_rhel.rh(st)["sshd"] = {"applied": None}
    put(st, "/usr/sbin/sshd", "bin", "755")
    L.mkdir(st, "/etc/ssh/sshd_config.d", "700")
    base = "Port 22\nUsePAM yes\nSubsystem sftp /usr/libexec/openssh/sftp-server\n"
    put(st, "/etc/ssh/sshd_config", base + lines, "600")
    L.add_unit(st, "sshd", "[Unit]\nDescription=OpenSSH server daemon\n\n[Service]\nType=simple\nExecStart=/usr/sbin/sshd -D\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    L.start_unit(st, "sshd")


def _applied(st, key):
    return (lw_rhel.rh(st).get("sshd", {}).get("applied") or {}).get(key)


def _sshd_fault(n, key, directive, bad, good, name, symptom, concept):
    def setup(st):
        _sshd(st, f"{directive} {bad}\n")

    return F(name=name, setup=setup,
             tasks=[(f"sshd_config sets {directive} {good}", lambda st: yes(lw_rhel.sshd_effective(st).get(key) == good, f"{directive} is effectively {lw_rhel.sshd_effective(st).get(key)}")),
                    (f"The running sshd uses {directive} {good}", lambda st: yes(is_active(st, "sshd") and _applied(st, key) == good, "sshd was not reloaded with the new value"))],
             fix=[f"sed -i 's/^{directive} .*/{directive} {good}/' /etc/ssh/sshd_config", "systemctl restart sshd"], symptom=symptom, objective=f"Set {directive} to {good} and apply it",
             look=f"`grep -i {directive} /etc/ssh/sshd_config`.", concept=concept, shape="edit the directive; sshd -t; systemctl restart sshd",
             keep="sshd stays running on port 22", guard=lambda st: yes(is_active(st, "sshd") and lw_rhel.sshd_effective(st).get("port", "22") == "22", "sshd stopped or moved off port 22"),
             damage=["systemctl stop sshd"], tags=["ssh"])


@fault("sshd")
def h_root(n):
    return _sshd_fault(n, "permitrootlogin", "PermitRootLogin", "yes", pick(["no", "prohibit-password"], n), "root login over SSH",
                       "The security scan reports that root may log in over SSH with a password.", "PermitRootLogin controls root logins; sshd applies it after a restart.")


@fault("sshd")
def h_pw(n):
    return _sshd_fault(n, "passwordauthentication", "PasswordAuthentication", "yes", "no", "key-only SSH",
                       "Policy requires key-based SSH only, but password logins are accepted.", "PasswordAuthentication no forces keys; make sure you keep a working session.")


@fault("sshd")
def h_tries(n):
    return _sshd_fault(n, "maxauthtries", "MaxAuthTries", "20", pick(["3", "4", "5"], n), "SSH authentication attempts",
                       "Brute-force attempts get 20 tries per connection.", "MaxAuthTries limits authentication attempts per connection.")


@fault("sshd")
def h_idle(n):
    return _sshd_fault(n, "clientaliveinterval", "ClientAliveInterval", "0", pick(["300", "600", "900"], n), "idle SSH sessions",
                       "Abandoned SSH sessions stay open for days.", "ClientAliveInterval makes sshd probe and drop dead clients.")


@fault("sshd")
def h_x11(n):
    return _sshd_fault(n, "x11forwarding", "X11Forwarding", "yes", "no", "X11 forwarding", "X11 forwarding is enabled on a server that has no use for it.", "Turn off unused forwarding features.")


@fault("sshd")
def h_allow(n):
    who = pick(["deploy", "ansible", "release", "backupop"], n)

    def setup(st):
        _user(st, who)
        _user(st, "opsadmin")
        _sshd(st, "AllowUsers opsadmin\n")

    def users(st):
        return (lw_rhel.sshd_effective(st).get("allowusers") or "").split()

    return F(name=f"SSH access for {who}", setup=setup,
             tasks=[(f"AllowUsers includes {who} and opsadmin", lambda st: yes(who in users(st) and "opsadmin" in users(st), f"AllowUsers is {users(st)}")),
                    (f"The running sshd admits {who}", lambda st: yes(who in (_applied(st, "allowusers") or "").split() and is_active(st, "sshd"), "sshd has not re-read its configuration"))],
             fix=[f"sed -i 's/^AllowUsers .*/AllowUsers opsadmin {who}/' /etc/ssh/sshd_config", "systemctl restart sshd"],
             symptom=f"{who} is refused by SSH although the key is correct.", objective=f"Admit {who} without locking out opsadmin", look="`grep AllowUsers /etc/ssh/sshd_config`.",
             concept="When AllowUsers exists, only the listed accounts may connect.", shape="edit AllowUsers; systemctl restart sshd",
             keep="opsadmin keeps access", guard=lambda st: yes("opsadmin" in users(st), "opsadmin was locked out"), damage=["sed -i 's/^AllowUsers .*/AllowUsers nobody/' /etc/ssh/sshd_config"], tags=["ssh"])


@fault("sshkeys")
def h_keys(n):
    who = pick(_APPS, n + 6) + "ops"

    def setup(st):
        _user(st, who)
        L.mkdir(st, f"/home/{who}/.ssh", "777", who, who)
        put(st, f"/home/{who}/.ssh/authorized_keys", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJx ops@bastion\n", "666", who)
        st.vfs[f"/home/{who}"]["mode"] = "777"

    h = f"/home/{who}"
    return F(name=f"key login of {who}", setup=setup,
             tasks=[(f"{h} is not writable by group or others", lambda st: yes(not mode(st, h) & 0o022, f"{h} is group/world writable")),
                    (f"{h}/.ssh is mode 700 and authorized_keys mode 600", lambda st: yes(mode(st, h + "/.ssh") == 0o700 and mode(st, h + "/.ssh/authorized_keys") == 0o600, "sshd StrictModes ignores the key with these modes"))],
             fix=[f"chmod 700 {h}", f"chmod 700 {h}/.ssh", f"chmod 600 {h}/.ssh/authorized_keys"], symptom=f"Key login as {who} falls back to a password prompt.",
             objective=f"Fix the permissions sshd checks for {who}", look=f"`ls -ld {h} {h}/.ssh`, `ls -l {h}/.ssh`.", concept="StrictModes rejects keys in directories others can write to.",
             shape="chmod 700 / 600", keep="the key file and its owner stay", guard=lambda st: yes(owner(st, h + "/.ssh/authorized_keys")[0] == who and "ops@bastion" in read(st, h + "/.ssh/authorized_keys"), "the key was changed"),
             damage=[f"rm -f {h}/.ssh/authorized_keys"], tags=["ssh", "permissions"])


# =========================================================================== packages and repositories
def _pkg(name, ver="1.0", summary="", binaries=()):
    PACKAGE_CATALOG.setdefault(name, PackageSpec(version=ver, release="1.el9", summary=summary or name, binaries=list(binaries), size_kb=300))


_TOOLS = ["sysstat", "tmux", "lsof", "strace", "tree", "rsync", "jq", "git", "nc", "tcpdump", "chrony", "bind-utils", "iotop", "vim-enhanced", "wget", "unzip"]
_BADPKGS = ["telnet-server", "vsftpd", "tftp-server", "rsh-server", "ypserv", "xinetd", "avahi", "sendmail"]
_KEY = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nmQINBGteamKey%s==\n-----END PGP PUBLIC KEY BLOCK-----\n"


@fault("pkgadd")
def k_install(n):
    a, b = pick(_TOOLS, n), pick(_TOOLS, n + 5)

    def setup(st):
        for p in (a, b):
            _pkg(p)
            have = pkgsys.canon(st, p)  # a base image may carry it: take it off with its files and commands
            if have:
                pkgsys.remove(st, have)

    return F(name=f"install {a} and {b}", setup=setup, tasks=[(f"Package {a} is installed", lambda st: yes(st.is_package_installed(a), f"{a} is not installed")),
             (f"Package {b} is installed", lambda st: yes(st.is_package_installed(b), f"{b} is not installed"))],
             fix=[f"dnf install -y {a} {b}"], symptom=f"The troubleshooting toolset is missing: {a} and {b}.", objective=f"Install {a} and {b}",
             look=f"`rpm -q {a} {b}`.", concept="dnf install resolves from the enabled repositories.", shape="dnf install -y PKG...", tags=["dnf"])


@fault("pkgrm")
def k_remove(n):
    bad = pick(_BADPKGS, n)

    def setup(st):
        _pkg(bad)
        st.installed_packages[bad] = f"{bad}-1.0-1.el9.x86_64"

    return F(name=f"remove {bad}", setup=setup, tasks=[(f"Package {bad} is removed", lambda st: yes(not st.is_package_installed(bad), f"{bad} is still installed"))],
             fix=[f"dnf remove -y {bad}"], symptom=f"The baseline forbids {bad}, which is installed.", objective=f"Remove the forbidden package {bad}", look=f"`rpm -q {bad}`.",
             concept="Removing the package is what satisfies the baseline; stopping it is not enough.", shape="dnf remove -y PKG", keep="openssh-server stays installed",
             guard=lambda st: yes(st.is_package_installed("openssh-server") or "openssh-server" not in (L.recall(st, "had_ssh") or []), "openssh-server was removed"), tags=["dnf", "hardening"])


def _repo_world(st):
    L.mkdir(st, "/etc/yum.repos.d", "755")
    L.mkdir(st, "/etc/pki/rpm-gpg", "755")
    lx(st).setdefault("mirrors", {})
    lx(st).setdefault("mirror_only_pkgs", [])


def _team_repo(st, rid, pkg, *, enabled="1", gpgcheck="1", url=None, key_present=True):
    _repo_world(st)
    _pkg(pkg, "2.1", binaries=[(pkg, f"/usr/bin/{pkg}")])
    good = f"http://repo.corp.example/rhel9/{rid}/"
    key_path = f"/etc/pki/rpm-gpg/RPM-GPG-KEY-{rid}"
    key = _KEY % rid
    if key_present:
        put(st, key_path, key, "644")
    put(st, f"/etc/yum.repos.d/{rid}.repo", f"[{rid}]\nname={rid} repository\nbaseurl={url or good}\nenabled={enabled}\ngpgcheck={gpgcheck}\ngpgkey=file://{key_path}\n", "644")
    lx(st)["mirrors"][good] = {"packages": [pkg], "key_fp": lw_pkg.key_fingerprint(key)}
    lx(st)["mirror_only_pkgs"].append(pkg)


def _repo(st, rid):
    return next((r for r in lw_pkg.all_repos(st) if r["id"] == rid), None)


def _repo_ok(st, rid):
    r = _repo(st, rid)
    if r is None:
        return False, f"the {rid} repository definition is gone"
    if r.get("enabled", "1") != "1":
        return False, f"{rid} is disabled"
    errs = [e for e in lw_pkg.repo_errors(st) if e[0] == rid]
    return yes(not errs, errs[0][1] if errs else "")


def _repo_fault(n, kind):
    team = pick(_TEAMS, n + {"disabled": 0, "url": 3, "gpg": 6}[kind])
    rid, pkg = f"{team}-{kind}-repo", f"{team}-{ {'disabled': 'cli', 'url': 'agent', 'gpg': 'tools'}[kind]}"
    f = f"/etc/yum.repos.d/{rid}.repo"
    good = f"http://repo.corp.example/rhel9/{rid}/"
    if kind == "disabled":
        setup = lambda st: _team_repo(st, rid, pkg, enabled="0")  # noqa: E731
        cfg = [(f"The {rid} repository is enabled", lambda st: _repo_ok(st, rid))]
        fix = [f"sed -i 's/^enabled=0/enabled=1/' {f}"]
        why = f"{rid} is disabled"
        concept = "A disabled repository offers no packages; enable it in its .repo file or with dnf config-manager."
    elif kind == "url":
        setup = lambda st: _team_repo(st, rid, pkg, url=f"http://repo-old.corp.example/rhel9/{rid}/")  # noqa: E731
        cfg = [(f"dnf can read the {rid} metadata (correct baseurl)", lambda st: _repo_ok(st, rid))]
        fix = [f"sed -i 's/repo-old.corp.example/repo.corp.example/' {f}"]
        why = f"{rid} points at the retired server repo-old.corp.example (the new one is repo.corp.example)"
        concept = "A 404 for repomd.xml means the baseurl is wrong."
    else:
        setup = lambda st: _team_repo(st, rid, pkg, gpgcheck="0")  # noqa: E731
        cfg = [(f"{rid} verifies package signatures (gpgcheck=1)", lambda st: yes((_repo(st, rid) or {}).get("gpgcheck") == "1", "gpgcheck is still 0"))]
        fix = [f"sed -i 's/^gpgcheck=0/gpgcheck=1/' {f}"]
        why = f"{rid} was configured with gpgcheck=0"
        concept = "Signature checking must be on; the key file named by gpgkey is already present."

    def installed(st):
        r = _repo(st, rid) or {}
        return yes(st.is_package_installed(pkg) and r.get("gpgcheck", "1") == "1", f"{pkg} is not installed with signature checking on")

    return F(name=f"{rid}", setup=setup, tasks=cfg + [(f"{pkg} is installed from it with signature checking on", installed)],
             fix=fix + [f"dnf install -y {pkg}"], symptom=f"{pkg} is required but {why}.", objective=f"Repair {rid} and install {pkg}",
             look=f"`dnf repolist all`, `cat {f}`.", concept=concept, shape="edit the .repo file; dnf install -y PKG",
             keep=f"the {rid} repository is not replaced or signature checks bypassed", guard=lambda st: yes(_repo(st, rid) is not None, f"{f} was removed"),
             damage=[f"rm -f {f}"], tags=["dnf", "repositories"])


@fault("repo1")
def k_disabled(n):
    return _repo_fault(n, "disabled")


@fault("repo2")
def k_url(n):
    return _repo_fault(n, "url")


@fault("repo3")
def k_gpg(n):
    return _repo_fault(n, "gpg")


@fault("dnfconf")
def k_exclude(n):
    pkg = pick(["strace", "tcpdump", "lsof", "sysstat", "tree", "iotop", "jq"], n + 2)

    def setup(st):
        _pkg(pkg)
        st.installed_packages.pop(pkg, None)
        put(st, "/etc/dnf/dnf.conf", f"[main]\ngpgcheck=1\ninstallonly_limit=3\nexclude={pkg}* kernel*\n", "644")

    def excl(st):
        return (conf_value(st, "/etc/dnf/dnf.conf", "exclude") or "").split()

    return F(name=f"dnf exclude of {pkg}", setup=setup,
             tasks=[(f"dnf.conf no longer excludes {pkg}", lambda st: yes(not any(x.startswith(pkg) for x in excl(st)), f"exclude still lists {pkg}")),
                    (f"{pkg} is installed", lambda st: yes(st.is_package_installed(pkg) and not any(x.startswith(pkg) for x in excl(st)), f"{pkg} is not installed"))],
             fix=[f"sed -i 's/^exclude=.*/exclude=kernel*/' /etc/dnf/dnf.conf", f"dnf install -y {pkg}"], symptom=f"`dnf install {pkg}` finds nothing although the package exists.",
             objective=f"Lift the exclusion of {pkg} only and install it", look="`cat /etc/dnf/dnf.conf`.", concept="exclude= in dnf.conf hides packages; keep the other exclusions.",
             shape="edit exclude=; dnf install -y PKG", keep="kernel packages stay excluded and gpgcheck stays on",
             guard=lambda st: yes("kernel*" in excl(st) and conf_value(st, "/etc/dnf/dnf.conf", "gpgcheck") == "1", "the kernel exclusion or gpgcheck was removed"),
             damage=["sed -i '/^exclude=/d' /etc/dnf/dnf.conf"], tags=["dnf"])


# =========================================================================== dnf modules
def _modules(st):
    return lx(st).setdefault("dnf_modules", {})


@fault("mod_node")
def m_node(n):
    stream = pick(["20", "18"], n)
    other = "18" if stream == "20" else "20"

    def setup(st):
        _repo_world(st)
        _modules(st)

    return F(name=f"nodejs {stream} stream", setup=setup,
             tasks=[(f"The nodejs:{stream} module stream is enabled", lambda st: yes(_modules(st).get("nodejs") == stream, f"enabled stream: {_modules(st).get('nodejs', 'none')}"))],
             fix=[f"dnf module enable -y nodejs:{stream}"], symptom=f"The build needs Node {stream}, but no nodejs stream is selected.", objective=f"Enable nodejs:{stream}",
             look="`dnf module list nodejs`.", concept="AppStream modules offer versions as streams; enable one before installing.", shape="dnf module enable -y NAME:STREAM", tags=["dnf", "modules"])


@fault("mod_pg")
def m_pg(n):
    old, new = pick([("13", "15"), ("13", "16"), ("15", "16")], n)

    def setup(st):
        _repo_world(st)
        _modules(st)["postgresql"] = old

    return F(name=f"postgresql stream {new}", setup=setup,
             tasks=[(f"postgresql is switched from stream {old} to {new}", lambda st: yes(_modules(st).get("postgresql") == new, f"enabled stream: {_modules(st).get('postgresql')}"))],
             fix=["dnf module reset -y postgresql", f"dnf module enable -y postgresql:{new}"], symptom=f"postgresql stream {old} is enabled; the application needs {new}.",
             objective=f"Switch the postgresql stream to {new}", look="`dnf module list postgresql`.", concept="A stream must be reset before another one can be enabled.",
             shape="dnf module reset NAME; dnf module enable NAME:STREAM", tags=["dnf", "modules"])


@fault("mod_nginx")
def m_nginx(n):
    stream = pick(["1.24", "1.22"], n)

    def setup(st):
        _repo_world(st)
        _modules(st)
        st.installed_packages.pop("nginx", None)

    return F(name=f"nginx {stream}", setup=setup,
             tasks=[(f"The nginx:{stream} module stream is enabled", lambda st: yes(_modules(st).get("nginx") == stream, f"enabled stream: {_modules(st).get('nginx', 'none')}")),
                    ("nginx is installed with that stream selected", lambda st: yes(st.is_package_installed("nginx") and _modules(st).get("nginx") == stream, "nginx is not installed from the stream"))],
             fix=[f"dnf module enable -y nginx:{stream}", "dnf install -y nginx"], symptom=f"The web tier standard is nginx from stream {stream}.", objective=f"Install nginx from stream {stream}",
             look="`dnf module list nginx`, `rpm -q nginx`.", concept="Enable the stream first so that dnf install picks that version.", shape="dnf module enable NAME:STREAM; dnf install NAME", tags=["dnf", "modules"])


@fault("mod_py", "mod_node", "mod_pg", "mod_nginx")
def m_reset(n):
    name, stream = pick([("nodejs", "18"), ("nginx", "1.22"), ("postgresql", "13"), ("python39", "3.9")], n)

    def setup(st):
        _repo_world(st)
        _modules(st)[name] = stream

    res = F(name=f"reset {name} stream", setup=setup,
            tasks=[(f"No {name} stream is enabled any more", lambda st: yes(name not in _modules(st), f"{name}:{_modules(st).get(name)} is still enabled"))],
            fix=[f"dnf module reset -y {name}"], symptom=f"An unused {name}:{stream} stream is still pinned and blocks upgrades.", objective=f"Reset the {name} module",
            look="`dnf module list --enabled`.", concept="Reset returns the module to the unselected state.", shape="dnf module reset NAME", tags=["dnf", "modules"])
    return res


# =========================================================================== subscription
@fault("rhsm")
def sm_register(n):
    org, key = str(7000000 + n * 37), f"rhel9-{pick(_TEAMS, n)}"

    def setup(st):
        linux_labs_rhel._sm_setup(st)  # noqa: SLF001
        rs = RH(st)["rhsm"]
        rs.update(valid_org=org, valid_key=key)
        put(st, "/root/BUILD-HOST-TICKET.txt", f"Organisation ID: {org}\nActivation key: {key}\nEgress proxy: proxy.corp.example:3128\n", "644")

    def rs(st):
        return RH(st)["rhsm"]

    return F(name="subscription registration", setup=setup,
             tasks=[("rhsm uses the working proxy proxy.corp.example", lambda st: yes(lw_rhel._rhsm_conf(st).get("server.proxy_hostname") in ("proxy.corp.example", ""), "rhsm.conf still names the retired proxy")),  # noqa: SLF001
                    (f"The host is registered to organisation {org}", lambda st: yes(rs(st)["registered"] and rs(st)["org"] == org, "the system is not registered"))],
             fix=["subscription-manager config --server.proxy_hostname=proxy.corp.example", f"subscription-manager register --org={org} --activationkey={key}"],
             symptom=f"dnf has no repositories: the host is unregistered (organisation and activation key are in /root/BUILD-HOST-TICKET.txt) and rhsm points at a retired proxy.",
             objective="Register the host with the activation key", look="`subscription-manager status`, /var/log/rhsm/rhsm.log.", concept="Fix the proxy in rhsm.conf, then register with --org and --activationkey.",
             shape="subscription-manager config --server.proxy_hostname=H; subscription-manager register --org=N --activationkey=K",
             keep="repository management stays on", guard=lambda st: yes(lw_rhel._rhsm_conf(st).get("rhsm.manage_repos") == "1", "manage_repos was switched off"),  # noqa: SLF001
             damage=["subscription-manager config --rhsm.manage_repos=0"], tags=["subscription-manager"])


def _registered(st, **repos):
    linux_labs_rhel._sm_setup(st)  # noqa: SLF001
    rs = RH(st)["rhsm"]
    put(st, lw_rhel.RHSM_CONF, read(st, lw_rhel.RHSM_CONF).replace("proxy-old.corp.example", "proxy.corp.example"), "644")
    rs.update(registered=True, org=rs["valid_org"], identity="0f1e2d3c", repos={"rhel-9-for-x86_64-baseos-rpms": True, "rhel-9-for-x86_64-appstream-rpms": True, **repos})
    lw_rhel.write_redhat_repo(st)


@fault("rhsm")
def sm_repo(n):
    rid = pick(["codeready-builder-for-rhel-9-x86_64-rpms", "rhel-9-for-x86_64-supplementary-rpms"], n)

    def setup(st):
        _registered(st)

    return F(name=f"enable {rid.split('-')[0]} repository", setup=setup,
             tasks=[(f"Repository {rid} is enabled through subscription-manager", lambda st: yes(RH(st)["rhsm"]["repos"].get(rid), f"{rid} is not enabled"))],
             fix=[f"subscription-manager repos --enable={rid}"], symptom=f"A build needs packages from {rid}, which is not enabled.", objective=f"Enable {rid}",
             look="`subscription-manager repos --list-enabled`.", concept="Entitled repositories are switched with subscription-manager, not by editing redhat.repo.",
             shape="subscription-manager repos --enable=ID", tags=["subscription-manager"])


@fault("rhsm")
def sm_disable(n):
    rid = pick(["rhel-9-for-x86_64-supplementary-rpms", "codeready-builder-for-rhel-9-x86_64-rpms"], n)

    def setup(st):
        _registered(st, **{rid: True})

    return F(name="disable an extra repository", setup=setup,
             tasks=[(f"Repository {rid} is disabled", lambda st: yes(not RH(st)["rhsm"]["repos"].get(rid), f"{rid} is still enabled"))],
             fix=[f"subscription-manager repos --disable={rid}"], symptom=f"Production hosts may only use BaseOS and AppStream, but {rid} is enabled.", objective=f"Disable {rid}",
             look="`subscription-manager repos --list-enabled`.", concept="Disable through subscription-manager so it persists.", shape="subscription-manager repos --disable=ID",
             keep="BaseOS and AppStream stay enabled", guard=lambda st: yes(all(RH(st)["rhsm"]["repos"].get(r) for r in ("rhel-9-for-x86_64-baseos-rpms", "rhel-9-for-x86_64-appstream-rpms")), "a stock repository was disabled"),
             damage=["subscription-manager repos --disable=rhel-9-for-x86_64-baseos-rpms"], tags=["subscription-manager"])
