"""Container security labs: non-root users, capabilities, read-only root file systems, secrets kept out of the
environment, and a private registry that needs credentials."""

from __future__ import annotations

from . import docker_cli as cli
from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_model, build_image, ctr, finish_setup, image_boots, is_up, saw, sh


def _df(state: dict) -> list[tuple[str, str, int]]:
    return rtm.parse_dockerfile(rtm.context_files(state).get("Dockerfile", {}).get("content", ""))


def _images(state: dict, repo: str) -> list[dict]:
    return [i for i in state.get("images", []) if i["repository"] == repo and not i.get("dangling")]


def _hostdir(state: dict, path: str, files: dict[str, dict] | None = None) -> None:
    table = {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}}
    for name, node in (files or {}).items():
        table["/" + name] = node
    rtm.rt(state).setdefault("hostdirs", {})[path] = table


# ── 1. a service that runs as root ──────────────────────────────────────────

LEDGER_DF = """FROM python:3.12-slim
WORKDIR /srv
COPY ledger.py ./
RUN mkdir -p /data
EXPOSE 8086
CMD ["python", "ledger.py"]
"""


def _setup_nonroot(state: dict) -> None:
    add_file(state, "Dockerfile", LEDGER_DF)
    add_file(state, "ledger.py", "# ledger service (modelled application)\n")
    app_model(state, "ledger.py", name="ledger", listen=[8086], writes=["/data"], write_file="ledger.db", health_path="/", mem_mb=40)
    build_image(state, "acme/ledger:1.0")
    sh(state, "docker run -d --name ledger -p 8086:8086 acme/ledger:1.0")
    finish_setup(state)


def _nr_images(state):
    return [i for i in _images(state, "acme/ledger") if i["tag"] != "1.0"]


def _nr_diag(state):
    return (True, "") if saw(state, "exec", "inspect", target="ledger") else (False, "check who the process runs as: docker exec ledger id, or docker inspect -f '{{.Config.User}}' ledger")


def _nr_dockerfile(state):
    users = [r.strip() for w, r, _ in _df(state) if w == "USER"]
    if not users or users[-1].split(":")[0] in ("root", "0"):
        return False, "the Dockerfile has no USER instruction (or switches back to root): add a non-root user and USER <name>"
    return True, ""


def _nr_image(state):
    if not _nr_dockerfile(state)[0]:
        return False, "add USER to the Dockerfile first"
    cands = [i for i in _nr_images(state) if (i["cfg"].get("user") or "root") not in ("root", "0")]
    if not cands:
        return False, "build it under a new tag: docker build -t acme/ledger:1.1 ."
    ok, why = image_boots(state, cands[0]["repoTag"])
    if not ok:
        return False, f"{cands[0]['repoTag']} does not start as a non-root user: {why}. Give the user ownership of the data directory (chown) in the Dockerfile"
    return True, ""


def _nr_running(state):
    if not _nr_image(state)[0]:
        return False, "build a working non-root image first"
    c = ctr(state, "ledger")
    if not is_up(c) or c["image"] == "acme/ledger:1.0":
        return False, "recreate the container: docker rm -f ledger; docker run -d --name ledger -p 8086:8086 acme/ledger:1.1"
    uid, _, err = rtm.resolve_user(state, c)
    if err or uid == 0:
        return False, "the container still runs as root"
    return True, ""


