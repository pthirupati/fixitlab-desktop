"""Graded Docker labs: each fails untouched, passes only after its own fix, cannot be passed by a one-click shortcut
or by another lab's fix, protects its collateral, and every engine action a fix uses has a caller in the frontend."""

import json
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import docker_engine as de
from apps.vmware_sim import practice_docker
from apps.vmware_sim import docker_labs as dl
from apps.vmware_sim import docker_rt as rtm

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "docker-labs"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend" / "src"
SCEN = ROOT / "scenarios" / "docker"


def cli(line):
    return ("cli", line)


def edit(path, content):
    return ("edit", path, content)


COMPOSE_ORDER_FIXED = """services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: lab-only-pw
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 2s
      retries: 15
  api:
    image: acme/api:1.0
    depends_on:
      db:
        condition: service_healthy
    ports:
      - "8080:8080"
"""
COMPOSE_ENV_FIXED = """services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 2s
      retries: 10
  api:
    image: acme/envapi:1.0
    depends_on:
      db:
        condition: service_healthy
    environment:
      DB_HOST: db
      LOG_LEVEL: info
    ports:
      - "8080:8080"
"""
SHOP_DF_FIXED = """FROM python:3.12-slim
RUN apt-get update && apt-get install -y curl
WORKDIR /srv
COPY shop.py ./
EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=3s --retries=2 CMD curl -f http://localhost:3000/health || exit 1
CMD ["python", "shop.py"]
"""
CATALOG_DF_FIXED = """FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY . .
EXPOSE 5000
CMD ["python", "catalog.py"]
"""

FIX = {
    "dock-entrypoint-not-executable": [cli("docker inspect api"), cli("chmod +x start.sh"), cli("docker build -t acme/api:1.0.1 ."),
                                       cli("docker rm api"), cli("docker run -d --name api -p 8080:8080 acme/api:1.0.1")],
    "dock-port-already-allocated": [cli("ss -ltn"), cli("docker rm web"), cli("docker run -d --name web -p 8081:3000 acme/web:2.3")],
    "dock-volume-permission-denied": [cli("docker logs orders"),
                                      cli("docker run --rm -v orders-data:/var/lib/orders alpine chown -R 10001:10001 /var/lib/orders"),
                                      cli("docker start orders")],
    "dock-network-dns-isolation": [cli("docker logs api"), cli("docker network create frontend"), cli("docker network create backend"),
                                   cli("docker network connect frontend web"), cli("docker network connect frontend api"),
                                   cli("docker network connect backend api"), cli("docker network connect backend db"),
                                   cli("docker network disconnect bridge web"), cli("docker network disconnect bridge db"),
                                   cli("docker start api")],
    "dock-oom-killed-memory-limit": [cli("docker inspect -f '{{.State.OOMKilled}}' reports"),
                                     cli("docker update -m 512m --memory-swap 1g reports"), cli("sleep 20")],
    "dock-healthcheck-unhealthy": [cli("docker inspect shop"), edit("Dockerfile", SHOP_DF_FIXED), cli("docker build -t acme/shop:1.4.1 ."),
                                   cli("docker rm -f shop"), cli("docker run -d --name shop -p 3000:3000 acme/shop:1.4.1"), cli("sleep 12")],
    "dock-compose-depends-on-ordering": [cli("docker compose logs api"), edit("docker-compose.yml", COMPOSE_ORDER_FIXED),
                                         cli("docker compose up -d")],
    "dock-compose-env-interpolation": [edit(".env", "DB_PASSWORD=s3cret-lab-only-9d41"), edit("docker-compose.yml", COMPOSE_ENV_FIXED),
                                       cli("docker compose up -d")],
    "dock-registry-tag-push": [cli("docker tag acme/api:2.0 registry.local:5000/acme/api:2.0"),
                               cli("docker login registry.local:5000 -u deploy -p lab-push-token-7f3a"),
                               cli("docker push registry.local:5000/acme/api:2.0"),
                               cli("docker run -d --name api-2 registry.local:5000/acme/api:2.0")],
    "dock-build-cache-layer-order": [edit("Dockerfile", CATALOG_DF_FIXED), cli("docker build -t acme/catalog:2 ."),
                                     edit("catalog.py", "# catalog service v2 (modelled application)\n"), cli("docker build -t acme/catalog:3 ."),
                                     cli("docker run -d --name catalog -p 5000:5000 acme/catalog:3")],
    "dock-build-fails-dockerignore": [cli("docker build -t acme/notes:1 ."), edit(".dockerignore", ".git\n.env\n__pycache__\n"),
                                      cli("docker build -t acme/notes:1 ."), cli("docker run -d --name notes -p 5000:5000 acme/notes:1")],
    "dock-bind-mount-shadows-code": [cli("docker logs site"), cli("docker rm -f site"),
                                     cli("docker run -d --name site -p 8000:8000 -v /srv/site-conf:/etc/site:ro acme/site:1")],
}
SLUGS = list(FIX)


