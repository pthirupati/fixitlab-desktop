"""Ansible: preview and repair configuration drift, then write and run a first playbook on a control node."""
from __future__ import annotations

from .base import Lesson, quiz, run, task
from .util import engine_task, no_setup

_LAB = (("control-node", "ans-terminal-check-diff-fix-drift"),)
_MOTD = "Managed by Ansible"
_MOTD_PLAY = ('- {hosts: webservers, become: true, tasks: [{name: Set the banner, '
              'ansible.builtin.copy: {dest: /etc/motd, content: "' + _MOTD + '"}}]}')

# =========================================================================== 1: drift
DRIFT = Lesson(
    slug="ansible-drift-check-diff", tech="Ansible", title="Configuration drift: preview, apply, prove", level="intermediate", minutes=20,
    summary="Find what a playbook would change, change only the drifted host and show it is clean.",
    simple="A playbook describes how a server should look. Running it changes only what differs. "
           "Check mode shows the differences without changing anything.",
    analogy="Holding the architect's drawing against the built room before moving any wall.",
    why="Someone always edits a server by hand. You need to see the drift and repair it without touching healthy hosts.",
    words=(("inventory", "the list of managed hosts and their groups"), ("check mode", "report changes, make none"),
           ("diff", "the lines that would change"), ("idempotent", "a second run changes nothing"),
           ("handler", "a task that runs only when something changed, such as a restart")),
    diagram="flowchart LR\n  ctl[\"control node\"] -->|SSH| w1[\"web01\"]\n  ctl -->|SSH| w2[\"web02 (drifted)\"]\n  ctl -->|SSH| w3[\"web03\"]\n"
            "  play[\"baseline_sshd.yml\"] --> ctl",
    parts=(("inventory", "says which hosts exist", "the play matches nothing"),
           ("--limit", "restricts the run to chosen hosts", "a change reaches servers outside the window"),
           ("handler", "restarts sshd after a change", "the file is right but the service still uses the old one")),
    failures=(("UNREACHABLE", "ansible HOST -m ping", "fix the address, key or user in the inventory"),
              ("changed on every run", "run twice with --diff", "use a module that checks state instead of command"),
              ("File changed, behaviour did not", "check that a handler is notified", "notify the restart handler")),
    real_world="Change windows normally require the check output to be attached to the ticket before the real run.",
    setup=no_setup, consoles=_LAB,
    steps=(
        run("look", "Read the playbook and the inventory", "You are on the control node, in the project folder.",
            ["cat baseline_sshd.yml", "ansible-inventory --graph"], [r"cat\s+\S*baseline_sshd", r"ansible-inventory\b"],
            how="The play sets two sshd settings and restarts sshd only if they changed. web01 to web03 are in webservers."),
        task("preview", "Preview the drift on web02", "Show what would change on web02 without changing it.", engine_task("control-node", "preview"),
             ["ansible-playbook baseline_sshd.yml --check --diff -l web02"], ["--check changes nothing.", "--diff prints the lines; -l limits the hosts."]),
        task("apply", "Repair web02 only", "Apply the baseline to web02 and no other host.", engine_task("control-node", "apply"),
             ["ansible-playbook baseline_sshd.yml -l web02"], ["Remove --check and keep -l web02."]),
        task("verify", "Prove it is clean", "Run it once more and read the recap.", engine_task("control-node", "verify"),
             ["ansible-playbook baseline_sshd.yml -l web02"], ["A clean host reports changed=0."]),
        quiz("quiz", "Check your understanding", "What does changed=0 on a second run show?",
             ["The playbook did not run", "The host already matches the description", "Check mode was on", "No host matched"], 1,
             "Idempotent modules change only what differs, so nothing left to change means the host is compliant."),
    ),
)


# =========================================================================== 2: a first playbook
def _written(env):
    output, code = env.consoles["control-node"].run("cat motd.yml")
    return code == 0 and "ansible.builtin.copy" in output and "/etc/motd" in output, "motd.yml does not copy anything to /etc/motd yet."


def _rolled_out(env):
    from apps.vmware_sim import awx_world

    state = env.consoles["control-node"].state()
    for host in ("web01", "web02", "web03"):
        if awx_world.conf(state, host, "/etc/motd").strip() != _MOTD:
            return False, f"/etc/motd on {host} does not say '{_MOTD}' yet."
    return True, ""


FIRST_PLAY = Lesson(
    slug="ansible-first-playbook", tech="Ansible", title="Write a playbook and roll it out", level="beginner", minutes=20,
    summary="Ping the hosts, write a one-task play, dry-run it and apply it to the web group.",
    simple="A play says which hosts, and which tasks to run on them. Each task names a module and what the result should be.",
    analogy="A packing list: who it is for, and what must be in each bag when you are done.",
    why="Making the same change on many servers by hand is slow and leaves them different from each other.",
    words=(("play", "hosts plus tasks"), ("module", "the unit that does one kind of work, such as copy"),
           ("become", "run as root on the managed host")),
    diagram="flowchart LR\n  yml[\"motd.yml\"] --> run[\"ansible-playbook\"]\n  inv[\"inventory: webservers\"] --> run\n  run --> hosts[\"/etc/motd on web01, web02, web03\"]",
    parts=(("hosts", "chooses the targets", "the play changes the wrong servers"), ("module", "describes the desired result", "nothing happens"),
           ("become", "gives the rights to write /etc", "the task fails with permission denied")),
    failures=(("Syntax Error while loading YAML", "ansible-playbook FILE --syntax-check", "fix indentation or brackets"),
              ("Permission denied", "read the failed task", "add become: true"),
              ("skipping: no hosts matched", "ansible-inventory --graph", "use a group or host that exists")),
    real_world="Teams keep playbooks in Git, and the same file is run by hand, by a pipeline or by AWX.",
    setup=no_setup, consoles=_LAB,
    steps=(
        run("ping", "Can Ansible reach the hosts?", "Ping every host in the inventory.", ["ansible all -m ping"], [r"ansible\s+all\s+.*ping"],
            how="SUCCESS with pong means SSH and Python work on that host. It is not a network ping."),
        task("write", "Write the play",
             "Create motd.yml: a play for the webservers group, with become, that copies the text 'Managed by Ansible' to /etc/motd.",
             _written, [f"echo '{_MOTD_PLAY}' > motd.yml"],
             ["YAML also allows the one-line form with { } and [ ].", "The module is ansible.builtin.copy with dest and content."]),
        run("dry", "Dry run", "Preview what the play would change.", ["ansible-playbook motd.yml --check --diff"],
            [r"ansible-playbook\s+motd\.yml\s+.*--check"], how="changed lines in the recap with no real change made."),
        task("apply", "Roll it out", "Run the play for real so every web server has the banner.", _rolled_out,
             ["ansible-playbook motd.yml"], ["Run it without --check."]),
        quiz("quiz", "Check your understanding", "Why prefer the copy module over a shell echo task?",
             ["It is shorter", "It changes the file only when the content differs", "It needs no SSH", "It reboots the host"], 1,
             "A module compares first, so the run stays idempotent and check mode can predict it."),
    ),
)

LESSONS = (FIRST_PLAY, DRIFT)
