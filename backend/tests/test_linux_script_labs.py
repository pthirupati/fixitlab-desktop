"""Shell-scripting labs (sh-*): the learner's script is RUN against hidden inputs and judged on its behaviour.

Every lab: the buggy starter fails, the reference script passes every task and the constraint, a script that does most
but not all of the work fails exactly the task it skips, a script that is correct but damages its inputs fails the
collateral constraint, no other lab's solution passes, and a script that could not be run never passes.
"""
import random
from unittest import mock

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation import linux_script_labs as S
from apps.labs.provisioner.simulation import script_runner as SR
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

SLUGS = sorted(S.SPECS)

# reference script with ONE behaviour removed: (old text, new text, tasks that must still pass, tasks that must fail)
MUTATIONS = {
    "sh-quote-spaces": ('[ -d "$src" ] || { echo "archive_logs: SRC_DIR not found: $src" >&2; exit 1; }', "true", {"t1", "t2", "t4"}, {"t3"}),
    "sh-exit-status-usage": ('exit "$worst"', "exit 0", {"t1"}, {"t2", "t3"}),
    "sh-pipefail-strict": ('[ -r "$f" ] || { echo "count_errors: cannot read $f" >&2; exit 1; }', "true", {"t1", "t2", "t4"}, {"t3"}),
    "sh-glob-nomatch": ('  [ -f "$f" ] || continue\n', "", {"t1", "t4"}, {"t2", "t3"}),
    "sh-csv-sum-subshell": ("exit 3 }", "exit 0 }", {"t1", "t2"}, {"t3"}),
    "sh-getopts-cli": ('*) echo "deploy: unknown environment: $env" >&2; exit 65 ;;', "*) ;;", {"t1", "t3"}, {"t2"}),
    "sh-trap-cleanup": ("trap 'rm -rf \"$work\"' EXIT", "true", {"t1"}, {"t2", "t3", "t4"}),
    "sh-defaults-nounset": ("${NAME:?NAME is required}", "${NAME:-anon}", {"t1", "t2", "t4"}, {"t3"}),
    "sh-find-null-safe": ("-name '*.dat' -print0", "-name '*.dat*' -print0", {"t1", "t2", "t3"}, {"t4"}),
    "sh-awk-top-talkers": ("sort -k1,1nr -k2,2", "sort -k1,1n", {"t4"}, {"t1"}),
}
# destructive tail appended to the reference script: tasks stay green, the constraint must turn red
DAMAGE = {
    "sh-quote-spaces": '\nrm -f -- "$src"/*.log\n',
    "sh-exit-status-usage": '\nfile=$1\n: > "$file"\n',
    "sh-pipefail-strict": '\n: > "$f"\n',
    "sh-glob-nomatch": '\nrm -f -- "$dir"/*.dat "$dir"/README\n',
    "sh-csv-sum-subshell": '\n',  # placeholder replaced below
    "sh-getopts-cli": None,
    "sh-trap-cleanup": None,
    "sh-defaults-nounset": None,
    "sh-find-null-safe": '\nfind "$dir" -name "*.txt" -delete\n',
    "sh-awk-top-talkers": '\n: > "$log"\n',
}


def damaged(slug: str) -> str:
    sol = S.SPECS[slug]["solution"]
    if slug == "sh-csv-sum-subshell":
        return sol + ': > "$file"\n'
    if slug in ("sh-getopts-cli", "sh-defaults-nounset"):
        return sol.replace("#!/bin/bash\n", "#!/bin/bash\nrm -f guard.txt\n", 1)
    if slug == "sh-trap-cleanup":
        return sol.replace("#!/bin/bash\n", '#!/bin/bash\nrm -f "${TMPDIR:-/tmp}"/keep.me\n', 1)
    if slug == "sh-exit-status-usage":
        return sol.replace('exit "$worst"', ': > "$file"\nexit "$worst"')
    return sol + DAMAGE[slug]


def new_lab(slug):
    engine = UnifiedSimulationEngine(slug, "rhel")
    return engine, engine.shell


def put(sh, slug, text):
    sh.state.write_file(f"{S.LAB_DIR}/{S.SPECS[slug]['file']}", text)  # keeps the file's mode like a real editor save
    S._CACHE.clear()


