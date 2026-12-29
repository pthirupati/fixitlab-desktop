"""Ansible lessons on the company web tier: each has its own project, inventory and managed hosts.

Tasks are judged on the managed hosts, the project files and the record of the runs, never on a typed answer."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import engine_state, lesson, see, task

_W = "control-node-world"
_HOSTS = ("web01", "web02", "web03")
_APP_CONF = "/etc/nginx/conf.d/app.conf"


def _conf(state: dict, host: str, path: str) -> str:
    return (((state.get("nodes") or {}).get(host) or {}).get("files") or {}).get(path, {}).get("content", "")


def _fleet(key: str, files: dict, nodes=None):
    """Register a world: the project `files` and three web hosts plus a database host (`nodes(w)` customises them)."""
    def build(state: dict) -> None:
        from apps.vmware_sim import awx_labs_kit as kit
        from apps.vmware_sim import awx_world as w

        fleet = {name: w.node(name, f"10.30.4.{11 + i}") for i, name in enumerate(_HOSTS)}
        fleet["db01"] = w.node("db01", "10.30.5.21")
        if nodes:
            nodes(w, fleet)
        kit.world(state, files=files, nodes=fleet,
                  specs=[(n, ["webservers"], {"ansible_host": fleet[n]["ip"]}) for n in _HOSTS] + [("db01", ["dbservers"], {"ansible_host": "10.30.5.21"})],
                  groups={"webservers": {}, "dbservers": {}},
                  jt={"name": "Lesson play", "playbook": sorted(files)[0], "become": False},
                  goal={"title": "Lesson", "objective": "Lesson"})
        state["graded"] = True
    world(key)(build)


def _state_test(test, why: str):
    """`test(engine state)` is true."""
    def check(env):
        try:
            done = bool(test(engine_state(env, _W)))
        except (KeyError, TypeError, AttributeError):
            done = False
        return done, "" if done else why
    return check


def _all(*checks):
    def check(env):
        for one in checks:
            done, why = one(env)
            if not done:
                return False, why
        return True, ""
    return check


def _file(name: str, test, why: str):
    """`test(text of a project file on the control node)` is true."""
    def check(env):
        text, code = env.consoles[_W].run(f"cat {name}")
        return (True, "") if code == 0 and test(text) else (False, why)
    return check


def _runs(state: dict, playbook: str, *, check: bool) -> list[dict]:
    return [r for r in state.get("cli_runs") or [] if r["playbook"].endswith(playbook) and r["check"] is check and r["rc"] == 0]


def _clean_run(playbook: str):
    return _state_test(lambda s: _runs(s, playbook, check=False)[-1:] and _runs(s, playbook, check=False)[-1]["changed"] == 0,
                       "Run the playbook once more: the last run must report changed=0.")


def _ran_clean(playbook: str):
    def check(env):
        try:
            return _clean_run(playbook)(env)
        except IndexError:
            return False, "No finished run of this playbook yet."
    return check


def _previewed(playbook: str, why: str = "Preview the change first with --check --diff."):
    return _state_test(lambda s: bool(_runs(s, playbook, check=True)), why)


# =========================================================================== beginner 1: inventory and ad hoc commands
def _no_chrony(w, fleet):
    pass


_fleet("ans-adhoc", {"notes.txt": "The web tier must keep its clocks in step: install and run chrony.\n"}, _no_chrony)


def _chrony(state):
    for host in _HOSTS:
        node = state["nodes"][host]
        unit = node["services"].get("chronyd") or {}
        if "chrony" not in node["packages"] or unit.get("state") != "running" or not unit.get("enabled"):
            return False
    return "chrony" not in state["nodes"]["db01"]["packages"]


ANS_ADHOC = lesson(
    "ansible-inventory-and-adhoc", "Ansible", "beginner", "Meet the fleet and fix it with one-off commands",
    "List the inventory, gather facts and use modules from the command line to install and start a service.",
    "The inventory lists your servers in groups. An ad hoc command runs one module on a group, without writing a playbook.",
    "Calling a roll, then giving one instruction to everyone in one team.",
    "Ad hoc commands are how you check a fleet in seconds, and how you learn what a module does before putting it in a playbook.",
    ["inventory | hosts and groups", "module | a unit of work such as dnf or service", "fact | something Ansible learns about a host",
     "become | run as root"],
    "flowchart LR\n  ctl[\"control node\"] -->|SSH| web[\"webservers: web01-03\"]\n  ctl -.not targeted.-> db[\"db01\"]",
    ["group pattern | chooses the targets | the database is changed too", "module | states the result | shell commands that repeat themselves",
     "become | permission | permission denied"],
    ["UNREACHABLE | ansible HOST -m ping -vvv | address, user or key", "Permission denied | the task needs root | add -b",
     "Wrong hosts changed | the pattern was all | name the group"],
    "Anything you run twice belongs in a playbook, where it is reviewed and recorded.",
    (see("map", "Read the inventory", "Show the groups and hosts.", ["ansible-inventory --graph"], how="Two groups: webservers and dbservers."),
     see("facts", "Ask the web servers about themselves", "Gather one kind of fact.",
         ["ansible webservers -m ansible.builtin.setup -a 'filter=ansible_distribution*'"], how="Facts come from the host, not from the inventory."),
     task("install", "Install and start chrony on the web tier only",
          "Use the dnf module to install chrony, then the service module to start it and enable it at boot. Leave db01 alone.",
          _state_test(_chrony, "chronyd is not installed, running and enabled on all three web servers (and only there)."),
          ["ansible webservers -b -m ansible.builtin.dnf -a 'name=chrony state=present'",
           "ansible webservers -b -m ansible.builtin.service -a 'name=chronyd state=started enabled=true'"],
          ["-b runs as root; -a passes the module's arguments.", "state=started enabled=true"]),
     see("again", "Run it again", "Repeat the install and read the result.",
         ["ansible webservers -b -m ansible.builtin.dnf -a 'name=chrony state=present'"], how="SUCCESS without CHANGED: nothing needed doing.")),
    ("What does -b do?",
     ["Runs in the background", "Runs the module as root on the host", "Backs up files", "Targets all hosts"], 1, "b is for become."),
    consoles=((_W, "ans-adhoc"),), minutes=15)


# =========================================================================== beginner 2: variables and templates
_MOTD_PLAY = """---
- name: Banner
  hosts: webservers
  become: true
  tasks:
    - name: Write the banner
      ansible.builtin.template:
        src: templates/motd.j2
        dest: /etc/motd
