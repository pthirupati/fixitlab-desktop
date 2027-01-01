"""Lesson depth: a task cannot be passed by typing the answer in, and every command of the deeper lessons works."""

from unittest import mock

from django.test import SimpleTestCase

from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import (LESSONS, ansible_depth, aws_depth, engine_depth, get_lesson, git_depth, gpu_depth, linux_depth, net_depth,
                                    tf_depth)
from apps.tutorials.lessons import rest_delivery, rest_dev, rest_infra, rest_storage
from apps.tutorials.lessons.base import RUN, TASK

REST = (rest_delivery, rest_dev, rest_infra, rest_storage)
DEEPER = (gpu_depth, engine_depth, linux_depth, net_depth, tf_depth, git_depth, ansible_depth, aws_depth, *REST)

_SLO = "/root/slo.txt"
_REL = "/root/release.txt"

# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY = (
    ("ai-infra-capacity-inventory", "plan", ["echo gpus=8 replicas=4 > /root/plan.txt"]),
    ("ai-infra-fleet-report", "util", ["echo util=69 > /root/util.txt"]),
    ("ai-infra-fleet-report", "sick", ["echo sick=gpu-c > /root/sick.txt"]),
    ("aiml-detect-data-drift", "means", ["echo train=20.5 > /root/drift.txt", "echo live=31.5 >> /root/drift.txt"]),
    ("aiml-detect-data-drift", "misses", ["echo fn=1 > /root/fn.txt"]),
    ("aiml-serving-latency-slo", "p95", [f"echo p95=620 > {_SLO}"]),
    ("aiml-serving-latency-slo", "errors", [f"echo p95=620 > {_SLO}", f"echo errors=5 >> {_SLO}"]),
    ("aiml-serving-latency-slo", "verdict", [f"echo verdict=breached > {_SLO}"]),
    ("aiml-release-gate", "decide", [f"echo decision=reject > {_REL}"]),
    ("aiml-release-gate", "live", [f"echo decision=reject > {_REL}", f"echo serving=v1 >> {_REL}"]),
    ("datacenter-rack-power-budget", "calc", ["echo r01 8400 > /root/load.txt", "echo r02 12600 >> /root/load.txt",
                                               "echo r03 11200 >> /root/load.txt"]),
    ("datacenter-rack-power-budget", "over", ["echo r02 > /root/over.txt", "echo r03 >> /root/over.txt"]),
    ("datacenter-thermal-disk-triage", "verdict", ["echo verdict=no-replacement > /root/verdict.txt"]),
    ("datacenter-feed-loss-check", "decide", ["echo r02 > /root/risk.txt", "echo r03 >> /root/risk.txt",
                                              "echo decision=postpone > /root/change.txt"]),
    ("baremetal-hardware-inventory", "identity", ["echo Serial > /root/system.txt"]),
    ("baremetal-hardware-inventory", "nic", ["echo Speed > /root/nic.txt"]),
    ("baremetal-remote-recovery", "evidence", ["echo temp > /root/sensors.txt"]),
    ("baremetal-maas-lifecycle", "failed", ["echo failed > /root/failed.txt"]),
    ("nvidia-node-maintenance-window", "diag", ["echo Pass > /root/diag.txt"]),
    ("amd-node-maintenance", "baseline", ["echo gpu > /root/before.txt"]),
    ("nvidia-hardware-inventory", "inventory", ["echo gpus=8 nvswitches=6 > /root/inventory.txt"]),
    ("nvidia-driver-qualification", "record", ["echo driver=535.129.03 fabricmanager=535.129.03 > /root/baseline.txt"]),
    ("ai-infrastructure-architecture", "size", ["echo gpus_per_node=8 nodes=4 > /root/capacity.txt"]),
    ("linux-reading-logs", "name", ["echo payment-api > /root/culprit.txt"]),
    ("shell-exit-status", "count", ["echo 2 > /root/count.txt"]),
    ("shell-exit-status", "decide", ["echo degraded > /root/status.txt"]),
    ("docker-crashed-containers", "name", ["echo cache > /root/diagnosis.txt"]),
    ("rhel-selinux-web-content", "label", ["echo httpd_sys_content_t > /root/label.txt"]),
    ("rhel-selinux-web-content", "boolean", ["echo 'httpd_can_network_connect --> on' > /root/bool.txt"]),
    ("rhel-custom-port-firewall", "label", ["echo 'http_port_t tcp 8088' > /root/ports.txt"]),
    ("rhel-custom-port-firewall", "open", ["echo 8088/tcp > /root/fw.txt"]),
    ("rhel-security-patch-window", "before", ["echo el9 active > /root/before.txt"]),
    ("rhel-security-patch-window", "account", ["echo 'Maximum number of days: 90' > /root/age.txt"]),
    ("shell-scheduled-backup", "script", ["echo done > /root/backup.log"]),
    ("shell-scheduled-backup", "enable", ["echo app-backup > /root/timers.txt"]),
    ("soc-triage-an-alert", "verdict", ["echo '198.51.100.7 root escalate' > verdict.txt"]),
    ("soc-triage-an-alert", "benign", ["echo '192.0.2.20 key' > benign.txt"]),
    ("soc-contain-ransomware", "isolate", ["echo 'fs01 isolated' > hosts.txt"]),
    ("soc-contain-ransomware", "account", ["echo 'bob disabled' > users.txt"]),
    ("soc-contain-ransomware", "handover", ["echo 'fs01 bob nightly-28' > handover.txt"]),
    ("cyber-spot-phishing", "iocs", ["echo examp1e.test > indicators.txt", "echo 198.51.100.23 >> indicators.txt"]),
    ("cyber-incident-response", "contain", ["echo 'svc-backup disabled' > accounts.txt"]),
    ("cyber-incident-response", "timeline", ["echo '02:14 support2 4.2GB' > report.txt"]),
)


