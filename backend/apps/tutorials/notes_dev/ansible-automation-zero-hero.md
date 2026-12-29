@@ 1 Inventory and ad-hoc commands
== why
The inventory answers one question: which machines, in which groups, reached how. Ad-hoc commands run a single module against them, which is how you check connectivity or look at a fact before writing a playbook.

```mermaid
flowchart LR
  inv["inventory: web, db, prod:children"] --> pat["host pattern: web:!web-03"] --> ssh["SSH to each host"] --> mod["module runs, returns JSON"]
```
== concepts
- **Control node and managed nodes** — Ansible runs on the control node and connects to each managed node, over SSH by default for Linux. No Ansible agent is installed there, but most modules need Python on the target.
- **Host patterns** — `all`, a group name, `web:db` for a union, `web:&prod` for an intersection and `web:!web-03` for an exclusion select who is targeted. Quote patterns containing `!` or `&` so your shell leaves them alone.
- **Modules and idempotency** — Modules such as `ansible.builtin.package` compare the current state with the requested one and report `ok` or `changed`. Prefer them to `command` and `shell`, which run whatever you give them every time.
- **Privilege escalation** — Connecting and becoming root are separate steps: `-u` picks the login user and `-b` (become) escalates, using sudo by default.
== example
```bash
$ cat inventory.ini
[web]
web-01 ansible_host=10.0.1.11
web-02 ansible_host=10.0.1.12
[db]
db-01 ansible_host=10.0.1.21
[prod:children]
web
db
$ ansible-inventory -i inventory.ini --graph
@all:
  |--@ungrouped:
  |--@prod:
  |  |--@web:
  |  |  |--web-01
  |  |  |--web-02
  |  |--@db:
  |  |  |--db-01
$ ansible web -i inventory.ini -m ansible.builtin.command -a "uptime -p"
web-01 | CHANGED | rc=0 >>
up 3 weeks, 2 days
web-02 | CHANGED | rc=0 >>
up 5 days
```

`command` always reports CHANGED because Ansible cannot know whether your command changed anything.
== fail
**1. `[WARNING]: No hosts matched, nothing to do`.**

The pattern or inventory path is wrong. List what Ansible sees with `ansible-inventory -i inventory.ini --list`.

**2. `Host key verification failed`.**

The host's key is not in `known_hosts`, or the machine was rebuilt. Verify the new key and add it; do not turn host key checking off for production.

**3. A shell pipe does nothing with `-m command`.**

`command` does not use a shell. Use `ansible.builtin.shell` when you need pipes or redirection.
== real
Teams keep one inventory per environment in Git, so a command meant for staging cannot select production hosts by accident.
== quiz
? Why does the command module report CHANGED for uptime?
+ Ansible cannot tell whether an arbitrary command changed the host
- uptime modifies the system clock
- The inventory is wrong
- The module failed
= Only modules that compare state can report ok.
? Which command shows group membership as a tree?
+ ansible-inventory --graph
- ansible-doc -l
- ansible-galaxy list
- ansible-vault view
= ansible-inventory shows the inventory as Ansible parsed it.

@@ 2 Playbooks, tasks, and handlers
== why
A playbook is the written, repeatable version of what you would do by hand. A task states a desired state. A handler is a task that runs only when another task reports a change, typically restarting a service after its configuration changed, and only once however many tasks notify it.

```mermaid
flowchart TB
  t1["task: install nginx"] --> t2["task: write nginx.conf"]
  t2 -- "changed: notify" --> h["handler queued: reload nginx"]
  t2 --> t3["task: start service"] --> end1["end of play: handlers run once"]
  h --> end1
```
== concepts
- **Play** — A play maps a host pattern to an ordered list of tasks, with settings such as `become` and `gather_facts`. A playbook is a list of one or more plays.
- **Task execution order** — With the default linear strategy, every host finishes a task before the next task starts. A host that fails a task is dropped from the rest of the play while the others continue.
- **Handler ordering** — Notified handlers run in the order they are defined under `handlers`, not the order in which they were notified.
- **Check and diff mode** — `--check` asks modules to predict changes without making them, and `--diff` shows the before and after of files and templates. Modules without check mode support are skipped.
== example
```bash
$ cat web.yml
- name: Web servers
  hosts: web
  become: true
  tasks:
    - name: Install nginx
      ansible.builtin.package: {name: nginx, state: present}
    - name: Site configuration
      ansible.builtin.template:
        src: site.conf.j2
        dest: /etc/nginx/conf.d/site.conf
      notify: Reload nginx
    - name: Running and enabled
      ansible.builtin.service: {name: nginx, state: started, enabled: true}
  handlers:
    - name: Reload nginx
      ansible.builtin.service: {name: nginx, state: reloaded}
$ ansible-playbook -i inventory.ini web.yml
TASK [Site configuration] ****
changed: [web-01]
RUNNING HANDLER [Reload nginx] ****
changed: [web-01]
PLAY RECAP ****
web-01 : ok=5    changed=2    unreachable=0    failed=0
```

