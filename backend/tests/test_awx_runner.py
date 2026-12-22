"""The ansible-playbook model behind the AWX labs: behaviour follows the documented semantics, so a run is a consequence of the playbook
text, the inventory and the node state."""

import re

from django.test import SimpleTestCase

from apps.vmware_sim import awx_runner as r
from apps.vmware_sim import awx_vault
from apps.vmware_sim import awx_world as w

KEY = w.KEY_OPS


def mknodes(*names, **kw):
    return {n: w.node(n, f"10.0.0.{i + 1}", **kw) for i, n in enumerate(names)}


def mkinv(hosts=("web01", "web02"), groups=None, gvars=None, hvars=None, ivars=None):
    groups = groups or {"webservers": list(hosts)}
    inv = {"hosts": {h: {"vars": dict((hvars or {}).get(h, {})), "groups": [g for g, ms in groups.items() if h in ms], "enabled": True} for h in hosts},
           "groups": {g: {"vars": dict((gvars or {}).get(g, {})), "children": []} for g in groups}, "vars": dict(ivars or {})}
    return inv


def run(pb, *, files=None, nodes=None, inv=None, machine=None, secrets=None, **kw):
    nodes = nodes or mknodes("web01", "web02")
    run_ = r.Run(playbook="site.yml", files={"site.yml": pb, **(files or {})}, inv=inv or mkinv(), nodes=nodes,
                 machine=machine or {"username": "ansible", "ssh_fp": KEY}, vault_secrets=secrets or [], **kw)
    res = run_.execute()
    res["text"] = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(res["lines"]))
    return res


def play(tasks, head="hosts: webservers\n  become: true\n"):
    return "---\n- name: t\n  " + head + "  tasks:\n" + "".join("    " + line + "\n" for line in tasks.strip("\n").split("\n"))


