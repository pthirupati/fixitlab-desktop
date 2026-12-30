"""Cloud Build, Cloud Deploy, Security Command Center, Vertex AI, Dataflow, Composer, Dataproc, Bigtable, Firestore,
Memorystore, App Engine, GKE Autopilot and `bq`.

Command syntax follows the gcloud and bq references (docs.cloud.google.com/sdk/gcloud/reference). These are records of
resources and their state: no build runs, no data is stored and no model answers. Whatever needs a local file
(cloudbuild.yaml, app.yaml, a delivery pipeline YAML) is refused, because this lab does not read it.
"""
from __future__ import annotations

import re

from . import cloud_cmd as cc
from .cloud_cmd import Call, Refused, Table

GCLOUD = cc.Registry("gcloud")
BQ = cc.Registry("bq")
GCLOUD.groups = {("builds",), ("deploy",), ("scc",), ("ai",), ("dataflow",), ("composer",), ("dataproc",), ("bigtable",),
                 ("firestore",), ("redis",), ("app",), ("container", "clusters", "create-auto")}

PARTITION_BYTES = 1_000_000_000


def _stamp(state: dict) -> str:
    """A fixed, ordered clock: every new record is a minute after the last one."""
    n = state["svc"]["seq"] = state["svc"].get("seq", 0) + 1
    return f"2026-12-30T{(9 + n // 60) % 24:02d}:{n % 60:02d}:00Z"


def _uid(state: dict, prefix: str = "") -> str:
    n = state["svc"]["seq"] = state["svc"].get("seq", 0) + 1
    return f"{prefix}{(n * 2654435761) % 16 ** 8:08x}"


def _project(state: dict) -> str:
    return (state.get("project") or {}).get("id") or "fixitlab-prod-247319"


def ensure(state: dict) -> None:
    """Attach the services' starting resources to a session (also one that predates them)."""
    project = (state.get("project") or {}).get("id") or "fixitlab-prod-247319"
    svc = state.setdefault("svc", {})
    seed = {
        "builds": [{"id": "1b4e28ba", "region": "global", "status": "FAILURE", "source": "trigger deploy-web",
                    "images": [], "createTime": "2026-12-30T08:40:00Z",
                    "log": "Step #0: Successfully built 9f1c\nStep #1: denied: Permission \"artifactregistry.repositories."
                           "uploadArtifacts\" denied on resource\nERROR: build step 1 failed: exit status 1"}],
        "triggers": [{"name": "deploy-web", "region": "global", "repo": "github_fixitlab_web", "branchPattern": "^main$",
                      "filename": "cloudbuild.yaml"}],
        "pipelines": [{"name": "web-pipeline", "region": "us-central1", "stages": ["dev", "prod"]}],
        "targets": [{"name": "dev", "region": "us-central1", "requireApproval": False, "run": "projects/%s/locations/us-central1" % project},
                    {"name": "prod", "region": "us-central1", "requireApproval": True, "run": "projects/%s/locations/us-central1" % project}],
        "releases": [{"name": "rel-001", "region": "us-central1", "pipeline": "web-pipeline", "createTime": "2026-12-29T10:00:00Z",
                      "images": {"web": f"us-central1-docker.pkg.dev/{project}/apps/web:1.0"}}],
        "rollouts": [{"name": "rel-001-to-dev-0001", "region": "us-central1", "pipeline": "web-pipeline", "release": "rel-001",
                      "target": "dev", "state": "SUCCEEDED", "approvalState": "DOES_NOT_NEED_APPROVAL"}],
        "findings": [
            {"name": "finding-open-ssh", "category": "OPEN_SSH_PORT", "severity": "HIGH", "state": "ACTIVE", "mute": "UNDEFINED",
             "resourceName": f"//compute.googleapis.com/projects/{project}/global/firewalls/allow-ssh"},
            {"name": "finding-public-bucket", "category": "PUBLIC_BUCKET_ACL", "severity": "CRITICAL", "state": "ACTIVE",
             "mute": "UNDEFINED", "resourceName": "//storage.googleapis.com/fixitlab-prod-assets"},
            {"name": "finding-mfa", "category": "MFA_NOT_ENFORCED", "severity": "MEDIUM", "state": "ACTIVE", "mute": "UNDEFINED",
             "resourceName": "//cloudresourcemanager.googleapis.com/organizations/548129066103"}],
        "models": [{"id": "4821093", "region": "us-central1", "displayName": "churn-classifier",
                    "containerImageUri": "us-docker.pkg.dev/vertex-ai/prediction/sklearn-cpu.1-3:latest",
                    "artifactUri": "gs://fixitlab-prod-assets/models/churn"}],
        "endpoints": [{"id": "7310552", "region": "us-central1", "displayName": "churn-endpoint", "deployedModels": [],
                       "trafficSplit": {}}],
        "custom_jobs": [],
        "dataflow_jobs": [{"id": "2026-12-30_01_00_00-1234567890", "name": "clickstream-enrich", "region": "us-central1",
                           "type": "Streaming", "state": "Running", "template": "gs://dataflow-templates/latest/PubSub_to_BigQuery"}],
        "composer": [], "dataproc": [], "dataproc_jobs": [],
        "bigtable": [{"name": "telemetry", "displayName": "Telemetry", "type": "PRODUCTION",
                      "clusters": [{"name": "telemetry-c1", "zone": "us-central1-b", "nodes": 3, "storage": "SSD"}]}],
        "firestore": [], "firestore_indexes": [], "redis": [],
        "app": {"locationId": "us-central", "servingStatus": "SERVING"},
        "app_versions": [{"service": "default", "id": "v1", "traffic": 1.0, "servingStatus": "SERVING"},
                         {"service": "default", "id": "v2", "traffic": 0.0, "servingStatus": "SERVING"}],
        "profiles": [{"service": "checkout", "type": "CPU", "functions": [
            {"name": "json.Marshal", "self": 38, "total": 41}, {"name": "regexp.Compile", "self": 27, "total": 29},
            {"name": "db.Query", "self": 9, "total": 22}, {"name": "runtime.gcBgMarkWorker", "self": 8, "total": 8}]},
            {"service": "checkout", "type": "HEAP", "functions": [
                {"name": "cart.loadAll", "self": 62, "total": 71}, {"name": "bytes.makeSlice", "self": 21, "total": 21}]}],
    }
    for key, value in seed.items():
        svc.setdefault(key, value)
    for dataset in state.get("bigquery_datasets") or []:
        for t in dataset.get("tables") or []:
            if "columns" in t:
                continue
            if t["name"] == "events":
                t["columns"] = [["event_ts", "TIMESTAMP"], ["user_id", "STRING"], ["event_name", "STRING"], ["payload", "STRING"]]
                t.update({"partition_field": "event_ts", "clustering": [], "require_partition_filter": False})
            elif t["name"] == "daily_agg":
                t["columns"] = [["day", "DATE"], ["events", "INTEGER"]]
            else:
                t["columns"] = []


# ── shared helpers ───────────────────────────────────────────────────────────────────────────────────────────────
def _rows(c: Call, collection: str) -> list[dict]:
    return c.state["svc"][collection]


def _find(c: Call, collection: str, resource: str, key: str = "name", ident: str = "", **where) -> dict:
    row = next((r for r in _rows(c, collection) if r.get(key) == ident and all(r.get(k) == v for k, v in where.items())), None)
    if row is None:
        raise Refused(f"NOT_FOUND: Resource '{resource}/{ident}' was not found")
    return row


def _absent(c: Call, collection: str, resource: str, ident: str, key: str = "name", **where) -> None:
    if any(r.get(key) == ident and all(r.get(k) == v for k, v in where.items()) for r in _rows(c, collection)):
        raise Refused(f"ALREADY_EXISTS: Resource '{resource}/{ident}' already exists")


def _drop(c: Call, collection: str, row: dict) -> None:
    c.state["svc"][collection] = [r for r in _rows(c, collection) if r is not row]


def _name_ok(name: str, what: str, pattern: str = r"[a-z][a-z0-9-]{0,61}[a-z0-9]") -> str:
    if not re.fullmatch(pattern, name):
        raise Refused(f"INVALID_ARGUMENT: '{name}' is not a valid {what} name")
    return name


def _choice(flag: str, value: str, choices: tuple) -> str:
    if value not in choices:
        raise Refused(f"argument --{flag}: Invalid choice: '{value}'.\nValid choices are [{', '.join(choices)}].", 2)
    return value


def _int(flag: str, value, low: int = 0) -> int:
    if not str(value).isdigit() or int(value) < low:
        raise Refused(f"argument --{flag}: Value must be an integer of at least {low}; received: {value}", 2)
    return int(value)


