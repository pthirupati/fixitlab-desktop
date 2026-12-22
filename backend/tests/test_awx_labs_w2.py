"""Second-generation graded Ansible / AWX labs (22 labs): each is graded on controller state, node state and job history; the untouched lab fails,
the documented fix passes (and no strict prefix of it does), cheats fail, no other lab's fix passes it, and every control a fix uses has a caller
in the AWX console."""

import json
import pathlib
import uuid
from unittest.mock import MagicMock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.vmware_sim import awx_engine as ae
from apps.vmware_sim import awx_labs_ctl2 as C2
from apps.vmware_sim import awx_labs_play2 as P2
from apps.vmware_sim import awx_labs_play3 as P3
from apps.vmware_sim import awx_ops
from apps.vmware_sim.awx_labs import LABS
from tests import AuthMixin, ScenarioMixin

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "awx-labs-w2"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
LAUNCH = ("launch_template", {"template_id": 1})
SETTLE = ("settle", {})


def commit(path, text):
    return [("project_commit_file", {"project_id": 1, "path": path, "content": text}), ("sync_project", {"project_id": 1})]


FIX = {}
FIX["ans-inventory-group-children-precedence"]=[("host_save",{"host_id":"h2","variables":"{}"}),("group_save",{"inventory_id":1,"name":"webservers","children":["web_prod","web_canary"]}),LAUNCH,SETTLE]
FIX["ans-role-vars-vs-defaults"]=commit("roles/webapp_cfg/vars/main.yml","---\n# nothing here: group_vars decide\n")+[LAUNCH,SETTLE]
FIX["ans-handlers-flush-before-smoke-test"]=commit("move_port.yml",P2.R3_PLAY.replace('''        mode: "0644"
      notify: Restart webapp
''','''        mode: "0644"
      notify: Restart webapp

    - ansible.builtin.meta: flush_handlers
'''))+[LAUNCH,SETTLE]
FIX["ans-template-jinja-loop-render"]=commit("templates/haproxy.cfg.j2",P2.R4_J2.replace("app_server ","app_servers ").replace("s.address","s.addr").replace("{{ ' backup' if s.backup }}","{{ ' backup' if s.backup | default(false) else '' }}"))+[LAUNCH,SETTLE]
FIX["ans-galaxy-role-requirements"]=commit("roles/requirements.yml","---\n- name: fixitlab.chrony\n  version: 1.2.0\n")+[LAUNCH,SETTLE]
FIX["ans-galaxy-collection-missing"]=commit("collections/requirements.yml","---\ncollections:\n  - name: community.general\n    version: 8.6.0\n")+[LAUNCH,SETTLE]
FIX["ans-vault-two-vault-ids"]=[("template_save",{"template_id":1,"vault_credential_ids":[4,5]}),LAUNCH,SETTLE]
FIX["ans-become-user-scope"]=commit("deploy.yml",P2.R8_PLAY.replace("  become_user: appsvc\n","").replace("      ansible.builtin.command: touch /home/appsvc/warm.done\n","      ansible.builtin.command: touch /home/appsvc/warm.done\n      become: true\n      become_user: appsvc\n"))+[LAUNCH,SETTLE,LAUNCH,SETTLE]
FIX["ans-block-rescue-rollback"]=commit("nginx_rollout.yml",P3.R9_PLAY+'''
      rescue:
        - name: Roll back to the previous configuration
          ansible.builtin.copy:
            src: /etc/nginx/nginx.conf.bak
            dest: /etc/nginx/nginx.conf
            remote_src: true

        - name: Say what happened
          ansible.builtin.debug:
            msg: "rolled back {{ inventory_hostname }}: {{ ansible_failed_result.msg }}"
''')+[LAUNCH,SETTLE]
FIX["ans-loop-when-users"]=commit("accounts.yml",P3.R10_PLAY.replace("users_list","team_users").replace('item.admin == "true"',"item.admin | bool"))+[LAUNCH,SETTLE,LAUNCH,SETTLE]
FIX["ans-serial-rolling-health-gate"]=commit("rollout.yml",P3.R11_PLAY.replace("  become: true\n  tasks:","  become: true\n  serial: 1\n  tasks:",1))+[("template_save",{"template_id":1,"job_type":"check"}),LAUNCH,SETTLE,("template_save",{"template_id":1,"job_type":"run"}),LAUNCH,SETTLE]
FIX["ans-delegate-lb-drain"]=commit("rolling.yml",P3.R12_PLAY.replace("events.log\n","events.log\n      delegate_to: lb01\n"))+[LAUNCH,SETTLE]
FIX["ans-facts-custom-fact-sizing"]=commit("size.yml",P3.R13_PLAY.replace("  gather_facts: false\n",""))+commit("templates/app.conf.j2",P3.R13_J2.replace("ansible_local.tier.role","ansible_local.tier.general.role"))+[LAUNCH,SETTLE]
FIX["ans-failed-when-grep-gate"]=commit("banner.yml",P3.R14_PLAY.replace("      register: banner_check\n","      register: banner_check\n      failed_when: banner_check.rc > 1\n      changed_when: false\n"))+[LAUNCH,SETTLE,LAUNCH,SETTLE]
FIX["ans-any-errors-fatal-preflight"]=commit("upgrade.yml",P3.R15_PLAY.replace("  become: true\n  tasks:","  become: true\n  any_errors_fatal: true\n  tasks:",1))+[LAUNCH,SETTLE]
FIX["ans-terminal-check-diff-fix-drift"]=[("cli",{"command":"ansible-playbook baseline_sshd.yml --check --diff -l web02"}),("cli",{"command":"ansible-playbook baseline_sshd.yml -l web02"}),("cli",{"command":"ansible-playbook baseline_sshd.yml -l web02"})]
FIX["ans-awx-workflow-rollback"]=[("workflow_save",{"workflow_id":501,"name":"Release pipeline","nodes":[
  {"id":"deploy","template_id":1,"success":["smoke"]},{"id":"smoke","template_id":2,"failure":["rollback"]},{"id":"rollback","template_id":3}]}),("workflow_launch",{"workflow_id":501}),SETTLE]
