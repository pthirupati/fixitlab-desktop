"""Controller-feature AWX labs: workflows, notifications, schedules, RBAC, update-on-launch projects and sourced inventories.

Each is graded on the controller state (workflow graph, notification templates, schedules, role assignments, project and inventory
settings), on the job / workflow / notification history those produce, and on the managed nodes' resulting state. The engine side lives
in `awx_ext`; the console pages are in the frontend `AwxGradedExtras.jsx`.
"""

from __future__ import annotations

from . import awx_ext, awx_ops, awx_world as w
from .awx_labs import LABS
from .awx_labs_kit import LIM_COMMON, _head, _no_ignore, files_of, latest_apply, world
from .awx_labs_play3 import _webapp_node

EXT = awx_ext.LIMITS


def _lim(*extra: str) -> list[str]:
    return LIM_COMMON + list(extra)


def _web(names=("web01", "web02"), conf="version=2.4.1\nlisten=8080\n", **kw) -> dict:
    nodes = {n: _webapp_node(n, f"10.30.4.{11 + i}", conf, **kw) for i, n in enumerate(names)}
    nodes["db01"] = w.node("db01", "10.30.5.21")
    return nodes


def _specs(names=("web01", "web02")) -> list[tuple]:
    return [(n, ["webservers"], {}) for n in names] + [("db01", ["dbservers"], {})]


GROUPS = {"webservers": {}, "dbservers": {}}
DEPLOY_YML = """---
- name: Deploy webapp release
  hosts: webservers
  become: true
  vars:
    release_version: "2.5.0"
  tasks:
    - name: Render app.conf
      ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

    - name: Restart now
      ansible.builtin.meta: flush_handlers

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""
APP_J2 = "version={{ release_version }}\nlisten=8080\n"


# ───────────────────────────── ans-awx-workflow-rollback ─────────────────────────────

SMOKE_YML = """---
- name: Smoke test the release
  hosts: webservers
  tasks:
    - name: Health check
      ansible.builtin.uri:
        url: http://localhost:8080/health
        status_code: 200
