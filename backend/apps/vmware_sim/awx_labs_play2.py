"""Playbook-craft AWX labs, set A: inventory groups and variable precedence, roles, handlers, Jinja templates, Galaxy roles and
collections, multiple vault ids, privilege escalation scope.

Each lab plants one realistic fault in the project repository, the inventory or the template, and is graded on the controller state,
the managed nodes' resulting state and the job history. See awx_labs_kit for the world builder and the replay helper.
"""

from __future__ import annotations

from . import awx_ops, awx_runner, awx_vault, awx_world as w
from .awx_labs import LABS
from .awx_labs_kit import LIM_COMMON, _head, _no_ignore, files_of, jt1, latest_apply, text_of, world

WEBAPP_HANDLER = """
  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""


def _webapp_node(name: str, ip: str, conf: str, **kw) -> dict:
    files, svc = w.with_running("/etc/webapp/app.conf", conf)
    files.update(kw.pop("extra_files", {}))
    return w.node(name, ip, packages={"webapp": "2.4.1"}, files=files, services={"webapp": svc}, **kw)


def _no_overrides(s: dict) -> tuple[bool, str]:
    jt = jt1(s)
    if str(jt.get("extra_vars") or "").strip() not in ("", "---", "{}"):
        return False, "the template's extra variables were used to override the value; fix the source of the problem"
    if jt.get("survey_enabled"):
        return False, "a survey was added to override the value; fix the source of the problem"
    return True, ""


# ───────────────────────────── ans-inventory-group-children-precedence ─────────────────────────────

R1_PLAY = """---
- name: Render the webapp configuration
  hosts: webservers
  become: true
  tasks:
    - name: Install webapp
      ansible.builtin.package:
        name: webapp
        state: present

    - name: Render app.conf
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Keep webapp running
      ansible.builtin.service:
        name: webapp
        state: started
        enabled: true
""" + WEBAPP_HANDLER
R1_J2 = "listen={{ web_port }}\nenv={{ app_env }}\nregion={{ region }}\n"
R1_OLD = "listen=8080\nenv=staging\nregion=eu\n"
R1_WANT = {"web01": "listen=8080\nenv=prod\nregion=eu\n", "web02": "listen=8080\nenv=prod\nregion=eu\n", "web03": "listen=9090\nenv=canary\nregion=eu\n"}


def _r1_setup(state: dict) -> None:
    groups = {"webservers": {"vars": {"web_port": 8080}, "children": ["web_prod"]}, "web_prod": {"vars": {"app_env": "prod"}},
              "web_canary": {"vars": {"web_port": 9090, "app_env": "canary"}}, "dbservers": {}}
    specs = [("web01", ["web_prod"], {}), ("web02", ["web_prod"], {"web_port": 8081}), ("web03", ["web_canary"], {}), ("db01", ["dbservers"], {})]
    nodes = {n: _webapp_node(n, f"10.30.4.{11 + i}", R1_OLD) for i, n in enumerate(("web01", "web02", "web03"))}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    world(state, files={"webapp.yml": R1_PLAY, "templates/app.conf.j2": R1_J2}, nodes=nodes, specs=specs, groups=groups, inv_vars={"region": "eu"},
          jt={"name": "Render webapp config", "playbook": "webapp.yml", "become": False},
          goal={"title": "Canary and production webapp settings are wrong",
                "objective": "Production hosts (web01, web02) must listen on 8080 with env prod, the canary (web03) on 9090 with env canary, all with region eu."})


def _r1_built(s: dict) -> dict:
    return awx_ops.build_inventory(s, awx_ops.inventory_by(s, 1))


def _r1_groups(s: dict) -> tuple[bool, str]:
    inv = awx_ops.inventory_by(s, 1)
    kids = ((inv.get("groups") or {}).get("webservers") or {}).get("children") or []
    members = awx_runner.group_members(_r1_built(s))
    if "web03" not in members.get("webservers", set()):
        return False, ("the play targets webservers, but web03 (in web_canary) is not a member of it: a host is only in a parent group "
                       f"when its group is a child of it (webservers children: {kids or 'none'})")
    return True, ""


def _r1_effective(s: dict) -> tuple[bool, str]:
    if not _r1_groups(s)[0]:
        return False, "make web03 part of the webservers group first"
    run = awx_runner.Run(playbook="x", files=files_of(s), inv=_r1_built(s), nodes={}, machine={}, vault_secrets=[])
    for host, port, env in (("web01", 8080, "prod"), ("web02", 8080, "prod"), ("web03", 9090, "canary")):
        v = run.inventory_vars(host)
        if str(v.get("web_port")) != str(port) or v.get("app_env") != env:
            return False, f"{host} resolves web_port={v.get('web_port')} app_env={v.get('app_env')}, expected {port} and {env}"
    return True, ""


def _r1_deployed(s: dict) -> tuple[bool, str]:
    if not _r1_effective(s)[0]:
        return False, "fix the inventory so every host resolves its own port and environment first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n, want in R1_WANT.items():
        if w.conf(s, n, "/etc/webapp/app.conf") != want:
            return False, f"{n}'s app.conf is not what its group variables say it should be"
        if not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"webapp on {n} is not running its current configuration"
    return True, ""


LABS.register(
    "ans-inventory-group-children-precedence",
    title="Canary and Production Get the Wrong Webapp Settings",
    ticket="'Render webapp config' must give web01 and web02 port 8080 / env prod and the canary web03 port 9090 / env canary (region eu for all). The canary never "
           "gets configured and one production host listens on the wrong port.",
    setup=_r1_setup,
    tasks=[
        ("children", "Make the canary group part of the webservers group so the play reaches web03",
         "Inventories > Production > Groups: a group inherits its parent's variables only when it is listed as a child.", _r1_groups),
        ("precedence", "Make every host resolve its own web_port and app_env from the inventory",
         "Variable precedence among inventory sources: child group over parent group, host variable over any group. Find the stale host variable.", _r1_effective),
        ("deployed", "Run the template and confirm each host's app.conf and running service match its variables",
         "The handler restarts webapp wherever the file changed.", _r1_deployed),
    ],
    constraints=[_no_overrides, lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── ans-role-vars-vs-defaults ─────────────────────────────

R2_SITE = """---
- name: Configure webapp through its role
  hosts: webservers
  become: true
  roles:
    - webapp_cfg
