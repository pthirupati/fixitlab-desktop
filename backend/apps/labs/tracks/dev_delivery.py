"""Ansible, DevOps, supply chain and GitOps topic labs: Molecule, dynamic inventory, filter plugins, canary releases,
feature flags, delivery metrics, release versions, CodeQL models and Sealed Secrets."""
from __future__ import annotations

import base64
import hashlib
import json
import re

from apps.labs.code_exec import grade_submission

from .dev_common import W, check, code, dumps, load, text, wr
from .devkit import command_fail, dlab, ok, put

# ------------------------------------------------------------------------------------------------ Ansible: Molecule

_MOL_BAD = """---
- name: Unpack the agent
  ansible.builtin.command: tar -xzf /opt/pkg/agent.tgz -C /opt/agent
- name: Write the agent config
  ansible.builtin.shell: echo "server=mon-01" >> /opt/agent/agent.conf
- name: Start the agent
  ansible.builtin.service:
    name: agent
    state: started
"""
_MOL_GOOD = """---
- name: Unpack the agent
  ansible.builtin.unarchive:
    src: /opt/pkg/agent.tgz
    dest: /opt/agent
    remote_src: true
- name: Write the agent config
  ansible.builtin.lineinfile:
    path: /opt/agent/agent.conf
    line: server=mon-01
    create: true
- name: Start the agent
  ansible.builtin.service:
    name: agent
    state: started
    enabled: true
"""
_MOL_VERIFY = """---
- name: Verify
  hosts: all
  tasks:
    - name: Agent is enabled and running, with one server line
      ansible.builtin.assert:
        that:
          - agent_enabled
          - agent_server_lines == 1
"""


def _tasks_of(state) -> list:
    doc = load(state, "roles/agent/tasks/main.yml")
    return [t for t in doc if isinstance(t, dict)] if isinstance(doc, list) else []


def _module(task: dict) -> tuple:
    for key, value in task.items():
        if key.startswith("ansible.builtin."):
            return key.split(".")[-1], value
    return "", None


def _changes_again(task: dict) -> bool:
    mod, args = _module(task)
    if mod not in ("command", "shell"):
        return False
    if task.get("changed_when") is False:
        return False  # accepted by the idempotence step, and caught by verify if the command still repeats
    return not (isinstance(task.get("args"), dict) and task["args"].get("creates"))


def _server_lines(state) -> int:
    total = 0
    for t in _tasks_of(state):
        mod, args = _module(t)
        if mod == "lineinfile" and isinstance(args, dict) and args.get("line") == "server=mon-01":
            total = 1
        if mod in ("shell", "command") and "server=mon-01" in str(args):
            guarded = isinstance(t.get("args"), dict) and t["args"].get("creates")
            total += 1 if guarded or ">>" not in str(args) else 2  # appended once per converge
    return total


def _enabled(state) -> bool:
    return any(_module(t)[0] in ("service", "systemd_service") and (_module(t)[1] or {}).get("enabled") is True for t in _tasks_of(state))


def _idempotent(state):
    bad = [t.get("name", "?") for t in _tasks_of(state) if _changes_again(t)]
    return check(_tasks_of(state) and not bad, "the second converge still reports changed for: " + ", ".join(bad))


def _verified(state):
    return check(_server_lines(state) == 1 and _enabled(state), "verify fails: the agent must be enabled and agent.conf must hold one server line")


def molecule(state, args):
    if args[:1] != ["test"]:
        return command_fail("usage: molecule test")
    if not _tasks_of(state):
        return command_fail("ERROR  roles/agent/tasks/main.yml is not a task list")
    out = ["INFO  Running default > create, converge, idempotence, verify, destroy",
           f"converge: ok={len(_tasks_of(state))} changed={len(_tasks_of(state))}"]
    good, why = _idempotent(state)
    if not good:
        return command_fail("\n".join(out + [f"CRITICAL Idempotence test failed: {why}"]), 2)
    good, why = _verified(state)
    if not good:
        return command_fail("\n".join(out + ["idempotence: ok", f"CRITICAL {why}"]), 2)
    return ok("\n".join(out + ["idempotence: ok", "verify: ok", "INFO  Molecule scenario passed"]))


