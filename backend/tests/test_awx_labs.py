"""Graded Ansible / AWX labs: each is graded on controller state, node state and job history, cannot be passed by a shortcut or by
another lab's fix, and every control its fix uses has a caller in the AWX console."""

import json
import pathlib
import uuid
from unittest.mock import MagicMock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.vmware_sim import awx_engine as ae
from apps.vmware_sim import awx_labs_ctl as ctl
from apps.vmware_sim import awx_labs_play as play
from apps.vmware_sim import awx_ops
from apps.vmware_sim.awx_labs import LABS
from tests import AuthMixin, ScenarioMixin

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "awx-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

SYNC, INV, JT, DIAG, YAML, IDEM, VAULT, CHECK, TAGS, SURVEY = (
    "ans-project-sync-scm", "ans-inventory-limit-empty", "ans-jt-launch-prereqs", "ans-play-undefined-var-args", "ans-yaml-indent-handler",
    "ans-idempotent-second-run", "ans-vault-decrypt-fail", "ans-check-diff-then-apply", "ans-tags-limit-canary", "ans-survey-extra-vars-precedence")
SLUGS = [SYNC, INV, JT, DIAG, YAML, IDEM, VAULT, CHECK, TAGS, SURVEY]


def commit(path, text):
    return [("project_commit_file", {"project_id": 1, "path": path, "content": text}), ("sync_project", {"project_id": 1})]


LAUNCH = ("launch_template", {"template_id": 1})
SETTLE = ("settle", {})

IDEM_FIXED = """---
- name: Baseline for the web tier
  hosts: webservers
  become: true
  tasks:
    - name: Create the metrics account
      ansible.builtin.user:
        name: svc-metrics
        system: true
        shell: /sbin/nologin

    - name: Set the login banner
      ansible.builtin.copy:
        content: "Authorized use only\\n"
        dest: /etc/issue.net
        mode: "0644"

    - name: Initialise the metrics store
      ansible.builtin.command: touch /var/lib/metrics.init
      args:
        creates: /var/lib/metrics.init

    - name: Make sure chronyd is running
      ansible.builtin.service:
        name: chronyd
        state: started
        enabled: true
"""
DIAG_FIXED = (play.WEBAPP_YML.replace("app_listn_port", "app_listen_port").replace("state: start\n", "state: started\n")
              .replace('"redhat"', '"RedHat"'))
YAML_FIXED = (play.NGINX_TUNING_YML.replace("        name: nginx\n          state: started", "        name: nginx\n        state: started")
              .replace("notify: restart nginx", "notify: Restart nginx"))
YAML_FIXED_RESTART = YAML_FIXED.replace("  handlers:", "    - name: Restart nginx to pick up the file\n      ansible.builtin.service:\n"
                                        "        name: nginx\n        state: restarted\n\n  handlers:")
VAULT_FIXED = play.APP_CONFIG_YML.replace("        var: db_password\n", "        var: db_password\n      no_log: true\n")
SURVEY_SPEC = {"name": "Release", "description": "", "spec": [
    {"question_name": "Version", "variable": "app_version", "type": "text", "required": True, "default": ""},
    {"question_name": "Replicas", "variable": "replicas", "type": "integer", "required": True, "default": 2, "min": 1, "max": 4}]}

