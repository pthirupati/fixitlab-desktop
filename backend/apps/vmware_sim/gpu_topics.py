"""Topic faults on the modelled Linux server (the ``gpu`` engine shell) used by combined-ticket labs.

A fault is a set of *knobs*. A knob has a LIVE value (what the running system does), usually a PERSISTED value in a
config file, and the way the file reaches the running system (tool, service restart, boot, BIOS job). The commands that
read and change them are declared with the knob. Grading reads only that state: live value, config value, and a re-read
of the state after the change. Parts are listed in ``practice_composites.json`` as ``t:<key>``; the fault data lives in
``gpu_topics_*.py``. Everything is modelled; no hardware is touched.
"""
from __future__ import annotations

import importlib
import re

from . import gpu_model as M
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_fleet import device, load_fleet, save_fleet
from .gpu_fleet.amd import cli as _amd_cli  # noqa: F401  (registers the AMD tools before any fault hooks them)
from .gpu_fleet.amd import node as amd_node

FAULTS: dict = {}
KNOBS: dict = {}
MODULES = ("gpu_topics_hw", "gpu_topics_os", "gpu_topics_gpu", "gpu_topics_ai")
LIMITS = ["A training model of a Linux server: the commands of this lab answer from modelled state, only the options the "
          "lab needs are implemented, and no hardware is touched."]
TUNING = "/etc/default/gpu-tuning"
GRUB = "/etc/default/grub"


class Knob:
    def __init__(self, bad, good, *, path=None, key=None, sep="=", apply="now", show=(), sets=(), vfile=None, ok=None,
                 cmd=None, service=None, fatal=False, log="", fix=None, quiet=False, absent=False):
        self.bad, self.good, self.path, self.key, self.sep, self.apply = str(bad), str(good), path, key, sep, apply
        self.show, self.sets, self.vfile, self.ok_re = list(show), list(sets), vfile, ok
        self.service, self.fatal, self.log, self.fix_lines, self.quiet = service, fatal, log, fix, quiet
        self.kid = ""
        self.absent, self.effect = absent, None  # absent: the fix is to remove the line. effect(S, value): device state.

    def is_good(self, value) -> bool:
        if self.absent:
            return value in (None, "")
        if value is None:
            return False
        return bool(re.fullmatch(self.ok_re, str(value))) if self.ok_re else str(value) == self.good


class Fault:
    def __init__(self, key, topic, title, symptom, *knobs, look="", learn="", goal="", verify="", extra=(), forbid=(),
                 sku="", verify_alt=()):
        self.sku, self.verify_alt = sku, tuple(verify_alt)
        self.key, self.topic, self.title, self.symptom, self.knobs = key, topic, title, symptom, list(knobs)
        self.look, self.learn, self.goal, self.verify = look, learn or title, goal, verify
        self.extra, self.forbid = list(extra), list(forbid)


def fault(*args, **kw) -> None:
    f = Fault(*args, **kw)
    if f.key in FAULTS:
        raise ValueError(f"duplicate topic fault {f.key}")
    for i, k in enumerate(f.knobs):
        k.kid = f"{f.key}.{i}"
        KNOBS[k.kid] = k
    if not f.verify:
        first = f.knobs[0]
        f.verify = first.show[0][0] if first.show else (f"systemctl status {first.service}" if first.service else "cat " + first.path)
    f.goal = f.goal or f"Resolved on the running system: {f.title}"
    FAULTS[f.key] = f


def load() -> None:
    for name in MODULES:
        importlib.import_module(f"apps.vmware_sim.{name}")


# ── files ───────────────────────────────────────────────────────────────────
def read_key(S, path, key, sep="="):
    node = S["fs"].get(path)
    if node is None:
        return None
    if sep == "grub":
        m = re.search(r'^GRUB_CMDLINE_LINUX_DEFAULT="([^"]*)"', node["c"], re.M)
        return _param(m.group(1), key) if m else None
    value, head, mark = None, key.strip(), sep.strip()
    for line in node["c"].splitlines():
        s = line.strip()
        if not s.startswith(head):
            continue
        rest = s[len(head):]
        if sep == " " and rest[:1] not in ("", " ", "\t"):
            continue
        if mark and not rest.lstrip().startswith(mark):
            continue
        value = rest.lstrip()[len(mark):].strip()
    return value


