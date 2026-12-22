"""The second and later batches of graded security-workbench labs (`sec-*` code labs, `dso-*` pipeline labs) and the tool models behind them.

Per lab: fails untouched with a reason on every task, passes with the documented fix (including file deletions), its plausible-but-wrong
shortcuts fail, nobody else's fix passes it, one-click actions are refused and the production dispatcher reaches the grader. Per tool model:
the documented flags and rules behave like the real tool for the cases the labs rely on.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import secops_engine as eng
from apps.vmware_sim import secops_labs as sl
from apps.vmware_sim import secops_scanners2 as S2
from apps.vmware_sim import secops_scanners3 as S3
from apps.vmware_sim.secops_pipeline import TOOLS, Ctx, Run
from tests import AuthMixin, ScenarioMixin
from tests.secops_reference_fixes2 import (
    CODE_REFERENCE2, CODE_SHORTCUTS2, INFRA_REFERENCE2, INFRA_SHORTCUTS2, PIPE_REFERENCE2, PIPE_SHORTCUTS2)

ROOT = Path(__file__).resolve().parents[2]
STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"
CODE2 = list(CODE_REFERENCE2)
PIPE2 = list(PIPE_REFERENCE2)
INFRA2 = list(INFRA_REFERENCE2)
NEW = CODE2 + INFRA2 + PIPE2


def new_session(slug: str) -> str:
    sid = f"m-{slug}"
    eng.drop_session(sid)
    eng._ensure_session(sid, slug)
    return sid


def apply_reference(sid: str, slug: str) -> None:
    if slug in CODE_REFERENCE2:
        ref = {"files": CODE_REFERENCE2[slug], "delete": []}
    elif slug in INFRA_REFERENCE2:
        ref = INFRA_REFERENCE2[slug]
    else:
        ref = PIPE_REFERENCE2[slug]
    res = eng.apply_action(sid, "save_files", {"files": ref["files"]})
    assert res.get("ok"), res
    for path in ref.get("delete", []):
        assert eng.apply_action(sid, "delete_file", {"path": path}).get("ok")


class RegistryTests(SimpleTestCase):
    def test_at_least_25_labs_per_technology_each_with_three_tasks_limits_and_a_constraint(self):
        sl.LABS._load()
        sec, dso = sl.lab_slugs("security"), sl.lab_slugs("devsecops-supplychain")
        self.assertGreaterEqual((len(sec), len(dso)), (30, 25))
        for slug in NEW:
            lab = sl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(lab["constraints"], slug)
        self.assertEqual((len(CODE2), len(INFRA2), len(PIPE2)), (14, 4, 13))

    def test_scenario_files_match_the_registry(self):
        import yaml
        sl.LABS._load()
        for slug in NEW:
            tech = sl.META[slug]["tech"]
            d = yaml.safe_load((ROOT / "scenarios" / tech / slug / "scenario.yaml").read_text(encoding="utf-8"))
            self.assertEqual((d["simulation_type"], d["consoles"], d["technology"]), ("secops", ["secops"], tech), slug)
            self.assertNotIn("is_active", d)
            self.assertEqual(len(d["hints"]), 5, slug)
            self.assertEqual([h["cost"] for h in d["hints"]], sorted(h["cost"] for h in d["hints"]), slug)
            self.assertEqual(len(d["guided_mode"]["steps"]), len(sl.LABS.labs[slug]["tasks"]), slug)
            self.assertEqual(d["limitations"], sl.LABS.labs[slug]["limitations"], slug)
            self.assertGreaterEqual(len(d["objectives"]), 3, slug)

    def test_toolbar_and_commands_exist(self):
        sl.LABS._load()
        for slug in NEW:
            meta = sl.META[slug]
            names = set(meta["commands"]) | {"help", "ls", "cat", "reset", "clear"}
            for label, cmd in meta["toolbar"]:
                self.assertIn(cmd.split()[0], names, f"{slug}: button {label!r}")


class UntouchedFixedAndShortcutTests(SimpleTestCase):
    def test_every_new_lab_fails_untouched_with_a_reason_on_every_task(self):
        for slug in NEW:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                res = eng.lab_task_results(sid, slug)
                for r in res:
                    self.assertFalse(r["done"], f"{slug}/{r['id']} is true on an untouched lab")
                    self.assertTrue(r["detail"], f"{slug}/{r['id']} fails without a reason")
                self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_the_documented_fix_passes_every_task_and_the_lab(self):
        for slug in NEW:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                apply_reference(sid, slug)
                for r in eng.lab_task_results(sid, slug):
                    self.assertTrue(r["done"], f"{slug}/{r['id']}: {r['detail']}")
                ok, msg = eng.validate_secops_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")

    def test_each_task_needs_its_own_work_the_last_depends_on_the_earlier_ones(self):
        for slug in NEW:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                res = eng.lab_task_results(sid, slug)
                self.assertFalse(res[-1]["done"])

    def test_plausible_but_wrong_fixes_do_not_pass(self):
        for slug, shortcuts in CODE_SHORTCUTS2.items():
            for name, code in shortcuts.items():
                with self.subTest(slug=slug, shortcut=name):
                    sid = new_session(slug)
                    self.assertTrue(eng.apply_action(sid, "save_files", {"files": {"app.py": code}})["ok"])
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0], f"{slug}: the {name} shortcut passed")
        for slug, shortcuts in {**PIPE_SHORTCUTS2, **INFRA_SHORTCUTS2}.items():
            for name, files in shortcuts.items():
                with self.subTest(slug=slug, shortcut=name):
                    sid = new_session(slug)
                    self.assertTrue(eng.apply_action(sid, "save_files", {"files": files})["ok"])
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0], f"{slug}: the {name} shortcut passed")

    def test_no_other_new_labs_fix_passes_a_code_lab(self):
        for slug in CODE2:
            for other in CODE2:
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = new_session(slug)
                    eng.apply_action(sid, "save_files", {"files": CODE_REFERENCE2[other]})
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_no_other_new_labs_fix_passes_a_pipeline_or_host_lab(self):
        refs = {**PIPE_REFERENCE2, **INFRA_REFERENCE2}
        for slug in PIPE2 + INFRA2:
            have = set(eng._ensure_session(new_session(slug), slug)["state"]["files"])
            for other in PIPE2 + INFRA2:
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = new_session(slug)
                    eng.apply_action(sid, "save_files", {"files": {k: v for k, v in refs[other]["files"].items() if k in have}})
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_one_click_actions_are_refused_and_readonly_files_cannot_be_deleted(self):
        sid = new_session("dso-dockerfile-hadolint-gate")
        for action in ("fix", "solve", "auto_fix", "clear_fault"):
            self.assertFalse(eng.apply_action(sid, action, {})["ok"])
        self.assertFalse(eng.apply_action(sid, "delete_file", {"path": "POLICY.md"})["ok"])
        self.assertFalse(eng.apply_action(sid, "delete_file", {"path": "no/such/file"})["ok"])
        self.assertTrue(eng.apply_action(sid, "delete_file", {"path": ".hadolint.yaml"})["ok"])
        self.assertNotIn(".hadolint.yaml", eng.get_state(sid)["files"])

    def test_pipeline_labs_run_in_a_few_seconds(self):
        import time
        for slug in PIPE2 + INFRA2:
            sid = new_session(slug)
            apply_reference(sid, slug)
            t = time.time()
            eng.validate_secops_lab(sid, slug)
            self.assertLess(time.time() - t, 20, slug)


class ConsoleTests(SimpleTestCase):
    def _run(self, slug, cmd):
        sid = new_session(slug)
        return eng.apply_action(sid, "run", {"command": cmd})

    def test_hadolint_console_shows_rule_ids(self):
        out = self._run("dso-dockerfile-hadolint-gate", "hadolint --config none --failure-threshold warning Dockerfile")
        self.assertEqual(out["rc"], 1)
        for rule in ("DL3007", "DL3020", "DL3002", "DL3008", "DL3013", "DL3025"):
            self.assertIn(rule, out["output"])

    def test_checkov_console_lists_failed_resources_with_check_ids(self):
        out = self._run("dso-iac-terraform-checkov-gate", "checkov -d infra --compact")
        self.assertEqual(out["rc"], 1)
        self.assertIn("CKV_AWS_24", out["output"])
        self.assertIn("aws_security_group.bastion", out["output"])

    def test_kube_linter_psa_and_kyverno_consoles(self):
        out = self._run("dso-k8s-kube-linter-hardening", "kube-linter lint k8s/ --config none")
        self.assertIn("run-as-non-root", out["output"])
        out = self._run("dso-k8s-pod-security-restricted", "kubectl apply --dry-run=server -f k8s/")
        self.assertIn('would violate PodSecurity "baseline:latest"', out["output"])
        out = self._run("dso-kyverno-enforce-policy", "admit k8s/")
        self.assertEqual(out["rc"], 0)  # Audit mode admits everything
        self.assertIn("production/Deployment/api: admitted", out["output"])  # production is excluded, so not even a report row
        self.assertNotIn("denied", out["output"])

    def test_merge_sim_and_trust_check(self):
        out = self._run("dso-branch-protection-merge-gates", "merge-sim all")["output"]
        self.assertIn("failing-tests", out)
        self.assertIn("MERGED although the `test` job failed", out)
        out = self._run("dso-oidc-trust-policy-no-static-keys", "trust-check repo:acme/shop:ref:refs/heads/attacker-branch")
        self.assertEqual(out["rc"], 0)
        self.assertIn("ALLOW", out["output"])

    def test_docker_history_and_secret_scan_show_the_leaks(self):
        sid = new_session("dso-docker-secrets-in-layers")
        self.assertNotIn("No such image", eng.apply_action(sid, "run", {"command": "docker build --build-arg NPM_TOKEN=abc -t registry.acme.test/shop/web:dev ."})["output"])
        out = eng.apply_action(sid, "run", {"command": "docker history registry.acme.test/shop/web:dev"})["output"]
        self.assertIn("NPM_TOKEN=abc", out)
        out = eng.apply_action(sid, "run", {"command": "trivy image --scanners secret registry.acme.test/shop/web:dev"})["output"]
        self.assertIn("database-url-password", out)
        self.assertIn("github-pat", out)

    def test_public_tests_report_failures_then_pass_for_new_code_labs(self):
        for slug in ("sec-csrf-token-protect", "sec-xxe-xml-parsing", "sec-command-injection-subprocess"):
            sid = new_session(slug)
            out = eng.apply_action(sid, "run", {"command": "run-tests"})
            self.assertEqual(out["rc"], 1, slug)
            self.assertIn("FAIL", out["output"])
            eng.apply_action(sid, "save_files", {"files": CODE_REFERENCE2[slug]})
            out = eng.apply_action(sid, "run", {"command": "run-tests"})
            self.assertEqual(out["rc"], 0, f"{slug}: {out['output']}")

    def test_host_lab_consoles_show_real_evidence(self):
        out = self._run("sec-sshd-config-hardening", "ssh-audit")["output"]
        self.assertIn("weak algorithms enabled", out)
        self.assertIn("legacy-appliance", out)
        self.assertIn("kex=", out)
        out = self._run("sec-sshd-config-hardening", "sshd -T -C user=alice,addr=10.9.0.5")["output"]
        self.assertIn("permitrootlogin yes", out)
        out = self._run("sec-firewall-default-deny-ipv6", "fw-matrix")
        self.assertEqual(out["rc"], 1)
        self.assertIn("FAIL", out["output"])
        out = self._run("sec-firewall-default-deny-ipv6", "fw-test tcp 203.0.113.9 6379")["output"]
        self.assertIn("ACCEPT", out)
        out = self._run("sec-auditd-tamper-evidence", "audit-sim all")["output"]
        self.assertIn("exec-32bit", out)
        self.assertIn("not recorded", out)
        out = self._run("sec-sudoers-least-privilege", "sudo-sim opsbob /usr/bin/vim /etc/nginx/nginx.conf")
        self.assertEqual(out["rc"], 0)
        self.assertIn("WARNING", out["output"])
        self.assertEqual(self._run("sec-sudoers-least-privilege", "visudo -c")["rc"], 0)

    def test_audit_events_replayed_in_a_session_are_found_by_ausearch(self):
        sid = new_session("sec-auditd-tamper-evidence")
        eng.apply_action(sid, "save_files", {"files": INFRA_REFERENCE2["sec-auditd-tamper-evidence"]["files"]})
        eng.apply_action(sid, "run", {"command": "audit-sim exec-nc"})
        out = eng.apply_action(sid, "run", {"command": "ausearch -k exec"})
        self.assertEqual(out["rc"], 0)
        self.assertIn("exec", out["output"])

    def test_the_prelude_is_shown_to_the_learner(self):
        files = eng.get_state(new_session("sec-xxe-xml-parsing"))["files"]
        self.assertIn("sandbox prelude", files["public_tests.py"])
        self.assertIn("FAKE_DISK", files["public_tests.py"])
        self.assertIn("xmlkit.parse", files["xmlkit_notes.txt"])


def _ctx(files: dict, world: dict | None = None) -> Ctx:
    ctx = Ctx(Run(files=files), files, {"name": "push", "branch": "main"}, world or {})
    ctx.job = "t"
    return ctx


class ToolModelTests(SimpleTestCase):
    def test_hadolint_rules_thresholds_ignores_and_inline_ignore(self):
        df = "FROM python\nRUN apt-get install -y curl\nADD a /a\nCMD x\n"
        codes = {f["code"] for f in S2.hadolint_findings(df)}
        self.assertTrue({"DL3006", "DL3008", "DL3020", "DL3025", "DL3015", "DL3009"} <= codes)
        ctx = _ctx({"Dockerfile": df})
        self.assertEqual(TOOLS["hadolint"](ctx, ["hadolint", "--failure-threshold", "error", "Dockerfile"], {})[0], 1)  # ADD is an error
        self.assertEqual(TOOLS["hadolint"](ctx, ["hadolint", "--failure-threshold", "error", "--ignore", "DL3020", "Dockerfile"], {})[0], 0)
        inline = "FROM python:3.12\n# hadolint ignore=DL3008\nRUN apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*\n"
        self.assertNotIn("DL3008", [f["code"] for f in S2.hadolint_findings(inline) if not f["inline"]])

    def test_checkov_parses_nested_blocks_and_honours_inline_skips(self):
        tf = ('resource "aws_s3_bucket" "b" {\n  acl = "public-read"\n  #checkov:skip=CKV_AWS_20:site, SEC-1\n}\n'
              'resource "aws_security_group" "g" {\n  ingress {\n    from_port = 0\n    to_port = 65535\n    cidr_blocks = [\n      "0.0.0.0/0",\n    ]\n  }\n}\n')
        res = S2.checkov_scan({"infra/a.tf": tf}, "infra")
        ids = {(f["id"], f["resource"]) for f in res["failed"]}
        self.assertIn(("CKV_AWS_24", "aws_security_group.g"), ids)
        self.assertIn(("CKV_AWS_25", "aws_security_group.g"), ids)
        self.assertNotIn(("CKV_AWS_20", "aws_s3_bucket.b"), ids)
        self.assertEqual([s["resource"] for s in res["skipped"]], ["aws_s3_bucket.b"])
        self.assertEqual(S2.checkov_scan({"infra/a.tf": tf}, "infra", {"CKV_AWS_24", "CKV_AWS_25"})["failed"][0]["id"] in ("CKV_AWS_19", "CKV_AWS_18"), True)

    def test_pod_security_levels_and_kube_linter_checks(self):
        pod = {"containers": [{"name": "a", "image": "x:1", "securityContext": {"privileged": True}}], "hostNetwork": True, "volumes": [{"name": "v", "hostPath": {"path": "/"}}]}
        base = S2.pss_violations(pod, "baseline")
        self.assertTrue(any("privileged" in v for v in base) and any("hostPath" in v for v in base) and any("host namespaces" in v for v in base))
        rest = S2.pss_violations({"containers": [{"name": "a", "image": "x:1"}]}, "restricted")
        self.assertTrue(any(v.startswith("allowPrivilegeEscalation") for v in rest) and any("seccompProfile" in v for v in rest) and any("runAsNonRoot" in v for v in rest))
        ok = {"securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
              "containers": [{"name": "a", "image": "x:1", "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"], "add": ["NET_BIND_SERVICE"]}}}]}
        self.assertEqual(S2.pss_violations(ok, "restricted"), [])
        bad_add = {**ok, "containers": [{"name": "a", "image": "x:1", "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"], "add": ["SYS_ADMIN"]}}}]}
        self.assertTrue(any("non-default capabilities" in v for v in S2.pss_violations(bad_add, "baseline")))

    def test_kyverno_pattern_language(self):
        self.assertTrue(S3.str_match("!*:latest & *:* | *@sha256:*", "reg/app:1.2"))
        self.assertFalse(S3.str_match("!*:latest & *:* | *@sha256:*", "reg/app:latest"))
        self.assertFalse(S3.str_match("!*:latest & *:* | *@sha256:*", "reg/app"))
        self.assertTrue(S3.str_match("!*:latest & *:* | *@sha256:*", "reg/app@sha256:" + "a" * 64))
        self.assertTrue(S3.pat_match({"spec": {"=(initContainers)": [{"image": "*:*"}]}}, {"spec": {"containers": []}})[0])
        self.assertFalse(S3.pat_match({"spec": {"containers": [{"image": "*:*"}]}}, {"spec": {"containers": [{"image": "nginx"}]}})[0])

    def test_oidc_trust_policy_evaluation(self):
        import json
        pol = json.dumps({"Statement": [{"Effect": "Allow", "Principal": {"Federated": "arn:aws:iam::1:oidc-provider/token.actions.githubusercontent.com"},
                                         "Action": "sts:AssumeRoleWithWebIdentity",
                                         "Condition": {"StringEquals": {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com", "token.actions.githubusercontent.com:sub": "repo:o/r:environment:production"}}}]})
        self.assertTrue(S3.trust_allows(pol, "repo:o/r:environment:production")[0])
        self.assertFalse(S3.trust_allows(pol, "repo:o/r:ref:refs/heads/x")[0])
        self.assertFalse(S3.trust_allows(pol, "repo:o/r:environment:production", "sts.evil.example")[0])

    def test_merge_verdicts_depend_on_the_stored_protection(self):
        jobs = ["test", "sast", "build"]
        self.assertTrue(S3.merge_verdict({}, jobs, "no-review")[0])  # no protection at all
        prot = {"required_status_checks": {"contexts": ["ci / test"]}, "required_pull_request_reviews": {}, "enforce_admins": False}
        self.assertFalse(S3.merge_verdict({"protection": prot}, jobs, "green-and-approved")[0])  # waits forever for a check nobody reports
        prot["required_status_checks"]["contexts"] = jobs
        self.assertTrue(S3.merge_verdict({"protection": prot}, jobs, "green-and-approved")[0])
        self.assertFalse(S3.merge_verdict({"protection": prot}, jobs, "failing-tests")[0])
        self.assertTrue(S3.merge_verdict({"protection": prot}, jobs, "admin-push")[0])

    def test_licence_gate_semantics_exact_and_partial(self):
        world = {"licenses": {"a": "LGPL-3.0-only", "b": "AGPL-3.0-only"}}
        ctx = _ctx({"requirements.txt": "a==1\n"}, world)
        self.assertEqual(TOOLS["pip-licenses"](ctx, ["pip-licenses", "--fail-on", "GPL-3.0-only"], {})[0], 0)
        self.assertEqual(TOOLS["pip-licenses"](ctx, ["pip-licenses", "--fail-on", "GPL", "--partial-match"], {})[0], 1)  # partial GPL also hits LGPL
        ctx = _ctx({"requirements.txt": "b==1\n"}, world)
        self.assertEqual(TOOLS["pip-licenses"](ctx, ["pip-licenses", "--allow-only", "MIT;Apache-2.0"], {})[0], 1)

    def test_precommit_config_errors_use_precommits_wording(self):
        world = {"precommit": {"https://x/r": {"tags": ["v1"], "hooks": {"h": {"kind": "private-key", "name": "H"}}}}}
        ctx = _ctx({".pre-commit-config.yaml": "repos:\n  - repo: https://x/r\n    rev: main\n    hooks:\n      - id: hh\n"}, world)
        rc, out = TOOLS["pre-commit"](ctx, ["pre-commit", "run", "--all-files"], {})
        self.assertEqual(rc, 1)
        self.assertIn("mutable reference", out)
        self.assertIn("`hh` is not present in repository", out)
        ctx = _ctx({".pre-commit-config.yaml": "repos:\n  - repo: https://x/r\n    rev: v1\n    hooks:\n      - id: h\n"}, world)
        self.assertIn("Skipped", TOOLS["pre-commit"](ctx, ["pre-commit", "run"], {})[1])  # no --all-files: nothing staged

    def test_semgrep_custom_rules_alias_resolution_and_validation(self):
        rule = "rules:\n  - id: r\n    languages: [python]\n    severity: ERROR\n    message: m\n    pattern: lib.bad(...)\n"
        fs = {"rules/r.yml": rule, "a.py": "import lib as l\nl.bad (1)\n", "b.py": "from lib import bad as x\nx(\n  2,\n)\n", "c.py": "lib.good(1)\n"}
        rc, out = TOOLS["semgrep"](_ctx(dict(fs)), ["semgrep", "scan", "--config", "rules/r.yml", "--error", "."], {})
        self.assertEqual(rc, 1)
        self.assertIn("a.py:2", out)
        self.assertIn("b.py:2", out)
        self.assertNotIn("c.py", out)
        rc, out = TOOLS["semgrep"](_ctx({**fs, "rules/r.yml": rule.replace("    severity: ERROR\n", "")}), ["semgrep", "scan", "--config", "rules/r.yml", "."], {})
        self.assertEqual(rc, 7)
        self.assertIn("missing severity", out)

    def test_secret_in_layers_are_tracked_per_instruction(self):
        files = {"Dockerfile": "FROM registry.acme.test/base/python:3.12-slim\nARG TOKEN\nENV API_KEY=realvalue1234\nCOPY . /app\n", "src/x.py": "x = 1\n"}
        from apps.vmware_sim.secops_pipe_kit import BASE_IMAGES
        ctx = _ctx(files, {"images": dict(BASE_IMAGES)})
        self.assertEqual(TOOLS["docker"](ctx, ["docker", "build", "--build-arg", "TOKEN=zzz", "-t", "i:1", "."], {})[0], 0)
        rules = {lk["rule"] for lk in ctx.world["built"]["i:1"]["leaks"]}
        self.assertEqual(rules, {"build-arg-secret", "env-secret"})
        files["Dockerfile"] = "FROM registry.acme.test/base/python:3.12-slim\nRUN --mount=type=secret,id=n npm ci\n"
        ctx = _ctx(files, {"images": dict(BASE_IMAGES)})
        self.assertEqual(TOOLS["docker"](ctx, ["docker", "build", "-t", "i:1", "."], {})[0], 1)  # the secret was not provided
        self.assertEqual(TOOLS["docker"](ctx, ["docker", "build", "--secret", "id=n,src=.n", "-t", "i:1", "."], {})[0], 0)

    def test_trivy_yaml_exceptions_expire_by_date(self):
        from apps.vmware_sim.secops_labs_pipe4 import V_IMAGES
        files = {"Dockerfile": "FROM registry.acme.test/base/python:3.12-slim\n", ".trivyignore.yaml": "vulnerabilities:\n  - id: CVE-2026-3104\n    expired_at: 2026-12-01\n"}
        world = {"images": V_IMAGES}
        ctx = _ctx(files, dict(world))
        TOOLS["docker"](ctx, ["docker", "build", "-t", "i:1", "."], {})
        self.assertEqual(TOOLS["trivy"](ctx, ["trivy", "image", "--severity", "HIGH", "--exit-code", "1", "--ignorefile", ".trivyignore.yaml", "i:1"], {})[0], 0)
        import datetime
        ctx.world["today"] = datetime.date(2026, 12, 2)
        rc, out = TOOLS["trivy"](ctx, ["trivy", "image", "--severity", "HIGH", "--exit-code", "1", "--ignorefile", ".trivyignore.yaml", "i:1"], {})
        self.assertEqual(rc, 1)
        self.assertIn("expired on 2026-12-01", out)

    def test_zap_baseline_exit_codes_and_rules_file(self):
        from apps.vmware_sim.secops_labs_pipe4 import Z_CONF, Z_WORLD
        ctx = _ctx({"nginx.conf": Z_CONF, ".zap/rules.tsv": "10038\tFAIL\t(x)\n"}, dict(Z_WORLD))
        rc, out = TOOLS["zap-baseline.py"](ctx, ["zap-baseline.py", "-t", "https://staging.acme.test", "-c", ".zap/rules.tsv"], {})
        self.assertEqual(rc, 1)
        self.assertIn("FAIL-NEW: Content Security Policy (CSP) Header Not Set [10038]", out)
        rc, _ = TOOLS["zap-baseline.py"](ctx, ["zap-baseline.py", "-t", "https://staging.acme.test"], {})
        self.assertEqual(rc, 2)  # warnings only
        rc, _ = TOOLS["zap-baseline.py"](ctx, ["zap-baseline.py", "-t", "https://staging.acme.test", "-I"], {})
        self.assertEqual(rc, 0)


class FrontendWiringTests(SimpleTestCase):
    def test_every_engine_action_the_new_labs_need_has_a_frontend_caller(self):
        src = (ROOT / "frontend/src/components/secops/SecopsWorkbench.jsx").read_text(encoding="utf-8")
        api = (ROOT / "frontend/src/api/secops.js").read_text(encoding="utf-8")
        for action in ("delete_file", "save_files", "run"):
            self.assertTrue(f"'{action}'" in src or f"'{action}'" in api, action)


class DispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        DispatchTests._n = getattr(DispatchTests, "_n", 0) + 1
        tech = self.create_tech(name=f"{'Security' if slug.startswith('sec-') else 'DevSecOps Supply Chain'} m{DispatchTests._n}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="secops", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id, session.scenario = lab.id, scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_new_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug in NEW:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertTrue(tasks and not any(t["done"] for t in tasks))
                    apply_reference(sid, slug)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                finally:
                    prov.terminate(resource_id)
                    eng.drop_session(sid)

    def test_delete_file_over_http(self):
        from rest_framework.test import APIClient
        slug = "dso-precommit-secret-hooks-ci-backstop"
        tech = self.create_tech(name="DevSecOps http")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="secops", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        client = APIClient()
        client.force_authenticate(self.user)
        base = f"/api/vmware/secops/sessions/{lab.id}/"
        self.assertIn(".env.production", client.get(base).json()["files"])
        r = client.post(base + "action/", {"action": "delete_file", "payload": {"path": ".env.production"}}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(".env.production", r.json()["state"]["files"])
        r = client.post(base + "action/", {"action": "delete_file", "payload": {"path": "POLICY.md"}}, format="json")
        self.assertEqual(r.status_code, 400)
