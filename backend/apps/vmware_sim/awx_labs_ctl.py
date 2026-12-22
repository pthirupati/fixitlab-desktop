"""Controller-side AWX labs: SCM project sync, inventory and --limit, job-template prerequisites.

Each lab is graded on the controller state (project, inventory, credentials, templates) and on the job history/node state those
produce. A fix cannot be applied by a flag: the project syncs only when its SCM settings resolve, a play targets hosts only when
the pattern matches inventory groups, and a job connects only with a credential the node authorises.
"""

from __future__ import annotations

from . import awx_ops, awx_runner, awx_world as w
from .awx_labs import LABS

LIM_COMMON = ["A training model of the AWX controller and of ansible-playbook, not the real products; the simplifications are listed here."] \
    + awx_ops.LIMITS[:3] + awx_runner.LIMITS[:1]

WEB = ("web01", "web02", "web03")


def _web_nodes(extra: dict | None = None, names=WEB, base_ip: int = 11) -> dict:
    out = {n: w.node(n, f"10.30.4.{base_ip + i}") for i, n in enumerate(names)}
    out["db01"] = w.node("db01", "10.30.5.21")
    out.update(extra or {})
    return out


def _inv_prod(groups: dict, host_specs: list[tuple]) -> tuple[dict, list]:
    inv = w.inventory(1, "Production", groups)
    hosts = [w.host(f"h{i + 1}", n, "Production", g, v) for i, (n, g, v) in enumerate(host_specs)]
    return inv, hosts


def _project_of(state: dict, pid: int = 1) -> dict:
    return awx_ops.project_by(state, pid) or {}


# ───────────────────────────── 1. ans-project-sync-scm ─────────────────────────────