"""
R2_TASKS = """---
- name: Install webapp
  ansible.builtin.package:
    name: webapp
    state: present

- name: Render app.conf
  ansible.builtin.template:
    src: app.conf.j2
    dest: /etc/webapp/app.conf
    mode: "0644"
  notify: Restart webapp

- name: Keep webapp running
  ansible.builtin.service:
    name: webapp
    state: started
    enabled: true
"""
R2_HANDLERS = "---\n- name: Restart webapp\n  ansible.builtin.service:\n    name: webapp\n    state: restarted\n"
R2_DEFAULTS = "---\nwebapp_port: 8080\nwebapp_workers: 2\n"
R2_VARS = "---\nwebapp_workers: 2\n"
R2_GV = "---\nwebapp_port: 8443\nwebapp_workers: 6\n"
R2_J2 = "listen={{ webapp_port }}\nworkers={{ webapp_workers }}\n"
R2_WANT = "listen=8443\nworkers=6\n"
R2_ROLE = "roles/webapp_cfg/"


def _r2_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs = [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]
    nodes = {n: _webapp_node(n, f"10.30.4.{11 + i}", "listen=8080\nworkers=2\n") for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    files = {"site.yml": R2_SITE, f"{R2_ROLE}tasks/main.yml": R2_TASKS, f"{R2_ROLE}handlers/main.yml": R2_HANDLERS,
             f"{R2_ROLE}defaults/main.yml": R2_DEFAULTS, f"{R2_ROLE}vars/main.yml": R2_VARS, f"{R2_ROLE}templates/app.conf.j2": R2_J2,
             "group_vars/webservers.yml": R2_GV}
    world(state, files=files, nodes=nodes, specs=specs, groups={"webservers": {}, "dbservers": {}},
          jt={"name": "Configure webapp", "playbook": "site.yml", "become": False},
          goal={"title": "The group_vars value for webapp_workers is ignored",
                "objective": "group_vars/webservers.yml asks for 6 workers and port 8443, but the hosts get 2 workers. Find out why a group variable loses, and fix it at the source."})


def _r2_vars(s: dict) -> tuple[bool, str]:
    files = files_of(s)
    try:
        role_vars = awx_runner.parse_yaml(files.get(f"{R2_ROLE}vars/main.yml", ""), "vars") or {}
        defaults = awx_runner.parse_yaml(files.get(f"{R2_ROLE}defaults/main.yml", ""), "defaults") or {}
    except awx_runner.PlayError:
        return False, "the role's vars or defaults file is not valid YAML"
    if "webapp_workers" in role_vars:
        return False, ("roles/webapp_cfg/vars/main.yml still defines webapp_workers: variables there outrank group_vars, inventory and play vars, "
                       "so nothing outside the role can change them")
    if "webapp_workers" not in defaults:
        return False, "the role no longer offers webapp_workers as an overridable default"
    return True, ""


def _r2_deployed(s: dict) -> tuple[bool, str]:
    if not _r2_vars(s)[0]:
        return False, "fix where the role defines webapp_workers first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n in ("web01", "web02"):
        if w.conf(s, n, "/etc/webapp/app.conf") != R2_WANT:
            return False, f"{n}'s app.conf is {w.conf(s, n, '/etc/webapp/app.conf')!r}, expected port 8443 and 6 workers"
    return True, ""


def _r2_serving(s: dict) -> tuple[bool, str]:
    if not _r2_deployed(s)[0]:
        return False, "deploy the corrected role first"
    for n in ("web01", "web02"):
        if not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"webapp on {n} still runs its old configuration"
    return True, ""


LABS.register(
    "ans-role-vars-vs-defaults",
    title="Group Variable Ignored: Role vars Beat group_vars",
    ticket="group_vars/webservers.yml sets webapp_workers: 6 and webapp_port: 8443, yet the webapp role leaves web01 and web02 with 2 workers. Fix the cause in the "
           "repository (do not paper over it with extra variables) and roll out the configuration.",
    setup=_r2_setup,
    tasks=[
        ("source", "Stop the role from forcing webapp_workers: keep it a default that group_vars can override",
         "Compare roles/webapp_cfg/defaults/main.yml with roles/webapp_cfg/vars/main.yml and the precedence list in the Ansible docs.", _r2_vars),
        ("deployed", "Run the template so both hosts render port 8443 and 6 workers",
         "Commit the role file, sync the project, then launch Configure webapp.", _r2_deployed),
        ("serving", "Confirm webapp is running the new configuration on both hosts",
         "The role's handler restarts webapp when app.conf changes.", _r2_serving),
    ],
    constraints=[_no_overrides, lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── ans-handlers-flush-before-smoke-test ─────────────────────────────

R3_PLAY = """---
- name: Move webapp to its new port
  hosts: webservers
  become: true
  tasks:
    - name: Render app.conf
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Smoke test the new port
      ansible.builtin.uri:
        url: "http://localhost:{{ webapp_port }}/health"
        status_code: 200