def _nr_serving(state):
    if not _nr_running(state)[0]:
        return False, "run the non-root image first"
    res, status, _ = rtm.probe(state, None, "localhost", 8086, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8086 does not answer")


LABS.register(
    "dock-run-as-root-nonroot",
    title="Security Review: The ledger Container Runs as root",
    ticket=("The security scan flags `acme/ledger:1.0`: the process runs as uid 0. Change the image so the service runs as an unprivileged user "
            "(uid 10001 is the house standard) and still works: it writes its database under /data. Rebuild, replace the container and "
            "prove the service still answers on 8086."),
    setup=_setup_nonroot,
    tasks=[
        ("diagnose", "Confirm who the process runs as", "docker exec ledger id prints uid=0(root); docker inspect -f '{{.Config.User}}' ledger is empty.", _nr_diag),
        ("dockerfile", "The Dockerfile switches to a non-root USER", "Create the user (RUN adduser --uid 10001 --disabled-password app) and add USER app before CMD.", _nr_dockerfile),
        ("image", "A new image builds and its process starts as that user",
         "A first try with only USER app crashes: /data is owned by root. In the Dockerfile run chown -R app:app /data after creating it, then docker build -t acme/ledger:1.1 .", _nr_image),
        ("running", "`ledger` runs as the non-root user", "docker rm -f ledger; docker run -d --name ledger -p 8086:8086 acme/ledger:1.1; docker exec ledger id", _nr_running),
        ("serving", "http://localhost:8086 answers", "curl http://localhost:8086", _nr_serving),
    ],
    constraints=[],
    limitations=["File ownership is modelled for the image, volumes and bind mounts; the kernel's uid mapping, user namespaces and supplementary groups are not.",
                 "adduser/useradd/addgroup create entries in the image's user table; passwords, shells and home contents are not modelled."],
)


# ── 2. privileged container that needs one capability ───────────────────────

NETMON_DF = """FROM python:3.12-slim
WORKDIR /srv
COPY netmon.py ./
EXPOSE 9115
CMD ["python", "netmon.py"]
"""


def _setup_caps(state: dict) -> None:
    add_file(state, "Dockerfile", NETMON_DF)
    add_file(state, "netmon.py", "# traffic accounting agent (modelled application)\n")
    app_model(state, "netmon.py", name="netmon", listen=[9115], health_path="/", mem_mb=30, needs_caps=["NET_ADMIN"],
              caps_msg="RTNETLINK answers: Operation not permitted\nnetmon: cannot install the traffic-accounting qdisc (tc needs CAP_NET_ADMIN)")
    build_image(state, "acme/netmon:1.0")
    sh(state, "docker run -d --name netmon --privileged --cap-add SYS_ADMIN --restart unless-stopped -p 9115:9115 acme/netmon:1.0")
    finish_setup(state)


def _cap_diag(state):
    return (True, "") if saw(state, "inspect", "exec", target="netmon") else (False, "see what the container holds: docker inspect netmon (HostConfig.Privileged, CapAdd) or docker exec netmon grep Cap /proc/1/status")


def _cap_dropped(state):
    c = ctr(state, "netmon")
    if c is None:
        return False, "the `netmon` container is gone: recreate it with the same name, port and restart policy"
    cfg = c["cfg"]
    if cfg.get("privileged"):
        return False, "`netmon` is still --privileged: that grants every capability and all devices"
    caps = rtm.effective_caps_of(c)
    if "ALL" not in (cfg.get("cap_drop") or []):
        return False, f"drop everything and add back only what is needed: --cap-drop ALL --cap-add <one capability>. It still holds {len(caps)} capabilities"
    extra = sorted(caps - {"NET_ADMIN"})
    if extra:
        return False, "capabilities beyond what the traffic-accounting agent needs: " + ", ".join(extra)
    if "NET_ADMIN" not in caps:
        return False, "with every capability dropped the agent cannot install its qdisc (docker logs netmon). Add back the one it names"
    return True, ""


def _cap_nnp(state):
    if not _cap_dropped(state)[0]:
        return False, "fix the capabilities first"
    c = ctr(state, "netmon")
    if not any(x.startswith("no-new-privileges") and not x.endswith(("=false", ":false")) for x in c["cfg"].get("security_opt") or []):
        return False, "policy also requires --security-opt no-new-privileges"
    return True, ""


def _cap_running(state):
    if not _cap_nnp(state)[0]:
        return False, "finish the hardening first"
    c = ctr(state, "netmon")
    if not is_up(c):
        return False, f"`netmon` is {c['state']}: docker logs netmon names the capability it is missing"
    return True, ""


def _cap_kept(state):
    if not _cap_running(state)[0]:
        return False, "get it running first"
    c = ctr(state, "netmon")
    if not any(int(p["container"]) == 9115 and int(p["host"]) == 9115 for p in c["cfg"].get("ports", [])) or c["cfg"].get("restart") != "unless-stopped":
        return False, "keep the original publish (9115:9115) and restart policy (unless-stopped)"
    res, status, _ = rtm.probe(state, None, "localhost", 9115, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:9115 does not answer")


LABS.register(
    "dock-capabilities-privileged",
    title="netmon Runs --privileged With SYS_ADMIN: Reduce It to What It Needs",
    ticket=("The traffic-accounting agent `netmon` was started with `--privileged --cap-add SYS_ADMIN` because 'tc did not work otherwise'. "
            "Recreate it with least privilege: drop all capabilities, add back only the one the agent really needs, forbid privilege "
            "escalation with no-new-privileges, and keep its published port (9115) and restart policy."),
    setup=_setup_caps,
    tasks=[
        ("diagnose", "See what the container holds", "docker inspect -f '{{.HostConfig.Privileged}} {{.HostConfig.CapAdd}}' netmon; docker exec netmon grep Cap /proc/1/status.", _cap_diag),
        ("dropped", "Not privileged, ALL dropped, only the needed capability added back",
         "docker rm -f netmon, then docker run ... --cap-drop ALL --cap-add NET_ADMIN ... acme/netmon:1.0. Traffic control (tc) needs NET_ADMIN, not SYS_ADMIN.", _cap_dropped),
        ("nnp", "no-new-privileges is set", "Add --security-opt no-new-privileges to the run command.", _cap_nnp),
        ("running", "`netmon` stays up", "With ALL dropped and nothing added the agent exits with 'Operation not permitted' (docker logs netmon). It runs with NET_ADMIN.", _cap_running),
        ("kept", "Port 9115 and the restart policy are unchanged and it answers",
         "Keep -p 9115:9115 and --restart unless-stopped from the original command (docker inspect shows them).", _cap_kept),
    ],
    constraints=[],
    limitations=["Capabilities are modelled as a set (Docker's default 14, --cap-add/--cap-drop, --privileged = all) that the application model consults; the kernel, seccomp profiles and AppArmor are not modelled.",
                 "/proc/1/status reports CapEff computed from that set."],
)


# ── 3. read-only root file system ───────────────────────────────────────────

GW_DF = """FROM python:3.12-slim
WORKDIR /srv
COPY gateway.py ./
EXPOSE 8087
CMD ["python", "gateway.py"]
"""


def _setup_readonly(state: dict) -> None:
    add_file(state, "Dockerfile", GW_DF)
    add_file(state, "gateway.py", "# edge gateway (modelled application)\n")
    app_model(state, "gateway.py", name="gateway", listen=[8087], health_path="/", mem_mb=35, tmp_writes=["/tmp", "/var/run/gateway"])
    build_image(state, "acme/gateway:2.0")
    sh(state, "docker run -d --name gateway --restart unless-stopped -p 8087:8087 acme/gateway:2.0")
    finish_setup(state)


def _ro_diag(state):
    return (True, "") if saw(state, "ro-fail") else (False, "try it the way the policy will: docker run --read-only ... and read docker logs to see what the app writes")


def _ro_mounts(c):
    return {m["target"] for m in c["cfg"].get("mounts", []) if m["type"] in ("tmpfs", "volume") and not m.get("ro")}


def _ro_tmp(state):
    c = ctr(state, "gateway")
    if c is None or not c["cfg"].get("read_only"):
        return False, "the `gateway` container must run with a read-only root file system (--read-only)"
    if "/tmp" not in _ro_mounts(c):
        return False, "/tmp is not writable: mount a tmpfs there (--tmpfs /tmp)"
    return True, ""


def _ro_run(state):
    if not _ro_tmp(state)[0]:
        return False, "make /tmp writable first"
    c = ctr(state, "gateway")
    if "/var/run/gateway" not in _ro_mounts(c):
        return False, "the gateway also writes /var/run/gateway (pid and socket): give it a tmpfs there too (--tmpfs /var/run/gateway)"
    return True, ""


def _ro_running(state):
    if not _ro_run(state)[0]:
        return False, "mount both writable paths first"
    c = ctr(state, "gateway")
    if not is_up(c):
        return False, f"`gateway` is {c['state']}: docker logs gateway"
    if c["cfg"].get("restart") != "unless-stopped" or not any(int(p["container"]) == 8087 for p in c["cfg"].get("ports", [])):
        return False, "keep the original --restart unless-stopped and -p 8087:8087"
    return True, ""


def _ro_serving(state):
    if not _ro_running(state)[0]:
        return False, "run it read-only first"
    res, status, _ = rtm.probe(state, None, "localhost", 8087, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8087 does not answer")


LABS.register(
    "dock-readonly-rootfs",
    title="Policy: gateway Must Run With a Read-Only Root File System",
    ticket=("The platform policy says every internet-facing container runs with `--read-only`. `acme/gateway:2.0` crashes under it because the "
            "service writes scratch files. Find every path it writes, give each a tmpfs (not a writable image layer), and run `gateway` "
            "read-only with its port 8087 and restart policy unchanged."),
    setup=_setup_readonly,
    tasks=[
        ("diagnose", "Reproduce the crash under --read-only", "docker run --rm --read-only acme/gateway:2.0 ... exits with 'Read-only file system'; docker logs shows which path.", _ro_diag),
        ("tmp", "`gateway` is read-only and /tmp is a tmpfs", "docker rm -f gateway; docker run -d --name gateway --read-only --tmpfs /tmp ... (the next error names the next path).", _ro_tmp),
        ("run", "/var/run/gateway is writable through a tmpfs too", "Add --tmpfs /var/run/gateway: a second path the service writes at start-up.", _ro_run),
        ("running", "`gateway` runs read-only with its original port and restart policy", "docker run -d --name gateway --read-only --tmpfs /tmp --tmpfs /var/run/gateway --restart unless-stopped -p 8087:8087 acme/gateway:2.0", _ro_running),
        ("serving", "http://localhost:8087 answers", "curl http://localhost:8087", _ro_serving),
    ],
    constraints=[],
    limitations=["The application is a scripted model that writes two declared paths at start-up; a real service may need other writable paths found by strace or its documentation.",
                 "Read-only is enforced for the container's own writes, `docker cp`, and file commands run with docker exec; tmpfs size limits are recorded but not enforced."],
)


# ── 4. a secret in the environment and in the image ─────────────────────────

SECRET = "lab-fixture-stripe-key-0000"
BILL_DF = f"""FROM python:3.12-slim
WORKDIR /srv
ENV STRIPE_KEY={SECRET}
COPY billing.py ./
EXPOSE 8088
CMD ["python", "billing.py"]
"""


def _setup_secret(state: dict) -> None:
    add_file(state, "Dockerfile", BILL_DF)
    add_file(state, "billing.py", "# billing service (modelled application)\n")
    app_model(state, "billing.py", name="billing", listen=[8088], health_path="/", mem_mb=38, any_env=["STRIPE_KEY", "STRIPE_KEY_FILE"], file_env=["STRIPE_KEY_FILE"])
    _hostdir(state, "/srv/secrets", {"stripe_key": {"dir": False, "mode": "0400", "uid": 0, "gid": 0, "content": SECRET, "size": len(SECRET)}})
    rtm.rt(state)["hostdirs"]["/srv/secrets/stripe_key"] = {"/": {"dir": False, "mode": "0400", "uid": 0, "gid": 0, "content": SECRET + "\n", "size": len(SECRET) + 1}}
    build_image(state, "acme/billing:3.1")
    sh(state, "docker run -d --name billing -p 8088:8088 acme/billing:3.1")
    finish_setup(state)


def _leaks(state: dict, c: dict) -> list[str]:
    return [e.split("=", 1)[0] for e in rtm.env_list(state, c) if SECRET in e]


def _se_diag(state):
    return (True, "") if saw(state, "inspect", "history", target="billing") or saw(state, "history") or saw(state, "inspect-image") else (False, "look at what an attacker with docker access sees: docker inspect billing, docker history acme/billing:3.1")


def _se_dockerfile(state):
    for w, r, _ in _df(state):
        if SECRET in r or (w == "ENV" and r.split("=")[0].strip().startswith("STRIPE_KEY") and not r.split("=")[0].strip().endswith("_FILE")):
            return False, "the Dockerfile still bakes the key into the image (ENV STRIPE_KEY=...): it ends up in every layer and in docker history"
    return True, ""


def _se_image(state):
    if not _se_dockerfile(state)[0]:
        return False, "remove the key from the Dockerfile first"
    for i in _images(state, "acme/billing"):
        if i["tag"] == "3.1":
            continue
        blob = " ".join(l["instr"] for l in i["layers"]) + " ".join(i["cfg"].get("env", []))
        if SECRET not in blob:
            return True, ""
    return False, "build a clean image under a new tag: docker build -t acme/billing:3.2 ."


def _se_container(state):
    if not _se_image(state)[0]:
        return False, "build the clean image first"
    c = ctr(state, "billing")
    if not is_up(c) or c["image"] == "acme/billing:3.1":
        return False, "recreate `billing` from the clean image with the secret as a file: docker run -d --name billing ... -v /srv/secrets/stripe_key:/run/secrets/stripe_key:ro -e STRIPE_KEY_FILE=/run/secrets/stripe_key"
    leaks = _leaks(state, c)
    if leaks:
        return False, f"the key is still visible in `docker inspect billing` (env: {', '.join(leaks)}): pass the path of a mounted file, not the value"
    return True, ""


def _se_mounted(state):
    if not _se_container(state)[0]:
        return False, "recreate the container without the key in its environment first"
    c = ctr(state, "billing")
    m = next((m for m in c["cfg"].get("mounts", []) if m["target"] == "/run/secrets/stripe_key"), None)
    if m is None or m["type"] != "bind" or m["source"] != "/srv/secrets/stripe_key":
        return False, "mount the host secret file at /run/secrets/stripe_key: -v /srv/secrets/stripe_key:/run/secrets/stripe_key:ro"
    if not m.get("ro"):
        return False, "mount the secret read-only (:ro)"
    if "STRIPE_KEY_FILE=/run/secrets/stripe_key" not in c["cfg"].get("env", []):
        return False, "tell the service where to read it: -e STRIPE_KEY_FILE=/run/secrets/stripe_key"
    return True, ""


def _se_serving(state):
    if not _se_mounted(state)[0]:
        return False, "finish the secret mount first"
    res, status, _ = rtm.probe(state, None, "localhost", 8088, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8088 does not answer")


LABS.register(
    "dock-secrets-env-leak",
    title="The Stripe Key Is Visible in docker inspect and in the Image History",
    ticket=("An audit shows the payment key is readable by anyone who can run `docker inspect billing` and also in `docker history acme/billing:3.1`, "
            "because the Dockerfile has `ENV STRIPE_KEY=...`. Rebuild the image without the key, then run `billing` so that the key reaches the "
            "service only as a read-only file (the host copy is /srv/secrets/stripe_key; the service honours STRIPE_KEY_FILE). The service must keep working on 8088."),
    setup=_setup_secret,
    tasks=[
        ("diagnose", "See the leak the way an attacker would", "docker inspect billing prints Config.Env; docker history acme/billing:3.1 shows the ENV layer.", _se_diag),
        ("dockerfile", "The Dockerfile no longer contains the key", "Delete the ENV STRIPE_KEY line from the Dockerfile in the Files tab.", _se_dockerfile),
        ("image", "A new image carries no trace of the key", "docker build -t acme/billing:3.2 . then docker history acme/billing:3.2.", _se_image),
        ("container", "`billing` runs from it and the key is not in its environment",
         "Environment variables, however they are set (-e, --env-file), are shown by docker inspect. Use a file: -v /srv/secrets/stripe_key:/run/secrets/stripe_key:ro and -e STRIPE_KEY_FILE=/run/secrets/stripe_key.", _se_container),
        ("mounted", "The secret is a read-only bind mount and STRIPE_KEY_FILE points at it", "docker inspect -f '{{json .Mounts}}' billing should list /run/secrets/stripe_key with RW false.", _se_mounted),
        ("serving", "http://localhost:8088 answers", "curl http://localhost:8088", _se_serving),
    ],
    constraints=[],
    limitations=["The key is a fixture, not a real credential. The service is a scripted model: it accepts the key from STRIPE_KEY or from the file named by STRIPE_KEY_FILE.",
                 "Docker secrets (swarm) and Compose `secrets:` are separate mechanisms; this lab uses a bind-mounted file, which works on any single host."],
)


# ── 5. private registry: credentials and the right tag ──────────────────────

TOKEN = "lab-push-token-7f3a"
LG_DF = "FROM python:3.12-slim\nWORKDIR /srv\nCOPY ledger.py ./\nEXPOSE 8089\nCMD [\"python\", \"ledger.py\"]\n"


def _setup_private(state: dict) -> None:
    add_file(state, "Dockerfile", LG_DF)
    add_file(state, "ledger.py", "# ledger service (modelled application)\n")
    add_file(state, "registry.token", TOKEN)
    app_model(state, "ledger.py", name="ledger", listen=[8089], health_path="/", mem_mb=50)
    reg = cli.registry(state)
    reg["auth_required"] = True
    reg["logged_in"] = False
    for tag in ("2.3", "2.4", "2.5-rc1"):
        sh(state, f"docker build -t registry.local:5000/acme/ledger:{tag} .")
    sh(state, f"docker login -u deploy -p {TOKEN} registry.local:5000")
    for tag in ("2.3", "2.4", "2.5-rc1"):
        sh(state, f"docker push registry.local:5000/acme/ledger:{tag}")
    sh(state, "docker logout registry.local:5000")
    state["images"] = [i for i in state["images"] if i["repository"] != "registry.local:5000/acme/ledger"]
    finish_setup(state)
    add_file(state, "RELEASE.txt", "Deploy the newest STABLE release of acme/ledger (no -rc tags) from registry.local:5000 as container `ledger` on port 8089.")


def _pr_diag(state):
    return (True, "") if saw(state, "pull-fail") else (False, "reproduce it: docker pull registry.local:5000/acme/ledger:latest and read the error")


def _pr_login(state):
    if not cli.registry(state)["logged_in"]:
        return False, "authenticate: the deploy token is in registry.token. cat registry.token | docker login -u deploy --password-stdin registry.local:5000"
    return True, ""


def _pr_tags(state):
    if not _pr_login(state)[0]:
        return False, "log in first"
    if not saw(state, "registry-tags"):
        return False, "there is no `latest` tag. Ask the registry what exists: curl -s -u deploy:$(cat registry.token) http://registry.local:5000/v2/acme/ledger/tags/list"
    return True, ""


def _pr_pulled(state):
    if not _pr_tags(state)[0]:
        return False, "list the tags first"
    names = {i["repoTag"] for i in _images(state, "registry.local:5000/acme/ledger")}
    if "registry.local:5000/acme/ledger:2.4" not in names:
        return False, "pull the newest stable tag: docker pull registry.local:5000/acme/ledger:2.4 (2.5-rc1 is a release candidate)"
    if any(n.endswith("2.5-rc1") for n in names):
        return False, "a release candidate was pulled: 2.5-rc1 must not be deployed"
    return True, ""


def _pr_running(state):
    if not _pr_pulled(state)[0]:
        return False, "pull the right tag first"
    c = ctr(state, "ledger")
    if not is_up(c) or c["image"] != "registry.local:5000/acme/ledger:2.4":
        return False, "run it: docker run -d --name ledger -p 8089:8089 registry.local:5000/acme/ledger:2.4"
    res, status, _ = rtm.probe(state, None, "localhost", 8089, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8089 does not answer: publish port 8089")


def _pr_history_clean(state):
    for line in rtm.rt(state).get("history", []):
        if TOKEN in line and "cat registry.token" not in line:
            return False, "the registry token appears in your shell history (a typed -p/-u value). Credentials belong in --password-stdin or $(cat file), never on the command line"
    return True, ""


LABS.register(
    "dock-private-registry-pull-denied",
    title="Deploying From the Private Registry: Denied, Then 'manifest unknown'",
    ticket=("RELEASE.txt says to deploy the newest stable `acme/ledger` from registry.local:5000. `docker pull registry.local:5000/acme/ledger:latest` "
            "fails with 'no basic auth credentials'; after logging in it fails again with 'manifest unknown'. Authenticate with the deploy token "
            "from registry.token (without typing it on the command line), find which tags exist, pull the newest stable one (not a release "
            "candidate) and run it as `ledger` on 8089."),
    setup=_setup_private,
    tasks=[
        ("diagnose", "Reproduce the pull failure", "docker pull registry.local:5000/acme/ledger:latest prints the registry's answer.", _pr_diag),
        ("login", "Log in with the deploy token", "cat registry.token | docker login -u deploy --password-stdin registry.local:5000", _pr_login),
        ("tags", "List the tags the registry holds", "curl -s -u deploy:$(cat registry.token) http://registry.local:5000/v2/acme/ledger/tags/list shows 2.3, 2.4 and 2.5-rc1.", _pr_tags),
        ("pulled", "The newest stable release (2.4) is pulled, no release candidate", "docker pull registry.local:5000/acme/ledger:2.4", _pr_pulled),
        ("running", "`ledger` runs from it and answers on 8089", "docker run -d --name ledger -p 8089:8089 registry.local:5000/acme/ledger:2.4; curl localhost:8089", _pr_running),
    ],
    constraints=[_pr_history_clean],
    limitations=["The registry is modelled with basic auth, a catalog and tag lists; token auth flows, content trust and layer transfer are not modelled.",
                 "The check for typed credentials reads this terminal's command history, as a security review of a shell history file would."],
)