dlab("ansible", "ansible-molecule-idempotence", "medium", "Molecule Fails the Agent Role on Its Second Run",
     ticket="The monitoring agent role for web-prod-01 cannot be merged: `molecule test` fails in CI.",
     symptom="The role reports changes on every run and would append a duplicate server line each time.",
     files={"roles/agent/tasks/main.yml": _MOL_BAD, "roles/agent/molecule/default/verify.yml": _MOL_VERIFY},
     editable=("roles/agent/tasks/main.yml",), tools={"molecule": molecule},
     tasks=[("The second converge reports no change", _idempotent), ("The verify step passes: agent enabled, one server line", _verified)],
     fix=[wr("roles/agent/tasks/main.yml", _MOL_GOOD), "molecule test"],
     partial=[["sed -i 's/>>/>/' /root/work/roles/agent/tasks/main.yml"]],
     hints=["Run `molecule test` and read which step fails.",
            "`command` and `shell` report changed every time they run.",
            "Modules such as unarchive and lineinfile describe a state and change nothing when it already holds.",
            "Use ansible.builtin.unarchive, ansible.builtin.lineinfile, and set enabled: true on the service."],
     learn=["What Molecule's idempotence step proves", "Replacing shell steps with modules"],
     change="", limits="Molecule is modelled: it evaluates the task list of this role (module choice, creates, service settings); no containers are started.")

# ------------------------------------------------------------------------------------------------ Ansible: inventory plugin

_CMDB = dumps([
    {"name": "web-prod-01", "ip": "10.20.1.11", "env": "production", "role": "web", "status": "in_service"},
    {"name": "web-prod-02", "ip": "10.20.1.12", "env": "production", "role": "web", "status": "in_service"},
    {"name": "web-prod-03", "ip": "10.20.1.13", "env": "production", "role": "web", "status": "retired"},
    {"name": "web-stg-01", "ip": "10.30.1.11", "env": "staging", "role": "web", "status": "in_service"},
    {"name": "db-prod-01", "ip": "10.20.2.21", "env": "production", "role": "db", "status": "in_service"},
    {"name": "api-prod-01", "ip": "10.20.3.31", "env": "production", "role": "api", "status": "in_service"},
])
_INV_BAD = "plugin: company.cmdb.hosts\nsource: /root/work/cmdb.json\nfilters: {}\nkeyed_groups: []\ncompose:\n  ansible_host: name\n"
_INV_GOOD = ("plugin: company.cmdb.hosts\nsource: /root/work/cmdb.json\nfilters:\n  env: production\n  status: in_service\n"
             "keyed_groups:\n  - key: role\n    prefix: role\ncompose:\n  ansible_host: ip\n")


def _inventory(state) -> dict:
    cfg = load(state, "inventory/cmdb.yml")
    if not isinstance(cfg, dict) or cfg.get("plugin") != "company.cmdb.hosts":
        return {}
    groups: dict = {}
    hostvars: dict = {}
    for item in load(state, "cmdb.json") or []:
        if any(item.get(k) != v for k, v in (cfg.get("filters") or {}).items()):
            continue
        var = (cfg.get("compose") or {}).get("ansible_host", "name")
        hostvars[item["name"]] = item.get(var, item["name"])
        for kg in cfg.get("keyed_groups") or []:
            if isinstance(kg, dict) and item.get(kg.get("key")):
                groups.setdefault(f"{kg.get('prefix', '')}_{item[kg['key']]}", []).append(item["name"])
    return {"groups": groups, "hosts": hostvars}


def ansible_inventory(state, args):
    inv = _inventory(state)
    if not inv:
        return command_fail("[WARNING]: no usable inventory: inventory/cmdb.yml must name plugin company.cmdb.hosts")
    if "--list" in args:
        return ok(dumps({**inv["groups"], "_meta": {"hostvars": {h: {"ansible_host": v} for h, v in inv["hosts"].items()}}}).rstrip())
    out = ["@all:"]
    for group, hosts in sorted(inv["groups"].items()):
        out += [f"  |--@{group}:"] + [f"  |  |--{h}" for h in hosts]
    grouped = {h for hosts in inv["groups"].values() for h in hosts}
    out += ["  |--@ungrouped:"] + [f"  |  |--{h}" for h in inv["hosts"] if h not in grouped]
    return ok("\n".join(out))


def _scope(state):
    return check(set(_inventory(state).get("hosts", {})) == {"web-prod-01", "web-prod-02", "db-prod-01", "api-prod-01"},
                 "the inventory must hold exactly the in-service production hosts of the CMDB export")