""" + WEBAPP_HANDLER


def _r3_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs = [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]
    nodes = {n: _webapp_node(n, f"10.30.4.{11 + i}", "listen=8080\n") for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    world(state, files={"move_port.yml": R3_PLAY, "templates/app.conf.j2": "listen={{ webapp_port }}\n", "group_vars/webservers.yml": "webapp_port: 9090\n"},
          nodes=nodes, specs=specs, groups={"webservers": {}, "dbservers": {}}, jt={"name": "Move webapp port", "playbook": "move_port.yml", "become": False},
          goal={"title": "Port move fails its own smoke test",
                "objective": "'Move webapp port' changes webapp from 8080 to 9090 but its smoke test on 9090 always fails. Make the run succeed with webapp listening on 9090."})


def _r3_order(s: dict) -> tuple[bool, str]:
    from .awx_labs_kit import tasks_of, task_index
    tasks = tasks_of(s, "move_port.yml")
    if not tasks:
        return False, "move_port.yml in the synced checkout has no tasks (is it valid and synced?)"

    def is_uri(t):
        return any(str(k).split(".")[-1] == "uri" for k in t)

    def is_tpl(t):
        return any(str(k).split(".")[-1] == "template" for k in t)

    def restarts(t):
        if "meta" in t or "ansible.builtin.meta" in t:
            raw = str(t.get("meta") or t.get("ansible.builtin.meta"))
            return raw.strip() == "flush_handlers"
        for k, v in t.items():
            if str(k).split(".")[-1] == "service" and isinstance(v, dict) and v.get("state") == "restarted":
                return True
        return False
    u = task_index(tasks, is_uri)
    t0 = task_index(tasks, is_tpl)
    if u is None or t0 is None:
        return False, "the playbook must still render the config and smoke test it"
    if not any(restarts(t) for t in tasks[t0 + 1:u]):
        return False, "nothing restarts webapp between rendering the config and the smoke test: handlers wait until the end of the play"
    return True, ""


def _r3_deployed(s: dict) -> tuple[bool, str]:
    if not _r3_order(s)[0]:
        return False, "restart webapp before the smoke test first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n in ("web01", "web02"):
        if "listen=9090" not in w.conf(s, n, "/etc/webapp/app.conf"):
            return False, f"{n} does not have the 9090 configuration"
    return True, ""


def _r3_serving(s: dict) -> tuple[bool, str]:
    from . import awx_modules
    if not _r3_deployed(s)[0]:
        return False, "run the corrected playbook first"
    for n in ("web01", "web02"):
        if 9090 not in awx_modules.listening(w.nd(s, n)):
            return False, (f"webapp on {n} is not listening on 9090: the config on disk is new but the running service was never restarted "
                           "(a task that already changed the file will not notify its handler again on the next run)")
    return True, ""


LABS.register(
    "ans-handlers-flush-before-smoke-test",
    title="Handlers Run Too Late: The Smoke Test Fails Before the Restart",
    ticket="'Move webapp port' renders a new app.conf (9090) and then smoke-tests http://localhost:9090/health, which fails because webapp is still on 8080. Fix the "
           "playbook so the restart happens before the check, and get both web hosts listening on 9090.",
    setup=_r3_setup,
    tasks=[
        ("order", "Make webapp restart between the config change and the smoke test",
         "Handlers fire at the end of the play (or on meta: flush_handlers). Put a flush, or an explicit restart, before the check.", _r3_order),
        ("deployed", "Run the job: the smoke test must pass on web01 and web02",
         "Commit, sync, launch Move webapp port.", _r3_deployed),
        ("serving", "Confirm webapp is actually listening on 9090 on both hosts",
         "If a first failed run already put the new file in place, the task no longer reports changed and its handler stays silent: restart the service another way "
         "(an ad hoc `ansible webservers -b -m service -a 'name=webapp state=restarted'` from the Terminal, or a play that restarts unconditionally).", _r3_serving),
    ],
    constraints=[lambda s: _no_ignore(s, "move_port.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["Listening ports are derived from the configuration the service was last (re)started with."],
)


# ───────────────────────────── ans-template-jinja-loop-render ─────────────────────────────

R4_PLAY = """---
- name: Render the HAProxy configuration
  hosts: loadbalancers
  become: true
  tasks:
    - name: Install haproxy
      ansible.builtin.package:
        name: haproxy
        state: present

    - name: Render haproxy.cfg
      ansible.builtin.template:
        src: haproxy.cfg.j2
        dest: /etc/haproxy/haproxy.cfg
        mode: "0644"
      notify: Reload haproxy

    - name: Keep haproxy running
      ansible.builtin.service:
        name: haproxy
        state: started
        enabled: true

  handlers:
    - name: Reload haproxy
      ansible.builtin.service:
        name: haproxy
        state: reloaded
