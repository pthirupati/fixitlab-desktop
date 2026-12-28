"""Playbook-craft AWX labs, set B: error handling (block/rescue, any_errors_fatal), conditionals and loops, serial rollouts, delegation,
facts, failed_when / changed_when, and a lab worked from the control-node terminal.

Labs that judge a fix which an earlier broken run may already have spoiled in the live nodes (a rolling update, a rollback, a preflight)
replay the committed playbook on the untouched fleet (awx_labs_kit.replay) and also require job-history evidence from the real run.
"""

from __future__ import annotations

from . import awx_ops, awx_runner, awx_world as w
from .awx_labs import LABS
from .awx_labs_kit import (LIM_COMMON, _no_ignore, no_hiding, files_of, jt1, latest_apply, plays_of, replay, stray_check, task_index, tasks_of,
                           text_of, world)

NGINX_STOCK = "# stock nginx.conf\nserver { listen 80; }\n"


def _nginx_node(name: str, ip: str, **kw) -> dict:
    files, svc = w.with_running("/etc/nginx/nginx.conf", NGINX_STOCK)
    files.update(kw.pop("extra_files", {}))
    return w.node(name, ip, packages={"nginx": "1.24.0"}, files=files, services={"nginx": svc}, **kw)


def _webapp_node(name: str, ip: str, conf: str, **kw) -> dict:
    files, svc = w.with_running("/etc/webapp/app.conf", conf)
    files.update(kw.pop("extra_files", {}))
    for k in ("health", "health_rules"):
        if k in kw:
            svc[k] = kw.pop(k)
    return w.node(name, ip, packages={"webapp": "2.4.1"}, files=files, services={"webapp": svc}, **kw)


def _specs(names, db=True, group="webservers") -> list[tuple]:
    return [(n, [group], {}) for n in names] + ([("db01", ["dbservers"], {})] if db else [])


GROUPS = {"webservers": {}, "dbservers": {}}


def _db(nodes: dict) -> dict:
    nodes["db01"] = w.node("db01", "10.30.5.21")
    return nodes


# ───────────────────────────── ans-block-rescue-rollback ─────────────────────────────

R9_PLAY = """---
- name: Roll out the new nginx configuration safely
  hosts: webservers
  become: true
  tasks:
    - name: Keep the current config for rollback
      ansible.builtin.copy:
        src: /etc/nginx/nginx.conf
        dest: /etc/nginx/nginx.conf.bak
        remote_src: true

    - name: Deploy and validate the new configuration
      block:
        - name: Render nginx.conf
          ansible.builtin.template:
            src: nginx.conf.j2
            dest: /etc/nginx/nginx.conf
            mode: "0644"

        - name: Validate the configuration
          ansible.builtin.command: nginx -t

        - name: Reload nginx
          ansible.builtin.service:
            name: nginx
            state: reloaded
"""
R9_J2 = "worker_processes auto;\nevents { worker_connections {{ nginx_worker_connections }}; }\n{{ nginx_extra }}\nserver { listen 80; }\n"
R9_NEW = "worker_processes auto;\nevents { worker_connections 4096; }\n# no extras\nserver { listen 80; }\n"
R9_HOSTVARS = 'nginx_extra: "gzip on"\n'


def _r9_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    nodes = _db({n: _nginx_node(n, f"10.30.4.{11 + i}", extra_files={"/etc/nginx/nginx.conf.old": {"content": "", "mode": "0644", "owner": "root"}}) for i, n in enumerate(names)})
    for n in nodes.values():
        (n.get("files") or {}).pop("/etc/nginx/nginx.conf.old", None)
    world(state, files={"nginx_rollout.yml": R9_PLAY, "templates/nginx.conf.j2": R9_J2, "group_vars/webservers.yml": "nginx_worker_connections: 4096\nnginx_extra: \"# no extras\"\n",
                        "host_vars/web02.yml": R9_HOSTVARS},
          nodes=nodes, specs=_specs(names), groups=GROUPS, jt={"name": "Roll out nginx config", "playbook": "nginx_rollout.yml", "become": False},
          goal={"title": "A bad host config is left on disk after a failed validation",
                "objective": "When validation fails on a host, the rollout must put that host's previous configuration back, keep going for the others, and finish green."})


def _r9_structure(s: dict) -> tuple[bool, str]:
    tasks = tasks_of(s, "nginx_rollout.yml")
    blocks = [t for t in tasks if "block" in t]
    if not blocks:
        return False, "the deploy tasks are not in a block, so there is nowhere to hang a rescue"
    for b in blocks:
        for t in b.get("rescue") or []:
            for k, v in t.items():
                if str(k).split(".")[-1] == "copy" and isinstance(v, dict) and str(v.get("dest")) == "/etc/nginx/nginx.conf" and str(v.get("src")) == "/etc/nginx/nginx.conf.bak":
                    return True, ""
    return False, "the block has no rescue that copies /etc/nginx/nginx.conf.bak back to /etc/nginx/nginx.conf (remote_src)"