Run it again and the recap shows `changed=0`, with no reload.
== fail
**1. The configuration changed but the service was not reloaded.**

A later task failed, so the queued handler never ran. Rerun with `--force-handlers`, or place `meta: flush_handlers` after the change.

**2. `ERROR! The requested handler 'reload nginx' was not found`.**

The `notify` text must match the handler name exactly, including case.

**3. A broken configuration was deployed to every server.**

Add `validate:` to the template task so the file is checked before it replaces the old one.
== real
Pull requests change playbooks, a check run with `--check --diff` is attached to the review, and the real run is done by a pipeline or controller, not from a laptop.
== quiz
? Three tasks notify the same handler and all change. How often does it run?
+ Once, at the end of the play
- Three times
- Never
- Once per task before the next task
= Handlers are queued and de-duplicated.
? What does `--check --diff` do?
+ Shows what would change without changing it
- Applies changes and prints them
- Checks SSH only
- Lints the YAML style
= Check mode predicts; modules that support it report differences.

@@ 3 Roles and directory layout
== why
One long playbook becomes hard to review and impossible to reuse. A role packages tasks, handlers, templates, files and defaults for one job in a fixed layout, so a play can simply list `nginx` or `firewall`.

```mermaid
flowchart TB
  play["site.yml: roles: [common, nginx]"] --> r["roles/nginx"]
  r --> d["defaults/main.yml: values meant to be overridden"]
  r --> v["vars/main.yml: internal constants"]
  r --> t["tasks/main.yml"]
  r --> h["handlers/main.yml"]
  r --> tp["templates/ and files/"]
```
== concepts
- **Role entry points** — Ansible loads `main.yml` from `tasks`, `handlers`, `defaults`, `vars` and `meta` automatically, so only the directories a role needs have to exist.
- **Defaults and vars** — `defaults/main.yml` is the role's public interface and loses to almost every other source. `vars/main.yml` sits much higher and suits constants callers should not override casually.
- **Import and include** — `import_role` is processed when the playbook is parsed, while `include_role` is processed when the task runs, so it can depend on a loop or a runtime value.
- **Role dependencies** — `meta/main.yml` can list roles that must run first. Keep the list short, because hidden dependencies make the execution order hard to follow.
== example
```bash
$ ansible-galaxy role init roles/nginx
- Role roles/nginx was created successfully
$ ls roles/nginx
README.md  defaults  files  handlers  meta  tasks  templates  tests  vars
$ cat roles/nginx/defaults/main.yml
nginx_port: 80
$ cat site.yml
- hosts: web
  become: true
  roles:
    - role: nginx
      vars: {nginx_port: 8080}
```

`--list-tasks` shows what the play will do before it runs: `ansible-playbook site.yml --list-tasks`.
== fail
**1. Setting a variable in the inventory has no effect.**

It is defined in the role's `vars/`, which outranks inventory. Put overridable values in `defaults/`.

**2. `ERROR! the role 'nginx' was not found`.**

The role is not on the roles path. Keep `roles/` beside the playbook or set `roles_path` in `ansible.cfg`.

**3. Two roles overwrite each other's values.**

Variables share one namespace. Prefix them with the role name.
== real
A shared `common` role (users, time sync, logging) is applied to every server, and each service team owns its own role with a documented list of defaults.
== quiz
? Where should a value that users may override live?
+ defaults/main.yml
- vars/main.yml
- handlers/main.yml
- meta/main.yml
= Defaults have the lowest precedence, so anything can override them.
? Why prefix role variables with the role name?
+ All variables share one namespace
- YAML requires it
- It encrypts them
- It makes tasks run faster
= Unprefixed names such as port collide between roles.