"""
R4_J2 = """global
    maxconn {{ lb_maxconn }}
frontend www
    bind *:{{ lb_port }}
    default_backend app
backend app
    balance roundrobin
{% for s in app_server %}
    server {{ s.name }} {{ s.address }}:{{ s.port }} check{{ ' backup' if s.backup }}
{% endfor %}
"""
R4_GV = """---
lb_maxconn: 4096
lb_port: 80
app_servers:
  - {name: web01, addr: 10.30.4.11, port: 8080}
  - {name: web02, addr: 10.30.4.12, port: 8080}
  - {name: web03, addr: 10.30.4.13, port: 8080, backup: true}
"""
R4_WANT = ("global\n    maxconn 4096\nfrontend www\n    bind *:80\n    default_backend app\nbackend app\n    balance roundrobin\n"
           "    server web01 10.30.4.11:8080 check\n    server web02 10.30.4.12:8080 check\n    server web03 10.30.4.13:8080 check backup\n")


def _r4_setup(state: dict) -> None:
    files, svc = w.with_running("/etc/haproxy/haproxy.cfg", "# stock haproxy.cfg\nglobal\n    maxconn 1024\n")
    nodes = web_nodes_lb()
    nodes["lb01"] = w.node("lb01", "10.30.3.5", packages={"haproxy": "2.8.5"}, files=files, services={"haproxy": svc})
    specs = [("lb01", ["loadbalancers"], {}), ("web01", ["webservers"], {}), ("web02", ["webservers"], {}), ("web03", ["webservers"], {})]
    world(state, files={"lb.yml": R4_PLAY, "templates/haproxy.cfg.j2": R4_J2, "group_vars/loadbalancers.yml": R4_GV}, nodes=nodes, specs=specs,
          groups={"loadbalancers": {}, "webservers": {}}, jt={"name": "Render HAProxy config", "playbook": "lb.yml", "become": False},
          goal={"title": "HAProxy template does not render",
                "objective": "lb01 must get an haproxy.cfg listing web01, web02 and web03 (web03 as backup) and reload haproxy."})


def web_nodes_lb() -> dict:
    return {n: w.node(n, f"10.30.4.{11 + i}") for i, n in enumerate(("web01", "web02", "web03"))}


def _r4_renders(s: dict) -> tuple[bool, str]:
    text = text_of(s, "templates/haproxy.cfg.j2")
    if not text:
        return False, "templates/haproxy.cfg.j2 is missing from the synced checkout"
    inv = awx_ops.build_inventory(s, awx_ops.inventory_by(s, 1))
    run = awx_runner.Run(playbook="x", files=files_of(s), inv=inv, nodes={}, machine={}, vault_secrets=[])
    try:
        awx_runner.guard_template(text)
        body = awx_runner.ENV.from_string(text).render(**run.eff_vars("lb01", {}, {}))
    except Exception as exc:  # noqa: BLE001 - any render failure is the learner's template
        return False, f"the template does not render for lb01: {getattr(exc, 'message', exc)}"
    if body != R4_WANT:
        return False, "the template renders, but the output is not the expected HAProxy configuration (check the server lines and the backup flag)"
    return True, ""


def _r4_deployed(s: dict) -> tuple[bool, str]:
    if not _r4_renders(s)[0]:
        return False, "make the template render the expected configuration first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    if w.conf(s, "lb01", "/etc/haproxy/haproxy.cfg") != R4_WANT:
        return False, "lb01 does not have the rendered haproxy.cfg yet"
    return True, ""


def _r4_reloaded(s: dict) -> tuple[bool, str]:
    if not _r4_deployed(s)[0]:
        return False, "deploy the configuration first"
    if not w.svc_current(s, "lb01", "haproxy", "/etc/haproxy/haproxy.cfg"):
        return False, "haproxy on lb01 is not running the new configuration"
    return True, ""


LABS.register(
    "ans-template-jinja-loop-render",
    title="HAProxy Template Fails: Typos in a Jinja Loop",
    ticket="'Render HAProxy config' fails while rendering haproxy.cfg.j2. The backend list lives in group_vars/loadbalancers.yml (app_servers). Fix the template so lb01 gets one "
           "server line per web host, with web03 marked backup, and haproxy reloads.",
    setup=_r4_setup,
    tasks=[
        ("template", "Make haproxy.cfg.j2 render the expected configuration for lb01",
         "Each failure names what Jinja could not find: a variable, then a key, then an optional flag. Check the exact names in group_vars.", _r4_renders),
        ("deployed", "Run the template so lb01 has the rendered haproxy.cfg",
         "Commit the template, sync, launch.", _r4_deployed),
        ("reloaded", "Confirm haproxy on lb01 reloaded onto the new configuration",
         "The handler reloads the service when the file changes.", _r4_reloaded),
    ],
    constraints=[lambda s: _no_ignore(s, "lb.yml"), lambda s: w.untouched(s, ["web01", "web02", "web03"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── ans-galaxy-role-requirements ─────────────────────────────

R5_SITE = """---
- name: Time sync through the chrony role
  hosts: webservers
  become: true
  roles:
    - fixitlab.chrony
