"""Models are offered for removal only when this app downloaded them; installed ones are never downloaded again."""
import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.interviews.services.speech import store
from apps.interviews.services.speech.packs import PACKS
from desktop import config_store, downloads, jobs, ollama

from .helpers import Server

_TMP = tempfile.mkdtemp(prefix="fxl-remove-")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def fake_ollama(models: list):
    """An Ollama whose pull adds the model to ``models`` and whose delete removes it."""
    def tags(h):
        _send(h, json.dumps({"models": models}).encode())

    def pull(h):
        if not any(m["name"] == "qwen2.5:1.5b" for m in models):
            models.append({"name": "qwen2.5:1.5b", "digest": "ours", "size": 1000})
        _send(h, b'{"status": "success"}\n')

    return Server({"/api/version": (200, {"version": "0"}), "/api/tags": (200, tags),
                   "/api/pull": (200, pull), "/api/delete": (200, b"")})


def _send(h, body):
    h.send_response(200)
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(_TMP))
class RemovalBase(TestCase):
    def setUp(self):
        jobs.reset()
        (Path(_TMP) / "config.json").unlink(missing_ok=True)
        shutil.rmtree(Path(_TMP) / "speech", ignore_errors=True)
        env = mock.patch.dict(os.environ, {"FIXITLAB_SPEECH_DIR": str(Path(_TMP) / "speech"),
                                           "OLLAMA_MODELS": str(Path(_TMP) / "no-models")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ollama._ENV_KEYS])

    def serve(self, models):
        srv = fake_ollama(models)
        self.addCleanup(srv.close)
        url = override_settings(OLLAMA_URL=srv.url)
        url.enable()
        self.addCleanup(url.disable)
        return srv

    def pull(self, name="qwen2.5:1.5b"):
        ollama.pull_model(jobs.Job(id="p", kind="ollama-pull"), name)


class ModelOwnershipTests(RemovalBase):
    def test_a_model_we_downloaded_is_listed_and_removed(self):
        srv = self.serve([])
        self.pull()
        self.assertEqual(config_store.load()["downloaded_models"], {"qwen2.5:1.5b": "ours"})
        self.assertEqual(ollama.downloaded(), [{"name": "qwen2.5:1.5b", "bytes": 1000}])
        ollama.delete_model("qwen2.5:1.5b")
        self.assertEqual(json.loads(srv.deletes[0][1])["model"], "qwen2.5:1.5b")
        cfg = config_store.load()
        self.assertEqual((cfg["downloaded_models"], cfg["ollama_model"]), ({}, ""))
        self.assertNotIn("INTERVIEW_LLM_PROVIDER", os.environ)

    def test_a_model_the_learner_already_had_is_never_removed(self):
        srv = self.serve([{"name": "qwen2.5:1.5b", "digest": "theirs"}])
        self.pull()
        self.assertEqual(config_store.load()["downloaded_models"], {})
        self.assertEqual(ollama.downloaded(), [])
        with self.assertRaises(ValueError):
            ollama.delete_model("qwen2.5:1.5b")
        self.assertEqual(srv.deletes, [])

    def test_a_model_replaced_since_we_downloaded_it_is_left_alone(self):
        models = []
        srv = self.serve(models)
        self.pull()
        models[0]["digest"] = "newer"
        self.assertEqual(ollama.downloaded(), [])
        ollama.delete_model("qwen2.5:1.5b")
        self.assertEqual(srv.deletes, [])

    def test_installed_models_are_offered_without_a_download_even_when_ollama_is_stopped(self):
        folder = Path(_TMP) / "no-models" / "manifests" / "registry.ollama.ai" / "library" / "gemma3"
        folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, Path(_TMP) / "no-models", True)
        (folder / "latest").write_text("{}", encoding="utf-8")
        with override_settings(OLLAMA_URL="http://127.0.0.1:9"), \
                mock.patch.object(ollama, "find_binary", return_value="/usr/local/bin/ollama"):
            state = ollama.status()
        self.assertFalse(state["running"])
        self.assertEqual(state["available_models"], ["gemma3:latest"])

    def test_equivalent_tags_are_recognised(self):
        self.assertEqual(ollama.resolve_model("gemma3:4b", ["gemma3:latest"]), "gemma3:latest")
        self.assertEqual(ollama.resolve_model("gemma3:4b", ["gemma3:1b"]), "")


