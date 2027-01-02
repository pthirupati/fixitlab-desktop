"""Reboot semantics for graded Linux labs: a reboot starts a new boot, it is not a clock reset.

What a real RHEL 9 host does on `reboot`, and what this module reproduces on the lab world (`lx(state)`):

* new boot epoch (boot id, boot time, kernel boot counter); `uptime`, /proc/uptime, `who -b`, `last reboot` and
  `journalctl -b` follow the new boot.  The default RHEL journal is volatile: entries of earlier boots are lost unless
  /var/log/journal exists (persistent storage), and `journalctl --list-boots` / `-b -1` honour that;
* processes die; units are started again per enablement policy (enabled -> start, disabled/static/masked -> not
  started, a failed unit is re-evaluated from the unit file ON DISK, so an old `daemon-reload` drift disappears and a bad
  ExecStart / missing User / masked dependency fails at boot like it does when started by hand);
* volatile state resets: /run and /tmp (systemd-tmpfiles `D` lines, overridable in /etc/tmpfiles.d), runtime-only
  firewalld rules (permanent configuration is re-read), runtime sysctl values (sysctl.d is re-applied), setenforce
  (/etc/selinux/config decides), a transient hostname (/etc/hostname decides), addresses and routes added with `ip`
  (NetworkManager profiles decide), mounts that are not in /etc/fstab, files that were deleted while a process still held
  them (their space comes back), background jobs;
* persistent state survives: files, packages, users, unit files, permanent firewall zones, NM profiles, journal on disk;
* a mandatory /etc/fstab entry whose device does not exist drops the host into emergency mode (no units started) until
  the fstab is fixed and the host is rebooted (or `systemctl default` is run).

Everything is derived from the same state the graders read; nothing here knows about a particular lab.
"""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import re
import time
from typing import Optional

from .lw_core import active, lx

KERNEL = "5.14.0-362.8.1.el9_3.x86_64"

DEFAULT_TMPFILES = {"tmp.conf": "D /tmp 1777 root root -\nq /var/tmp 1777 root root 30d\n",
                    "run.conf": "D /run 0755 root root -\n"}
SELINUX_DEFAULT = "# This file controls the state of SELinux on the system.\nSELINUX=enforcing\nSELINUXTYPE=targeted\n"


def boot(state) -> dict:
    b = lx(state).setdefault("boot", {})
    if "n" not in b:
        b.update({"n": 1, "id": _boot_id(state, 1), "history": [{"n": 1, "id": _boot_id(state, 1),
                                                                   "start": float(getattr(state, "boot_time", time.time())),
                                                                   "kernel": getattr(state, "kernel", KERNEL), "end": None}],
                  "emergency": False})
    return b


def _boot_id(state, n: int) -> str:
    return hashlib.md5(f"{getattr(state, 'session_id', '') or state.hostname}:{n}".encode()).hexdigest()


def current_boot(state) -> int:
    return int(lx(state).get("boot", {}).get("n", 1))


def applicable(state) -> bool:
    return bool(active(state))


# --------------------------------------------------------------------------- persistent baseline
def snapshot_persistent(state) -> None:
    """Called once after a lab world is built: remember what the host boots with (routes, addresses, SELinux mode)."""
    from . import lw_net
    b = boot(state)
    n = lw_net.net(state)
    b["base_net"] = {"addrs": copy.deepcopy(n.get("addrs", {})), "routes": copy.deepcopy(n.get("routes", []))}
    if "/etc/selinux/config" not in state.vfs:
        mode = {"Enforcing": "enforcing", "Permissive": "permissive", "Disabled": "disabled"}.get(state.selinux_mode, "enforcing")
        state.write_file("/etc/selinux/config", SELINUX_DEFAULT.replace("enforcing", mode, 1))
        state.vfs["/etc/selinux/config"].update({"mode": "644", "owner": "root", "group": "root"})
    for name, text in DEFAULT_TMPFILES.items():
        p = f"/usr/lib/tmpfiles.d/{name}"
        if p not in state.vfs:
            state.write_file(p, text)
            state.vfs[p].update({"mode": "644", "owner": "root", "group": "root"})
    b["base_hostname"] = state.hostname