dlab("ansible", "ansible-dynamic-inventory-groups", "medium", "The CMDB Inventory Targets Staging and Retired Hosts",
     ticket="A patch play against the CMDB-driven inventory reached web-stg-01 and tried a retired server.",
     symptom="The inventory plugin imports every CMDB record, builds no role groups and connects by name.",
     files={"cmdb.json": _CMDB, "inventory/cmdb.yml": _INV_BAD}, editable=("inventory/cmdb.yml",),
     tools={"ansible-inventory": ansible_inventory},
     tasks=[("Only in-service production hosts are listed", _scope),
            ("role_web holds web-prod-01 and web-prod-02", lambda s: check(_inventory(s).get("groups", {}).get("role_web") == ["web-prod-01", "web-prod-02"], "group role_web is missing or wrong")),
            ("ansible_host is the CMDB address", lambda s: check(_inventory(s).get("hosts", {}).get("db-prod-01") == "10.20.2.21", "ansible_host is not the ip field"))],
     fix=[wr("inventory/cmdb.yml", _INV_GOOD), "ansible-inventory -i inventory/cmdb.yml --graph"],
     partial=[["sed -i 's/ansible_host: name/ansible_host: ip/' /root/work/inventory/cmdb.yml"]],
     hints=["`ansible-inventory --graph` shows what the plugin builds today.",
            "Look at the fields of cmdb.json: env, role, status, ip.",
            "`filters` keeps records, `keyed_groups` makes groups, `compose` sets host variables.",
            "Filter env: production and status: in_service, key the groups on role with prefix role, compose ansible_host: ip."],
     learn=["How an inventory plugin builds hosts and groups", "Keeping retired systems out of plays"],
     change="", limits="The company.cmdb inventory plugin is invented for this lab and reads the CMDB export file; filters, keyed_groups and compose follow the Ansible plugin options.")

# ------------------------------------------------------------------------------------------------ Ansible: filter plugin

_FILTER_BAD = '''def upstream_block(hosts, port):
    return "\\n".join(f"server {h}:{port};" for h in hosts)


class FilterModule:
    def filters(self):
        return {}
'''
_FILTER_GOOD = '''def upstream_block(hosts, port):
    names = sorted(set(h["name"] for h in hosts if h["status"] == "in_service"))
    return "\\n".join(f"server {n}:{port} max_fails=3;" for n in names)


class FilterModule:
    def filters(self):
        return {"upstream_block": upstream_block}
'''
_PLAY = """---
- name: Render the upstream list
  hosts: localhost
  tasks:
    - ansible.builtin.debug:
        msg: "{{ web_hosts | upstream_block(8080) }}"
"""
_HOSTS = '[{"name": "web-prod-02", "status": "in_service"}, {"name": "web-prod-01", "status": "in_service"}, {"name": "web-prod-03", "status": "retired"}, {"name": "web-prod-01", "status": "in_service"}]'


def _filter_tests(state, which: str):
    src = text(state, "filter_plugins/netfilters.py")
    tests = {"registered": "assert 'upstream_block' in FilterModule().filters()",
             "output": ("f = FilterModule().filters()['upstream_block']\n"
                        f"out = f({_HOSTS}, 8080)\n"
                        "assert out == 'server web-prod-01:8080 max_fails=3;\\nserver web-prod-02:8080 max_fails=3;', out")}
    return grade_submission("python", src, [{"name": which, "code": tests[which]}], timeout=10)


def ansible_playbook(state, args):
    if not _filter_tests(state, "registered").all_passed:
        return command_fail("fatal: template error while templating string: No filter named 'upstream_block'.", 2)
    result = _filter_tests(state, "output")
    if not result.all_passed:
        why = result.outcomes[0].message if result.outcomes else result.error
        return command_fail(f"TASK [debug] changed=0\nassertion on the rendered block failed: {why}", 2)
    return ok("TASK [debug] ok: [localhost]\nserver web-prod-01:8080 max_fails=3;\nserver web-prod-02:8080 max_fails=3;")


dlab("ansible", "ansible-custom-filter-plugin", "hard", "The upstream_block Filter Is Not Found by the Load Balancer Play",
     ticket="lb-prod-01 config cannot be rendered: the play fails with an unknown filter.",
     symptom="The filter plugin does not register its filter, and its output would include retired and repeated hosts.",
     files={"site.yml": _PLAY, "filter_plugins/netfilters.py": _FILTER_BAD}, editable=("filter_plugins/netfilters.py",),
     tools={"ansible-playbook": ansible_playbook},
     tasks=[("FilterModule registers upstream_block", lambda s: check(_filter_tests(s, "registered").all_passed, "filters() does not return upstream_block")),
            ("The block lists each in-service host once, sorted, with max_fails=3", lambda s: check(_filter_tests(s, "output").all_passed, "the rendered block is not what the ticket asks for"))],
     fix=[wr("filter_plugins/netfilters.py", _FILTER_GOOD), "ansible-playbook site.yml"],
     partial=[["sed -i 's/return {}/return {\"upstream_block\": upstream_block}/' /root/work/filter_plugins/netfilters.py"]],
     hints=["Run `ansible-playbook site.yml` and read the error.",
            "Ansible asks FilterModule().filters() for a name-to-function dictionary.",
            "Each host is a dictionary with name and status; only in_service ones belong in the block.",
            "Return {'upstream_block': upstream_block}; build sorted unique names of in_service hosts; each line is `server NAME:PORT max_fails=3;`."],
     learn=["Writing an Ansible filter plugin", "Testing a filter on real data"],
     change="", limits="Your Python filter really runs, in the code sandbox, on the lab's host list; the rest of Ansible's templating is not run.")

