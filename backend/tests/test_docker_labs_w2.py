"""Second wave of graded Docker labs (daemon, images, security, compose, operations): each fails untouched, passes only after
its own fix, rejects the tempting wrong repairs, protects its collateral, and is graded through the production dispatcher."""

import json
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import docker_daemon as dmn
from apps.vmware_sim import docker_engine as de
from apps.vmware_sim import docker_labs as dl
from apps.vmware_sim import docker_rt as rtm

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "docker-labs-w2"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]
SCEN = ROOT / "scenarios" / "docker"
DJ = "/etc/docker/daemon.json"


def cli(line):
    return ("cli", line)


def edit(path, content):
    return ("edit", path, content)


GOOD_DAEMON = '{"log-driver": "json-file", "log-opts": {"max-size": "10m", "max-file": "3"}, "live-restore": true}'
INSECURE_DAEMON = '{"log-driver": "json-file", "log-opts": {"max-size": "20m"}, "live-restore": false, "insecure-registries": ["registry.local:5000"]}'

GO_MULTI = """FROM golang:1.22 AS build
WORKDIR /src
COPY go.mod main.go ./
RUN CGO_ENABLED=0 go build -o /out/ledger-api .

FROM alpine:3.20
COPY --from=build /out/ledger-api /ledger-api
EXPOSE 8090
ENTRYPOINT ["/ledger-api"]
"""
REL_FIXED = "FROM python:3.12-slim\nARG APP_VERSION=dev\nENV APP_VERSION=$APP_VERSION\nWORKDIR /srv\nCOPY app.py ./\nEXPOSE 8083\nCMD [\"python\", \"app.py\"]\n"
CAT_FIXED = """FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py ./
EXPOSE 8084
HEALTHCHECK --interval=5s --timeout=3s --retries=2 CMD curl -f http://localhost:8084/health || exit 1
CMD ["python", "app.py"]
"""
PRICE_FIXED = "FROM python:3.12-slim\nWORKDIR /srv\nCOPY pricing.py ./\nEXPOSE 8085\nCMD [\"python\", \"pricing.py\"]\n"
LEDGER_NONROOT = "FROM python:3.12-slim\nRUN adduser --uid 10001 --disabled-password app\nWORKDIR /srv\nCOPY ledger.py ./\nRUN mkdir -p /data && chown -R app:app /data\nUSER app\nEXPOSE 8086\nCMD [\"python\", \"ledger.py\"]\n"
BILL_FIXED = "FROM python:3.12-slim\nWORKDIR /srv\nCOPY billing.py ./\nEXPOSE 8088\nCMD [\"python\", \"billing.py\"]\n"
WORKER_FIXED = "FROM python:3.12-slim\nWORKDIR /srv\nCOPY worker.py ./\nEXPOSE 8099\nCMD [\"python\", \"worker.py\"]\n"

OVERRIDE_BASE_FIXED = """services:
  db:
    image: postgres:16
    restart: unless-stopped
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD:-lab-only-pw}
  api:
    image: acme/orders-api:1.9
    restart: unless-stopped
    environment:
      DB_HOST: db
    depends_on:
      - db
    ports:
      - "8091:8091"
"""
SHOP_FIXED = """services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD:-lab-only-pw}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 2s
      retries: 10
    networks: [backend]
  api:
    image: acme/shop-api:2.0
    depends_on:
      db:
        condition: service_healthy
    networks: [frontend, backend]
  web:
    image: nginx:1.25
    depends_on:
      - api
    ports:
      - "8080:80"
    networks: [frontend]
networks:
  frontend: {}
  backend:
    internal: true
"""
PAY_FIXED = """services:
  api:
    image: acme/payments-api:1.0
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:8093/health"]
      interval: 5s
      timeout: 3s
      retries: 3
      start_period: 30s
    ports:
      - "8093:8093"
  web:
    image: nginx:1.25
    depends_on:
      api:
        condition: service_healthy
    ports:
      - "8080:80"
"""
PAY_PORT_ONLY = PAY_FIXED.replace("      start_period: 30s\n", "")