# --------------------------------------------------------------------------- tmpfiles
def _tmpfiles_lines(state) -> list[list[str]]:
    seen: dict[str, str] = {}
    for d in ("/usr/lib/tmpfiles.d", "/run/tmpfiles.d", "/etc/tmpfiles.d"):
        prefix = d + "/"
        for path, n in list(state.vfs.items()):
            if path.startswith(prefix) and path.endswith(".conf") and "/" not in path[len(prefix):] and n.get("type") == "file":
                seen[path[len(prefix):]] = n.get("content") or ""
    for name, text in DEFAULT_TMPFILES.items():
        seen.setdefault(name, text)
    rows = []
    for text in seen.values():
        for raw in text.splitlines():
            ln = raw.strip()
            if not ln or ln.startswith("#"):
                continue
            rows.append(ln.split(None, 6))
    return rows


def _under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def apply_tmpfiles(state) -> list[str]:
    """`systemd-tmpfiles --boot --create --remove --clean`: D lines empty a directory, R/r remove, x excludes."""
    rows = _tmpfiles_lines(state)
    excludes = [r[1] for r in rows if r and r[0].rstrip("!+-") == "x" and len(r) > 1]
    removed: list[str] = []

    def excluded(path: str) -> bool:
        return any(fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(path, pat.rstrip("/") + "/*") or _under(path, pat) for pat in excludes)

    for r in rows:
        kind = r[0].rstrip("!+-")
        if len(r) < 2 or kind not in ("D", "R", "r"):
            continue
        target = r[1]
        for path in sorted(list(state.vfs), key=len, reverse=True):
            if path == target and kind == "D":
                continue
            if kind == "D" and _under(path, target) and not excluded(path):
                removed.append(path)
            elif kind in ("R", "r") and (fnmatch.fnmatch(path, target) or (kind == "R" and _under(path, target))) and not excluded(path):
                removed.append(path)
    for p in set(removed):
        state.vfs.pop(p, None)
    # directories keep their listing in the parent node; prune dangling entries
    for p, n in state.vfs.items():
        if n.get("type") == "dir" and isinstance(n.get("entries"), dict):
            for name in list(n["entries"]):
                full = (p.rstrip("/") + "/" + name)
                if full in set(removed):
                    n["entries"].pop(name, None)
    if "/run" in state.vfs or True:
        for p in [p for p in state.vfs if _under(p, "/run") and p != "/run" and not _under(p, "/run/tmpfiles.d")
                  and not _under(p, "/run/sysctl.d") and not _under(p, "/run/systemd/system")]:
            state.vfs.pop(p, None)
            removed.append(p)
    return sorted(set(removed))


# --------------------------------------------------------------------------- fstab
PSEUDO = {"tmpfs", "proc", "sysfs", "devpts", "devtmpfs", "none", "cgroup", "cgroup2", "swap", "nfs", "nfs4", "cifs", "overlay", "efivarfs"}


def fstab_entries(state) -> list[dict]:
    out = []
    for raw in (state.read_file("/etc/fstab") or "").splitlines():
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        c = ln.split()
        if len(c) < 3:
            continue
        opts = (c[3] if len(c) > 3 else "defaults").split(",")
        out.append({"dev": c[0], "mp": c[1], "fstype": c[2], "opts": opts, "line": ln})
    return out


