"""Graded RHEL labs for the RHCSA / LFCS / network-engineer tracks (subscription state, SELinux booleans and ports, chrony,
NetworkManager profiles, firewalld zones with sources, rootless podman, LVM with two filesystem types).

Same contract as linux_labs.py: `setup` builds the world, every task is a predicate over the state the learner's commands
changed, one collateral-damage constraint, no marker is ever consulted.  The command models these labs rely on that the
base Linux layer lacks live in lw_rhel.py.
"""
from __future__ import annotations

import ipaddress
import re

from . import lw_fs, lw_net, lw_pkg, lw_rhel, lw_sec, lw_sys
from .linux_labs import (
    GIB, Lab, Task, add_group, add_unit, add_user, mkdir, mkfile, recall, register, remember, set_fs, sha, start_unit,
)
from .lw_core import children, file_bytes, lx, mode_of, node, owner_of
from .rhel_os import PACKAGE_CATALOG, PackageSpec

RH_KEY = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nmQINBGredhatLabKey==\n-----END PGP PUBLIC KEY BLOCK-----\n"
RH = lw_rhel.rh


def _rh_key_setup(state) -> str:
    mkdir(state, "/etc/pki/rpm-gpg", "755", "root")
    mkfile(state, "/etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release", RH_KEY, "644")
    fp = lw_pkg.key_fingerprint(RH_KEY)
    lx(state)["rpmkeys"] = [{"fp": fp, "path": "/etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release"}]
    return fp


# =========================================================================== 1: subscription-manager registration + CRB repo
CRB = "codeready-builder-for-rhel-9-x86_64-rpms"
RHSM_CONF_TEXT = ("[server]\nhostname = subscription.rhsm.redhat.com\nprefix = /subscription\nport = 443\ninsecure = 0\n"
                  "proxy_hostname = proxy-old.corp.example\nproxy_port = 3128\nproxy_user =\nproxy_password =\nno_proxy =\n\n"
                  "[rhsm]\nbaseurl = https://cdn.redhat.com\nrepo_ca_cert = %(ca_cert_dir)sredhat-uep.pem\nmanage_repos = 1\n\n"
                  "[logging]\ndefault_log_level = INFO\n")


def _sm_setup(state):
    PACKAGE_CATALOG.setdefault("libyaml-devel", PackageSpec(version="0.2.5", release="7.el9", summary="Development files for libyaml",
                                                            binaries=[], size_kb=210))
    fp = _rh_key_setup(state)
    mkdir(state, "/etc/yum.repos.d", "755", "root")
    mkfile(state, lw_rhel.RHSM_CONF, RHSM_CONF_TEXT, "644")
    mkfile(state, lw_rhel.RHSM_LOG, "2026-10-26 13:41:02,114 [INFO] rhsm:cloud-init first boot, not registered\n"
           "2026-10-26 13:58:40,903 [ERROR] rhsm.connection:Proxy connection to proxy-old.corp.example:3128 failed: name not resolved\n", "600")
    mkfile(state, "/root/BUILD-HOST-TICKET.txt",
           "Organisation ID: 7421890\nActivation key: rhel9-build\nEgress proxy: proxy.corp.example:3128 (proxy-old.corp.example was retired)\n"
           "Needs: libyaml-devel (CodeReady Linux Builder repository). Keep package signature checking on.\n", "644")
    RH(state)["rhsm"] = {"registered": False, "identity": "", "org": "", "valid_org": "7421890", "valid_key": "rhel9-build",
                         "proxies_ok": ["proxy.corp.example:3128"], "repos": {}}
    base = "https://cdn.redhat.com/content/dist/rhel9/$releasever/x86_64/"
    lx(state)["mirrors"] = {
        base + "baseos/os": {"packages": ["bash", "tmux"], "key_fp": fp},
        base + "appstream/os": {"packages": ["nginx"], "key_fp": fp},
        base + "codeready-builder/os": {"packages": ["libyaml-devel"], "key_fp": fp},
        base + "supplementary/os": {"packages": [], "key_fp": fp},
    }
    lx(state)["mirror_only_pkgs"] = ["libyaml-devel"]
    remember(state, "rhsm_conf", {k: v for k, v in lw_rhel._ini(RHSM_CONF_TEXT).items()})  # noqa: SLF001


def _sm_t1(state):
    conf = lw_rhel._rhsm_conf(state)  # noqa: SLF001
    proxy = f"{conf.get('server.proxy_hostname', '')}:{conf.get('server.proxy_port', '')}"
    if conf.get("server.proxy_hostname") and proxy not in RH(state)["rhsm"]["proxies_ok"]:
        return False, f"rhsm.conf still sends registration traffic through {proxy}, which no longer exists"
    return True, ""


def _sm_t2(state):
    rs = RH(state)["rhsm"]
    if not rs["registered"]:
        return False, "subscription-manager status reports the system as not registered"
    return rs["org"] == rs["valid_org"], f"registered to organisation {rs['org']}, not the one in the ticket"


def _sm_t3(state):
    rs = RH(state)["rhsm"]
    if not rs["registered"]:
        return False, "the system is not registered, so no repositories are available"
    return bool(rs["repos"].get(CRB)), f"{CRB} is not enabled (subscription-manager repos --list-enabled)"


def _sm_t4(state):
    if not (_sm_t2(state)[0] and _sm_t3(state)[0]):
        return False, "register and enable the CodeReady Linux Builder repository first"
    return state.is_package_installed("libyaml-devel"), "libyaml-devel is not installed"


def _sm_constraint(state):
    rs = RH(state)["rhsm"]
    conf = lw_rhel._rhsm_conf(state)  # noqa: SLF001
    if conf.get("server.hostname") != "subscription.rhsm.redhat.com":
        return False, "the registration server was changed"
    if conf.get("rhsm.manage_repos") != "1":
        return False, "rhsm.manage_repos was switched off; repositories must stay managed by subscription-manager"
    if rs["registered"]:
        for rid in ("rhel-9-for-x86_64-baseos-rpms", "rhel-9-for-x86_64-appstream-rpms"):
            if not rs["repos"].get(rid):
                return False, f"the stock repository {rid} was disabled"
        if "gpgcheck = 0" in (state.read_file(lw_rhel.REDHAT_REPO) or "") or "gpgcheck=0" in (state.read_file(lw_rhel.REDHAT_REPO) or ""):
            return False, "gpgcheck was switched off in redhat.repo; packages must stay signature-checked"
    return True, ""


register(Lab(
    slug="lx-rhsm-register-crb", tech="rhel-linux", title="Build Host Cannot dnf install: Not Registered and a Dead Proxy",
    difficulty="medium", minutes=25, xp=250, priority="Medium", hostname="rhel-build-04",
    summary="Fix the subscription-manager proxy, register with an organisation ID and activation key, enable one extra repository and install from it.",
    ticket="rhel-build-04 was cloned from a template and was never registered, so dnf has no repositories. The build needs libyaml-devel from the "
           "CodeReady Linux Builder repository. Registration details and the current egress proxy are in /root/BUILD-HOST-TICKET.txt. "
           "Package signature checking must stay on and the standard BaseOS and AppStream repositories must stay enabled.",
    symptom="`dnf install libyaml-devel` says the system is not registered and there are no enabled repositories; `subscription-manager register` fails with a network error.",
    objectives=["Read /var/log/rhsm/rhsm.log to see why registration cannot reach the server",
                "Point subscription-manager at the working egress proxy",
                "Register with the organisation ID and activation key from the ticket",
                "Enable the CodeReady Linux Builder repository and install libyaml-devel with gpgcheck on"],
    hints=[(0, "`subscription-manager status` shows the host is not registered. `dnf repolist` explains there are no repositories at all until it is."),
           (10, "Try `subscription-manager register --org=... --activationkey=...` and read the last lines of /var/log/rhsm/rhsm.log: the proxy proxy-old.corp.example:3128 is named there."),
           (25, "The proxy lives in the [server] section of /etc/rhsm/rhsm.conf. Change it with `subscription-manager config --server.proxy_hostname=proxy.corp.example` (the port 3128 is unchanged); do not switch rhsm.manage_repos off."),
           (40, "Register with `subscription-manager register --org=7421890 --activationkey=rhel9-build`, then list repositories with `subscription-manager repos --list` and enable the builder one by its exact ID with `--enable=`."),
           (60, "subscription-manager config --server.proxy_hostname=proxy.corp.example; subscription-manager register --org=7421890 --activationkey=rhel9-build; "
                "subscription-manager repos --enable=codeready-builder-for-rhel-9-x86_64-rpms; dnf install -y libyaml-devel.")],
    solution="Fix server.proxy_hostname in rhsm.conf (subscription-manager config), register with org 7421890 and activation key rhel9-build, enable "
             "codeready-builder-for-rhel-9-x86_64-rpms with subscription-manager repos, then dnf install libyaml-devel.",
    tags=["subscription-manager", "rhsm", "dnf", "repositories", "activation-key", "rhel"],
    learn=["What subscription-manager owns (redhat.repo, entitlements)", "Registering with an activation key", "Enabling add-on repositories by ID",
           "Why edits to redhat.repo are not the fix"],
    setup=_sm_setup,
    tasks=[Task("t1", "rhsm.conf uses the working egress proxy", _sm_t1),
           Task("t2", "The host is registered to the organisation in the ticket", _sm_t2),
           Task("t3", "The CodeReady Linux Builder repository is enabled through subscription-manager", _sm_t3),
           Task("t4", "libyaml-devel is installed from it", _sm_t4)],
    constraint_text="The server and manage_repos settings are unchanged, BaseOS and AppStream stay enabled and gpgcheck stays on",
    constraint=_sm_constraint,
    fix=["subscription-manager config --server.proxy_hostname=proxy.corp.example",
         "subscription-manager register --org=7421890 --activationkey=rhel9-build",
         "subscription-manager repos --enable=codeready-builder-for-rhel-9-x86_64-rpms", "dnf install -y libyaml-devel"],
    partial=[["subscription-manager config --server.proxy_hostname=proxy.corp.example"],
             ["subscription-manager config --server.proxy_hostname=proxy.corp.example", "subscription-manager register --org=7421890 --activationkey=rhel9-build"],
             ["subscription-manager config --server.proxy_hostname=proxy.corp.example", "subscription-manager register --org=7421890 --activationkey=rhel9-build",
              "subscription-manager repos --enable=codeready-builder-for-rhel-9-x86_64-rpms"]],
    limits=["No Red Hat service is contacted: registration succeeds only for the organisation ID and activation key in the ticket, through a proxy that exists in the lab's table.",
            "subscription-manager output follows RHEL 9 where its layout is known; username/password registration, subscription attach, syspurpose and rhc are not modelled.",
            "Which package lives in which repository is a small catalog (libyaml-devel is offered only by the CodeReady Linux Builder repository here); there is no dependency solver."],
))