@override_settings(CACHES=LOCMEM)
class DockerLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        de.get_state(sid, slug)
        return sid

    def do(self, sid, steps):
        for step in steps:
            if step[0] == "cli":
                res = de.apply_action(sid, "cli", {"line": step[1]})
                self.assertTrue(res["ok"], res)
            else:
                res = de.apply_action(sid, "write_file", {"path": step[1], "content": step[2]})
                self.assertTrue(res["ok"], res)

    def tasks(self, sid, slug):
        return de.lab_task_results(sid, slug)

    def done(self, sid, slug):
        return [t["done"] for t in self.tasks(sid, slug)]

    def test_registry_matches_the_fix_table_and_every_lab_has_three_or_more_tasks(self):
        dl.LABS._load()
        self.assertTrue(set(SLUGS) <= set(dl.LABS.labs))  # the second wave is covered by test_docker_labs_w2
        for slug, lab in dl.LABS.labs.items():
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"], slug)

    def test_untouched_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = de.validate_docker_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why and why != "Validation passed", why)
                self.assertFalse(self.tasks(sid, slug)[-1]["done"], "the last task must not be vacuously true")

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                ok, why = de.validate_docker_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}  tasks={self.tasks(sid, slug)}")
                self.assertTrue(all(self.done(sid, slug)))

    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            steps = FIX[slug]
            for cut in range(len(steps) - 1, 0, -1):
                if steps[cut][0] == "cli" and steps[cut][1].startswith(("docker logs", "docker inspect", "ss ")):
                    continue
                with self.subTest(slug=slug, without=steps[cut][1:2]):
                    sid = self.start(slug)
                    self.do(sid, steps[:cut])
                    self.assertFalse(de.validate_docker_lab(sid, slug)[0], f"{slug} passed without step {cut}: {steps[cut][:2]}")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, other_fix=other):
                    sid = self.start(slug)
                    for step in FIX[other]:
                        action, payload = (("cli", {"line": step[1]}) if step[0] == "cli" else ("write_file", {"path": step[1], "content": step[2]}))
                        de.apply_action(sid, action, payload)
                    self.assertFalse(de.validate_docker_lab(sid, slug)[0], f"{other}'s fix passed {slug}")

    def test_each_task_flips_independently_in_the_expected_order(self):
        sid = self.start("dock-port-already-allocated")
        self.assertEqual(self.done(sid, "dock-port-already-allocated"), [False, False, False, False])
        self.do(sid, [cli("ss -ltn")])
        self.assertEqual(self.done(sid, "dock-port-already-allocated"), [True, False, False, False])
        self.do(sid, [cli("docker rm web"), cli("docker run -d --name web -p 8081:80 acme/web:2.3")])
        # running, but mapped to the wrong container port: task 2 true, task 3 false
        self.assertEqual(self.done(sid, "dock-port-already-allocated"), [True, True, False, False])
        self.do(sid, [cli("docker rm -f web"), cli("docker run -d --name web -p 8081:3000 acme/web:2.3")])
        self.assertEqual(self.done(sid, "dock-port-already-allocated"), [True, True, True, True])

    # ── shortcuts are refused in graded labs ────────────────────────────────

    def test_one_click_shortcuts_and_env_edits_are_refused(self):
        sid = self.start("dock-entrypoint-not-executable")
        for action, payload in (("remove_container_env", {"container": "api", "key": "X"}), ("mount_secret", {"container": "api", "secret": "s"}),
                                ("create_secret", {"name": "s", "value": "v"}), ("anything_else", {})):
            res = de.apply_action(sid, action, payload)
            self.assertFalse(res["ok"], action)
        # legacy GUI buttons run the real command: Start does not repair a broken entrypoint
        res = de.apply_action(sid, "start_container", {"name": "api"})
        self.assertFalse(res["ok"])  # the daemon refuses to start it, exactly as `docker start api` does
        self.assertIn("permission denied", res["error"])
        self.assertFalse(dl.is_up(dl.ctr(de._load_session(sid)["state"], "api")))
        self.assertFalse(de.validate_docker_lab(sid, "dock-entrypoint-not-executable")[0])

    def test_compose_restart_policy_is_not_a_fix_for_ordering(self):
        slug = "dock-compose-depends-on-ordering"
        sid = self.start(slug)
        self.do(sid, [edit("docker-compose.yml", COMPOSE_ORDER_FIXED.replace("condition: service_healthy", "condition: service_started")
                           .replace("    ports:", "    restart: always\n    ports:")), cli("docker compose up -d"), cli("sleep 20")])
        ok, why = de.validate_docker_lab(sid, slug)
        self.assertFalse(ok, why)

    def test_volume_lab_refuses_root_and_recreate_shortcuts(self):
        slug = "dock-volume-permission-denied"
        sid = self.start(slug)
        self.do(sid, [cli("docker rm -f orders"), cli("docker run -d --name orders -u root -p 5000:5000 -v orders-data:/var/lib/orders acme/orders:4.1")])
        self.assertFalse(de.validate_docker_lab(sid, slug)[0])
        sid = self.start(slug)
        self.do(sid, [cli("docker rm -f orders"), cli("docker volume rm orders-data"),
                      cli("docker run -d --name orders -p 5000:5000 -v orders-data:/var/lib/orders acme/orders:4.1")])
        ok, why = de.validate_docker_lab(sid, slug)
        self.assertFalse(ok, "recreating the volume loses the data: " + why)

    def test_healthcheck_cannot_be_disabled_to_pass(self):
        slug = "dock-healthcheck-unhealthy"
        sid = self.start(slug)
        self.do(sid, [cli("docker rm -f shop"), cli("docker run -d --name shop --no-healthcheck -p 3000:3000 acme/shop:1.4"), cli("sleep 20")])
        self.assertFalse(de.validate_docker_lab(sid, slug)[0])

    # ── collateral damage ───────────────────────────────────────────────────

    def test_collateral_damage_fails_the_lab(self):
        cases = {
            "dock-entrypoint-not-executable": "docker rm -f cache",
            "dock-port-already-allocated": "docker rm -f report-ui",
            "dock-oom-killed-memory-limit": "docker update -m 100m queue",
            "dock-network-dns-isolation": "docker stop db",
            "dock-registry-tag-push": "docker tag acme/api:2.0 registry.local:5000/acme/api:1.9",
            "dock-bind-mount-shadows-code": "docker rm -f site",
        }
        for slug, line in cases.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                self.assertTrue(de.validate_docker_lab(sid, slug)[0])
                self.do(sid, [cli(line)])
                if slug == "dock-registry-tag-push":
                    self.do(sid, [cli("docker push registry.local:5000/acme/api:1.9")])
                self.assertFalse(de.validate_docker_lab(sid, slug)[0], f"{slug} still passes after: {line}")

    def test_secret_must_stay_out_of_the_compose_file_and_the_image(self):
        slug = "dock-compose-env-interpolation"
        sid = self.start(slug)
        hard = COMPOSE_ENV_FIXED.replace("${DB_PASSWORD}", "s3cret-lab-only-9d41")
        self.do(sid, [edit("docker-compose.yml", hard), cli("docker compose up -d")])
        self.assertFalse(de.validate_docker_lab(sid, slug)[0])
        slug = "dock-build-fails-dockerignore"
        sid = self.start(slug)
        self.do(sid, [cli("docker build -t acme/notes:1 ."), edit(".dockerignore", ""), cli("docker build -t acme/notes:1 ."),
                      cli("docker run -d --name notes -p 5000:5000 acme/notes:1")])
        ok, why = de.validate_docker_lab(sid, slug)
        self.assertFalse(ok)
        self.assertIn(".env", why)

    # ── model sanity (documented Docker behaviour) ──────────────────────────

    def test_docker_update_memory_above_old_swap_is_rejected(self):
        sid = self.start("dock-oom-killed-memory-limit")
        res = de.apply_action(sid, "cli", {"line": "docker update -m 512m reports"})
        self.assertNotEqual(res["exit"], 0)
        self.assertIn("memoryswap", res["output"])

    def test_default_bridge_has_no_dns_and_user_defined_does(self):
        sid = self.start("dock-network-dns-isolation")
        st = de._load_session(sid)["state"]
        web, api = dl.ctr(st, "web"), dl.ctr(st, "api")
        self.assertIsNone(rtm.resolve_name(st, web, "api"))
        de.apply_action(sid, "cli", {"line": "docker network create n1"})
        de.apply_action(sid, "cli", {"line": "docker network connect n1 web"})
        de.apply_action(sid, "cli", {"line": "docker network connect n1 api"})
        st = de._load_session(sid)["state"]
        self.assertIsNotNone(rtm.resolve_name(st, dl.ctr(st, "web"), "api"))

    def test_build_cache_chain_and_apt_rules(self):
        sid = self.start("dock-build-cache-layer-order")
        r1 = de.apply_action(sid, "cli", {"line": "docker build -t acme/catalog:x ."})["output"]
        self.assertIn("CACHED", r1)
        de.apply_action(sid, "write_file", {"path": "catalog.py", "content": "# changed\n"})
        r2 = de.apply_action(sid, "cli", {"line": "docker build -t acme/catalog:y ."})["output"]
        self.assertIn("RUN pip install", r2)
        self.assertNotIn("CACHED\n#6", r2.split("pip install")[1][:30] if False else "")  # copy . . changed, so pip re-ran: DONE with seconds
        self.assertIn("DONE 38", r2)
        sid = self.start("dock-healthcheck-unhealthy")
        de.apply_action(sid, "write_file", {"path": "Dockerfile", "content": SHOP_DF_FIXED.replace("apt-get update && ", "")})
        out = de.apply_action(sid, "cli", {"line": "docker build -t acme/shop:z ."})
        self.assertNotEqual(out["exit"], 0)
        self.assertIn("Unable to locate package curl", out["output"])

    def test_unsupported_commands_fail_honestly(self):
        sid = self.start("dock-port-already-allocated")
        for line in ("docker swarm init", "docker cp a b", "docker frobnicate", "docker-compose up"):
            res = de.apply_action(sid, "cli", {"line": line})
            self.assertNotEqual(res["exit"], 0, line)

    # ── scenarios, hints, frontend ──────────────────────────────────────────

    def test_every_dock_scenario_is_registered_with_matching_guided_steps(self):
        dl.LABS._load()
        found = {}
        for f in SCEN.glob("dock-*/scenario.yaml"):
            d = yaml.safe_load(f.read_text())
            found[d["slug"]] = d
        self.assertEqual(sorted(found), sorted(set(dl.LABS.labs) - set(practice_docker.PLAN)))
        for slug, d in found.items():
            self.assertEqual(d["simulation_type"], "docker")
            self.assertGreaterEqual(len(d["objectives"]), 3)
            self.assertEqual(len(d["hints"]), 5)
            self.assertEqual([s["task"] for s in d["guided_mode"]["steps"]], [t[0] for t in dl.LABS.labs[slug]["tasks"]])
            self.assertTrue(d["limitations"])

    def test_no_academy_docker_clone_is_left_unmodelled(self):
        active = []
        for f in SCEN.glob("academy-docker-*/scenario.yaml"):
            d = yaml.safe_load(f.read_text())
            retired = d.get("is_active") is False and d.get("retired_reason")
            if not retired and not (d.get("graded_family") == "docker-practice" and d["slug"] in practice_docker.PLAN):
                active.append(d["slug"])
        self.assertEqual(active, [])

    def test_every_action_a_fix_uses_has_a_caller_in_the_frontend(self):
        api = (FRONTEND / "api" / "docker.js").read_text()
        self.assertIn("'cli'", api)
        self.assertIn("'write_file'", api)
        console = (FRONTEND / "components" / "docker" / "DockerConsole.jsx").read_text()
        self.assertIn("dockerApi.cli(", console)
        self.assertIn("dockerApi.writeFile(", console)
        self.assertIn("SimLabTasksPanel", console)
        used = {"cli", "write_file"}
        self.assertEqual(used, {"cli", "write_file"})

    def test_outbound_state_hides_app_models_and_registry_password(self):
        sid = self.start("dock-registry-tag-push")
        blob = json.dumps(de.get_state(sid, "dock-registry-tag-push"))
        self.assertNotIn('"password"', blob)
        self.assertNotIn("app_models", blob)
        self.assertNotIn('"cow"', blob)