"""
R5_REQ = "---\n- name: fixitlab.chronyd\n  version: 1.2.0\n"


def _r5_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs = [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]
    nodes = {n: w.node(n, f"10.30.4.{11 + i}") for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    world(state, files={"site.yml": R5_SITE, "roles/requirements.yml": R5_REQ, "group_vars/webservers.yml": "chrony_pool: ntp.fixitlab.local\n"},
          nodes=nodes, specs=specs, groups={"webservers": {}, "dbservers": {}}, jt={"name": "Time sync", "playbook": "site.yml", "become": False},
          goal={"title": "Time sync cannot run: the role is missing",
                "objective": "The project fails to sync because of its Galaxy requirements. Get fixitlab.chrony (with makestep support) installed and roll it out."})


def _r5_installed(s: dict) -> tuple[bool, str]:
    p = _project_of_s(s)
    if p.get("status") != "successful":
        return False, f"the project is not synced: {(p.get('last_error') or 'not synced').splitlines()[0]}"
    if "fixitlab.chrony,1.2.0" not in (p.get("roles_installed") or []):
        return False, f"the project installed {p.get('roles_installed') or 'no roles'}; this lab needs fixitlab.chrony 1.2.0 (it adds makestep)"
    return True, ""


def _project_of_s(s: dict) -> dict:
    return awx_ops.project_by(s, 1) or {}


def _r5_deployed(s: dict) -> tuple[bool, str]:
    if not _r5_installed(s)[0]:
        return False, "install the role first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n in ("web01", "web02"):
        c = w.conf(s, n, "/etc/chrony.conf")
        if "pool ntp.fixitlab.local iburst" not in c or "makestep 1.0 3" not in c:
            return False, f"{n}'s chrony.conf lacks the pool from group_vars or makestep (is the right role version installed?)"
    return True, ""


def _r5_serving(s: dict) -> tuple[bool, str]:
    if not _r5_deployed(s)[0]:
        return False, "deploy the role first"
    for n in ("web01", "web02"):
        if not w.svc_current(s, n, "chronyd", "/etc/chrony.conf"):
            return False, f"chronyd on {n} is not running the new configuration"
    return True, ""


LABS.register(
    "ans-galaxy-role-requirements",
    title="Project Sync Fails on roles/requirements.yml",
    ticket="'Time sync' uses the fixitlab.chrony role from Galaxy, but the project will not sync: its roles/requirements.yml cannot be satisfied. Get version 1.2.0 of the role "
           "installed, run the template, and make sure chronyd on web01 and web02 runs the rendered configuration.",
    setup=_r5_setup,
    tasks=[
        ("requirements", "Repair roles/requirements.yml so the project syncs and installs fixitlab.chrony 1.2.0",
         "The project update log names each role Galaxy could not find. Read it, correct the name (and check the version exists).", _r5_installed),
        ("deployed", "Run Time sync: chrony.conf on both hosts has the pool from group_vars and makestep",
         "Commit requirements.yml, sync, launch.", _r5_deployed),
        ("serving", "Confirm chronyd on both hosts runs the new configuration",
         "The role's handler restarts chronyd when the file changes.", _r5_serving),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["Galaxy is a fixture with a few roles and collections; real Galaxy servers and git-based requirements are not reachable."],
)


# ───────────────────────────── ans-galaxy-collection-missing ─────────────────────────────

R6_SITE = """---
- name: Locale and kernel settings
  hosts: webservers
  become: true
  tasks:
    - name: Set the timezone
      community.general.timezone:
        name: Europe/Berlin

    - name: Reduce swappiness
      ansible.posix.sysctl:
        name: vm.swappiness
        value: "10"
        sysctl_file: /etc/sysctl.d/99-swap.conf