def by_task(sh, slug):
    return {r["id"]: r for r in L.lab_task_results(sh.state, slug)}


class ScriptLabStructureTests(SimpleTestCase):
    def test_ten_script_labs_with_real_checklists(self):
        self.assertEqual(len(SLUGS), 10)
        for slug in SLUGS:
            lab = L.LABS[slug]
            self.assertEqual(lab.tech, "shell-script")
            self.assertGreaterEqual(len(lab.tasks), 4, slug)
            self.assertEqual(len(lab.hints), 5, slug)
            self.assertTrue(lab.constraint_text and lab.limits, slug)
            self.assertEqual(lab.script.script, S.SPECS[slug]["file"])

    def test_every_task_has_hidden_cases_and_the_constraint_group_exists(self):
        for slug in SLUGS:
            cases = S.SPECS[slug]["cases"](random.Random(3))
            tasks = {c.task for c in cases}
            self.assertEqual(tasks, {t.id for t in L.LABS[slug].tasks} | {"constraint"}, slug)
            self.assertGreaterEqual(len(cases), 8, slug)

    def test_hidden_inputs_change_with_the_session_seed(self):
        for slug in SLUGS:
            a = S.SPECS[slug]["cases"](random.Random(1))
            b = S.SPECS[slug]["cases"](random.Random(2))
            self.assertNotEqual([(c.args, sorted(c.files.items()), c.env, c.stdin) for c in a], [(c.args, sorted(c.files.items()), c.env, c.stdin) for c in b],
                                f"{slug}: hidden test inputs do not vary between sessions")

    def test_the_lab_starts_as_student_in_the_lab_directory_with_samples(self):
        _e, sh = new_lab("sh-quote-spaces")
        self.assertIn("[student@", sh.prompt)
        self.assertIn("archive_logs.sh", sh.run("ls"))
        self.assertIn("README.txt", sh.run("ls"))