"""
ROLLBACK_YML = DEPLOY_YML.replace("Deploy webapp release", "Roll back webapp").replace('release_version: "2.5.0"', 'release_version: "2.4.1"')


def _c1_setup(state: dict) -> None:
    rules = [{"contains": "version=2.5.0", "status": 503}]
    jts = [w.template(2, "Smoke test", 1, "smoke.yml", "Production", 1, credential_id=1), w.template(3, "Rollback release", 1, "rollback.yml", "Production", 1, credential_id=1)]
    world(state, files={"deploy.yml": DEPLOY_YML, "smoke.yml": SMOKE_YML, "rollback.yml": ROLLBACK_YML, "templates/app.conf.j2": APP_J2},
          nodes=_web(health_rules=rules), specs=_specs(), groups=GROUPS, jt={"name": "Deploy release", "playbook": "deploy.yml", "become": False}, extra_jts=jts,
          goal={"title": "Release pipeline leaves a bad release in place",
                "objective": "Release 2.5.0 fails its smoke test. The 'Release pipeline' workflow must roll back automatically when the smoke test fails."})
    state["workflows"] = [{"id": 501, "name": "Release pipeline", "nodes": [
        {"id": "deploy", "template_id": 1, "success": ["smoke"], "failure": [], "always": []},
        {"id": "smoke", "template_id": 2, "success": [], "failure": [], "always": []}]}]


def _wf(s: dict) -> dict:
    return next((x for x in s.get("workflows") or [] if x.get("name") == "Release pipeline"), {})


def _c1_graph(s: dict) -> tuple[bool, str]:
    wf = _wf(s)
    nodes = {n["id"]: n for n in wf.get("nodes") or []}
    by_t = {n["template_id"]: n for n in nodes.values()}
    if not {1, 2}.issubset(by_t) or "smoke" not in (by_t[1].get("success") or []):
        return False, "the pipeline must still run Deploy release and then, on success, Smoke test"
    rb = by_t.get(3)
    if rb is None:
        return False, "the workflow has no Rollback release node"
    incoming = [(n["id"], kind) for n in nodes.values() for kind in ("success", "failure", "always") if rb["id"] in (n.get(kind) or [])]
    if (by_t[2]["id"], "failure") not in incoming:
        return False, "Rollback release must run when the Smoke test node FAILS (a failure link from Smoke test)"
    if any(kind != "failure" for _id, kind in incoming):
        return False, "Rollback release is also linked on success/always, so it would also run after a healthy release"
    return True, ""


def _c1_run(s: dict) -> tuple[bool, str]:
    if not _c1_graph(s)[0]:
        return False, "wire the rollback first"
    runs = [r for r in s.get("workflow_jobs") or [] if r["workflow_id"] == _wf(s).get("id")]
    if not runs:
        return False, "launch the workflow"
    r = runs[0]
    st = {n["node"]: n["status"] for n in r["nodes"]}
    names = {n["id"]: n["template_id"] for n in _wf(s)["nodes"]}
    by_t = {t: st.get(i) for i, t in names.items()}
    if by_t.get(1) != "successful" or by_t.get(2) != "failed" or by_t.get(3) != "successful":
        return False, f"the latest workflow run did not deploy, fail the smoke test and roll back (nodes: {by_t})"
    if r["status"] != "successful":
        return False, "the workflow ended failed: a failure that has a failure path is handled, so the run should finish successful"
    return True, ""


def _c1_state(s: dict) -> tuple[bool, str]:
    if not _c1_run(s)[0]:
        return False, "run the pipeline first"
    for n in ("web01", "web02"):
        if w.conf(s, n, "/etc/webapp/app.conf") != "version=2.4.1\nlisten=8080\n" or not w.svc_current(s, n, "webapp", "/etc/webapp/app.conf"):
            return False, f"{n} is not back on 2.4.1 and running it"
    return True, ""


def _c1_untouched_templates(s: dict) -> tuple[bool, str]:
    f = files_of(s)
    if f.get("smoke.yml") != SMOKE_YML or f.get("rollback.yml") != ROLLBACK_YML or f.get("deploy.yml") != DEPLOY_YML:
        return False, "the playbooks were edited: wire the workflow, do not change what the steps do"
    return True, ""


LABS.register(
    "ans-awx-workflow-rollback",
    title="Release Pipeline Has No Rollback Path",
    ticket="The 'Release pipeline' workflow deploys release 2.5.0 and smoke-tests it, but 2.5.0 is bad: the smoke test fails and the hosts are left on the broken release. Add the "
           "'Rollback release' job template to the workflow so it runs only when the smoke test fails, run the pipeline, and confirm the hosts end on 2.4.1.",
    setup=_c1_setup,
    tasks=[
        ("graph", "Add Rollback release to the workflow on the failure branch of the Smoke test node",
         "Workflow Templates > Release pipeline: each node can link to the next on success, on failure, or always.", _c1_graph),
        ("run", "Launch the workflow: deploy succeeds, smoke fails, rollback runs, and the workflow finishes successful",
         "A node failure with a failure path is handled; without one the whole workflow is marked failed.", _c1_run),
        ("state", "Confirm web01 and web02 are back on 2.4.1 and running it",
         "The rollback playbook renders the same template with the old version and restarts webapp.", _c1_state),
    ],
    constraints=[_c1_untouched_templates, lambda s: w.untouched(s, ["db01"])],
    limitations=_lim(EXT[0]),
)


# ───────────────────────────── ans-awx-notification-on-failure ─────────────────────────────

BACKUP_YML = """---
- name: Back up the web tier
  hosts: webservers
  become: true
  tasks:
    - name: Write the backup manifest
      ansible.builtin.copy:
        content: "backup of {{ inventory_hostname }}\\n"
        dest: "{{ backup_target }}/manifest.txt"
        mode: "0644"