def _pairs(flag: str, value: str) -> dict:
    out = {}
    for part in str(value).split(","):
        key, eq, val = part.partition("=")
        if not eq or not key:
            raise Refused(f"argument --{flag}: Bad syntax for dict arg: [{part}].", 2)
        out[key] = val
    return out


def _gcs(c: Call, uri: str) -> None:
    """A gs:// input must name a bucket of this project, or one of Google's public template buckets."""
    if not uri.startswith("gs://"):
        raise Refused(f"INVALID_ARGUMENT: {uri} is not a gs:// path")
    bucket = uri[5:].split("/")[0]
    if bucket.startswith(("dataflow-templates", "cloud-samples-data")):
        return
    if not any(b.get("name") == bucket for b in c.state.get("buckets") or []):
        raise Refused(f"NOT_FOUND: gs://{bucket} bucket does not exist")


def _cmd(words, flags="", args="", write=False):
    return GCLOUD.command(words, flags, args, write)


# ── Cloud Build ──────────────────────────────────────────────────────────────────────────────────────────────────
def _build_row(c: Call, source: str, images: list, region: str) -> dict:
    ident = _uid(c.state)
    row = {"id": ident, "region": region, "status": "SUCCESS", "source": source, "images": images, "createTime": _stamp(c.state),
           "log": "Step #0: Successfully built\nPUSH\nDONE"}
    _rows(c, "builds").insert(0, row)
    return row


def _build_view(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "log"}


def _build_table(rows: list) -> Table:
    return Table([("ID", "id"), ("CREATE_TIME", "createTime"), ("SOURCE", "source"), ("IMAGES", "images"), ("STATUS", "status")], rows)


@_cmd("builds submit", "tag config region no-source:b async:b", "source?", write=True)
def _builds_submit(c: Call):
    if c.get("config"):
        raise Refused("this lab does not read build config files: use --tag, or run a trigger with `gcloud builds triggers run`")
    tag = c.get("tag")
    if not tag:
        raise Refused("argument --tag or --config: Must be specified.", 2)
    if c.get("no-source"):
        raise Refused("INVALID_ARGUMENT: --tag builds the Dockerfile in the source, so it cannot be used with --no-source", 2)
    if not re.fullmatch(rf"((us\.|eu\.|asia\.)?gcr\.io|[a-z0-9-]+-docker\.pkg\.dev)/{re.escape(_project(c.state))}/[a-z0-9._/:-]+", tag):
        raise Refused(f"INVALID_ARGUMENT: invalid image name '{tag}': tag it in gcr.io/{_project(c.state)}/ or "
                      f"REGION-docker.pkg.dev/{_project(c.state)}/REPOSITORY/")
    row = _build_row(c, c.arg("source") or ".", [tag], c.get("region") or "global")
    return _build_table([row])


@_cmd("builds list", "region limit")
def _builds_list(c: Call):
    rows = [_build_view(r) for r in _rows(c, "builds") if r["region"] == (c.get("region") or "global")]
    return _build_table(rows[:_int("limit", c.get("limit"), 1)] if c.get("limit") else rows)


def _build(c: Call) -> dict:
    return _find(c, "builds", "builds", "id", c.arg("build"), region=c.get("region") or "global")


@_cmd("builds describe", "region", "build")
def _builds_describe(c: Call):
    return _build_view(_build(c))


@_cmd("builds log", "region", "build")
def _builds_log(c: Call):
    return _build(c)["log"]


@_cmd("builds cancel", "region", "build", write=True)
def _builds_cancel(c: Call):
    row = _build(c)
    if row["status"] not in ("QUEUED", "WORKING"):
        raise Refused(f"FAILED_PRECONDITION: build {row['id']} has already finished ({row['status']})")
    row["status"] = "CANCELLED"
    return f"Cancelled [{row['id']}]."


_TRIGGER_COLUMNS = [("NAME", "name"), ("REPO", "repo"), ("BRANCH_PATTERN", "branchPattern"), ("BUILD_CONFIG", "filename")]


@_cmd("builds triggers list", "region")
def _triggers_list(c: Call):
    return Table(_TRIGGER_COLUMNS, [r for r in _rows(c, "triggers") if r["region"] == (c.get("region") or "global")])


@_cmd("builds triggers create github", "name! repo-owner! repo-name! branch-pattern! build-config! region", write=True)
def _triggers_create(c: Call):
    region = c.get("region") or "global"
    _absent(c, "triggers", "triggers", c.get("name"), region=region)
    row = {"name": c.get("name"), "region": region, "repo": f"github_{c.get('repo-owner')}_{c.get('repo-name')}",
           "branchPattern": c.get("branch-pattern"), "filename": c.get("build-config")}
    _rows(c, "triggers").append(row)
    return Table(_TRIGGER_COLUMNS, [row])


def _trigger(c: Call) -> dict:
    return _find(c, "triggers", "triggers", ident=c.arg("trigger"), region=c.get("region") or "global")


@_cmd("builds triggers describe", "region", "trigger")
def _triggers_describe(c: Call):
    return _trigger(c)


@_cmd("builds triggers delete", "region", "trigger", write=True)
def _triggers_delete(c: Call):
    row = _trigger(c)
    _drop(c, "triggers", row)
    return f"Deleted [{row['name']}]."


@_cmd("builds triggers run", "branch region", "trigger", write=True)
def _triggers_run(c: Call):
    row = _trigger(c)
    branch = c.get("branch") or "main"
    if not re.search(row["branchPattern"], branch):
        raise Refused(f"INVALID_ARGUMENT: branch '{branch}' does not match the trigger's pattern {row['branchPattern']}")
    build = _build_row(c, f"trigger {row['name']} ({branch})", [], row["region"])
    return {"metadata": {"build": _build_view(build)}}


# ── Cloud Deploy ─────────────────────────────────────────────────────────────────────────────────────────────────
@_cmd("deploy delivery-pipelines list", "region!")
def _pipelines_list(c: Call):
    return Table([("NAME", "name"), ("STAGES", "stages")], [p for p in _rows(c, "pipelines") if p["region"] == c.get("region")])


def _pipeline(c: Call, name: str) -> dict:
    return _find(c, "pipelines", "deliveryPipelines", ident=name, region=c.get("region"))


@_cmd("deploy delivery-pipelines describe", "region!", "pipeline")
def _pipelines_describe(c: Call):
    p = _pipeline(c, c.arg("pipeline"))
    return {"name": p["name"], "serialPipeline": {"stages": [{"targetId": t} for t in p["stages"]]}}


@_cmd("deploy apply", "file region")
def _deploy_apply(c: Call):
    raise Refused("this lab does not read delivery pipeline or target YAML files; web-pipeline and its targets already exist")


@_cmd("deploy targets list", "region!")
def _targets_list(c: Call):
    return Table([("NAME", "name"), ("REQUIRE_APPROVAL", "requireApproval")],
                 [t for t in _rows(c, "targets") if t["region"] == c.get("region")])


def _target(c: Call, name: str) -> dict:
    return _find(c, "targets", "targets", ident=name, region=c.get("region"))


@_cmd("deploy targets describe", "region!", "target")
def _targets_describe(c: Call):
    return _target(c, c.arg("target"))


def _rollout(c: Call, pipeline: str, release: str, target: str) -> dict:
    number = 1 + sum(r["release"] == release and r["target"] == target for r in _rows(c, "rollouts"))
    needs = _target(c, target)["requireApproval"]
    row = {"name": f"{release}-to-{target}-{number:04d}", "region": c.get("region"), "pipeline": pipeline, "release": release,
           "target": target, "state": "PENDING_APPROVAL" if needs else "SUCCEEDED",
           "approvalState": "NEEDS_APPROVAL" if needs else "DOES_NOT_NEED_APPROVAL"}
    _rows(c, "rollouts").append(row)
    return row


_RELEASE_COLUMNS = [("NAME", "name"), ("CREATE_TIME", "createTime")]
_ROLLOUT_COLUMNS = [("NAME", "name"), ("TARGET_ID", "target"), ("STATE", "state"), ("APPROVAL_STATE", "approvalState")]


def _release(c: Call, pipeline: str, name: str) -> dict:
    return _find(c, "releases", "releases", ident=name, pipeline=pipeline, region=c.get("region"))


@_cmd("deploy releases create", "delivery-pipeline! region! images!", "release", write=True)
def _releases_create(c: Call):
    pipeline = _pipeline(c, c.get("delivery-pipeline"))
    name = _name_ok(c.arg("release"), "release")
    _absent(c, "releases", "releases", name, pipeline=pipeline["name"], region=c.get("region"))
    images = _pairs("images", c.get("images"))
    row = {"name": name, "region": c.get("region"), "pipeline": pipeline["name"], "createTime": _stamp(c.state), "images": images}
    _rows(c, "releases").append(row)
    rollout = _rollout(c, pipeline["name"], name, pipeline["stages"][0])
    return f"Created Cloud Deploy release {name}.\nCreated Cloud Deploy rollout {rollout['name']} in target {rollout['target']}."