"""
_fleet("ans-template", {
    "motd.yml": _MOTD_PLAY,
    "templates/motd.j2": "{{ inventory_hostname }} - {{ env_name }} web server. Owner: {{ owner_team }}.\n",
    "group_vars/webservers.yml": "env_name: production\n",
})


def _banners(state):
    return all(_conf(state, host, "/etc/motd").strip() == f"{host} - production web server. Owner: web-platform." for host in _HOSTS)


ANS_TEMPLATE = lesson(
    "ansible-variables-and-templates", "Ansible", "beginner", "One template, a different file on every host",
    "Read an undefined variable error, define the value in group_vars and roll the template out.",
    "A template is a file with blanks. Ansible fills the blanks from variables, separately for each host.",
    "A name badge design: the same layout, a different name on each.",
    "Copying a nearly identical file per server is how servers end up configured differently.",
    ["variable | a named value", "group_vars | values for everyone in a group", "template | a Jinja2 file",
     "inventory_hostname | the host's name in the inventory"],
    "flowchart LR\n  vars[\"group_vars/webservers.yml\"] --> tpl[\"templates/motd.j2\"] --> a[\"web01 /etc/motd\"]\n  tpl --> b[\"web02 /etc/motd\"]",
    ["variable | changes per group or host | hard-coded copies", "template | renders the file | manual edits", "check and diff | preview | surprises"],
    ["'x' is undefined | the task output names it | define it in group_vars or host_vars", "Wrong value on one host | host_vars wins over group_vars | ansible-inventory --host",
     "Template not found | the path is relative to the play | check templates/"],
    "Review the diff in check mode: a template change hits every host in the group at once.",
    (see("read", "Read the play and the template", "See which values the template needs.", ["cat templates/motd.j2", "cat group_vars/webservers.yml"],
         how="env_name is defined; owner_team is not."),
     see("fail", "Run it and read the error", "Try the play in check mode.", ["ansible-playbook motd.yml --check"], ok_codes=(2,),
         how="The error names the undefined variable."),
     task("define", "Define the missing value", "The owning team is web-platform. Add owner_team to the group's variables.",
          _file("group_vars/webservers.yml", lambda t: "owner_team: web-platform" in t and "env_name: production" in t,
                "group_vars/webservers.yml does not define owner_team as web-platform (and keep env_name)."),
          ["echo 'owner_team: web-platform' >> group_vars/webservers.yml"], ["Append with >>, one `name: value` line."]),
     task("roll", "Preview, then apply", "Check the diff, then run the play for real.",
          _all(_previewed("motd.yml"), _state_test(_banners, "Not every web server has its own banner yet.")),
          ["ansible-playbook motd.yml --check --diff", "ansible-playbook motd.yml"], ["--check --diff, then without."])),
    ("Where do you put a value shared by one group?",
     ["In every playbook", "group_vars/<group>.yml", "In the template", "On each host"], 1, "Ansible loads it for the group's hosts."),
    consoles=((_W, "ans-template"),), minutes=15)


# =========================================================================== intermediate 1: secrets
_SECRET_PLAY = """---
- name: Payment client settings
  hosts: webservers
  become: true
  vars_files:
    - secrets.yml
  tasks:
    - name: Write the client settings
      ansible.builtin.copy:
        dest: /etc/payment-client.conf
        content: "token={{ payment_token }}\\n"
        mode: "0600"
      no_log: true