@@ 4 Variables, facts, and templates
== why
One role must produce different files on different hosts. Variables hold the choices, facts are what Ansible discovers about each host (OS family, addresses, memory), and Jinja2 templates combine the two.

```mermaid
flowchart LR
  inv["group_vars / host_vars"] --> j["Jinja2 template"]
  facts["gathered facts"] --> j
  extra["-e extra vars (highest)"] --> j
  j --> file["rendered file on the host"]
```
== concepts
- **group_vars and host_vars** — Files in these directories, named after a group or a host and placed beside the inventory or playbook, are loaded automatically. A host-specific value beats a group value.
- **Facts** — `setup` gathers facts at the start of a play and exposes them in `ansible_facts`. Values computed during the run can be added with `set_fact` or captured with `register`.
- **Jinja2 filters** — Filters transform values inside a template, for example `default()` for a fallback, `join(',')` for lists and `to_nice_yaml` for structured output.
- **Magic variables** — `inventory_hostname`, `groups` and `hostvars` are supplied by Ansible and let one host's template refer to the other hosts in the inventory.
== example
```bash
$ ansible web-01 -i inventory.ini -m ansible.builtin.setup -a "filter=ansible_os_family"
web-01 | SUCCESS => {
    "ansible_facts": {
        "ansible_os_family": "Debian"
    },
    "changed": false
}
$ cat templates/site.conf.j2
server {
    listen {{ nginx_port }};
    server_name {{ inventory_hostname }};
    worker_note "{{ ansible_facts['processor_vcpus'] }} vcpus";
{% for up in groups['db'] %}
    # database: {{ hostvars[up]['ansible_host'] }}
{% endfor %}
}
```

`worker_note` is only an illustration of using a fact; it is not an nginx directive, so replace it with real settings in your own template.
== fail
**1. `AnsibleUndefinedVariable: 'nginx_port' is undefined`.**

No source defines it for this host. Add a default, or check the group name that `group_vars/` uses.

**2. A YAML error on a line that starts with `{{`.**

Quote it: `port: "{{ nginx_port }}"`. Unquoted braces are read as a YAML mapping.

**3. Facts are missing in a template.**

The play has `gather_facts: false`, or facts were not collected for another host you refer to.
== real
Environment differences live in `group_vars/staging` and `group_vars/production`; the role stays identical, so what was tested is what ships.
== quiz
? Which has the highest precedence?
+ Extra vars passed with -e
- Role defaults
- group_vars/all
- Inventory host variables
= Extra vars override every other source.
? Why quote "{{ var }}" at the start of a YAML value?
+ An unquoted brace starts a YAML mapping
- Jinja2 ignores unquoted text
- It encrypts the value
- It is only a style choice
= YAML parses the line before Jinja2 sees it.

@@ 5 Vault secrets and dynamic inventory
== why
Playbooks belong in Git; passwords in plain text do not. Ansible Vault encrypts files or single values. Dynamic inventory solves a different problem: in a cloud the host list changes, so a plugin asks the provider's API at run time instead of reading a static file.

```mermaid
flowchart LR
  repo["Git: encrypted vars"] --> run["ansible-playbook"]
  pw["vault password from a secret store"] --> run
  api["cloud API"] --> plug["inventory plugin"] --> run
```
== concepts
- **Encrypted files and strings** — `ansible-vault encrypt` protects a whole file, while `ansible-vault encrypt_string` produces one encrypted value to paste into an otherwise readable YAML file.
- **Vault IDs** — A vault ID labels a password, for example `prod@prompt`, so that different environments can use different passwords in the same run.
- **Encryption scope** — Vault protects data at rest in the repository. Once decrypted during a run, the value can still be exposed by a task's output or by a file it is written to.
- **Inventory plugins** — A plugin configuration file names the plugin, filters the results and builds groups from attributes with `keyed_groups`. `ansible-inventory --graph` shows what it produced.
== example
```bash
$ ansible-vault create group_vars/web/vault.yml
New Vault password:
Confirm New Vault password:
$ head -1 group_vars/web/vault.yml
$ANSIBLE_VAULT;1.1;AES256
$ ansible-playbook -i inventory.ini web.yml --ask-vault-pass
$ cat demo.aws_ec2.yml
plugin: amazon.aws.aws_ec2
regions: [eu-west-1]
keyed_groups:
  - {key: tags.Role, prefix: role}
$ ansible-inventory -i demo.aws_ec2.yml --graph
```

