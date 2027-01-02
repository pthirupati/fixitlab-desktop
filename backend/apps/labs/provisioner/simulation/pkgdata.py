"""Package facts the package database needs beyond the install catalog in rhel_os: versions, users, Debian names,
`--version` text and the packages a base server image already carries."""
from __future__ import annotations

# name -> (version, release, arch, summary, binaries, units, deps, size_kb)
EXTRA = {
    "tree": ("1.8.0", "10.el9", "x86_64", "File system tree viewer", ["/usr/bin/tree"], [], [], 55),
    "htop": ("3.2.2", "1.el9", "x86_64", "Interactive process viewer", ["/usr/bin/htop"], [], [], 180),
    "jq": ("1.6", "15.el9", "x86_64", "Command-line JSON processor", ["/usr/bin/jq"], [], [], 190),
    "tmux": ("3.2a", "5.el9", "x86_64", "A terminal multiplexer", ["/usr/bin/tmux"], [], [], 470),
    "unzip": ("6.0", "56.el9", "x86_64", "A utility for unpacking zip files", ["/usr/bin/unzip"], [], [], 190),
    "zip": ("3.0", "35.el9", "x86_64", "A file compression and packaging utility", ["/usr/bin/zip"], [], [], 260),
    "rsync": ("3.2.3", "19.el9", "x86_64", "A program for synchronizing files over a network", ["/usr/bin/rsync"], [], [], 410),
    "strace": ("5.18", "2.el9", "x86_64", "Tracks and displays system calls associated with a running process",
               ["/usr/bin/strace"], [], [], 1200),
    "sysstat": ("12.5.4", "7.el9", "x86_64", "Collection of performance monitoring tools for Linux",
                ["/usr/bin/iostat", "/usr/bin/sar", "/usr/bin/mpstat"], [("sysstat", "Resets System Activity Logs")], [], 470),
    "nmap": ("7.91", "12.el9", "x86_64", "Network exploration tool and security scanner", ["/usr/bin/nmap"], [], [], 5600),
    "nmap-ncat": ("7.91", "12.el9", "x86_64", "Nmap's Netcat replacement", ["/usr/bin/ncat", "/usr/bin/nc"], [], [], 230),
    "telnet": ("0.17", "85.el9", "x86_64", "The client program for the Telnet remote login protocol", ["/usr/bin/telnet"], [], [], 65),
    "nodejs": ("16.20.2", "1.el9", "x86_64", "JavaScript runtime", ["/usr/bin/node"], [], ["npm"], 13000),
    "npm": ("8.19.4", "1.el9", "x86_64", "Node.js Package Manager", ["/usr/bin/npm", "/usr/bin/npx"], [], ["nodejs"], 1900),
    "postfix": ("3.5.9", "24.el9", "x86_64", "Postfix Mail Transport Agent", ["/usr/sbin/postfix", "/usr/sbin/postconf"],
                [("postfix", "Postfix Mail Transport Agent")], [], 1500),
    "php-fpm": ("8.0.30", "1.el9", "x86_64", "PHP FastCGI Process Manager", ["/usr/sbin/php-fpm"],
                [("php-fpm", "The PHP FastCGI Process Manager")], [], 1600),
    "mysql-server": ("8.0.36", "1.el9", "x86_64", "The MySQL server and related files", ["/usr/libexec/mysqld"],
                     [("mysqld", "MySQL 8.0 database server")], [], 17000),
    "squid": ("5.5", "10.el9", "x86_64", "The Squid proxy caching server", ["/usr/sbin/squid"], [("squid", "Squid caching proxy")], [], 3600),
    "dnsmasq": ("2.85", "14.el9", "x86_64", "A lightweight DHCP/caching DNS server", ["/usr/sbin/dnsmasq"],
                [("dnsmasq", "DNS caching server.")], [], 340),
    "samba": ("4.18.6", "100.el9", "x86_64", "Server and Client software to interoperate with Windows machines",
              ["/usr/sbin/smbd"], [("smb", "Samba SMB Daemon")], [], 900),
    "fail2ban": ("1.0.2", "11.el9", "noarch", "Daemon to ban hosts that cause multiple authentication errors",
                 ["/usr/bin/fail2ban-client", "/usr/bin/fail2ban-server"], [("fail2ban", "Fail2Ban Service")], [], 480),
    "iotop": ("0.6", "32.el9", "noarch", "Top like utility for I/O", ["/usr/sbin/iotop"], [], [], 60),
    "mtr": ("0.94", "4.el9", "x86_64", "A network diagnostic tool", ["/usr/sbin/mtr"], [], [], 85),
    "traceroute": ("2.1.0", "16.el9", "x86_64", "Traces the route taken by packets", ["/usr/bin/traceroute"], [], [], 60),
    "nano": ("5.6.1", "5.el9", "x86_64", "A small text editor", ["/usr/bin/nano"], [], [], 690),
    # ── what a minimal server image already carries ──
    "bind-utils": ("9.16.23", "18.el9", "x86_64", "Utilities for querying DNS name servers",
                   ["/usr/bin/dig", "/usr/bin/host", "/usr/bin/nslookup"], [], [], 200),
    "lsof": ("4.94.0", "3.el9", "x86_64", "A utility which lists open files on a Linux/UNIX system", ["/usr/bin/lsof"], [], [], 240),
    "tar": ("1.34", "6.el9", "x86_64", "A GNU file archiving program", ["/usr/bin/tar"], [], [], 880),
    "procps-ng": ("3.3.17", "14.el9", "x86_64", "System and process monitoring utilities",
                  ["/usr/bin/ps", "/usr/bin/free", "/usr/bin/top", "/usr/bin/uptime", "/usr/bin/vmstat", "/usr/bin/pgrep",
                   "/usr/bin/pkill", "/usr/bin/w"], [], [], 340),
    "util-linux": ("2.37.4", "15.el9", "x86_64", "Collection of basic system utilities",
                   ["/usr/bin/mount", "/usr/bin/umount", "/usr/bin/lsblk", "/usr/sbin/blkid", "/usr/bin/dmesg", "/usr/bin/findmnt",
                    "/usr/bin/lscpu"], [], [], 2300),
    "iproute": ("6.2.0", "5.el9", "x86_64", "Advanced IP routing and network device configuration tools",
                ["/usr/sbin/ip", "/usr/sbin/ss"], [], [], 780),
    "iputils": ("20210202", "9.el9", "x86_64", "Network monitoring tools including ping", ["/usr/bin/ping"], [], [], 180),
    "which": ("2.21", "29.el9", "x86_64", "Displays where a particular program in your path is located", ["/usr/bin/which"], [], [], 45),
    "grep": ("3.6", "5.el9", "x86_64", "Pattern matching utilities", ["/usr/bin/grep"], [], [], 270),
    "sed": ("4.8", "9.el9", "x86_64", "A GNU stream text editor", ["/usr/bin/sed"], [], [], 310),
    "gawk": ("5.1.0", "6.el9", "x86_64", "The GNU version of the AWK text processing utility", ["/usr/bin/awk"], [], [], 1000),
    "findutils": ("4.8.0", "6.el9", "x86_64", "The GNU versions of find utilities (find and xargs)", ["/usr/bin/find"], [], [], 550),
    "shadow-utils": ("4.9", "8.el9", "x86_64", "Utilities for managing accounts and shadow password files",
                     ["/usr/sbin/useradd", "/usr/sbin/userdel", "/usr/sbin/usermod", "/usr/sbin/groupadd"], [], [], 1200),
    "passwd": ("0.80", "12.el9", "x86_64", "An utility for setting or changing passwords using PAM", ["/usr/bin/passwd"], [], [], 125),
    "kmod": ("28", "9.el9", "x86_64", "Linux kernel module management utilities",
             ["/usr/sbin/modprobe", "/usr/sbin/lsmod", "/usr/sbin/modinfo"], [], [], 125),
    "cronie": ("1.5.7", "10.el9", "x86_64", "Cron daemon for executing programs at set times",
               ["/usr/sbin/crond", "/usr/bin/crontab"], [("crond", "Command Scheduler")], [], 120),
    "rsyslog": ("8.2310.0", "4.el9", "x86_64", "Enhanced system logging and kernel message trapping daemon",
                ["/usr/sbin/rsyslogd"], [("rsyslog", "System Logging Service")], [], 760),
    "python3-pip": ("21.3.1", "1.el9", "noarch", "A tool for installing and managing Python3 packages",
                    ["/usr/bin/pip3", "/usr/bin/pip"], [], [], 2000),
}