# ------------------------------------------------------------------------------------------------ DevOps: canary

_METRICS = dumps({"2.4.0": {"requests_per_step": 4000, "error_rate": 0.4, "p95_ms": 180},
                  "2.5.0": {"requests_per_step": 4000, "error_rate": 3.8, "p95_ms": 210},
                  "2.5.1": {"requests_per_step": 4000, "error_rate": 0.5, "p95_ms": 190}})
_ROLL_BAD = "service: checkout\nstable: 2.4.0\nsteps: [50, 100]\nanalysis:\n  max_error_rate: 10\n  max_p95_ms: 2000\n  min_requests: 0\n"
_ROLL_GOOD = "service: checkout\nstable: 2.4.0\nsteps: [5, 25, 50, 100]\nanalysis:\n  max_error_rate: 1\n  max_p95_ms: 300\n  min_requests: 1000\n"


def _canary(state, version: str) -> tuple:
    cfg, m = load(state, "rollout.yaml"), (load(state, "metrics.json") or {}).get(version)
    a = (cfg.get("analysis") or {}) if isinstance(cfg, dict) else {}
    steps = cfg.get("steps") if isinstance(cfg, dict) else None
    if not m or not steps:
        return "invalid", []
    log = []
    for weight in steps:
        bad = m["error_rate"] > a.get("max_error_rate", 100) or m["p95_ms"] > a.get("max_p95_ms", 10 ** 9)
        log.append(f"step {weight}%: errors {m['error_rate']}% p95 {m['p95_ms']}ms")
        if bad:
            return "aborted", log + [f"analysis failed: rolled back to {cfg.get('stable')}"]
    return "promoted", log + ["promoted to stable"]


def rollout(state, args):
    if len(args) != 2 or args[0] != "simulate-release":
        return command_fail("usage: rollout simulate-release VERSION    (replays the recorded metrics of that version)")
    verdict, log = _canary(state, args[1])
    return ok("\n".join(log + [f"result: {verdict}"])) if verdict != "invalid" else command_fail("rollout.yaml or the version is not usable")


def _small_first(state):
    cfg = load(state, "rollout.yaml")
    steps = cfg.get("steps") or [100]
    return check(steps[0] <= 10 and steps[-1] == 100 and steps == sorted(steps) and (cfg.get("analysis") or {}).get("min_requests", 0) >= 500,
                 "start at 10% or less, end at 100%, and require at least 500 requests before judging a step")


dlab("devops", "devops-canary-promote-gate", "medium", "The Canary Promoted a Release That Broke Checkout",
     ticket="Release 2.5.0 of checkout on api-prod-01 reached all users although its error rate was ten times the stable one.",
     symptom="The first canary step takes half the traffic and the analysis limits are too loose to fail anything.",
     files={"metrics.json": _METRICS, "rollout.yaml": _ROLL_BAD}, editable=("rollout.yaml",), tools={"rollout": rollout},
     tasks=[("Traffic rises in small steps with a minimum sample", _small_first),
            ("Release 2.5.0 is aborted and rolled back", lambda s: check(_canary(s, "2.5.0")[0] == "aborted", "2.5.0 would still be promoted")),
            ("The good release 2.5.1 is promoted", lambda s: check(_canary(s, "2.5.1")[0] == "promoted" and _canary(s, "2.5.0")[0] == "aborted", "the limits must pass the healthy release and still stop 2.5.0"))],
     fix=[wr("rollout.yaml", _ROLL_GOOD), "rollout simulate-release 2.5.0", "rollout simulate-release 2.5.1"],
     partial=[["sed -i 's/max_error_rate: 10/max_error_rate: 1/' /root/work/rollout.yaml"]],
     hints=["Replay the bad release: `rollout simulate-release 2.5.0`.", "Compare metrics.json for 2.4.0, 2.5.0 and 2.5.1.",
            "A gate needs a limit between healthy and broken, and enough requests to judge.",
            "steps: [5, 25, 50, 100], max_error_rate: 1, max_p95_ms: 300, min_requests: 1000."],
     learn=["Canary steps and analysis gates", "Choosing limits from a healthy baseline"],
     change="", limits="The rollout controller is modelled and replays recorded per-version metrics; no traffic is shifted.")

# ------------------------------------------------------------------------------------------------ DevOps: feature flag