"""


def _r6_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs = [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]
    nodes = {n: w.node(n, f"10.30.4.{11 + i}") for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    world(state, files={"site.yml": R6_SITE}, nodes=nodes, specs=specs, groups={"webservers": {}, "dbservers": {}},
          jt={"name": "Locale and kernel", "playbook": "site.yml", "become": False},
          goal={"title": "Locale and kernel fails: module not found",
                "objective": "'Locale and kernel' stops with couldn't resolve module community.general.timezone. Make the collection available the way a project does, and apply it."})


def _r6_collection(s: dict) -> tuple[bool, str]:
    p = _project_of_s(s)
    if p.get("status") != "successful":
        return False, f"the project is not synced: {(p.get('last_error') or 'not synced').splitlines()[0]}"
    if "community.general" not in (p.get("collections") or []):
        return False, "the project did not install community.general: a project installs collections from collections/requirements.yml at sync"
    return True, ""


def _r6_applied(s: dict) -> tuple[bool, str]:
    if not _r6_collection(s)[0]:
        return False, "install the collection first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n in ("web01", "web02"):
        if (w.nd(s, n).get("facts") or {}).get("timezone") != "Europe/Berlin":
            return False, f"{n} is not on Europe/Berlin yet"
        if (w.nd(s, n).get("sysctl") or {}).get("vm.swappiness") != "10":
            return False, f"vm.swappiness is not 10 on {n}"
    return True, ""


def _r6_stable(s: dict) -> tuple[bool, str]:
    if not _r6_applied(s)[0]:
        return False, "apply the playbook first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    text = text_of(s, "site.yml")
    if "community.general.timezone" not in text and "timezone" not in text:
        return False, "the timezone task was removed instead of fixed"
    return True, ""


LABS.register(
    "ans-galaxy-collection-missing",
    title="Playbook Needs a Collection the Execution Environment Lacks",
    ticket="'Locale and kernel' fails before running anything: couldn't resolve module/action 'community.general.timezone'. The execution environment ships ansible.posix but not "
           "community.general. Add the collection to the project the supported way, sync, and apply the playbook to web01 and web02.",
    setup=_r6_setup,
    tasks=[
        ("collection", "Have the project install community.general at sync time",
         "A project's collections/requirements.yml (or requirements.yml) lists what AWX installs for the job. Sync afterwards and read the update log.", _r6_collection),
        ("applied", "Run the template: both hosts on Europe/Berlin with vm.swappiness 10",
         "Launch Locale and kernel after the project syncs.", _r6_applied),
        ("kept", "Keep the playbook using the real module (do not replace it with a workaround)",
         "The latest successful run must still use community.general.timezone.", _r6_stable),
    ],
    constraints=[lambda s: _no_ignore(s, "site.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["community.general offers only its timezone module in this lab; Galaxy is a fixture."],
)


# ───────────────────────────── ans-vault-two-vault-ids ─────────────────────────────

SMTP_SECRET = "fx-" + "smtp-" + "value-61"
R7_PLAY = """---
- name: Render the application secrets
  hosts: webservers
  become: true
  vars_files:
    - secrets/prod.yml
    - secrets/legacy.yml
  tasks:
    - name: Install webapp
      ansible.builtin.package:
        name: webapp
        state: present

    - name: Write the application environment file
      ansible.builtin.template:
        src: app.env.j2
        dest: /etc/webapp/app.env
        mode: "0640"