FIX = {
    "dock-daemon-json-invalid": [cli("systemctl status docker"), cli("dockerd --validate"), edit(DJ, GOOD_DAEMON), cli("dockerd --validate"),
                                 cli("sudo systemctl restart docker")],
    "dock-containerd-stopped": [cli("docker start invoices"), cli("systemctl status containerd"), cli("sudo systemctl enable --now containerd"), cli("docker start invoices")],
    "dock-registry-insecure-http": [cli("docker pull registry.local:5000/acme/ledger:2.4"), edit(DJ, INSECURE_DAEMON), cli("sudo systemctl reload docker"),
                                    cli("docker pull registry.local:5000/acme/ledger:2.4"),
                                    cli("docker run -d --name ledger -p 8082:8082 registry.local:5000/acme/ledger:2.4")],
    "dock-build-multistage-bloat": [cli("docker history acme/ledger-api:1.0"), edit("Dockerfile", GO_MULTI), cli("docker build -t acme/ledger-api:1.1 ."),
                                    cli("docker rm -f ledger-api"), cli("docker run -d --name ledger-api -p 8090:8090 acme/ledger-api:1.1")],
    "dock-build-arg-vs-env": [cli("docker logs releaseinfo"), edit("Dockerfile", REL_FIXED), cli("docker build --build-arg APP_VERSION=2.4.1 -t acme/releaseinfo:2.4.1-fixed ."),
                              cli("docker rm releaseinfo"), cli("docker run -d --name releaseinfo -p 8083:8083 acme/releaseinfo:2.4.1-fixed")],
    "dock-image-layers-cleanup": [cli("docker history acme/catalog-api:3.0"), edit("Dockerfile", CAT_FIXED), cli("docker build -t acme/catalog-api:3.1 ."),
                                  cli("docker rm -f catalog-api"), cli("docker run -d --name catalog-api -p 8084:8084 acme/catalog-api:3.1"), cli("sleep 12")],
    "dock-build-platform-mismatch": [cli("docker logs pricing"), edit("Dockerfile", PRICE_FIXED), cli("docker build -t acme/pricing:1.2.1 ."),
                                     cli("docker rm -f pricing"), cli("docker run -d --name pricing -p 8085:8085 acme/pricing:1.2.1")],
    "dock-run-as-root-nonroot": [cli("docker exec ledger id"), edit("Dockerfile", LEDGER_NONROOT), cli("docker build -t acme/ledger:1.2 ."),
                                 cli("docker rm -f ledger"), cli("docker run -d --name ledger -p 8086:8086 acme/ledger:1.2")],
    "dock-capabilities-privileged": [cli("docker inspect netmon"), cli("docker rm -f netmon"),
                                     cli("docker run -d --name netmon --cap-drop ALL --cap-add NET_ADMIN --security-opt no-new-privileges --restart unless-stopped -p 9115:9115 acme/netmon:1.0")],
    "dock-readonly-rootfs": [cli("docker run -d --name t1 --read-only acme/gateway:2.0"), cli("docker logs t1"), cli("docker rm -f t1"), cli("docker rm -f gateway"),
                             cli("docker run -d --name gateway --read-only --tmpfs /tmp --tmpfs /var/run/gateway --restart unless-stopped -p 8087:8087 acme/gateway:2.0")],
    "dock-secrets-env-leak": [cli("docker inspect billing"), edit("Dockerfile", BILL_FIXED), cli("docker build -t acme/billing:3.2 ."), cli("docker rm -f billing"),
                              cli("docker run -d --name billing -p 8088:8088 -v /srv/secrets/stripe_key:/run/secrets/stripe_key:ro -e STRIPE_KEY_FILE=/run/secrets/stripe_key acme/billing:3.2")],
    "dock-private-registry-pull-denied": [cli("docker pull registry.local:5000/acme/ledger:latest"), cli("cat registry.token | docker login -u deploy --password-stdin registry.local:5000"),
                                          cli("curl -s -u deploy:$(cat registry.token) http://registry.local:5000/v2/acme/ledger/tags/list"),
                                          cli("docker pull registry.local:5000/acme/ledger:2.4"),
                                          cli("docker run -d --name ledger -p 8089:8089 registry.local:5000/acme/ledger:2.4")],
    "dock-compose-profiles-missing-worker": [cli("docker compose config --profiles"), cli("echo COMPOSE_PROFILES=jobs >> .env"), cli("docker compose up -d")],
    "dock-compose-override-surprise": [cli("docker compose config"), edit("docker-compose.yml", OVERRIDE_BASE_FIXED), cli("rm docker-compose.override.yml"), cli("docker compose up -d")],
    "dock-compose-db-exposed-internal": [cli("ss -ltn"), edit("docker-compose.yml", SHOP_FIXED), cli("docker compose up -d")],
    "dock-compose-healthcheck-wrong-port": [cli("docker inspect -f '{{json .State.Health}}' app-api-1"), edit("docker-compose.yml", PAY_FIXED), cli("docker compose up -d")],
    "dock-restart-policy-daemon-restart": [cli("docker logs batch"), cli("docker update --restart unless-stopped queue"), cli("docker rm -f batch"),
                                           cli("docker run -d --name batch --restart on-failure:5 -e BATCH_MODE=incremental acme/batch:1.0"),
                                           cli("sudo systemctl restart docker"), cli("docker start batch")],
    "dock-logging-unbounded-disk": [cli("df -h"), cli("docker rm -f edge"),
                                    cli("docker run -d --name edge --restart unless-stopped -p 8443:8443 -e UPSTREAM=api.internal:8443 -v edge-cache:/var/cache/edge --log-opt max-size=50m --log-opt max-file=3 acme/edge:3.0")],
    "dock-cpu-memory-limits-noisy-neighbor": [cli("docker stats --no-stream"), cli("docker update --cpus 1 batch"), cli("docker update --memory 512m --memory-swap 512m batch"),
                                              cli("docker exec batch cat /sys/fs/cgroup/cpu.max")],
    "dock-prune-reclaim-disk": [cli("docker system df"), cli("docker container prune -f"), cli("docker image prune -f"), cli("docker builder prune -f"), cli("docker volume prune -f"),
                                cli("docker volume rm tmp-import-1 tmp-import-2"), cli("docker rmi acme/web:1.0 acme/web:1.1 acme/web:1.2 acme/web:1.3 python:3.12")],
    "dock-volume-backup-restore": [cli("docker volume inspect pgdata"), cli("docker stop db"),
                                   cli("docker run --rm -v pgdata:/data:ro -v /srv/backups:/backup alpine tar czf /backup/pgdata.tgz -C /data ."),
                                   cli("docker run --rm -v pgdata-v2:/data -v /srv/backups:/backup alpine tar xzf /backup/pgdata.tgz -C /data"), cli("docker rm -f db"),
                                   cli("docker run -d --name db --restart unless-stopped -p 5432:5432 -e POSTGRES_PASSWORD=lab-only-pw -v pgdata-v2:/var/lib/postgresql/data postgres:16")],
    "dock-rollback-bad-release": [cli("docker logs orders"), cli("docker rm -f orders"),
                                  cli("docker run -d --name orders --network backend -p 8094:8094 -e DB_HOST=db -e LOG_LEVEL=info -v orders-data:/var/lib/orders --restart unless-stopped --memory 256m -l tier=app acme/orders:2.0")],
    "dock-stop-sigterm-shell-form": [cli("docker stop worker"), cli("docker inspect -f '{{.Path}} {{.Args}}' worker"), edit("Dockerfile", WORKER_FIXED), cli("docker build -t acme/worker:1.1 ."),
                                     cli("docker rm -f worker"), cli("docker run -d --name worker -p 8099:8099 acme/worker:1.1"), cli("docker stop worker"), cli("docker start worker")],
    "dock-dns-internal-hostname": [cli("docker logs reports"), cli("docker rm -f reports"),
                                   cli("docker run -d --name reports --dns 10.0.0.2 --network backend -p 8095:8095 -e REPORT_TZ=Europe/Berlin acme/reports:2.2")],
    "dock-port-published-loopback-only": [cli("ss -ltn"), cli("docker rm -f reports"), cli("docker run -d --name reports --restart unless-stopped -e REPORT_TZ=UTC -p 8096:80 acme/reports-ui:4.0")],
}
SLUGS = list(FIX)