"""
# SIMULATED-CREDENTIAL: a made-up value for the vault lesson
_TOKEN = "demo-value-not-a-real-token"
_fleet("ans-vault", {"payment.yml": _SECRET_PLAY, "secrets.yml": f"payment_token: {_TOKEN}\n", ".vault_pass": "lesson-only-passphrase\n"})


ANS_VAULT = lesson(
    "ansible-vault-secrets", "Ansible", "intermediate", "A token is sitting in the project in plain text",
    "Encrypt the variables file with Ansible Vault and prove the playbook still deploys it.",
    "Ansible Vault encrypts a file. The playbook reads it as before, as long as you supply the vault password at run time.",
    "Keeping the recipe book open on the counter but the safe combination locked away.",
    "Project files are copied to every clone and every backup. A readable token in them is a leaked token.",
    ["vault | Ansible's file encryption", "vault password file | how automation supplies the password", "no_log | keeps a value out of the output",
     "rotation | replacing a secret that was exposed"],
    "flowchart LR\n  enc[\"secrets.yml (encrypted)\"] --> run[\"ansible-playbook\"]\n  pw[\".vault_pass (not committed)\"] --> run --> host[\"/etc/payment-client.conf 0600\"]",
    ["encryption | protects the file at rest | anyone with the repository reads it", "password kept elsewhere | makes encryption meaningful | the key is beside the lock",
     "no_log | protects job output | the token in every log"],
    ["Attempting to decrypt but no vault secrets found | run without the password | --vault-password-file",
     "Token shows in output | a task logs it | no_log: true", "Already pushed in plain text | encryption does not undo history | rotate the token"],
    "Encrypting after the fact is not enough: a secret that was committed must also be rotated. The vault password file itself never goes into the repository.",
    (see("look", "See the exposure", "Read the variables file.", ["cat secrets.yml"], how="Anyone who can read the project can read the token."),
     task("encrypt", "Encrypt it", "Encrypt secrets.yml using the password in .vault_pass.",
          _file("secrets.yml", lambda t: t.startswith("$ANSIBLE_VAULT"), "secrets.yml is still readable."),
          ["ansible-vault encrypt secrets.yml --vault-password-file .vault_pass"], ["ansible-vault encrypt FILE --vault-password-file FILE"]),
     see("nopass", "Run without the password", "Try the play and read the error.", ["ansible-playbook payment.yml --check"], ok_codes=(1, 2, 4),
         how="Without the password Ansible cannot read the file."),
     task("deploy", "Deploy with the password", "Run the play so every web server gets its settings.",
          _state_test(lambda s: all(_TOKEN in _conf(s, h, "/etc/payment-client.conf") for h in _HOSTS), "The settings are not on all web servers yet."),
          ["ansible-playbook payment.yml --vault-password-file .vault_pass"], ["Add --vault-password-file."])),
    ("A token was committed in plain text and then encrypted. What is still needed?",
     ["Nothing", "Rotate the token: the old commit still shows it", "Delete the playbook", "Rename the file"], 1, "History keeps the readable copy."),
    consoles=((_W, "ans-vault"),))


# =========================================================================== intermediate 2: a play that does nothing
_BROKEN_PLAY = """---
- name: Time service
  hosts: webserver
  become: true
  tasks:
    - name: Install chrony
      ansible.builtin.dnf:
        name: chrony
        state: instal
    - name: Point chrony at the company server
      ansible.builtin.copy:
        dest: /etc/chrony.conf
        content: "server {{ ntp_server }} iburst\\n"
    - name: Start chronyd
      ansible.builtin.service:
        name: chronyd
        state: started
        enabled: true