"""
R7_J2 = "DB_PASSWORD={{ db_password }}\nSMTP_PASSWORD={{ smtp_password }}\n"


def _vault_yaml(var: str, secret: str, password: str, vid: str) -> str:
    blob = awx_vault.encrypt(secret, password, vid)
    body = "\n".join("  " + line for line in blob.splitlines())
    return f"{var}: !vault |\n{body}\n"


def _r7_setup(state: dict) -> None:
    from .awx_labs_play import DB_SECRET
    names = ("web01", "web02")
    specs = [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]
    nodes = {n: w.node(n, f"10.30.4.{11 + i}") for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    creds = [w.credential(3, "vault-staging", "Vault", vault_id="staging", secrets={"vault_password": "fx-" + "vault-" + "staging-2"}),
             w.credential(4, "vault-prod", "Vault", vault_id="prod", secrets={"vault_password": w.VAULT_PROD}),
             w.credential(5, "vault-legacy", "Vault", vault_id="legacy", secrets={"vault_password": w.VAULT_LEGACY})]
    files = {"site.yml": R7_PLAY, "templates/app.env.j2": R7_J2,
             "secrets/prod.yml": _vault_yaml("db_password", DB_SECRET, w.VAULT_PROD, "prod"),
             "secrets/legacy.yml": _vault_yaml("smtp_password", SMTP_SECRET, w.VAULT_LEGACY, "legacy")}
    world(state, files=files, nodes=nodes, specs=specs, groups={"webservers": {}, "dbservers": {}}, creds=creds,
          jt={"name": "Render app environment", "playbook": "site.yml", "become": False, "vault_credential_ids": [4]},
          goal={"title": "Render app environment: one vault password is not enough",
                "objective": "The job fails decrypting a value. The repository holds secrets sealed with two different vault ids; give the template everything it needs."})


def _r7_cred(s: dict) -> tuple[bool, str]:
    creds = [awx_ops.credential_by(s, c) for c in jt1(s).get("vault_credential_ids") or []]
    secrets = awx_runner.vault_secrets_from([c for c in creds if c])
    for path, var in (("secrets/prod.yml", "db_password"), ("secrets/legacy.yml", "smtp_password")):
        try:
            data = awx_runner.parse_yaml(files_of(s).get(path, ""), path) or {}
        except awx_runner.PlayError:
            return False, f"{path} is not valid YAML"
        blob = data.get(var)
        if not isinstance(blob, awx_vault.VaultStr):
            return False, f"{path} no longer holds {var} as a vault-encrypted value"
        try:
            awx_vault.decrypt(str(blob), secrets)
        except awx_vault.VaultError:
            return False, f"the template's vault credentials cannot decrypt {var} in {path} (it is sealed with the id '{awx_vault.header_id(str(blob))}')"
    return True, ""


def _r7_rendered(s: dict) -> tuple[bool, str]:
    from .awx_labs_play import DB_SECRET
    if not _r7_cred(s)[0]:
        return False, "attach every vault credential the repository needs first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n in ("web01", "web02"):
        c = w.conf(s, n, "/etc/webapp/app.env")
        if f"DB_PASSWORD={DB_SECRET}" not in c or f"SMTP_PASSWORD={SMTP_SECRET}" not in c:
            return False, f"{n}'s /etc/webapp/app.env lacks both real passwords"
    return True, ""


def _r7_safe(s: dict) -> tuple[bool, str]:
    from .awx_labs_play import DB_SECRET
    if not _r7_rendered(s)[0]:
        return False, "render the file first"
    for text in files_of(s).values():
        if DB_SECRET in text or SMTP_SECRET in text:
            return False, "a plaintext secret was committed to the project"
    j, _ = latest_apply(s)
    if DB_SECRET in w.job_text(j) or SMTP_SECRET in w.job_text(j):
        return False, "the job output prints a decrypted secret"
    repo = awx_ops.find_repo(s, w.INFRA_URL)
    for b in repo["branches"].values():
        if any(DB_SECRET in t or SMTP_SECRET in t for t in b["files"].values()):
            return False, "a plaintext secret exists in the repository history"
    return True, ""


LABS.register(
    "ans-vault-two-vault-ids",
    title="Two Vault IDs, One Credential: Decryption Fails Halfway",
    ticket="'Render app environment' fails while decrypting. The repository seals db_password with the vault id prod and smtp_password with the older id legacy. Give the "
           "template what it needs (without committing plaintext) so both land in /etc/webapp/app.env on web01 and web02.",
    setup=_r7_setup,
    tasks=[
        ("creds", "Make the template's vault credentials able to decrypt every vaulted variable in the repository",
         "Each vaulted blob names its vault id after AES256. A template can carry several vault credentials: one per id.", _r7_cred),
        ("rendered", "Run the template so both hosts receive both real passwords",
         "Launch after attaching the credentials.", _r7_rendered),
        ("safe", "Confirm no plaintext secret is in the repository or in the job output",
         "The secrets stay vaulted; the template module writes them without printing.", _r7_safe),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["The vault cipher is a training stand-in with the real ansible-vault envelope; it protects nothing."],
)


# ───────────────────────────── ans-become-user-scope ─────────────────────────────

R8_PLAY = """---
- name: Deploy webapp and warm it up
  hosts: webservers
  become: true
  become_user: appsvc
  tasks:
    - name: Install webapp
      ansible.builtin.package:
        name: webapp
        state: present

    - name: Render app.conf
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"

    - name: Warm the application cache as the service account
      ansible.builtin.command: touch /home/appsvc/warm.done
      args:
        creates: /home/appsvc/warm.done
