"""Graded Google Cloud labs, family 2: managed services (Cloud SQL, Secret Manager, Cloud Run, Cloud Functions, Pub/Sub, GKE,
Cloud Armor, Cloud Logging).

Same contract as `gcp_labs`. Each service keeps a tiny hidden `app` profile (listening port, memory need, required env vars,
processing time) so a wrong setting has the consequence the real service would show; the grader reads configuration and the
evidence of verification probes, never a marker flag. See `gcp_model2` for what each probe computes.
"""

from __future__ import annotations

from . import gcp_model as gm
from . import gcp_model2 as m2
from .gcp_labs import APP_SA, LABS, _add_sa, _hex, _remember, bucket, inst

OFFICE_IP = gm.CORP_CLIENT_IP
APP = f"serviceAccount:{APP_SA}"


def _last(s: dict, kind: str, **match) -> dict | None:
    rows = gm.evidence_of(s, kind, **match)
    return rows[-1] if rows else None


def _world_authorized(s: dict, sql: str = "sql-prod"):
    db = m2.by_name(s["cloud_sql_instances"], sql) or {}
    if any(a.get("value") in ("0.0.0.0/0", "::/0") for a in db.get("authorized_networks") or []):
        return False, "0.0.0.0/0 is an authorized network: the database is open to the whole internet"
    return True, ""


def _sql_state(s: dict, name: str = "sql-prod") -> dict:
    return m2.by_name(s["cloud_sql_instances"], name) or {}


def _run_svc(name: str, *, port: int = 8080, listens: int = 8080, mem: int = 512, needs: int = 200, public: bool = False,
             images: tuple[str, ...] = ("gcr.io/fixitlab/shop:1.4.2",), bad: tuple[str, ...] = (), traffic: list | None = None) -> dict:
    revs = [{"name": f"{name}-{i + 1:05d}-{_hex(3)}", "traffic_pct": 0, "active": True, "image": img, "container_port": port, "memory_mb": mem}
            for i, img in enumerate(images)]
    svc = {"id": f"run-{_hex()}", "name": name, "region": "us-central1", "project": "fixitlab-prod-247319",
           "url": f"https://{name}-xyz-fixitlab-prod-247319.a.run.app", "image": images[-1], "cpu": "1", "memory": f"{mem}Mi",
           "min_instances": 0, "max_instances": 10, "concurrency": 80, "revisions": revs, "container_port": port, "memory_mb": mem, "env": {},
           "ingress": "all", "service_account": gm.COMPUTE_SA, "iam": [{"member": "allUsers", "role": "roles/run.invoker"}] if public else [],
           "app": {"listens": listens, "needs_mb": needs, "bad_images": list(bad)}, "traffic": traffic or [{"latest": True, "percent": 100}]}
    for t in svc["traffic"]:
        rev = revs[-1] if t.get("latest") else m2.by_name(revs, t.get("revision"))
        if rev:
            rev["traffic_pct"] += t["percent"]
    return svc


# ── Cloud SQL ────────────────────────────────────────────────────────────────────────────────────────────────────
def _setup_sql_net(s):
    _sql_state(s)["authorized_networks"] = []
    _remember(s)


def _q_repro(s):
    return bool(_last(s, "sql_connect", ok=False)), "run a connection test to sql-prod from the office address (203.0.113.25) and see it refused"


def _q_auth(s):
    db = _sql_state(s)
    ok, why = m2.sql_connect(s, "sql-prod", source_ip=OFFICE_IP)
    if not ok:
        return False, "the office (203.0.113.25) still cannot connect: " + why
    ok, why = m2.sql_connect(s, "sql-prod", source_vm="web01")
    if not ok:
        return False, "web01 (the application host) still cannot connect: " + why
    return bool(db), ""


def _q_final(s):
    ok, why = _q_auth(s)
    if not ok:
        return ok, why
    if not any(e.get("ok") and gm._in_range(str(e.get("source")), gm.CORP_RANGE) for e in gm.evidence_of(s, "sql_connect")):
        return False, "run a connection test from the office address after the change"
    if not any(e.get("ok") and e.get("source") == "web01" for e in gm.evidence_of(s, "sql_connect")):
        return False, "run a connection test from web01 after the change"
    return True, ""


def _q_constraints(s):
    ok, why = _world_authorized(s)
    if not ok:
        return ok, why
    return _sql_state(s).get("state") == "RUNNABLE", "sql-prod must stay RUNNABLE"


LABS.register(
    "gcp-sql-authorized-network-denied",
    title="Nobody can connect to the production Cloud SQL instance",
    ticket="The DBA team (office 203.0.113.0/24) and the app host web01 cannot connect to sql-prod over its public IP: connections are refused. "
           "Authorize exactly those two sources and verify both.",
    setup=_setup_sql_net,
    tasks=[
        ("reproduce", "Run a connection test to sql-prod from 203.0.113.25 and see it refused", "Cloud SQL > sql-prod > Connections > Test connection (or gcloud sql connect sql-prod).", _q_repro),
        ("authorize", "Authorize 203.0.113.0/24 and web01's external IP as the only networks", "Connections > Authorized networks: add 203.0.113.0/24 and 34.72.1.10/32 (gcloud sql instances patch sql-prod --authorized-networks=...). Never 0.0.0.0/0.", _q_auth),
        ("verify", "Both sources connect successfully", "Run the connection test again from the office address and from web01.", _q_final),
    ],
    constraints=[_q_constraints],
    limitations=["Connections are evaluated against authorized networks, the public/private IP flags and instance state; SSL modes, the Auth Proxy, IAM database authentication and real credentials are not simulated."],
)


def _setup_sql_backup(s):
    db = _sql_state(s)
    db["authorized_networks"] = [{"name": "net-1", "value": gm.CORP_RANGE}]
    db["backups"] = {"enabled": False, "start": "03:00", "pitr": False, "retained": 1}
    db["availability"], db["backup_runs"] = "ZONAL", []
    _remember(s)


def _b_on(s):
    return bool(_sql_state(s)["backups"]["enabled"]), "automated backups are disabled on sql-prod"


def _b_pitr(s):
    b = _sql_state(s)["backups"]
    if not b["pitr"]:
        return False, "point-in-time recovery is off"
    return b["retained"] >= 14, f"backups are kept for {b['retained']} day(s): compliance requires at least 14"