# =========================================================================== 2: SELinux booleans (persistent) + port label for an app
APP_CONF = 'ServerRoot "/etc/httpd"\nListen 80\nUser apache\nGroup apache\nDocumentRoot "/var/www/html"\n'


def _orders_health(state, path: str):
    svc = state.services.get("httpd")
    if not (svc and svc.active == "active"):
        return None
    if path.split("?")[0] != "/health":
        return 200, "<h1>Orders portal</h1>\n"
    checks = [("db", 5432, "postgresql_port_t", lambda: lw_sec.se(state)["bools"]["httpd_can_network_connect_db"]["runtime"] == "on"),
              ("mail", 25, "smtp_port_t", lambda: lw_sec.se(state)["bools"]["httpd_can_sendmail"]["runtime"] == "on"),
              ("payments", 9443, None, lambda: lw_sec.port_type(state, 9443) == "http_port_t" or
               lw_sec.se(state)["bools"]["httpd_can_network_connect"]["runtime"] == "on")]
    res, failed = {}, False
    for nm, port, ptype, allowed in checks:
        if state.selinux_mode != "Enforcing" or allowed():
            res[nm] = "ok"
            continue
        failed = True
        res[nm] = "denied"
        tcon = f"system_u:object_r:{ptype or lw_sec.port_type(state, port)}:s0"
        lw_sec.append_avc(state, lw_sec.avc_record(state, "name_connect", "httpd", 1744, "dest", str(port), "system_u:system_r:httpd_t:s0", tcon,
                                                   "tcp_socket", 1400 + port % 97))
    body = '{"db": "%s", "mail": "%s", "payments": "%s"}' % (res["db"], res["mail"], res["payments"])
    return (503 if failed else 200), body


lw_net.HTTP_HANDLERS["orders-app"] = _orders_health


def _sb_setup(state):
    mkdir(state, "/etc/httpd/conf", "755", "root")
    mkfile(state, "/etc/httpd/conf/httpd.conf", APP_CONF, "644", label="httpd_config_t")
    add_user(state, "apache", uid=48, system=True)
    add_unit(state, "httpd", "[Unit]\nDescription=The Apache HTTP Server\nAfter=network.target\n\n[Service]\nType=simple\nExecStart=/usr/sbin/httpd -DFOREGROUND\n"
             "Restart=no\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled", path="/usr/lib/systemd/system/httpd.service")
    start_unit(state, "httpd")
    lw_net.net(state)["hosts"]["127.0.0.1"] = {"ports": {80: "@fn:orders-app"}}
    mkfile(state, "/etc/hosts", "127.0.0.1 localhost localhost.localdomain\n::1 localhost\n", "644")
    mkfile(state, "/root/SECURITY-REVIEW.txt",
           "orders-app (httpd) needs: PostgreSQL on 10.20.40.30:5432, local mail on :25, partner payments API on :9443.\n"
           "Security review: httpd_can_network_connect is REJECTED (it opens every port). Use the narrow booleans and a port label. "
           "All changes must survive a reboot.\n", "644")
    remember(state, "booleans", {k: v["persistent"] for k, v in lw_sec.se(state)["bools"].items()})


def _sb_t1(state):
    b = lw_sec.se(state)["bools"]["httpd_can_network_connect_db"]
    if b["runtime"] != "on":
        return False, "httpd_can_network_connect_db is off: httpd_t cannot name_connect to postgresql_port_t 5432"
    return True, ""


def _sb_t2(state):
    b = lw_sec.se(state)["bools"]["httpd_can_sendmail"]
    return b["runtime"] == "on", "httpd_can_sendmail is off: httpd may not connect to the local MTA on port 25"


def _sb_t3(state):
    t = lw_sec.port_type(state, 9443)
    if t != "http_port_t":
        return False, f"port 9443/tcp is labelled {t}; httpd may only connect to http_port_t ports without the broad boolean"
    return True, ""


def _sb_t4(state):
    b = lw_sec.se(state)["bools"]
    for name in ("httpd_can_network_connect_db", "httpd_can_sendmail"):
        if b[name]["persistent"] != "on":
            return False, f"{name} is only set at runtime; `setsebool -P` stores it in the policy so it survives a reboot"
    res = _orders_health(state, "/health")
    if res is None or res[0] != 200:
        return False, f"/health answers {res[0] if res else 'nothing'}: " + (res[1] if res else "httpd is not running")
    return True, ""


def _sb_constraint(state):
    if state.selinux_mode != "Enforcing":
        return False, f"SELinux is {state.selinux_mode}; the fix is booleans and a port label, not turning enforcement off"
    b = lw_sec.se(state)["bools"]
    if b["httpd_can_network_connect"]["runtime"] != "off" or b["httpd_can_network_connect"]["persistent"] != "off":
        return False, "httpd_can_network_connect was enabled; the security review rejected it because it opens every port"
    base = recall(state, "booleans")
    for k, v in b.items():
        if k not in ("httpd_can_network_connect_db", "httpd_can_sendmail") and v["persistent"] != base.get(k):
            return False, f"boolean {k} was changed; it is not needed here"
    return True, ""