A common convention: put the real value in `vault_db_password` inside the encrypted file and set `db_password: "{{ vault_db_password }}"` in a plain one, so a search still finds the name.
== fail
**1. `Attempting to decrypt but no vault secrets found`.**

No password was supplied. Use `--ask-vault-pass` or `--vault-password-file` (a file outside the repository).

**2. The secret appears in the run output.**

Add `no_log: true` to tasks that handle it, and remember `-vvv` shows module arguments.

**3. The dynamic inventory is empty.**

Credentials, region or filters are wrong, or the file name does not end as the plugin requires (`aws_ec2.yml`).
== real
The vault password is injected by the CI system or automation controller; people who can review the playbooks do not necessarily hold it.
== quiz
? What does `no_log: true` protect against?
+ Secrets showing in task output and logs
- Unencrypted SSH
- Duplicate hosts
- Slow playbooks
= It hides the task's arguments and results.
? When is dynamic inventory the right choice?
+ When hosts are created and destroyed often
- When there is exactly one server
- When secrets must be encrypted
- When SSH is unavailable
= The list is read from the source of truth at run time.

@@ 6 Conditionals, loops, and blocks
== why
Real fleets are mixed. `when` skips tasks that do not apply, `loop` repeats one task over a list, and `block` with `rescue` and `always` gives error handling, for example to put a server back into the load balancer even if an upgrade fails.

```mermaid
flowchart TB
  b["block: upgrade"] --> ok{"all tasks succeed?"}
  ok -- no --> r["rescue: roll back"]
  ok -- yes --> a["always: re-enable in load balancer"]
  r --> a
```
== concepts
- **when expressions** — `when` takes a raw Jinja2 expression without `{{ }}`. A list of conditions is joined with a logical and.
- **Loop variable** — Each pass of `loop` sets `item`; `loop_control` can rename it with `loop_var` to avoid clashes, or shorten the output with `label`.
- **Registered results** — `register` saves a task's result, including `changed` and, for commands, `rc` and `stdout`, so later conditions can act on it.
- **changed_when and failed_when** — These override how Ansible judges a task, which matters for commands whose exit code or output does not follow the usual convention.
== example
```bash
$ cat upgrade.yml
- hosts: web
  become: true
  tasks:
    - name: Base tools
      ansible.builtin.package: {name: "{{ item }}", state: present}
      loop: [curl, rsync]
    - name: Debian-only cache refresh
      ansible.builtin.apt: {update_cache: true}
      when: ansible_facts['os_family'] == 'Debian'
    - block:
        - ansible.builtin.command: /opt/app/upgrade.sh
      rescue:
        - ansible.builtin.command: /opt/app/rollback.sh
      always:
        - ansible.builtin.service: {name: app, state: started}
$ ansible-playbook -i inventory.ini upgrade.yml
TASK [Base tools] ****
ok: [web-01] => (item=curl)
changed: [web-01] => (item=rsync)
TASK [Debian-only cache refresh] ****
skipping: [web-02]
```
== fail
**1. `when` errors on a variable that is sometimes absent.**

Guard it: `when: myvar is defined and myvar`.

**2. A registered variable has no `rc` when used after a loop.**

With a loop the result is under `.results`, one entry per item.

**3. The play reports success although something failed.**

`rescue` handled the error, which clears the failure. Call `ansible.builtin.fail` at the end of the rescue if the run should still fail.
== real
Upgrade plays commonly drain one server, upgrade it inside a block, verify with a health request and restore it in `always`.
== quiz
? Where do cleanup steps go so they run after success and failure?
+ always
- rescue
- handlers
- when
= always runs regardless of the block's outcome.
? A rescue succeeds. What is the host's final state by default?
+ Not failed
- Failed
- Unreachable
- Skipped
= A successful rescue counts as recovery.

@@ 7 Roles from Galaxy and collections
== why
Much of what you need already exists. A collection packages modules, plugins and roles under a namespace such as `community.general`. Pinning versions in a requirements file means every machine and pipeline runs the same code.