def fstab_problems(state) -> list[str]:
    """Mandatory fstab entries (no `nofail`) whose device cannot be found, as systemd would report them at boot."""
    from . import lw_mount
    probs = []
    for e in fstab_entries(state):
        if "nofail" in e["opts"] or e["fstype"] in PSEUDO or e["fstype"] == "swap" or "noauto" in e["opts"]:
            continue
        dev = e["dev"]
        if dev.startswith("LABEL="):
            ref, path = dev.split("=", 1)[1], f"/dev/disk/by-label/{dev.split('=', 1)[1]}"
        elif dev.startswith(("UUID=", "PARTUUID=")):
            ref = dev.split("=", 1)[1].strip('"')
            path = f"/dev/disk/by-uuid/{ref}"
        elif dev.startswith("/dev/"):
            path = dev
        else:
            continue
        if lw_mount.resolve(state, dev) is None:
            probs.append(f"Dependency failed for {e['mp']}.\n[ TIME ] Timed out waiting for device {path}.")
    return probs


# --------------------------------------------------------------------------- units
def _enabled_for_boot(svc) -> bool:
    return svc.enabled in ("enabled", "enabled-runtime", "alias") and svc.loaded != "masked"


def start_units(state, shell) -> list[str]:
    from . import lw_sys
    s = lw_sys.sd(state)
    s["fail"].clear()
    s["pids"].clear()
    s["stopped_by_admin"][:] = []
    notes = []
    # reboot loads every unit from disk: no stale in-memory definition survives
    for u in list(state.services):
        _p, text = lw_sys.disk_unit(state, u)
        if text is not None and "ExecStart" in text:
            s["loaded"][u] = text
    for u in list(s["loaded"]):
        _p, text = lw_sys.disk_unit(state, u)
        if text is not None:
            s["loaded"][u] = text
    for svc in state.services.values():
        svc.active, svc.sub_state = "inactive", "dead"
    for name in sorted(state.services):
        svc = state.services[name]
        if not _enabled_for_boot(svc) or svc.active == "active":
            continue
        _p, disk = lw_sys.disk_unit(state, name)
        managed = disk is not None and "ExecStart" in (disk or "")
        if not managed:
            svc.active, svc.sub_state = "active", "running"
            continue
        ok_, _msgs = lw_sys.activate(state, shell, name)
        notes.append((name, ok_))
    boot(state)["started"] = [n for n, ok_ in notes if ok_] + [n for n, svc in sorted(state.services.items())
                                                              if svc.active == "active" and n not in {x for x, _ in notes}]
    return [f"{n}: {'started' if ok_ else 'FAILED'}" for n, ok_ in notes]


def _reset_sysctl(state) -> None:
    """Keys set with ``sysctl -w`` are lost at boot; /etc/sysctl.conf and /etc/sysctl.d are applied again."""
    store = getattr(state, "sysctl", None)
    if store is None:
        return
    for key, value in state.__dict__.pop("_sysctl_undo", {}).items():
        if value is None:
            store.pop(key, None)
        else:
            store[key] = value
    files = sorted(f for f in state.vfs if f.startswith("/etc/sysctl.d/") and f.endswith(".conf"))
    for name in [*files, "/etc/sysctl.conf"]:
        for line in (state.read_file(name) or "").splitlines():
            key, eq, value = line.partition("=")
            if eq and not key.strip().startswith(("#", ";")):
                store[key.strip()] = value.strip()


