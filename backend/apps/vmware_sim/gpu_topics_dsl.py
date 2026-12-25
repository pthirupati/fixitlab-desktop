"""Short constructors for the knob kinds used by the ``gpu_topics_*`` fault data."""
from __future__ import annotations

import re

from .gpu_topics import GRUB, TUNING, Knob, fault  # noqa: F401


def sysctl(key, bad, good):
    return Knob(bad, good, path="/etc/sysctl.d/99-site.conf", key=key, sep=" = ", show=[(f"sysctl {key}", key + " = {v}")])


def grub(param, bad, good):
    return Knob(bad, good, path=GRUB, key=param, sep="grub", apply="reboot")


def mod(module, param, bad, good):
    path = f"/etc/modprobe.d/{module}.conf"
    return Knob(bad, good, path=path, key=f"options {module} {param}", apply="reboot",
                vfile=(f"/sys/module/{module}/parameters/{param}", "{v}"))


def svc(service, path, key, bad, good, sep="=", log="", fatal=False, ok=None):
    return Knob(bad, good, path=path, key=key, sep=sep, apply=f"restart:{service}", service=service, log=log, fatal=fatal, ok=ok)


def conf(path, key, bad, good, sep=": ", check="", ok=None):
    """A file that a tool reads each time it runs; ``check`` is the command that applies and reports it."""
    return Knob(bad, good, path=path, key=key, sep=sep, apply="cmd:" + check,
                show=[(check, key.strip().replace("{", "{{").replace("}", "}}") + " = {v}")], ok=ok)


def bios(attr, bad, good):
    group = attr.rsplit(".", 1)[0]
    name = attr.rsplit(".", 1)[1]
    line = f"racadm set {attr} {good}"
    return Knob(bad, good, key=attr, apply="bios",
                show=[(f"racadm get {attr}", name + "={v} (pending: {pend})"), (f"racadm get {group}", name + "={v} (pending: {pend})")],
                sets=[(line, f"set {re.escape(attr)} (?P<v>\\S+)", None)])


def idrac(attr, bad, good):
    group, name = attr.rsplit(".", 1)
    return Knob(bad, good, show=[(f"racadm get {attr}", name + "={v}"), (f"racadm get {group}", name + "={v}")],
                sets=[(f"racadm set {attr} {good}", f"set {re.escape(attr)} (?P<v>\\S+)", None)])


def tool(show, out, set_cmd, pattern, bad, good, *, path=None, key=None, sep="=", value=None, vfile=None, ok=None):
    """A runtime setting changed by ``set_cmd`` and, when ``path`` is given, also persisted there."""
    return Knob(bad, good, path=path, key=key, sep=sep, show=[(show, out)], sets=[(set_cmd, pattern, value)], vfile=vfile, ok=ok)


def act(show, out, bad, good, *steps, ok=None, vfile=None):
    """A state machine: each step is (example command, argument regex, new state, allowed old states)."""
    sets = [(c, p, v, frm) for c, p, v, frm in steps]
    return Knob(bad, good, show=[(show, out)], sets=sets, fix=[s[0] for s in steps], ok=ok, vfile=vfile)


def nvsmi(key, bad, good, flag):
    """A GPU setting applied at boot from /etc/default/gpu-tuning and changeable with ``nvidia-smi <flag>``."""
    return Knob(bad, good, path=TUNING, key=key, sep="=")