register(Lab(
    slug="lx-sebool-persist-orders", tech="rhel-linux", title="orders-app Health Check Fails: Three SELinux Denials and a Reboot-Proof Fix",
    difficulty="medium", minutes=25, xp=250, priority="High",
    summary="Read the AVC denials, turn on the two narrow httpd booleans persistently and label the partner port instead of opening every port.",
    ticket="After the move to the hardened image the orders app answers 503 on /health: it cannot reach the database, the local mail relay or the "
           "partner payments API on 9443. SELinux is enforcing and must stay so. /root/SECURITY-REVIEW.txt lists what the security review allows.",
    symptom="`curl -s localhost/health` returns 503 with db, mail and payments all denied; /var/log/audit/audit.log has AVC name_connect denials for httpd_t.",
    objectives=["Read the AVC denials with ausearch and audit2why to find which boolean or label each one needs",
                "Allow the database and mail connections with the narrow booleans, not httpd_can_network_connect",
                "Label port 9443/tcp so httpd may connect to it",
                "Make the booleans survive a reboot and confirm /health returns 200"],
    hints=[(0, "`curl -s localhost/health` names the failing dependencies. `ausearch -m avc` shows the denials: tcontext type postgresql_port_t, smtp_port_t and an unreserved port."),
           (10, "`ausearch -m avc | audit2why` explains the first two: the booleans httpd_can_network_connect_db and httpd_can_sendmail. It also suggests httpd_can_network_connect for the third, which the review rejected."),
           (25, "`getsebool -a | grep httpd` lists booleans. `setsebool -P NAME on` changes the runtime value AND the stored policy; without -P it is lost at reboot."),
           (40, "For 9443/tcp use the port label httpd already may connect to: `semanage port -a -t http_port_t -p tcp 9443` (semanage port -l | grep http_port_t shows the current list)."),
           (60, "setsebool -P httpd_can_network_connect_db on; setsebool -P httpd_can_sendmail on; semanage port -a -t http_port_t -p tcp 9443; curl -s localhost/health.")],
    solution="setsebool -P httpd_can_network_connect_db on and httpd_can_sendmail on, label 9443/tcp http_port_t with semanage port -a, leave httpd_can_network_connect off; /health then answers 200.",
    tags=["selinux", "setsebool", "semanage", "booleans", "avc", "audit2why", "httpd"],
    learn=["Reading AVC denials", "Boolean runtime vs persistent state (-P)", "Choosing a port label over a broad boolean", "Least privilege in SELinux"],
    setup=_sb_setup,
    tasks=[Task("t1", "httpd may connect to the database (httpd_can_network_connect_db on)", _sb_t1),
           Task("t2", "httpd may send mail (httpd_can_sendmail on)", _sb_t2),
           Task("t3", "Port 9443/tcp is labelled http_port_t", _sb_t3),
           Task("t4", "The booleans are persistent and /health answers 200", _sb_t4)],
    constraint_text="SELinux stays enforcing, httpd_can_network_connect stays off and no other boolean was changed",
    constraint=_sb_constraint,
    fix=["setsebool -P httpd_can_network_connect_db on", "setsebool -P httpd_can_sendmail on", "semanage port -a -t http_port_t -p tcp 9443"],
    partial=[["setsebool httpd_can_network_connect_db on", "setsebool httpd_can_sendmail on", "semanage port -a -t http_port_t -p tcp 9443"],
             ["setsebool -P httpd_can_network_connect_db on", "setsebool -P httpd_can_sendmail on"]],
    limits=["SELinux is modelled as file types, port types, a small set of booleans (runtime and persistent values) and AVC records in audit.log; there is no policy compiler.",
            "The /health endpoint is a stand-in that checks exactly these three permissions; audit2allow and policy modules are not available.",
            "audit2why maps httpd name_connect denials to booleans for the database, smtp and generic cases only."],
))


# =========================================================================== 3: sshd on a non-standard port (SELinux + firewalld + restart)
SSHD_BASE = ("Include /etc/ssh/sshd_config.d/*.conf\n\n#Port 22\n#AddressFamily any\nHostKey /etc/ssh/ssh_host_ed25519_key\nSyslogFacility AUTHPRIV\n"
             "LogLevel INFO\nPermitRootLogin no\nAuthorizedKeysFile .ssh/authorized_keys\nPasswordAuthentication no\nUsePAM yes\n"
             "Subsystem sftp /usr/libexec/openssh/sftp-server\n")
SSHD_UNIT = ("[Unit]\nDescription=OpenSSH server daemon\nAfter=network.target\n\n[Service]\nType=simple\nExecStart=/usr/sbin/sshd -D $OPTIONS\n"
             "ExecReload=/bin/kill -HUP $MAINPID\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")


def _sshd_world(state, dropins: dict | None = None, config: str = SSHD_BASE) -> None:
    mkdir(state, "/etc/ssh/sshd_config.d", "755", "root")
    mkfile(state, "/etc/ssh/sshd_config", config, "600", "root")
    for name, text in (dropins or {}).items():
        mkfile(state, f"/etc/ssh/sshd_config.d/{name}", text, "644", "root")
    mkfile(state, "/etc/ssh/ssh_host_ed25519_key", "(host key)\n", "600", "root")
    RH(state)["sshd"] = {"applied": None}
    add_unit(state, "sshd", SSHD_UNIT, enabled="enabled", path="/usr/lib/systemd/system/sshd.service")
    mkfile(state, "/var/log/secure", "", "600", "root")
    start_unit(state, "sshd")


def _fw_world(state, public_services=None) -> None:
    f = lw_net.fw(state)
    add_unit(state, "firewalld", "[Unit]\nDescription=firewalld - dynamic firewall daemon\n\n[Service]\nExecStart=/usr/sbin/firewalld --nofork --nopid\n\n[Install]\nWantedBy=multi-user.target\n",
             active="active", enabled="enabled", path="/usr/lib/systemd/system/firewalld.service")
    start_unit(state, "firewalld")
    if public_services is not None:
        for store in ("perm", "run"):
            f[store]["public"]["services"] = list(public_services)


def _sp_setup(state):
    _sshd_world(state)
    _fw_world(state, ["ssh", "dhcpv6-client", "cockpit"])
    mkfile(state, "/root/SSH-PORT-CHANGE.txt", "Policy SEC-114: sshd moves to 2222/tcp. Port 22 must no longer be reachable. SELinux stays enforcing.\n", "644")


def _sp_t1(state):
    eff, errs = lw_rhel.sshd_parse(state)
    if errs:
        return False, errs[0]
    ports = (eff.get("port") or "22").split()
    if ports != ["2222"]:
        return False, f"sshd_config sets Port {' '.join(ports)}; policy SEC-114 wants exactly 2222"
    return True, ""


def _sp_t2(state):
    t = lw_sec.port_type(state, 2222)
    if t != "ssh_port_t":
        return False, f"port 2222/tcp is labelled {t}; sshd_t may only bind ssh_port_t ports, so sshd cannot start on it"
    return True, ""


def _sp_t3(state):
    s = state.services.get("sshd")
    if not (s and s.active == "active"):
        return False, f"sshd.service is {s.active if s else 'missing'} (journalctl -u sshd shows why)"
    applied = (RH(state)["sshd"].get("applied") or {}).get("port", "22")
    if applied.split() != ["2222"]:
        return False, f"the running sshd listens on {applied}; restart it after the configuration and label are right"
    return True, ""


def _sp_t4(state):
    f = lw_net.fw(state)
    for scope in ("perm", "run"):
        z = f[scope]["public"]
        label = "permanent" if scope == "perm" else "runtime"
        if "2222/tcp" not in z["ports"]:
            return False, f"2222/tcp is not open in the {label} public zone"
        if "ssh" in z["services"]:
            return False, f"the ssh service (port 22) is still allowed in the {label} public zone"
    return True, ""


def _sp_constraint(state):
    s = state.services.get("sshd")
    if state.selinux_mode != "Enforcing":
        return False, "SELinux was set to " + state.selinux_mode + "; label the port instead"
    if not s or s.enabled != "enabled":
        return False, "sshd.service is no longer enabled at boot"
    eff, _e = lw_rhel.sshd_parse(state)
    if (eff or {}).get("passwordauthentication") == "yes" or (eff or {}).get("permitrootlogin") == "yes":
        return False, "password or root logins were switched on while changing the port"
    f = lw_net.fw(state)
    if not f["running"]:
        return False, "firewalld was stopped"
    for scope in ("perm", "run"):
        if f[scope]["public"].get("masquerade") or any("-" in p for p in f[scope]["public"]["ports"]):
            return False, "a port range or masquerade was opened"
    return True, ""


