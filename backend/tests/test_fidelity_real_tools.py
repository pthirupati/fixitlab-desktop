"""RM-009: the lab terminal compared with the real tool, where the real tool is installed (GitHub runners have git;
redis-server only where a job installs it).  Each case types the same commands into both and compares what a learner
acts on: the exit status of every step and the output of the probes.  Hashes, dates and hints are not compared.
"""
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

BASE = ["git init -q -b main", "git config user.name Lab", "git config user.email lab@example.com",
        "printf 'timeout=10\\nretries=2\\nlog=info\\n' > app.ini", "git add app.ini", "git commit -q -m base"]
TWO_MORE = ["echo one > one.txt", "git add one.txt", "git commit -q -m one", "echo two > two.txt", "git add two.txt", "git commit -q -m two"]


def subjects(text: str) -> list:
    """`git log --oneline` without hashes and ref decorations."""
    return [re.sub(r"^\*?\s*[0-9a-f]{7,} (\([^)]*\) )?", "", line) for line in text.splitlines() if line.strip()]


def plain(text: str) -> list:
    return [line.rstrip() for line in text.splitlines() if line.strip()]


# name -> (steps after BASE, probes: (command, how to read its output))
GIT_CASES = {
    "merge conflict": (["git switch -q -c feature", "sed -i 's/retries=2/retries=5/' app.ini", "git commit -q -am five", "git switch -q main",
                        "sed -i 's/timeout=10/timeout=30/' app.ini", "git commit -q -am thirty", "git merge feature"],
                       [("cat app.ini", plain)]),
    "clean merge": (["git switch -q -c feature", "echo x > x.txt", "git add x.txt", "git commit -q -m x", "git switch -q main",
                     "git merge -q feature"], [("git log --oneline", subjects), ("cat x.txt", plain)]),
    "revert": (TWO_MORE + ["git revert --no-edit HEAD~1"], [("git log --oneline", subjects), ("cat two.txt", plain), ("cat one.txt", plain)]),
    "reset and reflog recovery": (TWO_MORE + ["git reset -q --hard HEAD~2", "git reset -q --hard HEAD@{1}"],
                                  [("git log --oneline", subjects), ("cat two.txt", plain)]),
    "cherry-pick -x": (["git switch -q -c feature"] + TWO_MORE + ["git switch -q main", "git cherry-pick -x feature~1"],
                       [("git log --oneline", subjects), ("git show HEAD | grep -c 'cherry picked from commit'", plain),
                        ("cat two.txt", plain)]),
    "rebase": (["git switch -q -c feature"] + TWO_MORE + ["git switch -q main", "echo m > m.txt", "git add m.txt", "git commit -q -m main-work",
                                                          "git switch -q feature", "git rebase -q main"],
               [("git log --oneline", subjects)]),
    "untrack and amend": (["echo secret > .env", "echo run > run.sh", "git add .env run.sh", "git commit -q -m deploy",
                           "git rm -q --cached .env", "echo .env > .gitignore", "git add .gitignore", "git commit -q --amend --no-edit"],
                          [("git log --oneline", subjects), ("git status --short", plain), ("cat .env", plain)]),
    "stash": (["echo 'wip=1' >> app.ini", "git stash", "git status --short", "git stash pop"], [("git status --short", plain)]),
    "refusals": (["git commit -m nothing", "git switch -q -c side", "echo s > s.txt", "git add s.txt", "git commit -q -m s",
                  "git switch -q main", "git branch -d side", "git checkout no-such-branch", "git revert deadbeef"],
                 [("git branch", plain)]),
}


@unittest.skipUnless(shutil.which("git") and shutil.which("bash") and os.name == "posix" and os.uname().sysname == "Linux",
                     "needs a real git and GNU tools")
class GitFidelityTests(SimpleTestCase):
    def _real(self, folder, command):
        env = {**os.environ, "HOME": folder, "GIT_CONFIG_NOSYSTEM": "1", "GIT_EDITOR": "true", "LC_ALL": "C"}
        # one stream, as in a terminal
        done = subprocess.run(["bash", "-c", command], cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              timeout=30)
        return done.returncode, done.stdout

    def test_same_commands_same_results(self):
        for name, (steps, probes) in GIT_CASES.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as folder:
                shell = UnifiedSimulationEngine("vcs-rejected-push", "rhel").shell
                shell.run("mkdir -p /root/fidelity")
                shell.run("cd /root/fidelity")
                for command in BASE + steps:
                    code, _out = self._real(folder, command)
                    ours = shell.run(command)
                    self.assertEqual(shell.state.last_exit_code, code, f"{name}: `{command}` -> {ours}")
                for command, read in probes:
                    _code, real = self._real(folder, command)
                    self.assertEqual(read(shell.run(command)), read(real), f"{name}: `{command}`")


# Text tools every lab uses, against GNU coreutils, grep, sed and awk. name -> (files to create, commands).
TEXT_SETUP = ["printf 'web01 10.0.0.5 500\\nweb02 10.0.0.6 200\\ndb01 10.0.0.9 200\\nweb01 10.0.0.5 200\\n' > access.log",
              "mkdir -p conf/sub", "printf 'a=1\\nb=2\\n' > conf/app.conf", "touch conf/sub/empty.conf"]