"""
_fleet("ans-broken-play", {"time.yml": _BROKEN_PLAY, "group_vars/webservers.yml": "ntp_servr: ntp.fixitlab.local\n"})


def _time_done(state):
    return all("server ntp.fixitlab.local iburst" in _conf(state, h, "/etc/chrony.conf")
               and (state["nodes"][h]["services"].get("chronyd") or {}).get("state") == "running" for h in _HOSTS)


ANS_DEBUG = lesson(
    "ansible-debug-a-failing-play", "Ansible", "intermediate", "A playbook that succeeds and changes nothing",
    "Read the recap, fix the host pattern, a bad module argument and a misspelled variable, one error at a time.",
    "A play can finish green without touching anything, and each error only appears once the one before it is fixed.",
    "A delivery round that reports success because the address list was empty.",
    "Reading the recap and the first failing task is the core Ansible troubleshooting skill.",
    ["play recap | counts per host", "no hosts matched | the pattern selected nothing", "--list-hosts | shows who a play would target",
     "undefined variable | a name nothing sets"],
    "flowchart LR\n  pattern{\"hosts match?\"} --> args{\"arguments valid?\"} --> vars{\"variables defined?\"} --> done[\"changed\"]",
    ["host pattern | picks targets | green but empty", "argument check | rejects bad values | wrong state", "variables | fill in values | task fails"],
    ["skipping: no hosts matched | --list-hosts | fix the group name", "value of state must be one of | the module's arguments | use a listed value",
     "'x' is undefined | group_vars spelling | match the names"],
    "A pipeline should fail when a play matches no hosts; green is not the same as done.",
    (see("run", "Run it", "Run the play and look hard at the output.", ["ansible-playbook time.yml"],
         how="It ends without an error, but no host was touched."),
     task("hosts", "Fix the host pattern", "The group is webservers.",
          _file("time.yml", lambda t: "hosts: webservers" in t, "The play still targets a group that does not exist."),
          ["sed -i 's/hosts: webserver$/hosts: webservers/' time.yml", "ansible-playbook time.yml --list-hosts"], ["ansible-inventory --graph shows the names."]),
     see("second", "Run again", "Read the next error.", ["ansible-playbook time.yml --check"], ok_codes=(2,),
         how="The dnf module rejects the value of state."),
     task("state", "Fix the argument", "Use state: present.", _file("time.yml", lambda t: "state: present" in t, "state is still not a valid value."),
          ["sed -i 's/state: instal$/state: present/' time.yml"], ["present is the value that installs."]),
     task("variable", "Fix the variable and deploy", "The play asks for ntp_server. Make the variables file define it, then run for real.",
          _state_test(_time_done, "chrony is not configured and running on all web servers yet."),
          ["sed -i 's/ntp_servr:/ntp_server:/' group_vars/webservers.yml", "ansible-playbook time.yml"],
          ["Compare the names letter by letter."])),
    ("A recap shows no hosts at all. What do you check first?",
     ["Disk space", "The play's host pattern and the inventory", "The handler names", "The Python version"], 1, "Nothing matched."),
    consoles=((_W, "ans-broken-play"),))


# =========================================================================== advanced 1: tags
_TAGGED = """---
- name: Web release
  hosts: webservers
  become: true
  tasks:
    - name: Install the firewall service
      ansible.builtin.dnf:
        name: firewalld
        state: present
      tags: [packages]
    - name: Publish the maintenance page
      ansible.builtin.copy:
        dest: /usr/share/nginx/html/maintenance.html
        content: "Back soon\\n"
      tags: [content]
    - name: Publish the status page
      ansible.builtin.copy:
        dest: /usr/share/nginx/html/status.html
        content: "OK\\n"
      tags: [content]
    - name: Reboot for kernel updates
      ansible.builtin.reboot:
      tags: [reboot]