"""


def _c2_setup(state: dict) -> None:
    nodes = _web()
    for n in ("web01", "web02"):
        nodes[n]["dirs"] = ["/var/backups"]
    world(state, files={"backup.yml": BACKUP_YML}, nodes=nodes, specs=_specs(), groups=GROUPS, jt={"name": "Nightly backup", "playbook": "backup.yml", "become": False},
          goal={"title": "On-call is never told when the backup fails",
                "objective": "A failed 'Nightly backup' must post to Slack #ops-alerts; a successful one must email oncall@fixitlab.local."})
    state["notification_templates"] = [{"id": 1, "name": "Slack ops", "type": "slack", "config": {"token": "", "channels": ["ops-alerts"]}}]
    state["job_templates"][0]["notifications"] = {"started": [], "success": [1], "error": []}


def _c2_slack(s: dict) -> tuple[bool, str]:
    n = next((x for x in s.get("notification_templates") or [] if x.get("name") == "Slack ops"), None)
    if n is None:
        return False, "the 'Slack ops' notification template was deleted"
    problem = awx_ext.notif_problem(n)
    if problem:
        return False, f"'Slack ops' cannot deliver: {problem}"
    c = (awx_ops.template_by(s, 1) or {}).get("notifications") or {}
    if n["id"] not in (c.get("error") or []):
        return False, "'Slack ops' is not attached to the Nightly backup failure event"
    if n["id"] in (c.get("success") or []):
        return False, "'Slack ops' is also attached to the success event: on-call should only hear about failures"
    return True, ""


def _c2_email(s: dict) -> tuple[bool, str]:
    c = (awx_ops.template_by(s, 1) or {}).get("notifications") or {}
    for n in s.get("notification_templates") or []:
        if n.get("type") == "email" and not awx_ext.notif_problem(n) and "oncall@fixitlab.local" in (n["config"].get("recipients") or []):
            if n["id"] in (c.get("success") or []) and n["id"] not in (c.get("error") or []):
                return True, ""
            return False, f"'{n['name']}' exists but is not attached to the success event only"
    return False, "no working email notification template to oncall@fixitlab.local (SMTP host smtp.fixitlab.local) exists yet"


def _c2_delivered(s: dict) -> tuple[bool, str]:
    if not (_c2_slack(s)[0] and _c2_email(s)[0]):
        return False, "configure both notification templates first"
    sent = [x for x in s.get("notifications_sent") or [] if x["status"] == "successful"]
    jobs = {j["id"]: j for j in s.get("jobs") or [] if j.get("graded_job")}
    slack = [x for x in sent if x["type"] == "slack" and x["event"] == "error" and jobs.get(x["job_id"], {}).get("finish_status") == "failed"]
    mail = [x for x in sent if x["type"] == "email" and x["event"] == "success" and jobs.get(x["job_id"], {}).get("finish_status") == "successful"]
    if not slack:
        return False, "no failed backup has produced a delivered Slack message yet (run the backup while it still fails)"
    if not mail:
        return False, "no successful backup has produced a delivered email yet (fix what makes the backup fail, then run it again)"
    return True, ""


LABS.register(
    "ans-awx-notification-on-failure",
    title="Notifications: Slack on Failure, Email on Success",
    ticket="On-call wants a Slack message in #ops-alerts when 'Nightly backup' FAILS and an email to oncall@fixitlab.local (SMTP smtp.fixitlab.local, sender awx@fixitlab.local) when it SUCCEEDS. "
           "A 'Slack ops' notification template exists but is wrong, and the backup itself currently fails (a variable is undefined). Fix the notifications, then prove both paths.",
    setup=_c2_setup,
    tasks=[
        ("slack", "Make 'Slack ops' deliverable and send it on failure only",
         "A Slack notification needs a bot token and channel names that start with #. Notifications attach per event: started, success, failure.", _c2_slack),
        ("email", "Create an email notification to oncall@fixitlab.local and send it on success only",
         "Use Test on the notification to see delivery errors before relying on it.", _c2_email),
        ("delivered", "Prove both: a failed backup posts to Slack, then a fixed backup emails on-call",
         "The backup fails until backup_target is defined; add it to the template's extra variables (/var/backups) and run again.", _c2_delivered),
    ],
    constraints=[lambda s: _no_ignore(s, "backup.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=_lim(EXT[1]),
)


# ───────────────────────────── ans-awx-schedule-nightly ─────────────────────────────

PATCH_YML = """---
- name: Patch window marker
  hosts: webservers
  become: true
  tasks:
    - name: Record the patch window
      ansible.builtin.copy:
        content: "{{ patch_window | default('unset') }}\\n"
        dest: /etc/patch.window
        mode: "0644"