DEPLOY_YML = """---
- name: Deploy webapp
  hosts: webservers
  become: true
  tasks:
    - name: Install webapp package
      ansible.builtin.package:
        name: webapp
        state: present

    - name: Render webapp config
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Enable and start webapp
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
APP_CONF_J2 = "version={{ app_version }}\nlisten={{ app_port }}\n"
MIRROR_URL = "https://github.fixitlab.local/mirror/webapp-playbooks.git"


def _scm_files(version: str) -> dict:
    return {"deploy.yml": DEPLOY_YML, "templates/app.conf.j2": APP_CONF_J2, "group_vars/all.yml": f'app_version: "{version}"\napp_port: 8080\n'}


def _scm_setup(state: dict) -> None:
    inv, hosts = _inv_prod({"webservers": {}, "dbservers": {}}, [("web01", ["webservers"], {}), ("web02", ["webservers"], {}),
                                                                 ("web03", ["webservers"], {}), ("db01", ["dbservers"], {})])
    remote = {
        w.PLATFORM_URL: w.repo(_scm_files("2.4.1"), private=True, keys=[w.TOKEN_DEPLOY], rev="4f9a2c1",
                               extra_branches={"develop": {"rev": "9d8e7f6", "files": _scm_files("2.5.0-rc1")}}),
        MIRROR_URL: w.repo(_scm_files("1.9.0"), rev="0c1d2e3"),
        w.INFRA_URL: w.repo({"site.yml": "---\n- name: Placeholder\n  hosts: all\n  gather_facts: false\n  tasks:\n    - ansible.builtin.debug:\n        msg: tower-config\n"},
                            private=True, keys=[w.TOKEN_DEPLOY], rev="77aa001"),
    }
    projects = [w.project(1, "webapp-playbooks", "https://git.fixitlab.local/platform/webapp-playbook.git", "master", None),
                w.project(2, "tower-config", w.INFRA_URL, "", 2)]
    creds = [w.credential(1, "ops-ssh", "Machine", username="ansible", fingerprint=w.KEY_OPS),
             w.credential(2, "gitlab-deploy-token", "Source Control", username="deploy-bot", fingerprint=w.TOKEN_DEPLOY),
             w.credential(3, "gitlab-token-2023", "Source Control", username="deploy-bot", fingerprint=w.TOKEN_OLD)]
    jts = [w.template(1, "Deploy webapp", 1, "deploy.yml", "Production", 1, credential_id=1, become=True)]
    w.reset(state, nodes=_web_nodes(), inventories=[inv], hosts=hosts, credentials=creds, projects=projects, templates=jts, remote=remote,
            sync=[2], goal={"title": "Deploy webapp cannot start",
                            "objective": "The webapp-playbooks project will not sync, so the Deploy webapp template has no playbooks."})


def _scm_url_exists(s: dict) -> tuple[bool, str]:
    p = _project_of(s)
    if awx_ops.find_repo(s, p.get("scm_url", "")) is None:
        probe = awx_ops.scm_probe(s, p)
        return False, f"the SCM URL does not name a repository ({probe['error'].splitlines()[0]})"
    return True, ""


def _scm_platform(s: dict) -> tuple[bool, str]:
    p = _project_of(s)
    if not _scm_url_exists(s)[0]:
        return False, "fix the SCM URL first"
    if awx_ops._norm_url(p.get("scm_url", "")) != awx_ops._norm_url(w.PLATFORM_URL):
        return False, "the URL resolves, but it is the stale public mirror, not the platform team's webapp-playbooks repository"
    probe = awx_ops.scm_probe(s, p)
    if not probe["ok"]:
        return False, probe["error"].splitlines()[0]
    if probe["branch"] != "main":
        return False, "release playbooks are on the main branch; this project tracks another branch"
    return True, ""


def _scm_synced(s: dict) -> tuple[bool, str]:
    if not _scm_platform(s)[0]:
        return False, "point the project at the platform repository, its main branch and an accepted credential first"
    p = _project_of(s)
    head = awx_ops.find_repo(s, w.PLATFORM_URL)["branches"]["main"]["rev"]
    if p.get("status") != "successful" or p.get("revision") != head or "deploy.yml" not in (p.get("playbooks") or []):
        return False, f"the project has not synced successfully at main ({head}) — status {p.get('status')}: {(p.get('last_error') or 'not synced').splitlines()[0]}"
    return True, ""


def _scm_deployed(s: dict) -> tuple[bool, str]:
    if not _scm_synced(s)[0]:
        return False, "sync the project first"
    head = _project_of(s)["revision"]
    ok = [j for j in w.ok_jobs(s, 1, check=False) if j.get("project_revision") == head]
    if not ok:
        return False, "launch Deploy webapp once the project is synced and let it finish successfully"
    for n in ("web01", "web02", "web03"):
        if not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf") or "version=2.4.1" not in w.conf(s, n, "/etc/webapp/app.conf"):
            return False, f"{n} is not running webapp 2.4.1 yet"
    return True, ""


def _scm_collateral(s: dict) -> tuple[bool, str]:
    cfg = awx_ops.project_by(s, 2) or {}
    if cfg.get("scm_url") != w.INFRA_URL or cfg.get("scm_credential_id") != 2:
        return False, "the tower-config project was modified — it was healthy and is out of scope"
    return w.untouched(s, ["db01"])


LABS.register(
    "ans-project-sync-scm",
    title="Deploy webapp Cannot Start: Project Will Not Sync",
    ticket="The webapp-playbooks project in AWX shows Failed and Deploy webapp lists no playbook. The repository is platform/webapp-playbooks on "
           "git.fixitlab.local (private, default branch main, accepts the deploy-bot token). Repair the project's SCM settings, sync it and "
           "deploy webapp 2.4.1 to the web tier.",
    setup=_scm_setup,
    tasks=[
        ("url", "Correct the project's SCM URL so it names a repository that exists",
         "Open Projects, read the failed sync output, and compare the SCM URL with the repository name in the ticket.", _scm_url_exists),
        ("branch_cred", "Use the platform repository's main branch and a credential it accepts",
         "A private repository needs a Source Control credential; two exist and only one holds a token the server still accepts. Check the branch name too.",
         _scm_platform),
        ("sync", "Sync the project successfully at the head of main",
         "Press Sync on the project after saving it; the revision shown must match the repository head.", _scm_synced),
        ("deploy", "Run Deploy webapp successfully and confirm webapp 2.4.1 is serving on the web tier",
         "Launch the template and read the recap: every web host should report changed on the first run.", _scm_deployed),
    ],
    constraints=[_scm_collateral],
    limitations=LIM_COMMON,
)


# ───────────────────────────── 2. ans-inventory-limit-empty ─────────────────────────────

PATCH_YML = """---
- name: Patch web tier
  hosts: webservers
  become: true
  tasks:
    - name: Update chrony to the latest build
      ansible.builtin.package:
        name: chrony
        state: latest

    - name: Make sure chronyd is running
      ansible.builtin.service:
        name: chronyd
        state: started
        enabled: true