"""


def _r8_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs = [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]
    nodes = {n: w.node(n, f"10.30.4.{11 + i}", users={"appsvc": {"shell": "/bin/bash", "groups": []}}) for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    world(state, files={"deploy.yml": R8_PLAY, "templates/app.conf.j2": "version=2.4.1\nlisten=8080\n"}, nodes=nodes, specs=specs,
          groups={"webservers": {}, "dbservers": {}}, jt={"name": "Deploy and warm webapp", "playbook": "deploy.yml", "become": False},
          goal={"title": "Deploy fails: everything runs as the service account",
                "objective": "System tasks need root, but the warm-up file must belong to the appsvc account. Scope privilege escalation correctly."})


def _r8_root(s: dict) -> tuple[bool, str]:
    j, why = latest_apply(s)
    if j is None:
        return False, why
    for n in ("web01", "web02"):
        f = (w.nd(s, n).get("files") or {}).get("/etc/webapp/app.conf")
        if not f or (w.nd(s, n).get("packages") or {}).get("webapp") is None:
            return False, f"{n} has no webapp package or no /etc/webapp/app.conf: system tasks need root, but the play became the service account"
        if f.get("owner") != "root":
            return False, f"{n}'s app.conf is owned by {f.get('owner')}, expected root"
    return True, ""


def _r8_owner(s: dict) -> tuple[bool, str]:
    if not _r8_root(s)[0]:
        return False, "make the system tasks run as root first"
    for n in ("web01", "web02"):
        f = (w.nd(s, n).get("files") or {}).get("/home/appsvc/warm.done")
        if f is None:
            return False, f"{n} has no /home/appsvc/warm.done"
        if f.get("owner") != "appsvc":
            return False, f"{n}'s warm.done is owned by {f.get('owner')}; the warm-up must run as appsvc, and only that task"
    return True, ""


def _r8_idem(s: dict) -> tuple[bool, str]:
    if not _r8_owner(s)[0]:
        return False, "get the ownership right first"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    if j.get("changed_count") != 0:
        return False, "run the template once more: a converged deployment reports changed=0"
    return True, ""


LABS.register(
    "ans-become-user-scope",
    title="Deploy Fails: become_user Applied to the Whole Play",
    ticket="'Deploy and warm webapp' installs a package, writes /etc/webapp/app.conf and warms a cache file that must belong to appsvc. The play became appsvc for everything, so "
           "installing the package fails. Scope the escalation: root for system work, appsvc for the warm-up only.",
    setup=_r8_setup,
    tasks=[
        ("system", "Make the package and config tasks run as root on both web hosts",
         "become_user at play level applies to every task; a task can set its own become_user.", _r8_root),
        ("owner", "Make /home/appsvc/warm.done on both hosts belong to appsvc",
         "Only the warm-up task should switch user. The command module does not change ownership by itself.", _r8_owner),
        ("idempotent", "Run once more: the converged deployment reports changed=0",
         "creates: keeps the warm-up from running twice.", _r8_idem),
    ],
    constraints=[lambda s: _no_ignore(s, "deploy.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["Users are modelled by name and shell; file ownership is tracked per file."],
)

__all__ = ["_head"]
