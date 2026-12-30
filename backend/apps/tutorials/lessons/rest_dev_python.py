"""Python: two more lessons at every level."""
from __future__ import annotations

import ast

from ._kit import write
from .rest_dev_kit import called, edit, lab, py, sh

_PY = "Python"

_TOTAL = """def total(prices):
    result = 0
    for i in range(1, len(prices)):
        result = result + prices[i]
    return result


print(total([10, 20, 30]))
"""

_ROLES = """hosts = [("web01", "web"), ("web02", "web"), ("db01", "database"), ("web03", "web"), ("lb01", "proxy")]


def count_roles(rows):
    counts = {}
    for name, role in rows:
        counts[role] += 1
    return counts
"""

_LOAD = """def load_hosts(path):
    handle = open(path)
    return handle.read().split()


print(load_hosts("hosts.txt"))
"""

_CONF = """import json


def load_config(path):
    with open(path) as handle:
        config = json.load(handle)
    return config
"""

_DEFAULT = """def add_host(name, hosts=[]):
    hosts.append(name)
    return hosts


print(add_host("web01"))
print(add_host("db01"))
"""

_PING = """import os
import sys


def ping(host):
    return os.system("ping -c 1 " + host)


if __name__ == "__main__":
    sys.exit(ping(sys.argv[1]))
"""

_RETRY = """def call(fn):
    while True:
        try:
            return fn()
        except OSError:
            pass
"""

_STATE = """import json


def save(path, state):
    with open(path, "w") as handle:
        json.dump(state, handle)
"""


def _no_mutable_default(nodes):
    funcs = [n for n in nodes if isinstance(n, ast.FunctionDef)]
    return funcs and not any(isinstance(d, (ast.List, ast.Dict, ast.Set)) for f in funcs for d in f.args.defaults)


