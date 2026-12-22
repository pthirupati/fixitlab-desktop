"""Playbook and run-semantics AWX labs: failure diagnosis, YAML and handlers, idempotency, vault, check mode, tags/limit, survey.

The learner edits the playbook the way a real team does: commit the file to the project's repository, sync the project, run the
template. Grading parses the learner's YAML and reads node state and job history; it never searches the text for a keyword.
"""

from __future__ import annotations

from . import awx_ops, awx_runner, awx_vault, awx_world as w
from .awx_labs import LABS
from .awx_labs_ctl import LIM_COMMON, _infra_repo, _project_of

WEB3 = ("web01", "web02", "web03")


def _setup_world(state: dict, *, files: dict, nodes: dict, host_specs: list[tuple], groups: dict, jt_args: dict, goal: dict,
                 creds: list | None = None, extra_jts: list | None = None) -> None:
    inv = w.inventory(1, "Production", groups)
    hosts = [w.host(f"h{i + 1}", n, "Production", g, v) for i, (n, g, v) in enumerate(host_specs)]
    base_creds = [w.credential(1, "ops-ssh", "Machine", username="ansible", fingerprint=w.KEY_OPS),
                  w.credential(2, "gitlab-deploy-token", "Source Control", username="deploy-bot", fingerprint=w.TOKEN_DEPLOY)]
    base_creds += creds or []
    jt = w.template(1, jt_args.pop("name"), 1, jt_args.pop("playbook"), "Production", 1, credential_id=1, **jt_args)
    w.reset(state, nodes=nodes, inventories=[inv], hosts=hosts, credentials=base_creds, projects=[w.project(1, "infra-playbooks", w.INFRA_URL, "", 2)],
            templates=[jt] + (extra_jts or []), remote={w.INFRA_URL: _infra_repo(files)}, sync=[1], goal=goal)


def _std_hosts(names=WEB3, db: bool = True) -> tuple[list, dict]:
    specs = [(n, ["webservers"], {}) for n in names]
    if db:
        specs.append(("db01", ["dbservers"], {}))
    return specs, {"webservers": {}, "dbservers": {}}


def _plain_nodes(names=WEB3, **kw) -> dict:
    out = {n: w.node(n, f"10.30.4.{11 + i}", **kw) for i, n in enumerate(names)}
    out["db01"] = w.node("db01", "10.30.5.21")
    return out


def _latest_done(s: dict, tid: int = 1) -> dict | None:
    done = w.done_jobs(s, tid)
    return max(done, key=lambda j: j["id"]) if done else None


def _head(s: dict) -> str | None:
    probe = awx_ops.scm_probe(s, _project_of(s))
    return probe.get("rev") if probe.get("ok") else None


def _no_ignore(s: dict, playbook: str) -> tuple[bool, str]:
    text = (_project_of(s).get("files") or {}).get(playbook, "")
    for key in ("ignore_errors", "failed_when", "ignore_unreachable"):
        if w.has_key_anywhere(text, key):
            return False, f"the playbook now uses {key}, which hides failures instead of fixing them"
    if any(t.get("failed_when") in (False, "false", "no", "False") for t in w.yaml_tasks(text) if "failed_when" in t):
        return False, "the playbook uses failed_when: false, which hides failures instead of fixing them"
    return True, ""


# ───────────────────────────── 4. ans-play-undefined-var-args ─────────────────────────────

WEBAPP_YML = """---
- name: Configure the web tier
  hosts: webservers
  become: true
  tasks:
    - name: Install nginx
      ansible.builtin.package:
        name: nginx
        state: present

    - name: Render the nginx config
      ansible.builtin.copy:
        content: |
          worker_processes auto;
          server { listen {{ app_listn_port }}; }
        dest: /etc/nginx/nginx.conf
        mode: "0644"

    - name: Raise the open-file limits (RedHat family only)
      ansible.builtin.copy:
        content: |
          nginx soft nofile 65536
          nginx hard nofile 65536
        dest: /etc/security/limits.d/nginx.conf
        mode: "0644"
      when: ansible_os_family == "redhat"

    - name: Start nginx
      ansible.builtin.service:
        name: nginx
        state: start
        enabled: true
"""


def _diag_setup(state: dict) -> None:
    specs, groups = _std_hosts()
    _setup_world(state, files={"webapp.yml": WEBAPP_YML, "group_vars/webservers.yml": "app_listen_port: 8081\n"}, nodes=_plain_nodes(),
                 host_specs=specs, groups=groups, jt_args={"name": "Configure web tier", "playbook": "webapp.yml", "become": False},
                 goal={"title": "Configure web tier fails",
                       "objective": "Configure web tier fails on every host. Read the job output, fix webapp.yml in the repository, sync the project and re-run."})


