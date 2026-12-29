"""Shell scripting at the prompt: loops, conditions and exit statuses that change real files."""
from __future__ import annotations

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile

from .base import Lesson, quiz, run, task
from .track_kit import after
from .util import text_of

_CONF = "/srv/conf"
_NAMES = ("web", "api", "worker")


# =========================================================================== 1: loops
def _loop_setup(env):
    mkdir(env.state, _CONF, "755", "root")
    for name in _NAMES:
        mkfile(env.state, f"{_CONF}/{name}.conf", f"name={name}\ndebug={'false' if name == 'api' else 'true'}\n")


def _backed_up(env):
    for name in _NAMES:
        original = text_of(env, f"{_CONF}/{name}.conf")
        if text_of(env, f"{_CONF}/{name}.conf.bak") != original:
            return False, f"{name}.conf.bak is missing or differs from {name}.conf."
    return True, ""


def _debug_off(env):
    for name in _NAMES:
        if "debug=false" not in (text_of(env, f"{_CONF}/{name}.conf") or ""):
            return False, f"{name}.conf does not have debug=false."
        if text_of(env, f"{_CONF}/{name}.conf.bak") is None:
            return False, f"{name}.conf.bak is gone: keep a way back."
    return True, ""


LOOPS = Lesson(
    slug="shell-loops-and-backups", tech="Shell scripting", title="Do it to every file: loops with a way back", level="beginner", minutes=15,
    summary="Back up, inspect and change several files with a for loop.",
    simple="A for loop runs the same commands once for each item in a list.",
    analogy="Stamping each letter in a pile with the same stamp.",
    why="Editing files one by one invites a missed file. A loop treats them all alike.",
    words=(("variable", "a name holding a value, read with $"), ("loop", "repeat for each item"), ("condition", "run only if a command succeeds")),
    diagram="flowchart LR\n  list[\"web api worker\"] --> loop[\"for s in list\"]\n  loop --> body[\"commands using $s\"]\n  body --> loop",
    parts=(("list", "what to work on", "nothing happens"), ("loop variable", "the current item", "the same file is changed each time"),
           ("backup", "the way back", "a wrong edit cannot be undone")),
    failures=(("Only the last file changed", "echo the variable inside the loop", "use $s in the file name"),
              ("syntax error near done", "check for ; before do and done", "for x in a b; do cmd; done"),
              ("Edit cannot be undone", "ls *.bak", "back up before changing")),
    real_world="Good change scripts back up first, then change, then verify.",
    setup=_loop_setup, cwd=_CONF,
    steps=(
        run("look", "What is here?", "List the configuration files and read one.", ["ls", "cat web.conf"], [r"ls\b", r"cat\s+\S*\.conf"],
            how="Three small files, each with a debug setting."),
        task("backup", "Back up all three", "Copy each NAME.conf to NAME.conf.bak with one loop.", _backed_up,
             ["for s in web api worker; do cp $s.conf $s.conf.bak; done"], ["for s in web api worker; do ...; done", "Use $s twice in cp."]),
        run("find", "Which have debug on?", "Loop over the files and print the names that have debug=true.",
            ["for s in web api worker; do if grep -q debug=true $s.conf; then echo $s; fi; done"], [r"for\s+\w+\s+in\b.*"],
            how="grep -q prints nothing; the if uses only its success or failure."),
        task("off", "Turn debug off everywhere", "Set debug=false in all three files, keeping the backups.", _debug_off,
             ["for s in web api worker; do sed -i 's/debug=true/debug=false/' $s.conf; done"],
             ["sed -i edits the file in place.", "s/debug=true/debug=false/"]),
        quiz("quiz", "Check your understanding", "What decides whether an if block runs?",
             ["The text a command prints", "The exit status of the command", "The file size", "The shell version"], 1,
             "Exit status 0 means success, anything else means failure."),
    ),
)

# =========================================================================== 2: exit status and redirection
_LOG = "/var/log/app/app.log"
_LINES = ("INFO start", "ERROR db timeout", "INFO retry", "ERROR db timeout", "FATAL out of connections", "INFO shutdown")


def _log_setup(env):
    mkdir(env.state, "/var/log/app", "755", "root")
    mkfile(env.state, _LOG, "\n".join(_LINES) + "\n")


def _errors_saved(env):
    lines = (text_of(env, "/root/errors.log") or "").strip().splitlines()
    return lines == [x for x in _LINES if x.startswith("ERROR")], "/root/errors.log should hold exactly the ERROR lines."


def _counted(env):
    return (text_of(env, "/root/count.txt") or "").strip() == "2", "/root/count.txt should hold the number of ERROR lines."


def _status(env):
    return (text_of(env, "/root/status.txt") or "").strip() == "degraded", "/root/status.txt should say degraded, decided by the log."


STATUS = Lesson(
    slug="shell-exit-status", tech="Shell scripting", title="Exit statuses, redirection and decisions", level="intermediate", minutes=15,
    summary="Filter a log into files and let a command's success decide what happens next.",
    simple="Every command ends with a number: 0 for success. && runs the next command on success, || on failure.",
    analogy="A traffic light: green goes one way, red the other.",
    why="Health checks, pipelines and cron jobs all act on exit statuses, not on what was printed.",
    words=(("redirect", "> writes output to a file"), ("exit status", "0 success, other values failure"), ("$?", "status of the last command")),
    diagram="flowchart LR\n  cmd[\"grep -q FATAL log\"] -->|0 found| deg[\"echo degraded\"]\n  cmd -->|1 not found| ok[\"echo healthy\"]",
    parts=(("redirect", "keeps the output", "the result is lost"), ("&&", "continue on success", "later steps run after a failure"),
           ("||", "handle the failure", "errors pass silently")),
    failures=(("File was overwritten", "> replaces, >> appends", "use >> to add"),
              ("Script continues after an error", "echo $?", "chain with && or test the status"),
              ("grep reports failure", "status 1 means no match", "treat no match separately from an error")),
    real_world="Monitoring plugins report their result through the exit status.",
    setup=_log_setup,
    steps=(
        run("read", "Read the log", "Print the application log.", [f"cat {_LOG}"], [r"cat\s+\S*app\.log"], how="Note ERROR and FATAL lines."),
        task("errors", "Save the errors", "Write the ERROR lines to /root/errors.log.", _errors_saved,
             [f"grep ERROR {_LOG} > /root/errors.log"], ["grep prints matching lines.", "> FILE saves them."]),
        task("count", "Count them", "Write only the number of ERROR lines to /root/count.txt.",
             after(_counted, (r"(?:grep|awk|wc)\b.*(?:app\.log|errors\.log)", "a command that counts the ERROR lines")),
             [f"grep -c ERROR {_LOG} > /root/count.txt"], ["grep -c counts matching lines."]),
        task("decide", "Decide", "If the log has a FATAL line write degraded to /root/status.txt, otherwise healthy.",
             after(_status, (r"grep\b.*FATAL.*app\.log", "a search of the log for FATAL")),
             [f"grep -q FATAL {_LOG} && echo degraded > /root/status.txt || echo healthy > /root/status.txt"],
             ["grep -q succeeds when it finds a match.", "CMD && echo a > f || echo b > f"]),
        quiz("quiz", "Check your understanding", "What does exit status 0 mean?", ["Failure", "Success", "No output", "Timeout"], 1,
             "By convention zero is success."),
    ),
)

LESSONS = (LOOPS, STATUS)