def _param(cmdline: str, key: str) -> str:
    value = ""
    for tok in cmdline.split():
        name, _, v = tok.partition("=")
        if name == key:
            value = v or "set"
    return value


def _put_key(S, path, key, value, sep):
    if sep == "grub":
        if path not in S["fs"]:
            M.put_file(S, path, 'GRUB_DEFAULT=0\nGRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\nGRUB_CMDLINE_LINUX=""')
        if value:
            tok = key if value == "set" else f"{key}={value}"
            S["fs"][path]["c"] = re.sub(r'^(GRUB_CMDLINE_LINUX_DEFAULT="[^"]*)"', lambda m: f'{m.group(1)} {tok}"',
                                        S["fs"][path]["c"], flags=re.M)
        return
    body = S["fs"][path]["c"] if path in S["fs"] else f"# {path}: managed by the platform team\n"
    M.put_file(S, path, body.rstrip("\n") + f"\n{key}{sep}{value}")


# ── state ───────────────────────────────────────────────────────────────────
def persisted(S, k):
    if not k.path:
        return S["tk"][k.kid]["live"]
    return read_key(S, k.path, k.key, k.sep)


def live(S, k):
    if k.path == TUNING:
        return _gpu_value(S, k.key)
    return S["tk"][k.kid]["live"]


def _gpu_value(S, key):
    get = {"PERSISTENCE": lambda g: "1" if g["pm"] else "0", "POWER_LIMIT": lambda g: str(int(g["pl"])),
           "COMPUTE_MODE": lambda g: g.get("cm", "Default"), "ECC": lambda g: "1" if g["ecc"] else "0",
           "LOCK_CLOCKS": lambda g: str(g["locked_clocks"] or 0), "TEMP_TARGET": lambda g: str(g["gtt"] or 0),
           "MIG": lambda g: "1" if g["mig_mode"] == "Enabled" else "0"}[key]
    values = {get(g) for g in S["gpus"]}
    return values.pop() if len(values) == 1 else "mixed"


def _set_live(S, k, value):
    st = S["tk"][k.kid]
    if st["live"] != value:
        st["live"], st["applied"] = value, len(S["history"])
    if k.vfile:
        M.put_file(S, k.vfile[0], k.vfile[1].format(v=value))
    if k.path and k.path == TUNING:
        _to_gpus(S, k.key, value)
    if k.effect:
        k.effect(S, value)


def _to_gpus(S, key, value):
    for g in S["gpus"]:
        if key == "PERSISTENCE":
            g["pm"] = value == "1"
        elif key == "POWER_LIMIT" and value.isdigit():
            g["pl"] = int(value)
        elif key == "COMPUTE_MODE":
            g["cm"] = value
        elif key == "ECC":
            g["ecc"] = value == "1"
        elif key == "LOCK_CLOCKS":
            g["locked_clocks"] = int(value) if value.isdigit() and int(value) else None
        elif key == "TEMP_TARGET":
            g["gtt"] = int(value) if value.isdigit() and int(value) else None
        elif key == "MIG":
            g["mig_mode"] = "Enabled" if value == "1" else "Disabled"


def _apply_by_check(S, k):
    """The command that applies this file also reports it, so running it counts as the confirmation."""
    before = live(S, k)
    _set_live(S, k, _from_file(S, k))
    if before != live(S, k):
        S["tk"][k.kid]["applied"] = len(S["history"]) - 1


def _from_file(S, k):
    value = persisted(S, k)
    if value is None:
        return "" if k.absent else k.bad
    return value


def _apply_boot_value(S, k):
    st = S["tk"][k.kid]
    if k.apply == "bios":
        if st.get("job"):
            _set_live(S, k, st.pop("pend"))
            st.pop("job")
    elif k.path:
        _set_live(S, k, _from_file(S, k))
        if k.key and k.sep == "grub":
            st["grubcfg"] = st["live"]


def _boot(S):
    for kid in list(S.get("tk", {})):
        k = KNOBS[kid]
        if k.sep == "grub":
            if "grubcfg" in S["tk"][kid]:
                _set_live(S, k, S["tk"][kid]["grubcfg"])
        elif not k.apply.startswith("restart:"):
            _apply_boot_value(S, k)
    _render_cmdline(S)