def _b_ha(s):
    return _sql_state(s)["availability"] == "REGIONAL", "sql-prod is ZONAL: production needs high availability (REGIONAL)"


def _b_final(s):
    for ok, why in (_b_on(s), _b_pitr(s), _b_ha(s)):
        if not ok:
            return False, why
    runs = [r for r in _sql_state(s).get("backup_runs", []) if r.get("type") == "ON_DEMAND" and r.get("status") == "SUCCESSFUL"]
    return bool(runs), "take an on-demand backup now that the configuration is in place and wait for SUCCESSFUL"


def _b_constraints(s):
    ok, why = _world_authorized(s)
    return (ok, why) if not ok else (_sql_state(s).get("state") == "RUNNABLE", "sql-prod must stay RUNNABLE")


LABS.register(
    "gcp-sql-backups-pitr-missing",
    title="Production Cloud SQL has no backups, no PITR and no HA",
    ticket="An audit found sql-prod with automated backups off, one retained backup and a single zone. Compliance needs daily backups kept 14 days, "
           "point-in-time recovery and high availability, plus a fresh on-demand backup as the new baseline.",
    setup=_setup_sql_backup,
    tasks=[
        ("backups", "Enable automated backups", "Cloud SQL > sql-prod > Backups > Edit > Automated backups on (gcloud sql instances patch sql-prod --backup-start-time=03:00).", _b_on),
        ("pitr", "Enable point-in-time recovery and keep at least 14 backups", "Backups settings: Point-in-time recovery on, retained backups 14 (--enable-point-in-time-recovery --retained-backups-count=14).", _b_pitr),
        ("ha", "Switch the instance to high availability (REGIONAL)", "Edit instance > Availability > Multiple zones (gcloud sql instances patch sql-prod --availability-type=REGIONAL).", _b_ha),
        ("baseline", "Take an on-demand backup and see it SUCCESSFUL", "Backups > Create backup (gcloud sql backups create --instance=sql-prod).", _b_final),
    ],
    constraints=[_b_constraints],
    limitations=["Backup runs complete instantly and carry no data; failover, replicas, maintenance windows and cost are not modelled."],
)


def _setup_sql_full(s):
    db = _sql_state(s)
    db["authorized_networks"] = [{"name": "net-1", "value": gm.CORP_RANGE}]
    db.update(storage_gb=100, storage_used_gb=100, auto_resize=False)
    _remember(s)


def _f_grow(s):
    gb = _sql_state(s)["storage_gb"]
    if gb < 150:
        return False, f"storage is {gb} GB and the data uses 100 GB: grow it to at least 150 GB"
    return gb <= 500, "the budget caps this instance at 500 GB"


def _f_auto(s):
    return bool(_sql_state(s)["auto_resize"]), "storage auto-increase is off: the next growth spurt will fill the disk again"


def _f_final(s):
    for ok, why in (_f_grow(s), _f_auto(s)):
        if not ok:
            return False, why
    e = _last(s, "sql_connect", ok=True)
    return bool(e) and bool(e.get("writable")), "run a connection test from the office after the fix: it must report that writes work"


LABS.register(
    "gcp-sql-storage-full-autoresize",
    title="Cloud SQL storage is 100% full and writes fail",
    ticket="Orders cannot be saved: sql-prod has used all 100 GB and storage auto-increase is off. Make room, stop it from happening again, "
           "and confirm writes work. Do not delete data.",
    setup=_setup_sql_full,
    tasks=[
        ("grow", "Increase storage to between 150 and 500 GB", "Edit instance > Storage capacity (gcloud sql instances patch sql-prod --storage-size=200GB). Storage can only grow.", _f_grow),
        ("auto", "Enable storage auto-increase", "Edit instance > Enable automatic storage increases (--storage-auto-increase).", _f_auto),
        ("verify", "A connection test from the office reports writes work", "Cloud SQL > Connections > Test connection from 203.0.113.25.", _f_final),
    ],
    constraints=[lambda s: (_sql_state(s).get("storage_used_gb") == 100, "data was removed: the fix is capacity, not deletion")],
    limitations=["Storage is a single used/size pair; IOPS, throughput limits and the minimum increase step are not modelled."],
)


# ── Secret Manager ───────────────────────────────────────────────────────────────────────────────────────────────
def _sec(name: str, versions: list[tuple[str, str]], iam=None) -> dict:
    return {"id": f"sec-{_hex()}", "name": name, "project": "fixitlab-prod-247319", "iam": list(iam or []),
            "versions": [{"version": v, "state": st, "created": "2026-10-20T10:00:00Z"} for v, st in versions]}


def _setup_secret_acc(s):
    _add_sa(s, APP_SA, "Order app runtime")
    s["secrets"] = [_sec("db-password", [("1", "DISABLED"), ("2", "ENABLED")]), _sec("payments-api-key", [("1", "ENABLED")])]
    _remember(s)


def _c_repro(s):
    return bool(_last(s, "secret_access", secret="db-password", member=APP, ok=False)), "access db-password as app-runner and read the error"


def _c_grant(s):
    sec = m2.by_name(s["secrets"], "db-password")
    if not any(b["member"] == APP and gm.role_grants(b["role"], "secretmanager.versions.access") for b in sec.get("iam", [])):
        return False, "app-runner has no secretmanager.versions.access on db-password (grant roles/secretmanager.secretAccessor on the secret)"
    return True, ""


def _c_final(s):
    ok, why = _c_grant(s)
    if not ok:
        return ok, why
    e = _last(s, "secret_access", secret="db-password", member=APP)
    return bool(e) and bool(e.get("ok")), "access db-password as app-runner again: it must return the payload"


def _c_constraints(s):
    bad = [r for r in gm.roles_of(s, APP) if r in ("roles/owner", "roles/editor", "roles/secretmanager.admin", "roles/secretmanager.secretAccessor")]
    if bad:
        return False, f"app-runner got {bad[0]} on the whole project: grant it on the one secret"
    if m2.secret_access(s, "payments-api-key", APP)[0]:
        return False, "app-runner can read payments-api-key too: it only needs db-password"
    return True, ""


