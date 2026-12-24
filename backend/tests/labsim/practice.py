"""Practice (unscored) labs: they must start, respond, understand their own documented commands and refuse to score."""
from __future__ import annotations

import re
import traceback

from .harness import POWERED_OFF, console_url

# What a shell or simulator prints when it did not understand the command.
NOT_UNDERSTOOD = re.compile(
    r"command not found|not recognized as|unknown command|unrecognized (command|subcommand|option|arguments?)|"
    r"invalid choice|unknown subcommand|not (yet )?(supported|implemented|simulated|modelled|available) (in|by) (this|the) "
    r"(lab|simulator|simulation|terminal)|is not a \w+ command|: OK \(|\(simulated\)|command completed \(lab\)|package \(lab\)|^(ansible\S*|virsh|nmcli|rpm)\b.*: OK$|unrecognized command or arguments|no such command|is not in the 'az|is not a docker command|Invalid combination of input|Invalid command '|No such file or directory|Traceback \(most recent call last\)",
    re.IGNORECASE)
PLACEHOLDERS = {"# your fix command here", "open playground", "draft prompt", "submit"}

# technology -> console the lab page opens beside the terminal
CONSOLES = {
    "kubernetes": "k8s", "docker": "docker", "terraform": "terraform", "baremetal": "baremetal", "datacenter": "datacenter",
    "commvault": "commvault", "dellemc": "dellemc", "netapp": "netapp", "openstack": "openstack", "peoplesoft": "peoplesoft",
    "azure": "azure", "gcp": "gcp", "aws": "aws", "nmap": "nmap", "wireshark": "wireshark", "soc": "soc", "windows": "windows",
    "vmware": "", "prometheus": "monitoring", "grafana": "monitoring", "opentelemetry": "monitoring", "gitops": "cicd",
    "devops": "cicd",
}


def commands(data: dict) -> list[str]:
    seen = [str(c) for c in ((data.get("solution") or {}).get("commands_run") or [])]
    seen += [str(s.get("command") or "") for s in ((data.get("guided_mode") or {}).get("steps") or []) if isinstance(s, dict)]
    return [c for c in dict.fromkeys(c.strip() for c in seen) if c and c not in PLACEHOLDERS]


def console_for(scenario, data) -> str | None:
    if scenario.slug.startswith("academy-aws-"):
        return None
    for prefix, console in (("otel-", "otel"), ("mesh-", "mesh")):
        if scenario.slug.startswith(prefix):
            return console
    return CONSOLES.get(data.get("_tech"))


def printed(output: str, typed: str) -> str:
    """What the command printed, without the terminal's echo of what was typed."""
    return output.split("\n", 1)[1] if output.startswith(typed[:20]) and "\n" in output else output


def power_on(runner, sid) -> str:
    """Start the stopped guest from its console, as the closed terminal tells the learner to. Returns a problem or ""."""
    from apps.labs.provisioner.simulation.server_identity import list_servers
    off = [s["id"] for s in list_servers(sid) if s.get("power") == "off"]
    for server in off:
        kind, _, ident = server.partition("-")
        console, action, payload = {"vmware": ("", "power_on", {"vm_id": ident}),
                                    "aws": ("aws", "start_instance", {"instance_id": ident})}.get(kind, (None, None, None))
        if console is None:
            return f"no console action known for {server}"
        code, body = runner.client.call("post", console_url(console, sid) + "action/", {"action": action, "payload": payload})
        if console == "" and "is not connected" in str(body):
            # the lab's own fault is a disconnected ESXi host: reconnect it first, as the learner must
            _, state = runner.client.call("get", console_url("", sid))
            vm = next(v for v in state["inventory"]["vms"] if v["id"] == ident)
            runner.client.call("post", console_url("", sid) + "action/", {"action": "reconnect_host", "payload": {"host_id": vm["host_id"]}})
            code, body = runner.client.call("post", console_url("", sid) + "action/", {"action": action, "payload": payload})
        if code != 200 or body.get("ok") is False:
            return f"{action} {server}: HTTP {code} {str(body)[:160]}"
    if not off:
        runner.terminal(sid, ["ipmitool chassis power on"])      # out of band: works while the chassis is off
    return ""


def run(runner, scenario, data) -> dict:
    result = {"slug": scenario.slug, "tech": scenario.technology.slug, "scored": False, "failures": [], "commands": {}}
    fail = result["failures"].append
    client, sid = runner.client, None
    try:
        code, detail = client.call("get", f"/api/scenarios/{scenario.slug}/")
        if code != 200 or not detail.get("description") or detail.get("is_practice") is not True:
            fail(f"detail: HTTP {code}")
        sid = runner.start(scenario, result)
        if not sid:
            return result
        code, hints = client.call("get", f"/api/labs/{sid}/hints/")
        if code != 200 or not hints.get("total_hints"):
            fail(f"hints: HTTP {code} none")
        if scenario.coding_mode:
            code, spec = client.call("get", f"/api/labs/{sid}/coding-spec/")
            spec = spec.get("spec") or {}
            if code != 200 or not (spec.get("files") or spec.get("prompt_config")):
                fail(f"coding-spec: HTTP {code} empty")
            url = "prompt-validate" if spec.get("kind") == "prompt" else "code-validate"
            code, verdict = client.call("post", f"/api/labs/{sid}/{url}/", {"code": "print(1)", "submissions": {"a": "b"}})
        else:
            lines = commands(data)
            out = runner.terminal(sid, ["echo fxl-alive"])
            said = printed(out[1][1], "echo fxl-alive")
            if POWERED_OFF in said:
                result["note"] = "terminal closed until the guest is powered on"
                problem = power_on(runner, sid)
                # the first line after power-on is taken by the boot and reconnect messages
                said = printed(runner.terminal(sid, ["echo wake", "echo fxl-alive"])[2][1], "echo fxl-alive")
                if problem or "fxl-alive" not in said:
                    fail(f"terminal stays closed after powering on: {problem or said[-160:]!r}")
            elif "System halted" in said:
                result["note"] = "halted until the boot loader is repaired"
            elif "grub" in said.lower():
                result["note"] = "starts at the boot loader"
            elif "fxl-alive" not in said:
                fail(f"terminal does not respond: {said[-160:]!r}")
            for line, output in runner.terminal(sid, lines)[1:]:
                text = printed(output, line)
                bad = NOT_UNDERSTOOD.search(text)
                if bad:
                    shown = " ".join(text.split())[:160]
                    result["commands"][line] = shown
                    fail(f"command not understood: {line!r} -> {shown}")
            console = console_for(scenario, data)
            if console is not None:
                code, state = client.call("get", console_url(console, sid))
                if code != 200 or not state:
                    fail(f"console {console or 'vmware'}: HTTP {code} {str(state)[:120]}")
            code, verdict = client.call("post", f"/api/labs/{sid}/validate/")
        refused = verdict.get("practice") or verdict.get("output") == "PROMPT_PLAYGROUND_REQUIRED"
        if code != 200 or verdict.get("passed") is not False or not refused:
            fail(f"check did not refuse to score: HTTP {code} {str(verdict)[:120]}")
    except Exception as exc:
        tail = traceback.extract_tb(exc.__traceback__)[-1]
        fail(f"{type(exc).__name__}: {str(exc)[:300]} [{tail.filename.split('/')[-1]}:{tail.lineno}]")
    finally:
        if sid:
            runner.stop(sid)
    return result