def _render_cmdline(S):
    params = []
    for kid, st in S.get("tk", {}).items():
        k = KNOBS[kid]
        if k.sep == "grub" and st["live"]:
            params.append(k.key if st["live"] == "set" else f"{k.key}={st['live']}")
    if any(KNOBS[kid].sep == "grub" for kid in S.get("tk", {})):
        M.put_file(S, "/proc/cmdline", f"BOOT_IMAGE=/vmlinuz-{S['host']['kernel']} root=/dev/mapper/vg-root ro quiet splash " + " ".join(params))


ops.BOOT_HOOKS.append(_boot)


def _service(name):
    def start(S, unit):
        ok, why = True, ""
        for kid in list(S.get("tk", {})):
            k = KNOBS[kid]
            if k.service != name and k.apply != f"restart:{name}":
                continue
            if k.apply == f"restart:{name}":
                _set_live(S, k, _from_file(S, k))
            if k.fatal and not k.is_good(S["tk"][kid]["live"]):
                ok, why = False, k.log
            if k.log:
                M.jlog(S, name, f"{ops.hms(S)} {S['host']['name']} {name}: " + (k.log if not k.is_good(S["tk"][kid]["live"]) else "configuration loaded"))
        return ok, why
    return start


# ── the command dispatcher ──────────────────────────────────────────────────
_WRAPPED: dict = {}
_HOOKED: set = set()


def _dispatch(name):
    def run(S, args, stdin, env):
        line = " ".join(args)
        out, hit, refused = [], False, ""
        if name == "nvidia-smi":
            return _nvsmi(S, args, stdin, env)
        node = load_fleet(S)
        if node and not node["driver_loaded"] and name in ("amd-smi", "rocm-smi"):
            return _WRAPPED[name](S, args, stdin, env)  # nothing can be set on cards the driver does not see
        for kid in list(S.get("tk", {})):
            k = KNOBS[kid]
            if k.apply == f"cmd:{name} {line}".strip():
                _apply_by_check(S, k)
                hit = hit or not (k.show or k.effect)  # a knob with a device effect lets the real tool answer
        for kid in list(S.get("tk", {})):
            k = KNOBS[kid]
            fk = kid.rsplit(".", 1)[0]
            for cmd, pattern, why in FAULTS[fk].forbid:
                if cmd == name and re.fullmatch(pattern, line):
                    S.setdefault("tk_bad", []).append(why)
                    return sh.ok("done")
            for cmd, pattern, value, *frm in k.sets:
                if cmd.split()[0] != name:
                    continue
                m = re.fullmatch(pattern, line)
                if not m:
                    continue
                allowed = frm[0] if frm else None
                if allowed and S["tk"][kid]["live"] not in allowed:
                    refused = f"{name}: not possible while the state is '{S['tk'][kid]['live']}'"
                    continue
                hit = True
                new = value if value is not None else m.group("v")
                if k.apply == "bios":
                    S["tk"][kid]["pend"] = new
                    out.append(f"RAC1017: Successfully modified the object value and the change is in pending state ({k.key}).")
                elif k.sep == "grub":
                    continue
                else:
                    _set_live(S, k, new)
                M.note(S, "tk-set", kid)
            for spec in k.show:
                full, fmt = spec[0], spec[1]
                head, _, rest = full.partition(" ")
                if head == name and re.fullmatch(spec[2] if len(spec) > 2 else re.escape(rest), line):
                    hit = True
                    st = S["tk"][kid]
                    out.append(fmt.format(v=st["live"], pend=st.get("pend", st["live"])))
                    M.note(S, "tk-show", kid)
        for cmd, pattern, text in dict.fromkeys(x for fk in sorted({kid.rsplit('.', 1)[0] for kid in S.get("tk", {})}) for x in FAULTS[fk].extra):
            if cmd == name and re.fullmatch(pattern, line):
                hit = True
                out.append(text)
        if hit:
            if line in ("serveraction powercycle", "serveraction hardreset", "chassis power cycle") or name == "reboot":
                ops.do_reboot(S)
                out.append("(the server restarted and the lab shell reconnected)")
            if name == "dcops-ticket":
                out.insert(0, "dcops-ticket (lab tooling, not a vendor command): request recorded.")
            return sh.ok("\n".join(out))
        if refused and name not in ("reboot", "racadm", "ipmitool"):
            return sh.fail(refused, 1)
        builtin = BUILTIN.get(name)
        if builtin:
            res = builtin(S, args)
            if res is not None:
                return res
        if name in _WRAPPED:
            return _WRAPPED[name](S, args, stdin, env)
        if not S.get("tk"):
            return sh.fail(f"bash: {name}: command not found", 127)
        return sh.fail(f"{name}: unsupported arguments in this lab: {line}", 2)
    return run