TEXT_CASES = {
    "grep": ["grep web access.log", "grep -c 200 access.log", "grep -v web access.log", "grep -n db01 access.log",
             "grep -i WEB02 access.log", "grep nothing access.log", "grep -E 'web0[12] ' access.log", "grep -o '10\\.0\\.0\\.[0-9]*' access.log",
             "grep -r b=2 conf", "grep -l a=1 conf/app.conf", "grep -w web access.log", "grep x no-such-file"],
    "pipelines": ["cut -d' ' -f1 access.log | sort | uniq -c", "awk '{print $1}' access.log | sort -u", "sort -k3 -n access.log",
                  "sort -r access.log", "wc -l access.log", "wc -l < access.log", "head -n 2 access.log", "tail -n 1 access.log",
                  "tail -n +2 access.log", "awk '$3 == 500 {print $2}' access.log", "awk '{s += $3} END {print s}' access.log",
                  "cat access.log | tr a-z A-Z", "cut -d' ' -f2 access.log | sort | uniq -d"],
    "sed": ["sed 's/200/201/' access.log", "sed -n '2p' access.log", "sed '/db01/d' access.log", "sed -E 's/(web)0/\\1-/' access.log",
            "sed -i 's/a=1/a=3/' conf/app.conf", "cat conf/app.conf", "sed -n '/web02/,$p' access.log"],
    "files": ["find conf -name '*.conf' | sort", "find conf -type d | sort", "find conf -type f -empty", "ls -1 conf", "ls no-such-dir",
              "cp conf/app.conf conf/app.bak", "diff conf/app.conf conf/app.bak", "echo c=3 >> conf/app.bak",
              "diff conf/app.conf conf/app.bak", "mv conf/app.bak conf/sub/", "ls -1 conf/sub", "rm conf/sub", "rm -r conf/sub",
              "ls -1 conf", "chmod 640 conf/app.conf", "stat -c '%a %n' conf/app.conf", "basename /etc/hosts .txt", "dirname /var/log/x/y"],
    "shell": ["x=5; echo $((x * 3))", "for i in 1 2 3; do echo n$i; done", "if [ -f access.log ]; then echo yes; else echo no; fi",
              "false || echo fallback", "true && echo then", "echo ${HOME:+set} ${NOPE:-default}", "name=web01; echo ${name%01}-${name#web}",
              "echo 'a b  c' | wc -w", "seq 1 4 | paste -sd+ | bc", "printf '%05d|%-4s|\\n' 42 ab", "test -d conf; echo $?",
              "case web01 in web*) echo web;; *) echo other;; esac", "echo $(ls conf | wc -l)"],
}


@unittest.skipUnless(shutil.which("bash") and os.name == "posix" and os.uname().sysname == "Linux", "needs GNU tools")
class ShellFidelityTests(SimpleTestCase):
    def test_same_commands_same_output_and_status(self):
        different = []
        for name, commands in TEXT_CASES.items():
            with tempfile.TemporaryDirectory() as folder:
                env = {"PATH": os.environ["PATH"], "HOME": folder, "LC_ALL": "C"}
                shell = UnifiedSimulationEngine("vcs-rejected-push", "rhel").shell
                shell.run("mkdir -p /root/fidelity")
                shell.run("cd /root/fidelity")
                for command in TEXT_SETUP + commands:
                    real = subprocess.run(["bash", "-c", command], cwd=folder, env=env, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, text=True, timeout=30)
                    ours, code = shell.run(command), shell.state.last_exit_code
                    # Error wording differs between tool versions: for a failing command only the status is compared.
                    same = code == real.returncode and (real.returncode > 1 or "No such" in real.stdout
                                                        or plain(ours) == plain(real.stdout))
                    if not same:
                        different.append(f"{name}: `{command}`\n    real {real.returncode}: {real.stdout[:200]!r}\n    lab  {code}: {ours[:200]!r}")
        self.assertEqual(different, [], "\n" + "\n".join(different))


REDIS_STEPS = [
    "ping", "set greeting hello", "get greeting", "get missing", "exists greeting missing", "ttl greeting", "ttl missing",
    "expire greeting 100", "ttl greeting", "persist greeting", "type greeting", "set counter 41", "incr counter", "incr greeting",
    "hset user name ana role ops", "hget user name", "hgetall user", "get user", "lpush queue a b", "lrange queue 0 -1", "llen queue",
    "set greeting other nx", "set fresh v nx", "del greeting fresh missing", "dbsize", "config set maxmemory 100mb",
    "config get maxmemory", "config get appendonly",
]


@unittest.skipUnless(shutil.which("redis-server") and shutil.which("redis-cli"), "needs a real redis-server")
class RedisFidelityTests(SimpleTestCase):
    def test_same_commands_same_replies(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder:
            server = subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--dir", folder, "--bind", "127.0.0.1"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                def real(command):
                    return subprocess.run(f"redis-cli --no-raw -p {port} {command}", shell=True, capture_output=True, text=True,
                                          timeout=10).stdout.rstrip("\n")

                for _ in range(50):
                    if real("ping") == "PONG":
                        break
                    time.sleep(0.1)
                shell = UnifiedSimulationEngine("kv-promote-replica", "rhel").shell
                shell.run("redis-cli replicaof no one")
                shell.run("redis-cli flushall")
                real("flushall")
                for command in REDIS_STEPS:
                    self.assertEqual(shell.run(f"redis-cli {command}"), real(command), command)
            finally:
                server.terminate()
                server.wait(timeout=10)