class RunnerTests(SimpleTestCase):
    def test_second_run_is_idempotent_and_check_mode_changes_nothing(self):
        pb = play("- ansible.builtin.package: {name: nginx, state: present}\n- ansible.builtin.copy: {content: hi, dest: /etc/motd}")
        dry = run(pb, check=True)
        self.assertTrue(dry["ok"])
        self.assertGreater(dry["changed"], 0)
        self.assertIsNone(dry["nodes"])
        first = run(pb)
        self.assertGreater(first["changed"], 0)
        again = run(pb, nodes=first["nodes"])
        self.assertEqual(again["changed"], 0)
        self.assertTrue(again["idempotent"])

    def test_variable_precedence_extra_vars_win_over_play_vars_over_group_vars(self):
        files = {}
        base = play("- ansible.builtin.copy: {content: '{{ v }}', dest: /tmp/v}\n")
        inv = mkinv(gvars={"webservers": {"v": "group"}})
        res = run(base, inv=inv)
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/v"]["content"], "group")
        res = run(base.replace("  tasks:", "  vars:\n    v: play\n  tasks:"), inv=inv)
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/v"]["content"], "play")
        res = run(base.replace("  tasks:", "  vars:\n    v: play\n  tasks:"), inv=inv, extra_vars={"v": "extra"})
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/v"]["content"], "extra")
        inv = mkinv(gvars={"webservers": {"v": "group"}}, hvars={"web01": {"v": "host"}})
        res = run(base, inv=inv)
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/v"]["content"], "host")
        self.assertEqual(res["nodes"]["web02"]["files"]["/tmp/v"]["content"], "group")
        del files

    def test_host_patterns(self):
        inv = mkinv(("web01", "web02", "db01"), groups={"webservers": ["web01", "web02"], "dbservers": ["db01"], "canary": ["web01"]})
        m = r.group_members(inv)
        self.assertEqual(r.match_pattern("webservers", inv, m)[0], ["web01", "web02"])
        self.assertEqual(r.match_pattern("webservers:!canary", inv, m)[0], ["web02"])
        self.assertEqual(r.match_pattern("webservers:&canary", inv, m)[0], ["web01"])
        self.assertEqual(r.match_pattern("web*", inv, m)[0], ["web01", "web02"])
        self.assertEqual(r.match_pattern("all:!dbservers", inv, m)[0], ["web01", "web02"])
        self.assertEqual(r.match_pattern("ghost", inv, m), ([], ["ghost"]))

    def test_unmatched_play_pattern_is_a_green_job_with_an_empty_recap_and_unmatched_limit_is_an_error(self):
        res = run(play("- ansible.builtin.ping:\n", head="hosts: nosuchgroup\n"))
        self.assertTrue(res["ok"])
        self.assertEqual(res["recap"], {})
        self.assertIn("skipping: no hosts matched", res["text"])
        res = run(play("- ansible.builtin.ping:\n"), limit="nosuchgroup")
        self.assertFalse(res["ok"])
        self.assertIn("leaves us with no hosts to target", res["text"])

    def test_tags_always_never_and_skip(self):
        pb = play("- ansible.builtin.copy: {content: a, dest: /tmp/a}\n  tags: [a]\n"
                  "- ansible.builtin.copy: {content: b, dest: /tmp/b}\n  tags: [b]\n"
                  "- ansible.builtin.copy: {content: n, dest: /tmp/n}\n  tags: [never, special]\n"
                  "- ansible.builtin.copy: {content: z, dest: /tmp/z}\n  tags: [always]\n"
                  "- ansible.builtin.copy: {content: u, dest: /tmp/u}\n")

        def files(**kw):
            return set(run(pb, **kw)["nodes"]["web01"]["files"])
        self.assertEqual(files(), {"/tmp/a", "/tmp/b", "/tmp/z", "/tmp/u"})
        self.assertEqual(files(tags=["a"]), {"/tmp/a", "/tmp/z"})
        self.assertEqual(files(tags=["special"]), {"/tmp/n", "/tmp/z"})
        self.assertEqual(files(skip_tags=["a"]), {"/tmp/b", "/tmp/z", "/tmp/u"})
        self.assertEqual(files(tags=["a"], skip_tags=["always"]), {"/tmp/a"})

    def test_yaml_errors_quote_the_file_and_line(self):
        bad = "---\n- hosts: all\n  tasks:\n    - name: x\n      ansible.builtin.service:\n        name: nginx\n          state: started\n"
        res = run(bad)
        self.assertFalse(res["ok"])
        self.assertIn("Syntax Error while loading YAML", res["text"])
        self.assertRegex(res["text"], r"line \d+, column \d+")

    def test_a_misindented_argument_reads_as_a_second_action(self):
        bad = play("- name: x\n  ansible.builtin.service:\n    name: nginx\n  state: started\n")
        res = run(bad)
        self.assertFalse(res["ok"])
        self.assertIn("conflicting action statements", res["text"])

    def test_unknown_module_and_play_keyword(self):
        self.assertIn("couldn't resolve module/action 'ansible.builtin.servce'", run(play("- ansible.builtin.servce: {name: x}\n"))["text"])
        res = run("---\n- hosts: all\n  taks: []\n")
        self.assertIn("'taks' is not a valid attribute for a Play", res["text"])

    def test_undefined_variable_and_conditional_messages(self):
        res = run(play("- ansible.builtin.copy: {content: '{{ nope }}', dest: /tmp/x}\n"))
        self.assertFalse(res["ok"])
        self.assertIn("undefined variable", res["text"])
        self.assertIn("'nope' is undefined", res["text"])
        res = run(play("- ansible.builtin.ping:\n  when: ansible_os_family == 'RedHat'\n", head="hosts: webservers\n  gather_facts: false\n"))
        self.assertIn("The conditional check", res["text"])
        self.assertIn("'ansible_os_family' is undefined", res["text"])

    def test_when_is_case_sensitive_and_skips_silently(self):
        res = run(play("- ansible.builtin.copy: {content: x, dest: /tmp/x}\n  when: ansible_os_family == 'redhat'\n"))
        self.assertTrue(res["ok"])
        self.assertIn("skipping: [web01]", res["text"])
        self.assertNotIn("/tmp/x", res["nodes"]["web01"]["files"])

    def test_module_argument_validation(self):
        res = run(play("- ansible.builtin.service: {name: nginx, state: start}\n"))
        self.assertIn("value of state must be one of: reloaded, restarted, started, stopped, got: start", res["text"])
        res = run(play("- ansible.builtin.copy: {dest: /tmp/x, bogus: 1, content: a}\n"))
        self.assertIn("Unsupported parameters", res["text"])
        res = run(play("- ansible.builtin.service: {state: started}\n"))
        self.assertIn("missing required arguments: name", res["text"])

    def test_jinja_runs_in_a_sandbox(self):
        res = run(play("- ansible.builtin.copy: {content: \"{{ ''.__class__.__mro__[1].__subclasses__() }}\", dest: /tmp/x}\n"))
        self.assertFalse(res["ok"])
        res = run(play("- ansible.builtin.copy: {content: \"{% for i in range(10**9) %}x{% endfor %}\", dest: /tmp/x}\n"))
        self.assertFalse(res["ok"])
        res = run(play("- ansible.builtin.copy: {content: \"{{ 'x' * 10**12 }}\", dest: /tmp/x}\n"))
        self.assertFalse(res["ok"])

    def test_denial_of_service_inputs_are_refused_quickly(self):
        import time
        t0 = time.time()
        bomb = "a0: &a0 [x,x]\n" + "".join(f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}]\n" for i in range(1, 30))
        res = run(play("- ansible.builtin.ping:\n"), files={"group_vars/webservers.yml": bomb})
        self.assertFalse(res["ok"])
        self.assertIn("too many aliases", res["text"])
        nested = "{% for i in range(900) %}{% for j in range(900) %}{% for k in range(900) %}x{% endfor %}{% endfor %}{% endfor %}"
        res = run(play(f"- ansible.builtin.copy: {{content: \"{nested}\", dest: /tmp/x}}\n"))
        self.assertFalse(res["ok"])
        macro = "{% macro f(n) %}{% if n > 0 %}{{ f(n-1) }}{{ f(n-1) }}{% endif %}{% endmacro %}{{ f(40) }}"
        res = run(play(f"- ansible.builtin.copy: {{content: \"{macro}\", dest: /tmp/x}}\n"))
        self.assertFalse(res["ok"])
        files = {"loop.yml": "- ansible.builtin.include_tasks: loop.yml\n"}
        res = run("---\n- hosts: webservers\n  become: true\n  tasks:\n    - ansible.builtin.include_tasks: loop.yml\n", files=files)
        self.assertFalse(res["ok"])
        self.assertLess(time.time() - t0, 5)

    def test_vault_decryption_errors_and_laziness(self):
        blob = awx_vault.encrypt("s3cret", "pw", "prod")
        yml = "token: !vault |\n" + "\n".join("  " + ln for ln in blob.splitlines()) + "\n"
        files = {"group_vars/webservers.yml": yml}
        use = play("- ansible.builtin.copy: {content: '{{ token }}', dest: /tmp/t}\n")
        res = run(use, files=files)
        self.assertIn("Attempting to decrypt but no vault secrets found", res["text"])
        res = run(use, files=files, secrets=[{"vault_id": "default", "password": "wrong"}])
        self.assertIn("Decryption failed (no vault secrets were found that could decrypt)", res["text"])
        res = run(use, files=files, secrets=[{"vault_id": "default", "password": "wrong"}, {"vault_id": "prod", "password": "pw"}])
        self.assertTrue(res["ok"])
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/t"]["content"], "s3cret")
        res = run(play("- ansible.builtin.ping:\n"), files=files)      # never referenced: no error
        self.assertTrue(res["ok"])

    def test_no_log_hides_output_and_debug_prints_decrypted_values(self):
        pb = play("- ansible.builtin.debug: {msg: 'the value is hunter2'}\n  no_log: true\n- ansible.builtin.debug: {msg: 'plain hunter3'}\n")
        res = run(pb)
        self.assertNotIn("hunter2", res["text"])
        self.assertIn("censored", res["text"])
        self.assertIn("hunter3", res["text"])

    def test_handlers_fire_once_on_change_and_a_missing_handler_aborts(self):
        pb = ("---\n- hosts: webservers\n  become: true\n  tasks:\n"
              "    - ansible.builtin.package: {name: nginx, state: present}\n"
              "    - ansible.builtin.copy: {content: a, dest: /etc/nginx/nginx.conf}\n      notify: Reload\n"
              "    - ansible.builtin.copy: {content: b, dest: /etc/nginx/conf.d.txt}\n      notify: Reload\n"
              "  handlers:\n    - name: Reload\n      ansible.builtin.service: {name: nginx, state: restarted}\n")
        res = run(pb)
        self.assertEqual([h["handler"] for h in res["handlers"] if h["host"] == "web01"], ["Reload"])
        again = run(pb, nodes=res["nodes"])
        self.assertEqual(again["handlers"], [])
        bad = run(pb.replace("notify: Reload\n      -", "notify: reload\n      -", 1).replace("notify: Reload", "notify: reload"))
        self.assertIn("The requested handler 'reload' was not found", bad["text"])

    def test_a_handler_does_not_run_when_the_notifying_task_is_ok(self):
        pb = ("---\n- hosts: webservers\n  become: true\n  tasks:\n"
              "    - ansible.builtin.package: {name: nginx, state: present}\n"
              "    - ansible.builtin.copy: {content: a, dest: /etc/nginx/nginx.conf}\n      notify: Reload\n"
              "  handlers:\n    - name: Reload\n      ansible.builtin.service: {name: nginx, state: restarted}\n")
        first = run(pb)
        nodes = first["nodes"]
        nodes["web01"]["files"]["/etc/nginx/nginx.conf"]["content"] = "a"
        second = run(pb, nodes=nodes)
        self.assertEqual(second["handlers"], [])

    def test_block_rescue_always(self):
        pb = play("- block:\n    - ansible.builtin.fail: {msg: boom}\n  rescue:\n    - ansible.builtin.copy: {content: r, dest: /tmp/r}\n"
                  "  always:\n    - ansible.builtin.copy: {content: a, dest: /tmp/a}\n")
        res = run(pb)
        self.assertTrue(res["ok"])
        self.assertEqual(set(res["nodes"]["web01"]["files"]), {"/tmp/r", "/tmp/a"})

    def test_privilege_and_login_failures(self):
        pb = play("- ansible.builtin.package: {name: nginx, state: present}\n", head="hosts: webservers\n")
        res = run(pb)
        self.assertIn("This command has to be run under the root user.", res["text"])
        res = run(pb.replace("hosts: webservers\n", "hosts: webservers\n  become: true\n"))
        self.assertTrue(res["ok"])
        res = run(pb, machine={"username": "ansible", "ssh_fp": w.KEY_OLD})
        self.assertIn("Permission denied (publickey", res["text"])
        self.assertEqual(res["rc"], 4)
        res = run(pb.replace("hosts: webservers\n", "hosts: webservers\n  become: true\n"), machine={"username": "deploy", "ssh_fp": w.KEY_DEPLOY})
        self.assertIn("Missing sudo password", res["text"])
        res = run(pb.replace("hosts: webservers\n", "hosts: webservers\n  become: true\n"),
                  machine={"username": "deploy", "ssh_fp": w.KEY_DEPLOY, "become_password_fp": w.pwfp(w.SUDO_OTHER)})
        self.assertIn("Incorrect sudo password", res["text"])
        res = run(pb.replace("hosts: webservers\n", "hosts: webservers\n  become: true\n"),
                  machine={"username": "deploy", "ssh_fp": w.KEY_DEPLOY, "become_password_fp": w.pwfp(w.SUDO_DEPLOY)})
        self.assertTrue(res["ok"])

    def test_command_creates_changed_when_register_and_shell_append(self):
        pb = play("- ansible.builtin.command: touch /var/lib/m\n  args: {creates: /var/lib/m}\n"
                  "- ansible.builtin.shell: echo hi >> /etc/banner\n"
                  "- ansible.builtin.command: whoami\n  register: who\n  changed_when: false\n"
                  "- ansible.builtin.copy: {content: '{{ who.stdout }}', dest: /tmp/who}\n")
        first = run(pb)
        self.assertTrue(first["ok"])
        self.assertEqual(first["nodes"]["web01"]["files"]["/tmp/who"]["content"], "root")
        second = run(pb, nodes=first["nodes"])
        self.assertEqual(second["nodes"]["web01"]["files"]["/etc/banner"]["content"], "hi\nhi\n")   # shell >> is not idempotent
        self.assertGreater(second["changed"], 0)

    def test_lineinfile_rewrites_only_the_last_match_and_diff_is_shown(self):
        nodes = mknodes("web01")
        nodes["web01"]["files"]["/etc/f"] = {"content": "A=1\nA=1\n", "mode": "0644", "owner": "root"}
        pb = play("- ansible.builtin.lineinfile: {path: /etc/f, regexp: '^A=', line: 'A=2'}\n")
        res = run(pb, nodes=nodes, inv=mkinv(("web01",)), diff=True)
        self.assertEqual(res["nodes"]["web01"]["files"]["/etc/f"]["content"], "A=1\nA=2\n")
        self.assertIn("-A=1", res["text"])
        self.assertIn("+A=2", res["text"])

    def test_loops_and_item_output(self):
        res = run(play("- ansible.builtin.copy: {content: '{{ item }}', dest: '/tmp/{{ item }}'}\n  loop: [a, b]\n"))
        self.assertEqual({"/tmp/a", "/tmp/b"}, set(res["nodes"]["web01"]["files"]))
        self.assertIn("(item=a)", res["text"])

    def test_a_failed_task_stops_the_host_and_sets_a_nonzero_rc(self):
        res = run(play("- ansible.builtin.fail: {msg: no}\n- ansible.builtin.copy: {content: x, dest: /tmp/x}\n"))
        self.assertFalse(res["ok"])
        self.assertEqual(res["rc"], 2)
        self.assertNotIn("/tmp/x", res["nodes"]["web01"]["files"])
        self.assertEqual(res["recap"]["web01"]["failed"], 1)

    def test_ignore_errors_counts_ignored(self):
        res = run(play("- ansible.builtin.fail: {msg: no}\n  ignore_errors: true\n- ansible.builtin.copy: {content: x, dest: /tmp/x}\n"))
        self.assertTrue(res["ok"])
        self.assertEqual(res["recap"]["web01"]["ignored"], 1)

    def test_role_and_include_tasks_from_the_project(self):
        files = {"roles/base/tasks/main.yml": "- ansible.builtin.copy: {content: '{{ greeting }}', dest: /tmp/g}\n",
                 "roles/base/defaults/main.yml": "greeting: hello\n", "extra.yml": "- ansible.builtin.copy: {content: e, dest: /tmp/e}\n"}
        pb = "---\n- hosts: webservers\n  become: true\n  roles:\n    - base\n  tasks:\n    - ansible.builtin.include_tasks: extra.yml\n"
        res = run(pb, files=files)
        self.assertTrue(res["ok"], res["text"])
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/g"]["content"], "hello")
        self.assertIn("/tmp/e", res["nodes"]["web01"]["files"])
        self.assertIn("was not found", run("---\n- hosts: all\n  roles: [ghost]\n")["text"])