def _r9_replay(s: dict) -> tuple[bool, str]:
    if not _r9_structure(s)[0]:
        return False, "add the rollback first"
    res = replay(s)
    nodes = res.get("nodes") or {}
    if not res["ok"]:
        return False, f"on the untouched fleet the rollout still ends red: {res.get('error') or 'a host failed'}"
    if (nodes.get("web02", {}).get("files", {}).get("/etc/nginx/nginx.conf") or {}).get("content") != NGINX_STOCK:
        return False, "on the untouched fleet web02 does not end with its previous configuration"
    if (res["recap"].get("web02") or {}).get("rescued", 0) < 1:
        return False, "web02's failure was not handled by a rescue"
    for n in ("web01", "web03"):
        if (nodes.get(n, {}).get("files", {}).get("/etc/nginx/nginx.conf") or {}).get("content") != R9_NEW:
            return False, f"{n} did not receive the new configuration"
    return True, ""


def _r9_applied(s: dict) -> tuple[bool, str]:
    if not _r9_replay(s)[0]:
        return False, "make the rollout safe first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    if (j.get("recap") or {}).get("web02", {}).get("rescued", 0) < 1:
        return False, "the latest run did not exercise the rollback on web02"
    if w.conf(s, "web02", "/etc/nginx/nginx.conf") != NGINX_STOCK:
        return False, "web02 is left with a configuration other than its previous one"
    for n in ("web01", "web03"):
        if w.conf(s, n, "/etc/nginx/nginx.conf") != R9_NEW or not w.svc_current(s, n, "nginx", "/etc/nginx/nginx.conf"):
            return False, f"{n} is not serving the new configuration"
    return True, ""


def _r9_keep(s: dict) -> tuple[bool, str]:
    if files_of(s).get("host_vars/web02.yml") != R9_HOSTVARS:
        return False, "web02's host_vars were edited: the bad snippet is the test case, the rollout must cope with it"
    return _no_ignore(s, "nginx_rollout.yml")