LABS.register(
    "gcp-secret-accessor-missing",
    title="The app cannot read its database password from Secret Manager",
    ticket="app-runner gets PERMISSION_DENIED reading db-password (the latest version is v2, enabled). Grant it access to that one secret only; "
           "it must not be able to read payments-api-key.",
    setup=_setup_secret_acc,
    tasks=[
        ("reproduce", "Access the latest version of db-password as app-runner and read the error", "Secret Manager > db-password > Access version as (gcloud secrets versions access latest --secret=db-password --impersonate-service-account=app-runner@...).", _c_repro),
        ("grant", "Grant app-runner roles/secretmanager.secretAccessor on db-password", "Secret Manager > db-password > Permissions > Grant access (gcloud secrets add-iam-policy-binding db-password --member=... --role=roles/secretmanager.secretAccessor).", _c_grant),
        ("verify", "app-runner can now read db-password, and still cannot read payments-api-key", "Access the secret as app-runner again.", _c_final),
    ],
    constraints=[_c_constraints],
    limitations=["Secret payloads are not stored or shown; access checks IAM bindings (secret and project level) and the version state only."],
)


def _setup_secret_rot(s):
    _add_sa(s, APP_SA, "Order app runtime")
    s["secrets"] = [_sec("partner-api-key", [("1", "ENABLED")], iam=[{"member": APP, "role": "roles/secretmanager.secretAccessor"}])]
    _remember(s)


def _t_added(s):
    sec = m2.by_name(s["secrets"], "partner-api-key")
    return any(int(v["version"]) > 1 and v["state"] == "ENABLED" for v in sec["versions"]), "no new enabled version exists: add the rotated key as a new version"


def _t_off(s):
    v1 = next(v for v in m2.by_name(s["secrets"], "partner-api-key")["versions"] if v["version"] == "1")
    if v1["state"] == "ENABLED":
        return False, "the leaked version 1 is still ENABLED: disable it"
    return v1["state"] == "DISABLED", "version 1 must be DISABLED (kept for rollback), not destroyed yet"


def _t_final(s):
    for ok, why in (_t_added(s), _t_off(s)):
        if not ok:
            return False, why
    e = _last(s, "secret_access", secret="partner-api-key", member=APP, requested="latest")
    return bool(e) and bool(e.get("ok")) and int(e.get("version") or 0) >= 2, "access latest as app-runner: it must now resolve to the new version and succeed"


def _t_constraints(s):
    sec = m2.by_name(s["secrets"], "partner-api-key")
    if not sec or any(v["state"] == "DESTROYED" for v in sec["versions"]):
        return False, "no version may be destroyed during rotation: keep version 1 disabled for rollback"
    return any(b["member"] == APP for b in sec["iam"]), "app-runner's accessor binding was removed"


LABS.register(
    "gcp-secret-rotate-leaked-version",
    title="Rotate a leaked partner API key without an outage",
    ticket="partner-api-key version 1 was pasted into a public ticket. Rotate it: publish a new version, retire the leaked one the safe way "
           "(disabled, not destroyed), and prove the app still gets a working key through the latest alias.",
    setup=_setup_secret_rot,
    tasks=[
        ("add", "Add a new version of partner-api-key", "Secret Manager > partner-api-key > New version (gcloud secrets versions add partner-api-key --data-file=...).", _t_added),
        ("disable", "Disable the leaked version 1 (do not destroy it)", "Versions > Disable (gcloud secrets versions disable 1 --secret=partner-api-key). Disable only after the new version exists, or latest breaks.", _t_off),
        ("verify", "Access latest as app-runner: it resolves to the new version and succeeds", "Access version as app-runner, version latest.", _t_final),
    ],
    constraints=[_t_constraints],
    limitations=["A new version holds no payload; the lab teaches ordering and version states. Replication, rotation schedules and Pub/Sub notifications are not modelled."],
)


# ── Cloud Run ────────────────────────────────────────────────────────────────────────────────────────────────────
def _setup_run_pub(s):
    s["cloud_run_services"] = [_run_svc("storefront"), _run_svc("ledger-api", images=("gcr.io/fixitlab/ledger:2.0.1",))]
    _remember(s)


def _u_repro(s):
    return bool(_last(s, "run_request", service="storefront", caller="anonymous", status=403)), "send an anonymous test request to storefront and read the response"


def _u_public(s):
    return m2.run_request(s, "storefront", "anonymous")["status"] == 200, "anonymous users still cannot invoke storefront (needs allUsers with roles/run.invoker)"


def _u_final(s):
    ok, why = _u_public(s)
    if not ok:
        return ok, why
    if m2.run_request(s, "ledger-api", "anonymous")["status"] == 200:
        return False, "ledger-api became public too: only storefront may be unauthenticated"
    e = _last(s, "run_request", service="storefront", caller="anonymous")
    return bool(e) and e["status"] == 200, "send an anonymous test request to storefront again: it must return 200"


LABS.register(
    "gcp-run-public-invoker-missing",
    title="The public storefront returns 403 Forbidden",
    ticket="The new Cloud Run service storefront is deployed and healthy but every visitor gets 403. The internal ledger-api next to it must stay private. "
           "Fix access for storefront only.",
    setup=_setup_run_pub,
    tasks=[
        ("reproduce", "Send an anonymous test request to storefront and see 403", "Cloud Run > storefront > Test request, caller: anonymous (curl without a token).", _u_repro),
        ("invoker", "Allow unauthenticated invocations on storefront only", "Security > Allow unauthenticated invocations, or gcloud run services add-iam-policy-binding storefront --member=allUsers --role=roles/run.invoker.", _u_public),
        ("verify", "storefront answers 200 to anonymous users and ledger-api is still private", "Test both services anonymously.", _u_final),
    ],
    constraints=[lambda s: (m2.run_request(s, "ledger-api", "anonymous")["status"] != 200 and (m2.by_name(s["cloud_run_services"], "storefront") or {}).get("ingress") == "all",
                            "ledger-api must stay private and storefront's ingress must stay 'all'")],
    limitations=["Requests are evaluated against ingress, IAM invoker bindings and the serving revision's health; there is no real HTTP, cold start, VPC connector or custom domain."],
)


def _setup_run_rb(s):
    s["cloud_run_services"] = [_run_svc("storefront", public=True, images=("gcr.io/fixitlab/shop:1.4.2", "gcr.io/fixitlab/shop:1.5.0"),
                                        bad=("gcr.io/fixitlab/shop:1.5.0",))]
    _remember(s)