_USERS = dumps([{"id": i, "region": "eu" if i % 2 else "us"} for i in range(1, 201)])
_FLAG_BAD = '{"new_checkout": {"enabled": true, "default": true, "rules": [], "rollout_percent": 100}}\n'
_FLAG_GOOD = '{"new_checkout": {"enabled": true, "default": false, "rules": [{"region": "eu"}], "rollout_percent": 10}}\n'


def _flag_on(flag: dict, user: dict) -> bool:
    if not flag.get("enabled"):
        return False
    rules = flag.get("rules") or []
    if rules and not any(all(user.get(k) == v for k, v in r.items()) for r in rules):
        return bool(flag.get("default"))
    bucket = int(hashlib.sha256(f"new_checkout:{user['id']}".encode()).hexdigest()[:8], 16) % 100
    return bucket < flag.get("rollout_percent", 0)


def _exposed(state, kill: bool = False) -> list:
    flag = dict((load(state, "flags.json") or {}).get("new_checkout") or {})
    if kill:
        flag["enabled"] = False
    return [u for u in load(state, "users.json") or [] if _flag_on(flag, u)]


def flagctl(state, args):
    if args[:1] != ["report"]:
        return command_fail("usage: flagctl report")
    on = _exposed(state)
    eu = sum(u["region"] == "eu" for u in on)
    return ok(f"new_checkout: {len(on)} of 200 users see the new path (eu {eu}, us {len(on) - eu})")


def _eu_only(state):
    on = _exposed(state)
    return check(on and all(u["region"] == "eu" for u in on), "users outside eu still get the new checkout (check `default`)")


def _ten_percent(state):
    on = [u for u in _exposed(state) if u["region"] == "eu"]
    return check(3 <= len(on) <= 20, "about 10% of the 100 eu users should be exposed")


dlab("devops", "devops-feature-flag-rollout", "easy", "The New Checkout Flag Is On for Everyone",
     ticket="The new checkout was meant for a 10% trial with EU users; every customer has it.",
     symptom="The flag defaults to on, has no targeting rule and rolls out to 100%.",
     files={"users.json": _USERS, "flags.json": _FLAG_BAD}, editable=("flags.json",), tools={"flagctl": flagctl},
     tasks=[("Only EU users can see the new checkout", _eu_only), ("About one in ten EU users sees it", _ten_percent),
            ("The flag stays switchable: turning `enabled` off removes it for all", lambda s: check(_eu_only(s)[0] and _exposed(s) and not _exposed(s, kill=True), "with only EU users exposed, the flag must stay enabled and switching it off must hide the feature"))],
     fix=[wr("flags.json", _FLAG_GOOD.rstrip()), "flagctl report"],
     partial=[["sed -i 's/\"rollout_percent\": 100/\"rollout_percent\": 10/' /root/work/flags.json"]],
     hints=["`flagctl report` counts who sees the feature.", "Three settings matter: default, rules and rollout_percent.",
            "A rule such as {\"region\": \"eu\"} targets users; `default` decides for everyone else.",
            "default: false, rules: [{\"region\": \"eu\"}], rollout_percent: 10, enabled stays true."],
     learn=["Targeting and percentage rollout", "Keeping a kill switch"],
     change="config", limits="The flag service is modelled: users are bucketed by a hash, as real flag services do, over a list of 200 test users.")

# ------------------------------------------------------------------------------------------------ DevOps: DORA metrics

_DEPLOYS = dumps([
    {"env": "staging", "commit_h": 0, "merge_h": 20, "deploy_h": 21, "rolled_back": True},
    {"env": "production", "commit_h": 0, "merge_h": 40, "deploy_h": 48, "rolled_back": False},
    {"env": "production", "commit_h": 10, "merge_h": 70, "deploy_h": 72, "rolled_back": True},
    {"env": "staging", "commit_h": 30, "merge_h": 31, "deploy_h": 32, "rolled_back": False},
    {"env": "production", "commit_h": 80, "merge_h": 100, "deploy_h": 104, "rolled_back": False},
    {"env": "production", "commit_h": 120, "merge_h": 150, "deploy_h": 152, "rolled_back": False},
])
_DORA_BAD = "environments: [production, staging]\nlead_time_from: merge\nfailure_field: incident_opened\n"
_DORA_GOOD = "environments: [production]\nlead_time_from: commit\nfailure_field: rolled_back\n"


