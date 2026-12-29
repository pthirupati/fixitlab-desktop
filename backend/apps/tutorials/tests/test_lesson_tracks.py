"""Every technology has a full beginner-to-production track, listed in that order."""
from django.test import SimpleTestCase

from apps.tutorials.lessons import LESSONS
from apps.tutorials.lessons.tracks import LEVELS

TECHNOLOGIES = ("NVIDIA GPU", "AMD GPU", "AI infrastructure", "AI/ML", "Kubernetes", "Docker", "Linux", "RHEL", "Shell scripting",
                "Windows", "VMware", "OpenStack", "Bare metal", "Datacenter", "NetApp", "Dell EMC", "Commvault", "Networking", "Nmap",
                "Wireshark", "AWS", "Azure", "GCP", "Terraform")


class LessonTrackTests(SimpleTestCase):
    def test_every_technology_has_every_level(self):
        for tech in TECHNOLOGIES:
            with self.subTest(tech=tech):
                self.assertEqual({one.level for one in LESSONS if one.tech == tech}, set(LEVELS))

    def test_each_track_is_contiguous_and_in_level_order(self):
        seen = []
        for one in LESSONS:
            if not seen or seen[-1][0] != one.tech:
                seen.append((one.tech, []))
            seen[-1][1].append(LEVELS.index(one.level))
        self.assertEqual(len({tech for tech, _ in seen}), len(seen))
        for tech, ranks in seen:
            with self.subTest(tech=tech):
                self.assertEqual(ranks, sorted(ranks))