"""
def _web_installed(w, fleet):
    for name in _HOSTS:
        fleet[name]["packages"]["nginx"] = "1.24.0"
        fleet[name]["dirs"].append("/usr/share/nginx/html")


_fleet("ans-tags", {"release.yml": _TAGGED}, _web_installed)


def _content_only(state):
    for host in _HOSTS:
        node = state["nodes"][host]
        if "OK" not in _conf(state, host, "/usr/share/nginx/html/status.html") or node["reboots"] or "firewalld" in node["packages"]:
            return False
    return True


ANS_TAGS = lesson(
    "ansible-run-only-part-of-a-play", "Ansible", "advanced", "Publish the pages without rebooting production",
    "List what a playbook would do, choose tags and hosts, and run only the part that was approved.",
    "Tags label tasks so you can run some of them. Without a tag selection every task runs, including the dangerous ones.",
    "A maintenance checklist where only the items marked for today are done.",
    "The difference between a two-minute content change and an outage is often one missing --tags.",
    ["tag | a label on a task", "--list-tasks | show tasks without running", "--tags / --skip-tags | choose by label",
     "--limit | choose hosts"],
    "flowchart TB\n  play[\"release.yml\"] --> p[\"packages\"]\n  play --> c[\"content (approved)\"]\n  play --> r[\"reboot (not approved)\"]",
    ["listing | preview of scope | running blind", "tags | scope by task | everything runs", "limit | scope by host | the whole group changes"],
    ["Nothing ran | the tag is misspelled | --list-tags", "Too much ran | no --tags | stop and review",
     "A needed task skipped | it has no tag | tag it or use `always`"],
    "State in the change request exactly which tags and hosts will run, and paste the --list-tasks output.",
    (see("scope", "Read before running", "List the tasks and the tags.", ["ansible-playbook release.yml --list-tasks", "ansible-playbook release.yml --list-tags"],
         how="One task reboots the servers. Today only content is approved."),
     see("preview", "Preview one host", "Check the content tasks on web01.", ["ansible-playbook release.yml --tags content --limit web01 --check --diff"],
         how="Two files would change; nothing else is listed."),
     task("canary", "Publish on web01", "Apply only the content tasks to web01.",
          _state_test(lambda s: "OK" in _conf(s, "web01", "/usr/share/nginx/html/status.html") and not s["nodes"]["web01"]["reboots"]
                      and not _conf(s, "web02", "/usr/share/nginx/html/status.html"), "web01 alone should have the new pages."),
          ["ansible-playbook release.yml --tags content --limit web01"], ["--tags content --limit web01"]),
     task("rest", "Publish everywhere", "Apply the content tasks to the whole group. No installs, no reboots.",
          _state_test(_content_only, "Every web server needs the pages, with no packages installed and no reboot."),
          ["ansible-playbook release.yml --tags content"], ["Keep --tags content; drop --limit."])),
    ("How do you see what a play would run without running it?",
     ["--syntax-check", "--list-tasks", "--force", "-vvv"], 1, "--list-tasks prints them."),
    consoles=((_W, "ans-tags"),))


# =========================================================================== advanced 2: idempotence
_APPEND_PLAY = """---
- name: File handle limit
  hosts: webservers
  become: true
  tasks:
    - name: Raise the limit
      ansible.builtin.shell: echo 'fs.file-max = 200000' >> /etc/sysctl.d/90-app.conf