def _rb_repro(s):
    return bool(_last(s, "run_request", service="storefront")) and any(e["status"] >= 500 for e in gm.evidence_of(s, "run_request", service="storefront")), \
        "send a test request to storefront and see the 5xx"


def _rb_fixed(s):
    r = m2.run_request(s, "storefront", "anonymous")
    return r["status"] == 200, "storefront still fails: " + r["why"]


def _rb_final(s):
    ok, why = _rb_fixed(s)
    if not ok:
        return ok, why
    e = _last(s, "run_request", service="storefront", caller="anonymous")
    return bool(e) and e["status"] == 200, "send a test request again after the fix: it must return 200"


def _rb_constraints(s):
    svc = m2.by_name(s["cloud_run_services"], "storefront") or {}
    if not any(r.get("image", "").endswith(":1.5.0") for r in svc.get("revisions", [])):
        return False, "the bad revision was deleted: keep it for the post-mortem and route traffic away instead"
    return any(b["member"] == "allUsers" for b in svc.get("iam", [])), "the public invoker binding was removed"


LABS.register(
    "gcp-run-bad-revision-rollback",
    title="Bad release: roll Cloud Run traffic back",
    ticket="Release shop:1.5.0 went to 100% of storefront traffic and every request now fails with 500. Stop the bleeding by moving traffic to a healthy "
           "revision, keep the bad revision for the post-mortem, and verify.",
    setup=_setup_run_rb,
    tasks=[
        ("reproduce", "Send a test request to storefront and see the failures", "Cloud Run > storefront > Test request.", _rb_repro),
        ("rollback", "Serve traffic only from a healthy revision (1.4.2)", "Revisions > Manage traffic: 100% to the 1.4.2 revision (gcloud run services update-traffic storefront --to-revisions=REVISION=100).", _rb_fixed),
        ("verify", "A fresh test request returns 200", "Send another test request.", _rb_final),
    ],
    constraints=[_rb_constraints],
    limitations=["Revision health is derived from the image tag, port and memory; logs, error-rate alerts, gradual rollouts and traffic tags are not simulated."],
)


def _setup_run_port(s):
    s["cloud_run_services"] = [_run_svc("reports-ui", port=8080, listens=3000, mem=512, needs=700, public=True, images=("gcr.io/fixitlab/reports-ui:3.2.0",))]
    _remember(s)


def _pt_port(s):
    bad = [r for r, _ in m2.run_split(m2.by_name(s["cloud_run_services"], "reports-ui")) if r["container_port"] != 3000]
    return not bad, "the serving revision sends traffic to port 8080 but the application listens on 3000 (set the container port to 3000)"


def _pt_mem(s):
    svc = m2.by_name(s["cloud_run_services"], "reports-ui")
    low = [r for r, _ in m2.run_split(svc) if r["memory_mb"] < 768]
    if low:
        return False, f"the serving revision has {low[0]['memory_mb']} MiB and the app needs about 700 MiB: raise the memory limit (at least 768 MiB)"
    return all(r["memory_mb"] <= 2048 for r, _ in m2.run_split(svc)), "the budget caps this service at 2 GiB"


def _pt_final(s):
    r = m2.run_request(s, "reports-ui", "anonymous")
    if r["status"] != 200:
        return False, "reports-ui still fails: " + r["why"]
    e = _last(s, "run_request", service="reports-ui", caller="anonymous")
    return bool(e) and e["status"] == 200, "send a test request after the fixes: it must return 200"


LABS.register(
    "gcp-run-container-port-mismatch",
    title="reports-ui never becomes healthy: port and memory",
    ticket="A new reports-ui deployment returns 503. Cloud Run says the container failed to listen on the expected port. Fix the configuration, "
           "not the image, and watch for the second problem that appears once it starts.",
    setup=_setup_run_port,
    tasks=[
        ("port", "Set the container port to 3000, where the application listens", "Edit & deploy new revision > Container port (gcloud run services update reports-ui --port=3000).", _pt_port),
        ("memory", "Give the container 768 MiB to 2 GiB of memory", "After the port fix the container is OOM-killed: raise Memory (gcloud run services update reports-ui --memory=1Gi).", _pt_mem),
        ("verify", "A test request returns 200", "Send a test request to reports-ui.", _pt_final),
    ],
    constraints=[lambda s: (m2.by_name(s["cloud_run_services"], "reports-ui").get("ingress") == "all" and
                            any(b["member"] == "allUsers" for b in m2.by_name(s["cloud_run_services"], "reports-ui")["iam"]),
                            "ingress and the public invoker binding must stay as they were")],
    limitations=["The workload is a profile (port, memory need), not a container: crashes, probes, CPU throttling and concurrency are not simulated."],
)


# ── Cloud Functions ──────────────────────────────────────────────────────────────────────────────────────────────
SQL_PRIVATE = "10.128.0.50"


def _setup_fn(s):
    s["cloud_functions"] = [{"id": f"fn-{_hex()}", "name": "sync-orders", "region": "us-central1", "runtime": "python312", "entry_point": "handle",
                             "gen": "2nd gen", "trigger": "HTTP", "url": "https://us-central1-fixitlab-prod-247319.cloudfunctions.net/sync-orders",
                             "status": "ACTIVE", "invocations_24h": 0, "env": {}, "memory_mb": 512, "timeout_s": 60, "vpc_connector": "",
                             "ingress": "ALLOW_ALL", "iam": [], "app": {"needs_env": ["DB_HOST", "DB_USER"], "needs_mb": 256, "runs_s": 5,
                                                                        "reaches_private": SQL_PRIVATE}}]
    s["vpc_connectors"] = []
    _remember(s)


def _fn(s):
    return m2.by_name(s["cloud_functions"], "sync-orders") or {}


def _fn_repro(s):
    return bool(_last(s, "function_invoke", function="sync-orders")) and any(e["status"] >= 500 for e in gm.evidence_of(s, "function_invoke")), \
        "invoke sync-orders and read the error"


def _fn_env(s):
    env = _fn(s).get("env") or {}
    if env.get("DB_HOST") != SQL_PRIVATE:
        return False, f"DB_HOST must be the Cloud SQL private IP {SQL_PRIVATE} (it is {env.get('DB_HOST')!r})"
    return bool(env.get("DB_USER")), "DB_USER is not set"