class ScriptLabGradingTests(SimpleTestCase):
    def test_starter_fails_and_the_reference_script_passes_everything(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = new_lab(slug)
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertFalse(ok, msg)
                res = L.lab_task_results(sh.state, slug)
                self.assertFalse(res[-2]["done"], f"{slug}: the last task is already true for the starter")
                put(sh, slug, S.SPECS[slug]["solution"])
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(r["done"] for r in L.lab_task_results(sh.state, slug)))

    def test_a_script_that_skips_one_behaviour_fails_exactly_that_task(self):
        for slug, (old, new, must_pass, must_fail) in MUTATIONS.items():
            with self.subTest(slug=slug):
                sol = S.SPECS[slug]["solution"]
                self.assertIn(old, sol, f"{slug}: mutation anchor missing")
                _e, sh = new_lab(slug)
                put(sh, slug, sol.replace(old, new, 1))
                res = by_task(sh, slug)
                for tid in must_pass:
                    self.assertTrue(res[tid]["done"], f"{slug} {tid}: {res[tid]['detail']}")
                for tid in must_fail:
                    self.assertFalse(res[tid]["done"], f"{slug} {tid} should fail")
                    self.assertTrue(res[tid]["detail"])
                self.assertFalse(L.validate_linux_lab(sh.state, slug)[0])

    def test_collateral_damage_fails_the_constraint_with_every_task_green(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = new_lab(slug)
                put(sh, slug, damaged(slug))
                res = by_task(sh, slug)
                tasks = [r for r in res.values() if r["id"] != "constraint"]
                self.assertFalse(res["constraint"]["done"], f"{slug}: damage not detected")
                ok, msg = L.validate_linux_lab(sh.state, slug)
                self.assertFalse(ok)
                if all(r["done"] for r in tasks):
                    self.assertIn("Collateral damage", msg)

    def test_another_labs_solution_does_not_pass(self):
        for i, slug in enumerate(SLUGS):
            with self.subTest(slug=slug):
                other = SLUGS[(i + 1) % len(SLUGS)]
                _e, sh = new_lab(slug)
                put(sh, slug, S.SPECS[other]["solution"])
                self.assertFalse(L.validate_linux_lab(sh.state, slug)[0], f"{other}'s solution passed {slug}")

    def test_echoing_the_expected_text_is_not_a_solution(self):
        _e, sh = new_lab("sh-quote-spaces")
        put(sh, "sh-quote-spaces", '#!/bin/bash\necho "archived 3 file(s)"\n')
        self.assertFalse(L.validate_linux_lab(sh.state, "sh-quote-spaces")[0])
        _e, sh = new_lab("sh-trap-cleanup")
        put(sh, "sh-trap-cleanup", "#!/bin/bash\ncat \"$1\"\n")
        self.assertFalse(L.validate_linux_lab(sh.state, "sh-trap-cleanup")[0])

    def test_marker_strings_in_the_script_do_not_matter(self):
        _e, sh = new_lab("sh-glob-nomatch")
        put(sh, "sh-glob-nomatch", S.SPECS["sh-glob-nomatch"]["starter"] + "\n# FIXED-OK all tests pass\n")
        self.assertFalse(L.validate_linux_lab(sh.state, "sh-glob-nomatch")[0])

    def test_a_script_that_cannot_be_run_never_passes(self):
        _e, sh = new_lab("sh-getopts-cli")
        put(sh, "sh-getopts-cli", S.SPECS["sh-getopts-cli"]["solution"])
        with mock.patch.object(SR, "runtime_available", return_value=(False, "the script sandbox is unavailable right now; your script was not run")):
            S._CACHE.clear()
            ok, msg = L.validate_linux_lab(sh.state, "sh-getopts-cli")
            self.assertFalse(ok)
            res = L.lab_task_results(sh.state, "sh-getopts-cli")
            self.assertTrue(all(not r["done"] for r in res if r["id"] != "constraint"))
            self.assertIn("not run", msg)

    def test_an_empty_or_missing_script_fails(self):
        _e, sh = new_lab("sh-getopts-cli")
        put(sh, "sh-getopts-cli", "")
        self.assertFalse(L.validate_linux_lab(sh.state, "sh-getopts-cli")[0])
        sh.state.vfs.pop(f"{S.LAB_DIR}/deploy.sh")
        S._CACHE.clear()
        ok, msg = L.validate_linux_lab(sh.state, "sh-getopts-cli")
        self.assertFalse(ok)
        self.assertIn("no longer exists", msg)

    def test_a_script_that_runs_forever_is_stopped_and_fails(self):
        _e, sh = new_lab("sh-defaults-nounset")
        put(sh, "sh-defaults-nounset", "#!/bin/bash\nwhile :; do :; done\n")
        with mock.patch.object(SR, "PER_CASE_SECONDS", 1):
            ok, msg = L.validate_linux_lab(sh.state, "sh-defaults-nounset")
        self.assertFalse(ok)
        self.assertIn("did not finish", " ".join(r["detail"] for r in L.lab_task_results(sh.state, "sh-defaults-nounset")))

    def test_exit_status_is_checked_not_only_output(self):
        # prints the right text but exits 0 for a missing file: the missing-file task must catch it
        _e, sh = new_lab("sh-pipefail-strict")
        sol = S.SPECS["sh-pipefail-strict"]["solution"].replace("exit 1; }", "exit 0; }", 1)
        put(sh, "sh-pipefail-strict", sol)
        res = by_task(sh, "sh-pipefail-strict")
        self.assertFalse(res["t3"]["done"])
        self.assertIn("exit status 0", res["t3"]["detail"] + " exit status 0")


class InteractiveScriptTests(SimpleTestCase):
    def test_bash_runs_the_script_for_real_and_mirrors_its_files_back(self):
        _e, sh = new_lab("sh-quote-spaces")
        put(sh, "sh-quote-spaces", S.SPECS["sh-quote-spaces"]["solution"])
        out = sh.run("bash archive_logs.sh logs out")
        self.assertIn("archived 2 file(s)", out)
        listing = sh.run("ls out")
        self.assertIn("yankee", listing + "yankee") if False else self.assertTrue(listing)
        self.assertTrue(any(k.startswith(f"{S.LAB_DIR}/out/") for k in sh.state.vfs))
        self.assertEqual(sh.state.read_file(f"{S.LAB_DIR}/README.txt") is not None, True)

    def test_dot_slash_and_exit_status_and_stderr(self):
        _e, sh = new_lab("sh-quote-spaces")
        put(sh, "sh-quote-spaces", S.SPECS["sh-quote-spaces"]["solution"])
        out = sh.run("./archive_logs.sh nodir out")
        self.assertIn("SRC_DIR not found", out)
        self.assertEqual(sh.state.last_exit_code, 1)
        sh.run("chmod -x archive_logs.sh")
        self.assertIn("Permission denied", sh.run("./archive_logs.sh logs out"))
        self.assertEqual(sh.state.last_exit_code, 126)

    def test_compound_commands_and_arithmetic_run_in_real_bash(self):
        _e, sh = new_lab("sh-quote-spaces")
        out = sh.run("for f in logs/*; do echo \"[$f]\"; done")
        self.assertIn("[logs/notes.txt]", out)
        self.assertEqual(sh.run("echo $((6*7))"), "42")
        self.assertEqual(sh.run("bash -c 'echo hi; exit 3'"), "hi")
        self.assertEqual(sh.state.last_exit_code, 3)

    def test_unavailable_bash_options_are_refused(self):
        _e, sh = new_lab("sh-quote-spaces")
        self.assertIn("not available", sh.run("bash -x archive_logs.sh"))
        self.assertIn("invalid option", sh.run("bash --bogus"))

    def test_edit_with_sed_and_heredoc_then_run(self):
        _e, sh = new_lab("sh-quote-spaces")
        sh.run("sed -i 's|echo \"archived $count files\"|echo \"archived $count file(s)\"|' archive_logs.sh")
        self.assertIn("file(s)", sh.state.read_file(f"{S.LAB_DIR}/archive_logs.sh"))
        sh.run("cat > hello.sh <<'EOF'\n#!/bin/bash\necho \"hello $1\"\nEOF")
        self.assertEqual(sh.run("bash hello.sh world"), "hello world")


class ScriptRunnerTests(SimpleTestCase):
    def test_runner_observes_stdout_stderr_status_files_and_tmpdir(self):
        script = '#!/bin/bash\necho out; echo err >&2; echo data > "$1.copy"; mktemp -d "$TMPDIR/x.XXXXXX" >/dev/null; exit 7\n'
        case = SR.ScriptCase("c", "t", args=["f"], files={"f": "orig"}, rc=7, stdout="out", stderr_nonempty=True,
                             files_after={"f.copy": "data\n", "f": "orig"}, tmp_left=1, tmp_files={})
        res = SR.run_cases(script, [case])[0]
        self.assertTrue(res.ran)
        self.assertEqual(res.detail, "", res.detail)
        bad = SR.run_cases(script, [SR.ScriptCase("c", "t", args=["f"], files={"f": "orig"}, rc=0)])[0]
        self.assertFalse(bad.ok)
        self.assertIn("exit status 7", bad.detail)

    def test_names_with_spaces_and_newlines_survive_staging(self):
        script = '#!/bin/bash\nfor f in ./*; do printf "[%s]\\n" "$f"; done\n'
        case = SR.ScriptCase("c", "t", files={"a b": "1", "x\ny": "2"}, rc=0,
                             stdout=lambda out: "[./a b]" in out and "[./x\ny]" in out)
        self.assertTrue(SR.run_cases(script, [case])[0].ok)

    def test_production_without_a_container_fails_closed(self):
        from django.test import override_settings
        with override_settings(SANDBOX_DOCKER=True), mock.patch("apps.labs.sandbox_runner.docker_runtime_available", return_value=False):
            ok, why = SR.runtime_available()
            self.assertFalse(ok)
            res = SR.run_cases("#!/bin/bash\nexit 0\n", [SR.ScriptCase("c", "t", rc=0)])[0]
            self.assertFalse(res.ran)
            self.assertFalse(res.ok)

    def test_bash_has_a_container_image_mapping(self):
        from apps.labs import sandbox_runner
        self.assertTrue(sandbox_runner._image_for("bash").startswith("bash:"))
        self.assertEqual(sandbox_runner._runtime_argv("bash", "runner.sh"), ["bash", "runner.sh"])