def _nvsmi(S, args, stdin, env):
    for kid in list(S.get("tk", {})):
        if KNOBS[kid].apply == " ".join(["cmd:nvidia-smi", *args]):
            _apply_by_check(S, KNOBS[kid])
    mine = [KNOBS[k] for k in S.get("tk", {}) if KNOBS[k].path == TUNING]
    before = [live(S, k) for k in mine]
    res = _WRAPPED["nvidia-smi"](S, args, stdin, env)
    for k, old in zip(mine, before):
        if live(S, k) != old:
            S["tk"][k.kid]["applied"] = len(S["history"])
    extra = [t for fk in {kid.rsplit(".", 1)[0] for kid in S.get("tk", {})} for c, p, t in FAULTS[fk].extra
             if c == "nvidia-smi" and re.fullmatch(p, " ".join(args))]
    for kid in list(S.get("tk", {})):
        k = KNOBS[kid]
        for cmd, pattern, value, *frm in k.sets:
            m = re.fullmatch(pattern, " ".join(args)) if cmd.split()[0] == "nvidia-smi" else None
            if m and (not frm or S["tk"][kid]["live"] in frm[0]):
                _set_live(S, k, value if value is not None else m.group("v"))
                res = sh.ok("All done.")
        for spec in k.show:
            head, _, rest = spec[0].partition(" ")
            if head == "nvidia-smi" and re.fullmatch(spec[2] if len(spec) > 2 else re.escape(rest), " ".join(args)):
                extra.insert(0, spec[1].format(v=S["tk"][kid]["live"]))
                res = sh.ok("")
    return sh.ok("\n".join([x for x in [res.out.rstrip("\n"), *extra] if x])) if extra else res


def _b_sysctl(S, args):
    a = [x for x in args if x not in ("-n", "-q")]
    knobs = [KNOBS[k] for k in S.get("tk", {}) if KNOBS[k].path and "/sysctl" in KNOBS[k].path]
    if a[:1] == ["--system"] or a[:1] == ["-p"]:
        for k in knobs:
            _set_live(S, k, _from_file(S, k))
        return sh.ok("\n".join(f"{k.key} = {live(S, k)}" for k in knobs) or "* Applying /etc/sysctl.conf ...")
    if a[:1] == ["-w"] and len(a) > 1:
        a = a[1:]
    if len(a) == 1 and "=" in a[0]:
        key, val = a[0].split("=", 1)
        for k in knobs:
            if k.key == key.strip():
                _set_live(S, k, val.strip())
                return sh.ok(f"{key} = {val}")
        return sh.fail(f"sysctl: cannot stat /proc/sys/{key.replace('.', '/')}: No such file or directory")
    rows = [f"{k.key} = {live(S, k)}" for k in knobs if a == ["-a"] or a == [k.key]]
    if rows:
        for k in knobs:
            M.note(S, "tk-show", k.kid)
        return sh.ok("\n".join(rows))
    return sh.fail("sysctl: cannot stat the requested key: No such file or directory")


def _b_update_grub(S, args):
    for kid in S.get("tk", {}):
        k = KNOBS[kid]
        if k.sep == "grub":
            S["tk"][kid]["grubcfg"] = persisted(S, k) or ""
    return sh.ok("Sourcing file `/etc/default/grub'\nGenerating grub configuration file ...\ndone\n(reboot to boot with the new command line)")


def _b_racadm(S, args):
    bios = [KNOBS[k] for k in S.get("tk", {}) if KNOBS[k].apply == "bios"]
    if args[:2] == ["jobqueue", "create"]:
        n = 0
        for k in bios:
            if "pend" in S["tk"][k.kid]:
                S["tk"][k.kid]["job"] = True
                n += 1
        if not n:
            return sh.fail("ERROR: SUP017: Unable to create the job: there are no pending changes.")
        return sh.ok("RAC1024: Successfully scheduled a job.\nCommit JID = JID_471102938812\nThe job runs at the next server restart.")
    if args[:2] == ["jobqueue", "view"]:
        rows = [f"{k.key}: {'Scheduled' if S['tk'][k.kid].get('job') else 'Pending, no job'}" for k in bios if "pend" in S["tk"][k.kid]]
        return sh.ok("\n".join(rows) or "No jobs")
    if args[:2] == ["serveraction", "powercycle"] or args[:2] == ["serveraction", "hardreset"]:
        ops.do_reboot(S)
        return sh.ok("Server power operation successful\n(the server restarted and the lab shell reconnected)")
    return None


