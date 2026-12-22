"""The ansible-playbook model behind the AWX labs, second generation: serial and failure policy, delegation, handlers, loops, lookups,
roles, modules, and --start-at-task / --syntax-check / --list-* modes."""

import re

from django.test import SimpleTestCase

from apps.vmware_sim import awx_runner as r
from apps.vmware_sim import awx_world as w

KEY = w.KEY_OPS
HEAD = "---\n- hosts: webservers\n  become: true\n"


def nodes(*names, **kw):
    return {n: w.node(n, f"10.0.0.{i + 1}", **kw) for i, n in enumerate(names)}


def inv(hosts=("web01", "web02", "web03"), extra_groups=None):
    groups = {"webservers": {"vars": {}, "children": []}}
    groups.update(extra_groups or {})
    return {"hosts": {h: {"vars": {}, "groups": ["webservers"], "enabled": True} for h in hosts}, "groups": groups, "vars": {}}


def run(pb, files=None, hosts=("web01", "web02", "web03"), node_map=None, **kw):
    res = r.Run(playbook="site.yml", files={"site.yml": pb, **(files or {})}, inv=kw.pop("inventory", inv(hosts)), nodes=node_map or nodes(*hosts),
                machine={"username": "ansible", "ssh_fp": KEY}, vault_secrets=[], **kw).execute()
    res["text"] = re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(res["lines"]))
    return res


def play(tasks, head=HEAD):
    return head + "  tasks:\n" + "".join("    " + line + "\n" for line in tasks.strip("\n").split("\n"))


class FailurePolicyTests(SimpleTestCase):
    FAIL01 = "- fail: {msg: boom}\n  when: inventory_hostname == 'web01'\n- debug: {msg: after}"

    def test_serial_runs_the_whole_play_per_batch(self):
        res = run(HEAD.replace("true\n", "true\n  serial: 1\n") + "  tasks:\n    - debug: {msg: hi}\n")
        order = [m.group(1) for m in re.finditer(r"ok: \[(web0\d)\] => ", res["text"])]
        self.assertEqual(order, ["web01", "web02", "web03"])
        self.assertEqual(res["text"].count("serial batch"), 3)

    def test_serial_list_and_percentage(self):
        res = run(HEAD.replace("true\n", "true\n  serial: ['34%', '100%']\n") + "  tasks:\n    - debug: {msg: hi}\n")
        self.assertIn("(serial batch: web01)", res["text"])
        self.assertIn("(serial batch: web02, web03)", res["text"])

    def test_a_batch_where_every_host_fails_ends_the_play(self):
        res = run(HEAD.replace("true\n", "true\n  serial: 1\n") + "  tasks:\n    " + self.FAIL01.replace("\n", "\n    ") + "\n")
        self.assertFalse(res["ok"])
        self.assertEqual({t["host"] for t in res["tasks"]}, {"web01"})
        self.assertIn("NO MORE HOSTS LEFT", res["text"])

    def test_without_serial_the_other_hosts_carry_on(self):
        res = run(play(self.FAIL01))
        self.assertEqual(res["recap"]["web01"]["failed"], 1)
        self.assertIn("ok: [web02] => {\"changed\": false, \"msg\": \"after\"}", res["text"])

    def test_max_fail_percentage_aborts_the_play(self):
        res = run(HEAD.replace("true\n", "true\n  max_fail_percentage: 30\n") + "  tasks:\n    " + self.FAIL01.replace("\n", "\n    ") + "\n")
        self.assertNotIn("after", res["text"].replace("after-", ""))
        res = run(HEAD.replace("true\n", "true\n  max_fail_percentage: 40\n") + "  tasks:\n    " + self.FAIL01.replace("\n", "\n    ") + "\n")
        self.assertIn('"msg": "after"', res["text"])

    def test_any_errors_fatal_stops_every_host(self):
        res = run(HEAD.replace("true\n", "true\n  any_errors_fatal: true\n") + "  tasks:\n    " + self.FAIL01.replace("\n", "\n    ") + "\n")
        self.assertNotIn('"msg": "after"', res["text"])
        res2 = run(HEAD + "  tasks:\n    - fail: {msg: boom}\n      when: inventory_hostname == 'web01'\n      any_errors_fatal: true\n    - debug: {msg: later}\n")
        self.assertNotIn("later", res2["text"])

    def test_failed_hosts_stay_out_of_later_plays(self):
        pb = play("- fail: {msg: boom}\n  when: inventory_hostname == 'web01'") + HEAD[4:] + "  tasks:\n    - debug: {msg: second}\n"
        res = run(pb)
        later = res["text"].split("PLAY [webservers]")[2]
        self.assertNotIn("[web01]", later.split("PLAY RECAP")[0])
        self.assertIn("[web02]", later)

    def test_ignore_errors_counts_as_ignored_not_failed(self):
        res = run(play("- command: /bin/false\n  ignore_errors: true\n- debug: {msg: after}"))
        self.assertTrue(res["ok"])
        self.assertEqual(res["recap"]["web01"]["ignored"], 1)
        self.assertEqual(res["recap"]["web01"]["failed"], 0)

    def test_force_handlers_runs_handlers_after_a_failure(self):
        pb = HEAD.replace("true\n", "true\n  force_handlers: true\n") + "  tasks:\n    - copy: {content: x, dest: /etc/motd}\n      notify: h\n    - fail: {msg: x}\n  handlers:\n    - name: h\n      debug: {msg: handler-ran}\n"
        self.assertIn("handler-ran", run(pb)["text"])
        self.assertNotIn("handler-ran", run(pb.replace("  force_handlers: true\n", ""))["text"])
        self.assertIn("handler-ran", run(pb.replace("  force_handlers: true\n", ""), force_handlers=True)["text"])