@_cmd("deploy releases list", "delivery-pipeline! region!")
def _releases_list(c: Call):
    _pipeline(c, c.get("delivery-pipeline"))
    return Table(_RELEASE_COLUMNS, [r for r in _rows(c, "releases")
                                    if r["pipeline"] == c.get("delivery-pipeline") and r["region"] == c.get("region")])


@_cmd("deploy releases describe", "delivery-pipeline! region!", "release")
def _releases_describe(c: Call):
    return _release(c, c.get("delivery-pipeline"), c.arg("release"))


@_cmd("deploy releases promote", "release! delivery-pipeline! region! to-target", write=True)
def _releases_promote(c: Call):
    pipeline = _pipeline(c, c.get("delivery-pipeline"))
    release = _release(c, pipeline["name"], c.get("release"))
    done = {r["target"] for r in _rows(c, "rollouts") if r["release"] == release["name"] and r["pipeline"] == pipeline["name"]
            and r["state"] == "SUCCEEDED"}
    target = c.get("to-target")
    if not target:
        reached = [i for i, t in enumerate(pipeline["stages"]) if t in done]
        if not reached:
            raise Refused(f"FAILED_PRECONDITION: release {release['name']} has not been deployed successfully to any target yet")
        target = pipeline["stages"][min(reached[-1] + 1, len(pipeline["stages"]) - 1)]
    if target not in pipeline["stages"]:
        raise Refused(f"INVALID_ARGUMENT: target {target} is not a stage of {pipeline['name']}")
    rollout = _rollout(c, pipeline["name"], release["name"], target)
    return f"Created Cloud Deploy rollout {rollout['name']} in target {target}."


def _rollouts_of(c: Call) -> list:
    _release(c, c.get("delivery-pipeline"), c.get("release"))
    return [r for r in _rows(c, "rollouts") if r["release"] == c.get("release") and r["pipeline"] == c.get("delivery-pipeline")]


@_cmd("deploy rollouts list", "delivery-pipeline! release! region!")
def _rollouts_list(c: Call):
    return Table(_ROLLOUT_COLUMNS, _rollouts_of(c))


def _one_rollout(c: Call) -> dict:
    row = next((r for r in _rollouts_of(c) if r["name"] == c.arg("rollout")), None)
    if row is None:
        raise Refused(f"NOT_FOUND: Resource 'rollouts/{c.arg('rollout')}' was not found")
    return row


@_cmd("deploy rollouts describe", "delivery-pipeline! release! region!", "rollout")
def _rollouts_describe(c: Call):
    return _one_rollout(c)


def _decide(c: Call, approve: bool):
    row = _one_rollout(c)
    if row["approvalState"] != "NEEDS_APPROVAL":
        raise Refused(f"FAILED_PRECONDITION: rollout {row['name']} is not pending approval")
    row["approvalState"] = "APPROVED" if approve else "REJECTED"
    row["state"] = "SUCCEEDED" if approve else "APPROVAL_REJECTED"
    return f"{'Approved' if approve else 'Rejected'} rollout {row['name']}."


@_cmd("deploy rollouts approve", "delivery-pipeline! release! region!", "rollout", write=True)
def _rollouts_approve(c: Call):
    return _decide(c, True)


@_cmd("deploy rollouts reject", "delivery-pipeline! release! region!", "rollout", write=True)
def _rollouts_reject(c: Call):
    return _decide(c, False)


@_cmd("deploy targets rollback", "delivery-pipeline! region! release", "target", write=True)
def _targets_rollback(c: Call):
    pipeline = _pipeline(c, c.get("delivery-pipeline"))
    target = _target(c, c.arg("target"))["name"]
    shipped = [r["release"] for r in _rows(c, "rollouts")
               if r["target"] == target and r["pipeline"] == pipeline["name"] and r["state"] == "SUCCEEDED"]
    release = c.get("release") or next((r for r in reversed(shipped[:-1]) if shipped and r != shipped[-1]), "")
    if not release or release not in shipped:
        raise Refused(f"FAILED_PRECONDITION: there is no earlier successful release to roll back to in target {target}")
    rollout = _rollout(c, pipeline["name"], release, target)
    return f"Created rollback rollout {rollout['name']} in target {target}."


# ── Security Command Center ──────────────────────────────────────────────────────────────────────────────────────
_SCC_SCOPE = "project organization folder source location"
_FINDING_COLUMNS = [("FINDING", "name"), ("CATEGORY", "category"), ("SEVERITY", "severity"), ("STATE", "state"), ("MUTE", "mute"),
                    ("RESOURCE_NAME", "resourceName")]


def _filtered(rows: list, expression: str) -> list:
    for clause in re.split(r"\s+AND\s+", expression.strip()):
        match = re.fullmatch(r'(state|severity|category|mute)\s*=\s*"?([A-Z_]+)"?', clause.strip())
        if not match:
            raise Refused('this lab models --filter as field="VALUE" clauses joined by AND, on state, severity, category and mute')
        rows = [r for r in rows if r[match.group(1)] == match.group(2)]
    return rows


@_cmd("scc findings list", _SCC_SCOPE + " filter", "parent?")
def _findings_list(c: Call):
    if not (c.arg("parent") or c.get("project") or c.get("organization") or c.get("folder")):
        raise Refused("argument PARENT: Must be specified (an organization, folder or project).", 2)
    rows = _rows(c, "findings")
    return Table(_FINDING_COLUMNS, _filtered(rows, c.get("filter")) if c.get("filter") else rows)


def _finding(c: Call) -> dict:
    return _find(c, "findings", "findings", ident=c.arg("finding").rsplit("/", 1)[-1])


@_cmd("scc findings set-mute", _SCC_SCOPE + " mute!", "finding", write=True)
def _findings_mute(c: Call):
    value = _choice("mute", c.get("mute").upper(), ("MUTED", "UNMUTED", "UNDEFINED"))
    row = _finding(c)
    row["mute"] = value
    return row


@_cmd("scc findings update", _SCC_SCOPE + " state!", "finding", write=True)
def _findings_update(c: Call):
    value = _choice("state", c.get("state").upper(), ("ACTIVE", "INACTIVE"))
    row = _finding(c)
    row["state"] = value
    return row


# ── Vertex AI ────────────────────────────────────────────────────────────────────────────────────────────────────
def _in_region(c: Call, collection: str) -> list:
    return [r for r in _rows(c, collection) if r["region"] == c.get("region")]


def _ai(c: Call, collection: str, resource: str, ident: str) -> dict:
    return _find(c, collection, resource, "id", ident, region=c.get("region"))


def _number(state: dict) -> str:
    state["svc"]["seq"] = state["svc"].get("seq", 0) + 1
    return str(1000000 + state["svc"]["seq"] * 7919)


@_cmd("ai models list", "region!")
def _models_list(c: Call):
    return Table([("MODEL_ID", "id"), ("DISPLAY_NAME", "displayName")], _in_region(c, "models"))


@_cmd("ai models describe", "region!", "model")
def _models_describe(c: Call):
    return _ai(c, "models", "models", c.arg("model"))


@_cmd("ai models upload", "region! display-name! container-image-uri! artifact-uri", write=True)
def _models_upload(c: Call):
    if c.get("artifact-uri"):
        _gcs(c, c.get("artifact-uri"))
    row = {"id": _number(c.state), "region": c.get("region"), "displayName": c.get("display-name"),
           "containerImageUri": c.get("container-image-uri"), "artifactUri": c.get("artifact-uri")}
    _rows(c, "models").append(row)
    return f"Model [{row['id']}] uploaded."


@_cmd("ai models delete", "region!", "model", write=True)
def _models_delete(c: Call):
    row = _ai(c, "models", "models", c.arg("model"))
    used = [e["id"] for e in _rows(c, "endpoints") if any(d["model"] == row["id"] for d in e["deployedModels"])]
    if used:
        raise Refused(f"FAILED_PRECONDITION: model {row['id']} is deployed on endpoint(s) {', '.join(used)}; undeploy it first")
    _drop(c, "models", row)
    return f"Deleted model [{row['id']}]."


@_cmd("ai endpoints list", "region!")
def _endpoints_list(c: Call):
    return Table([("ENDPOINT_ID", "id"), ("DISPLAY_NAME", "displayName")], _in_region(c, "endpoints"))


@_cmd("ai endpoints describe", "region!", "endpoint")
def _endpoints_describe(c: Call):
    return _ai(c, "endpoints", "endpoints", c.arg("endpoint"))