"""


def _c3_setup(state: dict) -> None:
    world(state, files={"patch.yml": PATCH_YML}, nodes=_web(), specs=_specs(), groups=GROUPS,
          jt={"name": "Patch web tier", "playbook": "patch.yml", "become": False},
          goal={"title": "The nightly patch schedule never runs",
                "objective": "'Patch web tier' must run every day at 02:00 UTC with patch_window=nightly. The schedule exists but is disabled and runs weekly."})
    state["schedules"] = [{"id": 1, "graded": True, "name": "Nightly patch", "template_id": 1,
                           "rrule": "DTSTART:20261026T020000Z RRULE:FREQ=WEEKLY;INTERVAL=1;BYDAY=SU", "enabled": False, "extra_data": ""}]


def _sched(s: dict) -> dict:
    return next((x for x in s.get("schedules") or [] if x.get("graded") and x.get("name") == "Nightly patch"), {})


def _c3_rule(s: dict) -> tuple[bool, str]:
    sc = _sched(s)
    if not sc:
        return False, "the 'Nightly patch' schedule was deleted"
    try:
        info = awx_ext.rule_info(sc["rrule"])
    except ValueError as exc:
        return False, f"the schedule's rule is invalid: {exc}"
    hour = info["byhour"] or [int(info["dtstart"][11:13])]
    minute = info["byminute"] or [int(info["dtstart"][14:16])]
    if info["freq"] != "DAILY" or info["interval"] != 1:
        return False, f"the schedule runs {info['freq'].lower()} every {info['interval']}, not daily"
    if hour != [2] or minute != [0]:
        return False, f"the schedule fires at {hour}:{minute}, expected 02:00 UTC"
    if not sc.get("enabled"):
        return False, "the schedule is disabled"
    if sc.get("template_id") != 1:
        return False, "the schedule belongs to the wrong job template"
    return True, ""


def _c3_vars(s: dict) -> tuple[bool, str]:
    if not _c3_rule(s)[0]:
        return False, "fix the rule and enable the schedule first"
    try:
        extra = awx_ops.parse_vars_text(_sched(s).get("extra_data"))
    except ValueError:
        return False, "the schedule's extra data is not valid YAML/JSON"
    if str(extra.get("patch_window")) != "nightly":
        return False, "the schedule does not pass patch_window=nightly"
    if not (awx_ops.template_by(s, 1) or {}).get("ask_variables_on_launch"):
        return False, "the job template does not prompt for variables on launch, so AWX discards the schedule's extra data"
    return True, ""


def _c3_ran(s: dict) -> tuple[bool, str]:
    if not _c3_vars(s)[0]:
        return False, "make the schedule pass its variable first"
    jobs = [j for j in awx_ext.finished_jobs_by(s, "schedule", _sched(s)["id"]) if j.get("finish_status") == "successful"]
    good = [j for j in jobs if str((j.get("extra_vars") or {}).get("patch_window")) == "nightly"]
    if len(good) < 3:
        return False, f"only {len(good)} scheduled run(s) carried patch_window=nightly: advance the lab clock three days (Schedules > Advance clock)"
    for n in ("web01", "web02"):
        if w.conf(s, n, "/etc/patch.window") != "nightly\n":
            return False, f"{n}'s /etc/patch.window is {w.conf(s, n, '/etc/patch.window')!r}"
    return True, ""


LABS.register(
    "ans-awx-schedule-nightly",
    title="Nightly Patch Schedule: Wrong Cadence, Disabled, Variables Dropped",
    ticket="'Patch web tier' should run every day at 02:00 UTC and record patch_window=nightly on the web hosts. The 'Nightly patch' schedule exists but runs weekly on Sundays, "
           "is disabled, and AWX is throwing away the variable it carries. Fix all three, then advance the lab clock three days and check the runs.",
    setup=_c3_setup,
    tasks=[
        ("rule", "Make the schedule daily at 02:00 UTC and enable it",
         "A schedule is an iCalendar rule: FREQ, INTERVAL and a start time. The Schedules page shows the next runs it computes.", _c3_rule),
        ("variables", "Have the schedule pass patch_window=nightly and let the template accept it",
         "Schedule extra data only applies when the job template is set to prompt for variables on launch.", _c3_vars),
        ("ran", "Advance the lab clock three days and confirm three scheduled runs applied the variable",
         "Each scheduled run launches the template; check the job's extra variables and /etc/patch.window.", _c3_ran),
    ],
    constraints=[lambda s: _no_ignore(s, "patch.yml"), lambda s: w.untouched(s, ["db01"])],
    limitations=_lim(EXT[2]),
)


# ───────────────────────────── ans-awx-rbac-execute-only ─────────────────────────────

PATCH_DB_YML = """---
- name: Patch the database tier
  hosts: dbservers
  become: true
  tasks:
    - name: Install chrony
      ansible.builtin.package:
        name: chrony
        state: present