# Packages a server image has before anyone installs anything (in addition to the ones rhel_os seeds).
BASE_PACKAGES = (
    "bind-utils", "lsof", "tar", "procps-ng", "util-linux", "iproute", "iputils", "which", "grep", "sed", "gawk",
    "findutils", "shadow-utils", "passwd", "kmod", "cronie", "rsyslog", "python3-pip", "curl", "git", "vim",
)
CORE_BINARIES = {
    "coreutils": ["/usr/bin/" + n for n in ("ls cat cp mv rm mkdir touch chmod chown head tail wc sort cut tr tee du df id "
                                            "whoami uname date env nice uniq who stat nproc echo").split()],
    "bash": ["/usr/bin/bash", "/usr/bin/sh"],
    "sudo": ["/usr/bin/sudo"], "openssh-server": ["/usr/sbin/sshd"], "openssh-clients": ["/usr/bin/ssh", "/usr/bin/scp"],
    "python3": ["/usr/bin/python3"], "dnf": ["/usr/bin/dnf", "/usr/bin/yum"], "rpm": ["/usr/bin/rpm"],
    "systemd": ["/usr/bin/systemctl", "/usr/bin/journalctl", "/usr/bin/hostnamectl", "/usr/bin/timedatectl"],
}

# dnf refuses to remove these: the running system depends on them.
PROTECTED = ("bash", "coreutils", "dnf", "glibc", "kernel", "rpm", "sudo", "systemd")

