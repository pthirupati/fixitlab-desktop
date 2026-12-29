"""Every security tool a lab offers or tells the learner to type has to answer in that lab's console.

Covers the labs of security, devsecops-supplychain, soc, cybersecurity, nmap and wireshark: the commands are read from the
lab text (backticked spans, hints, solution) and given to the engine behind the console.
"""
from __future__ import annotations

import copy
import re
import uuid
from pathlib import Path

import yaml
from django.test import TestCase

from apps.vmware_sim import nmap_engine, secops_engine, secops_shell, soc_engine, wireshark_engine
from apps.vmware_sim import secops_labs as sl
from apps.vmware_sim import wireshark_dfilter as dfl

ROOT = Path(__file__).resolve().parents[2]
TICK = re.compile(r"`([^`\n]+)`")
# A backticked span starting with one of these, in a workbench lab, tells the learner about a tool.
TOOLS = set("audit detect ci trivy grype syft cosign gitleaks semgrep hadolint checkov pip-audit pkg pkgpolicy image-scan "
            "image-info trust-check merge-sim policy action-info testssl openssl iam perms sudo-l sudo-sim ssh-sim "
            "ssh-audit fw-matrix audit-sim augenrules siem netflow edr fw intel evidence cloud assets scan http kube "
            "winaudit playbook vuln sample detect findings backup".split())
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def labs_of(*techs):
    for tech in techs:
        for path in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
            yield yaml.load(path.read_text(encoding="utf-8"), Loader=LOADER)


def texts(data: dict) -> list:
    out = [data.get("description"), data.get("initial_state"), data.get("solution_explanation")]
    out += [h.get("content") for h in data.get("hints") or []]
    out += [s.get("instruction") for s in (data.get("guided_mode") or {}).get("steps") or []]
    out += [t.get("description") for t in data.get("tasks") or []]
    return [str(t) for t in out if t]


def spans(data: dict) -> list:
    found = [m.strip() for t in texts(data) for m in TICK.findall(t)]
    return list(dict.fromkeys(found))


def workbench_state(slug: str) -> dict:
    state = secops_engine._blank_state()
    sl.LABS.setup_lab(state, slug)
    state["starter"] = dict(state["files"])
    return state


class WorkbenchToolAuditTests(TestCase):
    def test_every_offered_and_mentioned_command_answers(self):
        bad = []
        for data in labs_of("security", "devsecops-supplychain", "soc", "cybersecurity"):
            slug = data["slug"]
            if data.get("simulation_type") != "secops" or not sl.LABS.has_lab(slug):
                continue
            state = workbench_state(slug)
            meta = sl.META[slug]
            offered = list(meta["commands"]) + [cmd for _label, cmd in meta["toolbar"]]
            mentioned = [s for s in spans(data) if s.split()[0] in TOOLS | set(meta["commands"]) and "<" not in s and "..." not in s]
            for line in dict.fromkeys(offered + mentioned):
                rc, out = secops_engine.run_command(copy.deepcopy(state), line)
                if rc in (127, 70):
                    bad.append(f"{slug}: {line!r} -> {out[:120]}")
        self.assertEqual(bad, [], "\n" + "\n".join(bad[:150]) + f"\n{len(bad)} failures")

    def test_reading_tools_work_on_the_project_files(self):
        state = workbench_state("dso-dockerfile-hadolint-gate")
        run = lambda line: secops_engine.run_command(state, line)  # noqa: E731
        self.assertEqual(run("grep -n FROM Dockerfile")[0], 0)
        self.assertIn("Dockerfile", run("find Docker*")[1])
        self.assertEqual(len(run("head -n 2 Dockerfile")[1].splitlines()), 2)
        self.assertIn("No changes", run("diff")[1])
        state["files"]["Dockerfile"] += "\n# edited\n"
        self.assertIn("+# edited", run("diff Dockerfile")[1])
        self.assertEqual(run("tail -n 1 Dockerfile")[1], "# edited")
        self.assertEqual(run("grep nothing-like-this Dockerfile")[0], 1)
        self.assertEqual(run("grep -z x Dockerfile")[0], 2)
        for name in secops_shell.COMMANDS:
            self.assertIn(name, run("help")[1])