class BlocksHandlersTests(SimpleTestCase):
    def test_block_when_skips_the_block_and_its_children(self):
        res = run(play("- block:\n    - debug: {msg: inside}\n  when: false"))
        self.assertNotIn("inside", res["text"])
        self.assertEqual(res["recap"]["web01"]["skipped"], 1)

    def test_block_attributes_are_inherited(self):
        res = run(play("- block:\n    - command: /bin/false\n  ignore_errors: true\n- debug: {msg: after}"))
        self.assertTrue(res["ok"])

    def test_rescue_sets_failed_task_and_result_and_recovers(self):
        res = run(play("- block:\n    - fail: {msg: boom}\n  rescue:\n    - debug: {msg: 'got {{ ansible_failed_result.msg }} in {{ ansible_failed_task.name }}'}\n  always:\n    - debug: {msg: always}"))
        self.assertTrue(res["ok"])
        self.assertIn("got boom in fail", res["text"])
        self.assertEqual(res["recap"]["web01"]["rescued"], 1)
        self.assertEqual(res["recap"]["web01"]["failed"], 0)

    def test_always_runs_for_failed_hosts_too(self):
        res = run(play("- block:\n    - fail: {msg: boom}\n  always:\n    - debug: {msg: cleanup}"))
        self.assertFalse(res["ok"])
        self.assertIn("cleanup", res["text"])

    def test_handlers_listen_runs_every_listener_once(self):
        pb = play("- copy: {content: x, dest: /etc/motd}\n  notify: topic") + "  handlers:\n    - {name: a, debug: {msg: ran-a}, listen: topic}\n    - {name: b, debug: {msg: ran-b}, listen: topic}\n"
        text = run(pb, hosts=("web01",))["text"]
        self.assertIn("ran-a", text)
        self.assertIn("ran-b", text)

    def test_flush_handlers_runs_them_mid_play_and_unknown_notify_is_an_error(self):
        pb = play("- copy: {content: x, dest: /etc/motd}\n  notify: h\n- meta: flush_handlers\n- debug: {msg: after-flush}") + "  handlers:\n    - name: h\n      debug: {msg: handled}\n"
        text = run(pb, hosts=("web01",))["text"]
        self.assertLess(text.index("handled"), text.index("after-flush"))
        bad = run(play("- copy: {content: x, dest: /etc/motd}\n  notify: nope"), hosts=("web01",))
        self.assertIn("requested handler 'nope' was not found", bad["text"])

    def test_pre_tasks_flush_before_the_main_tasks(self):
        pb = HEAD + "  pre_tasks:\n    - copy: {content: x, dest: /etc/motd}\n      notify: h\n  tasks:\n    - debug: {msg: main}\n  handlers:\n    - name: h\n      debug: {msg: pre-handler}\n"
        text = run(pb, hosts=("web01",))["text"]
        self.assertLess(text.index("pre-handler"), text.index('"msg": "main"'))

    def test_a_failing_handler_is_a_failure(self):
        pb = play("- copy: {content: x, dest: /etc/motd}\n  notify: h") + "  handlers:\n    - name: h\n      fail: {msg: handler-boom}\n"
        res = run(pb, hosts=("web01",))
        self.assertFalse(res["ok"])
        self.assertEqual(res["recap"]["web01"]["failed"], 1)