# package -> (user, uid, home, shell, comment); the account stays after the package is removed, as on a real system.
USERS = {
    "nginx": ("nginx", 996, "/var/lib/nginx", "/sbin/nologin", "Nginx web server"),
    "httpd": ("apache", 48, "/usr/share/httpd", "/sbin/nologin", "Apache"),
    "mariadb-server": ("mysql", 27, "/var/lib/mysql", "/sbin/nologin", "MySQL Server"),
    "mysql-server": ("mysql", 27, "/var/lib/mysql", "/sbin/nologin", "MySQL Server"),
    "postgresql-server": ("postgres", 26, "/var/lib/pgsql", "/bin/bash", "PostgreSQL Server"),
    "redis": ("redis", 995, "/var/lib/redis", "/sbin/nologin", "Redis Database Server"),
    "memcached": ("memcached", 994, "/run/memcached", "/sbin/nologin", "Memcached daemon"),
    "bind": ("named", 25, "/var/named", "/sbin/nologin", "Named"),
    "postfix": ("postfix", 89, "/var/spool/postfix", "/sbin/nologin", "Postfix Mail Transport Agent"),
    "haproxy": ("haproxy", 188, "/var/lib/haproxy", "/sbin/nologin", "haproxy"),
    "squid": ("squid", 23, "/var/spool/squid", "/sbin/nologin", "Squid proxy"),
}

# ── Debian / Ubuntu: same catalog, Debian names, versions, units and users ──
# catalog name -> (deb name, version)
DEB = {
    "nginx": ("nginx", "1.18.0-6ubuntu14.4"), "httpd": ("apache2", "2.4.52-1ubuntu4.7"),
    "httpd-tools": ("apache2-utils", "2.4.52-1ubuntu4.7"), "redis": ("redis-server", "5:6.0.16-1ubuntu1"),
    "bind": ("bind9", "1:9.18.18-0ubuntu0.22.04.2"), "bind-utils": ("bind9-dnsutils", "1:9.18.18-0ubuntu0.22.04.2"),
    "postgresql-server": ("postgresql", "14+238"), "mariadb-server": ("mariadb-server", "1:10.6.16-0ubuntu0.22.04.1"),
    "mariadb": ("mariadb-client", "1:10.6.16-0ubuntu0.22.04.1"), "docker": ("docker.io", "24.0.5-0ubuntu1~22.04.1"),
    "nfs-utils": ("nfs-kernel-server", "1:2.6.1-1ubuntu1.2"), "vim": ("vim", "2:8.2.3995-1ubuntu2.15"),
    "chrony": ("chrony", "4.2-2ubuntu2"), "firewalld": ("firewalld", "1.1.1-1ubuntu1"), "git": ("git", "1:2.34.1-1ubuntu1.10"),
    "curl": ("curl", "7.81.0-1ubuntu1.15"), "wget": ("wget", "1.21.2-2ubuntu1"), "tree": ("tree", "2.0.2-1"),
    "openssh-server": ("openssh-server", "1:8.9p1-3ubuntu0.6"), "openssh-clients": ("openssh-client", "1:8.9p1-3ubuntu0.6"),
    "cronie": ("cron", "3.0pl1-137ubuntu3"), "nodejs": ("nodejs", "12.22.9~dfsg-1ubuntu3"), "npm": ("npm", "8.5.1~ds-1"),
    "procps-ng": ("procps", "2:3.3.17-6ubuntu2"), "iproute": ("iproute2", "5.15.0-1ubuntu2"), "iputils": ("iputils-ping", "3:20211215-1"),
    "nmap-ncat": ("netcat-openbsd", "1.218-4ubuntu1"), "postfix": ("postfix", "3.6.4-1ubuntu1.2"), "haproxy": ("haproxy", "2.4.24-0ubuntu0.22.04.1"),
    "tmux": ("tmux", "3.2a-4ubuntu0.2"), "nvme-cli": ("nvme-cli", "1.16-3ubuntu0.3"), "pciutils": ("pciutils", "1:3.7.0-6"),
    "ipmitool": ("ipmitool", "1.8.18-11ubuntu2.2"), "iperf3": ("iperf3", "3.9-1+deb11u1ubuntu0.1"), "numactl": ("numactl", "2.0.14-3ubuntu2"),
    "ethtool": ("ethtool", "1:5.16-1ubuntu0.1"), "nano": ("nano", "6.2-1"), "net-tools": ("net-tools", "1.60+git20181103.0eebece-1ubuntu5"),
    "shadow-utils": ("login", "1:4.8.1-2ubuntu2.2"), "which": ("debianutils", "5.5-1ubuntu2"),
    "htop": ("htop", "3.0.5-7build2"), "jq": ("jq", "1.6-2.1ubuntu3"), "sysstat": ("sysstat", "12.5.2-2ubuntu0.2"),
    "kernel": ("linux-image-generic", "5.15.0.112.112"), "python3": ("python3", "3.10.6-1~22.04"),
    "python3-pip": ("python3-pip", "22.0.2+dfsg-1ubuntu0.4"), "glibc": ("libc6", "2.35-0ubuntu3.6"),
    "bash": ("bash", "5.1-6ubuntu1.1"), "coreutils": ("coreutils", "8.32-4.1ubuntu1.2"), "sudo": ("sudo", "1.9.9-1ubuntu2.4"),
    "systemd": ("systemd", "249.11-0ubuntu3.12"),
}
DEB_UNITS = {"httpd": "apache2", "sshd": "ssh", "crond": "cron", "redis": "redis-server", "mariadb": "mariadb",
             "chronyd": "chrony", "nfs-server": "nfs-kernel-server", "smb": "smbd"}