def _runtime_resets(state, shell) -> None:
    _reset_sysctl(state)
    # firewalld comes up from its permanent configuration: rules added at runtime only are lost
    state.firewall.runtime = copy.deepcopy(state.firewall.permanent)
    from . import lw_net, lw_rhel
    f = lw_net.fw(state)
    f["run"] = {z: {**v, "services": list(v["services"]), "ports": list(v["ports"]), "rich": list(v["rich"]), "sources": list(v["sources"])}
                for z, v in f["perm"].items()}
    f["ifaces_run"] = dict(f["ifaces_perm"])
    f["custom_loaded"] = lw_net.disk_services(state)
    f["default_zone"] = f.get("default_zone_perm", f["default_zone"])
    f["running"] = True
    rh = lx(state).get("rh", {})
    if "sysctl" in rh:
        rh["sysctl"]["runtime"] = lw_rhel.sysctl_persisted(state)
    state.__dict__.pop("sysctl", None)  # values set with `sysctl -w` are gone; the base shell re-reads /etc/sysctl.conf
    # SELinux: /etc/selinux/config decides
    cfg = state.read_file("/etc/selinux/config") or ""
    m = re.search(r"^SELINUX=(\w+)", cfg, re.M)
    if m:
        state.selinux_mode = {"enforcing": "Enforcing", "permissive": "Permissive", "disabled": "Disabled"}.get(m.group(1).lower(), "Enforcing")
    # hostname: /etc/hostname decides (a transient `hostname x` is lost)
    hn = (state.read_file("/etc/hostname") or "").strip()
    if hn:
        state.hostname = hn
        state.env["HOSTNAME"] = hn
    # addresses and routes: NetworkManager profiles on top of the boot baseline
    b = lx(state).get("boot", {})
    n = lw_net.net(state)
    base = b.get("base_net")
    if base:
        n["addrs"] = copy.deepcopy(base["addrs"])
        n["routes"] = copy.deepcopy(base["routes"])
    if n.get("nm"):
        act = n.get("active")
        names = [act] if act in n["nm"] else list(n["nm"])[:1]
        for nm in names:
            try:
                lw_net.nm_apply(state, nm)
            except Exception:  # noqa: BLE001 - a broken profile must not abort the boot
                pass
    if hasattr(state, "network_ifs") and n["addrs"]:  # no record of addresses: the adapters keep theirs
        for dev, info in state.network_ifs.items():
            if isinstance(info, dict):
                info["addrs"] = list(n["addrs"].get(dev, []))
    # mounts made by hand disappear (unless fstab lists them); every fstab entry is mounted again
    from . import lw_fs, lw_mount
    keep = {e["mp"] for e in fstab_entries(state)}
    ft = lw_fs.fs_table(state)
    for mp in [mp for mp, e in ft.items() if (e.get("runtime") or "opts" in e) and mp not in keep and mp not in lw_mount.BASELINE]:
        lw_mount.do_umount(state, mp)
    for e in fstab_entries(state):
        if e["mp"] in ft or e["fstype"] in PSEUDO or "noauto" in e["opts"]:
            continue
        # The root file system is never mounted over by a boot, and outside a graded lab nothing can have unmounted
        # /boot: mounting either again would hide the files that are already there.
        if e["mp"] == "/" or (e["mp"] == "/boot" and not lx(state).get("active")):
            continue
        try:
            lw_mount._try_mount_entry(state, e)  # noqa: SLF001
        except Exception:  # noqa: BLE001
            pass
    lw_mount.fstab_reloaded(state)
    # files deleted while open release their space when the holder dies; every non-systemd process is gone
    d = lx(state)
    d["open"], d["deleted_open"] = [], []
    d["proc"] = {}
    if "bulk" in d:
        for k in [k for k, v in d["bulk"].items() if isinstance(v, dict) and v.get("deleted")]:
            d["bulk"].pop(k, None)
    state.processes = [p for p in state.processes if p.pid in (1, 412)]
    from . import lw_sys
    lw_sys.sd(state)["pids"] = {}
    lw_sys.sd(state)["seen"] = {}
    state.pid_counter = 640
    state.current_user = "root"
    state.cwd = "/root"
    jobs = getattr(state, "jobs", None)
    if isinstance(jobs, list):
        jobs.clear()
    state.last_exit_code = 0