# one typed answer must not pass in the newer tracks either
ANSWER_ONLY += (
    ("networking-interface-shut", "up", ["echo up > /root/done.txt"]),
    ("git-review-before-commit", "commit", ["echo pool=20 > notes.txt"]),
    ("aws-iam-first-user", "attach", ["echo ReadOnlyAccess > /root/policy.txt"]),
)

ANSWER_ONLY += tuple(entry for module in REST for entry in module.ANSWER_ONLY)

# a level should never be a single lesson in these tracks
DEEPENED = ("Networking", "Terraform", "Git", "Ansible", "AWS", *(tech for module in REST for tech in module.DEEPENED))


def _step(lesson, step_id):
    return next(step for step in lesson.steps if step.id == step_id)


class AnswerOnlyTests(SimpleTestCase):
    def test_typing_the_answer_does_not_pass(self):
        for slug, step_id, commands in ANSWER_ONLY:
            with self.subTest(lesson=slug, step=step_id):
                lesson = get_lesson(slug)
                env = runtime.LessonEnv(lesson)
                for command in commands:
                    output, code = env.run(command)
                    self.assertEqual(code, 0, f"{command}\n{output}")
                self.assertFalse(runtime.check_step(env, _step(lesson, step_id))[0])


class DeeperLessonTests(SimpleTestCase):
    def test_every_command_succeeds_and_every_task_needs_its_work(self):
        for module in DEEPER:
            for lesson in module.LESSONS:
                env = runtime.LessonEnv(lesson)
                for step in lesson.steps:
                    if step.kind not in (RUN, TASK):
                        continue
                    with self.subTest(lesson=lesson.slug, step=step.id):
                        if step.kind == TASK:
                            self.assertFalse(runtime.check_step(env, step)[0], "passes before the work is done")
                        for command in step.commands:
                            output, code = env.run(command)
                            self.assertIn(code, step.ok_codes if step.kind == RUN else (0,), f"{command}\n{output}")
                        done, detail = runtime.check_step(env, step)
                        self.assertTrue(done, f"{detail} :: {env.transcript[-len(step.commands):]}")


class CoarseClockTests(SimpleTestCase):
    def test_a_replayed_commit_is_a_new_commit_when_the_clock_has_not_moved(self):
        # Windows' clock advances in steps, so the whole lesson can run inside one of them.
        with mock.patch("time.time", return_value=1_800_000_000.0):
            env = runtime.LessonEnv(git_depth.GIT_FORCED)
            for step in git_depth.GIT_FORCED.steps:
                if step.kind not in (RUN, TASK):
                    continue
                for command in step.commands:
                    env.run(command)
                done, detail = runtime.check_step(env, step)
                self.assertTrue(done, f"{step.id}: {detail}")


class TrackCoverageTests(SimpleTestCase):
    def test_three_lessons_at_every_level(self):
        for tech in DEEPENED:
            for level in ("beginner", "intermediate", "advanced", "production"):
                with self.subTest(track=tech, level=level):
                    found = [item.slug for item in LESSONS if item.tech == tech and item.level == level]
                    self.assertGreaterEqual(len(found), 3, found)


class EveryTrackTests(SimpleTestCase):
    def test_no_level_of_any_track_is_thin(self):
        thin = []
        for tech in dict.fromkeys(item.tech for item in LESSONS if item.tech != "Projects"):  # projects are one-off capstones
            for level in ("beginner", "intermediate", "advanced", "production"):
                found = sum(item.tech == tech and item.level == level for item in LESSONS)
                if found < 3:
                    thin.append(f"{tech} {level}: {found}")
        self.assertEqual(thin, [])