@_cmd("ai endpoints create", "region! display-name!", write=True)
def _endpoints_create(c: Call):
    row = {"id": _number(c.state), "region": c.get("region"), "displayName": c.get("display-name"), "deployedModels": [],
           "trafficSplit": {}}
    _rows(c, "endpoints").append(row)
    return f"Created Vertex AI endpoint: [{row['id']}]."


@_cmd("ai endpoints delete", "region!", "endpoint", write=True)
def _endpoints_delete(c: Call):
    row = _ai(c, "endpoints", "endpoints", c.arg("endpoint"))
    if row["deployedModels"]:
        raise Refused(f"FAILED_PRECONDITION: endpoint {row['id']} still has deployed models; undeploy them first")
    _drop(c, "endpoints", row)
    return f"Deleted endpoint [{row['id']}]."


@_cmd("ai endpoints deploy-model",
      "region! model! display-name! machine-type min-replica-count max-replica-count traffic-split", "endpoint", write=True)
def _endpoints_deploy(c: Call):
    endpoint = _ai(c, "endpoints", "endpoints", c.arg("endpoint"))
    model = _ai(c, "models", "models", c.get("model"))
    low = _int("min-replica-count", c.get("min-replica-count") or "1", 1)
    high = _int("max-replica-count", c.get("max-replica-count") or str(low), low)
    deployed = _number(c.state)
    old = endpoint["trafficSplit"]
    if c.get("traffic-split"):
        split = {(deployed if k == "0" else k): _int("traffic-split", v) for k, v in _pairs("traffic-split", c.get("traffic-split")).items()}
    else:
        split = {deployed: 100} if not old else {**old, deployed: 0}
    if sum(split.values()) != 100 or any(k != deployed and k not in old for k in split):
        raise Refused("INVALID_ARGUMENT: --traffic-split must name deployed models (0 is the new one) and add up to 100")
    endpoint["deployedModels"].append({"id": deployed, "model": model["id"], "displayName": c.get("display-name"),
                                       "machineType": c.get("machine-type") or "n1-standard-2", "minReplicaCount": low,
                                       "maxReplicaCount": high})
    endpoint["trafficSplit"] = split
    return f"Deployed model {model['id']} to endpoint {endpoint['id']} (deployed model ID {deployed})."


@_cmd("ai endpoints undeploy-model", "region! deployed-model-id!", "endpoint", write=True)
def _endpoints_undeploy(c: Call):
    endpoint = _ai(c, "endpoints", "endpoints", c.arg("endpoint"))
    ident = c.get("deployed-model-id")
    if not any(d["id"] == ident for d in endpoint["deployedModels"]):
        raise Refused(f"NOT_FOUND: deployed model {ident} is not on endpoint {endpoint['id']}")
    left = {k: v for k, v in endpoint["trafficSplit"].items() if k != ident}
    if endpoint["trafficSplit"].get(ident) and left:
        raise Refused("FAILED_PRECONDITION: the model still receives traffic; change the traffic split first")
    endpoint["deployedModels"] = [d for d in endpoint["deployedModels"] if d["id"] != ident]
    endpoint["trafficSplit"] = left
    return f"Undeployed model {ident}."


@_cmd("ai custom-jobs list", "region!")
def _jobs_list(c: Call):
    return Table([("ID", "id"), ("DISPLAY_NAME", "displayName"), ("STATE", "state")], _in_region(c, "custom_jobs"))


@_cmd("ai custom-jobs create", "region! display-name! worker-pool-spec!:r", write=True)
def _jobs_create(c: Call):
    specs = [_pairs("worker-pool-spec", s) for s in c.get("worker-pool-spec")]
    for spec in specs:
        if not spec.get("machine-type") or not spec.get("container-image-uri"):
            raise Refused("INVALID_ARGUMENT: each --worker-pool-spec needs machine-type and container-image-uri")
    row = {"id": _number(c.state), "region": c.get("region"), "displayName": c.get("display-name"),
           "state": "JOB_STATE_RUNNING", "workerPoolSpecs": specs}
    _rows(c, "custom_jobs").append(row)
    return f"CustomJob [{row['id']}] is submitted successfully."


@_cmd("ai custom-jobs describe", "region!", "job")
def _jobs_describe(c: Call):
    return _ai(c, "custom_jobs", "customJobs", c.arg("job"))


@_cmd("ai custom-jobs cancel", "region!", "job", write=True)
def _jobs_cancel(c: Call):
    row = _ai(c, "custom_jobs", "customJobs", c.arg("job"))
    if row["state"] != "JOB_STATE_RUNNING":
        raise Refused(f"FAILED_PRECONDITION: job {row['id']} is in state {row['state']}")
    row["state"] = "JOB_STATE_CANCELLED"
    return f"Cancelled custom job [{row['id']}]."


# ── Dataflow ─────────────────────────────────────────────────────────────────────────────────────────────────────
_DATAFLOW_COLUMNS = [("JOB_ID", "id"), ("NAME", "name"), ("TYPE", "type"), ("STATE", "state"), ("REGION", "region")]


@_cmd("dataflow jobs list", "region! status")
def _df_list(c: Call):
    status = _choice("status", c.get("status") or "all", ("active", "all", "terminated"))
    active = ("Running", "Draining")
    return Table(_DATAFLOW_COLUMNS, [r for r in _in_region(c, "dataflow_jobs")
                                     if status == "all" or (r["state"] in active) == (status == "active")])


@_cmd("dataflow jobs describe", "region!", "job")
def _df_describe(c: Call):
    return _ai(c, "dataflow_jobs", "jobs", c.arg("job"))


@_cmd("dataflow jobs run", "gcs-location! region! parameters", "job_name", write=True)
def _df_run(c: Call):
    name = _name_ok(c.arg("job_name"), "job", r"[a-z]([-a-z0-9]{0,1022}[a-z0-9])?")
    _gcs(c, c.get("gcs-location"))
    if any(r["name"] == name and r["state"] in ("Running", "Draining") for r in _in_region(c, "dataflow_jobs")):
        raise Refused(f"ALREADY_EXISTS: there is already an active job named {name}")
    streaming = bool(re.search(r"PubSub|Stream|CDC", c.get("gcs-location"), re.I))
    row = {"id": f"2026-12-30_{_uid(c.state)}", "name": name, "region": c.get("region"),
           "type": "Streaming" if streaming else "Batch", "state": "Running", "template": c.get("gcs-location")}
    if c.get("parameters"):
        row["parameters"] = _pairs("parameters", c.get("parameters"))
    _rows(c, "dataflow_jobs").append(row)
    return row


@_cmd("dataflow jobs cancel", "region!", "job", write=True)
def _df_cancel(c: Call):
    row = _ai(c, "dataflow_jobs", "jobs", c.arg("job"))
    if row["state"] not in ("Running", "Draining"):
        raise Refused(f"FAILED_PRECONDITION: job {row['id']} is not running ({row['state']})")
    row["state"] = "Cancelled"
    return f"Cancelled job [{row['id']}]"


@_cmd("dataflow jobs drain", "region!", "job", write=True)
def _df_drain(c: Call):
    row = _ai(c, "dataflow_jobs", "jobs", c.arg("job"))
    if row["type"] != "Streaming":
        raise Refused("FAILED_PRECONDITION: only streaming jobs can be drained; cancel a batch job instead")
    if row["state"] != "Running":
        raise Refused(f"FAILED_PRECONDITION: job {row['id']} is not running ({row['state']})")
    row["state"] = "Drained"
    return f"Started draining job [{row['id']}]"


# ── Cloud Composer ───────────────────────────────────────────────────────────────────────────────────────────────
def _env(c: Call) -> dict:
    return _find(c, "composer", "environments", ident=c.arg("environment"), location=c.get("location"))


@_cmd("composer environments list", "locations!")
def _env_list(c: Call):
    wanted = c.get("locations").split(",")
    return Table([("NAME", "name"), ("LOCATION", "location"), ("STATE", "state")],
                 [e for e in _rows(c, "composer") if e["location"] in wanted])


@_cmd("composer environments create", "location! image-version environment-size", "environment", write=True)
def _env_create(c: Call):
    name = _name_ok(c.arg("environment"), "environment", r"[a-z][a-z0-9-]{0,62}[a-z0-9]")
    _absent(c, "composer", "environments", name, location=c.get("location"))
    size = _choice("environment-size", c.get("environment-size") or "small", ("small", "medium", "large"))
    row = {"name": name, "location": c.get("location"), "state": "RUNNING",
           "imageVersion": c.get("image-version") or "composer-3-airflow-2", "environmentSize": size, "minWorkers": 1,
           "maxWorkers": 3, "envVariables": {}, "dags": {"airflow_monitoring": False, "daily_etl": False}, "runs": []}
    _rows(c, "composer").append(row)
    return f"Created environment [{name}] in {row['location']}."