"""
DEPLOY_SIMPLE = DEPLOY_YML.replace('release_version: "2.5.0"', 'release_version: "2.4.1"')


def _c4_setup(state: dict) -> None:
    jts = [w.template(2, "Patch database", 1, "patch_db.yml", "Production", 1, credential_id=1)]
    world(state, files={"deploy.yml": DEPLOY_SIMPLE, "patch_db.yml": PATCH_DB_YML, "templates/app.conf.j2": APP_J2}, nodes=_web(), specs=_specs(), groups=GROUPS,
          jt={"name": "Deploy webapp", "playbook": "deploy.yml", "become": False}, extra_jts=jts,
          goal={"title": "Access to the deploy and patch templates is wrong",
                "objective": "bob (Web Operators) may launch Deploy webapp but not edit it and must have no access to Patch database. carol (auditor) may only read both."})
    state["rbac"] = {
        "users": [{"username": "alice", "name": "Alice (ops lead)", "is_superuser": False}, {"username": "bob", "name": "Bob (developer)", "is_superuser": False},
                  {"username": "carol", "name": "Carol (auditor)", "is_superuser": False}],
        "teams": [{"name": "Web Operators", "organization": "Default", "members": ["bob", "carol"]}, {"name": "Auditors", "organization": "Default", "members": []}],
        "assignments": [
            {"id": 1, "principal": {"type": "user", "name": "alice"}, "resource": {"type": "job_template", "id": 1}, "role": "admin"},
            {"id": 2, "principal": {"type": "user", "name": "alice"}, "resource": {"type": "job_template", "id": 2}, "role": "admin"},
            {"id": 3, "principal": {"type": "user", "name": "bob"}, "resource": {"type": "job_template", "id": 2}, "role": "admin"},
            {"id": 4, "principal": {"type": "team", "name": "Web Operators"}, "resource": {"type": "job_template", "id": 1}, "role": "read"}]}


def _c4_operators(s: dict) -> tuple[bool, str]:
    if not awx_ext.can(s, "bob", "launch", "job_template", 1):
        return False, "bob cannot launch Deploy webapp (his team only holds Read on it)"
    if awx_ext.can(s, "bob", "edit", "job_template", 1):
        return False, "bob can edit Deploy webapp; he should only be able to launch it (Execute, not Admin)"
    if awx_ext.can(s, "alice", "edit", "job_template", 1) is False:
        return False, "alice lost admin on Deploy webapp"
    return True, ""


def _c4_least(s: dict) -> tuple[bool, str]:
    if not _c4_operators(s)[0]:
        return False, "fix bob's access to Deploy webapp first"
    if awx_ext.role_of(s, "bob", "job_template", 2) is not None:
        return False, f"bob still holds {awx_ext.role_of(s, 'bob', 'job_template', 2)} on Patch database"
    for jt in (1, 2):
        if awx_ext.role_of(s, "carol", "job_template", jt) != "read":
            return False, f"carol's access to template {jt} is {awx_ext.role_of(s, 'carol', 'job_template', jt)}, expected read-only"
        if awx_ext.can(s, "carol", "launch", "job_template", jt):
            return False, f"carol can launch template {jt}"
    if not awx_ext.can(s, "alice", "edit", "job_template", 2):
        return False, "alice lost admin on Patch database"
    return True, ""


def _c4_launched(s: dict) -> tuple[bool, str]:
    if not _c4_least(s)[0]:
        return False, "finish the least-privilege clean-up first"
    for j in awx_ops.jobs_of(s, 1):
        if (j.get("launched_by") or {}).get("name") == "bob" and j.get("finish_status") == "successful":
            return True, ""
    return False, "no successful run of Deploy webapp launched as bob yet (Access > Launch as bob)"


LABS.register(
    "ans-awx-rbac-execute-only",
    title="RBAC: Execute for Operators, Read for Auditors, Nothing Extra",
    ticket="bob (team Web Operators) must be able to launch 'Deploy webapp' but not edit it, and must have no access to 'Patch database'. carol (auditor) must be read-only on both "
           "templates. Today bob is an admin on the database patch, his team can only read the deploy, and carol sits in Web Operators. Fix the roles, then launch Deploy webapp as bob.",
    setup=_c4_setup,
    tasks=[
        ("operators", "Give the Web Operators team Execute (not Admin) on Deploy webapp",
         "Roles: Read < Execute < Admin. A team's role flows to its members.", _c4_operators),
        ("least", "Remove bob's access to Patch database and make carol read-only on both templates",
         "Check the access report for the effective result: carol must not inherit Execute through Web Operators.", _c4_least),
        ("launched", "Launch Deploy webapp as bob and see it succeed",
         "The access report has a Launch-as control per user and template.", _c4_launched),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=_lim(EXT[3]),
)


# ───────────────────────────── ans-awx-project-update-on-launch ─────────────────────────────

DEPLOY_V1 = """---
- name: Deploy webapp
  hosts: webservers
  become: true
  tasks:
    - name: Write app.conf
      ansible.builtin.copy:
        content: "version={ver}\\nlisten=8080\\n"
        dest: /etc/webapp/app.conf
        mode: "0644"
      notify: Restart webapp

  handlers:
    - name: Restart webapp
      ansible.builtin.service:
        name: webapp
        state: restarted