LESSONS = (
    lab(_PY, "beginner", "python-loops-and-lists", "A total that is always short", "Read a loop, find the skipped item and fix it.",
        ("A list keeps items in order and numbers them from 0. A loop visits them one by one.",
         "Counting apples in a row but starting at the second one.",
         "Off-by-one mistakes give wrong numbers without any error message."),
        "list=an ordered collection; index=position starting at 0; range=a sequence of numbers; sum=built-in that adds items",
        "prices > loop over items > running total > print",
        ["list | holds the values | nothing to add", "loop | visits each value | values are skipped", "return | hands back the result | caller gets None"],
        ["Result too small | print what the loop visits | start at the first item", "IndexError | the index reached len | stop before len",
         "Prints None | look for return | return the value"],
        "Prefer looping over the items themselves, or use sum, so there is no index to get wrong.",
        [sh("read", "Read the script", "Where does the loop start?", "cat total.py", "range starts at 1, so prices[0] is never added."),
         edit("fix", "Add every price", "Make total include the first item. It must work for any list.",
              py("total.py", lambda n: not [c for c in called(n, "range") if len(c.args) > 1 and getattr(c.args[0], "value", 0) == 1],
                 "total must add every price, including the first.",
                 "assert ns['total']([5, 6, 7]) == 18\nassert ns['total']([4]) == 4\n"),
              "sed -i 's/range(1, len(prices))/range(len(prices))/' total.py", ["range(len(prices)) starts at 0.", "sum(prices) is shorter still."]),
         sh("review", "Confirm the change", "Show the loop line again. You can also run python3 total.py where the code sandbox is on.",
            "grep -n range total.py", "The range now starts at 0.")],
        ("What is the index of the first item in a list?", "0", ["1", "-1", "len(list)"], "Indexes start at zero."),
        files={"total.py": _TOTAL}),

    lab(_PY, "beginner", "python-dictionary-counting", "Count servers by role without a KeyError", "Count with a dictionary and report the result.",
        ("A dictionary maps a key to a value. Asking for a key that is not there raises KeyError.",
         "A tally sheet: before adding a stroke to a row you must make the row.",
         "Counting and grouping are in almost every operations script."),
        "dictionary=key to value lookup; KeyError=the key does not exist; get=look up with a fallback; tuple=a fixed group of values",
        "list of hosts > for each role > add one > counts",
        ["rows | the input | nothing to count", "counts | one total per role | totals are lost", "get with 0 | creates a missing row | KeyError"],
        ["KeyError: web | is the key created first? | counts.get(role, 0) + 1", "Counts are all 1 | the value is overwritten | add to the old value",
         "Order looks random | dictionaries keep insertion order | sort before printing"],
        "collections.Counter does the same job; know what it saves you from.",
        [sh("read", "Read the script", "What happens the first time a role is seen?", "cat roles.py", "counts is empty, so counts[role] += 1 has nothing to add to."),
         edit("count", "Start every role at zero", "Make count_roles return the number of hosts per role.",
              py("roles.py", lambda n: called(n, "get") or called(n, "Counter") or called(n, "setdefault") or called(n, "defaultdict"),
                 "count_roles must cope with a role it has not seen yet.",
                 "assert ns['count_roles']([('a', 'web'), ('b', 'web'), ('c', 'db')]) == {'web': 2, 'db': 1}\n"),
              "sed -i 's/counts\\[role\\] += 1/counts[role] = counts.get(role, 0) + 1/' roles.py", ["dict.get(key, 0) returns 0 when the key is missing."]),
         edit("report", "Print a report", "Append code that prints the counts for hosts in alphabetical order of role.",
              py("roles.py", lambda n: called(n, "sorted") and called(n, "print") and len(called(n, "count_roles")) >= 1,
                 "Call count_roles(hosts), loop over the sorted result and print it."),
              ["echo 'for role, total in sorted(count_roles(hosts).items()):' >> roles.py", "echo '    print(role, total)' >> roles.py"],
              ["sorted(counts.items()) gives pairs in key order.", "Append lines with echo and >>."]),
         sh("review", "Read the finished script", "Look over the whole file.", "grep -n count roles.py", "A safe count and a sorted report.")],
        ("What does d.get('x', 0) return when x is missing?", "0", ["None", "An error", "x"], "The second argument is the fallback."),
        files={"roles.py": _ROLES}),

    lab(_PY, "intermediate", "python-files-and-exceptions", "Read a file without leaking or crashing", "Close files reliably and handle a missing one.",
        ("A with block closes the file even when something goes wrong. try and except decide what to do about an error.",
         "A door that shuts itself, and a plan for when the key does not fit.",
         "Long-running programs run out of file handles, and a traceback is a poor message for an operator."),
        "context manager=object used with 'with'; exception=an error that can be caught; FileNotFoundError=the path does not exist; traceback=where an error happened",
        "path > with open > read > list of hosts",
        ["with | closes the file | handles leak", "except | handles the expected error | the script dies", "empty result | a safe default | callers crash"],
        ["Too many open files | files are never closed | use with", "FileNotFoundError | wrong working directory | catch it and say which path",
         "Errors vanish | a bare except | catch the one you expect"],
        "Catch only what you can handle; let the rest fail loudly.",
        [sh("read", "Read the loader", "What closes the file?", ["cat load.py", "cat hosts.txt"], "Nothing closes it, and a wrong path would crash."),
         edit("with", "Use a context manager", "Rewrite load_hosts so the file is opened with 'with'.",
              py("load.py", lambda n: any(isinstance(x, ast.With) for x in n), "Open the file in a with block.",
                 "assert ns['load_hosts']('hosts.txt') == ['web01', 'web02', 'db01']\n"),
              write("load.py", "def load_hosts(path):", "    with open(path) as handle:", "        return handle.read().split()", "",
                    'print(load_hosts("hosts.txt"))'), ["with open(path) as handle:"]),
         edit("missing", "Handle a missing file", "When the file does not exist, print a message and return an empty list.",
              py("load.py", lambda n: any(isinstance(x, ast.ExceptHandler) and getattr(x.type, "id", "") in ("FileNotFoundError", "OSError") for x in n),
                 "Catch FileNotFoundError and return [].",
                 "assert ns['load_hosts']('nope.txt') == []\nassert ns['load_hosts']('hosts.txt') == ['web01', 'web02', 'db01']\n"),
              write("load.py", "def load_hosts(path):", "    try:", "        with open(path) as handle:", "            return handle.read().split()",
                    "    except FileNotFoundError:", '        print("no such file:", path)', "        return []", "",
                    'print(load_hosts("hosts.txt"))'), ["Wrap the with block in try."]),
         sh("review", "Review", "Read the result.", "grep -n except load.py", "One named exception, not everything.")],
        ("Why name the exception in except?", "So unrelated errors are not hidden", ["It is faster", "Python requires it", "To close the file"],
         "A bare except swallows bugs too."),
        files={"load.py": _LOAD, "hosts.txt": "web01\nweb02\ndb01\n"}),

    lab(_PY, "intermediate", "python-validate-configuration", "Reject a bad configuration at start-up", "Check required settings and fail with a clear message.",
        ("Read the settings once, check them, and stop immediately if something is missing.",
         "A pre-flight checklist: you find the problem on the ground, not in the air.",
         "A missing key found hours later, in the middle of a job, costs far more."),
        "JSON=a text format for data; schema=the shape data must have; ValueError=a value is not acceptable; fail fast=stop at the first sign of trouble",
        "config.json > load > check required keys > start",
        ["loader | parses the file | no settings", "validation | names what is missing | a crash later with no context", "types | a port must be a number | strange network errors"],
        ["KeyError deep in the code | was the config checked? | validate at load time", "JSONDecodeError | a trailing comma | fix the file",
         "Port is a string | quotes in the JSON | convert or reject"],
        "Libraries such as pydantic do this at scale; the idea is the same.",
        [sh("read", "Read both files", "What is missing from the config?", ["cat config.py", "cat config.json"], "There is no timeout, and nothing checks for it."),
         edit("validate", "Require the settings", "load_config must raise ValueError when host, port or timeout is missing.",
              py("config.py", lambda n: any(isinstance(x, ast.Raise) for x in n), "Raise ValueError naming the missing key.",
                 "import json\n"
                 "open('t.json', 'w').write(json.dumps({'host': 'a', 'port': 1}))\n"
                 "try:\n    ns['load_config']('t.json')\nexcept ValueError:\n    pass\nelse:\n    raise AssertionError('accepted')\n"
                 "open('g.json', 'w').write(json.dumps({'host': 'a', 'port': 1, 'timeout': 2}))\n"
                 "assert ns['load_config']('g.json')['timeout'] == 2\n"),
              write("config.py", "import json", "", "REQUIRED = (\"host\", \"port\", \"timeout\")", "", "def load_config(path):",
                    "    with open(path) as handle:", "        config = json.load(handle)", "    for key in REQUIRED:",
                    "        if key not in config:", "            raise ValueError(\"missing setting: \" + key)", "    return config"),
              ["Loop over the required names and test `key not in config`."]),
         edit("fix", "Complete the file", "Add a timeout of 5 seconds to config.json.",
              lambda env: _timeout_set(env),
              "sed -i 's/\"port\": 8080/\"port\": 8080, \"timeout\": 5/' config.json", ["JSON needs a comma between entries and no comma at the end."]),
         sh("review", "Check the JSON", "Read the file once more.", "cat config.json", "Three settings, valid JSON.")],
        ("When should configuration be checked?", "When the program starts", ["On first use", "Only in tests", "After a crash"],
         "Fail before doing any work."),
        files={"config.py": _CONF, "config.json": '{"host": "inventory.local", "port": 8080}\n'}),

    lab(_PY, "advanced", "python-mutable-default-argument", "A list that remembers too much", "Explain and fix a shared default argument.",
        ("A default value is created once, when the function is defined, and then reused by every call.",
         "One shared notepad handed to every visitor, when each expected a blank one.",
         "This bug only shows on the second call, so it often reaches production."),
        "default argument=value used when none is passed; mutable=can be changed in place; identity=being the very same object; None=the usual placeholder",
        "define function > one default list > every call appends to it",
        ["default | evaluated at definition | state leaks between calls", "None check | makes a fresh list | shared data", "return | gives the list back | nothing to inspect"],
        ["Results grow on each call | a list or dict default | default to None", "Tests pass alone and fail together | shared state | remove the default object",
         "Data of one user appears for another | a cache in a default | pass it in explicitly"],
        "Linters flag this; turn the rule on rather than relying on memory.",
        [sh("read", "Read the function", "What would the second print show?", "cat hosts.py", "The second call still holds web01."),
         edit("fix", "Make a new list per call", "Default hosts to None and create the list inside.",
              py("hosts.py", _no_mutable_default, "The default must not be a list, and each call needs its own.",
                 "assert ns['add_host']('a') == ['a']\nassert ns['add_host']('b') == ['b']\nassert ns['add_host']('c', ['x']) == ['x', 'c']\n"),
              write("hosts.py", "def add_host(name, hosts=None):", "    if hosts is None:", "        hosts = []", "    hosts.append(name)",
                    "    return hosts", "", 'print(add_host("web01"))', 'print(add_host("db01"))'),
              ["hosts=None in the signature.", "if hosts is None: hosts = []"]),
         sh("review", "Review", "Read the signature again.", "grep -n def hosts.py", "The default is None.")],
        ("When is a default value evaluated?", "Once, when the function is defined", ["At every call", "At import of the caller", "Never"],
         "That is why a list default is shared."),
        files={"hosts.py": _DEFAULT}),

    lab(_PY, "advanced", "python-subprocess-without-a-shell", "A host name that runs commands", "Remove a command injection.",
        ("When text is glued into a shell command, the shell reads it as commands. A list of arguments is never interpreted.",
         "Handing someone a form field instead of letting them write on your instruction sheet.",
         "Command injection turns a diagnostic script into a way into the server."),
        "injection=input treated as code; shell=the program that reads command lines; subprocess.run=start a program; timeout=give up after a limit",
        "user input > argument list > ping program",
        ["os.system | runs through a shell | input can add commands", "argument list | passes text as data | injection", "timeout | bounds the wait | the script hangs"],
        ["Unexpected files appear | input contained ; | pass a list", "Script never returns | no timeout | add timeout=", "Exit status ignored | returncode not used | return it"],
        "Also validate the input against what a host name may contain.",
        [sh("read", "Find the dangerous call", "Show the line that builds the command.", "grep -n os.system ping.py", "The host is concatenated into a shell line."),
         edit("list", "Run without a shell", "Use subprocess.run with a list of arguments, and no shell=True.",
              py("ping.py", lambda n: any(isinstance(c.args[0], ast.List) for c in called(n, "run") if c.args)
                 and not called(n, "system") and not any(isinstance(x, ast.keyword) and x.arg == "shell" for x in n),
                 "Call subprocess.run([...]) with a list, without os.system or shell=True."),
              write("ping.py", "import subprocess", "import sys", "", "def ping(host):",
                    '    return subprocess.run(["ping", "-c", "1", host]).returncode', "", 'if __name__ == "__main__":',
                    "    sys.exit(ping(sys.argv[1]))"), ["Each argument is its own list item."]),
         edit("timeout", "Bound the wait", "Give the call a timeout.",
              py("ping.py", lambda n: any(k.arg == "timeout" for c in called(n, "run") for k in c.keywords), "Pass timeout= to subprocess.run."),
              "sed -i 's/\"1\", host\\])/\"1\", host], timeout=5)/' ping.py", ["timeout=5 goes after the list."]),
         sh("review", "Review", "Read the finished script.", "cat ping.py", "No shell, a list of arguments and a limit.")],
        ("Why is a list of arguments safe?", "No shell parses the text, so it cannot become a command",
         ["It encrypts the input", "It runs as nobody", "Lists are read only"], "Data stays data."),
        files={"ping.py": _PING}),

    lab(_PY, "production", "python-retry-with-backoff", "Retries that do not make an outage worse", "Bound the attempts and wait longer each time.",
        ("Try again a few times, waiting longer between tries, then give up and report the error.",
         "Redialling a busy number: not a thousand times a second, and not for ever.",
         "Endless immediate retries hammer a service that is already struggling."),
        "backoff=waiting longer after each failure; jitter=a random part added to the wait; idempotent=safe to repeat; circuit breaker=stop calling for a while",
        "call > fails > wait 1s > wait 2s > give up",
        ["attempt limit | stops the loop | hangs for ever", "growing delay | gives the service room | a retry storm", "final raise | tells the caller | silent failure"],
        ["CPU spins during an outage | no delay | sleep between tries", "Job never ends | no limit | stop after N", "Errors disappear | the last one is swallowed | raise it"],
        "Retry only what is safe to repeat, and add jitter when many clients retry together.",
        [sh("read", "Read the retry loop", "When does it stop?", "cat retry.py", "Never: it spins while the error continues."),
         edit("bound", "Bound and space the retries", "call(fn, attempts=3, sleep=time.sleep) must sleep 1, 2, 4... seconds between tries and re-raise the last OSError.",
              py("retry.py", lambda n: any(isinstance(x, ast.Raise) for x in n)
                 and not any(isinstance(x, ast.While) and getattr(x.test, "value", None) is True for x in n),
                 "call needs a limit, growing delays through `sleep`, and must raise when all attempts fail.",
                 "waits = []\ndef bad():\n    raise OSError('down')\n"
                 "try:\n    ns['call'](bad, 4, waits.append)\nexcept OSError:\n    pass\nelse:\n    raise AssertionError('swallowed')\n"
                 "assert waits == [1, 2, 4]\nassert ns['call'](lambda: 7, 3, waits.append) == 7\n"),
              write("retry.py", "import time", "", "def call(fn, attempts=3, sleep=time.sleep):", "    for attempt in range(attempts):",
                    "        try:", "            return fn()", "        except OSError:", "            if attempt == attempts - 1:",
                    "                raise", "            sleep(2 ** attempt)"),
              ["for attempt in range(attempts)", "The delay is 2 ** attempt; do not sleep after the last try."]),
         sh("review", "Review", "Read the policy.", "cat retry.py", "Limited, spaced out, and honest when it fails.")],
        ("Why wait longer after each failure?", "To give the failing service room to recover", ["To save disk", "To use more threads", "To hide the error"],
         "Immediate retries add load at the worst time."),
        files={"retry.py": _RETRY}),

    lab(_PY, "production", "python-atomic-state-file", "A state file that is never half written", "Write to a temporary file and swap it into place.",
        ("Write the new content beside the old file, then rename it over the old one in a single step.",
         "Printing the new notice fully before taking the old one off the wall.",
         "A crash or a full disk in the middle of a write leaves an empty or broken file."),
        "atomic=happens completely or not at all; os.replace=rename over an existing file; flush=push buffered data out; fsync=ask the disk to store it",
        "state > temporary file > fsync > rename over the real file",
        ["temporary file | takes the risk of failing | the real file is damaged", "fsync | data reaches the disk | empty file after power loss",
         "os.replace | swaps in one step | readers see half a file"],
        ["State file is empty after a crash | written in place | write then rename", "Invalid JSON read by another job | read during a write | rename atomically",
         "Leftover .tmp files | a failure before the rename | clean them at start"],
        "The temporary file must be on the same filesystem, or the rename is not atomic.",
        [sh("read", "Read the writer", "What is in the file if the program dies halfway?", "cat state.py", "Opening with w empties the file first."),
         edit("atomic", "Swap the file in", "save must write to a temporary file and use os.replace to move it over path.",
              py("state.py", lambda n: called(n, "replace") and called(n, "dump"), "Write a temporary file and os.replace it over the target.",
                 "import json\nns['save']('s.json', {'n': 1})\nns['save']('s.json', {'n': 2})\nassert json.load(open('s.json')) == {'n': 2}\n"),
              write("state.py", "import json", "import os", "", "def save(path, state):", '    temp = path + ".tmp"',
                    '    with open(temp, "w") as handle:', "        json.dump(state, handle)", "        handle.flush()",
                    "        os.fsync(handle.fileno())", "    os.replace(temp, path)"), ["Write path + .tmp first, then os.replace(temp, path)."]),
         sh("review", "Review", "Find the swap.", "grep -n replace state.py", "Readers now see the old file or the new one.")],
        ("Why rename instead of writing in place?", "A rename is all or nothing", ["It is shorter", "It compresses the file", "It needs no permissions"],
         "Readers never see a partial file."),
        files={"state.py": _STATE}),
)


def _timeout_set(env):
    import json

    from .util import text_of

    try:
        value = json.loads(text_of(env, "/opt/app/config.json") or "")
        return value.get("timeout") == 5 and value.get("port") == 8080, "config.json needs \"timeout\": 5 and must stay valid JSON."
    except (ValueError, AttributeError):
        return False, "config.json is not valid JSON."


ANSWER_ONLY: tuple = ()