"""


def _appended(w, fleet):
    for name in _HOSTS:
        fleet[name]["files"]["/etc/sysctl.d/90-app.conf"] = {"content": "fs.file-max = 200000\n" * 3, "mode": "0644", "owner": "root"}


_fleet("ans-idempotence", {"limits.yml": _APPEND_PLAY}, _appended)
_LIMITS = ('- {hosts: webservers, become: true, tasks: [{name: Set the file handle limit, ansible.builtin.copy: '
           '{dest: /etc/sysctl.d/90-app.conf, content: "fs.file-max = 200000\\n"}}]}')


def _one_line(state):
    return all(_conf(state, h, "/etc/sysctl.d/90-app.conf") == "fs.file-max = 200000\n" for h in _HOSTS)


ANS_IDEMPOTENT = lesson(
    "ansible-make-it-idempotent", "Ansible", "advanced", "Every run makes the file longer",
    "Replace a shell command with a module that describes the result, repair the files and prove a second run changes nothing.",
    "A shell command does what it says every time. A module describes how things should end up and acts only if they differ.",
    "\"Add a spoon of sugar\" versus \"the tea should have one spoon of sugar\".",
    "Playbooks run on a schedule; one that is not repeatable damages a little more on every run.",
    ["idempotent | running again changes nothing", "shell | runs a command, no knowledge of the result", "copy | makes a file match",
     "changed_when | tells Ansible when a command changed something"],
    "flowchart LR\n  a[\"shell >>\"] -->|every run| longer[\"duplicate lines\"]\n  b[\"copy\"] -->|only if different| right[\"one line\"]",
    ["module | compares first | repeated side effects", "check mode | predicts changes | shell is skipped", "second run | proof | hidden drift"],
    ["changed on every run | a command or shell task | use a module", "Check mode shows nothing | shell cannot be predicted | use a module",
     "Duplicates remain | the module manages one line | manage the whole file"],
    "Use command or shell only where no module exists, and then add creates, removes or changed_when.",
    (see("look", "See the damage", "Read the play and the file on web01.",
         ["cat limits.yml", "ansible web01 -m ansible.builtin.command -a 'cat /etc/sysctl.d/90-app.conf'"],
         how="One line for every run so far."),
     task("rewrite", "Describe the result instead", "Rewrite limits.yml so the copy module writes the file with exactly one line.",
          _file("limits.yml", lambda t: "copy" in t and "/etc/sysctl.d/90-app.conf" in t and ">>" not in t, "limits.yml still appends with a shell command."),
          [f"echo '{_LIMITS}' > limits.yml", "ansible-playbook limits.yml --syntax-check"],
          ["dest and content; one-line YAML with { } and [ ] is allowed."]),
     task("repair", "Repair the hosts", "Preview the diff, then run it.", _all(_previewed("limits.yml"), _state_test(_one_line, "The file still has duplicate lines.")),
          ["ansible-playbook limits.yml --check --diff", "ansible-playbook limits.yml"], ["The diff should show lines being removed."]),
     task("prove", "Prove it is repeatable", "Run it once more.", _ran_clean("limits.yml"), ["ansible-playbook limits.yml"], ["Look for changed=0."])),
    ("Which task is idempotent?",
     ["shell: echo x >> f", "copy with dest and content", "command: useradd bob", "raw: mkdir d"], 1, "copy compares before writing."),
    consoles=((_W, "ans-idempotence"),), minutes=25)


# =========================================================================== production 1: a bad value rolled everywhere
_SITE_PLAY = """---
- name: Web application listener
  hosts: webservers
  become: true
  tasks:
    - name: Configure the listener
      ansible.builtin.template:
        src: templates/app.conf.j2
        dest: /etc/nginx/conf.d/app.conf
      notify: Restart nginx
  handlers:
    - name: Restart nginx
      ansible.builtin.service:
        name: nginx
        state: restarted
