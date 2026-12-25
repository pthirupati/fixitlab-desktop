"""The first 24 graded security-workbench labs (12 `security`, 12 `devsecops-supplychain`); the later batches are in test_secops_labs_more.py.

Per lab: fails untouched with a reason (no task vacuously true), passes with the documented fix, its own plausible-but-wrong
shortcuts fail, nobody else's fix passes it, collateral damage fails it, one-click fix actions are refused, and the production
dispatcher reaches the grader. Code labs run the learner's files against hidden attack + legitimate-use cases in the coding
sandbox (in-process rlimit subprocess under test settings, a container in production).
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import secops_engine as eng
from apps.vmware_sim import secops_labs as sl
from tests import AuthMixin, ScenarioMixin
from tests.secops_reference_fixes import CODE_REFERENCE, CODE_SHORTCUTS, INFRA_REFERENCE, pipe_reference

ROOT = Path(__file__).resolve().parents[2]
STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"
CODE_SLUGS = list(CODE_REFERENCE)
INFRA_SLUGS = list(INFRA_REFERENCE)
PIPE = pipe_reference()
ALL_REF = {**{s: ({"files": f, "commands": []}) for s, f in CODE_REFERENCE.items()}, **INFRA_REFERENCE,
           **{s: {"files": f, "commands": []} for s, f in PIPE.items()}}


def new_session(slug: str) -> str:
    sid = f"t-{slug}"
    eng.drop_session(sid)
    eng._ensure_session(sid, slug)
    return sid


def apply_reference(sid: str, slug: str) -> None:
    ref = ALL_REF[slug]
    res = eng.apply_action(sid, "save_files", {"files": ref["files"]})
    assert res.get("ok"), res
    for cmd in ref["commands"]:
        out = eng.apply_action(sid, "run", {"command": cmd})
        assert out["ok"] and out["rc"] == 0, (cmd, out)


def results(sid: str, slug: str) -> dict:
    return {r["id"]: r for r in eng.lab_task_results(sid, slug)}


class RegistryTests(SimpleTestCase):
    def test_twelve_labs_per_technology_with_at_least_three_tasks_and_limits(self):
        sl.LABS._load()
        sec, dso = sl.lab_slugs("security"), sl.lab_slugs("devsecops-supplychain")
        self.assertGreaterEqual((len(sec), len(dso)), (12, 12))
        for slug in sec + dso:
            lab = sl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(lab["constraints"], f"{slug} has no collateral-damage constraint")
            self.assertTrue(slug.startswith("sec-" if slug in sec else "dso-"))
        self.assertLessEqual(set(ALL_REF), set(sec + dso), "every first-batch lab needs a reference fix (later batches: test_secops_labs_more)")

    def test_every_lab_has_a_scenario_file_matching_the_registry(self):
        import yaml
        sl.LABS._load()
        for slug in sl.lab_slugs():  # the modular repair labs are checked by test_practice_dso_labs
            tech = sl.META[slug]["tech"]
            d = yaml.safe_load((ROOT / "scenarios" / tech / slug / "scenario.yaml").read_text(encoding="utf-8"))
            self.assertEqual(d["simulation_type"], "secops")
            self.assertEqual(d["consoles"], ["secops"])
            self.assertEqual(d["technology"], tech)
            self.assertNotIn("is_active", d)
            self.assertGreaterEqual(len(d["objectives"]), 3)
            self.assertEqual(len(d["hints"]), 5)
            self.assertEqual([h["cost"] for h in d["hints"]], sorted(h["cost"] for h in d["hints"]))
            self.assertEqual(len(d["guided_mode"]["steps"]), len(sl.LABS.labs[slug]["tasks"]))
            self.assertIn("check.sh", [t["validation"]["script"] for t in d["tasks"]])
            self.assertEqual(d["limitations"], sl.LABS.labs[slug]["limitations"])


class UntouchedAndFixedTests(SimpleTestCase):
    def test_every_lab_fails_untouched_with_a_reason_and_no_vacuous_task(self):
        for slug in ALL_REF:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                res = eng.lab_task_results(sid, slug)
                self.assertGreaterEqual(len(res), 3)
                for r in res:
                    self.assertFalse(r["done"], f"{slug}/{r['id']} is true on an untouched lab")
                    self.assertTrue(r["detail"], f"{slug}/{r['id']} fails without telling the learner why")
                ok, msg = eng.validate_secops_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(msg)

    def test_the_documented_fix_passes_every_task_and_the_lab(self):
        for slug in ALL_REF:
            with self.subTest(slug=slug):
                sid = new_session(slug)
                apply_reference(sid, slug)
                for r in eng.lab_task_results(sid, slug):
                    self.assertTrue(r["done"], f"{slug}/{r['id']}: {r['detail']}")
                ok, msg = eng.validate_secops_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")

    def test_plausible_but_wrong_fixes_do_not_pass(self):
        for slug, shortcuts in CODE_SHORTCUTS.items():
            for name, code in shortcuts.items():
                with self.subTest(slug=slug, shortcut=name):
                    sid = new_session(slug)
                    self.assertTrue(eng.apply_action(sid, "save_files", {"files": {"app.py": code}})["ok"])
                    ok, msg = eng.validate_secops_lab(sid, slug)
                    self.assertFalse(ok, f"{slug}: the {name} shortcut passed")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in CODE_SLUGS:
            for other in CODE_SLUGS:
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = new_session(slug)
                    eng.apply_action(sid, "save_files", {"files": CODE_REFERENCE[other]})
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0])
        for slug in INFRA_SLUGS + list(PIPE):
            for other in INFRA_SLUGS + list(PIPE):
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = new_session(slug)
                    eng.apply_action(sid, "save_files", {"files": {k: v for k, v in ALL_REF[other]["files"].items() if k in eng._ensure_session(sid, slug)["state"]["files"]}})
                    self.assertFalse(eng.validate_secops_lab(sid, slug)[0])


class TaskIndependenceTests(SimpleTestCase):
    def test_sql_tasks_flip_one_at_a_time(self):
        from tests.secops_reference_fixes import SQL
        sid = new_session("sec-sqli-parameterise")
        vuln = eng._load_session(sid)["state"]["files"]["app.py"]
        fixed_find = vuln.replace(
            "    sql = \"SELECT id, item, total FROM orders WHERE customer = '%s'\" % customer\n    return db.execute(sql).fetchall()",
            "    return db.execute(\"SELECT id, item, total FROM orders WHERE customer = ?\", (customer,)).fetchall()")
        self.assertNotEqual(fixed_find, vuln)
        eng.apply_action(sid, "save_files", {"files": {"app.py": fixed_find}})
        r = results(sid, "sec-sqli-parameterise")
        self.assertEqual([r["t1"]["done"], r["t2"]["done"], r["t3"]["done"]], [True, False, False])
        eng.apply_action(sid, "save_files", {"files": {"app.py": SQL}})
        self.assertTrue(all(x["done"] for x in results(sid, "sec-sqli-parameterise").values()))

    def test_sast_gate_task_flips_before_the_code_is_fixed(self):
        slug = "dso-sast-gate-seeded-finding"
        sid = new_session(slug)
        wf_only = {".github/workflows/ci.yml": PIPE[slug][".github/workflows/ci.yml"]}
        eng.apply_action(sid, "save_files", {"files": wf_only})
        r = results(sid, slug)
        self.assertTrue(r["t1"]["done"])
        self.assertFalse(r["t2"]["done"])
        self.assertIn("src/app.py", r["t2"]["detail"])

    def test_provenance_permissions_task_flips_alone(self):
        slug = "dso-provenance-slsa-build-verify"
        sid = new_session(slug)
        wf = PIPE[slug][".github/workflows/release.yml"]
        partial = re.sub(r"subject-digest: \$\{\{ steps.build.outputs.digest \}\}", "subject-digest: sha256:" + "0" * 64, wf)
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/release.yml": partial}})
        r = results(sid, slug)
        self.assertTrue(r["t1"]["done"])
        self.assertFalse(r["t2"]["done"])

    def test_secrets_response_is_ordered_rotate_before_purge(self):
        slug = "sec-secrets-in-history-response"
        sid = new_session(slug)
        ref = INFRA_REFERENCE[slug]
        eng.apply_action(sid, "save_files", {"files": ref["files"]})
        for c in ref["commands"][3:]:  # purge and publish WITHOUT rotating first
            eng.apply_action(sid, "run", {"command": c})
        r = results(sid, slug)
        self.assertFalse(r["t1"]["done"])
        self.assertFalse(r["t2"]["done"])
        self.assertIn("rotate first", r["t2"]["detail"])
        for c in ref["commands"][:3]:
            eng.apply_action(sid, "run", {"command": c})
        self.assertTrue(results(sid, slug)["t2"]["done"])

    def test_secrets_purge_must_be_published_to_the_remote(self):
        slug = "sec-secrets-in-history-response"
        sid = new_session(slug)
        ref = INFRA_REFERENCE[slug]
        eng.apply_action(sid, "save_files", {"files": ref["files"]})
        for c in ref["commands"][:4]:
            eng.apply_action(sid, "run", {"command": c})
        r = results(sid, slug)
        self.assertFalse(r["t2"]["done"])
        self.assertIn("origin", r["t2"]["detail"])


class ShortcutAndCollateralTests(SimpleTestCase):
    def test_graded_labs_refuse_one_click_fix_actions(self):
        sid = new_session("sec-tls-config-hardening")
        for action in ("fix", "clear_fault", "inject_failure", "clear_failure", "solve", "auto_fix"):
            res = eng.apply_action(sid, action, {})
            self.assertFalse(res["ok"], action)
            self.assertIn("graded", res["error"])

    def test_read_only_and_escaping_paths_are_refused(self):
        sid = new_session("sec-sqli-parameterise")
        self.assertFalse(eng.apply_action(sid, "save_files", {"files": {"public_tests.py": "x"}})["ok"])
        self.assertFalse(eng.apply_action(sid, "save_files", {"files": {"../evil.py": "x"}})["ok"])
        self.assertFalse(eng.apply_action(sid, "save_files", {"files": {"/etc/x": "x"}})["ok"])

    def test_tls_removing_the_app_proxy_is_collateral_damage(self):
        slug = "sec-tls-config-hardening"
        sid = new_session(slug)
        apply_reference(sid, slug)
        conf = eng._load_session(sid)["state"]["files"]["nginx.conf"]
        broken = conf.replace("proxy_pass http://127.0.0.1:8080;", "return 200;", 1) if conf.count("proxy_pass") == 1 else conf.replace("        location / {\n            proxy_pass http://127.0.0.1:8080;\n        }\n", "", 1)
        eng.apply_action(sid, "save_files", {"files": {"nginx.conf": broken}})
        ok, msg = eng.validate_secops_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("proxy_pass", msg)

    def test_tls_dropping_android_support_fails_the_cipher_task(self):
        slug = "sec-tls-config-hardening"
        sid = new_session(slug)
        apply_reference(sid, slug)
        conf = eng._load_session(sid)["state"]["files"]["nginx.conf"]
        too_strict = conf.replace("ECDHE+AESGCM:ECDHE+CHACHA20", "ECDHE-ECDSA-AES256-GCM-SHA384")
        eng.apply_action(sid, "save_files", {"files": {"nginx.conf": too_strict}})
        self.assertFalse(results(sid, slug)["t2"]["done"])

    def test_csp_wildcard_and_unsafe_inline_fail_and_dropping_cache_control_is_collateral(self):
        slug = "sec-csp-security-headers"
        sid = new_session(slug)
        apply_reference(sid, slug)
        conf = eng._load_session(sid)["state"]["files"]["nginx.conf"]
        eng.apply_action(sid, "save_files", {"files": {"nginx.conf": conf.replace('add_header Cache-Control "no-store" always;', "")}})
        ok, msg = eng.validate_secops_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn("Cache-Control", msg)
        weak = conf.replace("script-src 'self'", "script-src 'unsafe-inline' 'self'")
        eng.apply_action(sid, "save_files", {"files": {"nginx.conf": weak}})
        self.assertIn("script-src still contains 'unsafe-inline'", results(sid, slug)["t2"]["detail"])
        wild = conf.replace("default-src 'none'", "default-src *").replace("script-src 'self' 'nonce-r4nd0mN0nc3' https://cdn.jsdelivr.net;", "")
        eng.apply_action(sid, "save_files", {"files": {"nginx.conf": wild}})
        self.assertFalse(results(sid, slug)["t1"]["done"])

    def test_iam_blanket_deny_or_dropping_a_needed_action_fails(self):
        slug = "sec-iam-least-privilege-audit"
        sid = new_session(slug)
        apply_reference(sid, slug)
        files = eng._load_session(sid)["state"]["files"]
        no_kms = files["policy.json"].replace('"kms:Decrypt", ', "")
        eng.apply_action(sid, "save_files", {"files": {"policy.json": no_kms}})
        self.assertIn("kms:Decrypt", results(sid, slug)["t1"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {"policy.json": '{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]}'}})
        self.assertFalse(results(sid, slug)["t1"]["done"])
        eng.apply_action(sid, "save_files", {"files": {"policy.json": "{not json"}})
        self.assertIn("not valid JSON", results(sid, slug)["t1"]["detail"])

    def test_iam_account_root_trust_is_not_enough(self):
        slug = "sec-iam-least-privilege-audit"
        sid = new_session(slug)
        apply_reference(sid, slug)
        root = '{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::111122223333:root"}, "Action": "sts:AssumeRole"}]}'
        eng.apply_action(sid, "save_files", {"files": {"trust-policy.json": root}})
        r = results(sid, slug)["t2"]
        self.assertFalse(r["done"])

    def test_world_writable_manifest_and_backup_group_are_checked(self):
        slug = "sec-iam-least-privilege-audit"
        sid = new_session(slug)
        apply_reference(sid, slug)
        files = eng._load_session(sid)["state"]["files"]
        eng.apply_action(sid, "save_files", {"files": {"perms.manifest": files["perms.manifest"].replace("0750  app:backup", "0750  app:app")}})
        self.assertIn("backup", results(sid, slug)["t3"]["detail"])

    def test_sast_suppression_comment_and_ignore_file_are_not_fixes(self):
        slug = "dso-sast-gate-seeded-finding"
        sid = new_session(slug)
        apply_reference(sid, slug)
        app = PIPE[slug]["src/app.py"].replace("capture_output=True)", "capture_output=True)  # nosemgrep")
        eng.apply_action(sid, "save_files", {"files": {"src/app.py": app.replace('["report-gen", "--name", name]', '"report-gen --name " + name, shell=True')}})
        self.assertIn("nosemgrep", results(sid, slug)["t2"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {"src/app.py": PIPE[slug]["src/app.py"], ".semgrepignore": "src/\n"}})
        self.assertFalse(results(sid, slug)["t3"]["done"])
        self.assertFalse(results(sid, slug)["t1"]["done"])

    def test_secret_gate_blanket_allowlists_fail(self):
        slug = "dso-secret-scan-gate-allowlist"
        sid = new_session(slug)
        apply_reference(sid, slug)
        for toml in ("[allowlist]\npaths = ['''tests/.*''']\n", "[allowlist]\npaths = ['''tests/fixtures/fake_keys\\.txt''']\nregexes = ['''.*''']\n"):
            eng.apply_action(sid, "save_files", {"files": {".gitleaks.toml": toml}})
            self.assertFalse(results(sid, slug)["t2"]["done"], toml)
        eng.apply_action(sid, "save_files", {"files": {".gitleaks.toml": "[allowlist]\npaths = ['''.*''']\n"}})
        self.assertFalse(results(sid, slug)["t1"]["done"])

    def test_image_gate_ignore_unfixed_and_wrong_ref_fail(self):
        slug = "dso-image-scan-gate-threshold"
        sid = new_session(slug)
        apply_reference(sid, slug)
        wf = PIPE[slug][".github/workflows/ci.yml"]
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": wf.replace("          exit-code: '1'\n", "          exit-code: '1'\n          ignore-unfixed: true\n")}})
        self.assertFalse(results(sid, slug)["t3"]["done"])
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": wf.replace("registry.acme.test/shop/api:${{ github.sha }}\n          severity", "python:3.12-slim\n          severity")}})
        self.assertFalse(results(sid, slug)["t1"]["done"])

    def test_base_image_traps_each_fail_for_their_own_reason(self):
        slug = "dso-base-image-cve-triage-upgrade"
        from apps.vmware_sim import secops_labs_pipe as P
        cases = {"python:3.12-alpine": "musl", "python:3.13-slim-bookworm": "wheel", "python:3.10-slim-bullseye": "end-of-life", "python:latest": "wheel"}
        for ref, word in cases.items():
            with self.subTest(ref=ref):
                sid = new_session(slug)
                apply_reference(sid, slug)
                df = PIPE[slug]["Dockerfile"]
                eng.apply_action(sid, "save_files", {"files": {"Dockerfile": re.sub(r"FROM \S+", f"FROM {ref}", df, count=1)}})
                r = results(sid, slug)
                self.assertFalse(r["t2"]["done"] and r["t3"]["done"] and r["t1"]["done"])
                self.assertIn(word, " ".join(x["detail"] for x in r.values()))
        sid = new_session(slug)
        stale = df.replace(P.D312, __import__("apps.vmware_sim.secops_scanners", fromlist=["digest_of"]).digest_of("p312old"))
        eng.apply_action(sid, "save_files", {"files": {"Dockerfile": stale}})
        self.assertIn("OLD build", results(sid, slug)["t3"]["detail"])

    def test_pinning_an_imposter_or_compromised_sha_fails(self):
        slug = "dso-pin-actions-and-digests"
        from apps.vmware_sim import secops_labs_pipe2 as Q
        sid = new_session(slug)
        apply_reference(sid, slug)
        wf = PIPE[slug][".github/workflows/ci.yml"]
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": wf.replace(Q.S_CO4, Q.IMP1)}})
        self.assertIn("not a commit", results(sid, slug)["t1"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": wf.replace(Q.S_TJ458, Q.S_TJ457)}})
        self.assertTrue(results(sid, slug)["t1"]["done"])  # a real commit of the repository ...
        self.assertIn("compromised", results(sid, slug)["t2"]["detail"])  # ... but the malicious one

    def test_dependency_confusion_extra_index_and_missing_hashes_fail(self):
        slug = "dso-dependency-confusion-index-scope"
        from apps.vmware_sim import secops_labs_pipe2 as Q
        sid = new_session(slug)
        apply_reference(sid, slug)
        eng.apply_action(sid, "save_files", {"files": {"pip.conf": f"[global]\nindex-url = {Q.INT}\nextra-index-url = {Q.PUB}\n", "requirements.txt": "requests==2.31.0\nflask==3.0.3\nacme-billing-utils>=1.4\n"}})
        self.assertIn("99.0.0", results(sid, slug)["t1"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {"pip.conf": f"[global]\nindex-url = {Q.INT}\n", "requirements.txt": "requests==2.31.0\nflask==3.0.3\nacme-billing-utils==1.4.2\n"}})
        self.assertTrue(results(sid, slug)["t1"]["done"])
        self.assertFalse(results(sid, slug)["t3"]["done"])

    def test_typosquat_gate_needs_the_check_before_install_and_an_exact_allowlist(self):
        slug = "dso-typosquat-allowlist-gate"
        sid = new_session(slug)
        apply_reference(sid, slug)
        wf = PIPE[slug][".github/workflows/deps.yml"]
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/deps.yml": wf.replace("pkgpolicy check requirements.txt policy/allowed-packages.txt", "pkgpolicy check requirements.txt policy/allowed-packages.txt || true")}})
        self.assertFalse(results(sid, slug)["t2"]["done"])
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/deps.yml": wf, "policy/allowed-packages.txt": "*\n"}})
        self.assertFalse(results(sid, slug)["t2"]["done"])
        self.assertFalse(results(sid, slug)["t3"]["done"])
        eng.apply_action(sid, "save_files", {"files": {"policy/allowed-packages.txt": "requests\npython-dateutil\ncolorama\nflask\npyyaml\nreqeusts\n"}})
        self.assertIn("look-alike", results(sid, slug)["t3"]["detail"])

    def test_admission_policy_traps(self):
        slug = "dso-signed-image-admission-policy"
        sid = new_session(slug)
        apply_reference(sid, slug)
        pol = PIPE[slug]["policy/image-policy.yaml"]
        eng.apply_action(sid, "save_files", {"files": {"policy/image-policy.yaml": pol.replace("registry.acme.test/shop/**", "**")}})
        self.assertIn("system", results(sid, slug)["t3"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {"policy/image-policy.yaml": pol.replace("shop/**", "shop/api**")}})
        self.assertIn("too narrow", results(sid, slug)["t3"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {"policy/image-policy.yaml": pol.replace("mode: enforce", "mode: warn")}})
        self.assertFalse(results(sid, slug)["t1"]["done"])
        loose = re.sub(r"subject: .*", 'subjectRegExp: "https://github.com/acme/.*"', pol)
        eng.apply_action(sid, "save_files", {"files": {"policy/image-policy.yaml": loose}})
        self.assertFalse(results(sid, slug)["t2"]["done"])

    def test_workflow_injection_and_pull_request_target_traps(self):
        slug = "dso-workflow-token-pr-injection"
        sid = new_session(slug)
        apply_reference(sid, slug)
        wf = PIPE[slug][".github/workflows/ci.yml"]
        inj = wf.replace('run: echo "Testing PR $PR_TITLE"', 'run: echo "Testing PR ${{ github.event.pull_request.title }}"')
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": inj}})
        self.assertFalse(results(sid, slug)["t2"]["done"])
        prt = wf.replace("  pull_request:\n", "  pull_request_target:\n").replace("      - uses: actions/checkout@v4\n      - env:", "      - uses: actions/checkout@v4\n        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n      - env:", 1)
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": prt}})
        self.assertFalse(results(sid, slug)["t1"]["done"])
        broad = wf.replace("permissions:\n  contents: read\n", "permissions: write-all\n", 1)
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": broad}})
        self.assertFalse(results(sid, slug)["t3"]["done"])

    def test_workflow_yaml_errors_are_reported_to_the_learner(self):
        slug = "dso-sast-gate-seeded-finding"
        sid = new_session(slug)
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": "name: x\non: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - runn: x\n"}})
        self.assertIn("unexpected key", results(sid, slug)["t1"]["detail"])
        eng.apply_action(sid, "save_files", {"files": {".github/workflows/ci.yml": "name: [unclosed\n"}})
        self.assertIn("YAML syntax error", results(sid, slug)["t1"]["detail"])
        out = eng.apply_action(sid, "run", {"command": "ci lint"})
        self.assertEqual(out["rc"], 1)


class ConsoleTests(SimpleTestCase):
    def test_help_ls_cat_and_unknown_commands(self):
        sid = new_session("sec-sqli-parameterise")
        self.assertIn("run-tests", eng.apply_action(sid, "run", {"command": "help"})["output"])
        self.assertIn("app.py", eng.apply_action(sid, "run", {"command": "ls"})["output"])
        self.assertIn("def find_orders", eng.apply_action(sid, "run", {"command": "cat app.py"})["output"])
        self.assertEqual(eng.apply_action(sid, "run", {"command": "rm -rf /"})["rc"], 127)
        self.assertIn("restored", eng.apply_action(sid, "run", {"command": "reset app.py"})["output"])

    def test_public_tests_report_failures_then_pass(self):
        sid = new_session("sec-sqli-parameterise")
        out = eng.apply_action(sid, "run", {"command": "run-tests"})
        self.assertEqual(out["rc"], 1)
        self.assertIn("FAIL", out["output"])
        self.assertIn("PASS", out["output"])  # the legitimate public cases pass on the vulnerable code
        eng.apply_action(sid, "save_files", {"files": CODE_REFERENCE["sec-sqli-parameterise"]})
        out = eng.apply_action(sid, "run", {"command": "run-tests"})
        self.assertEqual(out["rc"], 0)
        self.assertNotIn("FAIL", out["output"])

    def test_syntax_error_is_reported_not_graded_as_pass(self):
        slug = "sec-sqli-parameterise"
        sid = new_session(slug)
        eng.apply_action(sid, "save_files", {"files": {"app.py": "def broken(:\n"}})
        r = results(sid, slug)
        self.assertTrue(all(not x["done"] and "does not load" in x["detail"] for x in r.values()))
        self.assertFalse(eng.validate_secops_lab(sid, slug)[0])

    def test_infinite_loop_times_out_instead_of_hanging_or_passing(self):
        import time
        slug = "sec-sqli-parameterise"
        sid = new_session(slug)
        eng.apply_action(sid, "save_files", {"files": {"app.py": "def find_orders(db, c):\n    while True:\n        pass\n"}})
        t = time.time()
        r = results(sid, slug)
        self.assertLess(time.time() - t, 40)
        self.assertFalse(any(x["done"] for x in r.values()))

    def test_commands_available_per_lab(self):
        for slug, cmds in {"sec-tls-config-hardening": ("nginx", "testssl", "openssl", "curl"), "sec-csp-security-headers": ("csp-eval", "csp-hash", "curl"),
                           "sec-iam-least-privilege-audit": ("iam", "perms"), "sec-secrets-in-history-response": ("git", "gitleaks", "credential"),
                           "dso-sca-dependency-gate-upgrade": ("ci", "pip-audit", "pip"), "dso-signed-image-admission-policy": ("policy",),
                           "dso-typosquat-allowlist-gate": ("pkg", "pkgpolicy", "ci")}.items():
            for c in cmds:
                self.assertIn(c, sl.META[slug]["commands"], f"{slug} lacks `{c}`")

    def test_tls_console_commands_show_real_evidence(self):
        sid = new_session("sec-tls-config-hardening")
        out = eng.apply_action(sid, "run", {"command": "testssl"})["output"]
        self.assertIn("OPEN", out)
        self.assertIn("probe-tls1.0", out)
        out = eng.apply_action(sid, "run", {"command": "openssl s_client -connect shop.acme.test:443 -tls1_1"})["output"]
        self.assertIn("TLSv1.1", out)
        out = eng.apply_action(sid, "run", {"command": "nginx -t"})["output"]
        self.assertIn("syntax is ok", out)
        eng.apply_action(sid, "save_files", {"files": {"nginx.conf": "events {}\nhttp {\n  serverr {}\n}\n"}})
        out = eng.apply_action(sid, "run", {"command": "nginx -t"})
        self.assertEqual(out["rc"], 1)
        self.assertIn('unknown directive "serverr"', out["output"])

    def test_secret_scanner_and_pickaxe_find_the_leak_in_history(self):
        sid = new_session("sec-secrets-in-history-response")
        out = eng.apply_action(sid, "run", {"command": "gitleaks detect --redact"})
        self.assertEqual(out["rc"], 1)
        self.assertIn("aws-access-key-id", out["output"])
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", out["output"])
        out = eng.apply_action(sid, "run", {"command": "git log --oneline -SAKIAIOSFODNN7EXAMPLE"})["output"]
        self.assertEqual(len(out.splitlines()), 2)  # added in one commit, removed in another


class FrontendWiringTests(SimpleTestCase):
    def test_every_engine_action_the_ui_needs_has_a_frontend_caller(self):
        src = (ROOT / "frontend/src/components/secops/SecopsWorkbench.jsx").read_text(encoding="utf-8")
        api = (ROOT / "frontend/src/api/secops.js").read_text(encoding="utf-8")
        for action in ("save_files", "run", "set_active_file"):
            self.assertTrue(f"'{action}'" in src or f"'{action}'" in api, action)
        self.assertIn("SimLabTasksPanel", src)
        self.assertIn("testPrefix=\"secops\"", src)
        self.assertIn("secops: LazySecopsWorkbench", (ROOT / "frontend/src/components/lab/labSimLoader.js").read_text(encoding="utf-8"))
        self.assertIn("secops: 'secops'", (ROOT / "frontend/src/utils/scenarioConsoles.js").read_text(encoding="utf-8"))
        self.assertIn("isSecopsLab", (ROOT / "frontend/src/pages/LabRunner.jsx").read_text(encoding="utf-8"))

    def test_toolbar_commands_exist_in_the_lab(self):
        sl.LABS._load()
        for slug, meta in sl.META.items():
            names = set(meta["commands"]) | {"help", "ls", "cat", "reset", "clear"}
            for label, cmd in meta["toolbar"]:
                self.assertIn(cmd.split()[0], names, f"{slug}: toolbar button {label!r} runs an unknown command")


class DispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech_name = "Security" if slug.startswith("sec-") else "DevSecOps Supply Chain"
        DispatchTests._n = getattr(DispatchTests, "_n", 0) + 1
        tech = self.create_tech(name=f"{tech_name} {DispatchTests._n}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="secops", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id, session.scenario = lab.id, scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        sl.LABS._load()
        for slug in ALL_REF:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertTrue(tasks and not any(t["done"] for t in tasks))
                    ok, why = prov.validate_task(resource_id, slug, tasks[0]["id"])
                    self.assertFalse(ok)
                    self.assertTrue(why)
                    apply_reference(sid, slug)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(prov.validate_task(resource_id, slug, tasks[0]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    eng.drop_session(sid)

    def test_workbench_http_views_state_action_release(self):
        from rest_framework.test import APIClient
        slug = "sec-sqli-parameterise"
        tech = self.create_tech(name="Security http")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="secops", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        client = APIClient()
        client.force_authenticate(self.user)
        base = f"/api/vmware/secops/sessions/{lab.id}/"
        state = client.get(base).json()
        self.assertEqual(state["lab_slug"], slug)
        self.assertEqual(len(state["lab"]["tasks"]), 3)
        self.assertIn("app.py", state["files"])
        r = client.post(base + "action/", {"action": "save_files", "payload": {"files": {"app.py": CODE_REFERENCE[slug]["app.py"]}}}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(all(t["done"] for t in r.json()["state"]["lab"]["tasks"]))
        r = client.post(base + "action/", {"action": "run", "payload": {"command": "run-tests"}}, format="json")
        self.assertEqual(r.json()["rc"], 0)
        r = client.post(base + "action/", {"action": "save_files", "payload": {"files": {"public_tests.py": "x"}}}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("read-only", r.json()["error"])
        other = self.create_user(email="other@example.com") if "email" in self.create_user.__code__.co_varnames else None
        if other is not None:
            c2 = APIClient()
            c2.force_authenticate(other)
            self.assertEqual(c2.get(base).status_code, 404)
        self.assertEqual(client.post(base + "release/", {}, format="json").status_code, 200)