"""
CHRONY_CONF = "# stock chrony.conf\npool 2.rocky.pool.ntp.org iburst\n"


def _chrony_node(name: str, ip: str) -> dict:
    files, svc = w.with_running("/etc/chrony.conf", CHRONY_CONF)
    return w.node(name, ip, packages={"chrony": "4.2"}, files=files, services={"chronyd": svc})


def _infra_repo(files: dict) -> dict:
    return w.repo(files, private=True, keys=[w.TOKEN_DEPLOY], rev="5be0a44")


def _inv_setup(state: dict) -> None:
    inv, hosts = _inv_prod({"web_servers": {}, "dbservers": {}},
                           [("web01", ["web_servers"], {}), ("web02", ["web_servers"], {}),
                            ("web03", [], {"ansible_host": "10.30.4.31"}), ("db01", ["dbservers"], {})])
    nodes = {"web01": _chrony_node("web01", "10.30.4.11"), "web02": _chrony_node("web02", "10.30.4.12"),
             "web03": _chrony_node("web03", "10.30.4.13"), "db01": _chrony_node("db01", "10.30.5.21")}
    creds = [w.credential(1, "ops-ssh", "Machine", username="ansible", fingerprint=w.KEY_OPS),
             w.credential(2, "gitlab-deploy-token", "Source Control", username="deploy-bot", fingerprint=w.TOKEN_DEPLOY)]
    projects = [w.project(1, "infra-playbooks", w.INFRA_URL, "", 2)]
    jts = [w.template(1, "Patch web tier", 1, "patch.yml", "Production", 1, credential_id=1, become=True, limit="web-prod")]
    w.reset(state, nodes=nodes, inventories=[inv], hosts=hosts, credentials=creds, projects=projects, templates=jts,
            remote={w.INFRA_URL: _infra_repo({"patch.yml": PATCH_YML})}, sync=[1],
            goal={"title": "Patch web tier does nothing",
                  "objective": "Patch web tier must update chrony on web01, web02 and web03 (not the database host). Find why it does not."})


def _inv(state: dict) -> dict:
    return awx_ops.inventory_by(state, 1) or {}


def _run_for(state: dict) -> awx_runner.Run:
    inv = awx_ops.build_inventory(state, _inv(state))
    return awx_runner.Run(playbook="patch.yml", files=(_project_of(state).get("files") or {}), inv=inv, nodes=state.get("nodes") or {},
                          machine={}, vault_secrets=[])


def _limit_ok(s: dict) -> tuple[bool, str]:
    jt = w.jt_named(s, "Patch web tier")
    lim = (jt.get("limit") or "").strip()
    if not lim:
        return True, ""
    run = _run_for(s)
    hosts, _ = awx_runner.match_pattern(lim, run.inv, run.members)
    if not hosts:
        return False, f"the template's limit '{lim}' matches no host or group in Production, so a run is refused"
    return True, ""


def _group_ok(s: dict) -> tuple[bool, str]:
    run = _run_for(s)
    got = set(run.members.get("webservers", set()))
    if got != set(WEB):
        return False, f"the group the playbook targets (webservers) contains {sorted(got) or 'no hosts'}, expected web01, web02 and web03"
    return True, ""


def _web_resolve(s: dict) -> tuple[bool, str]:
    run = _run_for(s)
    for n in WEB:
        if n not in run.inv["hosts"]:
            return False, f"{n} is not in the Production inventory"
        addr = str(run.inventory_vars(n).get("ansible_host") or n)
        if run.find_node(addr) is None:
            return False, f"{n} connects to '{addr}', which is not a managed node address (check its host variables)"
    return True, ""


def _inv_patched(s: dict) -> tuple[bool, str]:
    if not (_limit_ok(s)[0] and _group_ok(s)[0] and _web_resolve(s)[0]):
        return False, "fix the limit, the group and web03's address first"
    jt = w.jt_named(s, "Patch web tier")
    for j in w.ok_jobs(s, jt.get("id"), check=False):
        if set(j.get("hosts") or []) == set(WEB):
            break
    else:
        return False, "no successful run of Patch web tier has covered web01, web02 and web03 yet"
    for n in WEB:
        if w.nd(s, n).get("packages", {}).get("chrony") != "4.5":
            return False, f"{n} still runs chrony {w.nd(s, n).get('packages', {}).get('chrony')}"
    return True, ""


def _inv_collateral(s: dict) -> tuple[bool, str]:
    run = _run_for(s)
    if "db01" in run.members.get("webservers", set()):
        return False, "db01 was added to the webservers group — the database host must not be patched by this template"
    if (w.jt_named(s, "Patch web tier").get("inventory") or "") != "Production":
        return False, "the template's inventory was changed"
    return w.untouched(s, ["db01"])


LABS.register(
    "ans-inventory-limit-empty",
    title="Patch web tier Runs but Patches Nothing",
    ticket="The 'Patch web tier' job template should update chrony on web01, web02 and web03 (10.30.4.11 to .13) but never on db01. Right now it "
           "either refuses to start or reports success without doing anything. Repair the inventory and the template; do not touch the playbook.",
    setup=_inv_setup,
    tasks=[
        ("limit", "Fix the job template's limit so a run is not refused",
         "Launch the template and read the first line of the output; the limit must name a host or group that exists in Production.", _limit_ok),
        ("group", "Make the webservers group contain web01, web02 and web03",
         "The playbook says 'hosts: webservers'. Compare that with the groups listed on the inventory; a green job with an empty recap means no host matched.",
         _group_ok),
        ("address", "Give every web host a connection address that resolves to its managed node",
         "A host variable ansible_host overrides the name; web03's value points at the wrong address (the ticket lists the right ones).", _web_resolve),
        ("patched", "Run Patch web tier successfully against all three web hosts and confirm chrony 4.5 everywhere",
         "The recap must list web01, web02 and web03 with failed=0 and unreachable=0.", _inv_patched),
    ],
    constraints=[_inv_collateral],
    limitations=LIM_COMMON,
)


# ───────────────────────────── 3. ans-jt-launch-prereqs ─────────────────────────────

HARDEN_YML = """---
- name: Harden sshd
  hosts: webservers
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
SSHD_STOCK = "# stock sshd_config\nPermitRootLogin yes\n#MaxAuthTries 6\n"