LABS.register(
    "ans-block-rescue-rollback",
    title="Failed Validation Leaves a Broken nginx.conf on Disk",
    ticket="'Roll out nginx config' renders nginx.conf, validates it with nginx -t and reloads. web02 has a bad per-host snippet, so validation fails there and the broken file "
           "stays on disk, failing the job. Make the rollout self-healing: put the previous config back on any host that fails validation, and let the run finish green. Do not edit web02's host_vars.",
    setup=_r9_setup,
    tasks=[
        ("rescue", "Add a rescue to the deploy block that restores /etc/nginx/nginx.conf from the backup",
         "block / rescue / always: rescue runs only for hosts whose block failed. The backup copy already exists as nginx.conf.bak.", _r9_structure),
        ("replay", "Prove it on a clean fleet: web02 rolls back, web01 and web03 get the new config, the run is green",
         "A rescued host counts as recovered: its recap shows rescued=1 and failed=0.", _r9_replay),
        ("applied", "Run the template: web02 keeps its old config, web01 and web03 serve the new one",
         "Launch Roll out nginx config after syncing the fixed playbook.", _r9_applied),
    ],
    constraints=[_r9_keep, lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["nginx -t is modelled as a syntax check (each directive line must end in ; { or })."],
)


# ───────────────────────────── ans-loop-when-users ─────────────────────────────

R10_PLAY = """---
- name: Manage team accounts
  hosts: webservers
  become: true
  tasks:
    - name: Create or update active accounts
      ansible.builtin.user:
        name: "{{ item.name }}"
        groups: "{{ item.groups }}"
        shell: "{{ item.shell | default('/bin/bash') }}"
        state: present
      loop: "{{ users_list }}"
      when: item.state == 'active'

    - name: Remove departed accounts
      ansible.builtin.user:
        name: "{{ item.name }}"
        state: absent
      loop: "{{ team_users }}"
      when: item.state == 'departed'

    - name: Grant sudo to administrators
      ansible.builtin.lineinfile:
        path: /etc/sudoers.d/admins
        line: "{{ item.name }} ALL=(ALL) NOPASSWD:ALL"
        create: true
        mode: "0440"
      loop: "{{ team_users }}"
      when: item.admin == "true"
"""
R10_GV = """---
team_users:
  - {name: alice, groups: [wheel, ops], state: active, admin: true}
  - {name: bob, groups: [ops], state: active, admin: false}
  - {name: carol, groups: [], state: departed, admin: false}
"""


def _r10_setup(state: dict) -> None:
    names = ("web01", "web02")
    nodes = _db({n: w.node(n, f"10.30.4.{11 + i}", users={"carol": {"shell": "/bin/bash", "groups": []}}, files={}) for i, n in enumerate(names)})
    for n in names:
        nodes[n]["dirs"] = ["/etc/sudoers.d"]
    world(state, files={"accounts.yml": R10_PLAY, "group_vars/webservers.yml": R10_GV}, nodes=nodes, specs=_specs(names), groups=GROUPS,
          jt={"name": "Manage team accounts", "playbook": "accounts.yml", "become": False},
          goal={"title": "Team accounts are not managed correctly",
                "objective": "alice and bob must exist, carol must be removed, and only alice (an administrator) may have sudo. Fix the loops and conditions."})


def _r10_accounts(s: dict) -> tuple[bool, str]:
    for n in ("web01", "web02"):
        users = w.nd(s, n).get("users") or {}
        if "carol" in users:
            return False, f"carol still exists on {n}"
        for name, groups in (("alice", ["ops", "wheel"]), ("bob", ["ops"])):
            u = users.get(name)
            if u is None:
                return False, f"{name} does not exist on {n}"
            if sorted(u.get("groups") or []) != groups:
                return False, f"{name} on {n} has groups {u.get('groups')}, expected {groups}"
    return True, ""


def _r10_sudo(s: dict) -> tuple[bool, str]:
    if not _r10_accounts(s)[0]:
        return False, "fix the accounts first"
    for n in ("web01", "web02"):
        text = w.conf(s, n, "/etc/sudoers.d/admins")
        if text != "alice ALL=(ALL) NOPASSWD:ALL\n":
            return False, f"{n}'s /etc/sudoers.d/admins is {text!r}: only alice is an administrator, and a condition must compare the boolean admin flag correctly"
    return True, ""


def _r10_idem(s: dict) -> tuple[bool, str]:
    if not _r10_sudo(s)[0]:
        return False, "converge the accounts and sudo rules first"
    done = [j for j in w.done_jobs(s, 1) if not j.get("check_mode")]
    done.sort(key=lambda j: j["id"])
    if len(done) < 2 or any(j.get("finish_status") != "successful" for j in done[-2:]):
        return False, "run the template twice with the fixed playbook"
    if done[-1].get("changed_count") != 0:
        return False, f"the latest run changed {done[-1].get('changed_count')} task(s); a converged play changes nothing"
    return True, ""


LABS.register(
    "ans-loop-when-users",
    title="Team Accounts: Wrong Loop Variable and a Condition That Never Matches",
    ticket="'Manage team accounts' should create alice and bob (alice is the only administrator), remove carol and give sudo to administrators only. It fails on an undefined variable, "
           "and once past that nobody receives sudo.",
    setup=_r10_setup,
    tasks=[
        ("accounts", "Make the loops create alice (wheel, ops) and bob (ops) and remove carol on both hosts",
         "Compare the variable the first loop iterates with the one defined in group_vars. Items are dictionaries: item.state, item.groups.", _r10_accounts),
        ("sudo", "Give sudo to alice only",
         "item.admin is a boolean in YAML. Comparing it with the string \"true\" is never equal.", _r10_sudo),
        ("idempotent", "Run twice: the second run changes nothing",
         "Everything here is a module that describes an end state.", _r10_idem),
    ],
    constraints=[lambda s: _no_ignore(s, "accounts.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── ans-serial-rolling-health-gate ─────────────────────────────

R11_PLAY = """---
- name: Roll out webapp 2.5.0
  hosts: webservers
  become: true
  tasks:
    - name: Render app.conf for the new release
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Restart now so the health gate sees the new release
      ansible.builtin.meta: flush_handlers

    - name: Health gate
      ansible.builtin.uri:
        url: http://localhost:8080/health
        status_code: 200

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""
R11_OLD = "version=2.4.1\nlisten=8080\n"
R11_NEW = "version=2.5.0\nlisten=8080\n"


def _r11_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    rules = [{"contains": "version=2.5.0", "status": 503}]
    nodes = _db({n: _webapp_node(n, f"10.30.4.{11 + i}", R11_OLD, health_rules=rules) for i, n in enumerate(names)})
    world(state, files={"rollout.yml": R11_PLAY, "templates/app.conf.j2": R11_NEW}, nodes=nodes, specs=_specs(names), groups=GROUPS,
          jt={"name": "Roll out webapp 2.5.0", "playbook": "rollout.yml", "become": False},
          goal={"title": "A bad release must not reach the whole fleet",
                "objective": "webapp 2.5.0 has a regression that fails its health check. The rollout must update one host at a time and stop at the first failure, leaving the others on 2.4.1."})


def _r11_serial(s: dict) -> tuple[bool, str]:
    plays = plays_of(s, "rollout.yml")
    if not plays:
        return False, "rollout.yml in the synced checkout has no play"
    serial = plays[0].get("serial")
    if serial in (None, "", 0):
        return False, "the play has no serial: every host is updated at the same time"
    try:
        first = (serial[0] if isinstance(serial, list) else serial)
        text = str(first).strip()
        size = max(1, int(3 * float(text[:-1]) / 100)) if text.endswith("%") else int(text)
    except (ValueError, TypeError):
        return False, f"serial {serial!r} is not a number, a percentage or a list of those"
    if size >= 3:
        return False, "the first serial batch covers the whole fleet, so nothing is contained"
    return True, ""


def _r11_contained(s: dict) -> tuple[bool, str]:
    if not _r11_serial(s)[0]:
        return False, "limit the batch size first"
    res = replay(s)
    nodes = res.get("nodes") or {}
    if res["ok"]:
        return False, "on the untouched fleet the (broken) release passed its health gate; the gate must still fail on the first host"
    changed = [n for n in ("web01", "web02", "web03") if (nodes.get(n, {}).get("files", {}).get("/etc/webapp/app.conf") or {}).get("content") == R11_NEW]
    if len(changed) != 1:
        return False, f"on the untouched fleet the bad release reached {len(changed)} host(s) ({', '.join(changed)}); it must stop after the first"
    return True, ""


def _r11_evidence(s: dict) -> tuple[bool, str]:
    if not _r11_contained(s)[0]:
        return False, "contain the rollout first"
    done = [j for j in w.done_jobs(s, 1) if not j.get("check_mode") and j.get("project_revision") == files_head(s)]
    if not done:
        return False, "run the template with your fixed rollout (sync first); it is expected to stop red at the first host"
    j = max(done, key=lambda x: x["id"])
    touched = {t.get("host") for t in j.get("task_log") or []}
    if j.get("finish_status") == "successful":
        return False, "the latest run came out green although the release is bad"
    if touched & {"web02", "web03"}:
        return False, f"the latest run already touched {sorted(touched & {'web02', 'web03'})}: it must stop at web01"
    return True, ""


def files_head(s: dict):
    from .awx_labs_kit import _head
    return _head(s)


LABS.register(
    "ans-serial-rolling-health-gate",
    title="Bad Release Reaches Every Host at Once",
    ticket="'Roll out webapp 2.5.0' updates web01, web02 and web03 together, then fails the health gate everywhere: webapp 2.5.0 has a regression. Turn it into a rolling update that "
           "touches one host at a time and stops at the first failure, so a bad release costs one host, not the fleet. Preview with check mode before you run it for real."
           " Change control applies to the rollout, so raise a change in the Ticket tab and wait for CAB approval first.",
    setup=_r11_setup,
    tasks=[
        ("serial", "Roll out in small batches (serial) so the first failure can stop the play",
         "serial: 1 runs the whole play for one host before the next. A batch where every host fails ends the play.", _r11_serial),
        ("contained", "Prove it on a clean fleet: a failing release reaches exactly one host",
         "The health gate fails on the first host, so the play stops before web02 and web03.", _r11_contained),
        ("evidence", "Run the rolling job: it stops red at web01 and never touches web02 or web03",
         "Sync the fixed rollout, then launch. A red job is the correct result here.", _r11_evidence),
    ],
    constraints=[lambda s: _no_ignore(s, "rollout.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["Health is modelled per service: a running webapp whose config contains version=2.5.0 answers 503."],
)


# ───────────────────────────── ans-delegate-lb-drain ─────────────────────────────

R12_PLAY = """---
- name: Rolling configuration update behind the load balancer
  hosts: webservers
  become: true
  serial: 1
  tasks:
    - name: Drain this host from the load balancer
      ansible.builtin.shell: echo "{{ inventory_hostname }} DRAIN" >> /var/lib/lb/events.log

    - name: Render app.conf
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Restart before re-enabling
      ansible.builtin.meta: flush_handlers

    - name: Put this host back in rotation
      ansible.builtin.shell: echo "{{ inventory_hostname }} ENABLE" >> /var/lib/lb/events.log

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""
R12_WANT_LOG = "".join(f"web0{i} {ev}\n" for i in (1, 2, 3) for ev in ("DRAIN", "ENABLE"))
R12_NEW = "version=2.5.0\nlisten=8080\n"


def _r12_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    nodes = _db({n: _webapp_node(n, f"10.30.4.{11 + i}", R11_OLD) for i, n in enumerate(names)})
    nodes["lb01"] = w.node("lb01", "10.30.3.5")
    nodes["lb01"]["dirs"] = ["/var/lib/lb"]
    specs = [("lb01", ["loadbalancers"], {})] + _specs(names)
    world(state, files={"rolling.yml": R12_PLAY, "templates/app.conf.j2": R12_NEW}, nodes=nodes, specs=specs,
          groups={"loadbalancers": {}, "webservers": {}, "dbservers": {}}, jt={"name": "Rolling config update", "playbook": "rolling.yml", "become": False},
          goal={"title": "Load balancer is never told to drain",
                "objective": "lb01 must see DRAIN and ENABLE events for each web host in order. The play currently writes them on the web hosts themselves."})


def _r12_static(s: dict) -> tuple[bool, str]:
    tasks = tasks_of(s, "rolling.yml")
    lb = [t for t in tasks if any(str(k).split(".")[-1] == "shell" and "events.log" in str(v) for k, v in t.items())]
    if len(lb) < 2:
        return False, "the drain and enable tasks are missing from the playbook"
    for t in lb:
        if str(t.get("delegate_to") or "") != "lb01":
            return False, f"'{t.get('name')}' runs on the web host itself: it must be delegated to the load balancer"
    return True, ""


def _r12_replay(s: dict) -> tuple[bool, str]:
    if not _r12_static(s)[0]:
        return False, "delegate the load-balancer tasks first"
    res = replay(s)
    if not res["ok"]:
        return False, f"on the untouched fleet the rolling update fails: {res.get('error') or 'a task failed'}"
    nodes = res["nodes"]
    log = ((nodes.get("lb01") or {}).get("files") or {}).get("/var/lib/lb/events.log", {}).get("content", "")
    if log != R12_WANT_LOG:
        return False, f"lb01's events.log would read {log!r}; expected each host drained, updated, then enabled, one host at a time"
    ok, why = stray_check(res, ["/var/lib/lb/events.log"], ["web01", "web02", "web03"])
    if not ok:
        return False, why
    return True, ""


def _r12_applied(s: dict) -> tuple[bool, str]:
    if not _r12_replay(s)[0]:
        return False, "fix the delegation first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    if not w.conf(s, "lb01", "/var/lib/lb/events.log").endswith(R12_WANT_LOG):
        return False, "lb01's real events.log does not end with the drain/enable sequence: run the template"
    for n in ("web01", "web02", "web03"):
        if w.conf(s, n, "/etc/webapp/app.conf") != R12_NEW or not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"{n} is not on the new configuration"
    return True, ""


LABS.register(
    "ans-delegate-lb-drain",
    title="Drain Events Land on the Web Hosts, Not on the Load Balancer",
    ticket="'Rolling config update' should record DRAIN then ENABLE for each web host on lb01 (/var/lib/lb/events.log) around the update. The job is green, but lb01's log stays empty: "
           "the events are written on the web servers.",
    setup=_r12_setup,
    tasks=[
        ("delegate", "Run the drain and enable tasks on the load balancer instead of on the web host",
         "delegate_to runs a task against another host while keeping the current host's variables, so inventory_hostname still names the web host.", _r12_static),
        ("replay", "Prove it on a clean fleet: lb01 sees web01, web02, web03 drained and enabled one at a time and no web host has the log",
         "serial: 1 interleaves the events per host.", _r12_replay),
        ("applied", "Run the template: lb01 has the events and every web host has the new config",
         "Sync the fixed playbook, then launch.", _r12_applied),
    ],
    constraints=[lambda s: _no_ignore(s, "rolling.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["delegate_to targets any host the controller can reach; lb01 is an ordinary managed node here, not a real appliance."],
)


# ───────────────────────────── ans-facts-custom-fact-sizing ─────────────────────────────

R13_PLAY = """---
- name: Size the webapp from the host's facts
  hosts: webservers
  become: true
  gather_facts: false
  tasks:
    - name: Render app.conf
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""
R13_J2 = ("cache_mb={{ (ansible_memtotal_mb * 0.25) | int }}\nworkers={{ ansible_processor_vcpus }}\n"
          "log_level={{ 'debug' if ansible_local.tier.role == 'canary' else 'info' }}\n")
R13_WANT = {"web01": "cache_mb=2000\nworkers=4\nlog_level=info\n", "web02": "cache_mb=1000\nworkers=2\nlog_level=info\n", "web03": "cache_mb=500\nworkers=2\nlog_level=debug\n"}


def _r13_setup(state: dict) -> None:
    sizes = {"web01": (8000, 4, "prod"), "web02": (4000, 2, "prod"), "web03": (2000, 2, "canary")}
    nodes = {}
    for i, (n, (mem, cpu, role)) in enumerate(sizes.items()):
        nodes[n] = _webapp_node(n, f"10.30.4.{11 + i}", "cache_mb=0\n", facts={"mem_mb": mem, "vcpus": cpu},
                                extra_files={"/etc/ansible/facts.d/tier.fact": {"content": f"[general]\nrole={role}\n", "mode": "0644", "owner": "root"}})
    nodes = _db(nodes)
    world(state, files={"size.yml": R13_PLAY, "templates/app.conf.j2": R13_J2}, nodes=nodes, specs=_specs(tuple(sizes)), groups=GROUPS,
          jt={"name": "Size webapp", "playbook": "size.yml", "become": False},
          goal={"title": "Webapp sizing template cannot read host facts",
                "objective": "Each host's config must derive cache_mb (a quarter of RAM), workers (vCPUs) and log_level (debug on the canary, from the host's custom tier fact)."})


def _r13_facts(s: dict) -> tuple[bool, str]:
    plays = plays_of(s, "size.yml")
    if not plays:
        return False, "size.yml in the synced checkout has no play"
    gf = plays[0].get("gather_facts", True)
    has_setup = any(str(k).split(".")[-1] == "setup" for t in tasks_of(s, "size.yml") for k in t)
    if str(gf).lower() in ("false", "no", "0") and not has_setup:
        return False, "gather_facts is off and nothing runs the setup module, so ansible_memtotal_mb and ansible_local do not exist"
    return True, ""


def _r13_rendered(s: dict) -> tuple[bool, str]:
    if not _r13_facts(s)[0]:
        return False, "make facts available first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n, want in R13_WANT.items():
        got = w.conf(s, n, "/etc/webapp/app.conf")
        if got != want:
            return False, f"{n}'s app.conf is {got!r}, expected {want!r} (custom facts live under ansible_local.<file>.<section>.<key>)"
    return True, ""


def _r13_serving(s: dict) -> tuple[bool, str]:
    if not _r13_rendered(s)[0]:
        return False, "render the configuration first"
    for n in R13_WANT:
        if not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"webapp on {n} is not running the new configuration"
    return True, ""


LABS.register(
    "ans-facts-custom-fact-sizing",
    title="Config Sizing From Facts: Facts Off and the Wrong Custom-Fact Path",
    ticket="'Size webapp' sizes each host from its facts: cache is a quarter of RAM, workers equal the vCPUs, and the canary logs at debug (each host carries a tier custom fact in "
           "/etc/ansible/facts.d/tier.fact). The template fails with undefined variables.",
    setup=_r13_setup,
    tasks=[
        ("facts", "Make the play gather facts (or run setup) so the host facts exist",
         "gather_facts: false skips the setup module, so no ansible_* fact is defined.", _r13_facts),
        ("rendered", "Render each host's config correctly: cache_mb, workers and log_level from facts and the custom tier fact",
         "A custom fact file tier.fact with a [general] section is read as ansible_local.tier.general.role.", _r13_rendered),
        ("serving", "Confirm webapp restarted onto the new configuration everywhere",
         "The handler restarts webapp when app.conf changes.", _r13_serving),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"]), lambda s: _facts_unchanged(s)],
    limitations=LIM_COMMON + ["Facts are derived from the node model (memory, vCPUs, distribution, address) and custom facts from /etc/ansible/facts.d/*.fact."],
)


def _facts_unchanged(s: dict) -> tuple[bool, str]:
    for n, (mem, cpu) in {"web01": (8000, 4), "web02": (4000, 2), "web03": (2000, 2)}.items():
        f = w.nd(s, n).get("facts") or {}
        if f.get("mem_mb") != mem or f.get("vcpus") != cpu:
            return False, f"the facts of {n} were altered"
    return True, ""


# ───────────────────────────── ans-failed-when-grep-gate ─────────────────────────────

R14_PLAY = """---
- name: Login banner policy
  hosts: webservers
  become: true
  tasks:
    - name: Check whether the banner is already present
      ansible.builtin.command: grep -q "Authorized use only" /etc/issue.net
      register: banner_check

    - name: Install the banner when it is missing
      ansible.builtin.copy:
        content: "Authorized use only\\n"
        dest: /etc/issue.net
        mode: "0644"
      when: banner_check.rc != 0
"""
BANNER_TEXT = "Authorized use only\n"


def _r14_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    texts = {"web01": BANNER_TEXT, "web02": "\n", "web03": "Welcome\n"}
    nodes = _db({n: w.node(n, f"10.30.4.{11 + i}", files={"/etc/issue.net": {"content": texts[n], "mode": "0644", "owner": "root"}}) for i, n in enumerate(names)})
    world(state, files={"banner.yml": R14_PLAY}, nodes=nodes, specs=_specs(names), groups=GROUPS,
          jt={"name": "Login banner", "playbook": "banner.yml", "become": False},
          goal={"title": "Login banner job fails when the banner is missing",
                "objective": "The job fails on hosts without the banner (grep exits 1) and reports a change on hosts that have it. Make the check a read-only probe."})


def _r14_static(s: dict) -> tuple[bool, str]:
    tasks = tasks_of(s, "banner.yml")
    if not tasks:
        return False, "banner.yml in the synced checkout has no tasks"
    for t in tasks:
        for k, v in t.items():
            if str(k).split(".")[-1] in ("command", "shell") and "grep" in str(v) + str(t.get("args")):
                if "failed_when" not in t:
                    return False, f"'{t.get('name')}' fails the host when grep exits 1 (no match): say what counts as a failure with failed_when"
                if "changed_when" not in t:
                    return False, f"'{t.get('name')}' reports changed on every run: a read-only probe should set changed_when"
    return True, ""


def _r14_state(s: dict) -> tuple[bool, str]:
    if not _r14_static(s)[0]:
        return False, "fix the probe task first"
    for n in ("web01", "web02", "web03"):
        if w.conf(s, n, "/etc/issue.net") != BANNER_TEXT:
            return False, f"{n}'s /etc/issue.net is {w.conf(s, n, '/etc/issue.net')!r}, expected the banner exactly once"
    return True, ""


def _r14_idem(s: dict) -> tuple[bool, str]:
    if not _r14_state(s)[0]:
        return False, "converge all three hosts first"
    done = sorted((j for j in w.done_jobs(s, 1) if not j.get("check_mode")), key=lambda j: j["id"])
    if len(done) < 2 or any(j.get("finish_status") != "successful" for j in done[-2:]):
        return False, "run the template twice with the fixed playbook"
    if done[-1].get("changed_count") != 0 or done[-1].get("project_revision") != files_head(s):
        return False, "the latest run still reports changes (or used an older checkout): a read-only probe must not report changed"
    return True, ""


LABS.register(
    "ans-failed-when-grep-gate",
    title="Probe Task Fails the Host and Always Reports Changed",
    ticket="'Login banner' first checks for the banner with grep, then installs it where missing. grep exits 1 when the banner is absent, which Ansible treats as a failure, and the "
           "check always shows as changed. Make the check a proper read-only probe and converge web01, web02 and web03.",
    setup=_r14_setup,
    tasks=[
        ("probe", "Make the grep task a read-only probe: say when it really fails, and that it never changes anything",
         "rc 1 means 'not found' for grep; rc 2 or more is a real error. failed_when and changed_when read the registered result.", _r14_static),
        ("converged", "Converge all three hosts: the banner exactly once in /etc/issue.net",
         "web02 and web03 need the banner; web01 already has it.", _r14_state),
        ("idempotent", "Run twice: the second run reports changed=0",
         "A probe that is not changed_when: false breaks idempotency.", _r14_idem),
    ],
    constraints=[lambda s: no_hiding(s, "banner.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── ans-any-errors-fatal-preflight ─────────────────────────────

R15_PLAY = """---
- name: Upgrade webapp with a disk preflight
  hosts: webservers
  become: true
  tasks:
    - name: Preflight, enough free disk for the new release
      ansible.builtin.assert:
        that:
          - (ansible_mounts | selectattr('mount', 'equalto', '/') | first).size_available > 5 * 1024 * 1024 * 1024
        fail_msg: less than 5 GiB free on /

    - name: Render app.conf for the new release
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""


def _r15_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    free = {"web01": 30, "web02": 2, "web03": 25}
    nodes = _db({n: _webapp_node(n, f"10.30.4.{11 + i}", R11_OLD, facts={"disk_free_gb": free[n]}) for i, n in enumerate(names)})
    world(state, files={"upgrade.yml": R15_PLAY, "templates/app.conf.j2": R11_NEW}, nodes=nodes, specs=_specs(names), groups=GROUPS,
          jt={"name": "Upgrade webapp", "playbook": "upgrade.yml", "become": False},
          goal={"title": "A failed preflight on one host does not stop the upgrade elsewhere",
                "objective": "web02 is short of disk. If any host fails the preflight, no host may be upgraded."})


def _r15_static(s: dict) -> tuple[bool, str]:
    plays = plays_of(s, "upgrade.yml")
    if not plays:
        return False, "upgrade.yml in the synced checkout has no play"
    play = plays[0]
    on_play = str(play.get("any_errors_fatal")).lower() in ("true", "yes", "1")
    on_task = any(str(t.get("any_errors_fatal")).lower() in ("true", "yes", "1") for t in tasks_of(s, "upgrade.yml"))
    if not (on_play or on_task):
        return False, "any_errors_fatal is not set: hosts that pass the preflight carry on and get upgraded while web02 fails"
    return True, ""


def _r15_replay(s: dict) -> tuple[bool, str]:
    if not _r15_static(s)[0]:
        return False, "make a preflight failure fatal for the whole play first"
    res = replay(s)
    nodes = res.get("nodes") or {}
    if res["ok"]:
        return False, "on the untouched fleet the run is green although web02 fails its preflight"
    for n in ("web01", "web02", "web03"):
        if (nodes.get(n, {}).get("files", {}).get("/etc/webapp/app.conf") or {}).get("content") != R11_OLD:
            return False, f"on the untouched fleet {n} was changed although the preflight failed on web02"
    return True, ""


def _r15_evidence(s: dict) -> tuple[bool, str]:
    if not _r15_replay(s)[0]:
        return False, "prove the abort on a clean fleet first"
    done = [j for j in w.done_jobs(s, 1) if not j.get("check_mode") and j.get("project_revision") == files_head(s)]
    if not done:
        return False, "run the template with the fixed playbook: it is expected to fail the preflight"
    j = max(done, key=lambda x: x["id"])
    if j.get("finish_status") == "successful":
        return False, "the latest run is green: web02 must fail the preflight"
    if any("Render" in str(t.get("task")) for t in j.get("task_log") or []):
        return False, "the latest run still rendered the config on some host after the preflight failed"
    return True, ""


def _r15_facts(s: dict) -> tuple[bool, str]:
    if (w.nd(s, "web02").get("facts") or {}).get("disk_free_gb") != 2:
        return False, "web02's disk was changed: the preflight must be what protects it"
    return _no_ignore(s, "upgrade.yml")


LABS.register(
    "ans-any-errors-fatal-preflight",
    title="One Host Fails the Preflight, the Rest Are Upgraded Anyway",
    ticket="'Upgrade webapp' asserts at least 5 GiB free on / before changing anything. web02 has 2 GiB, the assert fails there, and web01 and web03 are upgraded regardless, "
           "leaving a mixed fleet. A preflight failure anywhere must abort the whole play before any host changes.",
    setup=_r15_setup,
    tasks=[
        ("fatal", "Make a failure on any host abort the play for all hosts",
         "By default a failed host drops out and the others continue. any_errors_fatal changes that for the play (or one task).", _r15_static),
        ("replay", "Prove it on a clean fleet: with web02 failing, no host is changed",
         "A play that aborts after the preflight never reaches the template task.", _r15_replay),
        ("evidence", "Run the template: it stops red at the preflight and renders nothing",
         "Sync the fixed playbook, then launch. A red job is the correct result.", _r15_evidence),
    ],
    constraints=[_r15_facts, lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── ans-terminal-check-diff-fix-drift ─────────────────────────────

R16_PLAY = """---
- name: Baseline sshd configuration
  hosts: webservers
  become: true
  tasks:
    - name: Disable root login
      ansible.builtin.lineinfile:
        path: /etc/ssh/sshd_config
        regexp: "^#?PermitRootLogin"
        line: PermitRootLogin no
      notify: Restart sshd

    - name: Limit authentication attempts
      ansible.builtin.lineinfile:
        path: /etc/ssh/sshd_config
        regexp: "^#?MaxAuthTries"
        line: MaxAuthTries 3
      notify: Restart sshd

  handlers:
    - name: Restart sshd
      ansible.builtin.service:
        name: sshd
        state: restarted
"""
SSHD_GOOD = "# hardened sshd_config\nPermitRootLogin no\nMaxAuthTries 3\n"
SSHD_DRIFT = "# hardened sshd_config\nPermitRootLogin yes\nMaxAuthTries 6\n"


def _r16_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    nodes = {}
    for i, n in enumerate(names):
        content = SSHD_DRIFT if n == "web02" else SSHD_GOOD
        files, svc = w.with_running("/etc/ssh/sshd_config", content)
        nodes[n] = w.node(n, f"10.30.4.{11 + i}", files=files, services={"sshd": svc})
    nodes = _db(nodes)
    world(state, files={"baseline_sshd.yml": R16_PLAY}, nodes=nodes, specs=_specs(names), groups=GROUPS,
          jt={"name": "Baseline sshd", "playbook": "baseline_sshd.yml", "become": False},
          goal={"title": "web02 drifted from the sshd baseline",
                "objective": "Open the Terminal. Preview what the baseline would change on web02 (check mode with a diff), apply it to web02 only, and prove it is now clean."})


def _cli_runs(s: dict) -> list[dict]:
    return list(s.get("cli_runs") or [])


def _r16_preview(s: dict) -> tuple[bool, str]:
    for r in _cli_runs(s):
        if r["playbook"].endswith("baseline_sshd.yml") and r["check"] and r["diff"] and r["rc"] == 0 and r["changed"] > 0 and "web02" in r["hosts"]:
            return True, ""
    return False, "no check-mode run with --diff of baseline_sshd.yml has shown the drift on web02 yet (try ansible-playbook baseline_sshd.yml --check --diff -l web02 in the Terminal)"


def _r16_fixed(s: dict) -> tuple[bool, str]:
    if not _r16_preview(s)[0]:
        return False, "preview the change first"
    if w.conf(s, "web02", "/etc/ssh/sshd_config") != SSHD_GOOD:
        return False, "web02's sshd_config is still not the baseline"
    if not w.svc_current(s, "web02", "sshd", "/etc/ssh/sshd_config"):
        return False, "sshd on web02 has not been restarted onto the corrected configuration"
    return True, ""


def _r16_clean(s: dict) -> tuple[bool, str]:
    if not _r16_fixed(s)[0]:
        return False, "apply the baseline to web02 first"
    real = [r for r in _cli_runs(s) if r["playbook"].endswith("baseline_sshd.yml") and not r["check"] and r["rc"] == 0 and "web02" in r["hosts"]]
    if not real:
        return False, "no real (non-check) run of the baseline from the Terminal has finished on web02"
    last = real[-1]
    if last["changed"] != 0:
        return False, "run the baseline on web02 once more: a clean host reports changed=0"
    return True, ""


def _r16_scope(s: dict) -> tuple[bool, str]:
    for r in _cli_runs(s):
        if not r["check"] and r["playbook"].endswith("baseline_sshd.yml") and (not r["limit"] or "web02" not in r["limit"]):
            return False, "a real run touched more than web02 (use -l web02 during this maintenance window)"
    return w.untouched(s, ["web01", "web03", "db01"])


LABS.register(
    "ans-terminal-check-diff-fix-drift",
    title="Terminal: Preview, Apply and Verify a Drifted Host",
    ticket="web02's sshd_config drifted (PermitRootLogin yes, MaxAuthTries 6). In the Terminal, preview the baseline on web02 with --check --diff, apply it to web02 only "
           "(-l web02, maintenance window), then run it again to prove the host is clean. web01 and web03 must not be touched.",
    setup=_r16_setup,
    tasks=[
        ("preview", "Preview the drift: a check-mode run with --diff limited to web02 that shows changes",
         "ansible-playbook baseline_sshd.yml --check --diff -l web02 changes nothing but prints what would change.", _r16_preview),
        ("apply", "Apply the baseline to web02 so its sshd_config is correct and sshd runs it",
         "Drop --check. The handler restarts sshd when the file changes.", _r16_fixed),
        ("verify", "Verify: a second real run on web02 reports changed=0",
         "Idempotence is the proof that the drift is gone.", _r16_clean),
    ],
    constraints=[_r16_scope],
    limitations=LIM_COMMON + ["The Terminal is a model of the control node: runs use the project's synced checkout, and the preview/apply history is read from what you ran there."],
)

__all__ = ["task_index", "text_of", "jt1", "awx_ops", "awx_runner", "files_of"]