def _fn_conn(s):
    c = _fn(s).get("vpc_connector")
    return bool(c) and bool(m2.by_name(s.get("vpc_connectors"), c)), "sync-orders has no Serverless VPC Access connector, so it cannot reach 10.128.0.50"


def _fn_final(s):
    for ok, why in (_fn_env(s), _fn_conn(s)):
        if not ok:
            return False, why
    e = _last(s, "function_invoke", function="sync-orders")
    return bool(e) and e["status"] == 200, "invoke sync-orders again: it must return 200"


def _fn_constraints(s):
    ok, why = _world_authorized(s)
    if not ok:
        return ok, why
    if any(b["member"] in gm.PUBLIC_MEMBERS for b in _fn(s).get("iam", [])):
        return False, "sync-orders was made public: it is an internal job"
    return True, ""


LABS.register(
    "gcp-function-private-sql-connector",
    title="sync-orders cannot reach the private Cloud SQL instance",
    ticket="The sync-orders function fails on every run. It must read from sql-prod over its private IP. Find each failure in order, fix them with "
           "least exposure (no public database access, no public function) and verify with a clean invocation.",
    setup=_setup_fn,
    tasks=[
        ("reproduce", "Invoke sync-orders and read the first error", "Cloud Functions > sync-orders > Test function (gcloud functions call sync-orders).", _fn_repro),
        ("env", f"Set DB_HOST={SQL_PRIVATE} and DB_USER on the function", "Edit > Runtime environment variables (gcloud functions deploy sync-orders --set-env-vars DB_HOST=...,DB_USER=app).", _fn_env),
        ("connector", "Create a Serverless VPC Access connector on vpc-prod and attach it to the function", "VPC network > Serverless VPC access > Create (gcloud compute networks vpc-access connectors create conn-1 --network=vpc-prod --range=10.8.0.0/28), then Edit function > Connection.", _fn_conn),
        ("verify", "Invoke sync-orders again and get 200", "Test the function.", _fn_final),
    ],
    constraints=[_fn_constraints],
    limitations=["The function is a profile (required env vars, memory, run time, private target): there is no code, no cold start, and the connector only has to exist on the right network."],
)


# ── Pub/Sub ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _setup_ps(s):
    s["pubsub_topics"] = [{"id": f"topic-{_hex()}", "name": "orders", "project": "fixitlab-prod-247319", "message_retention": "7d", "iam": [],
                           "subscriptions": [{"name": "orders-worker", "type": "Pull", "endpoint": "", "ack_deadline_s": 10, "undelivered": 41,
                                              "dead_letter": {"topic": "", "max_attempts": 5}, "iam": [],
                                              "app": {"processing_s": 45, "poison": True}}]}]
    _remember(s)


def _ps(s):
    t = m2.by_name(s["pubsub_topics"], "orders") or {}
    return t, m2.by_name(t.get("subscriptions"), "orders-worker") or {}


def _ps_ack(s):
    ack = _ps(s)[1].get("ack_deadline_s", 0)
    return 60 <= ack <= 600, f"ack deadline is {ack}s but the consumer needs about 45s per message: set it between 60 and 600 seconds"


def _ps_dlq(s):
    dl = _ps(s)[1].get("dead_letter") or {}
    if not dl.get("topic") or not m2.by_name(s["pubsub_topics"], dl["topic"]):
        return False, "no existing dead-letter topic is configured on orders-worker"
    return 5 <= dl.get("max_attempts", 0) <= 10, "set the maximum delivery attempts between 5 and 10"


def _ps_iam(s):
    t, sub = _ps(s)
    dl = (sub.get("dead_letter") or {}).get("topic")
    d = m2.by_name(s["pubsub_topics"], dl or "")
    if not d or not any(b["member"] == m2.PUBSUB_AGENT and b["role"] == "roles/pubsub.publisher" for b in d.get("iam", [])):
        return False, "the Pub/Sub service agent cannot publish to the dead-letter topic (grant it roles/pubsub.publisher there)"
    if not any(b["member"] == m2.PUBSUB_AGENT and b["role"] == "roles/pubsub.subscriber" for b in sub.get("iam", [])):
        return False, "the Pub/Sub service agent cannot acknowledge on orders-worker (grant it roles/pubsub.subscriber on the subscription)"
    return True, ""


def _ps_final(s):
    for ok, why in (_ps_ack(s), _ps_dlq(s), _ps_iam(s)):
        if not ok:
            return False, why
    t, sub = _ps(s)
    h = m2.pubsub_health(s, t, sub)
    if not h["healthy"]:
        return False, h["issues"][0]
    e = _last(s, "pubsub_probe", subscription="orders-worker")
    return bool(e) and bool(e.get("healthy")), "run the subscription health check again after the changes: it must report healthy"


LABS.register(
    "gcp-pubsub-poison-dead-letter",
    title="orders-worker redelivers duplicates and chokes on a poison message",
    ticket="Consumers process every order twice and one malformed message blocks the backlog. Fix the acknowledgement deadline, add a dead-letter "
           "topic with the permissions Pub/Sub needs to use it, and verify.",
    setup=_setup_ps,
    tasks=[
        ("ack", "Raise the ack deadline to 60-600 seconds", "Subscription > Edit > Acknowledgement deadline (gcloud pubsub subscriptions update orders-worker --ack-deadline=60).", _ps_ack),
        ("dlq", "Create a dead-letter topic and attach it with 5-10 delivery attempts", "Create topic orders-dlq, then Subscription > Edit > Dead lettering (--dead-letter-topic=orders-dlq --max-delivery-attempts=5).", _ps_dlq),
        ("iam", "Grant the Pub/Sub service agent publisher on the dead-letter topic and subscriber on the subscription", "Dead lettering also needs IAM: roles/pubsub.publisher on orders-dlq and roles/pubsub.subscriber on orders-worker for the service agent shown in the Console.", _ps_iam),
        ("verify", "The subscription health check reports healthy", "Subscription > Check health.", _ps_final),
    ],
    constraints=[lambda s: (bool(_ps(s)[1]) and (_ps(s)[1].get("app") or {}).get("processing_s") == 45, "orders-worker was deleted or replaced: fix it in place")],
    limitations=["Delivery is evaluated from configuration (ack deadline vs processing time, dead-letter wiring); no real message flow, ordering, retention or exactly-once delivery."],
)