def _diag_conf(s: dict) -> tuple[bool, str]:
    for n in WEB3:
        if "listen 8081;" not in w.conf(s, n, "/etc/nginx/nginx.conf"):
            return False, f"{n} has no nginx config listening on 8081 (the play must get past the undefined variable)"
    return True, ""


def _diag_started(s: dict) -> tuple[bool, str]:
    if not _diag_conf(s)[0]:
        return False, "render the config first"
    for n in WEB3:
        if not w.svc_current(s, n, "nginx", "/etc/nginx/nginx.conf"):
            return False, f"nginx on {n} is not running the rendered config (the service task must succeed)"
    return True, ""


def _diag_limits(s: dict) -> tuple[bool, str]:
    for n in WEB3:
        if "nofile 65536" not in w.conf(s, n, "/etc/security/limits.d/nginx.conf"):
            return False, f"{n} has no limits file — a task was skipped without any error; check its conditional"
    return True, ""


def _diag_done(s: dict) -> tuple[bool, str]:
    if not (_diag_started(s)[0] and _diag_limits(s)[0]):
        return False, "finish the config, service and limits tasks first"
    ok = _no_ignore(s, "webapp.yml")
    if not ok[0]:
        return ok
    j = _latest_done(s)
    if not j or j.get("finish_status") != "successful" or j.get("project_revision") != _head(s):
        return False, "the latest run must be a successful run of the current repository revision (commit, sync, then launch)"
    if any(r["failed"] or r["unreachable"] for r in (j.get("recap") or {}).values()) or set(j.get("hosts") or []) != set(WEB3):
        return False, "the latest recap must show all three web hosts with failed=0 and unreachable=0"
    return True, ""


