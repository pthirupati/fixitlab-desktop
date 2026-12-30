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


@unittest.skipUnless(shutil.which("git") and shutil.which("bash") and os.name == "posix", "needs a real git")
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