class DelegationAndHostsTests(SimpleTestCase):
    def test_delegate_to_runs_on_the_target_with_the_callers_variables(self):
        node_map = nodes("web01", "web02", "lb01")
        node_map["lb01"]["dirs"] = ["/var/lib/lb"]
        pb = HEAD.replace("webservers", "webservers") + "  tasks:\n    - shell: echo '{{ inventory_hostname }} DRAIN' >> /var/lib/lb/log\n      delegate_to: lb01\n"
        res = run(pb, hosts=("web01", "web02"), node_map=node_map)
        self.assertTrue(res["ok"], res["text"])
        self.assertEqual(res["nodes"]["lb01"]["files"]["/var/lib/lb/log"]["content"], "web01 DRAIN\nweb02 DRAIN\n")
        self.assertNotIn("/var/lib/lb/log", res["nodes"]["web01"]["files"])
        self.assertIn("web01 -> lb01", res["text"])

    def test_delegate_to_localhost_runs_on_the_controller_not_a_node(self):
        res = run(play("- command: echo hi\n  delegate_to: localhost\n  register: o\n- debug: {var: o.stdout}"), hosts=("web01",))
        self.assertTrue(res["ok"], res["text"])
        self.assertNotIn("localhost", res["nodes"])

    def test_implicit_localhost_does_not_match_all(self):
        pb = "---\n- hosts: localhost\n  connection: local\n  gather_facts: false\n  tasks:\n    - debug: {msg: here}\n- hosts: all\n  gather_facts: false\n  tasks:\n    - debug: {msg: there}\n"
        res = run(pb, hosts=("web01",))
        self.assertIn("provided hosts list is empty", res["text"])
        self.assertIn("ok: [localhost]", res["text"])
        self.assertEqual(res["text"].count("ok: [localhost]"), 1)

    def test_run_once_runs_once_and_shares_the_registered_result(self):
        pb = play("- command: echo once\n  register: o\n  run_once: true\n- debug: {msg: '{{ o.stdout }}'}")
        res = run(pb)
        self.assertEqual(res["text"].count("changed: [web01]"), 1)
        self.assertEqual(res["text"].count("changed: [web02]"), 0)
        self.assertEqual(res["text"].count('"msg": "once"'), 3)

    def test_add_host_and_group_by(self):
        pb = play("- add_host: {name: web03, groups: extra}\n  run_once: true\n- group_by: {key: 'os_{{ ansible_os_family }}'}") + \
            "- hosts: extra\n  gather_facts: false\n  tasks:\n    - debug: {msg: in-extra}\n- hosts: os_RedHat\n  gather_facts: false\n  tasks:\n    - debug: {msg: in-os}\n"
        res = run(pb, hosts=("web01", "web02", "web03"))
        self.assertIn("in-extra", res["text"])
        self.assertEqual(res["text"].count("in-os"), 3)