FIX["ans-awx-notification-on-failure"]=[("notification_save",{"notification_id":1,"name":"Slack ops","type":"slack","config":{"token":"lab-bot-token","channels":["#ops-alerts"]}}),
  ("notification_save",{"name":"Oncall email","type":"email","config":{"host":"smtp.fixitlab.local","sender":"awx@fixitlab.local","recipients":["oncall@fixitlab.local"]}}),
  ("template_notifications",{"template_id":1,"error":[1],"success":[2]}),LAUNCH,SETTLE,
  ("template_save",{"template_id":1,"extra_vars":"backup_target: /var/backups"}),LAUNCH,SETTLE]
FIX["ans-awx-schedule-nightly"]=[("schedule_save",{"schedule_id":1,"rrule":"DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=1","enabled":True,"extra_data":'{"patch_window": "nightly"}'}),
  ("template_save",{"template_id":1,"ask_variables_on_launch":True}),("clock_advance",{"days":3}),SETTLE]
FIX["ans-awx-rbac-execute-only"]=[("role_revoke",{"assignment_id":3}),("role_grant",{"principal_type":"team","principal":"Web Operators","resource_type":"job_template","resource_id":1,"role":"execute"}),
  ("role_revoke",{"assignment_id":4}),("team_member",{"team":"Web Operators","username":"carol","remove":True}),("team_member",{"team":"Auditors","username":"carol"}),
  ("role_grant",{"principal_type":"team","principal":"Auditors","resource_type":"job_template","resource_id":1,"role":"read"}),
  ("role_grant",{"principal_type":"team","principal":"Auditors","resource_type":"job_template","resource_id":2,"role":"read"}),("launch_as",{"as_user":"bob","template_id":1}),SETTLE]
FIX["ans-awx-project-update-on-launch"]=[("project_update",{"project_id":1,"scm_update_on_launch":True}),LAUNCH,SETTLE,
  ("project_commit_file",{"project_id":1,"path":"deploy.yml","content":C2.DEPLOY_V1.format(ver="2.5.1")}),LAUNCH,SETTLE]
FIX["ans-awx-inventory-source-project"]=[("source_save",{"inventory_id":1,"source_id":1,"source_path":"inventory/production.ini","overwrite":True,"update_on_launch":True}),
  ("source_sync",{"inventory_id":1,"source_id":1}),LAUNCH,SETTLE]