# ── GKE ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cluster(name: str = "gke-prod", *, pools: list[dict], workloads: list[dict], master: dict | None = None, version: str = "1.29.4-gke.1043002") -> dict:
    return {"id": f"gke-{_hex()}", "name": name, "location": "us-central1", "mode": "Standard", "version": version, "status": "RUNNING",
            "endpoint": "35.188.10.20", "node_pools": pools, "workloads": workloads,
            "master_authorized_networks": master or {"enabled": False, "cidrs": []}}


def _pool(name="default-pool", mt="e2-standard-2", n=2, version="1.29.4-gke.1043002", auto=False, mn=1, mx=3) -> dict:
    return {"name": name, "machine_type": mt, "node_count": n, "autoscaling": {"enabled": auto, "min": mn, "max": mx}, "status": "RUNNING", "version": version}


def _gke(s):
    return m2.by_name(s["gke_clusters"], "gke-prod") or {}


def _setup_gke_pending(s):
    s["gke_clusters"] = [_cluster(pools=[_pool()], workloads=[{"name": "checkout", "replicas": 8, "cpu_m": 500}, {"name": "search", "replicas": 4, "cpu_m": 1000}])]
    _remember(s)


def _g_repro(s):
    return any(e.get("ok") and (e.get("pending") or 0) > 0 and e["command"].startswith("get pods") for e in gm.evidence_of(s, "kubectl")), \
        "run kubectl get pods and see which pods are Pending"


def _g_cap(s):
    sched = m2.gke_schedule(_gke(s))
    return sched["pending"] == 0, f"{sched['pending']} of {sched['pods']} pods are still Pending: the node pool cannot hold their CPU requests"


def _g_budget(s):
    for p in _gke(s)["node_pools"]:
        top = p["autoscaling"]["max"] if p["autoscaling"]["enabled"] else p["node_count"]
        if max(top, p["node_count"]) * m2.pool_vcpus(p) > 16:
            return False, "the node pool can grow beyond the 16 vCPU budget for this cluster"
    return True, ""


def _g_final(s):
    for ok, why in (_g_cap(s), _g_budget(s)):
        if not ok:
            return False, why
    e = _last(s, "kubectl", cluster="gke-prod", ok=True)
    return bool(e) and e["command"].startswith("get pods") and e.get("pending") == 0, "run kubectl get pods again: no pod may be Pending"


LABS.register(
    "gcp-gke-pods-pending-capacity",
    title="Pods are Pending: the GKE node pool is too small",
    ticket="After the checkout and search scale-up, several pods stay Pending with 'Insufficient cpu'. Add capacity the right way, within the 16 vCPU "
           "budget for this cluster, and verify with kubectl.",
    setup=_setup_gke_pending,
    tasks=[
        ("reproduce", "Run kubectl get pods and see the Pending pods", "kubectl get pods (the lab terminal) or Kubernetes Engine > Workloads.", _g_repro),
        ("capacity", "Give the cluster enough nodes for all pods (autoscaling or a larger node count)", "Node pool > Edit: enable autoscaling min 2 max 6, or resize (gcloud container node-pools update default-pool --cluster=gke-prod --enable-autoscaling --min-nodes=2 --max-nodes=6).", _g_cap),
        ("verify", "kubectl get pods shows nothing Pending and the pool stays within 16 vCPU", "Run kubectl get pods again.", _g_final),
    ],
    constraints=[lambda s: (_gke(s)["node_pools"][0]["machine_type"] == "e2-standard-2" and len(_gke(s)["node_pools"]) == 1, "keep the pool's machine type: the fix is more nodes")],
    limitations=["Scheduling packs CPU requests only (first fit); memory, taints, affinity, PodDisruptionBudgets and the real autoscaler's delays are not modelled."],
)


def _setup_gke_auth(s):
    s["gke_clusters"] = [_cluster(pools=[_pool()], workloads=[{"name": "api", "replicas": 2, "cpu_m": 250}],
                                  master={"enabled": True, "cidrs": ["198.51.100.0/24"]})]
    _remember(s)


def _ma_repro(s):
    return any(not e.get("ok") for e in gm.evidence_of(s, "kubectl", cluster="gke-prod")), "run kubectl against gke-prod from the office and read the timeout"


def _ma_nets(s):
    m = _gke(s)["master_authorized_networks"]
    if not m["enabled"]:
        return False, "master authorized networks were switched off: keep the restriction"
    if not m2._cidr_has(OFFICE_IP, m["cidrs"]):
        return False, "the office range 203.0.113.0/24 is not in the master authorized networks"
    if "198.51.100.0/24" not in m["cidrs"]:
        return False, "198.51.100.0/24 (the CI runners) was removed: CI deploys would break"
    if any(c in ("0.0.0.0/0",) for c in m["cidrs"]):
        return False, "0.0.0.0/0 opens the control plane to everyone"
    return True, ""


def _ma_final(s):
    ok, why = _ma_nets(s)
    if not ok:
        return ok, why
    e = _last(s, "kubectl", cluster="gke-prod")
    return bool(e) and bool(e.get("ok")), "run kubectl again from the office after the change: it must connect"


LABS.register(
    "gcp-gke-master-authorized-networks",
    title="kubectl times out from the office after the network move",
    ticket="Since the office moved to 203.0.113.0/24, kubectl against gke-prod hangs. The control plane only accepts authorized networks. "
           "Add the office without removing the CI runners' range and without opening it to the world.",
    setup=_setup_gke_auth,
    tasks=[
        ("reproduce", "Run kubectl from the office and see the connection time out", "kubectl cluster-info (gcloud container clusters get-credentials gke-prod).", _ma_repro),
        ("authorize", "Add 203.0.113.0/24 to the master authorized networks, keeping 198.51.100.0/24", "Cluster > Networking > Control plane authorized networks (gcloud container clusters update gke-prod --enable-master-authorized-networks --master-authorized-networks=...).", _ma_nets),
        ("verify", "kubectl connects from the office", "Run kubectl cluster-info again.", _ma_final),
    ],
    constraints=[lambda s: (_gke(s)["master_authorized_networks"]["enabled"], "authorized networks must stay enabled")],
    limitations=["Only the public endpoint's authorized-network check is modelled; private clusters, Connect gateway, IAM auth and RBAC are not."],
)