@_cmd("composer environments describe", "location!", "environment")
def _env_describe(c: Call):
    return _env(c)


@_cmd("composer environments update",
      "location! environment-size min-workers max-workers update-env-variables", "environment", write=True)
def _env_update(c: Call):
    env = _env(c)
    given = [f for f in ("environment-size", "min-workers", "max-workers", "update-env-variables") if c.get(f)]
    if not given:
        raise Refused("Must specify at least one of --environment-size, --min-workers, --max-workers, --update-env-variables.", 2)
    size = _choice("environment-size", c.get("environment-size") or env["environmentSize"], ("small", "medium", "large"))
    low = _int("min-workers", c.get("min-workers") or env["minWorkers"], 1)
    high = _int("max-workers", c.get("max-workers") or env["maxWorkers"], low)
    variables = {**env["envVariables"], **(_pairs("update-env-variables", c.get("update-env-variables"))
                                           if c.get("update-env-variables") else {})}
    env.update({"environmentSize": size, "minWorkers": low, "maxWorkers": high, "envVariables": variables})
    return f"Updated environment [{env['name']}]."


@_cmd("composer environments delete", "location!", "environment", write=True)
def _env_delete(c: Call):
    env = _env(c)
    _drop(c, "composer", env)
    return f"Deleted environment [{env['name']}]."


@_cmd("composer environments run", "location!", "environment command subcommand rest*", write=True)
def _env_run(c: Call):
    env = _env(c)
    words = (c.arg("command"), c.arg("subcommand"))
    rest = c.args.get("rest") or []
    if words == ("dags", "list"):
        return Table([("dag_id", "dag_id"), ("paused", "paused")],
                     [{"dag_id": d, "paused": p} for d, p in env["dags"].items()])
    if words[0] != "dags" or words[1] not in ("pause", "unpause", "trigger"):
        raise Refused("this lab models the Airflow commands dags list, dags pause, dags unpause and dags trigger")
    dag = rest[0] if len(rest) == 1 else ""
    if dag not in env["dags"]:
        raise Refused(f"airflow: DAG '{dag}' could not be found")
    if words[1] == "trigger":
        env["runs"].append({"dag_id": dag, "state": "queued" if env["dags"][dag] else "success", "time": _stamp(c.state)})
        return f"Triggered DAG {dag}."
    env["dags"][dag] = words[1] == "pause"
    return f"Dag: {dag}, paused: {env['dags'][dag]}"


# ── Dataproc ─────────────────────────────────────────────────────────────────────────────────────────────────────
_CLUSTER_COLUMNS = [("NAME", "name"), ("WORKER_COUNT", "workers"), ("STATUS", "status"), ("REGION", "region")]


def _cluster(c: Call, name: str) -> dict:
    return _find(c, "dataproc", "clusters", ident=name, region=c.get("region"))


@_cmd("dataproc clusters list", "region!")
def _dp_list(c: Call):
    return Table(_CLUSTER_COLUMNS, _in_region(c, "dataproc"))


@_cmd("dataproc clusters create",
      "region! num-workers single-node:b master-machine-type worker-machine-type image-version max-idle", "cluster", write=True)
def _dp_create(c: Call):
    name = _name_ok(c.arg("cluster"), "cluster", r"[a-z]([a-z0-9-]{0,49}[a-z0-9])?")
    _absent(c, "dataproc", "clusters", name, region=c.get("region"))
    single = bool(c.get("single-node"))
    if single and c.get("num-workers"):
        raise Refused("argument --single-node: At most one of --single-node | --num-workers may be specified.", 2)
    workers = 0 if single else _int("num-workers", c.get("num-workers") or "2", 0)
    if not single and workers < 2:
        raise Refused("INVALID_ARGUMENT: a standard cluster needs at least 2 workers (or use --single-node)")
    row = {"name": name, "region": c.get("region"), "workers": workers, "status": "RUNNING",
           "masterMachineType": c.get("master-machine-type") or "n2-standard-4",
           "workerMachineType": c.get("worker-machine-type") or "n2-standard-4",
           "imageVersion": c.get("image-version") or "2.2-debian12", "idleDeleteTtl": c.get("max-idle")}
    _rows(c, "dataproc").append(row)
    return f"Created [{name}]."


@_cmd("dataproc clusters describe", "region!", "cluster")
def _dp_describe(c: Call):
    return _cluster(c, c.arg("cluster"))


@_cmd("dataproc clusters update", "region! num-workers!", "cluster", write=True)
def _dp_update(c: Call):
    row = _cluster(c, c.arg("cluster"))
    workers = _int("num-workers", c.get("num-workers"), 0)
    if not row["workers"] or workers < 2:
        raise Refused("INVALID_ARGUMENT: a standard cluster needs at least 2 workers, and a single-node cluster cannot be resized")
    if row["status"] != "RUNNING":
        raise Refused(f"FAILED_PRECONDITION: cluster {row['name']} is {row['status']}")
    row["workers"] = workers
    return f"Updated [{row['name']}]."


def _dp_power(c: Call, before: str, after: str):
    row = _cluster(c, c.arg("cluster"))
    if row["status"] != before:
        raise Refused(f"FAILED_PRECONDITION: cluster {row['name']} is {row['status']}")
    row["status"] = after
    return f"Cluster [{row['name']}] is now {after}."


@_cmd("dataproc clusters stop", "region!", "cluster", write=True)
def _dp_stop(c: Call):
    return _dp_power(c, "RUNNING", "STOPPED")


@_cmd("dataproc clusters start", "region!", "cluster", write=True)
def _dp_start(c: Call):
    return _dp_power(c, "STOPPED", "RUNNING")


@_cmd("dataproc clusters delete", "region!", "cluster", write=True)
def _dp_delete(c: Call):
    row = _cluster(c, c.arg("cluster"))
    _drop(c, "dataproc", row)
    return f"Deleted [{row['name']}]."


def _submit(c: Call, kind: str, main: str):
    cluster = _cluster(c, c.get("cluster"))
    if cluster["status"] != "RUNNING":
        raise Refused(f"FAILED_PRECONDITION: cluster {cluster['name']} is {cluster['status']}; jobs need a running cluster")
    if main.startswith("gs://"):
        _gcs(c, main)
    row = {"id": _uid(c.state, "job-"), "region": c.get("region"), "cluster": cluster["name"], "type": kind, "main": main,
           "state": "DONE"}
    _rows(c, "dataproc_jobs").append(row)
    return f"Job [{row['id']}] submitted.\nJob [{row['id']}] finished successfully."


@_cmd("dataproc jobs submit pyspark", "cluster! region!", "main", write=True)
def _dp_pyspark(c: Call):
    return _submit(c, "pyspark", c.arg("main"))


@_cmd("dataproc jobs submit spark", "cluster! region! class jar jars", write=True)
def _dp_spark(c: Call):
    main = c.get("jar") or c.get("class")
    if not main or (c.get("jar") and c.get("class")):
        raise Refused("Exactly one of --class | --jar must be specified.", 2)
    return _submit(c, "spark", main)


@_cmd("dataproc jobs list", "region!")
def _dp_jobs(c: Call):
    return Table([("JOB_ID", "id"), ("TYPE", "type"), ("STATUS", "state")], _in_region(c, "dataproc_jobs"))


@_cmd("dataproc jobs describe", "region!", "job")
def _dp_job(c: Call):
    return _ai(c, "dataproc_jobs", "jobs", c.arg("job"))


# ── Bigtable ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _instance(c: Call, name: str) -> dict:
    return _find(c, "bigtable", "instances", ident=name)


@_cmd("bigtable instances list")
def _bt_list(c: Call):
    return Table([("NAME", "name"), ("DISPLAY_NAME", "displayName"), ("STATE", "state")],
                 [{**i, "state": "READY"} for i in _rows(c, "bigtable")])


@_cmd("bigtable instances create", "display-name! cluster-config:r cluster-storage-type", "instance", write=True)
def _bt_create(c: Call):
    name = _name_ok(c.arg("instance"), "instance", r"[a-z][a-z0-9-]{4,31}[a-z0-9]")
    _absent(c, "bigtable", "instances", name)
    storage = _choice("cluster-storage-type", c.get("cluster-storage-type") or "ssd", ("hdd", "ssd")).upper()
    if not c.get("cluster-config"):
        raise Refused("argument --cluster-config: Must be specified.", 2)
    clusters = []
    for spec in c.get("cluster-config"):
        config = _pairs("cluster-config", spec)
        unknown = set(config) - {"id", "zone", "nodes"}
        if unknown or "id" not in config or "zone" not in config:
            raise Refused("argument --cluster-config: this lab models the keys id (required), zone (required) and nodes", 2)
        clusters.append({"name": config["id"], "zone": config["zone"], "nodes": _int("cluster-config", config.get("nodes", "1"), 1),
                         "storage": storage})
    _rows(c, "bigtable").append({"name": name, "displayName": c.get("display-name"), "type": "PRODUCTION", "clusters": clusters})
    return f"Created instance [{name}]."


