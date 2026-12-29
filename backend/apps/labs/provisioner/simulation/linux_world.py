"""Install the strict Linux-lab command layer (lw_*.py) on a shell.

Active only for sessions whose lab setup sets `lx(state)["active"]` (see linux_labs.py); every other simulation lab keeps
the lenient base shell.  A handler returning None falls through to the base shell, so only the commands the labs need
are re-implemented (loops and conditionals come from shell_lang.py).
"""
from __future__ import annotations

import shlex
from typing import Callable

from . import lw_fs, lw_host, lw_misc, lw_mount, lw_net, lw_rhel2, lw_pkg, lw_rhel, lw_script, lw_sec, lw_sys, lw_text, lw_vuln
from .lw_core import CmdOut, active, fail, lx, ok

COMPOUND = {"for", "while", "until", "if", "then", "elif", "else", "fi", "do", "done", "case", "esac", "select", "function"}
REAL_BASH_COMPOUND = COMPOUND


def _chain(*fns: Callable) -> Callable:
    def run(shell, args):
        for fn in fns:
            res = fn(shell, args)
            if res is not None:
                return res
        return None
    return run


def _cat(shell, args):
    from .lw_core import ap, is_dir, node, parse_opts, UsageErr
    from .lw_fs import can
    st = shell.state
    try:
        o, ops = parse_opts("cat", args, "nAbsETv", ["number", "show-all", "number-nonblank"])
    except UsageErr as e:
        return fail(e.msg, 1)
    stdin = getattr(shell, "_stdin", None)
    if not ops:
        if stdin is None:
            return None
        ops = ["-"]
    outs, errs = [], []
    for f in ops:
        if f == "-":
            outs.append((stdin or "").rstrip("\n"))
            continue
        p = ap(st, f)
        n = node(st, p)
        if n is None or n.get("type") != "file":
            errs.append(f"cat: {f}: Is a directory" if is_dir(st, p) else f"cat: {f}: No such file or directory")
            continue
        if not can(st, st.current_user, p, "r"):
            errs.append(f"cat: {f}: Permission denied")
            continue
        outs.append((n.get("content") or "").rstrip("\n"))
    text = "\n".join(outs)
    if o.get("n") or o.get("number"):
        text = "\n".join(f"{i + 1:>6}\t{ln}" for i, ln in enumerate(text.split("\n")))
    if errs:
        return CmdOut("\n".join(([text] if text else []) + errs), 1)
    return ok(text)


def _noop(shell, args):
    return ok("")


HANDLERS: dict[str, Callable] = {
    "ls": lw_fs.cmd_ls, "stat": lw_fs.cmd_stat, "touch": lw_fs.cmd_touch, "mkdir": lw_fs.cmd_mkdir, "rm": lw_fs.cmd_rm,
    "cp": lw_fs.cmd_cp, "mv": lw_fs.cmd_mv, "truncate": lw_fs.cmd_truncate, "chmod": lw_fs.cmd_chmod,
    "chown": lw_fs.cmd_chown, "chgrp": lambda sh, a: lw_fs.cmd_chown(sh, a, group_only=True),
    "setfacl": lw_fs.cmd_setfacl, "getfacl": lw_fs.cmd_getfacl, "find": lw_fs.cmd_find, "df": lw_fs.cmd_df, "du": lw_fs.cmd_du,
    "lsof": _chain(lw_host.cmd_lsof_i, lw_fs.cmd_lsof), "fuser": _chain(lw_host.cmd_fuser_port, lw_misc.cmd_fuser), "logrotate": lw_fs.cmd_logrotate, "cat": _cat,
    "grep": lw_text.cmd_grep, "egrep": lambda sh, a: lw_text.cmd_grep(sh, a, "egrep"), "sed": lw_text.cmd_sed,
    "awk": lw_text.cmd_awk, "gawk": lw_text.cmd_awk, "sort": lw_text.cmd_sort,
    "systemctl": lw_sys.cmd_systemctl, "journalctl": lw_sys.cmd_journalctl, "ps": lw_sys.cmd_ps, "top": lw_sys.cmd_top,
    "kill": lw_sys.cmd_kill, "pgrep": lw_sys.cmd_pgrep, "pkill": lw_sys.cmd_pkill, "renice": lw_sys.cmd_renice,
    "id": lw_sec.cmd_id, "groups": lw_sec.cmd_groups, "groupadd": lw_sec.cmd_groupadd, "useradd": lw_sec.cmd_useradd,
    "usermod": lw_sec.cmd_usermod, "userdel": lw_sec.cmd_userdel,
    "getent": _chain(lw_sec.cmd_getent, lw_net.cmd_getent_hosts),
    "bash": lw_script.cmd_bash, "sh": lw_script.cmd_bash,
    "su": lw_sec.cmd_su, "sudo": lw_sec.cmd_sudo, "visudo": lw_sec.cmd_visudo, "crontab": lw_sec.cmd_crontab,
    "restorecon": lw_sec.cmd_restorecon, "chcon": lw_sec.cmd_chcon, "semanage": lw_sec.cmd_semanage,
    "getsebool": lw_sec.cmd_getsebool, "setsebool": lw_sec.cmd_setsebool, "matchpathcon": lw_sec.cmd_matchpathcon,
    "ausearch": lw_sec.cmd_ausearch, "audit2why": lw_sec.cmd_audit2why, "audit2allow": lw_sec.cmd_audit2allow,
    "semodule": lw_sec.cmd_semodule,
    "firewall-cmd": lw_net.cmd_firewall_cmd, "ip": lw_net.cmd_ip, "nmcli": lw_net.cmd_nmcli, "dig": lw_net.cmd_dig,
    "curl": lw_net.cmd_curl, "dnf": lw_pkg.cmd_dnf, "yum": lw_pkg.cmd_dnf, "rpm": lw_pkg.cmd_rpm,
    "pvs": lw_pkg.cmd_pvs, "vgs": lw_pkg.cmd_vgs, "lvs": lw_pkg.cmd_lvs, "pvcreate": lw_pkg.cmd_pvcreate,
    "vgextend": lw_pkg.cmd_vgextend, "lvextend": lw_pkg.cmd_lvextend, "xfs_growfs": lw_pkg.cmd_xfs_growfs,
    "resize2fs": lw_pkg.cmd_resize2fs, "lsblk": lw_pkg.cmd_lsblk,
    "mkfs": _chain(lw_mount.cmd_mkfs, lw_rhel2.cmd_mkfs_new_lv, lw_pkg.cmd_mkfs),
    "mkfs.xfs": _chain(lambda sh, a: lw_mount.cmd_mkfs(sh, a, "xfs"), lambda sh, a: lw_rhel2.cmd_mkfs_new_lv(sh, a, "xfs"), lambda sh, a: lw_pkg.cmd_mkfs(sh, a, "xfs")),
    "mkfs.ext4": _chain(lambda sh, a: lw_mount.cmd_mkfs(sh, a, "ext4"), lambda sh, a: lw_rhel2.cmd_mkfs_new_lv(sh, a, "ext4"), lambda sh, a: lw_pkg.cmd_mkfs(sh, a, "ext4")),
    "tuned-adm": lw_rhel2.cmd_tuned_adm, "grubby": lw_rhel2.cmd_grubby, "hostname": lw_rhel2.cmd_hostname, "vgcreate": lw_rhel2.cmd_vgcreate,
    "lvcreate": lw_rhel2.cmd_lvcreate, "lvremove": lw_rhel2.cmd_lvremove, "logger": _chain(lw_rhel2.cmd_logger, lw_misc.cmd_logger),
    "mount": lw_mount.cmd_mount, "umount": lw_mount.cmd_umount, "findmnt": lw_mount.cmd_findmnt, "blkid": lw_mount.cmd_blkid,
    **{k: v for k, v in lw_host.HANDLERS.items() if k not in ("dd", "mkswap")}, "dd": lw_host.cmd_dd, "mkswap": _chain(lw_rhel2.cmd_mkswap_lv, lw_host.cmd_mkswap),
    "needs-restarting": lw_vuln.cmd_needs_restarting,
    ":": _noop, "echo": lw_text.cmd_echo, "printf": lw_text.cmd_printf,
}