def _dora(state) -> dict:
    cfg = load(state, "dora.yaml")
    rows = [d for d in load(state, "deploys.json") or [] if d["env"] in (cfg.get("environments") or [])]
    if not rows:
        return {}
    start = "commit_h" if cfg.get("lead_time_from") == "commit" else "merge_h"
    lead = sorted(d["deploy_h"] - d[start] for d in rows)
    n = len(lead)
    return {"deployments": n, "median_lead_time_h": (lead[(n - 1) // 2] + lead[n // 2]) / 2,
            "change_failure_rate": round(100 * sum(bool(d.get(cfg.get("failure_field"))) for d in rows) / n, 1)}


def dora(state, args):
    got = _dora(state)
    return ok(dumps(got).rstrip()) if got else command_fail("dora: no deployments match the configured environments")


dlab("devops", "devops-dora-metrics-wrong", "medium", "The Delivery Dashboard Reports a 0% Change Failure Rate",
     ticket="The quarterly delivery report claims no failed changes, yet production was rolled back last week.",
     symptom="The DORA configuration mixes in staging, starts lead time at merge and reads a field no record has.",
     files={"deploys.json": _DEPLOYS, "dora.yaml": _DORA_BAD}, editable=("dora.yaml",), tools={"dora": dora},
     tasks=[("Only production deployments are counted", lambda s: check(_dora(s).get("deployments") == 4, "staging deployments are still counted")),
            ("Lead time for changes runs from commit to production", lambda s: check(_dora(s).get("median_lead_time_h") == 40, "lead time is not measured from the commit")),
            ("Rollbacks count as failed changes", lambda s: check(_dora(s).get("change_failure_rate") == 25.0, "the change failure rate is wrong"))],
     fix=[wr("dora.yaml", _DORA_GOOD), "dora report"],
     partial=[["sed -i 's/merge/commit/' /root/work/dora.yaml"]],
     hints=["`dora report` prints the three figures; deploys.json holds the records.",
            "Lead time for changes starts when the code is committed.", "Change failure rate is production changes that had to be undone.",
            "environments: [production], lead_time_from: commit, failure_field: rolled_back."],
     learn=["What the DORA measures count", "Checking a metric against its records"],
     change="", limits="The metric job is modelled over a small deployment export; only these three figures are computed.")

# ------------------------------------------------------------------------------------------------ DevOps: semantic versioning

_COMMITS = "fix: keep the basket on timeout\nfeat: add gift cards\nfeat!: remove the v1 orders endpoint\ndocs: runbook\n"
_REL_BAD = "current: 3.4.2\nbumps:\n  fix: minor\n  feat: patch\n  breaking: minor\n"
_REL_GOOD = "current: 3.4.2\nbumps:\n  fix: patch\n  feat: minor\n  breaking: major\n"


def _next(state, commits: str) -> str:
    cfg = load(state, "release.yaml")
    bumps, order = cfg.get("bumps") or {}, ["none", "patch", "minor", "major"]
    level = 0
    for line in commits.splitlines():
        m = re.match(r"(\w+)(!?):", line)
        if not m:
            continue
        kind = "breaking" if m[2] else m[1]
        level = max(level, order.index(bumps.get(kind, "none")) if bumps.get(kind, "none") in order else 0)
    a, b, c = (int(x) for x in str(cfg.get("current", "0.0.0")).split("."))
    return {0: f"{a}.{b}.{c}", 1: f"{a}.{b}.{c + 1}", 2: f"{a}.{b + 1}.0", 3: f"{a + 1}.0.0"}[level]


def release(state, args):
    if args[:1] != ["plan"]:
        return command_fail("usage: release plan")
    return ok(f"current {load(state, 'release.yaml').get('current')}\nnext    {_next(state, text(state, 'commits.log'))}")


def _versions(state, commits, want):
    got = _next(state, commits)
    return check(got == want, f"for those commits the next version should be {want}, not {got}")


dlab("devops", "devops-semver-release-bump", "easy", "A Breaking API Change Shipped as a Minor Release",
     ticket="Partners broke when release 3.5.0 removed the v1 orders endpoint.",
     symptom="The release rules map commit types to the wrong parts of the semantic version.",
     files={"commits.log": _COMMITS, "release.yaml": _REL_BAD}, editable=("release.yaml",), tools={"release": release},
     tasks=[("The pending breaking change plans a major release", lambda s: _versions(s, text(s, "commits.log"), "4.0.0")),
            ("A feature alone plans a minor release", lambda s: _versions(s, "feat: x\nfix: y\n", "3.5.0")),
            ("A fix alone plans a patch release", lambda s: _versions(s, "fix: y\n", "3.4.3"))],
     fix=[wr("release.yaml", _REL_GOOD), "release plan"],
     partial=[["sed -i 's/breaking: minor/breaking: major/' /root/work/release.yaml"]],
     hints=["`release plan` shows the version the pipeline would publish.", "Semantic versioning is MAJOR.MINOR.PATCH.",
            "Incompatible changes are major, new compatible features minor, fixes patch.",
            "Set breaking: major, feat: minor, fix: patch."],
     learn=["Semantic version rules", "Conventional commit messages"],
     change="", limits="The release tool is modelled and reads the commit subjects in commits.log.")

# ------------------------------------------------------------------------------------------------ Supply chain: CodeQL

_APP = '''def search(request, db):
    term = request.args["q"]
    sql = "SELECT * FROM orders WHERE note LIKE " + term
    return db.run_raw(sql)
'''
_APP_GOOD = '''def search(request, db):
    term = request.args["q"]
    sql = "SELECT * FROM orders WHERE note LIKE ?"
    return db.run_raw(sql, (term,))
'''
_MODELS_BAD = "extensions:\n  - addsTo:\n      pack: codeql/python-all\n      extensible: sinkModel\n    data: []\n"
_MODELS_GOOD = 'extensions:\n  - addsTo:\n      pack: codeql/python-all\n      extensible: sinkModel\n    data:\n      - ["db", "Member[run_raw].Argument[0]", "sql-injection"]\n'


def _sink_modelled(state) -> bool:
    doc = load(state, "ext/db.model.yml")
    for ext in doc.get("extensions") or [] if isinstance(doc, dict) else []:
        if (ext.get("addsTo") or {}).get("extensible") == "sinkModel":
            if any(len(r) == 3 and r[1] == "Member[run_raw].Argument[0]" and r[2] == "sql-injection" for r in ext.get("data") or []):
                return True
    return False


def _alerts(src: str) -> list:
    """The lines where request data reaches the first argument of run_raw by string building."""
    tainted, found = set(), []
    for n, line in enumerate(src.splitlines(), 1):
        m = re.match(r"\s*(\w+)\s*=\s*(.+)", line)
        if m:
            rhs = re.sub(r"\"[^\"]*\"", '""', m[2])
            fstring = re.findall(r"f\"[^\"]*\{(\w+)", m[2])
            if "request.args" in m[2] or tainted & set(re.findall(r"\b\w+\b", rhs)) or tainted & set(fstring):
                tainted.add(m[1])
            else:
                tainted.discard(m[1])
        call = re.search(r"run_raw\(([^,)]*)", line)
        if call and (tainted & set(re.findall(r"\b\w+\b", re.sub(r"\"[^\"]*\"", '""', call[1]))) or "request.args" in call[1]):
            found.append(n)
    return found


def codeql(state, args):
    if args[:2] != ["database", "analyze"]:
        return command_fail("usage: codeql database analyze DB --model-packs=ext")
    hits = _alerts(code(state, "app.py")) if _sink_modelled(state) else []
    if not hits:
        return ok("Running queries... py/sql-injection\n0 alerts")
    return command_fail("\n".join(f"app.py:{n}: py/sql-injection: this query depends on a user-provided value" for n in hits), 2)


def _clean_code(state):
    src = code(state, "app.py")
    return check("run_raw(" in src and "?" in src and "request.args" in src and not _alerts(src), "the query still takes request data into its SQL text (use a parameter)")


dlab("devsecops-supplychain", "devsecops-codeql-taint-query", "hard", "CodeQL Reports Nothing on a Query Built From User Input",
     ticket="A penetration test found SQL injection in order search on api-prod-01, yet code scanning is green.",
     symptom="The in-house db.run_raw wrapper is unknown to the analysis, so tainted data has no sink to reach.",
     files={"app.py": _APP, "ext/db.model.yml": _MODELS_BAD, "codeql-pack.yml": "name: company/orders\n"},
     editable=("app.py", "ext/db.model.yml"), tools={"codeql": codeql},
     tasks=[("The model pack declares run_raw's first argument as an SQL sink", lambda s: check(_sink_modelled(s), "no sinkModel row for run_raw")),
            ("The search passes the term as a query parameter and analysis is clean", _clean_code)],
     fix=[wr("ext/db.model.yml", _MODELS_GOOD), wr("app.py", _APP_GOOD), "codeql database analyze orders-db --model-packs=ext"],
     partial=[[wr("ext/db.model.yml", _MODELS_GOOD)], [wr("app.py", _APP_GOOD)]],
     hints=["Run the analysis, then look at how app.py reaches the database.",
            "CodeQL only follows data into functions it knows are sinks; a wrapper needs a model.",
            "Add a row to the sinkModel data extension: type db, path Member[run_raw].Argument[0], kind sql-injection.",
            "After the alert appears, fix it: put ? in the SQL and pass (term,) as the second argument."],
     learn=["Modelling a sink with a CodeQL data extension", "Fixing injection with parameters"],
     change="", limits="CodeQL is modelled: one taint rule over this file, switched on by the sinkModel row; no database is built.")

# ------------------------------------------------------------------------------------------------ GitOps: Sealed Secrets

_SECRET = """apiVersion: v1
kind: Secret
metadata:
  name: payments-db
  namespace: payments
stringData:
  password: Summer2026  # SIMULATED-CREDENTIAL
"""


def _secret_doc(state):
    doc = load(state, "repo/secret.yaml")
    return doc if isinstance(doc, dict) and doc.get("kind") == "Secret" else None


def kubeseal(state, args):
    src = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-f", "--secret-file")), "")
    out = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-w", "--sealed-secret-file")), "")
    if not src or not out:
        return command_fail("usage: kubeseal -f SECRET.yaml -w SEALED.yaml   (run from the repo)")
    doc = load(state, src if src.startswith("/") else f"repo/{src}")
    if not isinstance(doc, dict) or doc.get("kind") != "Secret":
        return command_fail(f"error: {src} is not a Secret manifest")
    meta, data = doc.get("metadata") or {}, doc.get("stringData") or {}
    scope = f"{meta.get('namespace', 'default')}/{meta.get('name')}"
    sealed = {k: "AgB" + base64.b64encode(hashlib.sha256(f"{scope}/{k}/{v}".encode()).digest()).decode() for k, v in data.items()}
    put(state, out if out.startswith("/") else f"{W}/repo/{out}", json.dumps({
        "apiVersion": "bitnami.com/v1alpha1", "kind": "SealedSecret",
        "metadata": {"name": meta.get("name"), "namespace": meta.get("namespace", "default")},
        "spec": {"encryptedData": sealed}}, indent=1) + "\n")
    return ok("")


def _sealed(state):
    doc = load(state, "repo/sealedsecret.yaml")
    return doc if isinstance(doc, dict) and doc.get("kind") == "SealedSecret" else {}


def _leaked_digest() -> str:
    return "AgB" + base64.b64encode(hashlib.sha256(b"payments/payments-db/password/Summer2026").digest()).decode()


def argocd(state, args):
    if args[:3] != ["app", "sync", "payments"]:
        return command_fail("usage: argocd app sync payments")
    if text(state, "repo/secret.yaml"):
        return command_fail("ComparisonError: repo policy: a plain Secret is committed (secret.yaml)", 20)
    meta = _sealed(state).get("metadata") or {}
    if meta.get("namespace") != "payments" or meta.get("name") != "payments-db":
        return command_fail("SyncFailed: SealedSecret payments-db not found for namespace payments (a sealed value opens only for the name and namespace it was sealed for)", 20)
    return ok("payments  Synced  Healthy")


dlab("gitops", "gitops-sealed-secret-plaintext", "medium", "A Database Password Sits in Plain Text in the GitOps Repository",
     ticket="Security found the payments database password in the deployment repository; Argo CD refuses to sync it.",
     symptom="The Secret manifest is committed unencrypted and the password in it has to be treated as leaked.",
     files={"repo/secret.yaml": _SECRET, "repo/kustomization.yaml": "resources:\n  - sealedsecret.yaml\n"},
     editable=("repo/secret.yaml",), tools={"kubeseal": kubeseal, "argocd": argocd},
     tasks=[("A SealedSecret for payments/payments-db is in the repo", lambda s: check((_sealed(s).get("metadata") or {}) == {"name": "payments-db", "namespace": "payments"}, "sealedsecret.yaml is missing or sealed for the wrong name or namespace")),
            ("It seals a new password, not the leaked one", lambda s: check(_sealed(s).get("spec", {}).get("encryptedData", {}).get("password") not in (None, _leaked_digest()), "the leaked password is still the one in use: change it before sealing")),
            ("The plain Secret file is gone", lambda s: check(not text(s, "repo/secret.yaml"), "secret.yaml is still in the repository"))],
     fix=["cd /root/work/repo", "sed -i 's/password: .*/password: Rotated-9f3k-2027/' secret.yaml",  # SIMULATED-CREDENTIAL
          "kubeseal -f secret.yaml -w sealedsecret.yaml", "rm secret.yaml", "argocd app sync payments"],
     partial=[["cd /root/work/repo", "kubeseal -f secret.yaml -w sealedsecret.yaml", "rm secret.yaml"]],
     hints=["Try `argocd app sync payments` and read why it refuses.", "A leaked password must be replaced, not only hidden.",
            "`kubeseal -f secret.yaml -w sealedsecret.yaml` encrypts for the cluster; only the sealed file belongs in git.",
            "Change the password, seal, delete secret.yaml, then sync."],
     learn=["Sealed Secrets and their name and namespace scope", "Rotating a secret that reached git"],
     change="", limits="kubeseal and Argo CD are modelled; sealed values are digests that stand in for ciphertext, and git history is not modelled (a real leak also stays in history).",
     damage=[["sed -i 's/sealedsecret.yaml/secret.yaml/' /root/work/repo/kustomization.yaml"]])