"""
_BAD_CONF = "server { listen 8081; root /srv/app; }\n"
_GOOD_CONF = "server { listen 8080; root /srv/app; }"


def _rolled_bad(w, fleet):
    for name in _HOSTS:
        files, unit = w.with_running(_APP_CONF, _BAD_CONF)
        fleet[name]["files"].update(files)
        fleet[name]["services"]["nginx"] = unit
        fleet[name]["packages"]["nginx"] = "1.24.0"


_fleet("ans-bad-rollout", {"site.yml": _SITE_PLAY, "templates/app.conf.j2": "server { listen {{ app_port }}; root /srv/app; }\n",
                           "group_vars/webservers.yml": "app_port: 8081\n"}, _rolled_bad)


def _serving(state, host):
    from apps.vmware_sim import awx_world as w

    return _conf(state, host, _APP_CONF).strip() == _GOOD_CONF and w.svc_current(state, host, "nginx", _APP_CONF)


ANS_ROLLBACK = lesson(
    "ansible-recover-a-bad-rollout", "Ansible", "production", "A wrong port reached every web server",
    "Find the value that caused it, fix it at the source, recover one host first and then the rest.",
    "The playbook did exactly what the variables said. Recovery is correcting the variable and running it again, carefully.",
    "A misprinted price list sent to every shop: fix the master copy, check one shop, then send it to all.",
    "Automation spreads a mistake as fast as a fix; recovery needs the same discipline as the release.",
    ["source of truth | the file the value comes from", "canary | the first host, checked alone", "handler | restarts only after a change",
     "drift | hand fixes that the next run undoes"],
    "flowchart LR\n  var[\"group_vars: app_port\"] --> tpl --> hosts[\"web01-03\"] --> lb[\"load balancer expects 8080\"]",
    ["source fix | stays fixed | the next run breaks it again", "canary | limits a second mistake | two outages", "handler | applies the file | old config still running"],
    ["All hosts unhealthy after a run | diff the variables | correct the value", "File right, service wrong | handler did not run | restart the service",
     "Fixed by hand, broken again | the source still wrong | fix the variable"],
    "Never repair each server by hand: the next scheduled run restores the fault. Ticket: the load balancer health check expects port 8080.",
    (see("scope", "Confirm the scope", "Ask all web servers what they are running.",
         ["ansible webservers -m ansible.builtin.command -a 'cat /etc/nginx/conf.d/app.conf'", "cat group_vars/webservers.yml"],
         how="All three listen on 8081, which is what the group variable says."),
     task("source", "Fix the source", "Set app_port to 8080.",
          _file("group_vars/webservers.yml", lambda t: "app_port: 8080" in t, "app_port is still not 8080."),
          ["sed -i 's/app_port: 8081/app_port: 8080/' group_vars/webservers.yml"], ["Change the variable, not the servers."]),
     task("canary", "Recover web01 first", "Preview the diff on web01, then apply to web01 only.",
          _all(_previewed("site.yml"), _state_test(lambda s: _serving(s, "web01") and not _serving(s, "web02"), "web01 alone should be recovered at this point.")),
          ["ansible-playbook site.yml --limit web01 --check --diff", "ansible-playbook site.yml --limit web01"], ["Use --limit web01."]),
     task("rest", "Recover the rest", "Apply to the whole group and confirm every host runs the corrected file.",
          _state_test(lambda s: all(_serving(s, h) for h in _HOSTS), "Not every web server is running the corrected configuration."),
          ["ansible-playbook site.yml"], ["Run without --limit."]),
     task("clean", "Prove it is stable", "Run once more.", _ran_clean("site.yml"), ["ansible-playbook site.yml"], ["changed=0 on every host."])),
    ("Why fix the variable instead of editing each server?",
     ["It is shorter", "The next run would restore the wrong value", "Ansible forbids edits", "SSH is slower"], 1,
     "The playbook's source is what gets enforced."),
    consoles=((_W, "ans-bad-rollout"),), minutes=25)


# =========================================================================== production 2: hosts that cannot be reached
_INV = ("[webservers]\nweb01 ansible_host=10.30.4.11\nweb02 ansible_host=10.30.4.21\n"
        "web03 ansible_host=10.30.4.13 ansible_user=admin\n")
_fleet("ans-unreachable", {"motd.yml": _MOTD_PLAY.replace("template:\n        src: templates/motd.j2", "copy:\n        content: \"Patched\\n\""),
                           "inventory.ini": _INV})


def _inventory_fixed(text: str) -> bool:
    return "10.30.4.12" in text and "10.30.4.21" not in text and "ansible_user=admin" not in text


ANS_UNREACHABLE = lesson(
    "ansible-unreachable-hosts", "Ansible", "production", "Two hosts are UNREACHABLE before a patch window",
    "Tell an address problem from a login problem, correct the inventory and complete the run on every host.",
    "UNREACHABLE means Ansible never got a working login. It is about the address, the user or the key, not the playbook.",
    "A courier who cannot deliver: wrong street, or right street and nobody accepts the ID.",
    "A patch run that silently skips unreachable hosts leaves them unpatched.",
    ["inventory file | hosts and their connection variables", "ansible_host | the address to connect to", "ansible_user | the login user",
     "UNREACHABLE | no connection, so no task ran"],
    "flowchart LR\n  ctl -->|wrong address| w2[\"web02\"]\n  ctl -->|wrong user| w3[\"web03\"]\n  ctl --> w1[\"web01 ok\"]",
    ["connection variables | say how to log in | timeouts and refusals", "ping module | tests login and Python | a network ping proves little",
     "recap | shows who was missed | unpatched hosts"],
    ["Connection timed out | the address | check against the server record", "Permission denied (publickey) | the user or key | use the automation account",
     "Fixed one, another fails | two causes | test every host"],
    "The asset record says web02 is 10.30.4.12 and all automation logs in as the service account from the machine credential, not as admin.",
    (see("ping", "Who can be reached?", "Ping all web servers using the project inventory.", ["ansible webservers -i inventory.ini -m ansible.builtin.ping"],
         how="Read the two different messages.", ok_codes=(4,)),
     see("vars", "Read the connection settings", "Show the inventory file.", ["cat inventory.ini"],
         how="Compare web02's address and web03's user with the record."),
     task("fix", "Correct the inventory", "Give web02 its recorded address and let web03 use the normal automation account.",
          _file("inventory.ini", _inventory_fixed, "web02's address or web03's user is still wrong."),
          ["sed -i 's/10.30.4.21/10.30.4.12/' inventory.ini", "sed -i 's/ ansible_user=admin//' inventory.ini",
           "ansible webservers -i inventory.ini -m ansible.builtin.ping"], ["Remove the ansible_user setting from web03's line."]),
     task("run", "Complete the run", "Run motd.yml with that inventory on every web server.",
          _state_test(lambda s: all(_conf(s, h, "/etc/motd").strip() == "Patched" for h in _HOSTS), "Not every web server has been done."),
          ["ansible-playbook motd.yml -i inventory.ini"], ["-i inventory.ini"])),
    ("What does UNREACHABLE tell you about the tasks?",
     ["They failed", "None of them ran on that host", "They ran twice", "They were skipped by tags"], 1, "Connection comes first."),
    consoles=((_W, "ans-unreachable"),), minutes=25)


LESSONS = (ANS_ADHOC, ANS_TEMPLATE, ANS_VAULT, ANS_DEBUG, ANS_TAGS, ANS_IDEMPOTENT, ANS_ROLLBACK, ANS_UNREACHABLE)