class VoicePackRemovalTests(RemovalBase):
    def test_only_the_pinned_files_are_removed(self):
        rel = PACKS["voice-te"][2][1][0]
        folder = store.pack_dir("voice-te")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(b"x" * 10)
        (folder / "mine.txt").write_text("keep", encoding="utf-8")
        self.assertEqual([i["id"] for i in downloads.items()], ["speech:voice-te"])
        result = downloads.remove(["speech:voice-te", "speech:../..", "llm:llama3"])
        self.assertEqual(result["removed"], ["speech:voice-te"])
        self.assertEqual(len(result["failed"]), 2)
        self.assertFalse((folder / rel).exists())
        self.assertTrue((folder / "mine.txt").exists())

    def test_the_endpoint_lists_and_validates(self):
        client = APIClient()
        response = client.get("/api/desktop/downloads/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": [], "ask": True})
        self.assertEqual(client.post("/api/desktop/downloads/", {"ids": "all"}, format="json").status_code, 400)


@override_settings(SCENARIO_PACKS_DIR=Path(_TMP) / "scenario_packs")
class PackAndInstallerRemovalTests(RemovalBase):
    def setUp(self):
        super().setUp()
        self.serve([])
        shutil.rmtree(Path(_TMP) / "scenario_packs", ignore_errors=True)
        shutil.rmtree(Path(_TMP) / "downloads", ignore_errors=True)
        (Path(_TMP) / "scenario_packs" / "core-labs" / "1.2.0").mkdir(parents=True)
        (Path(_TMP) / "scenario_packs" / "core-labs" / "1.2.0" / "scenario.yaml").write_text("x" * 100)
        config_store.save({"packs": {"core-labs": "1.2.0"}})
        folder = Path(_TMP) / "downloads"
        folder.mkdir()
        (folder / "FixItLab-9.9.9-mac.dmg").write_bytes(b"y" * 50)
        (folder / "last.json").write_text(json.dumps({"file": "FixItLab-9.9.9-mac.dmg", "version": "9.9.9"}))

    def test_interview_scope_does_not_list_packs_or_installers(self):
        self.assertEqual([i["id"] for i in downloads.items() if i["id"].startswith(("pack:", "installer:"))], [])

    def test_all_scope_lists_them_with_what_stays(self):
        rows = {i["id"]: i for i in downloads.items("all")}
        self.assertEqual(rows["pack:core-labs"]["bytes"], 100)
        self.assertEqual(rows["installer:FixItLab-9.9.9-mac.dmg"]["bytes"], 50)
        self.assertTrue(all(i["stays"] for i in rows.values()))

    def test_removing_them_forgets_them(self):
        result = downloads.remove(["pack:core-labs", "installer:FixItLab-9.9.9-mac.dmg"], "all")
        self.assertEqual(result["failed"], [])
        self.assertEqual(config_store.load()["packs"], {})
        self.assertFalse((Path(_TMP) / "scenario_packs" / "core-labs").exists())
        self.assertFalse((Path(_TMP) / "downloads" / "last.json").exists())

    def test_names_outside_the_folders_are_refused(self):
        result = downloads.remove(["pack:..", "installer:../config.json", "installer:last.json"], "all")
        self.assertEqual(len(result["failed"]), 3)
        self.assertEqual(config_store.load()["packs"], {"core-labs": "1.2.0"})

    def test_http_scope(self):
        client = APIClient()
        ids = [i["id"] for i in client.get("/api/desktop/downloads/?scope=all").json()["items"]]
        self.assertIn("pack:core-labs", ids)
        self.assertNotIn("pack:core-labs", [i["id"] for i in client.get("/api/desktop/downloads/").json()["items"]])