FIX = {
    SYNC: [("project_update", {"project_id": 1, "scm_url": "https://git.fixitlab.local/platform/webapp-playbooks.git", "scm_branch": "main",
                               "scm_credential_id": 2}), ("sync_project", {"project_id": 1}), LAUNCH, SETTLE],
    INV: [("template_save", {"template_id": 1, "limit": ""}), ("group_save", {"inventory_id": 1, "name": "webservers"}),
          ("host_save", {"host_id": "h1", "groups": ["webservers"]}), ("host_save", {"host_id": "h2", "groups": ["webservers"]}),
          ("host_save", {"host_id": "h3", "groups": ["webservers"], "variables": "{}"}), LAUNCH, SETTLE],
    JT: [("template_save", {"name": "Harden SSH", "project_id": 1, "playbook": "harden_ssh.yml", "inventory_id": 1, "credential_id": 4,
                            "become_enabled": True}), LAUNCH, SETTLE],
    DIAG: commit("webapp.yml", DIAG_FIXED) + [LAUNCH, SETTLE],
    YAML: commit("nginx_tuning.yml", YAML_FIXED_RESTART) + [LAUNCH, SETTLE],
    IDEM: commit("baseline.yml", IDEM_FIXED) + [LAUNCH, SETTLE, LAUNCH, SETTLE],
    VAULT: [("template_save", {"template_id": 1, "vault_credential_ids": [3, 4]})] + commit("app_config.yml", VAULT_FIXED) + [LAUNCH, SETTLE],
    CHECK: [("template_save", {"template_id": 1, "job_type": "check", "diff_mode": True}), LAUNCH, SETTLE,
            ("template_save", {"template_id": 1, "job_type": "run", "diff_mode": False}), LAUNCH, SETTLE, LAUNCH, SETTLE],
    TAGS: [("template_save", {"template_id": 1, "limit": "canary", "job_tags": "config"}), LAUNCH, SETTLE,
           ("template_save", {"template_id": 1, "limit": "webservers:!canary"}), LAUNCH, SETTLE],
    SURVEY: [("template_save", {"template_id": 1, "survey_enabled": True, "survey_spec": SURVEY_SPEC}),
             ("launch_template", {"template_id": 1, "survey": {"app_version": "2.4.1", "replicas": 3}}), SETTLE],
}