def _setup_gke_skew(s):
    old = "1.27.8-gke.1067004"
    s["gke_clusters"] = [_cluster(pools=[_pool(n=3, version=old), _pool("batch-pool", n=2, version=old, auto=True, mn=0, mx=4)],
                                  workloads=[{"name": "api", "replicas": 2, "cpu_m": 250}])]
    _remember(s)


def _minor(v: str) -> tuple[int, ...]:
    import re
    return tuple(int(x) for x in re.findall(r"\d+", v)[:2])


def _sk_pool(name: str):
    def pred(s):
        c = _gke(s)
        p = m2.by_name(c["node_pools"], name) or {}
        return bool(p) and _minor(p["version"]) == _minor(c["version"]), f"{name} runs {p.get('version')} but the control plane is {c['version']}: upgrade the nodes to the control plane's minor version"
    return pred


def _sk_final(s):
    for n in ("default-pool", "batch-pool"):
        ok, why = _sk_pool(n)(s)
        if not ok:
            return False, why
    e = _last(s, "kubectl", cluster="gke-prod", ok=True)
    if not e or not e["command"].startswith("get nodes") or "v1.27" in e["output"]:
        return False, "run kubectl get nodes after upgrading: every node must show the new version"
    return True, ""


def _sk_constraints(s):
    c = _gke(s)
    dp, bp = m2.by_name(c["node_pools"], "default-pool"), m2.by_name(c["node_pools"], "batch-pool")
    if not dp or not bp or dp["node_count"] != 3 or bp["node_count"] != 2 or not bp["autoscaling"]["enabled"]:
        return False, "node pools must keep their size and autoscaling: upgrade in place, do not recreate them"
    return True, ""


LABS.register(
    "gcp-gke-node-version-skew",
    title="GKE nodes are two minor versions behind the control plane",
    ticket="gke-prod's control plane was upgraded to 1.29 but both node pools still run 1.27, the oldest skew GKE tolerates. "
           "Upgrade each pool in place to the control plane's minor version and confirm every node.",
    setup=_setup_gke_skew,
    tasks=[
        ("default", "Upgrade default-pool to the control plane's version", "Cluster > default-pool > Upgrade (gcloud container clusters upgrade gke-prod --node-pool=default-pool --cluster-version=1.29.4-gke.1043002).", _sk_pool("default-pool")),
        ("batch", "Upgrade batch-pool to the control plane's version", "Same for batch-pool.", _sk_pool("batch-pool")),
        ("verify", "kubectl get nodes shows only the new version", "Run kubectl get nodes.", _sk_final),
    ],
    constraints=[_sk_constraints],
    limitations=["Upgrades finish instantly with no surge or drain; maintenance windows, release channels and PDB-aware draining are not simulated."],
)


# ── Cloud Armor ──────────────────────────────────────────────────────────────────────────────────────────────────
def _setup_armor(s):
    s["armor_policies"] = [{"id": f"armor-{_hex()}", "name": "edge-waf", "attached_to": ["web-https-lb"], "rules": [
        {"priority": 100, "action": "deny(403)", "match": "expr: evaluatePreconfiguredExpr('sqli-v33-stable')", "description": "SQL injection"},
        {"priority": 200, "action": "deny(403)", "match": "srcIpRanges=203.0.112.0/22", "description": "INC-4471: abusive hosting range"},
        {"priority": 2147483647, "action": "allow", "match": "srcIpRanges=*", "description": "default rule"}]}]
    _remember(s)


def _pol(s):
    return m2.by_name(s["armor_policies"], "edge-waf") or {}


def _ar_repro(s):
    return any(not e["allowed"] and gm._in_range(e["ip"], gm.CORP_RANGE) for e in gm.evidence_of(s, "armor_probe", policy="edge-waf")), \
        "send a test request from the office address 203.0.113.25 through edge-waf and see it blocked"


def _ar_allow(s):
    p = _pol(s)
    if not m2.armor_decide(p, OFFICE_IP)[0]:
        return False, "the office (203.0.113.25) is still denied: a deny rule at a lower number covers the office range"
    if m2.armor_decide(p, OFFICE_IP, attack=True)[0]:
        return False, "an SQL injection attempt from the office is now allowed: the allow rule must sit below the SQLi rule (priority above 100)"
    if m2.armor_decide(p, "203.0.112.77")[0]:
        return False, "the abusive range 203.0.112.0/22 is no longer blocked outside the office subnet: the incident deny must keep working"
    return True, ""


def _ar_final(s):
    ok, why = _ar_allow(s)
    if not ok:
        return ok, why
    e = _last(s, "armor_probe", policy="edge-waf", ip=OFFICE_IP, attack=False)
    return bool(e) and bool(e["allowed"]), "send a test request from 203.0.113.25 again after the change: it must be allowed"


def _ar_constraints(s):
    p = _pol(s)
    rules = {r["priority"]: r for r in p.get("rules", [])}
    if 100 not in rules or 200 not in rules or rules[200]["match"] != "srcIpRanges=203.0.112.0/22" or rules[200]["action"] != "deny(403)":
        return False, "the SQLi rule (100) and the incident deny (200) are owned by security: add a rule, do not change or delete them"
    if rules.get(2147483647, {}).get("action") != "allow":
        return False, "the default rule must stay allow"
    return "web-https-lb" in p.get("attached_to", []), "the policy was detached from the load balancer"


LABS.register(
    "gcp-armor-blocks-office",
    title="Cloud Armor blocks the office along with an abusive range",
    ticket="Incident INC-4471 blocks the hosting range 203.0.112.0/22, which accidentally contains the office 203.0.113.0/24. Staff get 403 from the "
           "load balancer. Exempt the office without weakening the SQLi protection or unblocking the attackers.",
    setup=_setup_armor,
    tasks=[
        ("reproduce", "Send a test request from 203.0.113.25 through edge-waf and see it denied", "Cloud Armor > edge-waf > Test request from IP (gcloud compute security-policies rules describe...).", _ar_repro),
        ("allow", "Add an allow rule for 203.0.113.0/24 that wins over the incident deny but not over the SQLi rule", "Rules are evaluated by priority, lowest number first: use a priority between 100 and 200 (for example 150).", _ar_allow),
        ("verify", "The office is allowed again; SQLi and the abusive range are still denied", "Test the office address again.", _ar_final),
    ],
    constraints=[_ar_constraints],
    limitations=["Only source IP ranges and one preconfigured SQLi expression are evaluated; rate limiting, geo, header matching and adaptive protection are not modelled."],
)