LABS.register(
    "ans-play-undefined-var-args",
    title="Configure web tier Fails: Undefined Variable, Bad Module Argument, Silent Skip",
    ticket="The 'Configure web tier' template fails on web01 to web03. Diagnose each failure from the job output, fix webapp.yml in the infra-playbooks "
           "repository (commit, then sync the project), and re-run until the whole play is green AND every task did its work. Do not hide failures.",
    setup=_diag_setup,
    tasks=[
        ("config", "Get past the undefined variable so the nginx config is written on every web host",
         "The fatal message names the variable. Compare its spelling with the variable defined in group_vars/webservers.yml.", _diag_conf),
        ("service", "Fix the service task so nginx starts and runs the rendered config",
         "Read the error: it lists the values the state argument accepts.", _diag_started),
        ("limits", "Make the open-file limits task actually run on these hosts",
         "A task shown as skipping is not an error. Which fact does its when: compare with, and in which case does Ansible report it?", _diag_limits),
        ("green", "Finish with a successful run of the committed, synced playbook across all three hosts",
         "Commit the corrected webapp.yml, sync infra-playbooks, then launch; the job runs the last synced checkout.", _diag_done),
    ],
    constraints=[lambda s: _no_ignore(s, "webapp.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── 5. ans-yaml-indent-handler ─────────────────────────────

NGINX_TUNING_YML = """---
- name: Tune nginx
  hosts: webservers
  become: true
  tasks:
    - name: Deploy nginx.conf
      ansible.builtin.template:
        src: nginx.conf.j2
        dest: /etc/nginx/nginx.conf
        mode: "0644"
      notify: restart nginx

    - name: Make sure nginx is running
      ansible.builtin.service:
        name: nginx
          state: started

  handlers:
    - name: Restart nginx
      ansible.builtin.service:
        name: nginx
        state: restarted
"""
NGINX_J2 = "worker_processes auto;\nevents { worker_connections {{ nginx_worker_connections }}; }\nserver { listen 80; }\n"
NGINX_STOCK = "# stock nginx.conf\nserver { listen 80; }\n"


def _nginx_node(name: str, ip: str) -> dict:
    files, svc = w.with_running("/etc/nginx/nginx.conf", NGINX_STOCK)
    return w.node(name, ip, packages={"nginx": "1.24.0"}, files=files, services={"nginx": svc})


def _yaml_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs, groups = _std_hosts(names)
    nodes = {n: _nginx_node(n, f"10.30.4.{11 + i}") for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    _setup_world(state, files={"nginx_tuning.yml": NGINX_TUNING_YML, "templates/nginx.conf.j2": NGINX_J2,
                               "group_vars/webservers.yml": "nginx_worker_connections: 4096\n"},
                 nodes=nodes, host_specs=specs, groups=groups, jt_args={"name": "Tune nginx", "playbook": "nginx_tuning.yml", "become": False},
                 goal={"title": "Tune nginx will not run",
                       "objective": "The Tune nginx template cannot start, and once it does the new nginx settings are not live. Fix the playbook in the repository and get both web hosts serving the new config."})


def _yaml_listed(s: dict) -> tuple[bool, str]:
    p = _project_of(s)
    text = (p.get("files") or {}).get("nginx_tuning.yml", "")
    if not w.yaml_parses(text):
        try:
            awx_runner.parse_yaml(text, "nginx_tuning.yml")
        except awx_runner.PlayError as exc:
            return False, "nginx_tuning.yml in the synced checkout is not valid YAML: " + exc.msg.splitlines()[1].strip()
    if "nginx_tuning.yml" not in (p.get("playbooks") or []):
        return False, "the project does not list nginx_tuning.yml: commit the fixed file and sync the project"
    return True, ""


def _yaml_notify(s: dict) -> tuple[bool, str]:
    if not _yaml_listed(s)[0]:
        return False, "fix the YAML first"
    text = (_project_of(s).get("files") or {}).get("nginx_tuning.yml", "")
    plays = w.yaml_plays(text)
    handlers = {str(h.get("name")) for p in plays for h in (p.get("handlers") or []) if isinstance(h, dict)}
    listens = {str(x) for p in plays for h in (p.get("handlers") or []) if isinstance(h, dict)
               for x in (h.get("listen") if isinstance(h.get("listen"), list) else [h.get("listen")] if h.get("listen") else [])}
    notified = [str(n) for t in w.yaml_tasks(text) for n in (t.get("notify") if isinstance(t.get("notify"), list) else [t.get("notify")] if t.get("notify") else [])]
    if not notified:
        return False, "no task notifies a handler any more"
    missing = [n for n in notified if n not in handlers | listens]
    if missing:
        return False, f"notify '{missing[0]}' matches no handler name (handler names are case sensitive)"
    return True, ""


def _yaml_applied(s: dict) -> tuple[bool, str]:
    if not _yaml_notify(s)[0]:
        return False, "make the notify name match a handler first"
    for n in ("web01", "web02"):
        if "worker_connections 4096;" not in w.conf(s, n, "/etc/nginx/nginx.conf"):
            return False, f"{n} does not have the tuned nginx.conf yet — run the template"
    return True, ""


def _yaml_serving(s: dict) -> tuple[bool, str]:
    if not _yaml_applied(s)[0]:
        return False, "apply the config first"
    for n in ("web01", "web02"):
        if not w.svc_current(s, n, "nginx", "/etc/nginx/nginx.conf"):
            return False, (f"nginx on {n} is still serving its old configuration: a handler runs only when its task reports changed, "
                           "and the file on disk is already up to date")
    return True, ""


LABS.register(
    "ans-yaml-indent-handler",
    title="Tune nginx: YAML Indentation, Handler Name and a Restart That Never Comes",
    ticket="'Tune nginx' will not start (the playbook is missing from the project's list). Fix it in the repository, sync, and get web01 and web02 "
           "serving the new nginx.conf with worker_connections 4096. Be careful: a handler only fires when the task that notifies it changes something.",
    setup=_yaml_setup,
    tasks=[
        ("yaml", "Repair the YAML so the project lists nginx_tuning.yml again",
         "AWX only lists playbooks that parse. Read the project's last sync, then fix the indentation of the service task's arguments and sync.", _yaml_listed),
        ("notify", "Make every notify name a handler that exists",
         "Handler names are matched exactly, including case. A notify with no matching handler aborts the play after the task has already changed the file.", _yaml_notify),
        ("config", "Run the template so web01 and web02 have the tuned nginx.conf",
         "Launch Tune nginx after syncing the corrected repository.", _yaml_applied),
        ("serving", "Make nginx on both hosts actually serve the new configuration",
         "If the config file is already updated, the notifying task reports ok and the handler never runs. Give nginx a restart that does not depend on that task changing.",
         _yaml_serving),
    ],
    constraints=[lambda s: _no_ignore(s, "nginx_tuning.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── 6. ans-idempotent-second-run ─────────────────────────────

BASELINE_YML = """---
- name: Baseline for the web tier
  hosts: webservers
  become: true
  tasks:
    - name: Create the metrics account
      ansible.builtin.command: useradd -r svc-metrics

    - name: Add the login banner
      ansible.builtin.shell: echo "Authorized use only" >> /etc/issue.net

    - name: Initialise the metrics store
      ansible.builtin.command: touch /var/lib/metrics.init

    - name: Make sure chronyd is running
      ansible.builtin.service:
        name: chronyd
        state: started
        enabled: true
"""
BANNER = "Authorized use only"


def _idem_node(name: str, ip: str, *, banner_lines: int, user: bool) -> dict:
    files, svc = w.with_running("/etc/chrony.conf", "# stock chrony.conf\npool 2.rocky.pool.ntp.org iburst\n")
    if banner_lines:
        files["/etc/issue.net"] = {"content": (BANNER + "\n") * banner_lines, "mode": "0644", "owner": "root"}
    users = {"svc-metrics": {"shell": "/bin/bash", "groups": []}} if user else {}
    return w.node(name, ip, packages={"chrony": "4.5"}, files=files, services={"chronyd": svc}, users=users)


def _idem_setup(state: dict) -> None:
    names = ("web01", "web02")
    specs, groups = _std_hosts(names)
    nodes = {"web01": _idem_node("web01", "10.30.4.11", banner_lines=2, user=True),
             "web02": _idem_node("web02", "10.30.4.12", banner_lines=0, user=False), "db01": w.node("db01", "10.30.5.21")}
    _setup_world(state, files={"baseline.yml": BASELINE_YML}, nodes=nodes, host_specs=specs, groups=groups,
                 jt_args={"name": "Web baseline", "playbook": "baseline.yml", "become": False},
                 goal={"title": "Web baseline is not idempotent",
                       "objective": "Running Web baseline twice must change nothing the second time, and each host must carry the banner exactly once."})


def _idem_static(s: dict) -> tuple[bool, str]:
    text = (_project_of(s).get("files") or {}).get("baseline.yml", "")
    if not w.yaml_parses(text):
        return False, "baseline.yml in the synced checkout is not valid YAML"
    bad = []
    for t in w.yaml_tasks(text):
        mods = [k for k in t if str(k).split(".")[-1] in ("command", "shell")]
        inner = [d for d in (t[mods[0]] if mods else None, t.get("args")) if isinstance(d, dict)]
        if mods and not any(k in t for k in ("creates", "removes", "changed_when")) and not any(
                k in d for d in inner for k in ("creates", "removes")):
            bad.append(str(t.get("name") or mods[0]))
    if bad:
        return False, f"'{bad[0]}' runs a command or shell on every run and always reports changed (use a module, or creates/removes/changed_when)"
    return True, ""


def _idem_state(s: dict) -> tuple[bool, str]:
    for n in ("web01", "web02"):
        text = w.conf(s, n, "/etc/issue.net")
        if text.splitlines().count(BANNER) != 1:
            return False, f"{n}'s /etc/issue.net holds the banner {text.splitlines().count(BANNER)} times, expected exactly once"
        if "svc-metrics" not in (w.nd(s, n).get("users") or {}):
            return False, f"{n} has no svc-metrics account"
        if "/var/lib/metrics.init" not in (w.nd(s, n).get("files") or {}):
            return False, f"{n} has no metrics store marker"
    return True, ""


def _idem_final(s: dict) -> tuple[bool, str]:
    if not (_idem_static(s)[0] and _idem_state(s)[0]):
        return False, "fix the non-idempotent tasks and converge the hosts first"
    j = _latest_done(s)
    if not j or j.get("finish_status") != "successful" or j.get("check_mode"):
        return False, "run the template again: the latest run must be a successful apply run"
    if j.get("project_revision") != _head(s):
        return False, "the latest run used an older checkout — sync the project, then run"
    if j.get("changed_count") != 0 or set(j.get("hosts") or []) != {"web01", "web02"}:
        return False, f"the latest run changed {j.get('changed_count')} task(s); an idempotent playbook reports changed=0 on a second run"
    return True, ""


LABS.register(
    "ans-idempotent-second-run",
    title="Web baseline Changes Something on Every Run",
    ticket="'Web baseline' creates an account, a login banner and a metrics marker, but it fails on web01 and duplicates the banner each time it runs. "
           "Make it idempotent: after your fix, a run must converge both hosts, leave the banner exactly once, and the next run must report changed=0.",
    setup=_idem_setup,
    tasks=[
        ("no_shell", "Replace the always-changing command and shell tasks with idempotent ones",
         "Prefer a module that describes the end state (user, lineinfile or copy, file); a command needs creates/removes. Edit the repository and sync.", _idem_static),
        ("converged", "Converge both hosts: one banner line, the svc-metrics account and the metrics marker on web01 and web02",
         "web01 already has the banner twice from earlier runs; lineinfile with a regexp only rewrites the last match.", _idem_state),
        ("second_run", "Prove idempotency: the latest run of the committed playbook reports changed=0 on both hosts",
         "Run the template once to converge, then once more.", _idem_final),
    ],
    constraints=[lambda s: _no_ignore(s, "baseline.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)


# ───────────────────────────── 7. ans-vault-decrypt-fail ─────────────────────────────

DB_SECRET = "fx-" + "db-" + "value-48"
APP_ENV_J2 = "DB_HOST=db01.fixitlab.local\nDB_USER={{ db_user }}\nDB_PASSWORD={{ db_password }}\n"
APP_CONFIG_YML = """---
- name: Render the application secrets
  hosts: webservers
  become: true
  tasks:
    - name: Show the database password for the change record
      ansible.builtin.debug:
        var: db_password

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


def _vault_vars() -> str:
    blob = awx_vault.encrypt(DB_SECRET, w.VAULT_PROD, "prod")
    body = "\n".join("  " + line for line in blob.splitlines())
    return f"db_user: webapp\ndb_password: !vault |\n{body}\n"


def _vault_setup(state: dict) -> None:
    specs, groups = _std_hosts(("web01", "web02"))
    nodes = _plain_nodes(("web01", "web02"))
    creds = [w.credential(3, "legacy-vault", "Vault", vault_id="default", secrets={"vault_password": w.VAULT_LEGACY}),
             w.credential(4, "prod-vault", "Vault", vault_id="prod", secrets={"vault_password": w.VAULT_PROD})]
    _setup_world(state, files={"app_config.yml": APP_CONFIG_YML, "templates/app.env.j2": APP_ENV_J2, "group_vars/webservers.yml": _vault_vars()},
                 nodes=nodes, host_specs=specs, groups=groups, creds=creds,
                 jt_args={"name": "Render app secrets", "playbook": "app_config.yml", "become": True, "vault_credential_ids": [3]},
                 goal={"title": "Render app secrets cannot decrypt",
                       "objective": "The job fails with a vault error. Fix how the template decrypts the variable, and make sure the secret never appears in job output."})


def _vault_blob(s: dict):
    data = awx_runner.parse_yaml((_project_of(s).get("files") or {}).get("group_vars/webservers.yml", ""), "gv") or {}
    return data.get("db_password")


def _vault_cred(s: dict) -> tuple[bool, str]:
    blob = _vault_blob(s)
    if not isinstance(blob, awx_vault.VaultStr):
        return False, "the project's group_vars/webservers.yml no longer holds db_password as a vault-encrypted value"
    jt = w.jt_named(s, "Render app secrets")
    creds = [awx_ops.credential_by(s, c) for c in jt.get("vault_credential_ids") or []]
    secrets = awx_runner.vault_secrets_from([c for c in creds if c])
    if not secrets:
        return False, "the template has no vault credential"
    try:
        awx_vault.decrypt(str(blob), secrets)
    except awx_vault.VaultError as exc:
        return False, f"none of the template's vault credentials can decrypt db_password (the data is labelled '{awx_vault.header_id(str(blob))}'): {exc}"
    return True, ""


def _vault_rendered(s: dict) -> tuple[bool, str]:
    if not _vault_cred(s)[0]:
        return False, "attach a vault credential that decrypts the variable first"
    for n in ("web01", "web02"):
        if f"DB_PASSWORD={DB_SECRET}" not in w.conf(s, n, "/etc/webapp/app.env"):
            return False, f"{n} has no /etc/webapp/app.env with the real database password — run the template"
    return True, ""


def _vault_noleak(s: dict) -> tuple[bool, str]:
    if not _vault_rendered(s)[0]:
        return False, "render the file first"
    j = _latest_done(s)
    if not j or j.get("finish_status") != "successful":
        return False, "the latest run must be a successful run"
    if DB_SECRET in w.job_text(j):
        return False, "the latest job output prints the decrypted password: stop the debug task from showing it (no_log, or drop the task) and run again"
    if j.get("project_revision") != _head(s):
        return False, "sync the project and run again so the latest run uses your committed playbook"
    return True, ""


def _vault_still_vaulted(s: dict) -> tuple[bool, str]:
    p = _project_of(s)
    if not isinstance(_vault_blob(s), awx_vault.VaultStr):
        return False, "db_password was replaced with a plain value in the repository — secrets must stay vault-encrypted"
    repo = awx_ops.find_repo(s, w.INFRA_URL)
    for files in [p.get("files") or {}] + [b["files"] for b in repo["branches"].values()]:
        if any(DB_SECRET in text for text in files.values()):
            return False, "the plaintext secret was committed to the repository"
    return True, ""


LABS.register(
    "ans-vault-decrypt-fail",
    title="Render app secrets: Vault Decryption Fails and Then the Secret Leaks",
    ticket="'Render app secrets' fails with a vault error. The database password in group_vars/webservers.yml is vault-encrypted. Make the job decrypt it and write "
           "/etc/webapp/app.env on web01 and web02, without ever committing the plaintext and without printing it in the job output.",
    setup=_vault_setup,
    tasks=[
        ("cred", "Give the template a vault credential that can decrypt db_password",
         "The vault data carries a label after AES256; credentials have a Vault identifier too. Matching label and password is what ansible-vault needs.", _vault_cred),
        ("rendered", "Run the template so web01 and web02 receive the real password in /etc/webapp/app.env",
         "Launch after fixing the credential and read the recap.", _vault_rendered),
        ("no_leak", "Make the latest successful job output free of the decrypted password",
         "A debug task prints the variable. Change the task in the repository (commit, sync) so the value is hidden, then run again.", _vault_noleak),
    ],
    constraints=[_vault_still_vaulted, lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["The vault cipher is a training stand-in with the real ansible-vault envelope; it protects nothing."],
)


# ───────────────────────────── 8. ans-check-diff-then-apply ─────────────────────────────

SSHD_POLICY_YML = """---
- name: Apply the sshd policy
  hosts: webservers
  become: true
  tasks:
    - name: Disable root login
      ansible.builtin.lineinfile:
        path: /etc/ssh/sshd_config
        regexp: '^#?PermitRootLogin'
        line: PermitRootLogin no
      notify: Restart sshd

    - name: Limit authentication attempts
      ansible.builtin.lineinfile:
        path: /etc/ssh/sshd_config
        regexp: '^#?MaxAuthTries'
        line: MaxAuthTries 3
      notify: Restart sshd

  handlers:
    - name: Restart sshd
      ansible.builtin.service:
        name: sshd
        state: restarted
"""
SSHD_OK = "# hardened sshd_config\nPermitRootLogin no\nMaxAuthTries 3\n"


def _check_setup(state: dict) -> None:
    specs, groups = _std_hosts()
    nodes = {}
    for i, n in enumerate(WEB3):
        content = SSHD_OK if n == "web03" else SSHD_STOCK_LOCAL
        files, svc = w.with_running("/etc/ssh/sshd_config", content)
        nodes[n] = w.node(n, f"10.30.4.{11 + i}", files=files, services={"sshd": svc})
    nodes["db01"] = w.node("db01", "10.30.5.21")
    _setup_world(state, files={"sshd_policy.yml": SSHD_POLICY_YML}, nodes=nodes, host_specs=specs, groups=groups,
                 jt_args={"name": "SSH policy", "playbook": "sshd_policy.yml", "become": True},
                 goal={"title": "Roll out the sshd policy safely",
                       "objective": "Change control requires a check-mode run with diff, reviewed before the real run. Dry-run first, then apply, then confirm a second run changes nothing."})


SSHD_STOCK_LOCAL = "# stock sshd_config\nPermitRootLogin yes\n#MaxAuthTries 6\n"


def _check_jobs(s: dict, check: bool) -> list[dict]:
    return sorted(w.ok_jobs(s, 1, check=check), key=lambda j: j["id"])


def _qual_check(s: dict) -> dict | None:
    for j in _check_jobs(s, True):
        if j.get("diff_mode") and j.get("changed_count", 0) > 0 and set(j.get("hosts") or []) == set(WEB3) \
                and "PermitRootLogin" in w.job_text(j):
            return j
    return None


def _check_dry(s: dict) -> tuple[bool, str]:
    if _qual_check(s) is None:
        return False, ("no check-mode run with diff has reported pending changes yet: set the template's job type to Check and enable "
                       "Show changes, then launch (this is only possible before the change is applied)")
    return True, ""


def _check_apply(s: dict) -> tuple[bool, str]:
    cj = _qual_check(s)
    if cj is None:
        return False, "do the dry run with diff first"
    for j in _check_jobs(s, False):
        if j["id"] > cj["id"] and (j.get("recap") or {}).get("web01", {}).get("changed") and (j.get("recap") or {}).get("web02", {}).get("changed"):
            return True, ""
    return False, "after reviewing the diff, run the template for real (job type Run) so web01 and web02 change"


def _check_live(s: dict) -> tuple[bool, str]:
    if not _check_apply(s)[0]:
        return False, "apply the change first"
    for n in WEB3:
        text = w.conf(s, n, "/etc/ssh/sshd_config")
        if "PermitRootLogin no" not in text or "MaxAuthTries 3" not in text:
            return False, f"{n} does not carry the policy"
        if not w.svc_current(s, n, "sshd", "/etc/ssh/sshd_config"):
            return False, f"sshd on {n} was not restarted onto the new config"
    return True, ""


def _check_stable(s: dict) -> tuple[bool, str]:
    if not _check_live(s)[0]:
        return False, "make the policy live first"
    cj, j = _qual_check(s), _latest_done(s)
    if not j or j.get("check_mode") or j.get("finish_status") != "successful" or j["id"] <= cj["id"]:
        return False, "run the template once more in Run mode"
    if j.get("changed_count") != 0:
        return False, f"the latest run changed {j.get('changed_count')} task(s); the policy should already be stable"
    return True, ""


LABS.register(
    "ans-check-diff-then-apply",
    title="Roll Out the sshd Policy: Dry Run With Diff First",
    ticket="Change control requires a --check --diff run, reviewed, before the sshd policy is applied to the web tier (web03 was hardened by hand last week, so only "
           "web01 and web02 should show changes). Dry-run first, apply second, then confirm a third run is clean.",
    setup=_check_setup,
    tasks=[
        ("dry_run", "Run the template in check mode with diff and review what would change",
         "Edit the template: Job type Check, Show changes on. A check run changes nothing, so it can be repeated.", _check_dry),
        ("apply", "Apply the change for real after the dry run",
         "Set the job type back to Run and launch; web01 and web02 should report changed.", _check_apply),
        ("live", "Confirm sshd on every web host serves the new policy",
         "The handler restarts sshd only where the file changed; web03 was already compliant.", _check_live),
        ("stable", "Run once more and confirm changed=0",
         "An idempotent policy run reports no changes after convergence.", _check_stable),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["Check mode is modelled per module: file, lineinfile, copy, template, package and service predict their change; command and shell are skipped."],
)


# ───────────────────────────── 9. ans-tags-limit-canary ─────────────────────────────

RELEASE_YML = """---
- name: Release the web tier config
  hosts: webservers
  become: true
  tasks:
    - name: Deploy the webapp config
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      tags: [config]
      notify: Restart webapp

    - name: Apply the kernel update and reboot
      ansible.builtin.reboot:
      tags: [maintenance]

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""
OLD_APP_CONF = "version=2.4.1\nlisten=8080\n"


def _webapp_node(name: str, ip: str, content: str = OLD_APP_CONF) -> dict:
    files, svc = w.with_running("/etc/webapp/app.conf", content)
    return w.node(name, ip, packages={"webapp": "2.4.1"}, files=files, services={"webapp": svc})


def _tags_setup(state: dict) -> None:
    specs, _ = _std_hosts()
    groups = {"webservers": {}, "dbservers": {}, "canary": {}}
    specs = [("web01", ["webservers", "canary"], {}), ("web02", ["webservers"], {}), ("web03", ["webservers"], {}), ("db01", ["dbservers"], {})]
    nodes = {n: _webapp_node(n, f"10.30.4.{11 + i}") for i, n in enumerate(WEB3)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    _setup_world(state, files={"release.yml": RELEASE_YML, "templates/app.conf.j2": "version={{ app_version }}\nlisten=8080\n",
                               "group_vars/all.yml": 'app_version: "2.5.0"\n'},
                 nodes=nodes, host_specs=specs, groups=groups, jt_args={"name": "Release web config", "playbook": "release.yml", "become": False},
                 goal={"title": "Release 2.5.0 config to the web tier safely",
                       "objective": "Roll the config out to the canary (web01) first, then to the rest of the web tier. Do not reboot anything: the maintenance task is not part of this release."})


def _tag_first(s: dict) -> tuple[bool, str]:
    done = sorted((j for j in w.done_jobs(s, 1) if not j.get("check_mode")), key=lambda j: j["id"])
    if not done:
        return False, "no release has run yet: start with the canary only"
    j = done[0]
    if j.get("finish_status") != "successful" or set(j.get("hosts") or []) != {"web01"}:
        return False, f"the FIRST release run touched {sorted(j.get('hosts') or [])}; it should have been limited to the canary web01"
    if "config" not in (j.get("job_tags") or "").split(","):
        return False, "the first run was not restricted to the config tag"
    return True, ""


def _tag_canary(s: dict) -> tuple[bool, str]:
    if not _tag_first(s)[0]:
        return False, "run the canary first"
    if "version=2.5.0" not in w.conf(s, "web01", "/etc/webapp/app.conf") or not w.svc_current(s, "web01", "webapp", "/etc/webapp/app.conf"):
        return False, "the canary is not running the 2.5.0 config"
    return True, ""


def _tag_fleet(s: dict) -> tuple[bool, str]:
    if not _tag_canary(s)[0]:
        return False, "finish the canary first"
    for n in ("web02", "web03"):
        if "version=2.5.0" not in w.conf(s, n, "/etc/webapp/app.conf") or not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"{n} is not running the 2.5.0 config yet"
    return True, ""


def _tag_no_reboot(s: dict) -> tuple[bool, str]:
    for n, nd_ in (s.get("nodes") or {}).items():
        if nd_.get("reboots"):
            return False, f"{n} was rebooted: the maintenance task is not part of this release (restart the lab and use the config tag)"
    return w.untouched(s, ["db01"])


LABS.register(
    "ans-tags-limit-canary",
    title="Release the Web Config to a Canary First, Without a Reboot",
    ticket="Release 2.5.0 of the web config using the existing 'Release web config' template. Canary web01 first, verify, then web02 and web03. The playbook also contains a "
           "maintenance task that reboots hosts; it must not run. Prompts on launch are off on this template.",
    setup=_tags_setup,
    tasks=[
        ("canary_first", "Make the first release run touch only web01, restricted to the config tag",
         "Use --limit with the canary group or host and --tags config. If the launch dialog has no such fields, the template does not allow prompting for them.", _tag_first),
        ("canary_live", "Confirm the canary runs the 2.5.0 config",
         "The handler is not tagged, so it still fires when the config task changes something.", _tag_canary),
        ("fleet", "Roll the config out to web02 and web03, again with the config tag only",
         "Limit to the rest of the group, for example webservers:!canary.", _tag_fleet),
    ],
    constraints=[_tag_no_reboot],
    limitations=LIM_COMMON + ["A reboot is modelled as a counter on the node; once a host is rebooted the lab must be restarted."],
)


# ───────────────────────────── 10. ans-survey-extra-vars-precedence ─────────────────────────────

RELEASE_VERSION_YML = """---
- name: Release the application version
  hosts: webservers
  become: true
  vars:
    app_version: "2.2.9"
  tasks:
    - name: Install webapp
      ansible.builtin.package:
        name: webapp
        state: present

    - name: Write the release config
      ansible.builtin.copy:
        content: |
          version={{ app_version }}
          replicas={{ replicas | default(2) }}
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Make sure webapp is running
      ansible.builtin.service:
        name: webapp
        state: started
        enabled: true

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""


def _survey_setup(state: dict) -> None:
    specs, groups = _std_hosts()
    _setup_world(state, files={"release_version.yml": RELEASE_VERSION_YML, "group_vars/all.yml": 'app_version: "2.3.0"\n'}, nodes=_plain_nodes(),
                 host_specs=specs, groups=groups, jt_args={"name": "Release version", "playbook": "release_version.yml", "become": False},
                 goal={"title": "Release 2.4.1 through a survey",
                       "objective": "The release manager must type the version at launch. Give 'Release version' a survey, then release 2.4.1 with 3 replicas."})


def _question(s: dict, var: str) -> dict:
    spec = (w.jt_named(s, "Release version").get("survey_spec") or {}).get("spec") or []
    return next((q for q in spec if q.get("variable") == var), {})


def _survey_defined(s: dict) -> tuple[bool, str]:
    jt = w.jt_named(s, "Release version")
    if not jt.get("survey_enabled"):
        return False, "the template's survey is not enabled"
    q = _question(s, "app_version")
    if not q or not q.get("required") or q.get("type") not in ("text", "textarea"):
        return False, "the survey needs a required text question whose variable is app_version"
    r = _question(s, "replicas")
    try:
        ok = r and r.get("type") == "integer" and 1 <= int(r.get("min")) and int(r.get("max")) <= 4
    except (TypeError, ValueError):
        ok = False
    if not ok:
        return False, "the survey needs an integer question 'replicas' bounded to 1..4 (min 1, max 4)"
    return True, ""


def _survey_deployed(s: dict) -> tuple[bool, str]:
    if not _survey_defined(s)[0]:
        return False, "define the survey first"
    good = [j for j in w.ok_jobs(s, 1, check=False) if (j.get("launch_spec") or {}).get("survey", {}).get("app_version") == "2.4.1"
            and str((j.get("extra_vars") or {}).get("app_version")) == "2.4.1" and str((j.get("extra_vars") or {}).get("replicas")) == "3"]
    if not good:
        return False, "no successful run was launched with survey answers app_version=2.4.1 and replicas=3"
    for n in WEB3:
        text = w.conf(s, n, "/etc/webapp/app.conf")
        if "version=2.4.1" not in text or "replicas=3" not in text:
            return False, f"{n}'s app.conf does not say version 2.4.1 with 3 replicas (a play var or group var may be winning over the survey answer — or the run never reached it)"
    return True, ""


def _survey_serving(s: dict) -> tuple[bool, str]:
    if not _survey_deployed(s)[0]:
        return False, "release the version first"
    for n in WEB3:
        if not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"webapp on {n} is not running the released config"
    return True, ""


LABS.register(
    "ans-survey-extra-vars-precedence",
    title="Release Version Through a Survey: Which Variable Wins?",
    ticket="The release manager must supply the version at launch, not edit the repository: add a survey to 'Release version' (app_version required text; replicas integer 1 to 4, "
           "default 2) and release 2.4.1 with 3 replicas. The playbook and group_vars each define app_version already; extra vars always win over both.",
    setup=_survey_setup,
    tasks=[
        ("survey", "Enable a survey with a required app_version text question and a bounded integer replicas question",
         "Job Templates > Release version > Survey. Variable names must match what the playbook uses; bounds are min/max on the integer question.", _survey_defined),
        ("release", "Launch with survey answers app_version=2.4.1 and replicas=3 and confirm every web host's config says so",
         "Survey answers become extra variables, which outrank play vars and group_vars. Try an out-of-range replicas value first: AWX refuses the launch.", _survey_deployed),
        ("serving", "Confirm webapp on every web host runs the released config",
         "The handler restarts webapp wherever the config file changed.", _survey_serving),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON + ["Survey answers are applied over job-template and launch extra variables; AWX's exact survey-versus-extra_vars order is not verified against upstream here."],
)