```mermaid
flowchart LR
  req["requirements.yml with versions"] --> gal["ansible-galaxy install"] --> path["collections/ and roles/"] --> play["playbook uses namespace.collection.module"]
```
== concepts
- **Fully qualified collection name** — `namespace.collection.module` states exactly which code runs and avoids two collections supplying the same short name.
- **ansible-core and the community package** — `ansible-core` contains the engine and `ansible.builtin`; the larger `ansible` package adds a curated set of collections on top.
- **Requirements file** — One `requirements.yml` can list both `roles:` and `collections:`, each with a source and version, and is reviewed like any other dependency manifest.
- **Search path** — Collections are looked up in the configured collections path and roles on the roles path. `ansible-galaxy collection list` shows which copy and version would be found.
== example
```bash
$ cat requirements.yml
collections:
  - name: community.general
    version: ">=9.0.0,<10.0.0"
  - name: ansible.posix
    version: "1.5.4"
$ ansible-galaxy collection install -r requirements.yml -p ./collections
Starting galaxy collection install process
...
$ ansible-galaxy collection list
$ ansible-doc ansible.posix.sysctl
```

`ansible-doc` shows the module's options for the version you actually installed, which is more reliable than memory or a blog post.
== fail
**1. `couldn't resolve module/action 'community.general.x'`.**

The collection is not installed where this run looks. Install from the requirements file in the pipeline itself.

**2. A playbook works on one laptop and not in CI.**

Versions differ. Pin them.

**3. A third-party role does something unexpected as root.**

It was never read. Review roles before use; they run with your privileges.
== real
Companies mirror approved collections in a private hub so builds do not depend on the public server.
== quiz
? Why pin collection versions?
+ So every run uses the same code
- To make downloads faster
- Galaxy requires it
- To encrypt the modules
= Unpinned installs change under you.
? Which command shows a module's options?
+ ansible-doc
- ansible-galaxy
- ansible-vault
- ansible-pull
= ansible-doc reads the installed module's documentation.

@@ 8 AWX / Automation Controller intro
== why
Running playbooks from laptops leaves no record of who ran what, and everyone needs the SSH keys. AWX (and the commercial Automation Controller) runs them centrally with stored credentials, role-based access, schedules and job history.

```mermaid
flowchart LR
  git["Project: Git repo"] --> jt["Job template"]
  inv["Inventory"] --> jt
  cred["Credential (write-only to users)"] --> jt
  user["user with execute permission"] --> jt --> job["job run in an execution environment, output kept"]
```
== concepts
- **Project** — A project points at the source repository that holds the playbooks, and syncing it fetches a revision into the controller.
- **Execution environment** — A container image holding ansible-core, collections and Python dependencies, so a job runs with the same software on every controller node.
- **Role-based access** — Permissions are granted on individual objects such as templates and inventories, so a team can execute a job without being able to edit it.
- **Workflow template** — Chains several job templates with branches for success and failure, for example provision, then configure, then verify.
== example
A job template is a saved combination of project, playbook, inventory and credential. Launching it through the API:

```bash
$ curl -s -X POST -H "Authorization: Bearer $TOKEN" https://awx.example.com/api/v2/job_templates/7/launch/
{"job": 412, "id": 412, "status": "pending", ...}
$ curl -s -H "Authorization: Bearer $TOKEN" https://awx.example.com/api/v2/jobs/412/ | python3 -c 'import sys,json; print(json.load(sys.stdin)["status"])'
successful
```

The output is abridged. Newer platform releases place the controller API under a different prefix, so check your installation's API root.
== fail
**1. A job stays in pending.**

No instance has free capacity, or an earlier job of the same template is still running and concurrency is off.

**2. A module is missing only in the controller.**

The execution environment image lacks the collection. Build one that includes your requirements.

**3. Playbook changes are not picked up.**

The project was not synced. Enable update on launch or sync it.
== real
Operations staff get permission to launch a restart template without ever seeing the SSH key or being able to change the playbook.
== quiz
? What is a job template?
+ A saved definition of playbook, inventory and credentials to run
- A Jinja2 file
- An SSH key
- A Galaxy role
= It defines what runs and with what.
? Why are controller credentials safer than shared keys?
+ Users can use them without reading them
- They are never stored
- They remove the need for SSH
- They expire every minute
= Secrets are write-only to users.

@@ 9 CI pipelines with ansible-lint
== why
A typo found in production is expensive. A pipeline can check syntax, lint for risky patterns and run the playbook against a throwaway host before anyone merges.