@_cmd("bigtable instances describe", args="instance")
def _bt_describe(c: Call):
    return {k: v for k, v in _instance(c, c.arg("instance")).items() if k != "clusters"}


@_cmd("bigtable instances delete", args="instance", write=True)
def _bt_delete(c: Call):
    row = _instance(c, c.arg("instance"))
    _drop(c, "bigtable", row)
    return f"Deleted instance [{row['name']}]."


@_cmd("bigtable clusters list", "instances")
def _bt_clusters(c: Call):
    instances = [_instance(c, n) for n in c.get("instances").split(",")] if c.get("instances") else _rows(c, "bigtable")
    rows = [{**k, "instance": i["name"], "state": "READY"} for i in instances for k in i["clusters"]]
    return Table([("INSTANCE", "instance"), ("NAME", "name"), ("ZONE", "zone"), ("NODES", "nodes"), ("STORAGE", "storage"),
                  ("STATE", "state")], rows)


@_cmd("bigtable clusters update", "instance! num-nodes!", "cluster", write=True)
def _bt_scale(c: Call):
    instance = _instance(c, c.get("instance"))
    cluster = next((k for k in instance["clusters"] if k["name"] == c.arg("cluster")), None)
    if cluster is None:
        raise Refused(f"NOT_FOUND: Resource 'clusters/{c.arg('cluster')}' was not found")
    cluster["nodes"] = _int("num-nodes", c.get("num-nodes"), 1)
    return f"Updated cluster [{cluster['name']}]."


# ── Firestore ────────────────────────────────────────────────────────────────────────────────────────────────────
def _database(c: Call, name: str) -> dict:
    return _find(c, "firestore", "databases", ident=name)


@_cmd("firestore databases list")
def _fs_list(c: Call):
    return Table([("NAME", "name"), ("LOCATION_ID", "locationId"), ("TYPE", "type"), ("DELETE_PROTECTION", "deleteProtectionState")],
                 _rows(c, "firestore"))


@_cmd("firestore databases create", "location! database type delete-protection:b", write=True)
def _fs_create(c: Call):
    name = c.get("database") or "(default)"
    if name != "(default)":
        _name_ok(name, "database", r"[a-z][a-z0-9-]{2,61}[a-z0-9]")
    _absent(c, "firestore", "databases", name)
    kind = _choice("type", c.get("type") or "firestore-native", ("firestore-native", "datastore-mode"))
    row = {"name": name, "locationId": c.get("location"), "type": kind.upper().replace("-", "_"),
           "deleteProtectionState": "DELETE_PROTECTION_ENABLED" if c.get("delete-protection") else "DELETE_PROTECTION_DISABLED"}
    _rows(c, "firestore").append(row)
    return row


@_cmd("firestore databases describe", "database")
def _fs_describe(c: Call):
    return _database(c, c.get("database") or "(default)")


@_cmd("firestore databases update", "database delete-protection:b", write=True)
def _fs_update(c: Call):
    row = _database(c, c.get("database") or "(default)")
    if "delete-protection" not in c.flags:
        raise Refused("Must specify --delete-protection or --no-delete-protection.", 2)
    row["deleteProtectionState"] = "DELETE_PROTECTION_ENABLED" if c.get("delete-protection") else "DELETE_PROTECTION_DISABLED"
    return row


@_cmd("firestore databases delete", "database!", write=True)
def _fs_delete(c: Call):
    row = _database(c, c.get("database"))
    if row["deleteProtectionState"] == "DELETE_PROTECTION_ENABLED":
        raise Refused("FAILED_PRECONDITION: the database has delete protection enabled; disable it before deleting")
    _drop(c, "firestore", row)
    c.state["svc"]["firestore_indexes"] = [i for i in _rows(c, "firestore_indexes") if i["database"] != row["name"]]
    return f"Deleted database [{row['name']}]."


@_cmd("firestore indexes composite list", "database")
def _fs_indexes(c: Call):
    db = _database(c, c.get("database") or "(default)")["name"]
    return Table([("NAME", "name"), ("COLLECTION_GROUP", "collectionGroup"), ("FIELDS", "fields"), ("STATE", "state")],
                 [i for i in _rows(c, "firestore_indexes") if i["database"] == db])


@_cmd("firestore indexes composite create", "collection-group! field-config:r database query-scope", write=True)
def _fs_index_create(c: Call):
    db = _database(c, c.get("database") or "(default)")["name"]
    fields = []
    for spec in c.get("field-config") or []:
        config = _pairs("field-config", spec)
        if "field-path" not in config or config.get("order") not in ("ascending", "descending") or set(config) - {"field-path", "order"}:
            raise Refused("argument --field-config: this lab models field-path=NAME,order=ascending|descending", 2)
        fields.append(f"{config['field-path']}:{config['order']}")
    if len(fields) < 2:
        raise Refused("INVALID_ARGUMENT: a composite index needs at least two fields; single-field indexes are automatic")
    if any(i["database"] == db and i["collectionGroup"] == c.get("collection-group") and i["fields"] == fields
           for i in _rows(c, "firestore_indexes")):
        raise Refused("ALREADY_EXISTS: index already exists")
    row = {"name": _uid(c.state, "CICAg"), "database": db, "collectionGroup": c.get("collection-group"), "fields": fields,
           "state": "READY"}
    _rows(c, "firestore_indexes").append(row)
    return f"Created index [{row['name']}]."


# ── Memorystore for Redis ────────────────────────────────────────────────────────────────────────────────────────
def _redis(c: Call) -> dict:
    return _find(c, "redis", "instances", ident=c.arg("instance"), region=c.get("region"))


@_cmd("redis instances list", "region!")
def _redis_list(c: Call):
    return Table([("INSTANCE_NAME", "name"), ("VERSION", "redisVersion"), ("REGION", "region"), ("TIER", "tier"),
                  ("SIZE_GB", "memorySizeGb"), ("HOST", "host"), ("PORT", "port"), ("STATUS", "state")], _in_region(c, "redis"))


@_cmd("redis instances create", "region! size tier redis-version network", "instance", write=True)
def _redis_create(c: Call):
    name = _name_ok(c.arg("instance"), "instance", r"[a-z][a-z0-9-]{0,38}[a-z0-9]")
    _absent(c, "redis", "instances", name, region=c.get("region"))
    tier = _choice("tier", c.get("tier") or "basic", ("basic", "standard"))
    version = _choice("redis-version", c.get("redis-version") or "redis_7_2",
                      ("redis_3_2", "redis_4_0", "redis_5_0", "redis_6_x", "redis_7_0", "redis_7_2"))
    network = c.get("network") or "default"
    if network != "default" and not any(n.get("name") == network for n in c.state.get("networks") or []):
        raise Refused(f"NOT_FOUND: network {network} was not found")
    row = {"name": name, "region": c.get("region"), "tier": tier.upper(), "memorySizeGb": _int("size", c.get("size") or "1", 1),
           "redisVersion": version.upper(), "authorizedNetwork": network, "host": f"10.0.0.{3 + len(_rows(c, 'redis'))}",
           "port": 6379, "state": "READY"}
    _rows(c, "redis").append(row)
    return f"Created instance [{name}]."


@_cmd("redis instances describe", "region!", "instance")
def _redis_describe(c: Call):
    return _redis(c)


@_cmd("redis instances update", "region! size!", "instance", write=True)
def _redis_update(c: Call):
    row = _redis(c)
    row["memorySizeGb"] = _int("size", c.get("size"), 1)
    return f"Updated instance [{row['name']}]."


@_cmd("redis instances delete", "region!", "instance", write=True)
def _redis_delete(c: Call):
    row = _redis(c)
    _drop(c, "redis", row)
    return f"Deleted instance [{row['name']}]."


@_cmd("redis instances failover", "region! data-protection-mode", "instance", write=True)
def _redis_failover(c: Call):
    row = _redis(c)
    if row["tier"] != "STANDARD":
        raise Refused("FAILED_PRECONDITION: only Standard tier instances have a replica to fail over to")
    return f"Failed over instance [{row['name']}]."


# ── App Engine ───────────────────────────────────────────────────────────────────────────────────────────────────
def _application(c: Call) -> dict:
    app = c.state["svc"]["app"]
    if not app:
        raise Refused("The current Google Cloud project does not contain an App Engine application. Use `gcloud app create`.")
    return app


_VERSION_COLUMNS = [("SERVICE", "service"), ("VERSION.ID", "id"), ("TRAFFIC_SPLIT", "traffic"), ("SERVING_STATUS", "servingStatus")]