"""
C5_NEW_REV = "9c1d4aa"


def _c5_setup(state: dict) -> None:
    world(state, files={"deploy.yml": DEPLOY_V1.format(ver="2.4.1")}, nodes=_web(), specs=_specs(), groups=GROUPS,
          jt={"name": "Deploy webapp", "playbook": "deploy.yml", "become": False},
          goal={"title": "Jobs keep running yesterday's playbook",
                "objective": "A newer commit is in the repository but jobs run the stale checkout. Make the project update itself on launch and prove it with two commits."})
    br = state["scm_remote"][w.INFRA_URL]["branches"]["main"]
    br["files"]["deploy.yml"] = DEPLOY_V1.format(ver="2.5.0")
    br["rev"] = C5_NEW_REV


def _c5_flag(s: dict) -> tuple[bool, str]:
    if not (awx_ops.project_by(s, 1) or {}).get("scm_update_on_launch"):
        return False, "the project does not update its revision on job launch: every job runs the last manual sync"
    return True, ""


def _c5_first(s: dict) -> tuple[bool, str]:
    if not _c5_flag(s)[0]:
        return False, "turn on update-on-launch first"
    jobs = [j for j in awx_ops.jobs_of(s, 1) if j.get("updated_on_launch") and j.get("finish_status") == "successful" and j.get("project_revision") == C5_NEW_REV]
    if not jobs:
        return False, f"no successful job has updated the project to the new commit ({C5_NEW_REV}) at launch yet; launch the template"
    return True, ""


def _c5_second(s: dict) -> tuple[bool, str]:
    if not _c5_first(s)[0]:
        return False, "get the first commit deployed first"
    jobs = [j for j in w.ok_jobs(s, 1, check=False) if j.get("updated_on_launch")]
    revs = {j.get("project_revision") for j in jobs}
    head = _head(s)
    if head == C5_NEW_REV or head not in revs:
        return False, "commit another change to deploy.yml in the repository and launch the template WITHOUT syncing the project: the job must pick up the new commit by itself"
    import re
    repo = awx_ops.find_repo(s, w.INFRA_URL)
    m = re.search(r"version=([0-9.]+)", repo["branches"]["main"]["files"].get("deploy.yml", ""))
    want = f"version={m.group(1)}\nlisten=8080\n" if m else None
    for n in ("web01", "web02"):
        if want is None or w.conf(s, n, "/etc/webapp/app.conf") != want:
            return False, f"{n} is not running the version in the repository head ({want!r})"
    return True, ""


LABS.register(
    "ans-awx-project-update-on-launch",
    title="Jobs Run a Stale Checkout: Update Revision on Launch",
    ticket="The webapp-playbooks repository has a newer deploy.yml (2.5.0) but 'Deploy webapp' keeps deploying 2.4.1: AWX runs the last SYNCED checkout. Make the project refresh itself when a "
           "job launches, deploy 2.5.0 without syncing by hand, then commit a further change and show a second launch picks it up on its own.",
    setup=_c5_setup,
    tasks=[
        ("flag", "Enable 'Update revision on job launch' on the project",
         "Projects > edit: update-on-launch fetches the branch head before every job that uses the project.", _c5_flag),
        ("first", "Launch Deploy webapp (no manual sync): it must deploy the new commit",
         "The job's project revision should be the repository head, 9c1d4aa.", _c5_first),
        ("second", "Commit another change, launch without syncing, and see the job use the new revision",
         "Edit deploy.yml in the project's Files panel (commit and push), then launch straight away.", _c5_second),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=_lim("Project updates are instant here; AWX queues a separate project update job before the job template run."),
)


# ───────────────────────────── ans-awx-inventory-source-project ─────────────────────────────

INV_INI = """[webservers]
web[01:03]

