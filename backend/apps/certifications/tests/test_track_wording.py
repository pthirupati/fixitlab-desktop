"""Tracks and their certificates must read as practice, never as a real certification."""

import glob
import os

import yaml
from django.test import SimpleTestCase

from apps.certifications.management.commands.seed_certifications import DATA_DIR, TRACK_FILES


class TrackWordingTest(SimpleTestCase):
    def test_every_track_reads_as_practice(self):
        self.assertEqual(sorted(TRACK_FILES), sorted(map(os.path.basename, glob.glob(os.path.join(DATA_DIR, "*.yaml")))))
        for name in TRACK_FILES:
            with open(os.path.join(DATA_DIR, name), encoding="utf-8") as fh:
                track = yaml.safe_load(fh)["track"]
            with self.subTest(track=name):
                self.assertIn("practice track", track["name"])
                self.assertNotIn("Certified", track["name"])
                description = " ".join(track["description"].split())
                # Several objectives have no lab, so no track may promise full coverage.
                self.assertNotRegex(description.lower(), r"every objective|all objectives")
                self.assertRegex(description, r"does not make you certified|not an accredited qualification")