def _sshd_node(name: str, ip: str) -> dict:
    files, svc = w.with_running("/etc/ssh/sshd_config", SSHD_STOCK)
    return w.node(name, ip, files=files, services={"sshd": svc})


def _jt_setup(state: dict) -> None:
    inv, hosts = _inv_prod({"webservers": {}, "dbservers": {}}, [("web01", ["webservers"], {}), ("web02", ["webservers"], {}),
                                                                 ("db01", ["dbservers"], {})])
    nodes = {"web01": _sshd_node("web01", "10.30.4.11"), "web02": _sshd_node("web02", "10.30.4.12"), "db01": _sshd_node("db01", "10.30.5.21")}
    creds = [w.credential(1, "ops-ssh", "Machine", username="ansible", fingerprint=w.KEY_OPS),
             w.credential(2, "ops-ssh-2023", "Machine", username="ansible", fingerprint=w.KEY_OLD),
             w.credential(3, "svc-deploy", "Machine", username="deploy", fingerprint=w.KEY_DEPLOY),
             w.credential(4, "svc-deploy (with sudo password)", "Machine", username="deploy", fingerprint=w.KEY_DEPLOY,
                          secrets={"become_password": w.SUDO_DEPLOY}),
             w.credential(5, "svc-deploy (old sudo password)", "Machine", username="deploy", fingerprint=w.KEY_DEPLOY,
                          secrets={"become_password": w.SUDO_OTHER}),
             w.credential(6, "gitlab-deploy-token", "Source Control", username="deploy-bot", fingerprint=w.TOKEN_DEPLOY)]
    projects = [w.project(1, "infra-playbooks", w.INFRA_URL, "", 6)]
    w.reset(state, nodes=nodes, inventories=[inv], hosts=hosts, credentials=creds, projects=projects, templates=[],
            remote={w.INFRA_URL: _infra_repo({"harden_ssh.yml": HARDEN_YML})}, sync=[1],
            goal={"title": "Create the Harden SSH job template",
                  "objective": "Security wants PermitRootLogin off and MaxAuthTries 3 on the web tier. Create a job template for harden_ssh.yml and run it."})