class LoopsLookupsFiltersTests(SimpleTestCase):
    def msgs(self, tasks, **kw):
        res = run(play(tasks), hosts=("web01",), **kw)
        return res, re.findall(r'"msg": ("[^"]*"|\[[^\]]*\]|\d+)', res["text"])

    def test_with_dict_nested_sequence_subelements(self):
        _, m = self.msgs("- debug: {msg: '{{ item.key }}={{ item.value }}'}\n  with_dict: {a: 1, b: 2}")
        self.assertEqual(m, ['"a=1"', '"b=2"'])
        _, m = self.msgs("- debug: {msg: '{{ item.0 }}{{ item.1 }}'}\n  with_nested: [[a, b], [1, 2]]")
        self.assertEqual(m, ['"a1"', '"a2"', '"b1"', '"b2"'])
        _, m = self.msgs("- debug: {msg: '{{ item }}'}\n  with_sequence: start=1 end=3 format=n%02d")
        self.assertEqual(m, ['"n01"', '"n02"', '"n03"'])

    def test_loop_must_be_a_list_and_when_sees_the_item(self):
        res, _ = self.msgs("- debug: {msg: x}\n  loop: '{{ d }}'\n  vars: {d: {a: 1}}")
        self.assertIn("Invalid data passed to 'loop'", res["text"])
        res, m = self.msgs("- debug: {msg: '{{ item }}'}\n  loop: [1, 2, 3]\n  when: item > 1")
        self.assertEqual(m, ["2", "3"])
        self.assertIn("skipping: [web01] => (item=1)", res["text"])

    def test_loop_control_label_and_index(self):
        res, m = self.msgs("- debug: {msg: '{{ i }}'}\n  loop: [{n: a}, {n: b}]\n  loop_control: {label: '{{ item.n }}', index_var: i}")
        self.assertEqual(m, ["0", "1"])
        self.assertIn("(item=a)", res["text"])

    def test_a_failed_item_does_not_stop_the_other_items(self):
        res, _ = self.msgs("- command: 'test -f /nope'\n  loop: [1, 2]\n  ignore_errors: true")
        self.assertEqual(res["text"].count("FAILED!"), 2)

    def test_lookups_and_query(self):
        _, m = self.msgs("- debug: {msg: \"{{ lookup('env', 'HOME') }}|{{ lookup('file', 'f.txt') }}|{{ query('items', [1, 2]) }}\"}", files={"f.txt": "filed\n"})
        self.assertEqual(m, ['"/runner|filed|[1, 2]"'])
        res, _ = self.msgs("- debug: {msg: \"{{ lookup('pipe', 'id') }}\"}")
        self.assertIn("not available in the training model", res["text"])
        res, _ = self.msgs("- debug: {msg: \"{{ lookup('file', 'missing') }}\"}")
        self.assertIn("could not locate file", res["text"])

    def test_common_filters(self):
        _, m = self.msgs("- debug:\n    msg: \"{{ d | dict2items | map(attribute='key') | list }}|{{ 'a,b' | split(',') }}|{{ [3, 1, 2] | sort | join('-') }}|{{ {'a': 1} | combine({'b': 2}) }}|{{ 'x' | b64encode | b64decode }}|{{ [1, [2]] | flatten }}|{{ u | default('dflt') }}\"\n  vars: {d: {k1: 1, k2: 2}}")
        self.assertEqual(m, ['"[\'k1\', \'k2\']|[\'a\', \'b\']|1-2-3|{\'a\': 1, \'b\': 2}|x|[1, 2]|dflt"'])

    def test_to_nice_yaml_accepts_play_data(self):
        _, m = self.msgs("- debug: {msg: \"{{ d | to_nice_yaml }}\"}\n  vars: {d: {a: 1}}")
        self.assertEqual(m, ['"a: 1\\n"'])

    def test_omit_drops_the_option(self):
        res = run(play("- copy: {content: x, dest: /tmp/f, mode: \"{{ omit }}\"}"), hosts=("web01",))
        self.assertTrue(res["ok"], res["text"])
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/f"]["mode"], "0644")

    def test_trailing_newline_after_a_single_expression_is_preserved(self):
        res = run(play("- copy: {content: \"{{ v }}\\n\", dest: /tmp/f}\n  vars: {v: hi}"), hosts=("web01",))
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/f"]["content"], "hi\n")

    def test_native_types_survive_a_lone_expression(self):
        _, m = self.msgs("- debug: {msg: '{{ l }}'}\n  vars: {l: [1, 2]}")
        self.assertEqual(m, ["[1, 2]"])


