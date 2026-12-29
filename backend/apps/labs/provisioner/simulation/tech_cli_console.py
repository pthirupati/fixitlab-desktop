"""Commands of a graded lab's own console, typed in the lab terminal.

The terminal runs them against the same session state the console shows and the checker grades, so what is done in either
place counts. Only commands the base shell does not have are taken, and only in labs of the matching console's registry.
"""
from __future__ import annotations

import re
import shlex

from .tech_cli import CmdOut, Usage

ONTAP = ("volume", "vserver", "aggr", "aggregate", "storage", "network", "lun", "snapmirror", "snapshot", "system", "cluster",
         "security", "qos", "export-policy", "igroup", "cifs", "nfs", "event", "job", "mount-test", "snaplock")
# workbench commands the terminal already runs on its own files and services
_OWN_SHELL = frozenset(("git", "docker", "curl", "openssl", "systemctl", "sudo", "kubectl", "nginx", "iptables", "ip6tables",
                        "iptables-restore", "ip6tables-restore", "visudo"))
_NMAP_KEYS = ("host", "port", "proto", "state", "service", "risk", "note")


def _sid(shell) -> str:
    return str(getattr(shell.state, "session_id", "") or "")


def _workbench(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import secops_engine

    secops_engine._ensure_session(sid, slug)  # noqa: SLF001
    res = secops_engine.apply_action(sid, "run", {"command": line})
    if not res.get("ok"):
        raise Usage(res.get("error") or "command failed")
    note = "\n(checked the project files in the workbench editor)" if line.split()[0] != "help" else ""
    return CmdOut((res.get("output") or "") + note, int(res.get("rc") or 0))


def _shellish(res: dict):
    text = res.get("stdout") or ""
    err = res.get("stderr") or ""
    if not res.get("ok") and not (text or err):
        err = res.get("error") or "command failed"
    return CmdOut("\n".join(x.rstrip("\n") for x in (text, err) if x), int(res.get("rc", 0 if res.get("ok") else 1) or 0))


def _openstack(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import openstack_engine

    entry = openstack_engine._ensure(sid, slug)  # noqa: SLF001
    if not entry["state"].get("session", {}).get("logged_in"):
        openstack_engine.apply_action(sid, "login", {})  # this shell has the project's RC file sourced
    return _shellish(openstack_engine.run_command(sid, line))


def _ontap(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import netapp_engine

    entry = netapp_engine._ensure(sid, slug)  # noqa: SLF001
    if not entry["state"].get("session", {}).get("logged_in"):
        netapp_engine.apply_action(sid, "login", {})
    return _shellish(netapp_engine.run_command(sid, line))


def _nmap(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import nmap_engine

    nmap_engine._ensure(sid, slug)  # noqa: SLF001
    words = line.split()
    if words[0] == "record":
        body = re.sub(r"^record\s+finding\s*:?", "", line).strip()
        pairs = dict(re.findall(r"(\w+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^,\s]+)", body))
        if not pairs or set(pairs) - set(_NMAP_KEYS):
            raise Usage("usage: record finding: host=IP, port=N, proto=tcp|udp, state=open, service=NAME, risk=low|medium|high")
        res = nmap_engine.apply_action(sid, "record_finding", {k: v.strip("\"'") for k, v in pairs.items()})
        if not res.get("ok"):
            raise Usage(res.get("error") or "finding was not recorded")
        return CmdOut(res.get("message", ""), 0)
    res = nmap_engine.apply_action(sid, "scan", {"command": line})
    if not res.get("ok"):
        raise Usage(res.get("error") or "scan failed")
    # -oN/-oG/-oX files are written by the scanner; show them in this filesystem too
    state = nmap_engine._ensure(sid, slug)["state"]  # noqa: SLF001
    for path, text in (state.get("files") or {}).items():
        if isinstance(text, str):
            shell.state.write_file(shell.state.resolve_path(path), text)
    scan = res.get("scan")
    return CmdOut((scan["output"] if scan else res.get("shell_output", "")).rstrip("\n"), 0)


def _wireshark(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import wireshark_engine
    from apps.vmware_sim.wireshark_labs import capture_for, findings_schema

    wireshark_engine._ensure(sid, slug)  # noqa: SLF001
    schema = findings_schema(slug, capture_for(slug))
    listing = "Findings of this lab (record finding <id> = <value>):\n" + "\n".join(f"  {f['id']:<20}{f['label']}" for f in schema)
    m = re.match(r"^record\s+(?:finding\s*:?\s*)?([\w.-]+)\s*=\s*(.+)$", line)
    if not m:
        raise Usage(listing)
    res = wireshark_engine.apply_action(sid, "record_finding", {"id": m[1], "value": m[2].strip().strip("\"'")})
    if not res.get("ok"):
        raise Usage(res.get("error", "not recorded") + "\n" + listing)
    return CmdOut(res.get("message", ""), 0)


def _psadmin(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import peoplesoft_engine

    peoplesoft_engine._ensure_session(sid, slug)  # noqa: SLF001
    res = peoplesoft_engine.apply_action(sid, "ps_cli", {"line": line})
    return CmdOut((res.get("output") or res.get("error") or "").rstrip("\n"), 0 if res.get("ok") else 1)


def _k8s(shell, sid: str, slug: str, line: str):
    from apps.vmware_sim import k8s_engine

    res = k8s_engine.run_command(sid, line, slug)
    return CmdOut(res.get("output", "").rstrip("\n"), int(res.get("exit_code", 0)))


def routes(slug: str) -> dict:
    """program name -> runner, for the console(s) that grade this lab."""
    from apps.vmware_sim import netapp_tasks  # noqa: F401  (registers the composite ONTAP labs)
    from apps.vmware_sim.k8s_labs import LABS as k8s
    from apps.vmware_sim.netapp_labs import LABS as netapp
    from apps.vmware_sim.nmap_labs import LABS as nmap
    from apps.vmware_sim.openstack_labs import LABS as openstack
    from apps.vmware_sim.peoplesoft_labs import LABS as peoplesoft
    from apps.vmware_sim.secops_labs import LABS as workbench, META
    from apps.vmware_sim.wireshark_labs import LABS as wireshark

    out: dict = {}
    if peoplesoft.has_lab(slug):
        out.update({"psadmin": _psadmin, "tmadmin": _psadmin})
    if workbench.has_lab(slug):
        out.update(dict.fromkeys(set(META[slug]["commands"]) - _OWN_SHELL, _workbench))
    if openstack.has_lab(slug):
        out["openstack"] = _openstack
    if slug in netapp or slug.startswith("ontap-"):              # the older ontap-* labs have the same console
        out.update(dict.fromkeys(ONTAP, _ontap))
    if nmap.has_lab(slug):
        out.update({"nmap": _nmap, "record": _nmap})
    if wireshark.has_lab(slug):
        out["record"] = _wireshark
    if k8s.has_lab(slug):
        out.update(dict.fromkeys(("helm",), _k8s))
    return out


def _siem_pipeline(line: str) -> bool:
    """``siem ... | stats count by x``: the stages are the query language's, not shell filters."""
    words = line.split()
    return words[:1] == ["siem"] and bool(re.search(r"\|\s*(stats|table)\s", line))


def install(shell) -> None:
    slug = (getattr(shell.state, "scenario_slug", "") or "").lower()
    if not slug:
        return
    table: dict = {}
    loaded = [False]

    def handler(parts: list[str], line: str):
        words = list(parts)
        text = line.strip()
        while words and words[0] == "sudo":
            words, text = words[1:], re.sub(r"^sudo\s+", "", text)
        sid = _sid(shell)
        if not words or not sid:
            return None
        if not loaded[0]:
            table.update(routes(slug))
            loaded[0] = True
        run = table.get(words[0].rsplit("/", 1)[-1])
        if run is None:
            return None
        if run is _nmap and words[0] == "nmap":
            text = ("sudo " if parts[0] == "sudo" else "") + shlex.join(words)
        try:
            return run(shell, sid, slug, text)
        except Usage as exc:
            return CmdOut(exc.message, exc.code)

    if "siem" in routes(slug):
        shell._own_pipe = _siem_pipeline
    shell.register_handler(handler)
