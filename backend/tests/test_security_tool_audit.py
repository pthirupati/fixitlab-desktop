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
from apps.vmware_sim import nmap_model as nm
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
        linux = lambda n, ports: nm.host(f"10.10.10.{n}", f"srv{n}.lab.local", "", "", "Linux", "linux", ports)  # noqa: E731
        ssh = nm.port(22, "open", "ssh", "9.2p1", "OpenSSH")
        state = {"inventory": {"subnet": "10.10.10.0/24", "gateway": "10.10.10.1", "scanner_ip": "10.10.10.250",
                               "hosts": [linux(71, [ssh, nm.port(80, "open", "http", "1.24.0", "nginx")]),
                                         linux(72, [ssh]), linux(74, [ssh])]},
                 "scope": {"include": ["10.10.10.71-72"], "exclude": []}, "files": {"targets.txt": "10.10.10.71\n"},
                 "evidence": []}

        def send(line):
            return nmap_engine._scan_action(state, {"command": line})

        def says(line):
            res = send(line)
            return res.get("shell_output", res.get("error", ""))

        self.assertIn("10.10.10.71", says("cat targets.txt"))
        self.assertIn("0% packet loss", says("ping -c 2 10.10.10.71"))
        self.assertIn("2 packets transmitted", says("ping -c 2 srv71.lab.local"))
        self.assertIn("succeeded", says("nc -zv 10.10.10.71 80"))
        self.assertIn("Connection refused", says("nc -zv 10.10.10.72 80"))
        self.assertIn("succeeded", says("nc -zv 10.10.10.71 80 | grep succeeded"))
        self.assertIn("Server: nginx/1.24.0", says("curl -I http://10.10.10.71/"))
        self.assertIn("(7) Failed to connect", says("curl http://10.10.10.72/"))
        self.assertIn("srv71.lab.local", says("dig -x 10.10.10.71 +short"))
        self.assertIn("has address 10.10.10.72", says("host srv72.lab.local"))
        self.assertIn("10.10.10.71", says("traceroute 10.10.10.71"))
        self.assertIn("outside the authorised scope", says("ping 10.10.10.74"))
        self.assertIn("only hosts of the lab network", says("ping 8.8.8.8"))
        self.assertIn("-z only", says("nc 10.10.10.71 80"))
        self.assertEqual(state["evidence"], [])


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
            # soc-log-source-silent: the rows arrive only once the learner has repaired the log source (the lab itself).
            if data.get("simulation_type") != "soc" or data["slug"] == "soc-log-source-silent":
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


class WorkbenchRepositoryToolTests(TestCase):
    def test_git_and_yamllint_read_the_project(self):
        state = {"files": {"a.yml": "a: 1\n"}, "starter": {"a.yml": "a: 1\n"}, "readonly": []}
        run = lambda name, *args: secops_shell.COMMANDS[name](state, list(args))  # noqa: E731
        self.assertIn("working tree clean", run("git", "status")[1])
        self.assertEqual(run("yamllint"), (0, ""))
        state["files"]["a.yml"] = "a: [1\n"
        self.assertIn("modified:   a.yml", run("git", "status")[1])
        self.assertIn("+a: [1", run("git", "diff")[1])
        self.assertIn("a.yml:", run("yamllint", "a.yml")[1])
        self.assertEqual(run("git", "restore", "a.yml"), (0, ""))
        self.assertEqual(state["files"]["a.yml"], "a: 1\n")
        self.assertEqual(run("git", "push")[0], 1)