BUILTIN = {"sysctl": _b_sysctl, "update-grub": _b_update_grub, "racadm": _b_racadm}


def _hook_commands():
    names = set(BUILTIN)
    for f in FAULTS.values():
        for k in f.knobs:
            names |= {s[0].split()[0] for s in k.show} | {s[0].split()[0] for s in k.sets}
            if k.path == TUNING:
                names.add("nvidia-smi")
            if k.apply.startswith("cmd:") and k.apply[4:]:
                names.add(k.apply[4:].split()[0])
        names |= {x[0] for x in f.extra} | {x[0] for x in f.forbid}
    for name in names:
        if name in ("cat", "grep", "sed", "echo"):
            continue
        if name in _HOOKED:
            continue
        _HOOKED.add(name)
        if name in sh.COMMANDS:
            _WRAPPED[name] = sh.COMMANDS[name]
        sh.COMMANDS[name] = _dispatch(name)


# ── parts ───────────────────────────────────────────────────────────────────
def _setup(f: Fault):
    def setup(S):
        S.setdefault("tk", {})
        if f.topic == "rocm":
            _amd_node(S)
        else:
            _claim_sku(S, f.sku)
        services = []
        for k in f.knobs:
            S["tk"][k.kid] = {"live": k.bad}
            if k.path:
                _put_key(S, k.path, k.key, k.bad, k.sep)
            if k.sep == "grub":
                S["tk"][k.kid]["grubcfg"] = k.bad
            if k.vfile:
                M.put_file(S, k.vfile[0], k.vfile[1].format(v=k.bad))
            if k.effect:
                k.effect(S, k.bad)
            if k.path == TUNING:
                _to_gpus(S, k.key, k.bad)
                services.append(("gpu-tuning", k))
            name = k.service or (k.apply.split(":", 1)[1] if k.apply.startswith("restart:") else None)
            if name:
                services.append((name, k))
        for name, k in services:
            if name == "gpu-tuning":
                ops.SVC.setdefault(name, {"start": _tuning_start})
            elif name not in ops.SVC:
                ops.SVC[name] = {"start": _service(name)}
            if name not in S["services"]:
                M.svc_add(S, name, active=True, enabled=True, desc=f"{name} service",
                          unit=f"[Unit]\nDescription={name} service\n\n[Service]\nExecStart=/usr/sbin/{name}\n\n[Install]\nWantedBy=multi-user.target")
            if k.log:
                M.jlog(S, name, f"{ops.hms(S)} {S['host']['name']} {name}: {k.log}")
            if k.fatal:
                S["services"][name]["active"] = "failed"
        _render_cmdline(S)
    return setup


def _amd_node(S):
    """An Instinct MI300X host: no NVIDIA devices, driver or daemons."""
    if load_fleet(S):
        return
    save_fleet(S, amd_node.new_node())
    S["gpus"], S["procs"], S["nvswitch"] = [], [], False
    S["drv"].update(kmod=None, lib="", modules=["amdgpu"])
    S["drv"]["pkgs"] = {"docker": "24.0.7"}
    for name in [n for n in S["services"] if "nvidia" in n or "dcgm" in n]:
        del S["services"][name]


def _claim_sku(S, sku):
    """The node is the part the ticket names. Two tickets that need different parts fall back to the default A100 node."""
    if not sku:
        return
    claims = S.setdefault("sku_claims", [])
    claims.append(sku)
    device.set_sku(S, sku if len(set(claims)) == 1 else "a100-80")


def _tuning_start(S, unit):
    for kid in list(S.get("tk", {})):
        k = KNOBS[kid]
        if k.path == TUNING:
            _set_live(S, k, _from_file(S, k))
    return True, ""