# --------------------------------------------------------------------------- the reboot
def reboot(shell, at: float | None = None) -> dict:
    """Perform the reboot on a graded lab world.  Returns {"emergency": bool, "problems": [...], "units": [...]}."""
    from . import lw_sys, lw_vuln
    state = shell.state
    b = boot(state)
    now = at or time.time()
    lw_vuln.on_reboot(state)  # a patched kernel starts running now
    b["history"][-1]["end"] = now
    b["n"] += 1
    b["id"] = _boot_id(state, b["n"])
    b["emergency"] = False
    b["started"] = []
    b["history"].append({"n": b["n"], "id": b["id"], "start": now, "kernel": getattr(state, "kernel", KERNEL), "end": None})
    state.boot_time = now
    for process in state.processes:  # a boot starts every process again, so all but init get another id
        if process.pid > 1:
            process.pid += 217
    # journal: volatile unless /var/log/journal exists
    j = lw_sys.journal(state)
    from . import lw_host
    persistent = lw_host.journald_is_persistent(state)
    for e in j:
        e.setdefault("b", b["n"] - 1)
    if not persistent:
        j[:] = []
    if lw_host.journald_storage(state) == "persistent" and "/var/log/journal" not in state.vfs:
        state.write_file("/var/log/journal/.keep", "")  # journald creates the directory for Storage=persistent
        state.vfs.pop("/var/log/journal/.keep", None)
        state._mkdir("/var/log/journal")  # noqa: SLF001
        state.vfs["/var/log/journal"].update({"mode": "2755", "owner": "root", "group": "systemd-journal"})
    removed = apply_tmpfiles(state)
    _runtime_resets(state, shell)
    lw_host.swap_boot(state)
    if "grub" in lx(state):
        from . import lw_rhel2
        lw_rhel2.grub_boot(state)
    for name, rec in lw_host.timers_state(state).items():
        rec["active"] = bool(rec.get("enabled"))
    lw_sys.jlog(state, "kernel", "kernel", f"Linux version {getattr(state, 'kernel', KERNEL)} (mockbuild@rhel9) #1 SMP PREEMPT_DYNAMIC", 6)
    lw_sys.jlog(state, "systemd", "systemd[1]", "systemd 252-18.el9 running in system mode", 6)
    probs = fstab_problems(state)
    for e in j:
        e.setdefault("b", b["n"])
    default_target = lw_sys.sd(state).get("default", "multi-user.target")
    if not probs and default_target in ("rescue.target", "emergency.target"):
        b["emergency"] = True
        b["rescue"] = default_target
        for svc in state.services.values():
            svc.active, svc.sub_state = "inactive", "dead"
        lw_sys.jlog(state, "systemd", "systemd[1]", f"Reached target {default_target.split('.')[0].capitalize()} Mode.", 6)
        return {"emergency": True, "problems": [], "units": [], "tmp_removed": len(removed), "rescue": default_target}
    if probs:
        b["emergency"] = True
        for p in probs:
            lw_sys.jlog(state, "systemd", "systemd[1]", p.replace("\n", " "), 3)
        lw_sys.jlog(state, "systemd", "systemd[1]", "Failed to mount /etc/fstab entries; emergency mode started.", 3)
        for svc in state.services.values():
            svc.active, svc.sub_state = "inactive", "dead"
        units: list[str] = []
    else:
        units = start_units(state, shell)
        if "rsyslog_loaded" in lx(state):
            from . import lw_rhel2
            lx(state)["rsyslog_loaded"] = lw_rhel2.rsyslog_text(state)
        lw_sys.jlog(state, "systemd", "systemd[1]", "Reached target Multi-User System.", 6)
    for e in j:
        e.setdefault("b", b["n"])
    return {"emergency": b["emergency"], "problems": probs, "units": units, "tmp_removed": len(removed)}