@override_settings(CACHES=LOCMEM)
class DockerLabW2Tests(SimpleTestCase):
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
            else:
                res = de.apply_action(sid, "write_file", {"path": step[1], "content": step[2]})
            self.assertTrue(res["ok"], res)

    def ok(self, sid, slug):
        return de.validate_docker_lab(sid, slug)

    def tasks(self, sid, slug):
        return de.lab_task_results(sid, slug)

    def assertFails(self, slug, steps, fragment=None, setup=()):
        sid = self.start(slug)
        self.do(sid, list(setup) + list(steps))
        ok, why = self.ok(sid, slug)
        self.assertFalse(ok, f"{slug} passed after a wrong repair {steps}")
        if fragment:
            state = de._load_session(sid)["state"]
            details = [why] + [t["detail"] for t in self.tasks(sid, slug) if not t["done"]]
            for pred in dl.LABS.labs[slug]["constraints"]:
                try:
                    details.append(pred(state)[1])
                except Exception:  # a constraint that cannot be evaluated is not the one this test is about
                    pass
            self.assertIn(fragment, " | ".join(details))
        return sid

    # ── registry and fixtures ───────────────────────────────────────────────

    def test_all_new_labs_are_registered_with_five_ordered_tasks_and_limitations(self):
        dl.LABS._load()
        for slug in SLUGS:
            lab = dl.LABS.labs.get(slug)
            self.assertIsNotNone(lab, slug)
            self.assertGreaterEqual(len(lab["tasks"]), 5, slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(lab["ticket"] and lab["title"])

    def test_untouched_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.ok(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why and why != "Validation passed", why)
                self.assertFalse(self.tasks(sid, slug)[-1]["done"], "the last task must not be vacuously true")

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                ok, why = self.ok(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}  tasks={self.tasks(sid, slug)}")
                self.assertTrue(all(t["done"] for t in self.tasks(sid, slug)))

    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            steps = FIX[slug]
            for cut in range(len(steps) - 1, 0, -1):
                if steps[cut][0] == "cli" and steps[cut][1].startswith(("docker logs", "docker inspect", "docker history", "ss ", "df ", "docker stats", "systemctl status",
                                                                         "dockerd --validate", "docker volume inspect", "docker system df", "docker compose config",
                                                                         "docker exec", "docker pull", "curl", "sleep", "docker start invoices", "docker rm")):
                    continue
                with self.subTest(slug=slug, without=steps[cut][1:2]):
                    sid = self.start(slug)
                    self.do(sid, steps[:cut])
                    self.assertFalse(self.ok(sid, slug)[0], f"{slug} passed without step {cut}: {steps[cut][:2]}")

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
                    self.assertFalse(self.ok(sid, slug)[0], f"{other}'s fix passed {slug}")

    # ── daemon labs ─────────────────────────────────────────────────────────

    def test_daemon_deleting_the_settings_or_keeping_the_remote_api_does_not_pass(self):
        slug = "dock-daemon-json-invalid"
        self.assertFails(slug, [edit(DJ, "{}"), cli("sudo systemctl restart docker")], "intended")
        no_comma = '{"log-driver": "json-file", "log-opts": {"max-size": "10m", "max-file": "3"}, "live-restore": true, "hosts": ["unix:///var/run/docker.sock", "tcp://0.0.0.0:2375"]}'
        sid = self.assertFails(slug, [edit(DJ, no_comma), cli("sudo systemctl restart docker")], "")
        self.assertEqual(dmn.unit(de._load_session(sid)["state"], "docker")["active"], "failed")

    def test_daemon_restart_needs_sudo(self):
        sid = self.start("dock-daemon-json-invalid")
        self.do(sid, [edit(DJ, GOOD_DAEMON)])
        res = de.apply_action(sid, "cli", {"line": "systemctl restart docker"})
        self.assertNotEqual(res["exit"], 0)
        self.assertIn("authentication", res["output"])

    def test_containerd_start_without_enable_is_not_enough(self):
        self.assertFails("dock-containerd-stopped", [cli("sudo systemctl start containerd"), cli("docker start invoices")], "disabled")

    def test_insecure_registry_restart_instead_of_reload_kills_the_cache_container(self):
        slug = "dock-registry-insecure-http"
        steps = [edit(DJ, INSECURE_DAEMON), cli("sudo systemctl restart docker"), cli("docker pull registry.local:5000/acme/ledger:2.4"),
                 cli("docker run -d --name ledger -p 8082:8082 registry.local:5000/acme/ledger:2.4")]
        self.assertFails(slug, steps, "cache")

    # ── image labs ──────────────────────────────────────────────────────────

    def test_multistage_without_cgo_disabled_builds_but_does_not_start(self):
        slug = "dock-build-multistage-bloat"
        dynamic = GO_MULTI.replace("CGO_ENABLED=0 ", "")
        sid = self.assertFails(slug, [edit("Dockerfile", dynamic), cli("docker build -t acme/ledger-api:1.1 .")], "CGO_ENABLED=0")
        self.assertIn("small", [t["id"] for t in self.tasks(sid, slug) if not t["done"]])

    def test_retagging_the_old_image_is_not_a_size_fix(self):
        self.assertFails("dock-build-multistage-bloat", [cli("docker tag acme/ledger-api:1.0 acme/ledger-api:1.1"), cli("docker rm -f ledger-api"),
                                                          cli("docker run -d --name ledger-api -p 8090:8090 acme/ledger-api:1.1")])

    def test_arg_without_build_argument_bakes_dev_and_runtime_override_does_not_count(self):
        slug = "dock-build-arg-vs-env"
        self.assertFails(slug, [edit("Dockerfile", REL_FIXED), cli("docker build -t acme/releaseinfo:2.4.1-fixed ."), cli("docker rm releaseinfo"),
                                cli("docker run -d --name releaseinfo -p 8083:8083 acme/releaseinfo:2.4.1-fixed")], "2.4.1")
        self.assertFails(slug, [cli("docker rm -f releaseinfo"), cli("docker run -d --name releaseinfo -p 8083:8083 -e APP_VERSION=2.4.1 acme/releaseinfo:2.4.1")], "ENV")

    def test_slim_base_alone_is_not_enough_to_get_under_200_mb(self):
        slug = "dock-image-layers-cleanup"
        slim_only = CAT_FIXED.replace(" && rm -rf /var/lib/apt/lists/*", "").replace("--no-cache-dir ", "")
        sid = self.assertFails(slug, [edit("Dockerfile", slim_only), cli("docker build -t acme/catalog-api:3.1 .")], "MB")
        no_pip_cache = CAT_FIXED.replace("--no-cache-dir ", "")
        self.assertFails(slug, [edit("Dockerfile", no_pip_cache), cli("docker build -t acme/catalog-api:3.1 .")], "pip")

    def test_overriding_the_build_platform_does_not_beat_a_pinned_from(self):
        slug = "dock-build-platform-mismatch"
        sid = self.assertFails(slug, [cli("docker build --platform linux/amd64 -t acme/pricing:1.2.1 .")], "arm64")
        st = de._load_session(sid)["state"]
        self.assertEqual(dl.rtm.find_image(st, "acme/pricing:1.2.1")["platform"], "linux/arm64")

    # ── security labs ───────────────────────────────────────────────────────

    def test_user_without_chown_crashes_and_root_user_is_not_a_fix(self):
        slug = "dock-run-as-root-nonroot"
        nochown = LEDGER_NONROOT.replace(" && chown -R app:app /data", "")
        self.assertFails(slug, [edit("Dockerfile", nochown), cli("docker build -t acme/ledger:1.2 .")], "chown")
        self.assertFails(slug, [edit("Dockerfile", LEDGER_NONROOT.replace("USER app", "USER root")), cli("docker build -t acme/ledger:1.2 .")], "USER")

    def test_capability_shortcuts_are_rejected(self):
        slug = "dock-capabilities-privileged"
        base = "docker run -d --name netmon --restart unless-stopped -p 9115:9115"
        self.assertFails(slug, [cli("docker rm -f netmon"), cli(f"{base} --cap-add NET_ADMIN acme/netmon:1.0")], "ALL")
        self.assertFails(slug, [cli("docker rm -f netmon"), cli(f"{base} --privileged acme/netmon:1.0")], "privileged")
        self.assertFails(slug, [cli("docker rm -f netmon"), cli(f"{base} --cap-drop ALL --security-opt no-new-privileges acme/netmon:1.0")], "cannot install")
        self.assertFails(slug, [cli("docker rm -f netmon"), cli(f"{base} --cap-drop ALL --cap-add NET_ADMIN --cap-add SYS_ADMIN --security-opt no-new-privileges acme/netmon:1.0")], "SYS_ADMIN")

    def test_readonly_with_only_tmp_fails_on_the_second_path(self):
        slug = "dock-readonly-rootfs"
        sid = self.assertFails(slug, [cli("docker rm -f gateway"), cli("docker run -d --name gateway --read-only --tmpfs /tmp --restart unless-stopped -p 8087:8087 acme/gateway:2.0")], "/var/run/gateway")
        res = de.apply_action(sid, "cli", {"line": "docker logs gateway"})
        self.assertIn("Read-only file system", res["output"])

    def test_secret_in_env_or_env_file_is_still_a_leak(self):
        slug = "dock-secrets-env-leak"
        key = "lab-fixture-stripe-key-0000"
        self.assertFails(slug, [edit("Dockerfile", BILL_FIXED), cli("docker build -t acme/billing:3.2 ."), cli("docker rm -f billing"),
                                cli(f"docker run -d --name billing -p 8088:8088 -e STRIPE_KEY={key} acme/billing:3.2")], "docker inspect")
        self.assertFails(slug, [edit("Dockerfile", BILL_FIXED), edit("billing.env", f"STRIPE_KEY={key}"), cli("docker build -t acme/billing:3.2 ."), cli("docker rm -f billing"),
                                cli("docker run -d --name billing -p 8088:8088 --env-file billing.env acme/billing:3.2")], "docker inspect")
        self.assertFails(slug, [cli("docker rm -f billing"), cli("docker run -d --name billing -p 8088:8088 -v /srv/secrets/stripe_key:/run/secrets/stripe_key:ro -e STRIPE_KEY_FILE=/run/secrets/stripe_key acme/billing:3.1")], "")

    def test_a_token_typed_on_the_command_line_or_an_rc_tag_fails_the_registry_lab(self):
        slug = "dock-private-registry-pull-denied"
        typed = [cli("docker login -u deploy -p lab-push-token-7f3a registry.local:5000"),
                 cli("curl -s -u deploy:$(cat registry.token) http://registry.local:5000/v2/acme/ledger/tags/list"),
                 cli("docker pull registry.local:5000/acme/ledger:2.4"), cli("docker run -d --name ledger -p 8089:8089 registry.local:5000/acme/ledger:2.4")]
        self.assertFails(slug, typed, "history")
        rc = FIX[slug][:3] + [cli("docker pull registry.local:5000/acme/ledger:2.5-rc1")]
        self.assertFails(slug, rc, "2.4")

    # ── compose labs ────────────────────────────────────────────────────────

    def test_profile_flag_alone_or_enabling_debug_is_not_the_fix(self):
        slug = "dock-compose-profiles-missing-worker"
        self.assertFails(slug, [cli("docker compose --profile jobs up -d")], "plain")
        self.assertFails(slug, [cli("echo COMPOSE_PROFILES=jobs,debug >> .env"), cli("docker compose up -d")], "debug")

    def test_deleting_the_override_loses_the_restart_policy(self):
        self.assertFails("dock-compose-override-surprise", [cli("rm docker-compose.override.yml"), cli("docker compose up -d")], "restart")

    def test_unpublishing_the_database_alone_does_not_segment_the_network(self):
        slug = "dock-compose-db-exposed-internal"
        flat = SHOP_FIXED.split("    networks: [backend]")[0].replace("    healthcheck:", "    healthcheck:") + "  api:\n    image: acme/shop-api:2.0\n    depends_on:\n      db:\n        condition: service_healthy\n  web:\n    image: nginx:1.25\n    ports:\n      - \"8080:80\"\n"
        self.assertFails(slug, [edit("docker-compose.yml", flat), cli("docker compose up -d")], "default")

    def test_correct_port_without_a_start_period_still_fails(self):
        slug = "dock-compose-healthcheck-wrong-port"
        sid = self.assertFails(slug, [edit("docker-compose.yml", PAY_PORT_ONLY), cli("docker compose up -d")], "start_period")
        res = de.apply_action(sid, "cli", {"line": "docker compose up -d"})
        self.assertIn("unhealthy", res["output"])

    def test_disabling_the_healthcheck_is_rejected(self):
        slug = "dock-compose-healthcheck-wrong-port"
        gone = PAY_FIXED.replace("    healthcheck:\n      test: [\"CMD\", \"wget\", \"-qO-\", \"http://localhost:8093/health\"]\n      interval: 5s\n      timeout: 3s\n      retries: 3\n      start_period: 30s\n", "    healthcheck:\n      disable: true\n")
        self.assertFails(slug, [edit("docker-compose.yml", gone), cli("docker compose up -d")])

    # ── operations labs ─────────────────────────────────────────────────────

    def test_setting_the_policy_after_the_daemon_restart_does_not_prove_it(self):
        slug = "dock-restart-policy-daemon-restart"
        steps = [cli("sudo systemctl restart docker"), cli("docker update --restart unless-stopped queue"), cli("docker rm -f batch"),
                 cli("docker run -d --name batch --restart on-failure:5 -e BATCH_MODE=incremental acme/batch:1.0"), cli("docker start queue")]
        self.assertFails(slug, steps, "BEFORE")
        self.assertFails(slug, [cli("docker update --restart unless-stopped queue"), cli("docker update --restart unless-stopped batch")], "BATCH_MODE")

    def test_logs_bounded_but_volume_forgotten_or_disk_not_freed(self):
        slug = "dock-logging-unbounded-disk"
        self.assertFails(slug, [cli("docker rm -f edge"), cli("docker run -d --name edge --restart unless-stopped -p 8443:8443 -e UPSTREAM=api.internal:8443 --log-opt max-size=50m --log-opt max-file=3 acme/edge:3.0")], "volume")
        sid = self.assertFails(slug, [cli("docker system prune -f")], "")
        self.assertGreaterEqual(dmn.host_usage_gb(de._load_session(sid)["state"])["pct"], 90)

    def test_cpu_limit_too_loose_or_memory_below_working_set_fails(self):
        slug = "dock-cpu-memory-limits-noisy-neighbor"
        self.assertFails(slug, [cli("docker update --cpus 2 batch"), cli("docker update --memory 512m --memory-swap 512m batch")], "cpus")
        sid = self.assertFails(slug, [cli("docker update --cpus 1 batch"), cli("docker update --memory 100m --memory-swap 100m batch")], "OOM")
        self.assertTrue(de._load_session(sid)["state"]["containers"][1]["rtst"]["oom"])

    def test_system_prune_everything_deletes_the_protected_archive(self):
        slug = "dock-prune-reclaim-disk"
        sid = self.assertFails(slug, [cli("docker system prune -a --volumes -f")], "ledger-archive")
        self.assertIsNone(rtm.find_volume(de._load_session(sid)["state"], "ledger-archive"))

    def test_prune_with_a_label_filter_protects_the_archive_and_still_frees_the_disk(self):
        slug = "dock-prune-reclaim-disk"
        sid = self.start(slug)
        self.do(sid, [cli("docker system df"), cli("docker container prune -f"), cli("docker image prune -f"), cli("docker builder prune -f"),
                      cli("docker volume prune -a -f --filter label!=keep=true"), cli("docker rmi acme/web:1.0 acme/web:1.1 acme/web:1.2 acme/web:1.3 python:3.12")])
        ok, why = self.ok(sid, slug)
        self.assertTrue(ok, why)

    def test_removing_the_old_volume_early_fails_the_migration(self):
        slug = "dock-volume-backup-restore"
        sid = self.start(slug)
        self.do(sid, FIX[slug] + [cli("docker volume rm pgdata")])
        ok, why = self.ok(sid, slug)
        self.assertFalse(ok)
        self.assertIn("pgdata", why)

    def test_rollback_without_the_network_or_with_the_old_image_fails(self):
        slug = "dock-rollback-bad-release"
        no_net = "docker run -d --name orders -p 8094:8094 -e DB_HOST=db -e LOG_LEVEL=info -v orders-data:/var/lib/orders --restart unless-stopped --memory 256m -l tier=app acme/orders:2.0"
        self.assertFails(slug, [cli("docker rm -f orders"), cli(no_net)], "restarting")
        self.assertFails(slug, [cli("docker rm -f orders"), cli(no_net.replace("--name orders", "--name orders --network backend").replace("acme/orders:2.0", "acme/orders:2.1"))])

    def test_init_on_the_old_image_does_not_replace_fixing_the_dockerfile(self):
        slug = "dock-stop-sigterm-shell-form"
        self.assertFails(slug, [cli("docker rm -f worker"), cli("docker run -d --name worker --init -p 8099:8099 acme/worker:1.0"), cli("docker stop worker"), cli("docker start worker")], "exec form")

    def test_add_host_is_rejected_where_a_dns_server_is_required(self):
        slug = "dock-dns-internal-hostname"
        self.assertFails(slug, [cli("docker rm -f reports"), cli("docker run -d --name reports --add-host ledger.corp.internal:10.20.30.40 --network backend -p 8095:8095 -e REPORT_TZ=Europe/Berlin acme/reports:2.2")], "--dns")

    def test_exposing_the_admin_ui_too_fails(self):
        slug = "dock-port-published-loopback-only"
        steps = FIX[slug] + [cli("docker rm -f admin-ui"), cli("docker run -d --name admin-ui --restart unless-stopped -p 9001:80 acme/reports-ui:4.0")]
        sid = self.start(slug)
        self.do(sid, steps)
        ok, why = self.ok(sid, slug)
        self.assertFalse(ok)
        self.assertIn("admin-ui", why)

    # ── collateral damage ───────────────────────────────────────────────────

    def test_collateral_damage_fails_the_lab(self):
        cases = {
            "dock-daemon-json-invalid": "docker rm -f cache",
            "dock-containerd-stopped": "docker rm -f web",
            "dock-compose-profiles-missing-worker": "docker stop app-db-1",
            "dock-restart-policy-daemon-restart": "docker update --restart no db",
            "dock-logging-unbounded-disk": "docker rm -f metrics",
            "dock-cpu-memory-limits-noisy-neighbor": "docker stop api",
            "dock-prune-reclaim-disk": "docker rm -f web",
            "dock-rollback-bad-release": "docker rm -f db",
        }
        for slug, line in cases.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                self.assertTrue(self.ok(sid, slug)[0], slug)
                self.do(sid, [cli(line)])
                self.assertFalse(self.ok(sid, slug)[0], f"{slug} still passes after: {line}")

    # ── model behaviour the labs rely on ────────────────────────────────────

    def test_proc_status_reports_the_capability_mask(self):
        sid = self.start("dock-capabilities-privileged")
        res = de.apply_action(sid, "cli", {"line": "docker exec netmon grep CapEff /proc/1/status"})
        self.assertIn("CapEff", res["output"])
        self.assertNotIn("0000000000001000", res["output"])  # privileged: every capability, not only NET_ADMIN

    def test_system_df_and_df_report_the_same_pressure(self):
        sid = self.start("dock-prune-reclaim-disk")
        out = de.apply_action(sid, "cli", {"line": "df -h"})["output"]
        self.assertIn("89%", out)
        df = de.apply_action(sid, "cli", {"line": "docker system df"})["output"]
        self.assertIn("Build Cache", df)
        self.assertIn("Local Volumes", df)

    # ── scenarios, hints, dispatcher ────────────────────────────────────────

    def test_every_new_scenario_has_matching_guided_steps_and_is_active(self):
        dl.LABS._load()
        for slug in SLUGS:
            d = yaml.safe_load((SCEN / slug / "scenario.yaml").read_text())
            self.assertEqual(d["slug"], slug)
            self.assertEqual(d["simulation_type"], "docker")
            self.assertIsNot(d.get("is_active"), False)
            self.assertGreaterEqual(len(d["objectives"]), 3)
            self.assertEqual(len(d["hints"]), 5)
            self.assertEqual([s["task"] for s in d["guided_mode"]["steps"]], [t[0] for t in dl.LABS.labs[slug]["tasks"]])
            self.assertTrue(d["limitations"])
            self.assertIn("exit 0", (SCEN / slug / "check.sh").read_text())

    def test_hints_name_real_identifiers_from_the_solution(self):
        for slug in SLUGS:
            d = yaml.safe_load((SCEN / slug / "scenario.yaml").read_text())
            blob = " ".join(h["content"] for h in d["hints"])
            self.assertTrue(any(tok in blob for tok in d["solution"]["summary"].replace(";", " ").split() if len(tok) > 6), slug)

    def test_the_two_weak_service_down_labs_were_rebuilt_on_state(self):
        for slug in ("docker-daemon-down", "docker-containerd-down"):
            d = yaml.safe_load((SCEN / slug / "scenario.yaml").read_text())
            self.assertEqual(d.get("graded_family"), "docker-practice")
            self.assertIn(slug, dl.LABS.labs)

    def test_outbound_state_hides_internals(self):
        sid = self.start("dock-private-registry-pull-denied")
        blob = json.dumps(de.get_state(sid, "dock-private-registry-pull-denied"))
        self.assertNotIn('"password"', blob)
        self.assertNotIn("app_models", blob)


from unittest.mock import MagicMock  # noqa: E402

from django.test import TestCase  # noqa: E402

from apps.labs.models import LabSession  # noqa: E402
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner  # noqa: E402
from tests import AuthMixin, ScenarioMixin  # noqa: E402

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class DockerLabW2DispatchTests(TestCase, AuthMixin, ScenarioMixin):
    """The new labs reach the Docker grader through the production dispatcher (not the terminal check.sh path), with
    per-task results served for the checklist."""

    def setUp(self):
        self.user = self.create_user()

    def test_each_new_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, fix in FIX.items():
            with self.subTest(slug=slug):
                tech = self.create_tech(name=f"Docker {slug[-14:]}")
                scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="docker", lab_mode="simulation", validation_script=STUB_CHECK)
                lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
                session = MagicMock()
                session.id = lab.id
                session.scenario = scenario
                prov = SimulationProvisioner()
                resource_id, _ = prov.provision(session)
                LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results and not results[-1]["done"])
                    for step in fix:
                        if step[0] == "cli":
                            de.apply_action(str(lab.id), "cli", {"line": step[1]})
                        else:
                            de.apply_action(str(lab.id), "write_file", {"path": step[1], "content": step[2]})
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(prov.validate_task(resource_id, slug, results[-1]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    de.drop_session(str(lab.id))