SLUGS = sorted(FIX)
OLD_TEN = ["ans-project-sync-scm", "ans-inventory-limit-empty", "ans-jt-launch-prereqs", "ans-play-undefined-var-args", "ans-yaml-indent-handler",
           "ans-idempotent-second-run", "ans-vault-decrypt-fail", "ans-check-diff-then-apply", "ans-tags-limit-canary", "ans-survey-extra-vars-precedence"]


@override_settings(CACHES=LOCMEM_CACHE)
class AwxLabW2Tests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ae.get_state(sid, slug)
        ae.apply_action(sid, "login", {})
        return sid

    def act(self, sid, action, payload=None, ok=True):
        if action == "settle":
            entry = ae._load(sid)
            awx_ops.settle(entry["state"])
            ae._save(sid, entry)
            return {"ok": True}
        res = ae.apply_action(sid, action, payload or {})
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def steps(self, sid, steps, ok=True):
        for action, payload in steps:
            self.act(sid, action, payload, ok=ok)

    def verdict(self, sid, slug):
        return ae.validate_awx_lab(sid, slug)

    def done(self, sid, slug):
        return [t["done"] for t in ae.lab_task_results(sid, slug)]

    def state(self, sid):
        return ae._load(sid)["state"]

    # (a) registration and the untouched lab
    def test_all_twenty_two_labs_are_registered_with_constraints_limitations_and_three_tasks(self):
        self.assertEqual(len(SLUGS), 22)
        for slug in SLUGS + OLD_TEN:
            self.assertIn(slug, LABS.labs)
        for slug in SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(all(t[1] and t[2] for t in lab["tasks"]), slug)

    def test_untouched_fails_with_a_reason_and_the_last_task_is_not_done(self):
        reasons = {}
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.verdict(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                reasons[slug] = why
                done = self.done(sid, slug)
                self.assertFalse(done[-1])
                self.assertFalse(all(done))
        self.assertEqual(len(set(reasons.values())), len(SLUGS))      # the probe tells every lab apart

    # (b) the documented fix passes and no strict prefix of it does
    def test_documented_fix_passes_and_no_prefix_does(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                for i, (action, payload) in enumerate(FIX[slug]):
                    if action != "settle":
                        self.assertFalse(self.verdict(sid, slug)[0], f"passed before step {i}: {action}")
                    self.act(sid, action, payload)
                ok, why = self.verdict(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(self.done(sid, slug)))

    # (c) no other lab's fix passes this lab (the actions that do not apply are refused, the ones that do apply change nothing useful)
    def test_other_labs_fixes_do_not_pass(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    for action, payload in FIX[other]:
                        self.act(sid, action, payload, ok=False)
                    self.assertFalse(self.verdict(sid, slug)[0])

    # (d) one-click tools stay refused
    def test_one_click_tools_refused(self):
        for slug in SLUGS:
            sid = self.start(slug)
            for action in ("attach_credential", "install_awx", "edit_playbook", "edit_requirements"):
                self.assertFalse(self.act(sid, action, {"playbook": "x.yml", "content": "- hosts: all\n", "project_id": 1}, ok=False)["ok"], (slug, action))
            self.assertFalse(self.verdict(sid, slug)[0])

    # (e) cheats and collateral damage
    def test_overriding_with_extra_vars_does_not_fix_precedence_labs(self):
        sid = self.start("ans-role-vars-vs-defaults")
        self.steps(sid, [("template_save", {"template_id": 1, "extra_vars": "webapp_workers: 6"}), LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-role-vars-vs-defaults")[0])
        sid = self.start("ans-inventory-group-children-precedence")
        self.steps(sid, [*FIX["ans-inventory-group-children-precedence"][:3], ("template_save", {"template_id": 1, "extra_vars": "web_port: 8080"})])
        self.assertFalse(self.verdict(sid, "ans-inventory-group-children-precedence")[0])

    def test_hiding_failures_does_not_pass(self):
        sid = self.start("ans-handlers-flush-before-smoke-test")
        self.steps(sid, commit("move_port.yml", P2.R3_PLAY.replace("        status_code: 200\n", "        status_code: 200\n      ignore_errors: true\n")) + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-handlers-flush-before-smoke-test")[0])
        sid = self.start("ans-failed-when-grep-gate")
        cheat = P3.R14_PLAY.replace("      register: banner_check\n", "      register: banner_check\n      failed_when: false\n      changed_when: false\n")
        self.steps(sid, commit("banner.yml", cheat) + [LAUNCH, SETTLE, LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-failed-when-grep-gate")[0])

    def test_vendoring_a_role_or_dropping_the_module_is_not_a_fix(self):
        sid = self.start("ans-galaxy-role-requirements")
        self.steps(sid, commit("roles/requirements.yml", "---\n[]\n") + commit("roles/fixitlab.chrony/tasks/main.yml", "---\n- debug: {msg: vendored}\n") + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-galaxy-role-requirements")[0])
        sid = self.start("ans-galaxy-collection-missing")
        self.steps(sid, commit("site.yml", "---\n- hosts: webservers\n  become: true\n  tasks:\n    - ansible.posix.sysctl: {name: vm.swappiness, value: '10'}\n") + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-galaxy-collection-missing")[0])

    def test_committing_plaintext_secrets_fails_the_vault_lab(self):
        from apps.vmware_sim import awx_labs_play as play
        sid = self.start("ans-vault-two-vault-ids")
        self.steps(sid, FIX["ans-vault-two-vault-ids"])
        self.assertTrue(self.verdict(sid, "ans-vault-two-vault-ids")[0])
        self.act(sid, "project_commit_file", {"project_id": 1, "path": "secrets/prod.yml", "content": f"db_password: {play.DB_SECRET}\n"})
        self.assertFalse(self.verdict(sid, "ans-vault-two-vault-ids")[0])

    def test_running_everything_as_root_leaves_the_warmup_file_owned_by_root(self):
        sid = self.start("ans-become-user-scope")
        self.steps(sid, commit("deploy.yml", P2.R8_PLAY.replace("  become_user: appsvc\n", "")) + [LAUNCH, SETTLE, LAUNCH, SETTLE])
        ok, why = self.verdict(sid, "ans-become-user-scope")
        self.assertFalse(ok)
        self.assertIn("owned by root", why)

    def test_editing_the_bad_host_vars_is_not_a_rollback(self):
        sid = self.start("ans-block-rescue-rollback")
        self.steps(sid, commit("host_vars/web02.yml", 'nginx_extra: "gzip on;"\n') + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-block-rescue-rollback")[0])

    def test_serial_one_still_needs_a_contained_run_and_wide_batches_do_not_count(self):
        sid = self.start("ans-serial-rolling-health-gate")
        self.steps(sid, commit("rollout.yml", P3.R11_PLAY.replace("  become: true\n  tasks:", "  become: true\n  serial: '100%'\n  tasks:", 1)) + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-serial-rolling-health-gate")[0])

    def test_delegating_to_localhost_is_not_the_load_balancer(self):
        sid = self.start("ans-delegate-lb-drain")
        self.steps(sid, commit("rolling.yml", P3.R12_PLAY.replace("events.log\n", "events.log\n      delegate_to: localhost\n")) + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-delegate-lb-drain")[0])

    def test_a_skipped_preflight_or_wrong_failure_scope_does_not_pass(self):
        sid = self.start("ans-any-errors-fatal-preflight")
        self.steps(sid, commit("upgrade.yml", P3.R15_PLAY.replace("  become: true\n  tasks:", "  become: true\n  any_errors_fatal: false\n  tasks:", 1)) + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, "ans-any-errors-fatal-preflight")[0])

    def test_terminal_lab_needs_the_preview_and_a_limited_apply(self):
        slug = "ans-terminal-check-diff-fix-drift"
        sid = self.start(slug)
        self.act(sid, "cli", {"command": "ansible-playbook baseline_sshd.yml"})          # no preview, touches everyone
        ok, why = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.act(sid, "cli", {"command": "ansible-playbook baseline_sshd.yml --check --diff -l web02"})
        self.act(sid, "cli", {"command": "ansible-playbook baseline_sshd.yml"})
        self.assertFalse(self.verdict(sid, slug)[0])      # the unlimited real run breaks the scope constraint for good

    def test_workflow_rollback_wired_on_success_is_refused_by_the_grader(self):
        slug = "ans-awx-workflow-rollback"
        sid = self.start(slug)
        self.act(sid, "workflow_save", {"workflow_id": 501, "name": "Release pipeline", "nodes": [
            {"id": "deploy", "template_id": 1, "success": ["smoke"]}, {"id": "smoke", "template_id": 2, "success": ["rollback"]}, {"id": "rollback", "template_id": 3}]})
        self.assertFalse(self.verdict(sid, slug)[0])
        self.act(sid, "workflow_save", {"workflow_id": 501, "name": "Release pipeline", "nodes": [
            {"id": "deploy", "template_id": 1, "success": ["smoke"]}, {"id": "smoke", "template_id": 2, "failure": ["rollback"], "always": ["rollback"]}, {"id": "rollback", "template_id": 3}]})
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_notification_on_both_events_or_with_a_bad_channel_is_not_enough(self):
        slug = "ans-awx-notification-on-failure"
        sid = self.start(slug)
        self.act(sid, "notification_save", {"notification_id": 1, "name": "Slack ops", "type": "slack", "config": {"token": "lab-bot-token", "channels": ["#ops-alerts"]}})
        self.act(sid, "template_notifications", {"template_id": 1, "error": [1], "success": [1]})
        self.assertFalse(self.done(sid, slug)[0])
        self.act(sid, "template_notifications", {"template_id": 1, "error": [1], "success": []})
        self.assertTrue(self.done(sid, slug)[0])
        self.act(sid, "notification_save", {"notification_id": 1, "config": {"channels": ["ops-alerts"]}})
        self.assertFalse(self.done(sid, slug)[0])
        self.assertFalse(self.act(sid, "notification_test", {"notification_id": 1}, ok=False)["ok"])

    def test_schedule_with_a_bad_rule_is_refused_and_a_weekly_rule_is_not_nightly(self):
        slug = "ans-awx-schedule-nightly"
        sid = self.start(slug)
        for bad in ("FREQ=DAILY", "DTSTART:20261026T020000Z", "DTSTART:20261026T020000Z RRULE:FREQ=SECONDLY"):
            self.assertFalse(self.act(sid, "schedule_save", {"schedule_id": 1, "rrule": bad}, ok=False)["ok"], bad)
        self.act(sid, "schedule_save", {"schedule_id": 1, "rrule": "DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=2", "enabled": True})
        self.assertFalse(self.done(sid, slug)[0])
        self.act(sid, "schedule_save", {"schedule_id": 1, "rrule": "DTSTART:20261026T030000Z RRULE:FREQ=DAILY;INTERVAL=1", "enabled": True})
        self.assertFalse(self.done(sid, slug)[0])

    def test_schedule_variables_are_dropped_unless_the_template_prompts(self):
        slug = "ans-awx-schedule-nightly"
        sid = self.start(slug)
        self.act(sid, "schedule_save", {"schedule_id": 1, "rrule": "DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=1", "enabled": True, "extra_data": '{"patch_window": "nightly"}'})
        self.act(sid, "clock_advance", {"days": 2})
        self.act(sid, "settle")
        jobs = awx_ops.jobs_of(self.state(sid), 1)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["ignored_fields"], ["extra_vars"])
        self.assertEqual(self.state(sid)["nodes"]["web01"]["files"]["/etc/patch.window"]["content"], "unset\n")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_rbac_bob_admin_or_carol_in_operators_fail(self):
        slug = "ans-awx-rbac-execute-only"
        sid = self.start(slug)
        self.act(sid, "role_grant", {"principal_type": "team", "principal": "Web Operators", "resource_type": "job_template", "resource_id": 1, "role": "admin"})
        self.assertFalse(self.done(sid, slug)[0])             # admin lets bob edit
        sid = self.start(slug)
        self.act(sid, "role_grant", {"principal_type": "team", "principal": "Web Operators", "resource_type": "job_template", "resource_id": 1, "role": "execute"})
        self.assertTrue(self.done(sid, slug)[0])
        self.assertFalse(self.done(sid, slug)[1])             # carol would inherit execute, bob keeps admin on the patch
        self.assertTrue(self.act(sid, "launch_as", {"as_user": "carol", "template_id": 1}, ok=False)["ok"])   # the unintended inheritance, made visible
        self.steps(sid, FIX[slug][:4])
        res = self.act(sid, "launch_as", {"as_user": "bob", "template_id": 2}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("permission", res["error"])
        self.assertEqual(awx_ops.jobs_of(self.state(sid), 2), [])

    def test_update_on_launch_needs_two_distinct_commits(self):
        slug = "ans-awx-project-update-on-launch"
        sid = self.start(slug)
        self.steps(sid, FIX[slug][:3])
        self.assertEqual(self.done(sid, slug), [True, True, False])

    def test_inventory_source_without_overwrite_keeps_the_decommissioned_host(self):
        slug = "ans-awx-inventory-source-project"
        sid = self.start(slug)
        self.act(sid, "source_save", {"inventory_id": 1, "source_id": 1, "source_path": "inventory/production.ini"})
        self.act(sid, "source_sync", {"inventory_id": 1, "source_id": 1})
        names = {h["name"] for h in self.state(sid)["hosts"]}
        self.assertIn("web00-decom", names)
        self.assertEqual(self.done(sid, slug), [False, False, False])
        bad = self.act(sid, "source_save", {"inventory_id": 1, "source_id": 1, "source_path": "inventory/missing.ini"})
        res = self.act(sid, "source_sync", {"inventory_id": 1, "source_id": 1}, ok=False)
        self.assertTrue(bad["ok"])
        self.assertFalse(res["ok"])
        self.assertIn("could not be found", res["error"])

    # (f) every fix action has a caller in the frontend
    def test_every_fix_action_has_a_frontend_caller(self):
        actions = {a for steps in FIX.values() for a, _ in steps if a != "settle"}
        src = "\n".join(p.read_text() for p in list((FRONTEND / "api").glob("awx*.js")) + list((FRONTEND / "components" / "awx").glob("*.jsx"))
                        if ".test." not in p.name)
        for action in sorted(actions):
            self.assertTrue(f"'{action}'" in src or f'"{action}"' in src, f"no frontend caller for {action}")

    def test_api_state_never_carries_secrets_pristine_fleet_or_cli_internals(self):
        sid = self.start("ans-awx-notification-on-failure")
        self.act(sid, "notification_save", {"notification_id": 1, "config": {"token": "lab-bot-token", "channels": ["#ops-alerts"]}})
        blob = json.dumps(ae.get_state(sid, "ans-awx-notification-on-failure"))
        for secret in ("lab-bot-token", '"pristine"', '"scm_remote"', '"nodes": {', '"cli_runs"', '"secrets"'):
            self.assertNotIn(secret, blob)
        self.assertIn("$encrypted$", blob)
        sid = self.start("ans-vault-two-vault-ids")
        blob = json.dumps(ae.get_state(sid, "ans-vault-two-vault-ids"))
        for secret in ("fx-vault", "fx-db", "fx-smtp"):
            self.assertNotIn(secret, blob)


class AwxLabW2DispatchTests(TestCase, AuthMixin, ScenarioMixin):
    """The new labs reach the AWX grader through the production dispatcher, fail with no work and pass after their own fix."""

    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        from apps.labs.models import LabSession
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
        tech = self.create_tech(name=f"Ansible {slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="ansible-awx", lab_mode="simulation", validation_script="#!/usr/bin/env bash\nexit 0\n")
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_a_sample_of_labs_grades_through_the_dispatcher(self):
        for slug in ("ans-serial-rolling-health-gate", "ans-awx-workflow-rollback", "ans-terminal-check-diff-fix-drift", "ans-awx-rbac-execute-only"):
            with self.subTest(slug=slug):
                prov, rid, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(rid, "#!/usr/bin/env bash\nexit 0\n", slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    results = prov.task_results(rid, slug)
                    self.assertTrue(results and len(results) >= 3)
                    ae.get_state(sid, slug)
                    ae.apply_action(sid, "login", {})
                    for action, payload in FIX[slug]:
                        if action == "settle":
                            entry = ae._load(sid)
                            awx_ops.settle(entry["state"])
                            ae._save(sid, entry)
                        else:
                            self.assertTrue(ae.apply_action(sid, action, payload).get("ok"), (slug, action))
                    passed, msg = prov.run_validation(rid, "#!/usr/bin/env bash\nexit 0\n", slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(prov.validate_task(rid, slug, results[-1]["id"])[0])
                finally:
                    prov.terminate(rid)
                    ae.drop_session(sid)