# ── Cloud Logging ────────────────────────────────────────────────────────────────────────────────────────────────
ARCHIVE = "fixitlab-audit-archive"
WRITER = "serviceAccount:o2471903-0001@gcp-sa-logging.iam.gserviceaccount.com"


def _setup_sink(s):
    s["buckets"].append({"name": ARCHIVE, "location": "US", "storage_class": "COLDLINE", "objects": [], "uniform_access": True,
                         "public_access_prevention": "enforced", "iam": []})
    s["log_sinks"] = [{"name": "audit-export", "destination": f"storage.googleapis.com/{ARCHIVE}", "filter": "severity>=NOTICE", "disabled": False,
                       "writer_identity": WRITER}]
    s["log_exclusions"] = []
    _remember(s)


def _sink(s):
    return m2.by_name(s["log_sinks"], "audit-export") or {}


def _sk_repro(s):
    return any(not x["ok"] for e in gm.evidence_of(s, "log_write", severity="ERROR") for x in e["sinks"] if x["sink"] == "audit-export"), \
        "send a test ERROR log entry and see that audit-export does not deliver it"


def _sk_grant(s):
    b = bucket(s, ARCHIVE)
    if not any(x["member"] == WRITER and gm.role_grants(x["role"], "storage.objects.create") for x in b.get("iam", [])):
        return False, "the sink's writer identity cannot create objects in the archive bucket (grant roles/storage.objectCreator on the bucket)"
    return True, ""


def _sk_final(s):
    ok, why = _sk_grant(s)
    if not ok:
        return ok, why
    if not m2.sink_delivery(s, _sink(s), "ERROR")[0]:
        return False, m2.sink_delivery(s, _sink(s), "ERROR")[1]
    e = _last(s, "log_write", severity="ERROR")
    return bool(e) and any(x["ok"] for x in e["sinks"] if x["sink"] == "audit-export"), "send a test ERROR entry again: audit-export must report delivered"


def _sk_constraints(s):
    if any(x["member"] == WRITER for x in s["iam_bindings"]):
        return False, "the writer identity got a project-level role: grant it on the archive bucket only"
    if gm.bucket_exposure(bucket(s, ARCHIVE)):
        return False, "the archive bucket was made public"
    sk = _sink(s)
    return bool(sk) and not sk["disabled"] and sk["filter"] == "severity>=NOTICE", "the sink must keep its filter and stay enabled"


LABS.register(
    "gcp-logging-sink-writer-identity",
    title="The audit log export to Cloud Storage delivers nothing",
    ticket="The audit-export sink should archive NOTICE-and-above logs to gs://fixitlab-audit-archive, but the bucket stays empty. "
           "Find out why and fix it with least privilege.",
    setup=_setup_sink,
    tasks=[
        ("reproduce", "Write a test ERROR log entry and see audit-export fail to deliver it", "Logs Router > Test log entry (gcloud logging write test-log 'probe' --severity=ERROR).", _sk_repro),
        ("grant", "Grant the sink's writer identity roles/storage.objectCreator on the archive bucket only", "Sinks > audit-export shows the writer identity; Cloud Storage > bucket > Permissions > Grant access (gcloud storage buckets add-iam-policy-binding).", _sk_grant),
        ("verify", "A new test entry is delivered by audit-export", "Write another test entry.", _sk_final),
    ],
    constraints=[_sk_constraints],
    limitations=["Export is evaluated per test entry (filter, destination, writer permission); batching delays, BigQuery/Pub/Sub destinations and aggregated sinks are not modelled."],
)


def _setup_excl(s):
    s["log_sinks"] = []
    s["log_exclusions"] = [{"name": "drop-noisy-services", "filter": "severity>=WARNING", "disabled": False}]
    _remember(s)


def _ex_repro(s):
    return any(not e["stored"] and e["severity"] == "ERROR" for e in gm.evidence_of(s, "log_write")), "send a test ERROR entry and see it dropped by the exclusion"


def _ex_fix(s):
    for sev in ("ERROR", "WARNING"):
        if not m2.default_sink_keeps(s, sev)[0]:
            return False, f"{sev} entries are still dropped: {m2.default_sink_keeps(s, sev)[1]}"
    if m2.default_sink_keeps(s, "INFO")[0]:
        return False, "INFO entries are no longer excluded: the exclusion existed to cut noisy INFO logs (cost), narrow it, do not delete it"
    return True, ""


def _ex_final(s):
    ok, why = _ex_fix(s)
    if not ok:
        return ok, why
    e = _last(s, "log_write", severity="ERROR")
    return bool(e) and bool(e["stored"]), "send a test ERROR entry again: it must be stored"


LABS.register(
    "gcp-logging-exclusion-drops-errors",
    title="Errors vanish from Logs Explorer: an exclusion filter is backwards",
    ticket="On-call sees no ERROR logs during an incident. A cost-saving exclusion named drop-noisy-services was meant to drop INFO noise only. "
           "Correct it so errors and warnings are kept and INFO is still excluded.",
    setup=_setup_excl,
    tasks=[
        ("reproduce", "Send a test ERROR entry and see it dropped", "Logs Router > Test log entry, severity ERROR (gcloud logging write test-log 'probe' --severity=ERROR).", _ex_repro),
        ("fix", "Edit the exclusion so WARNING and above are kept and INFO is still excluded", "Logs Router > _Default > exclusions: filter severity<=INFO (gcloud logging sinks update _Default --update-exclusion=name=drop-noisy-services,filter='severity<=INFO').", _ex_fix),
        ("verify", "A fresh test ERROR entry is stored in _Default", "Write another test entry.", _ex_final),
    ],
    constraints=[lambda s: (any(not e.get("disabled") for e in s["log_exclusions"]), "the exclusion was deleted or disabled: INFO noise must stay excluded")],
    limitations=["The filter language is reduced to severity comparisons; exclusion sampling percentages, resource filters and log buckets are not modelled."],
)
