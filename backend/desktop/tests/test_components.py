"""Optional components: listed with sizes, downloaded with a checksum and resume, removed, and never bundled."""
from __future__ import annotations

import gzip
import hashlib
import io
import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop import components, downloads, jobs

from .helpers import Server
from .test_download_resume import ranged
from .test_local_ai import make_tar

ARCHIVE = make_tar({"package/lib/typescript.js": b"module.exports = {}" + os.urandom(3000)})


@override_settings(ROOT_URLCONF="config.urls_desktop")
class ComponentTests(TestCase):
    def setUp(self):
        jobs.reset()
        self.dir = Path(tempfile.mkdtemp(prefix="fxl-comp-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        data = override_settings(DATA_DIR=self.dir, SCENARIO_PACKS_DIR=self.dir / "scenario_packs")
        data.enable()
        self.addCleanup(data.disable)
        env = mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"})
        env.start()
        self.addCleanup(env.stop)

    def publish(self, archive=ARCHIVE, sha=None, **serve):
        srv = Server({"/t.tgz": (200, ranged(archive, **serve))})
        self.addCleanup(srv.close)
        artifact = components.Artifact("typescript", srv.url + "/t.tgz", len(archive),
                                       sha or hashlib.sha256(archive).hexdigest())
        real = components.COMPONENTS["typescript"]
        fake = components.Component(real.id, real.name, real.summary, real.licence, real.version, 1000,
                                    {"any": (artifact,)})
        patcher = mock.patch.dict(components.COMPONENTS, {"typescript": fake})
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self):
        components.install(jobs.Job(id="c", kind="component-typescript"), "typescript")

    def test_every_download_is_pinned_and_no_platform_is_left_unexplained(self):
        for component in components.COMPONENTS.values():
            for files in component.artifacts.values():
                for a in files:
                    self.assertTrue(a.url.startswith("https://"))
                    self.assertRegex(a.sha256, r"^[0-9a-f]{64}$")
                    self.assertGreater(a.size, 0)
                    host = a.url.split("/")[2]
                    self.assertIn(host, components.HOSTS)
            self.assertEqual(components.unsupported(component.id), "")

    def test_listed_installed_counted_and_removed(self):
        self.publish()
        listed = APIClient().get("/api/desktop/components/", REMOTE_ADDR="127.0.0.1").json()["components"]
        self.assertEqual({c["id"] for c in listed}, {"go", "typescript", "postgres", "linux"})
        self.assertFalse(any(c["installed"] for c in listed))
        self.assertIsNone(components.folder("typescript"))
        self.install()
        self.assertTrue((components.folder("typescript") / "package/lib/typescript.js").is_file())
        self.assertIn("component:typescript", [i["id"] for i in downloads.items("all")])
        self.assertEqual(downloads.remove(["component:typescript"], "all")["failed"], [])
        self.assertIsNone(components.folder("typescript"))

    def test_an_interrupted_download_continues(self):
        seen = []
        self.publish(drop_after=1000, seen=seen)
        with self.assertRaisesMessage(RuntimeError, "continues where it stopped"):
            self.install()
        self.assertTrue(any(i["id"].startswith("partial:typescript.") for i in downloads.items("all")))
        self.install()
        self.assertIn("bytes=1000-", seen)
        self.assertIsNotNone(components.folder("typescript"))

    def test_a_wrong_checksum_installs_nothing(self):
        self.publish(sha="0" * 64)
        with self.assertRaisesMessage(RuntimeError, "checksum"):
            self.install()
        self.assertIsNone(components.folder("typescript"))

    def test_the_initial_ramdisk_has_the_root_files_a_console_and_init(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            info = tarfile.TarInfo("./bin/busybox")
            info.size, info.mode = 3, 0o755
            tar.addfile(info, io.BytesIO(b"elf"))
        (self.dir / "root.tgz").write_bytes(buf.getvalue())
        image = components.initramfs(self.dir / "root.tgz")
        self.assertTrue(image.startswith(b"070701"))
        for name in (b"bin/busybox\0", b"dev/console\0", b"init\0", b"TRAILER!!!\0"):
            self.assertIn(name, image)
        self.assertEqual(len(image) % 4, 0)
        self.assertTrue(gzip.compress(image))

    def test_the_linux_files_are_served_only_by_name(self):
        get = lambda name: APIClient().get(f"/api/desktop/components/linux/files/{name}",  # noqa: E731
                                           REMOTE_ADDR="127.0.0.1").status_code
        self.assertEqual(get("libv86.js"), 404)
        folder = components.root() / "linux" / components.ALPINE_VERSION
        folder.mkdir(parents=True)
        (folder / "fixitlab.json").write_text("{}")
        (folder / "libv86.js").write_text("//")
        self.assertEqual(get("libv86.js"), 200)
        self.assertEqual(get("fixitlab.json"), 404)