# RHEL-specific models (subscription-manager, chrony, auditd, sshd, podman, sysctl, rpm -V ...) run first and return None when
# the session's lab did not seed their state, so every other lab keeps the handler it had.
for _name, _fn in lw_rhel.HANDLERS.items():
    HANDLERS[_name] = _chain(_fn, HANDLERS[_name]) if _name in HANDLERS else _fn


def refresh(state) -> None:
    """Re-derive files that mirror the world (cron log) so `cat`/`grep` on them always reflect current state."""
    try:
        if "grub" in lx(state):
            lw_rhel2.sync_proc_cmdline(state)
    except Exception:  # noqa: BLE001
        pass
    try:
        import time as _t
        up = max(0.0, _t.time() - float(getattr(state, "boot_time", _t.time())))
        state.write_file("/proc/uptime", f"{up:.2f} {up * 0.97:.2f}\n")
    except Exception:  # noqa: BLE001
        pass
    try:
        lw_sec.refresh_cron_log(state)
    except Exception:  # noqa: BLE001 - derived data must never break a command
        pass


def make_handler(shell) -> Callable:
    def handler(parts: list[str], line: str):
        state = shell.state
        if not parts or not active(state):
            return None
        cmd = parts[0].rsplit("/", 1)[-1]
        if lx(state).get("real_bash") and (parts[0] in COMPOUND):
            return None
        if parts[0] in ("then", "do", "done", "fi", "esac", "else", "elif"):
            return fail("", 2)  # the opening keyword already reported the unsupported construct
        refresh(state)
        lw_sys.sync_daemons(state)
        if cmd == "systemctl" and "restart" in parts:
            for unit in lw_sys.PLAIN_DAEMONS:
                if unit != "sshd" and (unit in parts or f"{unit}.service" in parts):
                    lw_sys.forget_daemon(state, unit)
        fn = HANDLERS.get(cmd)
        if fn is None:
            return None
        try:
            return fn(shell, parts[1:])
        except RecursionError:
            return fail(f"{cmd}: internal limit reached", 1)
    return handler


def install(shell) -> None:
    if getattr(shell, "_lw_installed", False):
        return
    shell._lw_installed = True
    shell._extra_handlers.insert(0, make_handler(shell))
    shell._raw_line_handler = lambda line: lw_script.raw_line(shell, line)
    shell._write_gate = lambda path: lw_fs.write_gate(shell.state, path)
    shell._after_write = lambda path, snap: lw_fs.after_write(shell.state, path, snap)


def install_if_lab(engine, shell) -> None:
    if active(shell.state):
        install(shell)