class RolesVarsFactsTests(SimpleTestCase):
    FILES = {"roles/r1/defaults/main.yml": "port: 80\n", "roles/r1/tasks/main.yml": "- debug: {var: port}\n- template: {src: t.j2, dest: /tmp/t}\n",
             "roles/r1/templates/t.j2": "port={{ port }}\n", "group_vars/all.yml": "port: 8080\n"}

    def test_role_defaults_lose_to_group_vars_and_templates_come_from_the_role(self):
        res = run(HEAD + "  gather_facts: false\n  roles: [r1]\n", files=self.FILES, hosts=("web01",))
        self.assertTrue(res["ok"], res["text"])
        self.assertIn('"port": 8080', res["text"])
        self.assertEqual(res["nodes"]["web01"]["files"]["/tmp/t"]["content"], "port=8080\n")

    def test_role_vars_beat_group_vars_and_extra_vars_beat_everything(self):
        files = {**self.FILES, "roles/r1/vars/main.yml": "port: 9\n"}
        self.assertIn('"port": 9', run(HEAD + "  gather_facts: false\n  roles: [r1]\n", files=files, hosts=("web01",))["text"])
        self.assertIn('"port": 1', run(HEAD + "  gather_facts: false\n  roles: [r1]\n", files=files, hosts=("web01",), extra_vars={"port": 1})["text"])

    def test_include_role_import_role_include_vars_and_include_tasks(self):
        files = {**self.FILES, "extra.yml": "foo: bar\n", "more.yml": "- debug: {msg: from-include}\n"}
        pb = play("- include_role: {name: r1}\n- import_role: {name: r1}\n- include_vars: extra.yml\n- debug: {var: foo}\n- include_tasks: more.yml")
        res = run(pb, files=files, hosts=("web01",))
        self.assertTrue(res["ok"], res["text"])
        self.assertIn('"foo": "bar"', res["text"])
        self.assertIn("from-include", res["text"])

    def test_missing_role_and_missing_include_are_clear_errors(self):
        self.assertIn("the role 'nope' was not found", run(HEAD + "  roles: [nope]\n", hosts=("web01",))["text"])
        self.assertIn("Could not find or access 'x.yml'", run(play("- include_tasks: x.yml"), hosts=("web01",))["text"])

    def test_facts_and_custom_facts(self):
        node_map = nodes("web01", facts={"mem_mb": 8000, "vcpus": 4})
        node_map["web01"]["files"]["/etc/ansible/facts.d/tier.fact"] = {"content": "[general]\nrole=canary\n", "mode": "0644", "owner": "root"}
        res = run(play("- debug: {msg: '{{ ansible_memtotal_mb }} {{ ansible_processor_vcpus }} {{ ansible_local.tier.general.role }}'}"), hosts=("web01",), node_map=node_map)
        self.assertIn('"msg": "8000 4 canary"', res["text"])
        off = run(HEAD + "  gather_facts: false\n  tasks:\n    - debug: {msg: '{{ ansible_memtotal_mb }}'}\n", hosts=("web01",))
        self.assertIn("'ansible_memtotal_mb' is undefined", off["text"])

    def test_service_and_package_facts_land_in_ansible_facts(self):
        files, svc = w.with_running("/etc/webapp/app.conf", "x")
        node_map = nodes("web01", services={"webapp": svc}, packages={"webapp": "2.4.1"}, files=files)
        res = run(play("- service_facts:\n- package_facts:\n- debug: {msg: '{{ ansible_facts.services[\"webapp.service\"].state }} {{ ansible_facts.packages.webapp[0].version }}'}"),
                  hosts=("web01",), node_map=node_map)
        self.assertIn('"msg": "running 2.4.1"', res["text"])

    def test_tags_skip_tags_never_and_always(self):
        pb = play("- debug: {msg: a}\n  tags: a\n- debug: {msg: b}\n  tags: b\n- debug: {msg: never-ran}\n  tags: never\n- debug: {msg: always-ran}\n  tags: always")
        text = run(pb, hosts=("web01",), tags=["a"])["text"]
        self.assertIn('"msg": "a"', text)
        self.assertIn("always-ran", text)
        self.assertNotIn('"msg": "b"', text)
        self.assertNotIn("never-ran", run(pb, hosts=("web01",), skip_tags=["b"])["text"])
        self.assertIn("never-ran", run(pb, hosts=("web01",), tags=["never"])["text"])