@_cmd("app describe")
def _app_describe(c: Call):
    return {"id": _project(c.state), **_application(c), "defaultHostname": f"{_project(c.state)}.uc.r.appspot.com"}


@_cmd("app create", "region!", write=True)
def _app_create(c: Call):
    if c.state["svc"]["app"]:
        raise Refused(f"The project [{_project(c.state)}] already contains an App Engine application. "
                      "You can deploy your application using `gcloud app deploy`.")
    c.state["svc"]["app"] = {"locationId": c.get("region"), "servingStatus": "SERVING"}
    return f"Success! The app is now created. Please use `gcloud app deploy` to deploy your first app."


@_cmd("app deploy", "version no-promote:b image-url", "files*")
def _app_deploy(c: Call):
    raise Refused("this lab does not read app.yaml or application source; versions v1 and v2 of the default service exist")


@_cmd("app services list")
def _app_services(c: Call):
    _application(c)
    services = sorted({v["service"] for v in _rows(c, "app_versions")})
    return Table([("SERVICE", "id"), ("NUM_VERSIONS", "versions")],
                 [{"id": s, "versions": sum(v["service"] == s for v in _rows(c, "app_versions"))} for s in services])


@_cmd("app versions list", "service")
def _app_versions(c: Call):
    _application(c)
    return Table(_VERSION_COLUMNS, [v for v in _rows(c, "app_versions") if c.get("service") in ("", v["service"])])


def _versions(c: Call, service: str, ids: list) -> list:
    out = []
    for ident in ids:
        out.append(_find(c, "app_versions", f"services/{service}/versions", "id", ident, service=service))
    return out


@_cmd("app services set-traffic", "splits! split-by migrate:b", "service", write=True)
def _app_traffic(c: Call):
    _application(c)
    service = c.arg("service")
    shares = {}
    for version, share in _pairs("splits", c.get("splits")).items():
        try:
            shares[version] = float(share)
        except ValueError:
            raise Refused(f"argument --splits: invalid number '{share}'", 2) from None
    if not shares or min(shares.values()) < 0 or not sum(shares.values()) > 0:
        raise Refused("INVALID_ARGUMENT: the splits must be positive numbers", 2)
    named = _versions(c, service, list(shares))
    if any(v["servingStatus"] != "SERVING" for v in named):
        raise Refused("FAILED_PRECONDITION: traffic can only go to versions that are serving")
    if c.get("split-by"):
        _choice("split-by", c.get("split-by"), ("cookie", "ip", "random"))
    if c.get("migrate") and len(shares) != 1:
        raise Refused("INVALID_ARGUMENT: --migrate takes exactly one version", 2)
    total = sum(shares.values())
    for v in _rows(c, "app_versions"):
        if v["service"] == service:
            v["traffic"] = round(shares.get(v["id"], 0) / total, 2)
    return f"Set traffic split for service [{service}]."


def _serving(c: Call, status: str):
    _application(c)
    rows = _versions(c, c.get("service") or "default", c.args["versions"])
    if not rows:
        raise Refused("argument VERSIONS: Must be specified.", 2)
    if status == "STOPPED" and any(v["traffic"] for v in rows):
        raise Refused("FAILED_PRECONDITION: a version that receives traffic cannot be stopped")
    for v in rows:
        v["servingStatus"] = status
    return f"{'Stopped' if status == 'STOPPED' else 'Started'} {', '.join(v['id'] for v in rows)}."


@_cmd("app versions stop", "service", "versions*", write=True)
def _app_stop(c: Call):
    return _serving(c, "STOPPED")


@_cmd("app versions start", "service", "versions*", write=True)
def _app_start(c: Call):
    return _serving(c, "SERVING")


@_cmd("app versions delete", "service", "versions*", write=True)
def _app_delete(c: Call):
    _application(c)
    rows = _versions(c, c.get("service") or "default", c.args["versions"])
    if not rows:
        raise Refused("argument VERSIONS: Must be specified.", 2)
    if any(v["traffic"] for v in rows):
        raise Refused("FAILED_PRECONDITION: Cannot delete a version with traffic allocated to it")
    c.state["svc"]["app_versions"] = [v for v in _rows(c, "app_versions") if v not in rows]
    return f"Deleted {', '.join(v['id'] for v in rows)}."


# ── GKE Autopilot ────────────────────────────────────────────────────────────────────────────────────────────────
@_cmd("container clusters create-auto", "region! release-channel network subnetwork cluster-version", "cluster", write=True)
def _autopilot(c: Call):
    name = _name_ok(c.arg("cluster"), "cluster", r"[a-z]([a-z0-9-]{0,38}[a-z0-9])?")
    clusters = c.state.setdefault("gke_clusters", [])
    if any(k.get("name") == name for k in clusters):
        raise Refused(f"ALREADY_EXISTS: Already exists: projects/{_project(c.state)}/locations/{c.get('region')}/clusters/{name}.")
    if not re.fullmatch(r"[a-z]+-[a-z]+\d", c.get("region")):
        raise Refused("INVALID_ARGUMENT: Autopilot clusters are regional: --region must name a region, not a zone")
    channel = _choice("release-channel", c.get("release-channel") or "regular", ("rapid", "regular", "stable", "extended", "None"))
    network = c.get("network") or "default"
    if network != "default" and not any(n.get("name") == network for n in c.state.get("networks") or []):
        raise Refused(f"NOT_FOUND: network {network} was not found")
    row = {"id": _uid(c.state, "gke-"), "name": name, "location": c.get("region"), "mode": "Autopilot",
           "version": c.get("cluster-version") or "1.31.4-gke.1183000", "releaseChannel": channel, "status": "RUNNING",
           "endpoint": f"34.118.{len(clusters)}.20", "node_pools": [], "workloads": [],
           "master_authorized_networks": {"enabled": False, "cidrs": []}}
    clusters.append(row)
    return Table([("NAME", "name"), ("LOCATION", "location"), ("MASTER_VERSION", "version"), ("MASTER_IP", "endpoint"),
                  ("STATUS", "status")], [row])


# ── bq ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _split_ref(c: Call, ref: str) -> tuple[str, str]:
    """[project:|project.]dataset[.table]"""
    project = _project(c.state)
    for prefix in (project + ":", project + "."):
        if ref.startswith(prefix):
            ref = ref[len(prefix):]
    if ":" in ref:
        raise Refused(f"Access Denied: Project {ref.split(':')[0]}: only {project} exists in this lab")
    dataset, _, name = ref.partition(".")
    return dataset, name


def _dataset(c: Call, ident: str) -> dict:
    row = next((d for d in c.state.get("bigquery_datasets") or [] if d["dataset_id"] == ident), None)
    if row is None:
        raise Refused(f"Not found: Dataset {_project(c.state)}:{ident}")
    return row


def _bq_table(c: Call, dataset: str, name: str) -> dict:
    row = next((t for t in _dataset(c, dataset).get("tables") or [] if t["name"] == name), None)
    if row is None:
        raise Refused(f"Not found: Table {_project(c.state)}:{dataset}.{name}")
    return row


@BQ.command("ls", "datasets:b", "dataset?")
def _bq_ls(c: Call):
    if c.arg("dataset"):
        rows = _dataset(c, _split_ref(c, c.arg("dataset"))[0]).get("tables") or []
        return Table([("tableId", "name"), ("Type", "type"), ("Time Partitioning", "partition_field"), ("Clustered Fields", "clustering")],
                     [dict(t) for t in rows])
    return Table([("datasetId", "dataset_id")], [{"dataset_id": d["dataset_id"]} for d in c.state.get("bigquery_datasets") or []])


@BQ.command("mk", "dataset:b table:b time_partitioning_field time_partitioning_type clustering_fields "
                  "require_partition_filter:b description", "ref schema?", write=True)