```mermaid
flowchart LR
  pr["pull request"] --> s["--syntax-check"] --> l["ansible-lint"] --> m["test run on a disposable host, twice"] --> merge["merge"]
```
== concepts
- **Syntax check** — `--syntax-check` parses the playbook and its static imports without contacting hosts. It cannot catch wrong values or logic errors.
- **ansible-lint profiles** — Profiles such as `basic`, `safety` and `production` apply increasingly strict rule sets, so a repository can tighten them over time.
- **Idempotence test** — Running the same playbook twice against one host and requiring no changes the second time catches tasks that act on every run.
- **Molecule scenario** — A scenario describes how to create a test instance, apply the role, verify the result and destroy the instance.
== example
```bash
$ ansible-playbook web.yml --syntax-check
playbook: web.yml
$ ansible-lint web.yml
fqcn[action-core]: Use FQCN for builtin module actions (copy).
web.yml:5
risky-file-permissions: File permissions unset or incorrect.
web.yml:5
```

The second run of the test is the idempotency check: it should report `changed=0`. Molecule can automate create, converge, idempotence and destroy.
== fail
**1. Lint passes locally and fails in CI.**

Different ansible-lint versions have different rules. Pin the version.

**2. The second run still reports changes.**

A `command` or `shell` task has no `creates:` or `changed_when:`.

**3. Check mode fails on a task that depends on an earlier one.**

The earlier task did not really run, so its result is missing. Guard it or run that test on a real disposable host.
== real
The same pipeline that tests the change also runs it against staging, so the production run is the second time it has executed.
== quiz
? What does a second run reporting changed=0 show?
+ The playbook is idempotent for that host
- The playbook did nothing the first time
- Lint passed
- The host is unreachable
= Nothing drifted between the runs.
? Which check is cheapest to run first?
+ --syntax-check
- A full production run
- A penetration test
- A capacity test
= Fail fast on the quickest check.

@@ 10 Large-scale rollout patterns
== why
The default runs each task on all hosts before the next, so a bad change reaches the whole fleet together. `serial` rolls in batches, `max_fail_percentage` stops the rollout, and `forks` controls how many hosts are worked on at once.

```mermaid
flowchart LR
  c["batch 1: one canary"] --> v{"healthy?"}
  v -- no --> stop["play stops"]
  v -- yes --> t["batch 2: 10%"] --> rest["remaining hosts"]
```
== concepts
- **serial batches** — `serial` sets how many hosts go through the whole play together, as a number, a percentage or a growing list.
- **forks** — `forks` caps how many hosts are processed in parallel; a batch smaller than the fork count is limited by the batch size.
- **Failure threshold** — `max_fail_percentage` aborts the play when the share of failed hosts in a batch exceeds the value, so it has to be exceeded and not merely reached.
- **Delegation and run_once** — `delegate_to` runs a task somewhere else on behalf of the current host, such as calling a load balancer, and `run_once` runs it a single time per batch.
== example
```bash
$ cat rolling.yml
- hosts: web
  serial: [1, "10%", "50%"]
  max_fail_percentage: 0
  tasks:
    - name: Deploy
      ansible.builtin.copy: {src: app.tar.gz, dest: /opt/app.tar.gz}
    - name: Wait for health
      ansible.builtin.uri: {url: "http://{{ inventory_hostname }}:8080/healthz", status_code: 200}
      register: h
      until: h.status == 200
      retries: 10
      delay: 3
      delegate_to: localhost
$ ansible-playbook -i inventory.ini rolling.yml --limit web -f 20
```

The last value in `serial` repeats until all hosts are done. `--limit` narrows a run; `--start-at-task` resumes from a task.
== fail
**1. A bad release reached every server.**

No `serial` and no health check. Add both; a deploy task succeeding does not mean the service works.

**2. The play continues although most of a batch failed.**

Set `max_fail_percentage` or `any_errors_fatal: true`.

**3. Runs over hundreds of hosts take hours.**

The default of 5 forks is low. Raise it within the control node's capacity, and gather only the facts you use.
== real
Large changes are scheduled in waves by region, with a pause and a dashboard check between waves and a written way to roll back.
== quiz
? What does serial do?
+ Runs the whole play on a batch of hosts at a time
- Encrypts the run
- Runs tasks in alphabetical order
- Limits the number of tasks
= Each batch completes before the next starts.
? Default number of forks?
+ 5
- 1
- 50
- Unlimited
= Raise it for large inventories.