class ModulesTests(SimpleTestCase):
    def test_ext_modules_are_idempotent(self):
        node_map = nodes("web01")
        node_map["web01"]["services"]["firewalld"] = {"state": "running", "enabled": True, "running_hash": None, "restarts": 0}
        pb = play("- cron: {name: bk, job: /bin/true, minute: '5', hour: '2'}\n- sysctl: {name: vm.swappiness, value: '10'}\n- firewalld: {service: http, state: enabled, permanent: true}\n"
                  "- group: {name: ops}\n- hostname: {name: nodex}\n- replace: {path: /etc/motd, regexp: a, replace: b}\n  ignore_errors: true")
        first = run(pb, hosts=("web01",), node_map=node_map)
        second = run(pb, hosts=("web01",), node_map=first["nodes"])
        self.assertGreaterEqual(first["recap"]["web01"]["changed"], 5)
        self.assertEqual(second["recap"]["web01"]["changed"], 0, second["text"])

    def test_firewalld_permanent_without_immediate_is_not_live(self):
        node_map = nodes("web01")
        node_map["web01"]["services"]["firewalld"] = {"state": "running", "enabled": True, "running_hash": None, "restarts": 0}
        res = run(play("- firewalld: {port: 8080/tcp, state: enabled, permanent: true}"), hosts=("web01",), node_map=node_map)
        fw = res["nodes"]["web01"]["firewalld"]
        self.assertIn("8080/tcp", fw["permanent"]["public"]["ports"])
        self.assertNotIn("public", fw.get("runtime", {}))
        res = run(play("- firewalld: {port: 8080/tcp, state: enabled, permanent: true, immediate: true}"), hosts=("web01",), node_map=node_map)
        self.assertIn("8080/tcp", res["nodes"]["web01"]["firewalld"]["runtime"]["public"]["ports"])

    def test_blockinfile_replaces_its_own_block(self):
        pb = play("- blockinfile: {path: /etc/motd, block: one, create: true}")
        first = run(pb, hosts=("web01",))
        again = run(pb, hosts=("web01",), node_map=first["nodes"])
        self.assertEqual(again["recap"]["web01"]["changed"], 0)
        changed = run(pb.replace("one", "two"), hosts=("web01",), node_map=first["nodes"])
        self.assertEqual(changed["nodes"]["web01"]["files"]["/etc/motd"]["content"].count("two"), 1)
        self.assertNotIn("one", changed["nodes"]["web01"]["files"]["/etc/motd"]["content"])

    def test_wait_for_and_uri_follow_what_is_listening(self):
        files, svc = w.with_running("/etc/webapp/app.conf", "listen=9090\n")
        svc["health_rules"] = [{"contains": "listen=9090", "status": 503}]
        node_map = nodes("web01", services={"webapp": svc}, files=files)
        ok = run(play("- wait_for: {port: 9090, timeout: 1}"), hosts=("web01",), node_map=node_map)
        self.assertTrue(ok["ok"], ok["text"])
        down = run(play("- wait_for: {port: 8080, timeout: 1}"), hosts=("web01",), node_map=node_map)
        self.assertIn("Timeout when waiting for 127.0.0.1:8080", down["text"])
        unhealthy = run(play("- uri: {url: 'http://localhost:9090/health'}"), hosts=("web01",), node_map=node_map)
        self.assertIn("Status code was 503", unhealthy["text"])
        refused = run(play("- uri: {url: 'http://localhost:1234/'}"), hosts=("web01",), node_map=node_map)
        self.assertIn("Connection refused", refused["text"])

    def test_a_real_but_unsimulated_module_is_not_reported_as_a_typo(self):
        res = run(play("- get_url: {url: 'http://x/y', dest: /tmp/y}"), hosts=("web01",))
        self.assertIn("real Ansible module that this training model does not simulate", res["text"])
        typo = run(play("- copyy: {content: x, dest: /tmp/y}"), hosts=("web01",))
        self.assertIn("couldn't resolve module/action 'copyy'", typo["text"])

    def test_collections_resolve_only_when_installed(self):
        pb = play("- community.general.timezone: {name: Europe/Berlin}\n- ansible.posix.sysctl: {name: vm.swappiness, value: '10'}")
        self.assertIn("couldn't resolve module/action 'community.general.timezone'", run(pb, hosts=("web01",))["text"])
        res = run(pb, hosts=("web01",), collections={"community.general"})
        self.assertTrue(res["ok"], res["text"])
        self.assertEqual(res["nodes"]["web01"]["facts"]["timezone"], "Europe/Berlin")

    def test_async_that_outlives_its_limit_fails_and_poll_zero_returns_a_job(self):
        slow = run(play("- command: sleep 30\n  async: 10\n  poll: 1"), hosts=("web01",))
        self.assertIn("async task did not complete within the requested time - 10s", slow["text"])
        res = run(play("- command: sleep 1\n  async: 10\n  poll: 0\n  register: a\n- async_status: {jid: '{{ a.ansible_job_id }}'}\n  register: s\n- assert: {that: [s.finished == 1]}"), hosts=("web01",))
        self.assertTrue(res["ok"], res["text"])

    def test_environment_reaches_shell_and_commands_have_realistic_coverage(self):
        res = run(HEAD + "  environment: {A: bee}\n  tasks:\n    - shell: echo $A\n      register: o\n    - debug: {var: o.stdout}\n    - command: /usr/bin/id\n      register: i\n    - assert: {that: ['\"uid=0\" in i.stdout']}\n", hosts=("web01",))
        self.assertTrue(res["ok"], res["text"])
        self.assertIn('"o.stdout": "bee"', res["text"])

    def test_remote_src_copy_and_command_creates(self):
        pb = play("- copy: {content: base, dest: /tmp/a}\n- copy: {src: /tmp/a, dest: /tmp/b, remote_src: true}\n- command: touch /tmp/c\n  args: {creates: /tmp/c}")
        first = run(pb, hosts=("web01",))
        self.assertEqual(first["nodes"]["web01"]["files"]["/tmp/b"]["content"], "base")
        self.assertEqual(run(pb, hosts=("web01",), node_map=first["nodes"])["recap"]["web01"]["changed"], 0)