[dbservers]
db01

[webservers:vars]
web_port=8080
"""
REPORT_YML = """---
- name: Record the host list
  hosts: webservers
  become: true
  tasks:
    - name: Write the inventory name
      ansible.builtin.copy:
        content: "{{ inventory_hostname }} port {{ web_port }}\\n"
        dest: /etc/webapp/inventory.txt
        mode: "0644"
"""


def _c6_setup(state: dict) -> None:
    names = ("web01", "web02", "web03")
    nodes = _web(names)
    specs = [("web01", ["webservers"], {}), ("web02", ["webservers"], {}), ("web00-decom", ["webservers"], {})]
    world(state, files={"inventory/production.ini": INV_INI, "report.yml": REPORT_YML}, nodes=nodes, specs=specs, groups=GROUPS,
          jt={"name": "Report hosts", "playbook": "report.yml", "become": False},
          goal={"title": "Production inventory is out of step with the repository",
                "objective": "The inventory file in the repository lists web01 to web03 and db01 with web_port 8080. The Production inventory still has a decommissioned host and misses web03 and db01."})
    inv = state["inventories"][0]
    inv["source_list"] = [{"id": 1, "name": "repo-inventory", "project_id": 1, "source_path": "inventory/prod.ini", "status": "failed", "overwrite": False,
                           "overwrite_vars": False, "update_on_launch": False, "last_error": "ERROR! Specified inventory could not be found: inventory/prod.ini is not in project infra-playbooks"}]
    inv["sources"] = 1
    for h in state["hosts"]:
        if h["name"] in ("web01", "web02", "web00-decom"):
            h["source"] = "Sourced from Project (repo-inventory)"
            h["inventory_source"] = 1


def _c6_source(s: dict) -> tuple[bool, str]:
    inv = awx_ops.inventory_by(s, 1)
    src = next((x for x in inv.get("source_list") or [] if x.get("project_id") == 1), None)
    if src is None:
        return False, "the inventory has no source from the infra-playbooks project"
    if src.get("source_path") != "inventory/production.ini":
        return False, f"the source points at {src.get('source_path')}, which is not the inventory file in the repository"
    if not src.get("overwrite"):
        return False, "'Overwrite' is off, so hosts that left the file (the decommissioned one) are never removed"
    if src.get("status") != "successful":
        return False, f"the source has not synced successfully: {(src.get('last_error') or 'not synced').splitlines()[0]}"
    return True, ""


def _c6_inventory(s: dict) -> tuple[bool, str]:
    if not _c6_source(s)[0]:
        return False, "fix and sync the inventory source first"
    inv = awx_ops.inventory_by(s, 1)
    hosts = {h["name"]: h for h in s.get("hosts") or [] if h.get("inventory") == "Production"}
    if set(hosts) != {"web01", "web02", "web03", "db01"}:
        return False, f"the Production inventory holds {sorted(hosts)}, expected web01, web02, web03 and db01 exactly"
    if sorted(n for n, h in hosts.items() if "webservers" in (h.get("groups") or [])) != ["web01", "web02", "web03"]:
        return False, "webservers should contain web01, web02 and web03"
    if str((inv["groups"].get("webservers") or {}).get("vars", {}).get("web_port")) != "8080":
        return False, "the webservers group variable web_port=8080 from the file is missing"
    return True, ""


def _c6_job(s: dict) -> tuple[bool, str]:
    if not _c6_inventory(s)[0]:
        return False, "get the inventory right first"
    src = awx_ops.inventory_by(s, 1)["source_list"][0]
    if not src.get("update_on_launch"):
        return False, "enable 'Update on launch' on the inventory source so jobs always see the repository's hosts"
    j, why = latest_apply(s)
    if j is None:
        return False, why
    if set(j.get("hosts") or []) != {"web01", "web02", "web03"}:
        return False, f"the latest run targeted {sorted(j.get('hosts') or [])}, expected the three web hosts"
    for n in ("web01", "web02", "web03"):
        if w.conf(s, n, "/etc/webapp/inventory.txt") != f"{n} port 8080\n":
            return False, f"{n} did not record its port from the inventory variable"
    return True, ""


LABS.register(
    "ans-awx-inventory-source-project",
    title="Inventory Source From a Project: Wrong Path, No Overwrite",
    ticket="Production should mirror inventory/production.ini in the repository (web01 to web03, db01, web_port 8080 on webservers). Its 'repo-inventory' source points at a file that "
           "does not exist and never removes hosts, so the decommissioned web00-decom is still there and web03 and db01 are missing. Fix the source, sync, and run 'Report hosts'.",
    setup=_c6_setup,
    tasks=[
        ("source", "Fix the inventory source: the real file, overwrite on, and a successful sync",
         "Inventories > Production > Sources: the path is relative to the project root. Overwrite removes hosts that vanished from the file.", _c6_source),
        ("inventory", "Check the result: exactly web01, web02, web03 and db01, grouped, with web_port from the file",
         "Hosts and group variables come from the file when the source syncs.", _c6_inventory),
        ("job", "Turn on update-on-launch for the source and run Report hosts: three hosts record their port",
         "Update on launch re-syncs the source before each job that uses the inventory.", _c6_job),
    ],
    constraints=[lambda s: w.untouched(s, ["db01"])],
    limitations=_lim("Only 'sourced from a project' inventory files (INI or YAML) are modelled, not cloud or script sources."),
)