def _jt(s: dict) -> dict:
    return w.jt_for_playbook(s, "harden_ssh.yml")


def _jt_created(s: dict) -> tuple[bool, str]:
    jt = _jt(s)
    if not jt:
        return False, "no job template runs harden_ssh.yml yet — create one from the infra-playbooks project"
    if jt.get("project_id") != 1 or not jt.get("inventory_id"):
        return False, "the template needs the infra-playbooks project and the Production inventory"
    return True, ""


def _can_login(s: dict, cred: dict | None, name: str) -> bool:
    acct = (w.nd(s, name).get("ssh_users") or {}).get((cred or {}).get("username"))
    return bool(acct and cred and cred.get("fingerprint") and cred["fingerprint"] in (acct.get("authorized_fps") or []))


def _jt_login(s: dict) -> tuple[bool, str]:
    if not _jt_created(s)[0]:
        return False, "create the template first"
    cred = awx_ops.credential_by(s, _jt(s).get("credential_id"))
    if cred is None:
        return False, "the template has no machine credential, so the job connects as the AWX user and is refused"
    for n in ("web01", "web02"):
        if not _can_login(s, cred, n):
            return False, f"credential '{cred['name']}' cannot log in to {n}: its key is not authorised for user {cred.get('username')}"
    return True, ""


def _jt_escalate(s: dict) -> tuple[bool, str]:
    if not _jt_login(s)[0]:
        return False, "attach a machine credential that can log in first"
    jt = _jt(s)
    cred = awx_ops.credential_by(s, jt.get("credential_id"))
    if not jt.get("become_enabled"):
        return False, "privilege escalation is off: /etc/ssh/sshd_config is owned by root and the play does not set become"
    if cred.get("username") != "root":
        for n in ("web01", "web02"):
            acct = w.nd(s, n)["ssh_users"][cred["username"]]
            if acct.get("sudo") == "password" and awx_ops.pwfp((cred.get("secrets") or {}).get("become_password", "")) != acct.get("sudo_password_fp"):
                return False, f"sudo on {n} asks {cred['username']} for a password and the credential's become password is missing or wrong"
    return True, ""


def _jt_done(s: dict) -> tuple[bool, str]:
    if not _jt_escalate(s)[0]:
        return False, "fix the template's credential and privilege escalation first"
    if not w.ok_jobs(s, _jt(s).get("id"), check=False):
        return False, "launch the template and let it finish successfully"
    for n in ("web01", "web02"):
        text = w.conf(s, n, "/etc/ssh/sshd_config")
        if "PermitRootLogin no" not in text or "MaxAuthTries 3" not in text:
            return False, f"{n}'s sshd_config does not carry the hardened settings"
        if not w.svc_current(s, n, "sshd", "/etc/ssh/sshd_config"):
            return False, f"sshd on {n} was not restarted, so it still serves the old configuration"
    return True, ""


LABS.register(
    "ans-jt-launch-prereqs",
    title="Create and Launch the Harden SSH Job Template",
    ticket="Security wants root login disabled and MaxAuthTries set to 3 on web01 and web02 (never db01). The playbook harden_ssh.yml is already in the "
           "infra-playbooks project. Create the job template, give it what it needs to reach the hosts and become root, and run it.",
    setup=_jt_setup,
    tasks=[
        ("create", "Create a job template for harden_ssh.yml with the Production inventory",
         "Job Templates > Add. AWX refuses to launch without an inventory, a project and a playbook from that project.", _jt_created),
        ("login", "Attach a machine credential that can log in to the web hosts",
         "Try a launch: UNREACHABLE and Permission denied (publickey) mean the credential's key is not authorised for that user on the node.", _jt_login),
        ("become", "Enable privilege escalation and use a credential whose sudo password works",
         "The play has no become, so the template must supply it; if sudo asks for a password the credential must carry the right one.", _jt_escalate),
        ("applied", "Run it successfully so both web hosts serve the hardened sshd configuration",
         "After the run, sshd must have been restarted by the handler on web01 and web02.", _jt_done),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=LIM_COMMON,
)