def _bq_mk(c: Call):
    dataset, name = _split_ref(c, c.arg("ref"))
    if c.get("dataset") or not name:
        if name or c.arg("schema") or c.get("table"):
            raise Refused("A dataset reference has no table part and no schema", 2)
        if not re.fullmatch(r"\w{1,1024}", dataset):
            raise Refused(f"Invalid dataset ID \"{dataset}\": use letters, numbers and underscores")
        if any(d["dataset_id"] == dataset for d in c.state.get("bigquery_datasets") or []):
            raise Refused(f"Dataset '{_project(c.state)}:{dataset}' already exists.")
        c.state.setdefault("bigquery_datasets", []).append(
            {"dataset_id": dataset, "project": _project(c.state), "location": c.get("location") or "US", "tables": []})
        return f"Dataset '{_project(c.state)}:{dataset}' successfully created."
    owner = _dataset(c, dataset)
    if any(t["name"] == name for t in owner.get("tables") or []):
        raise Refused(f"Table '{_project(c.state)}:{dataset}.{name}' could not be created; it already exists.")
    types = ("STRING", "BYTES", "INTEGER", "INT64", "FLOAT", "FLOAT64", "NUMERIC", "BOOLEAN", "BOOL", "TIMESTAMP", "DATE",
             "DATETIME", "TIME", "JSON")
    columns = []
    for part in filter(None, c.arg("schema").split(",")):
        field_name, _, kind = part.partition(":")
        kind = (kind or "STRING").upper()
        if not re.fullmatch(r"[A-Za-z_]\w*", field_name) or kind not in types:
            raise Refused(f"Invalid schema field '{part}': use name:TYPE")
        columns.append([field_name, kind])
    known = dict(columns)
    partition = c.get("time_partitioning_field")
    if partition and known.get(partition) not in ("TIMESTAMP", "DATE", "DATETIME"):
        raise Refused(f"The field specified for time partitioning ({partition}) must be a TIMESTAMP, DATE or DATETIME column")
    clustering = [x for x in c.get("clustering_fields").split(",") if x]
    if len(clustering) > 4 or any(x not in known for x in clustering):
        raise Refused("Clustering takes up to four columns of the schema")
    partitioned = bool(partition or c.get("time_partitioning_type"))
    if c.get("require_partition_filter") and not partitioned:
        raise Refused("require_partition_filter needs a partitioned table")
    owner.setdefault("tables", []).append({"name": name, "rows": 0, "size_gb": 0, "type": "TABLE", "columns": columns,
                                           "partition_field": partition or ("_PARTITIONTIME" if partitioned else ""),
                                           "clustering": clustering,
                                           "require_partition_filter": bool(c.get("require_partition_filter"))})
    return f"Table '{_project(c.state)}:{dataset}.{name}' successfully created."


@BQ.command("show", "schema:b", "ref")
def _bq_show(c: Call):
    dataset, name = _split_ref(c, c.arg("ref"))
    if not name:
        row = _dataset(c, dataset)
        return {"datasetReference": {"datasetId": dataset, "projectId": _project(c.state)}, "location": row.get("location", "US")}
    t = _bq_table(c, dataset, name)
    fields = [{"name": n, "type": k} for n, k in t.get("columns") or []]
    if c.get("schema"):
        return fields
    out = {"tableReference": {"projectId": _project(c.state), "datasetId": dataset, "tableId": name}, "type": t.get("type", "TABLE"),
           "schema": {"fields": fields}, "numRows": str(t.get("rows", 0)), "numBytes": str(int(t.get("size_gb", 0) * 1e9))}
    if t.get("partition_field"):
        out["timePartitioning"] = {"type": "DAY", "field": t["partition_field"]}
        out["requirePartitionFilter"] = bool(t.get("require_partition_filter"))
    if t.get("clustering"):
        out["clustering"] = {"fields": t["clustering"]}
    return out


@BQ.command("update", "require_partition_filter:b", "ref", write=True)
def _bq_update(c: Call):
    dataset, name = _split_ref(c, c.arg("ref"))
    t = _bq_table(c, dataset, name)
    if "require_partition_filter" not in c.flags:
        raise Refused("Nothing to update: this lab models --require_partition_filter", 2)
    if not t.get("partition_field"):
        raise Refused("require_partition_filter needs a partitioned table")
    t["require_partition_filter"] = bool(c.get("require_partition_filter"))
    return f"Table '{_project(c.state)}:{dataset}.{name}' successfully updated."


@BQ.command("rm", "recursive:b force:b dataset:b table:b", "ref", write=True)
def _bq_rm(c: Call):
    dataset, name = _split_ref(c, c.arg("ref"))
    if not c.get("force"):
        raise Refused("bq rm asks for confirmation and this terminal does not answer prompts: run it again with -f")
    owner = _dataset(c, dataset)
    if name:
        t = _bq_table(c, dataset, name)
        owner["tables"] = [x for x in owner["tables"] if x is not t]
    else:
        if owner.get("tables") and not c.get("recursive"):
            raise Refused(f"Dataset {_project(c.state)}:{dataset} is still in use (use -r to delete its tables too)")
        c.state["bigquery_datasets"] = [d for d in c.state["bigquery_datasets"] if d is not owner]
    return ""


_QUERY = re.compile(r"^\s*SELECT\s+(?P<cols>.+?)\s+FROM\s+`?(?P<ref>[\w.:-]+)`?(?:\s+WHERE\s+(?P<where>.+?))?"
                    r"(?:\s+LIMIT\s+\d+)?\s*;?\s*$", re.I | re.S)


@BQ.command("query", "use_legacy_sql:b dry_run:b maximum_bytes_billed", "sql", write=False)
def _bq_query(c: Call):
    if c.flags.get("use_legacy_sql") is not False:
        raise Refused("legacy SQL (the bq default) is not modelled here: pass --use_legacy_sql=false", 2)
    match = _QUERY.match(c.arg("sql"))
    if not match:
        raise Refused("Syntax error: this lab models SELECT columns FROM dataset.table [WHERE partition_column ...] [LIMIT n]")
    dataset, name = _split_ref(c, match["ref"])
    t = _bq_table(c, dataset, name)
    columns = [n for n, _ in t.get("columns") or []]
    wanted = [x.strip() for x in match["cols"].split(",")]
    count = len(wanted) == 1 and wanted[0].upper() == "COUNT(*)"
    if not count and wanted != ["*"]:
        unknown = [w for w in wanted if w not in columns]
        if unknown:
            raise Refused(f"Unrecognized name: {unknown[0]}")
    where, partition, fraction = match["where"] or "", t.get("partition_field") or "", 1.0
    if where:
        clause = re.fullmatch(rf"\s*(?:DATE\()?\s*{re.escape(partition or chr(0))}\s*\)?\s*(=|>=|>|<=|<|BETWEEN)\s*[^;]+", where, re.I)
        if not clause:
            raise Refused("this lab models a WHERE clause only on the table's partitioning column"
                          + (f" ({partition})" if partition else " (this table is not partitioned)"))
        fraction = 1 / 30 if clause[1] == "=" else 7 / 30
    elif t.get("require_partition_filter"):
        raise Refused(f"Cannot query over table '{_project(c.state)}.{dataset}.{name}' without a filter over column(s) "
                      f"'{partition}' that can be used for partition elimination")
    scanned = columns if wanted == ["*"] else ([partition] if where and count else [] if count else wanted)
    if not count and where and partition not in scanned:
        scanned = [*scanned, partition]
    bytes_read = int(t.get("size_gb", 0) * 1e9 * len(scanned) / max(len(columns), 1) * fraction)
    limit = c.get("maximum_bytes_billed")
    if limit and bytes_read > _int("maximum_bytes_billed", limit, 1):
        raise Refused(f"Query exceeded limit for bytes billed: {limit}. {bytes_read} or higher required.")
    if c.get("dry_run"):
        return (f"Query successfully validated. Assuming the tables are not modified, running this query will process "
                f"{bytes_read} bytes of data.")
    if count and not where:
        return Table([("f0_", "f0_")], [{"f0_": t.get("rows", 0)}])
    raise Refused("this lab stores no rows: use --dry_run to see the bytes a query reads, or SELECT COUNT(*) without WHERE")


# ── entry points ─────────────────────────────────────────────────────────────────────────────────────────────────
_SHORT_BQ = {"-d": "dataset", "-t": "table", "-r": "recursive", "-f": "force", "--datasets": "datasets"}


def owns(binary: str, tokens: list[str]) -> bool:
    return binary == "bq" or (binary == "gcloud" and GCLOUD.owns([t for t in tokens if t not in ("--quiet", "-q")]))


def run(state: dict, binary: str, tokens: list[str]) -> tuple[dict, bool]:
    """(shell-shaped result, whether the state changed)."""
    ensure(state)
    if binary == "bq":
        # Global flags come before the command in bq (`bq --format=json ls`): move them after it.
        head = []
        while tokens and tokens[0].startswith("--"):
            head.append(tokens[0])
            tokens = tokens[1:]
        tokens = tokens + head
        short = dict(_SHORT_BQ)
        if tokens[:1] == ["ls"]:
            short["-d"] = "datasets"
        return cc.run(BQ, state, tokens, short=short)

    def same_project(command, flags):
        given = flags.get("project")
        # On `scc findings`, --project names the parent to list; elsewhere it picks the project to act in.
        if given and given.removeprefix("projects/") != _project(state):
            raise Refused(f"The caller does not have permission on project [{given}]: only {_project(state)} exists in this lab")

    return cc.run(GCLOUD, state, [t for t in tokens if t != "-q"], check=same_project)