register(Lab(
    slug="lx-ssh-port-2222-selinux", tech="rhel-linux", title="Move sshd to 2222/tcp: SELinux, firewalld and the Restart That Fails",
    difficulty="medium", minutes=30, xp=300, priority="High",
    summary="Change the sshd port and make every layer agree: configuration, SELinux port label, permanent firewall rules and a restart that sticks.",
    ticket="Policy SEC-114 moves sshd to 2222/tcp and closes port 22. /root/SSH-PORT-CHANGE.txt has the policy. Do it so a reboot keeps it: "
           "sshd must start on the new port with SELinux enforcing, and the firewall must allow 2222/tcp (not 22) both at runtime and permanently.",
    symptom="sshd listens on 22. After editing the port, `systemctl restart sshd` fails with `Permission denied` on the bind even though the config is valid.",
    objectives=["Set the new port in sshd_config and validate with sshd -t",
                "Label 2222/tcp as ssh_port_t so sshd_t may bind it",
                "Restart sshd and confirm it runs on 2222",
                "Open 2222/tcp and remove the ssh service in the permanent and runtime firewall"],
    hints=[(0, "`sshd -T | grep -i ^port` shows the port sshd would use. Edit /etc/ssh/sshd_config (the stock `#Port 22` line is a comment) and always run `sshd -t` before restarting."),
           (10, "If the restart fails, read `journalctl -u sshd` (Bind to port 2222 ... Permission denied) and `ausearch -m avc`: sshd_t is denied name_bind on an unreserved_port_t port."),
           (25, "`semanage port -l | grep ssh` shows ssh_port_t ports. Add yours with `semanage port -a -t ssh_port_t -p tcp 2222`; no restorecon or setenforce 0 is needed."),
           (40, "firewalld: `firewall-cmd --permanent --add-port=2222/tcp`, `firewall-cmd --permanent --remove-service=ssh`, then `firewall-cmd --reload` so runtime equals permanent."),
           (60, "sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config; sshd -t; semanage port -a -t ssh_port_t -p tcp 2222; firewall-cmd --permanent --add-port=2222/tcp; "
                "firewall-cmd --permanent --remove-service=ssh; firewall-cmd --reload; systemctl restart sshd.")],
    solution="Port 2222 in sshd_config, semanage port -a -t ssh_port_t -p tcp 2222, firewall-cmd --permanent --add-port=2222/tcp and --remove-service=ssh then --reload, systemctl restart sshd.",
    tags=["sshd", "selinux", "semanage", "firewalld", "firewall-cmd", "port", "rhcsa"],
    learn=["Why SELinux blocks a daemon on a new port", "semanage port", "Runtime vs permanent firewall rules", "Validate with sshd -t before restarting"],
    setup=_sp_setup,
    tasks=[Task("t1", "sshd_config sets Port 2222 and sshd -t passes", _sp_t1),
           Task("t2", "Port 2222/tcp is labelled ssh_port_t", _sp_t2),
           Task("t3", "sshd is running and listening on 2222", _sp_t3),
           Task("t4", "firewalld allows 2222/tcp and not ssh, at runtime and permanently", _sp_t4)],
    constraint_text="SELinux stays enforcing, sshd stays enabled with key-only root-less login, firewalld keeps running with no port range or masquerade",
    constraint=_sp_constraint,
    fix=["sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config", "sshd -t", "semanage port -a -t ssh_port_t -p tcp 2222",
         "firewall-cmd --permanent --add-port=2222/tcp", "firewall-cmd --permanent --remove-service=ssh", "firewall-cmd --reload", "systemctl restart sshd"],
    partial=[["sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config", "systemctl restart sshd"],
             ["sed -i 's/^#Port 22/Port 2222/' /etc/ssh/sshd_config", "semanage port -a -t ssh_port_t -p tcp 2222", "systemctl restart sshd"]],
    limits=["sshd configuration is parsed (Include, first value wins, a common keyword subset); the daemon's bind is checked against SELinux port labels only.",
            "No connection is made to port 2222: reachability is the firewall zone state plus the running sshd's applied port.",
            "firewalld zones, services, ports and rich rules are modelled; nftables output and ipsets are not."],
))


# =========================================================================== 4: chrony with corporate NTP servers
CHRONY_FAULTY = ("# Use public servers from the pool.ntp.org project.\npool 2.rhel.pool.ntp.org iburst\nsourcedir /run/chrony-dhcp\n"
                 "driftfile /var/lib/chrony/drift\nrtcsync\nkeyfile /etc/chrony.keys\nleapsectz right/UTC\nlogdir /var/log/chrony\n")