DEB_BINARIES = {"/usr/sbin/httpd": "/usr/sbin/apache2", "/usr/sbin/apachectl": "/usr/sbin/apache2ctl"}
DEB_CONFIG = {
    "httpd": {"/etc/apache2/apache2.conf": 'ServerRoot "/etc/apache2"\nUser www-data\nGroup www-data\nInclude ports.conf\n'
                                           "IncludeOptional sites-enabled/*.conf\n",
              "/etc/apache2/ports.conf": "Listen 80\n"},
}
DEB_USERS = {"nginx": ("www-data", 33, "/var/www", "/usr/sbin/nologin", "www-data"),
             "httpd": ("www-data", 33, "/var/www", "/usr/sbin/nologin", "www-data")}

# command -> (package, flags that ask for the version, text with {v})
VERSIONS = {
    "nginx": ("nginx", ("-v",), "nginx version: nginx/{v}"),
    "httpd": ("httpd", ("-v", "--version"), "Server version: Apache/{v} (Red Hat Enterprise Linux)\nServer built:   May 29 2026 00:00:00"),
    "apachectl": ("httpd", ("-v",), "Server version: Apache/{v} (Red Hat Enterprise Linux)\nServer built:   May 29 2026 00:00:00"),
    "apache2": ("httpd", ("-v",), "Server version: Apache/{v} (Ubuntu)\nServer built:   2026-05-29T00:00:00"),
    "haproxy": ("haproxy", ("-v", "--version"), "HAProxy version {v} 2022/12/09 - https://haproxy.org/"),
    "tree": ("tree", ("--version",), "tree v{v} (c) 1996 - 2018 by Steve Baker, Thomas Moore, Francesc Rocher, Florian Sesser, Kyosuke Tokoro"),
    "htop": ("htop", ("--version", "-V"), "htop {v}"),
    "jq": ("jq", ("--version", "-V"), "jq-{v}"),
    "tmux": ("tmux", ("-V",), "tmux {v}"),
    "rsync": ("rsync", ("--version",), "rsync  version {v}  protocol version 31"),
    "strace": ("strace", ("-V", "--version"), "strace -- version {v}"),
    "nmap": ("nmap", ("--version", "-V"), "Nmap version {v} ( https://nmap.org )"),
    "node": ("nodejs", ("-v", "--version"), "v{v}"),
    "npm": ("npm", ("-v", "--version"), "{v}"),
    "npx": ("npm", ("-v", "--version"), "{v}"),
    "redis-server": ("redis", ("--version", "-v"), "Redis server v={v} sha=00000000:0 malloc=jemalloc-5.1.0 bits=64"),
    "memcached": ("memcached", ("-V", "--version"), "memcached {v}"),
    "named": ("bind", ("-v",), "BIND {v}-RH (Extended Support Version)"),
    "vsftpd": ("vsftpd", ("-v",), "vsftpd: version {v}"),
    "chronyd": ("chrony", ("-v", "--version"), "chronyd (chrony) version {v}"),
    "tcpdump": ("tcpdump", ("--version",), "tcpdump version {v}\nlibpcap version 1.10.0 (with TPACKET_V3)"),
    "iostat": ("sysstat", ("-V",), "sysstat version {v}"),
    "vim": ("vim", ("--version",), "VIM - Vi IMproved 8.2 (2019 Dec 12, compiled Apr  8 2026 00:00:00)"),
    "curl": ("curl", ("--version", "-V"), "curl {v} (x86_64-redhat-linux-gnu) libcurl/{v} OpenSSL/3.0.7"),
}