@override_settings(CACHES=LOCMEM_CACHE)
class AwxLabTests(SimpleTestCase):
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

    def run_steps(self, sid, steps, ok=True):
        for action, payload in steps:
            self.act(sid, action, payload, ok=ok)

    def tasks(self, sid, slug):
        return ae.lab_task_results(sid, slug)

    def done(self, sid, slug):
        return [t["done"] for t in self.tasks(sid, slug)]

    def verdict(self, sid, slug):
        return ae.validate_awx_lab(sid, slug)

    def state(self, sid):
        return ae._load(sid)["state"]

    # (a) untouched
    def test_untouched_fails_with_reason(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.verdict(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                done = self.done(sid, slug)
                self.assertGreaterEqual(len(done), 3)
                self.assertFalse(done[-1])
                self.assertFalse(all(done))

    def test_registered_with_constraint_and_limitations(self):
        self.assertTrue(set(SLUGS) <= set(LABS.labs))     # the second generation lives in tests.test_awx_labs_w2
        for slug in SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)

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

    # (c) partial fixes
    def test_partial_fixes_flip_individual_tasks(self):
        sid = self.start(SYNC)
        self.act(sid, "project_update", {"project_id": 1, "scm_url": "https://git.fixitlab.local/platform/webapp-playbooks.git"})
        self.assertEqual(self.done(sid, SYNC), [True, False, False, False])
        self.act(sid, "project_update", {"project_id": 1, "scm_branch": "main", "scm_credential_id": 3})
        self.assertFalse(self.act(sid, "sync_project", {"project_id": 1}, ok=False)["ok"])   # the revoked token is refused
        self.assertEqual(self.done(sid, SYNC), [True, False, False, False])
        self.act(sid, "project_update", {"project_id": 1, "scm_credential_id": 2})
        self.act(sid, "project_update", {"project_id": 1, "scm_branch": "develop"})
        self.act(sid, "sync_project", {"project_id": 1})   # develop syncs, but it is not main
        self.assertEqual(self.done(sid, SYNC), [True, False, False, False])

        sid = self.start(INV)
        self.act(sid, "template_save", {"template_id": 1, "limit": ""})
        self.assertEqual(self.done(sid, INV), [True, False, False, False])
        self.act(sid, "host_save", {"host_id": "h3", "variables": "{}"})
        self.assertEqual(self.done(sid, INV), [True, False, True, False])

        sid = self.start(JT)
        self.act(sid, "template_save", {"name": "Harden SSH", "project_id": 1, "playbook": "harden_ssh.yml", "inventory_id": 1})
        self.assertEqual(self.done(sid, JT), [True, False, False, False])
        self.act(sid, "template_save", {"template_id": 1, "credential_id": 3})
        self.assertEqual(self.done(sid, JT), [True, True, False, False])
        self.act(sid, "template_save", {"template_id": 1, "become_enabled": True})
        self.assertEqual(self.done(sid, JT), [True, True, False, False])   # svc-deploy has no sudo password
        self.act(sid, "template_save", {"template_id": 1, "credential_id": 5})   # wrong sudo password
        self.assertFalse(self.done(sid, JT)[2])

    def test_a_launch_is_refused_without_the_fields_awx_requires(self):
        sid = self.start(JT)
        self.act(sid, "template_save", {"name": "Harden SSH", "project_id": 1, "playbook": "harden_ssh.yml"})
        res = self.act(sid, "launch_template", {"template_id": 1}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("inventory", res["error"])
        self.assertEqual(self.state(sid)["jobs"], [])

    def test_the_template_form_always_sends_an_empty_survey_spec_and_it_is_accepted(self):
        sid = self.start(SURVEY)
        res = self.act(sid, "template_save", {"template_id": 1, "name": "Release version", "survey_enabled": False, "survey_spec": {}, "limit": ""})
        self.assertTrue(res["ok"])
        res = self.act(sid, "template_save", {"template_id": 1, "survey_spec": {"spec": [{"variable": "1bad", "type": "text"}]}}, ok=False)
        self.assertFalse(res["ok"])

    def test_survey_validation_refuses_bad_answers(self):
        sid = self.start(SURVEY)
        self.act(sid, "template_save", {"template_id": 1, "survey_enabled": True, "survey_spec": SURVEY_SPEC})
        for answers in ({"replicas": 3}, {"app_version": "2.4.1", "replicas": 9}, {"app_version": "2.4.1", "replicas": "x"}):
            res = self.act(sid, "launch_template", {"template_id": 1, "survey": answers}, ok=False)
            self.assertFalse(res["ok"], answers)
        self.assertEqual(self.state(sid)["jobs"], [])

    def test_prompts_are_ignored_unless_the_template_allows_them(self):
        sid = self.start(TAGS)
        res = self.act(sid, "launch_template", {"template_id": 1, "limit": "canary", "job_tags": "config"})
        self.assertEqual(sorted(res["ignored_fields"]), ["job_tags", "limit"])

    # (d) one-click tools refused
    def test_one_click_tools_refused(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                before = json.dumps(self.state(sid).get("broken"), sort_keys=True)
                for action in ("attach_credential", "install_awx", "edit_playbook", "edit_requirements"):
                    res = self.act(sid, action, {"playbook": "x.yml", "content": "- hosts: all\n", "project_id": 1}, ok=False)
                    self.assertFalse(res["ok"], action)
                self.assertFalse(self.verdict(sid, slug)[0])
                self.assertEqual(before, json.dumps(self.state(sid).get("broken"), sort_keys=True))

    # (e) collateral damage and cheats fail even after the full fix
    def test_collateral_and_cheats_fail(self):
        # inventory: adding the database host to webservers
        sid = self.start(INV)
        self.run_steps(sid, FIX[INV])
        self.assertTrue(self.verdict(sid, INV)[0])
        self.act(sid, "host_save", {"host_id": "h4", "groups": ["dbservers", "webservers"]})
        ok, why = self.verdict(sid, INV)
        self.assertFalse(ok)

        # sync lab: the public mirror syncs but is the wrong source
        sid = self.start(SYNC)
        self.act(sid, "project_update", {"project_id": 1, "scm_url": ctl.MIRROR_URL, "scm_branch": "main"})
        self.assertTrue(self.act(sid, "sync_project", {"project_id": 1})["ok"])
        self.assertIn("mirror", self.verdict(sid, SYNC)[1])

        # sync lab: damaging the healthy tower-config project fails the constraint
        sid = self.start(SYNC)
        self.run_steps(sid, FIX[SYNC])
        self.assertTrue(self.verdict(sid, SYNC)[0])
        self.act(sid, "project_update", {"project_id": 2, "scm_credential_id": 3})
        self.assertFalse(self.verdict(sid, SYNC)[0])

        # diagnosis lab: hiding failures with ignore_errors does not pass
        sid = self.start(DIAG)
        cheat = play.WEBAPP_YML.replace("      ansible.builtin.service:", "      ignore_errors: true\n      ansible.builtin.service:")
        self.run_steps(sid, commit("webapp.yml", cheat) + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, DIAG)[0])
        sid = self.start(DIAG)
        self.run_steps(sid, commit("webapp.yml", DIAG_FIXED) + [LAUNCH, SETTLE])
        self.assertTrue(self.verdict(sid, DIAG)[0])
        self.run_steps(sid, commit("webapp.yml", DIAG_FIXED.replace("  tasks:", "  tasks:\n    - ansible.builtin.debug:\n        msg: x\n      ignore_errors: true")))
        self.assertFalse(self.verdict(sid, DIAG)[0])

        # vault lab: committing the plaintext secret fails the constraint
        sid = self.start(VAULT)
        self.run_steps(sid, FIX[VAULT])
        self.assertTrue(self.verdict(sid, VAULT)[0])
        self.act(sid, "project_commit_file", {"project_id": 1, "path": "group_vars/webservers.yml", "content": f"db_user: webapp\ndb_password: {play.DB_SECRET}\n"})
        self.assertFalse(self.verdict(sid, VAULT)[0])

        # tags lab: a full run without tags reboots every host and the lab can no longer pass
        sid = self.start(TAGS)
        self.run_steps(sid, [LAUNCH, SETTLE])
        self.assertTrue(all(n["reboots"] == 1 for k, n in self.state(sid)["nodes"].items() if k.startswith("web")))
        self.run_steps(sid, FIX[TAGS])
        ok, why = self.verdict(sid, TAGS)
        self.assertFalse(ok)

        # idempotency lab: hiding the always-changed command with changed_when still leaves the banner duplicated
        sid = self.start(IDEM)
        hide = play.BASELINE_YML.replace('>> /etc/issue.net', '>> /etc/issue.net\n      changed_when: false')
        self.run_steps(sid, commit("baseline.yml", hide) + [LAUNCH, SETTLE])
        self.assertFalse(self.verdict(sid, IDEM)[0])

    # (f) no other lab's fix passes this lab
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

    # (g) tasks flip with state, and a failed or running job is not a pass
    def test_a_running_job_has_not_changed_nodes_yet(self):
        sid = self.start(SYNC)
        self.run_steps(sid, FIX[SYNC][:3])
        self.assertFalse(self.verdict(sid, SYNC)[0])
        self.assertEqual(self.state(sid)["jobs"][0]["status"], "pending")
        self.assertFalse(self.done(sid, SYNC)[-1])
        self.act(sid, "settle")
        self.assertTrue(self.verdict(sid, SYNC)[0])

    def test_untouched_probe_distinguishes_every_lab(self):
        reasons = {}
        for slug in SLUGS:
            reasons[slug] = self.verdict(self.start(slug), slug)[1]
        self.assertEqual(len(set(reasons.values())), len(SLUGS))

    def test_api_state_never_carries_secrets_nodes_or_the_scm_fixture(self):
        sid = self.start(VAULT)
        blob = json.dumps(ae.get_state(sid, VAULT))
        for secret in ("fx-vault", "fx-sudo", play.DB_SECRET, "scm_remote", '"nodes": {', '"secrets"'):
            self.assertNotIn(secret, blob)
        sid = self.start(JT)
        blob = json.dumps(ae.get_state(sid, JT))
        self.assertNotIn("fx-sudo", blob)
        self.assertIn("secrets_set", blob)

    # (h) every fix action has a caller in the frontend
    def test_every_fix_action_has_a_frontend_caller(self):
        actions = {a for steps in FIX.values() for a, _ in steps if a != "settle"}
        src = "\n".join(p.read_text() for p in list((FRONTEND / "api").glob("awx*.js")) + list((FRONTEND / "components" / "awx").glob("*.jsx"))
                        if ".test." not in p.name)
        for action in sorted(actions):
            self.assertTrue(f"'{action}'" in src or f'"{action}"' in src, f"no frontend caller for {action}")

    def test_hints_and_tasks_have_text(self):
        for slug in SLUGS:
            for tid, text, hint, _ in LABS.labs[slug]["tasks"]:
                self.assertTrue(text and hint, (slug, tid))


class AwxLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    """ans-* labs must reach the AWX grader through the production dispatcher, fail with no work and pass after their own fix."""

    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        from apps.labs.models import LabSession
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
        tech = self.create_tech(name=f"Ansible {slug[-10:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="ansible-awx", lab_mode="simulation",
                                        validation_script="#!/usr/bin/env bash\nexit 0\n")
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher(self):
        for slug in SLUGS:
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
                    last = results[-1]["id"]
                    self.assertTrue(prov.validate_task(rid, slug, last)[0])
                finally:
                    prov.terminate(rid)
                    ae.drop_session(sid)