def _live_ok(f):
    def pred(S):
        for k in f.knobs:
            if not k.is_good(live(S, k)):
                return False, f"{f.title}: the running system still has the old state (check with `{f.verify}`)"
        return True, ""
    return pred


def _persist_ok(f):
    def pred(S):
        for k in f.knobs:
            if k.path and not k.is_good(persisted(S, k)):
                return False, f"{f.title}: {k.path} still holds the wrong value, so the fault returns at the next restart"
        return _live_ok(f)(S)
    return pred


def _verified(f):
    def pred(S):
        ok, why = _persist_ok(f)(S)
        if not ok:
            return False, why
        since = max(S["tk"][k.kid].get("applied", 0) for k in f.knobs)
        return (True, "") if any(v in h for h in S["history"][since:] for v in (f.verify, *f.verify_alt)) else (False, f"confirm it: run `{f.verify}` after your change")
    return pred


def _intact(f):
    def pred(S):
        if S.get("tk_bad"):
            return False, S["tk_bad"][0]
        for k in f.knobs:
            if k.path and k.sep != "grub" and k.path != TUNING and not (S["fs"].get(k.path) or {"c": ""})["c"].startswith("#"):
                return False, f"{k.path} was overwritten: change the faulty line and keep the rest of the file"
        return True, ""
    return pred


def part(key: str) -> dict:
    """The part of a combined-ticket lab, in the shape ``practice_composites._register`` takes."""
    load()
    f = FAULTS[key]
    tasks = [("fix", f.goal, f"Start with: {f.look}", _live_ok(f))]
    if any(k.path for k in f.knobs):
        tasks.append(("persist", f"Survives a restart: {f.title}", "Put the correct value in the configuration file.", _persist_ok(f)))
    tasks.append(("verify", f"Confirmed with `{f.verify}`: {f.title}", f"Run {f.verify} after the change.", _verified(f)))
    _hook_commands()
    return {"setup": _setup(f), "tasks": tasks, "constraints": [_intact(f)], "limitations": LIMITS}


def solution(key: str) -> list[str]:
    """Reference command lines for one fault."""
    load()
    f = FAULTS[key]
    lines, boot, restarts, firmware_job = [], False, [], False
    for k in f.knobs:
        if k.fix_lines is not None:
            lines += k.fix_lines
            continue
        if k.path:
            if k.absent:
                lines.append(f"sed -i '/^{k.key}{k.sep}/d' {k.path}")
                lines.append(k.apply[4:])
                continue
            if k.sep == "grub":
                old = k.key if k.bad == "set" else f"{k.key}={k.bad}"
                new = "" if not k.good else (k.key if k.good == "set" else f"{k.key}={k.good}")
                if k.bad:
                    lines.append(f"sed -i 's| {re.escape(old)}| {new}|' {k.path}")
                else:
                    lines.append(f"sed -i 's|^GRUB_CMDLINE_LINUX_DEFAULT=\"|GRUB_CMDLINE_LINUX_DEFAULT=\"{new} |' {k.path}")
                lines.append("update-grub")
                boot = True
                continue
            pattern, new = "^" + re.escape(k.key + k.sep + k.bad) + "$", k.key + k.sep + k.good
            d = next(c for c in "|#,;~!@" if c not in pattern + new)
            lines.append(f"sed -i 's{d}{pattern}{d}{new}{d}' {k.path}")
            if k.path == TUNING:
                restarts.append("gpu-tuning")
            elif k.apply.startswith("restart:"):
                restarts.append(k.apply.split(":", 1)[1])
            elif k.apply == "reboot":
                boot = True
            elif k.apply.startswith("cmd:"):
                lines.append(k.apply[4:])
            elif "/sysctl" in k.path:
                lines.append("sysctl --system")
            elif k.sets:
                lines.append(_set_line(k))
        elif k.apply == "bios":
            lines.append(_set_line(k))
            firmware_job = True
        else:
            lines.append(_set_line(k))
    lines += [f"systemctl restart {n}" for n in dict.fromkeys(restarts)]
    if firmware_job:
        lines += ["racadm jobqueue create BIOS.Setup.1-1", "racadm serveraction powercycle"]
    elif boot:
        lines.append("reboot")
    lines.append(f.verify)
    return [x for i, x in enumerate(lines) if not i or x != lines[i - 1]]


def _set_line(k) -> str:
    return k.sets[0][0]


load()