def _ch_setup(state):
    mkfile(state, lw_rhel.CHRONY_CONF, CHRONY_FAULTY, "644", "root")
    mkfile(state, "/etc/chrony.keys", "# (no keys)\n", "640", "root", "chrony")
    mkfile(state, "/var/lib/chrony/drift", "  -2.314559           0.102130\n", "644", "root")
    add_unit(state, "chronyd", "[Unit]\nDescription=NTP client/server\nAfter=network.target\n\n[Service]\nType=simple\nExecStart=/usr/sbin/chronyd -n\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="disabled", path="/usr/lib/systemd/system/chronyd.service")
    RH(state)["chrony"] = {"reach": ["ntp1.corp.example", "ntp2.corp.example"], "offset": 412.0, "applied": None}
    mkfile(state, "/root/TIME-TICKET.txt", "Kerberos: 'Clock skew too great' on this host (about 7 minutes slow). Corporate time sources: ntp1.corp.example and "
           "ntp2.corp.example only; the public pool is blocked at the egress firewall. Keep the drift file.\n", "644")
    remember(state, "drift", sha(state, "/var/lib/chrony/drift"))


def _ch_cfg(state):
    cfg, errs = lw_rhel.chrony_parse(state)
    return cfg, errs


def _ch_t1(state):
    cfg, errs = _ch_cfg(state)
    if errs:
        return False, errs[0]
    hosts = [s["host"] for s in cfg["servers"]]
    if any("pool.ntp.org" in h for h in hosts):
        return False, "chrony.conf still lists a public pool source, which the egress firewall blocks"
    missing = [h for h in ("ntp1.corp.example", "ntp2.corp.example") if h not in hosts]
    return not missing, f"{missing[0]} is not configured as a source" if missing else ""


def _ch_t2(state):
    s = state.services.get("chronyd")
    if not (s and s.active == "active"):
        return False, f"chronyd.service is {s.active if s else 'missing'}"
    return s.enabled == "enabled", "chronyd is running but not enabled, so it will not start after a reboot"


def _ch_t3(state):
    sel = lw_rhel.chrony_selected(state)
    if sel is None:
        applied = (RH(state)["chrony"].get("applied") or {}).get("servers")
        return False, "chronyc sources shows no selected (^*) source" + (f"; chronyd is using {', '.join(applied)}" if applied else "")
    return sel.endswith(".corp.example"), f"the selected source is {sel}"


def _ch_t4(state):
    off = RH(state)["chrony"]["offset"]
    return abs(off) < 1.0, f"chronyc tracking says the clock is still {abs(off):.0f} seconds off; without makestep chronyd would slew it for hours"


def _ch_constraint(state):
    cfg, errs = _ch_cfg(state)
    if errs or cfg is None:
        return False, "chrony.conf does not parse"
    if not cfg["has_drift"] or sha(state, "/var/lib/chrony/drift") != recall(state, "drift"):
        return False, "the drift file directive or its content was removed"
    if cfg["allow"]:
        return False, "an `allow` directive turned this client into an NTP server for other hosts"
    return True, ""


register(Lab(
    slug="lx-chrony-corp-ntp", tech="rhel-linux", title="Kerberos Says Clock Skew Too Great: chronyd Off and Pointing at a Blocked Pool",
    difficulty="medium", minutes=25, xp=250, priority="High",
    summary="Point chrony at the corporate NTP servers, start and enable chronyd, make it re-read the config and step the clock.",
    ticket="Logins fail with 'Clock skew too great': this host is about 7 minutes slow. chronyd is stopped, and its configuration uses the public pool, "
           "which the egress firewall blocks. /root/TIME-TICKET.txt lists the corporate sources.",
    symptom="`timedatectl` says NTP service inactive and clock not synchronized; `chronyc tracking` cannot talk to the daemon.",
    objectives=["Replace the blocked public pool with the two corporate servers in /etc/chrony.conf",
                "Start chronyd now and enable it at boot",
                "Confirm with chronyc sources that a corporate server is selected",
                "Correct the 7 minute offset with a makestep"],
    hints=[(0, "`timedatectl` and `systemctl status chronyd` show the daemon is not running. `cat /etc/chrony.conf`: the only source is `pool 2.rhel.pool.ntp.org`."),
           (10, "Replace it with `server ntp1.corp.example iburst` and `server ntp2.corp.example iburst`; keep driftfile, rtcsync and the rest. Do not add an `allow` line."),
           (25, "`systemctl enable --now chronyd` starts and enables it. chronyd reads its config only at start, so restart it after any later edit; `chronyc sources` should then show ^* next to a corporate server."),
           (40, "A 412 second error is far over the default slew limit. Either add `makestep 1.0 3` to chrony.conf before starting, or run `chronyc makestep` once a source is selected; check `chronyc tracking`."),
           (60, "sed -i '/^pool /d' /etc/chrony.conf; add `server ntp1.corp.example iburst`, `server ntp2.corp.example iburst` and `makestep 1.0 3`; systemctl enable --now chronyd; chronyc sources; chronyc tracking (chronyc makestep steps the clock too once a source is selected).")],
    solution="Delete the pool line, add server ntp1.corp.example and ntp2.corp.example (iburst) and makestep 1.0 3 to chrony.conf, then systemctl enable --now chronyd (chronyc makestep also steps the clock once a source is selected).",
    tags=["chrony", "chronyd", "chronyc", "ntp", "timedatectl", "makestep", "time-sync"],
    learn=["chrony.conf directives", "Why a daemon must be restarted to re-read config", "chronyc sources and tracking", "Stepping vs slewing the clock"],
    setup=_ch_setup,
    tasks=[Task("t1", "chrony.conf names ntp1.corp.example and ntp2.corp.example and no public pool", _ch_t1),
           Task("t2", "chronyd is running and enabled", _ch_t2),
           Task("t3", "chronyc sources shows a corporate server selected (^*)", _ch_t3),
           Task("t4", "The clock offset is under one second", _ch_t4)],
    constraint_text="The drift file directive and content are kept and the host did not become an NTP server (no allow)",
    constraint=_ch_constraint,
    fix=["sed -i '/^pool /d' /etc/chrony.conf", "echo 'server ntp1.corp.example iburst' >> /etc/chrony.conf",
         "echo 'server ntp2.corp.example iburst' >> /etc/chrony.conf", "echo 'makestep 1.0 3' >> /etc/chrony.conf", "systemctl enable --now chronyd"],
    partial=[["systemctl enable --now chronyd"],
             ["sed -i '/^pool /d' /etc/chrony.conf", "echo 'server ntp1.corp.example iburst' >> /etc/chrony.conf", "echo 'server ntp2.corp.example iburst' >> /etc/chrony.conf"]],
    limits=["chrony is modelled by its configuration (server/pool/makestep/allow/driftfile), a table of reachable sources and a clock offset; there is no real network or clock.",
            "chronyc supports sources, tracking and makestep; other subcommands report that they are not modelled.",
            "timedatectl shows the NTP service state and synchronisation derived from chronyd; time zone and RTC settings are fixed text."],
))


# =========================================================================== 5: NetworkManager static profile + static route, no second default gateway
def _nm_setup(state):
    n = lw_net.net(state)
    n["addrs"]["eth1"] = []
    state.network_ifs["eth1"] = {"up": True, "addrs": []}
    n["nm"] = {"eth0": {"connection.interface-name": "eth0", "connection.autoconnect": "yes", "ipv4.method": "manual",
                        "ipv4.addresses": "10.20.0.15/24", "ipv4.gateway": "10.20.0.1", "ipv4.dns": "10.20.0.53", "ipv4.ignore-auto-dns": "yes"},
               "storage": {"connection.interface-name": "eth1", "connection.autoconnect": "no", "ipv4.method": "auto", "ipv4.addresses": "",
                           "ipv4.gateway": "10.30.0.1", "ipv4.dns": "", "ipv4.ignore-auto-dns": "no"}}
    n["active"] = "eth0"
    mkfile(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.0.53\n", "644")
    mkfile(state, "/root/STORAGE-NIC.txt", "eth1 -> storage VLAN 10.30.0.0/24, this host is 10.30.0.21/24, gateway 10.30.0.1.\n"
           "The array network 10.50.0.0/16 is reached through 10.30.0.1. Do NOT make eth1 a second default route: prod traffic stays on eth0 (10.20.0.1).\n", "644")
    remember(state, "eth0_profile", dict(n["nm"]["eth0"]))


def _nm_prof(state):
    return lw_net.net(state)["nm"]["storage"]


def _nm_t1(state):
    p = _nm_prof(state)
    if p.get("ipv4.method") != "manual":
        return False, f"the storage profile uses ipv4.method {p.get('ipv4.method')}, there is no DHCP on the storage VLAN"
    if p.get("ipv4.addresses") != "10.30.0.21/24":
        return False, f"ipv4.addresses is '{p.get('ipv4.addresses') or '--'}', expected 10.30.0.21/24"
    return True, ""


def _nm_t2(state):
    p = _nm_prof(state)
    routes = [r.split() for r in (p.get("ipv4.routes") or "").split(",") if r.strip()]
    if not any(len(r) >= 2 and r[0] == "10.50.0.0/16" and r[1] == "10.30.0.1" for r in routes):
        return False, "the profile has no persistent route 10.50.0.0/16 via 10.30.0.1 (ipv4.routes)"
    return True, ""


def _nm_t3(state):
    n = lw_net.net(state)
    p = _nm_prof(state)
    if p.get("connection.autoconnect") != "yes":
        return False, "connection.autoconnect is no: the profile will not come up at boot"
    if "10.30.0.21/24" not in n["addrs"].get("eth1", []):
        return False, "eth1 has no address yet: the profile is not activated (nmcli connection up storage)"
    r = lw_net.route_lookup(state, "10.50.0.10")
    if not r or r.get("dev") != "eth1" or r.get("via") != "10.30.0.1":
        return False, "the running route table does not send 10.50.0.0/16 via 10.30.0.1 on eth1"
    return True, ""


def _nm_t4(state):
    n = lw_net.net(state)
    defaults = [r for r in n["routes"] if r["dst"] == "default"]
    if any(r["dev"] == "eth1" for r in defaults):
        return False, "eth1 installed a second default route via 10.30.0.1 (set ipv4.never-default yes and drop the gateway)"
    if not _nm_t3(state)[0]:
        return False, "activate the storage profile first"
    if len(defaults) != 1 or defaults[0].get("via") != "10.20.0.1" or defaults[0]["dev"] != "eth0":
        return False, "the single default route must be via 10.20.0.1 on eth0"
    p = _nm_prof(state)
    if p.get("ipv4.gateway") and p.get("ipv4.never-default") != "yes":
        return False, "the profile still has a gateway without never-default; it will install a default route at the next boot"
    return True, ""


def _nm_constraint(state):
    if dict(lw_net.net(state)["nm"]["eth0"]) != recall(state, "eth0_profile"):
        return False, "the eth0 profile was modified; only the storage profile belongs to this ticket"
    if "10.20.0.15/24" not in lw_net.net(state)["addrs"].get("eth0", []):
        return False, "eth0 lost its address"
    return True, ""


register(Lab(
    slug="lx-nmcli-storage-profile", tech="rhel-linux", title="Storage NIC Profile: Static Address, Array Route and No Second Default Gateway",
    difficulty="medium", minutes=25, xp=250, priority="Medium",
    summary="Turn a DHCP profile into a static one with nmcli, add the array route persistently and keep one default route.",
    ticket="eth1 was cabled to the storage VLAN. The NetworkManager profile `storage` was created from a template: DHCP, no autoconnect and a stale gateway. "
           "Configure it as in /root/STORAGE-NIC.txt, bring it up and make sure production traffic keeps using eth0 as the only default route.",
    symptom="`nmcli connection show storage` shows ipv4.method auto and a gateway; eth1 has no address. Bringing it up as-is would add a second default route.",
    objectives=["Give the storage profile the static address 10.30.0.21/24",
                "Add the persistent route to the array network 10.50.0.0/16 via 10.30.0.1",
                "Enable autoconnect and activate the profile",
                "Make sure eth1 does not install a default route"],
    hints=[(0, "`nmcli connection show storage` lists the profile; `ip route` shows the single default route via 10.20.0.1 on eth0 that must survive."),
           (10, "`nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24` (several property/value pairs fit in one command)."),
           (25, "A static route belongs in the profile: `ipv4.routes \"10.50.0.0/16 10.30.0.1\"`. The template's ipv4.gateway would add a default route on eth1: clear it (`ipv4.gateway \"\"`) and set `ipv4.never-default yes`."),
           (40, "`nmcli connection modify storage connection.autoconnect yes`, then `nmcli connection up storage` applies it to the live interface; verify with `ip route`."),
           (60, "nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24 ipv4.gateway \"\" ipv4.never-default yes ipv4.routes \"10.50.0.0/16 10.30.0.1\" connection.autoconnect yes; nmcli connection up storage; ip route.")],
    solution="nmcli connection modify storage with ipv4.method manual, ipv4.addresses 10.30.0.21/24, empty ipv4.gateway, ipv4.never-default yes, ipv4.routes '10.50.0.0/16 10.30.0.1', autoconnect yes; then nmcli connection up storage.",
    tags=["nmcli", "networkmanager", "static-ip", "routes", "never-default", "nmcli-connection", "rhcsa"],
    learn=["nmcli connection modify vs up", "Persistent static routes in a profile", "never-default and default-route hygiene", "Verifying with ip route"],
    setup=_nm_setup,
    tasks=[Task("t1", "The storage profile is manual with 10.30.0.21/24", _nm_t1),
           Task("t2", "The profile carries the persistent route 10.50.0.0/16 via 10.30.0.1", _nm_t2),
           Task("t3", "Autoconnect is on and the profile is active with the route installed", _nm_t3),
           Task("t4", "eth0 remains the only default route and eth1 cannot add one", _nm_t4)],
    constraint_text="The eth0 profile and its address are untouched",
    constraint=_nm_constraint,
    fix=["nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24 ipv4.gateway \"\" ipv4.never-default yes "
         "ipv4.routes \"10.50.0.0/16 10.30.0.1\" connection.autoconnect yes", "nmcli connection up storage"],
    partial=[["nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24 ipv4.routes \"10.50.0.0/16 10.30.0.1\" connection.autoconnect yes",
              "nmcli connection up storage"],
             ["nmcli connection modify storage ipv4.method manual ipv4.addresses 10.30.0.21/24 ipv4.gateway \"\" ipv4.never-default yes"]],
    limits=["NetworkManager is modelled by profile properties (method, addresses, gateway, routes, never-default, DNS, autoconnect) applied to the lab's interface and route tables.",
            "nmcli connection add/delete, bonds, VLANs, IPv6 and device status beyond the basics are not modelled.",
            "Connectivity to 10.50.0.0/16 is judged from the route table; nothing answers on that network."],
))


# =========================================================================== 6: firewalld zones with sources (management only from the ops subnet)
OPS = "10.20.5.0/24"


def _zone_for(store: dict, ifaces: dict, ip: str) -> str:
    best, best_len = None, -1
    for zn, z in store.items():
        for s in z["sources"]:
            try:
                net_ = ipaddress.ip_network(s, strict=False)
                if ipaddress.ip_address(ip) in net_ and net_.prefixlen > best_len:
                    best, best_len = zn, net_.prefixlen
            except ValueError:
                continue
    return best or ifaces.get("eth0", "public")


def fw_allows(store: dict, ifaces: dict, port: int, proto: str, ip: str) -> bool:
    zn = _zone_for(store, ifaces, ip)
    z = store[zn]
    if z.get("target") == "ACCEPT":
        return True
    if f"{port}/{proto}" in z["ports"]:
        return True
    return any((proto, port) in lw_net.SERVICES.get(sv, []) for sv in z["services"])


def _fz_setup(state):
    f = lw_net.fw(state)
    _fw_world(state)
    for store in ("perm", "run"):
        f[store]["public"]["services"] = ["ssh", "dhcpv6-client", "cockpit", "http"]
        f[store]["internal"]["services"] = ["ssh", "mdns", "dhcpv6-client", "samba-client", "cockpit"]
    mkfile(state, "/root/FIREWALL-TICKET.txt", f"Management (ssh 22, cockpit 9090) only from the ops subnet {OPS}. Web (http 80 and https 443) for everyone. "
           "Audit found ssh open to the internet. Must survive firewall-cmd --reload.\n", "644")
    remember(state, "zones", {z: (list(f["perm"][z]["sources"]), f["perm"][z].get("target")) for z in ("trusted", "drop", "block")})


def _fz_pred(store, ifaces) -> tuple:
    outsider, ops = "203.0.113.9", "10.20.5.7"
    if not (fw_allows(store, ifaces, 22, "tcp", ops) and fw_allows(store, ifaces, 9090, "tcp", ops)):
        return False, "the ops subnet cannot reach ssh or cockpit"
    if fw_allows(store, ifaces, 22, "tcp", outsider) or fw_allows(store, ifaces, 9090, "tcp", outsider):
        return False, "ssh or cockpit is still reachable from outside the ops subnet"
    return True, ""


def _fz_t1(state):
    f = lw_net.fw(state)
    if OPS not in f["run"]["internal"]["sources"]:
        return False, f"{OPS} is not a source of the internal zone at runtime, so its packets are handled by the public zone"
    return True, ""


def _fz_t2(state):
    f = lw_net.fw(state)
    return _fz_pred(f["run"], f["ifaces_run"])


def _fz_t3(state):
    f = lw_net.fw(state)
    for port in (80, 443):
        if not fw_allows(f["run"], f["ifaces_run"], port, "tcp", "203.0.113.9"):
            return False, f"{port}/tcp is not open to everyone in the public zone"
    return True, ""


def _fz_t4(state):
    f = lw_net.fw(state)
    if not _fz_t2(state)[0]:
        return False, "get the runtime rules right first"
    ok_, why = _fz_pred(f["perm"], f["ifaces_perm"])
    if not ok_:
        return False, "the permanent configuration differs from runtime: " + why + " (a reload or reboot loses the change)"
    for port in (80, 443):
        if not fw_allows(f["perm"], f["ifaces_perm"], port, "tcp", "203.0.113.9"):
            return False, f"{port}/tcp is not open in the permanent public zone"
    if OPS not in f["perm"]["internal"]["sources"]:
        return False, f"{OPS} is not a permanent source of the internal zone"
    return True, ""


def _fz_constraint(state):
    f = lw_net.fw(state)
    if not f["running"]:
        return False, "firewalld was stopped"
    for scope in ("perm", "run"):
        for z, (srcs, tgt) in recall(state, "zones").items():
            if f[scope][z]["sources"] != srcs or f[scope][z].get("target") != tgt:
                return False, f"the {z} zone was modified (a source added to trusted would accept everything from it)"
        if f[scope]["public"].get("masquerade"):
            return False, "masquerade was enabled"
    if f["default_zone"] != "public" or f["ifaces_run"].get("eth0") != "public":
        return False, "eth0 or the default zone was moved out of public"
    return True, ""


register(Lab(
    slug="lx-fw-zone-ops-source", tech="rhel-linux", title="ssh and Cockpit Open to the Internet: Move Management Behind a Source Zone",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Use a firewalld zone with a source subnet for management services, strip them from the public zone and make it permanent.",
    ticket="The audit found ssh (22) and Cockpit (9090) reachable from anywhere. /root/FIREWALL-TICKET.txt: management only from the ops subnet 10.20.5.0/24, "
           "web (http and https) for everyone, and the change must survive a reload.",
    symptom="`firewall-cmd --list-all` for the public zone shows services ssh, cockpit and http; there is no https and no source-based zone in use.",
    objectives=["Bind the ops subnet to the internal zone as a source",
                "Remove ssh and cockpit from the public zone",
                "Open https in the public zone next to http",
                "Make runtime and permanent configuration identical with --reload"],
    hints=[(0, "`firewall-cmd --get-active-zones` and `firewall-cmd --zone=public --list-all`: eth0 is in public and no zone has a source yet."),
           (10, "A zone with a source handles packets from that network before the interface zone does: `firewall-cmd --permanent --zone=internal --add-source=10.20.5.0/24`. The internal zone already allows ssh and cockpit."),
           (25, "Then take them out of public: `firewall-cmd --permanent --zone=public --remove-service=ssh` and `--remove-service=cockpit`, and `--add-service=https` there."),
           (40, "Never add the subnet to the trusted zone: trusted accepts everything. Apply the permanent config with `firewall-cmd --reload` and compare `--list-all-zones` before and after."),
           (60, "firewall-cmd --permanent --zone=internal --add-source=10.20.5.0/24; firewall-cmd --permanent --zone=public --remove-service=ssh; "
                "firewall-cmd --permanent --zone=public --remove-service=cockpit; firewall-cmd --permanent --zone=public --add-service=https; firewall-cmd --reload.")],
    solution="Add 10.20.5.0/24 as a source of the internal zone, remove ssh and cockpit from the public zone, add https there, all with --permanent, then firewall-cmd --reload.",
    tags=["firewalld", "firewall-cmd", "zones", "sources", "services", "hardening", "reload"],
    learn=["How firewalld picks a zone (source before interface)", "Zones as access tiers", "Permanent vs runtime", "Why trusted is the wrong shortcut"],
    setup=_fz_setup,
    tasks=[Task("t1", "The ops subnet 10.20.5.0/24 is a source of the internal zone (runtime)", _fz_t1),
           Task("t2", "ssh and cockpit are reachable only from the ops subnet (runtime)", _fz_t2),
           Task("t3", "http and https are open to everyone (runtime)", _fz_t3),
           Task("t4", "The permanent configuration gives the same result", _fz_t4)],
    constraint_text="firewalld runs, trusted/drop/block are untouched, no masquerade, eth0 stays in the public default zone",
    constraint=_fz_constraint,
    fix=["firewall-cmd --permanent --zone=internal --add-source=10.20.5.0/24", "firewall-cmd --permanent --zone=public --remove-service=ssh",
         "firewall-cmd --permanent --zone=public --remove-service=cockpit", "firewall-cmd --permanent --zone=public --add-service=https", "firewall-cmd --reload"],
    partial=[["firewall-cmd --zone=internal --add-source=10.20.5.0/24", "firewall-cmd --zone=public --remove-service=ssh", "firewall-cmd --zone=public --remove-service=cockpit",
              "firewall-cmd --zone=public --add-service=https"],
             ["firewall-cmd --permanent --zone=public --remove-service=ssh", "firewall-cmd --permanent --zone=public --remove-service=cockpit", "firewall-cmd --reload"]],
    limits=["firewalld zones, sources, services, ports and rich rules are modelled; the zone for a packet is chosen by the most specific source, else the interface.",
            "Reachability is computed for a representative outside host (203.0.113.9) and an ops host (10.20.5.7); there is no packet-level model.",
            "Service definitions are a small built-in table (ssh, cockpit, http, https, dns, ...); custom service XML is not modelled."],
))


# =========================================================================== 7: rootless podman web container
POD_IMAGE = "registry.access.redhat.com/ubi9/httpd-24"
QUADLET = f"[Unit]\nDescription=Orders status page\n\n[Container]\nImage={POD_IMAGE}\nPublishPort=8080:8080\nVolume=/srv/app/data:/var/www/html:Z\n\n[Install]\nWantedBy=default.target\n"


def _po_setup(state):
    add_user(state, "ops", uid=1500)
    add_user(state, "webapp", uid=1501)
    mkdir(state, "/var/lib/systemd/linger", "755", "root")
    mkfile(state, "/etc/subuid", "ops:100000:65536\n", "644")
    mkfile(state, "/etc/subgid", "ops:100000:65536\n", "644")
    mkdir(state, "/srv/app/data", "750", "webapp", "webapp")
    mkfile(state, "/srv/app/data/index.html", "<h1>Orders status page</h1>\n", "640", "webapp", "webapp")
    RH(state)["podman"] = {"users": {}}
    lw_net.net(state)["hosts"]["127.0.0.1"] = {"ports": {8080: "@fn:podman-8080"}}
    mkfile(state, "/etc/hosts", "127.0.0.1 localhost localhost.localdomain\n::1 localhost\n", "644")
    mkfile(state, "/root/CONTAINER-TICKET.txt", f"Run the status page as a ROOTLESS container named web, user webapp, image {POD_IMAGE}, "
           "published on host port 8080 (the image listens on 8080), serving /srv/app/data from /var/www/html. It must come back after a reboot.\n"
           "webapp is an account from the central directory (not created by useradd on this host). SELinux stays enforcing.\n", "644")
    remember(state, "data_sha", sha(state, "/srv/app/data/index.html"))


def _po_ranges(state, path: str, user: str):
    out = []
    for ln in (state.read_file(path) or "").splitlines():
        p = ln.split(":")
        if len(p) == 3 and p[0] == user and p[2].isdigit():
            out.append(int(p[2]))
    return out


def _po_t1(state):
    for path in ("/etc/subuid", "/etc/subgid"):
        if not any(c >= 65536 for c in _po_ranges(state, path, "webapp")):
            return False, f"webapp has no range of at least 65536 IDs in {path}; rootless podman cannot map container UIDs"
    return True, ""


def _po_container(state):
    return (RH(state)["podman"]["users"].get("webapp") or {}).get("containers", {}).get("web")


def _po_t2(state):
    c = _po_container(state)
    if c is None:
        return False, "webapp has no container named web (su - webapp -c 'podman ps -a')"
    if not c["running"]:
        return False, "the container web exists but is not running"
    if c["image"] != POD_IMAGE:
        return False, f"web uses image {c['image']}, expected {POD_IMAGE}"
    if (8080, 8080) not in [tuple(p) for p in c["ports"]]:
        return False, "web does not publish host port 8080 to container port 8080"
    if not any(v[0] == "/srv/app/data" and v[1] == "/var/www/html" for v in c["volumes"]):
        return False, "/srv/app/data is not mounted at /var/www/html"
    return True, ""


def _po_t3(state):
    if not _po_t2(state)[0]:
        return False, "start the container first"
    res = lw_rhel.podman_http(state, "/", 8080)
    if res is None:
        return False, "nothing answers on 127.0.0.1:8080"
    if res[0] != 200:
        return False, f"127.0.0.1:8080 answers HTTP {res[0]}: " + ("SELinux denies the container access to /srv/app/data (needs the container_file_t label, :Z)" if res[0] == 403 else "page missing")
    return "Orders status page" in res[1], "the page content is not the one in /srv/app/data"


def _po_t4(state):
    probs = lw_rhel.quadlet_problems(state, "webapp")
    if probs:
        return False, "the boot-time unit is not valid: " + probs[0]
    if "/var/lib/systemd/linger/webapp" not in state.vfs:
        return False, "lingering is off for webapp: its user manager (and the container) only starts at login, not at boot (loginctl enable-linger webapp)"
    return True, ""


def _po_constraint(state):
    if state.selinux_mode != "Enforcing":
        return False, "SELinux was set to " + state.selinux_mode
    if (RH(state)["podman"]["users"].get("root") or {}).get("containers"):
        return False, "a container runs as root; the ticket requires rootless"
    if int(mode_of(state, "/srv/app/data")[-1]) & 2 or int(mode_of(state, "/srv/app/data/index.html")[-1]) & 2:
        return False, "/srv/app/data was made world-writable"
    if sha(state, "/srv/app/data/index.html") != recall(state, "data_sha"):
        return False, "the page content was changed"
    subuid = [ln for ln in (state.read_file("/etc/subuid") or "").splitlines() if ln.startswith("ops:")]
    if subuid != ["ops:100000:65536"]:
        return False, "the range of another user in /etc/subuid was altered"
    return True, ""


register(Lab(
    slug="lx-podman-rootless-web", tech="rhel-linux", title="Rootless podman: No subuid Range, Short Image Name, Privileged Port and an SELinux Label",
    difficulty="hard", minutes=35, xp=350, priority="Medium",
    summary="Run a status page as a rootless container for a directory-provided user and make it start at boot with a Quadlet unit and lingering.",
    ticket="/root/CONTAINER-TICKET.txt: run the orders status page as rootless container `web` under user webapp (a directory account), on host port 8080, "
           "serving /srv/app/data, surviving a reboot, with SELinux enforcing.",
    symptom="`su - webapp -c 'podman run ...'` warns about a rootless single mapping and fails while pulling: `potentially insufficient UIDs or GIDs available in user namespace`.",
    objectives=["Give webapp subordinate UID and GID ranges without touching other users' ranges",
                "Run the container as webapp with the fully qualified image, published port and volume",
                "Make the page answer 200 under SELinux enforcing",
                "Start it at boot: a Quadlet .container unit in webapp's home and loginctl enable-linger"],
    hints=[(0, "Read the error from `su - webapp -c 'podman pull ...'` (Check /etc/subuid and /etc/subgid): rootless podman needs ranges for webapp in both files (ops already has 100000:65536, do not overlap it)."),
           (10, "`usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp`. Then `podman run` as webapp: use the full registry.access.redhat.com/... name (short names need a TTY), and a host port of 1024 or more."),
           (25, "Run it with `-d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z IMAGE`. The `:Z` suffix relabels the directory container_file_t; without it the page returns 403 and audit.log shows an AVC for container_t."),
           (40, "For boot: create /home/webapp/.config/containers/systemd/web.container with [Container] Image=, PublishPort=, Volume= and [Install] WantedBy=default.target (user units use default.target), own it by webapp."),
           (60, "usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp; su - webapp -c 'podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z registry.access.redhat.com/ubi9/httpd-24'; "
                "write the web.container Quadlet file; chown -R webapp:webapp /home/webapp/.config; loginctl enable-linger webapp; curl -s localhost:8080.")],
    solution="usermod --add-subuids/--add-subgids for webapp, podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z registry.access.redhat.com/ubi9/httpd-24 as webapp, "
             "a web.container Quadlet file with WantedBy=default.target in ~webapp/.config/containers/systemd, and loginctl enable-linger webapp.",
    tags=["podman", "rootless", "containers", "subuid", "quadlet", "linger", "selinux", "rhcsa"],
    learn=["Why rootless containers need subuid/subgid", "Fully qualified image names", "Unprivileged port limit and the :Z volume label", "Quadlet units and lingering for boot-time user services"],
    setup=_po_setup,
    tasks=[Task("t1", "webapp has subordinate UID and GID ranges of at least 65536", _po_t1),
           Task("t2", "Container web runs as webapp from the right image, port and volume", _po_t2),
           Task("t3", "http://127.0.0.1:8080 returns the status page with SELinux enforcing", _po_t3),
           Task("t4", "A valid Quadlet unit exists and lingering is enabled for webapp", _po_t4)],
    constraint_text="The container is rootless, SELinux enforces, /srv/app/data is not world-writable and other users' ID ranges are intact",
    constraint=_po_constraint,
    fix=["usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp",
         f"su - webapp -c 'podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z {POD_IMAGE}'",
         "mkdir -p /home/webapp/.config/containers/systemd",
         f"printf '[Container]\\nImage={POD_IMAGE}\\nPublishPort=8080:8080\\nVolume=/srv/app/data:/var/www/html:Z\\n\\n[Install]\\nWantedBy=default.target\\n' > /home/webapp/.config/containers/systemd/web.container",
         "chown -R webapp:webapp /home/webapp/.config", "loginctl enable-linger webapp"],
    partial=[["usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp",
              f"su - webapp -c 'podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html {POD_IMAGE}'", "loginctl enable-linger webapp"],
             ["usermod --add-subuids 200000-265535 --add-subgids 200000-265535 webapp",
              f"su - webapp -c 'podman run -d --name web -p 8080:8080 -v /srv/app/data:/var/www/html:Z {POD_IMAGE}'"]],
    limits=["podman is modelled for ps, images, pull, run, stop/start/restart, rm and logs: user namespaces (subuid/subgid), image names, rootless port limit and the volume SELinux label.",
            "User-level systemd is not modelled: the Quadlet file is validated (Image, WantedBy=default.target) and linger is a flag file; no unit is generated or started at 'boot'.",
            "The registry is a two-image catalog; nothing is pulled over a network and the container's HTTP behaviour is a stand-in for httpd-24 serving the mounted directory."],
))


# =========================================================================== 8: LVM growth with two filesystem types from VG free space
LV_REPORTS, LV_ARCHIVE = "vg_apps/lv_reports", "vg_apps/lv_archive"
LV_FILES = {"/srv/reports/2026-q3.parquet": int(8.6 * GIB), "/srv/archive/2025.tar": int(7.5 * GIB)}


def _lv_setup(state):
    l = lw_pkg.lvm(state)
    l["disks"] = {"/dev/sda": 21 * GIB, "/dev/sdb": 30 * GIB}
    l["pvs"] = {"/dev/sda2": {"vg": "rhel", "size": 20 * GIB}, "/dev/sdb": {"vg": "vg_apps", "size": 30 * GIB}}
    l["vgs"] = {"rhel": {}, "vg_apps": {}}
    l["lvs"] = {"rhel/root": {"size": 17 * GIB, "mount": "/", "fstype": "xfs", "fs_size": 17 * GIB},
                "rhel/swap": {"size": 2 * GIB, "mount": "[SWAP]", "fstype": "swap", "fs_size": 2 * GIB},
                LV_REPORTS: {"size": 10 * GIB, "mount": "/srv/reports", "fstype": "xfs", "fs_size": 10 * GIB},
                LV_ARCHIVE: {"size": 8 * GIB, "mount": "/srv/archive", "fstype": "ext4", "fs_size": 8 * GIB}}
    set_fs(state, "/srv/reports", "/dev/mapper/vg_apps-lv_reports", 10 * 1024 * 1024, 0, inodes=5_242_880, base_inodes=300, lv=LV_REPORTS)
    set_fs(state, "/srv/archive", "/dev/mapper/vg_apps-lv_archive", 8 * 1024 * 1024, 0, fstype="ext4", inodes=524_288, base_inodes=300, lv=LV_ARCHIVE)
    mkdir(state, "/srv/reports", "755", "root")
    mkdir(state, "/srv/archive", "755", "root")
    for path, size in LV_FILES.items():
        mkfile(state, path, "(data)", "640", "root", size=size)
    mkfile(state, "/root/STORAGE-TICKET.txt", "vg_apps has about 12 GiB free and no spare disk exists. /srv/reports (xfs) needs to reach at least 17 GiB, "
           "/srv/archive (ext4) at least 12 GiB. Both are over 85% full. Do not give one volume all the free space.\n", "644")
    mkfile(state, "/etc/fstab", "/dev/mapper/vg_apps-lv_reports /srv/reports xfs defaults 0 0\n/dev/mapper/vg_apps-lv_archive /srv/archive ext4 defaults 0 0\n", "644")
    remember(state, "fstab", sha(state, "/etc/fstab"))


def _lv_get(state, key):
    return lw_pkg.lvm(state)["lvs"][key]


def _lv_t1(state):
    lv = _lv_get(state, LV_REPORTS)
    if lv["size"] < 17 * GIB:
        return False, f"lv_reports is {lv['size'] / GIB:.1f} GiB; it needs at least 17 GiB"
    if lv["fs_size"] < 17 * GIB:
        return False, f"the XFS filesystem is still {lv['fs_size'] / GIB:.1f} GiB although the LV is {lv['size'] / GIB:.1f} GiB (xfs_growfs on the mount point)"
    return True, ""


def _lv_t2(state):
    lv = _lv_get(state, LV_ARCHIVE)
    if lv["size"] < 12 * GIB:
        return False, f"lv_archive is {lv['size'] / GIB:.1f} GiB; it needs at least 12 GiB (the first volume must not take all the free space)"
    if lv["fs_size"] < 12 * GIB:
        return False, f"the ext4 filesystem is still {lv['fs_size'] / GIB:.1f} GiB although the LV is {lv['size'] / GIB:.1f} GiB (resize2fs on the device)"
    return True, ""


def _lv_t3(state):
    if not (_lv_t1(state)[0] and _lv_t2(state)[0]):
        return False, "grow both volumes and their filesystems first"
    for mp in ("/srv/reports", "/srv/archive"):
        size, used, avail, it, iu = lw_fs.fs_usage(state, mp)
        if used * 100 / size >= 75:
            return False, f"{mp} is {used * 100 / size:.0f}% used"
    return True, ""


def _lv_constraint(state):
    for key in (LV_REPORTS, LV_ARCHIVE):
        lv = _lv_get(state, key)
        if lv.get("wiped") or lv.get("fstype") != ("xfs" if key == LV_REPORTS else "ext4"):
            return False, f"{key.split('/')[1]} was reformatted or recreated; its data is lost"
    for p, size in LV_FILES.items():
        n = node(state, p)
        if n is None or file_bytes(n) != size:
            return False, f"{p} is missing or was changed"
    if sha(state, "/etc/fstab") != recall(state, "fstab"):
        return False, "/etc/fstab was edited"
    l = lw_pkg.lvm(state)
    if l["pvs"].get("/dev/sda2", {}).get("vg") != "rhel" or l["lvs"]["rhel/root"]["size"] != 17 * GIB:
        return False, "the rhel volume group was touched"
    return True, ""


register(Lab(
    slug="lx-lvm-grow-xfs-ext4", tech="rhel-linux", title="Two Volumes Nearly Full, 12 GiB Free in the VG: Grow an XFS and an ext4 Volume Correctly",
    difficulty="medium", minutes=30, xp=300, priority="High",
    summary="Split limited free extents between two logical volumes and grow each filesystem with the tool for its type.",
    ticket="/srv/reports (XFS) and /srv/archive (ext4) are both over 85% full. There is no spare disk, only the free extents in vg_apps. "
           "Targets and the warning about not giving one volume everything are in /root/STORAGE-TICKET.txt.",
    symptom="`df -h` shows 86% and 94%; `vgs vg_apps` shows about 12 GiB free; `lvs` lists lv_reports 10 GiB and lv_archive 8 GiB.",
    objectives=["Read vgs and lvs to see how much free space the volume group has",
                "Extend lv_reports (XFS) to at least 17 GiB and grow its filesystem",
                "Extend lv_archive (ext4) to at least 12 GiB and grow its filesystem",
                "Confirm both mounts are under 75% used with the data untouched"],
    hints=[(0, "`vgs vg_apps` gives the free space (about 12 GiB), `lvs` the current sizes, `df -hT /srv/reports /srv/archive` the filesystem types. Needed: +7 GiB and +4 GiB."),
           (10, "Size the extension exactly: `lvextend -L +7G /dev/vg_apps/lv_reports`. `-l +100%FREE` on the first volume would starve the second one."),
           (25, "`lvextend -r` resizes the filesystem too. Without it, grow XFS with `xfs_growfs /srv/reports` (mount point) and ext4 with `resize2fs /dev/vg_apps/lv_archive` (device); each tool refuses the other's type."),
           (40, "Verify with `df -h` for both mounts and `lvs`; never run mkfs on either volume and leave /etc/fstab alone."),
           (60, "lvextend -L +7G -r /dev/vg_apps/lv_reports; lvextend -L +4G -r /dev/vg_apps/lv_archive; df -hT /srv/reports /srv/archive; vgs vg_apps.")],
    solution="lvextend -L +7G -r /dev/vg_apps/lv_reports and lvextend -L +4G -r /dev/vg_apps/lv_archive (or lvextend then xfs_growfs /srv/reports and resize2fs /dev/vg_apps/lv_archive).",
    tags=["lvm", "lvextend", "xfs_growfs", "resize2fs", "xfs", "ext4", "storage", "rhcsa"],
    learn=["Planning extents across logical volumes", "lvextend -r", "xfs_growfs vs resize2fs", "Verifying with df and lvs"],
    setup=_lv_setup,
    tasks=[Task("t1", "lv_reports is at least 17 GiB and its XFS filesystem is grown", _lv_t1),
           Task("t2", "lv_archive is at least 12 GiB and its ext4 filesystem is grown", _lv_t2),
           Task("t3", "/srv/reports and /srv/archive are both below 75% used", _lv_t3)],
    constraint_text="Both volumes keep their filesystem type and data, /etc/fstab is unchanged and the rhel volume group is untouched",
    constraint=_lv_constraint,
    fix=["lvextend -L +7G -r /dev/vg_apps/lv_reports", "lvextend -L +4G -r /dev/vg_apps/lv_archive"],
    partial=[["lvextend -L +7G /dev/vg_apps/lv_reports", "lvextend -L +4G /dev/vg_apps/lv_archive"],
             ["lvextend -l +100%FREE -r /dev/vg_apps/lv_reports"]],
    limits=["LVM is modelled with 4 MiB extents, linear allocation, PV/VG/LV sizes and a filesystem size per volume; snapshots, thin pools and lvreduce are not available.",
            "xfs_growfs takes a mount point and refuses ext4; resize2fs takes the device and refuses XFS, as the real tools do.",
            "File sizes are counted from the lab filesystem model (4 KiB blocks), not a real block device."],
))