class ModesTests(SimpleTestCase):
    PB = HEAD + "  tasks:\n    - name: first\n      debug: {msg: one}\n      tags: [a]\n    - name: second\n      debug: {msg: two}\n      tags: [b]\n"

    def test_start_at_task_skips_earlier_tasks_and_unknown_is_an_error(self):
        res = run(self.PB, hosts=("web01",), start_at_task="second")
        self.assertNotIn('"msg": "one"', res["text"])
        self.assertIn('"msg": "two"', res["text"])
        bad = run(self.PB, hosts=("web01",), start_at_task="nope")
        self.assertFalse(bad["ok"])
        self.assertIn('No matching task "nope" found', bad["text"])
        self.assertNotIn("PLAY RECAP", bad["text"])

    def test_list_tasks_hosts_tags_and_syntax_check_change_nothing(self):
        node_map = nodes("web01", "web02")
        tasks = run(self.PB, hosts=("web01", "web02"), mode="list_tasks", node_map=node_map)
        self.assertIn("first\tTAGS: [a]", tasks["text"])
        self.assertNotIn("PLAY RECAP", tasks["text"])
        hosts = run(self.PB, hosts=("web01", "web02"), mode="list_hosts", limit="web02")
        self.assertIn("hosts (1):", hosts["text"])
        self.assertIn("web02", hosts["text"])
        tags = run(self.PB, hosts=("web01",), mode="list_tags")
        self.assertIn("TASK TAGS: [a, b]", tags["text"])
        syn = run(self.PB, hosts=("web01",), mode="syntax")
        self.assertEqual(syn["rc"], 0)
        self.assertTrue(syn["ok"])
        bad = run(HEAD + "  tasks:\n    - nosuch: {x: 1}\n", hosts=("web01",), mode="syntax")
        self.assertEqual(bad["rc"], 1)
        self.assertIn("couldn't resolve module/action 'nosuch'", bad["text"])

    def test_a_parse_error_prints_no_recap(self):
        res = run("---\n- hosts: [", hosts=("web01",))
        self.assertEqual(res["rc"], 1)
        self.assertNotIn("PLAY RECAP", res["text"])