def leave_emergency(shell) -> Optional[str]:
    """`systemctl default` / `exit` in emergency mode: continue the boot if /etc/fstab is now sound."""
    from . import lw_sys
    state = shell.state
    b = boot(state)
    if not b.get("emergency"):
        return None
    probs = fstab_problems(state)
    if probs:
        return "Failed to start default.target: " + probs[0].replace("\n", " ")
    if lw_sys.sd(state).get("default", "multi-user.target") in ("rescue.target", "emergency.target"):
        return ""  # `systemctl default` isolates the default target, which is still rescue
    b["emergency"] = False
    start_units(state, shell)
    _runtime_resets_mounts_only(state, shell)
    lw_sys.jlog(state, "systemd", "systemd[1]", "Reached target Multi-User System.", 6)
    return ""


def _runtime_resets_mounts_only(state, shell) -> None:
    if hasattr(shell, "_mount_from_fstab"):
        try:
            shell._mount_from_fstab()
        except Exception:  # noqa: BLE001
            pass


def banner(result: dict, state) -> str:
    """Terminal text for the reconnect after a reboot."""
    out = ["\r\n\x1b[1;31mConnection closed — Lab Server is rebooting…\x1b[0m\r\n"]
    if result.get("rescue"):
        out.append(f"\x1b[1;33m*** {result['rescue'].split('.')[0].capitalize()} mode ***\x1b[0m\r\n")
        out.append("The default target is rescue/emergency: no services were started. Fix it with `systemctl set-default multi-user.target`, "
                   "then `systemctl default` or `reboot`.\r\n")
    elif result["emergency"]:
        out.append("\x1b[1;33m*** Emergency mode ***\x1b[0m\r\n")
        for p in result["problems"]:
            out.append("\x1b[1;31m[FAILED]\x1b[0m " + p.replace("\n", "\r\n") + "\r\n")
        out.append("You are in emergency mode. After logging in, type \"journalctl -xb\" to view system logs, \"systemctl reboot\" to "
                   "reboot, or fix /etc/fstab and run \"systemctl default\" to continue.\r\n")
    else:
        failed = [u for u in result["units"] if u.endswith("FAILED")]
        out.append("\x1b[1;32mConnected — Lab Server is up (new boot).\x1b[0m\r\n")
        for f in failed:
            out.append(f"\x1b[1;31m[FAILED]\x1b[0m Failed to start {f.split(':')[0]}.service.\r\n")
    return "".join(out)


# --------------------------------------------------------------------------- views used by uptime / who / last / journalctl
def fmt_boot(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))


def who_b(state) -> str:
    return f"         system boot  {fmt_boot(getattr(state, 'boot_time', time.time()))}"


def last_reboot(state) -> str:
    b = boot(state)
    lines = []
    now = time.time()
    for h in reversed(b["history"]):
        start = time.strftime("%a %b %e %H:%M", time.gmtime(h["start"]))
        if h["end"] is None:
            lines.append(f"reboot   system boot  {h['kernel'][:16]:<16} {start}   still running")
        else:
            end = time.strftime("%H:%M", time.gmtime(h["end"]))
            up = max(0, int(h["end"] - h["start"]))
            lines.append(f"reboot   system boot  {h['kernel'][:16]:<16} {start} - {end}  ({up // 3600:02d}:{up % 3600 // 60:02d})")
    first = time.strftime("%a %b %e %H:%M:%S %Y", time.gmtime(b["history"][0]["start"]))
    lines.append("")
    lines.append(f"wtmp begins {first}")
    _ = now
    return "\n".join(lines)


def list_boots(state) -> str:
    b = boot(state)
    from . import lw_host
    persistent = lw_host.journald_is_persistent(state)
    rows = b["history"] if persistent else b["history"][-1:]
    out = []
    total = len(rows)
    for i, h in enumerate(rows):
        idx = i - (total - 1)
        first = time.strftime("%a %Y-%m-%d %H:%M:%S UTC", time.gmtime(h["start"]))
        last = time.strftime("%a %Y-%m-%d %H:%M:%S UTC", time.gmtime(h["end"] or time.time()))
        out.append(f"{idx:>3} {h['id']} {first}—{last}")
    return "\n".join(out)