class NmapToolAuditTests(TestCase):
    REFUSED = re.compile(r"command not found|not supported|not modelled|unrecognized|unsupported|did not match|illegal", re.I)

    def lines(self, data):
        typed = [s for s in spans(data)]
        for c in (data.get("solution") or {}).get("commands_run") or []:
            typed += [part.strip() for part in str(c).split(" reports ")[0].split(";")]
        return [t.strip() for t in dict.fromkeys(typed)
                if re.match(r"^(sudo )?(nmap|ping|traceroute|nc|curl|dig|cat|ndiff|grep|ls) ", t.strip()) and "<" not in t and "..." not in t]

    def test_every_command_in_nmap_lab_text_is_understood(self):
        bad = []
        for data in labs_of("nmap"):
            sid = str(uuid.uuid4())
            nmap_engine.get_state(sid, data["slug"])
            for line in self.lines(data):
                res = nmap_engine.apply_action(sid, "scan", {"command": line})
                if not res.get("ok") and self.REFUSED.search(res.get("error", "")):
                    bad.append(f"{data['slug']}: {line!r} -> {res['error'][:120]}")
            nmap_engine.drop_session(sid)
        self.assertEqual(bad, [], "\n" + "\n".join(bad[:150]) + f"\n{len(bad)} failures")

    def test_network_utilities_follow_the_scan_model_and_are_not_evidence(self):
        sid = str(uuid.uuid4())
        nmap_engine.get_state(sid, "nmap-target-file-exclusions")
        send = lambda line: nmap_engine.apply_action(sid, "scan", {"command": line})  # noqa: E731
        first = send("cat targets.txt")
        self.assertIn("10.10.10.71", first.get("shell_output", ""), first)
        self.assertIn("0% packet loss", send("ping -c 2 10.10.10.71")["shell_output"])
        self.assertIn("2 packets transmitted", send("ping -c 2 srv71.lab.local")["shell_output"])
        self.assertIn("succeeded", send("nc -zv 10.10.10.72 2375")["shell_output"])
        self.assertIn("Connection refused", send("nc -zv 10.10.10.71 2375")["shell_output"])
        self.assertIn("succeeded", send("nc -zv 10.10.10.72 2375 | grep succeeded")["shell_output"])
        self.assertIn("srv71.lab.local", send("dig -x 10.10.10.71 +short")["shell_output"])
        self.assertIn("has address 10.10.10.72", send("host srv72.lab.local")["shell_output"])
        self.assertIn("outside the authorised scope", send("ping 10.10.10.74")["error"])
        self.assertIn("only hosts of the lab network", send("ping 8.8.8.8")["error"])
        self.assertIn("-z only", send("nc 10.10.10.72 2375")["error"])
        state = nmap_engine.get_state(sid, "")
        self.assertEqual(state["summary"]["scans_run"], 0)
        self.assertEqual(state["summary"]["hosts_discovered"], 0)


class WiresharkFilterAuditTests(TestCase):
    def test_every_display_filter_in_lab_text_is_valid_and_the_documented_ones_match(self):
        bad = []
        for data in labs_of("wireshark"):
            slug = data["slug"]
            written = [str(c).split("display filter:", 1)[1].strip()
                       for c in (data.get("solution") or {}).get("commands_run") or [] if str(c).startswith("display filter:")]
            shown = [s for s in spans(data) if re.match(r"^!?\(?(arp|dhcp|dns|eth|frame|http|icmp|ip|tcp|tls|udp)[.\s]", s)
                     and re.search(r"==|!=|>|<|contains|\.analysis\.|\.flags|response", s) and "..." not in s]
            for expr in dict.fromkeys(written + shown):
                if dfl.validate(expr):
                    bad.append(f"{slug}: {expr!r} is not a valid display filter: {dfl.validate(expr)}")
            if not written:
                continue
            sid = str(uuid.uuid4())
            wireshark_engine.get_state(sid, slug)
            for expr in written:
                res = wireshark_engine.apply_action(sid, "set_display_filter", {"filter": expr})
                if not res.get("ok") or not res.get("displayed_packets"):
                    bad.append(f"{slug}: {expr!r} shows nothing: {res.get('error') or res.get('message')}")
            wireshark_engine.drop_session(sid)
        self.assertEqual(bad, [], "\n" + "\n".join(bad[:150]) + f"\n{len(bad)} failures")


class SocSearchAuditTests(TestCase):
    def test_every_field_search_a_soc_console_hint_names_returns_rows(self):
        bad = []
        for data in labs_of("soc"):
            if data.get("simulation_type") != "soc":
                continue
            sid = str(uuid.uuid4())
            soc_engine.get_state(sid, data["slug"])
            soc_engine.apply_action(sid, "login", {})
            words = " ".join(str(h.get("content")) for h in data.get("hints") or [])
            for query in dict.fromkeys(re.findall(r"\b(?:src_ip|dst_ip|host|user|source|action)=[\w.\\$-]*\w", words)):
                res = soc_engine.apply_action(sid, "search_logs", {"query": query})
                if not res.get("ok") or not res.get("results"):
                    bad.append(f"{data['slug']}: {query!r} -> {res.get('error') or 'no rows'}")
            soc_engine.drop_session(sid)
        self.assertEqual(bad, [], "\n" + "\n".join(bad[:150]) + f"\n{len(bad)} failures")
