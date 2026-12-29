"""AI infrastructure labs, second set: model preparation and registry, vector database, several agents, a model gateway,
benchmarking, datasets, tracing, workload security, GPU cost, and two applications built from an empty file.

As in k8s_labs_ai.py, learners' Python really runs and model servers, jobs and GPU figures are simulated from the
manifests. Application tasks are graded by sending requests; where the answer could be hard-coded, the check changes the
data behind the services in a throw-away copy of the cluster and asks again.
"""
from __future__ import annotations

import copy
import json
import re
from urllib.parse import quote

from . import k8s_ai_files as F
from . import k8s_aiwork, k8s_build, k8s_gpu
from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, register, toolbox_pod, unchanged
from .k8s_labs_ai import NS, ROOT, RUNS_CODE, SIMULATED, _build, _gpu_cluster, _job, _no_eval, _project, _says, _sh


# --------------------------------------------------------------------------- manifests

def _env(env: dict) -> str:
    lines = []
    for key, value in env.items():
        if isinstance(value, dict):
            lines.append(f"        - name: {key}\n          valueFrom: {json.dumps(value)}")
        else:
            lines.append(f"        - {{name: {key}, value: {json.dumps(str(value))}}}")
    return ("        env:\n" + "\n".join(lines) + "\n") if lines else ""


def deployment(name: str, image: str, env: dict | None = None, *, port: int = 8000, replicas: int = 1, gpus: int = 0,
               claim: str = "", mount: str = "", account: str = "", probe: bool = False) -> str:
    text = (f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\n  labels: {{app: {name}}}\nspec:\n"
            f"  replicas: {replicas}\n  selector:\n    matchLabels: {{app: {name}}}\n  template:\n    metadata:\n"
            f"      labels: {{app: {name}}}\n    spec:\n")
    if account:
        text += f"      serviceAccountName: {account}\n"
    text += f"      containers:\n      - name: {name}\n        image: {image}\n" + _env(env or {})
    if port:
        text += f"        ports:\n        - containerPort: {port}\n"
    if probe:
        text += f"        readinessProbe:\n          httpGet: {{path: /healthz, port: {port}}}\n"
    if gpus:
        text += f"        resources:\n          limits:\n            nvidia.com/gpu: {gpus}\n"
    if claim:
        text += (f"        volumeMounts:\n        - {{name: data, mountPath: {mount}}}\n      volumes:\n      - name: data\n"
                 f"        persistentVolumeClaim: {{claimName: {claim}}}\n")
    return text


def service(name: str, port: int, target: int = 0, kind: str = "ClusterIP") -> str:
    head = f"  type: {kind}\n" if kind != "ClusterIP" else ""
    return (f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {name}\nspec:\n{head}  selector: {{app: {name}}}\n  ports:\n"
            f"  - port: {port}\n    targetPort: {target or port}\n")


def app(name: str, image: str, env: dict | None = None, **kw) -> str:
    return (deployment(name, f"{k8s_build.REGISTRY}/{image}:v1", env, probe=True, **kw) + "---\n"
            + service(name, 80, 8000))


def model(name: str, env: dict, **kw) -> str:
    return deployment(name, k8s_aiwork.SERVER_IMAGE, env, **kw) + "---\n" + service(name, 8000)


def pvc(name: str, size: str, cls: str = "", mode: str = "ReadWriteOnce") -> str:
    extra = f"  storageClassName: {cls}\n" if cls else ""
    return (f"apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata:\n  name: {name}\nspec:\n{extra}"
            f"  accessModes: [{mode}]\n  resources:\n    requests:\n      storage: {size}\n")


def job(name: str, image: str, env: dict, *, claim: str = "", mount: str = "", gpus: int = 0, pods: int = 1) -> str:
    text = f"apiVersion: batch/v1\nkind: Job\nmetadata:\n  name: {name}\nspec:\n  backoffLimit: 0\n"
    if pods > 1:
        text += f"  parallelism: {pods}\n  completions: {pods}\n"
    text += f"  template:\n    spec:\n      restartPolicy: Never\n      containers:\n      - name: main\n        image: {image}\n"
    text += _env(env)
    if gpus:
        text += f"        resources:\n          limits:\n            nvidia.com/gpu: {gpus}\n"
    if claim:
        text += (f"        volumeMounts:\n        - {{name: data, mountPath: {mount}}}\n      volumes:\n      - name: data\n"
                 f"        persistentVolumeClaim: {{claimName: {claim}}}\n")
    return text


def configmap(name: str, data: dict) -> str:
    body = "".join(f"  {k}: {json.dumps(v)}\n" for k, v in data.items())
    return f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {name}\ndata:\n{body}"


def from_config(name: str, key: str) -> dict:
    return {"configMapKeyRef": {"name": name, "key": key}}


def from_secret(name: str, key: str) -> dict:
    return {"secretKeyRef": {"name": name, "key": key}}


def _apply(state: dict, *paths: str) -> None:
    for path in paths:
        _sh(state, f"kubectl apply -f {path}")


# --------------------------------------------------------------------------- probes

def request(state: dict, url: str, *, body: str = "", headers: dict | None = None, pod: dict | None = None,
            log: bool = False) -> dict:
    """One request from the toolbox pod (or `pod`), as a grader makes it."""
    source = pod or toolbox_pod(state, NS)
    if source is None:
        return {"ok": False, "status": None, "body": "", "error": "the toolbox pod is not running"}
    state["_request"] = {"query": url.partition("?")[2], "body": body, "method": "POST" if body else "GET",
                         "headers": headers or {}, "content_type": "application/json" if body else "", "log": log}
    try:
        return N.http_request(state, source, url, headers)
    finally:
        state.pop("_request", None)


def expect(state: dict, url: str, text: str, status: int = 200) -> tuple[bool, str]:
    res = request(state, url)
    if not res["ok"]:
        return False, f"{url}: {res['error']}"
    return ok(res["status"] == status and text.lower() in res["body"].lower(),
              f"{url} answered HTTP {res['status']}: {res['body'].strip()[:200]!r}")


def ask(state: dict, service_name: str, question: str, expected: str) -> tuple[bool, str]:
    return expect(state, f"http://{service_name}/ask?q={quote(question)}", expected)


def sandbox_copy(state: dict, name: str, key: str, value: str) -> dict:
    """A throw-away copy of the cluster with one ConfigMap value changed."""
    other = copy.deepcopy(state)
    cm = M.get(other, "ConfigMap", NS, name)
    cm["data"][key] = value
    return other


def _pods(state: dict, name: str) -> list[dict]:
    d = obj(state, "Deployment", NS, name)
    return [p for p in C.pods_of_deployment(state, d) if C.pod_ready(p)] if d else []


def _container_env(state: dict, kind: str, name: str) -> list[dict]:
    o = obj(state, kind, NS, name)
    return list((o["spec"]["template"]["spec"]["containers"][0].get("env") or [])) if o else []


def _secret_env(state: dict, deployment_name: str, variable: str) -> tuple[bool, str]:
    entry = next((e for e in _container_env(state, "Deployment", deployment_name) if e.get("name") == variable), None)
    return ok(entry and "secretKeyRef" in (entry.get("valueFrom") or {}),
              f"{deployment_name} must take {variable} from a Secret (valueFrom.secretKeyRef), not from a value in the manifest")


def _jobs_done(state: dict, name: str, count: int = 1) -> tuple[bool, str]:
    j, _ = _job(state, name)
    if j is None:
        return False, f"job {name} does not exist"
    return ok(int((j.get("status") or {}).get("succeeded", 0)) >= count, f"job {name} has not completed (kubectl logs job/{name})")


def _read_logs(kind_prefix: str, hint: str):
    return lambda state: ok(audit_has(state, ("logs",), "Pod", kind_prefix), hint)


# =========================================================================== 1. Model preparation (I3)

_PREPARE_TOKEN = "hf-lab-4f81c2"


def _setup_prepare(state: dict) -> None:
    broken = job("prepare-model", k8s_aiwork.TOOLS_IMAGE,
                 {"SOURCE": "hub://meta-sim/medium-llm-13b", "FORMAT": "pytorch", "QUANTIZATION": "fp16",
                  "OUTPUT": "/tmp/support-13b"}, claim="model-cache", mount="/models")
    serving = model("llm", {"MODEL_PATH": "/models/support-13b"}, gpus=1, claim="model-cache", mount="/models")
    _project(state, {"models/claim.yaml": pvc("model-cache", "60Gi"), "models/prepare.yaml": broken, "serving/llm.yaml": serving})
    state["hub_token"] = _PREPARE_TOKEN
    _gpu_cluster(state)
    _sh(state, f"kubectl create secret generic hub-token --from-literal=token={_PREPARE_TOKEN}")
    _apply(state, "models/claim.yaml", "models/prepare.yaml", "serving/llm.yaml")


def _p_artifact(state: dict) -> dict | None:
    claim = obj(state, "PersistentVolumeClaim", NS, "model-cache")
    if claim is None:
        return None
    key = f"{NS}/model-cache/{claim['metadata']['uid']}"
    return (state.get("model_store") or {}).get(key, {}).get("support-13b")


def _p_prepared(state):
    art = _p_artifact(state)
    if art is None:
        return False, "there is no model at support-13b on the model-cache volume (kubectl logs job/prepare-model)"
    return ok(art["model"] == "medium-llm-13b" and art["format"] == "safetensors",
              f"the volume holds {art['model']} in {art['format']} format; the server needs medium-llm-13b in safetensors")


def _p_serves(state):
    if not _p_prepared(state)[0]:
        return False, "the model has not been prepared yet"
    good, why = dep_healthy(state, NS, "llm", 1)
    return (good, why) if not good else expect(state, "http://llm:8000/v1/models", "medium-llm-13b")


register(
    "k8s-ai-model-prepare",
    title="Model Server Has No Model: Fix the Preparation Job",
    ticket="llm loads /models/support-13b from the model-cache volume, and the volume is empty. The prepare-model Job "
           "(models/prepare.yaml) should download medium-llm-13b, a gated model, convert it and save it there. The hub token is "
           "in Secret hub-token, key token. Do not change the llm Deployment, and do not write the token into a manifest.",
    setup=_setup_prepare,
    tasks=[
        ("diagnose", "Read why the preparation job fails", "kubectl logs job/prepare-model", _read_logs("prepare-model-", "read the job's log: kubectl logs job/prepare-model")),
        ("prepared", "medium-llm-13b is saved on the model-cache volume in safetensors format",
         "HUB_TOKEN from the Secret, FORMAT and OUTPUT under the mounted volume. A Job cannot be edited: delete it and apply again.",
         _p_prepared),
        ("serves", "llm runs and lists the model", "kubectl get pods; kubectl exec deploy/toolbox -- curl -s http://llm:8000/v1/models",
         _p_serves),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "llm", "the model server"),
                 lambda s: ok(not any(_PREPARE_TOKEN in json.dumps(e) for e in _container_env(s, "Job", "prepare-model")),
                              "the hub token is written into the Job: reference the Secret instead")],
    limitations=[SIMULATED, "Nothing is downloaded or converted: the job records which model and format the volume holds."],
)


# =========================================================================== 2. Model registry (I6)

_VERSIONS = {
    "1": {"model": "tiny-llm-1b", "quant": "fp16", "stage": "Archived", "metrics": {"accuracy": 0.83, "safety_suite": "pass"}},
    "2": {"model": "tiny-llm-1b", "quant": "fp16", "stage": "Staging", "metrics": {"accuracy": 0.91, "safety_suite": "pass"}},
    "3": {"model": "tiny-llm-1b", "quant": "int4", "stage": "Production", "metrics": {"accuracy": 0.62, "safety_suite": "fail"}},
}


def _setup_registry(state: dict) -> None:
    registry = (deployment("model-registry", k8s_aiwork.MLREGISTRY_IMAGE, port=5000) + "---\n" + service("model-registry", 5000))
    serving = model("llm", {"MODEL_URI": "models:/support-assistant@production", "REGISTRY_URL": "http://model-registry:5000"})
    _project(state, {"registry/registry.yaml": registry, "serving/llm.yaml": serving})
    state["model_registry"] = {"support-assistant": {"aliases": {"production": 3}, "versions": copy.deepcopy(_VERSIONS)}}
    _apply(state, "registry/registry.yaml", "serving/llm.yaml")


def _g_read(state):
    return ok(audit_has(state, ("exec-http",), "Pod", "toolbox"),
              "query the registry from the toolbox pod: curl http://model-registry:5000/api/models/support-assistant")


def _g_alias(state):
    entry = (state.get("model_registry") or {}).get("support-assistant") or {}
    version = str(entry.get("aliases", {}).get("production", ""))
    got = entry.get("versions", {}).get(version, {}).get("metrics", {})
    return ok(got.get("accuracy", 0) >= 0.85 and got.get("safety_suite") == "pass",
              f"the production alias points at version {version or '(none)'}, which does not pass the release gate")


def _g_served(state):
    if not _g_alias(state)[0]:
        return False, "the alias has not been moved yet"
    good, why = dep_healthy(state, NS, "llm", 1)
    version = state["model_registry"]["support-assistant"]["aliases"]["production"]
    return (good, why) if not good else expect(state, "http://llm:8000/v1/models", f'"support-assistant/{version}"')


def _g_archived(state):
    versions = state["model_registry"]["support-assistant"]["versions"]
    return ok(versions["3"]["stage"] == "Archived", "version 3 failed the release gate and is not archived")


register(
    "k8s-ai-model-registry",
    title="Bad Model in Production: Roll Back Through the Registry",
    ticket="Answers got worse after last night's release. llm serves models:/support-assistant@production from the model "
           "registry (service model-registry, port 5000). The release gate is accuracy 0.85 or better and a passing safety suite. "
           "Move production to a version that passes, make llm serve it, and archive the version that should never have shipped. "
           "The registry API: GET /api/models/<name>, POST /api/models/<name>/aliases {\"alias\", \"version\"}, POST "
           "/api/models/<name>/versions/<n>/stage {\"stage\"}.",
    setup=_setup_registry,
    tasks=[
        ("inspect", "Read the model's versions and their metrics",
         "kubectl exec deploy/toolbox -- curl -s http://model-registry:5000/api/models/support-assistant", _g_read),
        ("alias", "The production alias points at a version that passes the gate",
         "curl -X POST .../aliases -d '{\"alias\": \"production\", \"version\": 2}'", _g_alias),
        ("served", "llm serves that version",
         "A server resolves the alias when it starts: kubectl rollout restart deployment/llm, then GET /v1/models.", _g_served),
        ("archived", "The failed version is archived", "POST /versions/3/stage with {\"stage\": \"Archived\"}.", _g_archived),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "model-registry", "the registry"),
                 lambda s: ok({k: v["metrics"] for k, v in s["model_registry"]["support-assistant"]["versions"].items()}
                              == {k: v["metrics"] for k, v in _VERSIONS.items()}, "the recorded evaluation metrics were changed")],
    limitations=[SIMULATED, "The registry is a small model of an MLflow-style registry: versions, stages, aliases and metrics."],
)


# =========================================================================== 3. Vector database (I7)

_VDB_APP = '''"""Questions answered from a vector database. Standard library only."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

MODEL_URL = os.environ.get("MODEL_URL", "http://llm:8000")
VECTORDB_URL = os.environ.get("VECTORDB_URL", "http://vectordb:6333")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "embed-small")


def post(url, body):
    request = Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def retrieve(question):
    hits = post(VECTORDB_URL + "/collections/handbook/search",
                {"query": question, "embed_model": EMBED_MODEL, "limit": 2})["result"]
    print(f"retrieved {len(hits)} chunk(s) for {question!r}")
    return [hit["payload"]["text"] for hit in hits]


def answer(question):
    found = retrieve(question)
    messages = [{"role": "system", "content": "Answer from the context only.\\nContext:\\n" + "\\n".join(found)},
                {"role": "user", "content": question}]
    return post(MODEL_URL + "/v1/chat/completions", {"messages": messages})["choices"][0]["message"]["content"]


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, text):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            self.reply(200, "ok\\n")
        elif url.path == "/ask":
            try:
                self.reply(200, answer(parse_qs(url.query).get("q", [""])[0]) + "\\n")
            except Exception as exc:
                detail = exc.read().decode() if hasattr(exc, "read") else ""
                print(f"error: {exc!r} {detail}")
                self.reply(502, f"the request failed: {detail or exc}\\n")
        else:
            self.reply(404, "not found\\n")


if __name__ == "__main__":
    print(f"handbook listening on :8000, embedding model {EMBED_MODEL}")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_HANDBOOK = {
    "leave.md": "Holidays. Employees receive 27 days of paid holiday each year.",
    "expenses.md": "Expenses. Claims must be filed within 30 days with a receipt.",
    "security.md": "Security. Lost laptops must be reported to the security desk within 1 hour.",
    "training.md": "Training. The yearly training budget is 1500 euros per person.",
}


def _vdb_app_broken() -> str:
    return _VDB_APP.replace('"Answer from the context only.\\nContext:\\n" + "\\n".join(found)', '"Answer the question."')


def _setup_vectordb(state: dict) -> None:
    database = (deployment("vectordb", k8s_aiwork.VECTORDB_IMAGE, port=6333) + "---\n" + service("vectordb", 6333))
    indexer = job("indexer", k8s_aiwork.INDEXER_IMAGE,
                  {"VECTORDB_URL": "http://vectordb:6333", "COLLECTION": "handbook", "DOCS_DIR": "/docs",
                   "EMBED_MODEL": "embed-large"})
    indexer += "        volumeMounts:\n        - {name: docs, mountPath: /docs}\n      volumes:\n      - name: docs\n        configMap: {name: handbook-docs}\n"
    _project(state, {"rag/app.py": _vdb_app_broken(), "rag/Dockerfile": F.PY_DOCKERFILE,
                     "rag/k8s/llm.yaml": model("llm", {"MODEL": "tiny-llm-1b"}),
                     "rag/k8s/docs.yaml": configmap("handbook-docs", _HANDBOOK),
                     "rag/k8s/claim.yaml": pvc("vectordb-data", "10Gi"), "rag/k8s/vectordb.yaml": database,
                     "rag/k8s/indexer.yaml": indexer,
                     "rag/k8s/app.yaml": app("handbook", "handbook", {"EMBED_MODEL": "embed-small"})})
    _build(state, "rag", "handbook")
    _apply(state, *(f"rag/k8s/{n}.yaml" for n in ("llm", "docs", "claim", "vectordb", "indexer", "app")))


def _v_answers(state):
    good, why = ask(state, "handbook", "How many days of paid holiday do employees receive?", "27 days")
    if good:
        good, why = ask(state, "handbook", "When must a lost laptop be reported?", "1 hour")
    return (good, why) if not good else ask(state, "handbook", "What is the parking fee?", "do not know")


def _v_persistent(state):
    pods = _pods(state, "vectordb")
    if not pods:
        return False, "the vector database is not running"
    mounted = k8s_aiwork._claim_at(state, pods[0], pods[0]["spec"]["containers"][0], "/data")[0]  # noqa: SLF001
    if mounted is None:
        return False, "vectordb keeps its index in the container: mount the vectordb-data claim at /data"
    return ok(k8s_aiwork.collections(state, pods[0]).get("handbook", {}).get("points"),
              "the persistent volume has no handbook collection yet: run the indexer again")


register(
    "k8s-ai-vector-db-rag",
    title="Retrieval Service: Dimension Mismatch and an Index That Vanishes",
    ticket="The handbook service answers from a vector database (service vectordb) that the indexer Job fills from ConfigMap "
           "handbook-docs. Requests fail, answers ignore the documents once they do succeed, and a restart of the database loses "
           "the index. Fix the whole path under rag/. Questions the documents do not cover must still be refused.",
    setup=_setup_vectordb,
    tasks=[
        ("diagnose", "Ask a question and read why it fails", "curl http://handbook/ask?q=holiday from the toolbox, then kubectl logs deploy/handbook",
         _read_logs("handbook-", "read the service's log: kubectl logs deploy/handbook")),
        ("persistent", "The index is stored on the vectordb-data volume",
         "Mount the claim at /data in rag/k8s/vectordb.yaml, apply, then delete and re-apply the indexer Job.", _v_persistent),
        ("answers", "Questions get grounded answers and uncovered ones are refused",
         "The query and the index must use the same EMBED_MODEL, and app.py must put the retrieved text in the system message. "
         "Build, push a new tag and set the image.", _v_answers),
    ],
    constraints=[lambda s: unchanged(s, "ConfigMap", NS, "handbook-docs", "the documents"),
                 lambda s: unchanged(s, "Deployment", NS, "llm", "the model server")],
    limitations=[RUNS_CODE, "The vector database and embedding models are simulated: chunks are real, and they are ranked by "
                            "TF-IDF similarity rather than by a neural embedding."],
)


# =========================================================================== 4. Several agents (I8)

_SPECIALIST = '''"""One specialist agent: answers from its own documents. Standard library only."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import Request, urlopen

NAME = os.environ.get("AGENT_NAME", "agent")
DOCS = os.environ.get("DOCS", "")


def answer(question):
    messages = [{"role": "system", "content": "Answer from the context only.\\nContext:\\n" + DOCS},
                {"role": "user", "content": question}]
    request = Request("http://llm:8000/v1/chat/completions", data=json.dumps({"messages": messages}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)["choices"][0]["message"]["content"]


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, text):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        self.reply(200 if self.path == "/healthz" else 404, "{}")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        print(f"{NAME}: {body.get('question')!r}")
        self.reply(200, json.dumps({"agent": NAME, "answer": answer(str(body.get("question", "")))}))


if __name__ == "__main__":
    print(f"{NAME} agent listening on :8000")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_ORCHESTRATOR = '''"""Sends each question to the specialist agents that own its topic and combines their answers."""
import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

AGENTS = {"billing": os.environ.get("BILLING_URL", "http://billing-agent"),
          "infra": os.environ.get("INFRA_URL", "http://infra-agent")}
TOPICS = {"billing": ["invoice", "payment", "refund"], "infra": ["node", "cluster", "gpu", "maintenance"]}


def route(question):
    """The names of every agent that owns something asked about, in the order of AGENTS."""
    words = question.lower()
    return [name for name in AGENTS if any(topic in words for topic in TOPICS[name])]


def delegate(name, question):
    request = Request(AGENTS[name] + "/run", data=json.dumps({"question": question}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)["answer"]


def answer(question):
    """One line per agent: "[name] its answer". A compound question is split so each agent gets its own part."""
    lines = []
    for part in re.split(r"\\band\\b|\\?", question):
        for name in route(part):
            print(f"delegating to {name}: {part.strip()!r}")
            lines.append(f"[{name}] {delegate(name, part.strip())}")
    return "\\n".join(lines) or "No agent owns that topic."


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, text):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            self.reply(200, "ok\\n")
        elif url.path == "/ask":
            try:
                self.reply(200, answer(parse_qs(url.query).get("q", [""])[0]) + "\\n")
            except Exception as exc:
                print(f"error: {exc!r}")
                self.reply(502, f"an agent could not be reached: {exc}\\n")
        else:
            self.reply(404, "not found\\n")


if __name__ == "__main__":
    print(f"orchestrator listening on :8000, agents: {AGENTS}")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_BILLING_DOCS = ("Invoices are due 30 days after they are issued. Refunds are paid within 14 days. "
                 "Payments are accepted by bank transfer.")
_INFRA_DOCS = ("The production cluster has 12 nodes. Each GPU server holds 8 accelerators. "
               "The maintenance window is Sunday 02:00 UTC.")


def _orchestrator_broken() -> str:
    start = _ORCHESTRATOR.index('    words = question.lower()')
    end = _ORCHESTRATOR.index('def delegate(')
    return _ORCHESTRATOR[:start] + '    return ["billing"]  # TODO: choose the agents from TOPICS\n\n\n' + _ORCHESTRATOR[end:]


def _setup_agents(state: dict) -> None:
    files = {"agents/specialist/app.py": _SPECIALIST, "agents/specialist/Dockerfile": F.PY_DOCKERFILE,
             "agents/orchestrator/app.py": _orchestrator_broken(), "agents/orchestrator/Dockerfile": F.PY_DOCKERFILE,
             "agents/k8s/llm.yaml": model("llm", {"MODEL": "tiny-llm-1b"}),
             "agents/k8s/docs.yaml": configmap("agent-docs", {"billing": _BILLING_DOCS, "infra": _INFRA_DOCS})}
    for name in ("billing", "infra"):
        files[f"agents/k8s/{name}.yaml"] = app(f"{name}-agent", "specialist",
                                               {"AGENT_NAME": name, "DOCS": from_config("agent-docs", name)})
    files["agents/k8s/orchestrator.yaml"] = app("orchestrator", "orchestrator",
                                                {"BILLING_URL": "http://billing:8000", "INFRA_URL": "http://infra-agent"})
    _project(state, files)
    _build(state, "agents/specialist", "specialist")
    _build(state, "agents/orchestrator", "orchestrator")
    _apply(state, *(f"agents/k8s/{n}.yaml" for n in ("llm", "docs", "billing", "infra", "orchestrator")))


def _m_billing(state):
    return ask(state, "orchestrator", "When is an invoice due?", "[billing] Invoices are due 30 days")


def _m_infra(state):
    good, why = ask(state, "orchestrator", "When is the maintenance window?", "[infra] The maintenance window is Sunday")
    if not good:
        return good, why
    res = request(state, f"http://orchestrator/ask?q={quote('When is the maintenance window?')}")
    return ok("[billing]" not in res["body"], "a maintenance question was also sent to the billing agent")


def _m_both(state):
    good, why = ask(state, "orchestrator", "How long do refunds take and how many nodes does the cluster have?", "[billing]")
    if not good:
        return good, why
    other = sandbox_copy(state, "agent-docs", "infra", _INFRA_DOCS.replace("12 nodes", "47 nodes"))
    good, why = ask(other, "orchestrator", "How long do refunds take and how many nodes does the cluster have?", "47 nodes")
    if not good:
        return False, "the orchestrator does not answer from the infra agent's documents: " + why
    return ask(other, "orchestrator", "How long do refunds take and how many nodes does the cluster have?", "14 days")


register(
    "k8s-ai-multi-agent",
    title="Three Agents, One Question: Fix the Orchestrator",
    ticket="orchestrator (agents/orchestrator/app.py) should pass each question to the specialist agents that own it: billing-agent "
           "for invoices, payments and refunds, infra-agent for nodes, clusters, GPUs and maintenance. A question about both needs "
           "both. Today every question goes to billing, and billing cannot be reached. Answers keep the form '[agent] answer'. "
           "Do not change the specialists or their documents.",
    setup=_setup_agents,
    tasks=[
        ("diagnose", "Ask a question and read the orchestrator's log", "kubectl logs deploy/orchestrator",
         _read_logs("orchestrator-", "read the orchestrator's log: kubectl logs deploy/orchestrator")),
        ("billing", "Billing questions reach billing-agent", "Check BILLING_URL against kubectl get svc.", _m_billing),
        ("infra", "Infrastructure questions reach only infra-agent",
         "route() must choose by TOPICS. Then docker build, push a new tag, kubectl set image.", _m_infra),
        ("both", "A question about both is answered by both", "Delegate to every agent route() returns.", _m_both),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "billing-agent", "the billing agent"),
                 lambda s: unchanged(s, "Deployment", NS, "infra-agent", "the infra agent"),
                 lambda s: unchanged(s, "ConfigMap", NS, "agent-docs", "the agents' documents")],
    limitations=[RUNS_CODE, "Calls between your services are carried by the simulated cluster network, one request at a time."],
)


# =========================================================================== 5. Model gateway (I9)

_GATEWAY_KEY = "gw-7f3a9c21"

_GATEWAY = '''"""One OpenAI-style endpoint in front of several model servers, with an API key."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROUTES = json.loads(os.environ.get("ROUTES", "{}"))
API_KEY = os.environ.get("GATEWAY_KEY", "")


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        if self.path == "/healthz":
            self.reply(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self.reply(200, {"data": [{"id": name} for name in ROUTES]})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not API_KEY or self.headers.get("Authorization") != "Bearer " + API_KEY:
            return self.reply(401, {"error": "missing or wrong API key"})
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            model = json.loads(raw)["model"]
        except (ValueError, KeyError, TypeError):
            return self.reply(400, {"error": "send a JSON body with a model and messages"})
        if model not in ROUTES:
            return self.reply(404, {"error": f"unknown model {model}"})
        print(f"{model} -> {ROUTES[model]}")
        request = Request(ROUTES[model] + "/v1/chat/completions", data=raw, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                self.reply(response.status, json.load(response))
        except HTTPError as exc:
            self.reply(exc.code, {"error": exc.read().decode()})
        except URLError as exc:
            self.reply(503, {"error": str(exc.reason)})


if __name__ == "__main__":
    print(f"gateway listening on :8000, routes: {list(ROUTES)}")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''


def _gateway_broken() -> str:
    start = _GATEWAY.index('        if not API_KEY')
    end = _GATEWAY.index('        request = Request(ROUTES')
    return (_GATEWAY[:start] + '        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))\n'
            '        # TODO: check the API key, then choose the server from the model in the body\n'
            '        model = next(iter(ROUTES))\n' + _GATEWAY[end:])


def _setup_gateway(state: dict) -> None:
    routes = json.dumps({"tiny-llm-1b": "http://llm-chat:8000", "code-llm-1b": "http://llm-code:8000"})
    _project(state, {"gateway/app.py": _gateway_broken(), "gateway/Dockerfile": F.PY_DOCKERFILE,
                     "gateway/k8s/models.yaml": model("llm-chat", {"MODEL": "tiny-llm-1b"}) + "---\n" + model("llm-code", {"MODEL": "code-llm-1b"}),
                     "gateway/k8s/gateway.yaml": app("gateway", "gateway", {"ROUTES": routes})})
    _build(state, "gateway", "gateway")
    _sh(state, f"kubectl create secret generic gateway-key --from-literal=key={_GATEWAY_KEY}")
    _apply(state, "gateway/k8s/models.yaml", "gateway/k8s/gateway.yaml")


def _chat(state: dict, model_name: str, key: str | None) -> dict:
    body = json.dumps({"model": model_name, "messages": [{"role": "user", "content": "hello"}]})
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    return request(state, "http://gateway/v1/chat/completions", body=body, headers=headers)


def _gw_auth(state):
    for key, label in ((None, "without a key"), ("wrong", "with a wrong key")):
        res = _chat(state, "tiny-llm-1b", key)
        if not res["ok"] or res["status"] != 401:
            return False, f"a request {label} must get 401 (it got {res.get('status') or res.get('error')})"
    good, why = _secret_env(state, "gateway", "GATEWAY_KEY")
    if not good:
        return good, why
    res = _chat(state, "tiny-llm-1b", _GATEWAY_KEY)
    return ok(res["ok"] and res["status"] == 200, f"a request with the key from Secret gateway-key got {res.get('status') or res.get('error')}")


def _gw_routes(state):
    for name in ("tiny-llm-1b", "code-llm-1b"):
        res = _chat(state, name, _GATEWAY_KEY)
        if not res["ok"] or res["status"] != 200 or f'"model": "{name}"' not in res["body"]:
            return False, f"model {name} was not answered by its own server: {res.get('status')} {res.get('body', '')[:150]}"
    return True, ""


def _gw_unknown(state):
    if not _gw_routes(state)[0]:
        return False, "routing does not work yet"
    res = _chat(state, "mystery-llm", _GATEWAY_KEY)
    return ok(res["ok"] and res["status"] == 404, f"an unknown model must get 404 (it got {res.get('status')})")


register(
    "k8s-ai-model-gateway",
    title="Model Gateway: One Endpoint, Two Models, No Open Door",
    ticket="gateway (gateway/app.py) must expose POST /v1/chat/completions in front of llm-chat (tiny-llm-1b) and llm-code "
           "(code-llm-1b), routed by the model field of the request. Callers send 'Authorization: Bearer <key>' with the key in "
           "Secret gateway-key (key 'key'); everything else gets 401 and unknown models 404. Today it accepts anyone and sends "
           "every request to one server.",
    setup=_setup_gateway,
    tasks=[
        ("diagnose", "Send a request and read the gateway's log", "kubectl logs deploy/gateway",
         _read_logs("gateway-", "read the gateway's log: kubectl logs deploy/gateway")),
        ("auth", "Only callers with the key get through, and the key comes from the Secret",
         "Compare self.headers.get(\"Authorization\"); give the Deployment GATEWAY_KEY with valueFrom.secretKeyRef.", _gw_auth),
        ("routes", "Each model is answered by its own server", "Choose ROUTES[model] from the request body.", _gw_routes),
        ("unknown", "An unknown model is refused with 404", "Check the name before forwarding.", _gw_unknown),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "llm-chat", "the chat model server"),
                 lambda s: unchanged(s, "Deployment", NS, "llm-code", "the code model server")],
    limitations=[RUNS_CODE],
)


# =========================================================================== 6. Training benchmark (I11)

def _bench_job(name: str, batch: int, epochs: int = 1, checkpointing: int = 0, precision: str = "bf16") -> str:
    return job(name, k8s_aiwork.TRAINER_IMAGE,
               {"MODEL": "small-llm-7b", "PRECISION": precision, "BATCH_SIZE": batch, "EPOCHS": epochs,
                "NPROC_PER_NODE": 4, "GRADIENT_CHECKPOINTING": checkpointing}, gpus=4)


def _setup_benchmark(state: dict) -> None:
    _project(state, {"bench/bench-b4.yaml": _bench_job("bench-b4", 4), "bench/finetune.yaml": _bench_job("finetune", 4, 3)})
    _gpu_cluster(state)
    _apply(state, "bench/finetune.yaml")


def _rate(state: dict, name: str) -> float | None:
    j, pods = _job(state, name)
    if j is None or not int((j.get("status") or {}).get("succeeded", 0)):
        return None
    for p in pods:
        for line in p.get("_worklog") or []:
            m = re.search(r"per GPU, (\d+) samples/s", line)
            if m:
                return float(m.group(1))
    return None


def _bench_runs(state: dict) -> dict[str, tuple]:
    out = {}
    for j in M.listing(state, "Job", NS):
        if not M.name_of(j).startswith("bench-"):
            continue
        env: dict[str, str] = {}
        C._env_value(state, NS, j["spec"]["template"]["spec"]["containers"][0], env)
        if env.get("MODEL") == "small-llm-7b":
            out[M.name_of(j)] = (env.get("PRECISION"), env.get("BATCH_SIZE"), env.get("NPROC_PER_NODE"), env.get("GRADIENT_CHECKPOINTING"))
    return out


def _b_runs(state):
    runs = _bench_runs(state)
    measured = [n for n in runs if _rate(state, n) is not None]
    return ok(len(set(runs.values())) >= 3 and len(measured) >= 2,
              "run at least three different configurations as Jobs named bench-..., with at least two that complete")


def _b_recorded(state):
    if not _b_runs(state)[0]:
        return False, "not enough benchmark runs yet"
    cm = obj(state, "ConfigMap", NS, "bench-results")
    if cm is None:
        return False, "there is no ConfigMap bench-results"
    for name in _bench_runs(state):
        rate = _rate(state, name)
        if rate is None:
            continue
        noted = str((cm.get("data") or {}).get(name, "")).split()
        if not noted or not noted[0].isdigit() or int(noted[0]) != int(rate):
            return False, f"bench-results[{name}] does not hold the samples/s that run reported"
    return True, ""


def _b_applied(state):
    if not _b_recorded(state)[0]:
        return False, "record the results first"
    rate = _rate(state, "finetune")
    if rate is None:
        return False, "job finetune has not completed"
    j, _ = _job(state, "finetune")
    env: dict[str, str] = {}
    C._env_value(state, NS, j["spec"]["template"]["spec"]["containers"][0], env)
    if env.get("MODEL") != "small-llm-7b" or env.get("EPOCHS") != "3":
        return False, "finetune must still train small-llm-7b for 3 epochs"
    return ok(rate >= 2390, f"finetune runs at {rate:.0f} samples/s; a faster configuration that fits the GPUs exists")


register(
    "k8s-ai-training-benchmark",
    title="Fine-Tuning Is Slow: Benchmark, Record, Apply",
    ticket="The nightly finetune Job (4 GPUs) is too slow. Benchmark at least three configurations as Jobs named bench-... "
           "(bench/bench-b4.yaml is the starting point), record each completed run in ConfigMap bench-results as "
           "<job name>: <samples per second>, then re-run finetune with the fastest configuration that fits in GPU memory. Keep 3 epochs.",
    setup=_setup_benchmark,
    tasks=[
        ("runs", "At least three configurations were benchmarked",
         "Vary BATCH_SIZE, GRADIENT_CHECKPOINTING or PRECISION. kubectl logs job/bench-... shows samples/s or out of memory.", _b_runs),
        ("recorded", "bench-results holds the measured throughput of every completed run",
         "kubectl create configmap bench-results --from-literal=bench-b4=1800 ...", _b_recorded),
        ("applied", "finetune completes with the best configuration", "kubectl delete job finetune, edit bench/finetune.yaml, apply.",
         _b_applied),
    ],
    limitations=[SIMULATED],
)


# =========================================================================== 7. Datasets and training storage (I12)

def _setup_dataset(state: dict) -> None:
    data = job("prepare-data", k8s_aiwork.DATASET_IMAGE,
               {"SOURCE": "hub://datasets/support-chats", "OUTPUT": "/data/support-chats"}, claim="dataset", mount="/data")
    train = ("apiVersion: v1\nkind: Service\nmetadata:\n  name: train-rendezvous\nspec:\n  clusterIP: None\n"
             "  selector: {job-name: train}\n  ports:\n  - port: 29500\n---\n"
             + job("train", k8s_aiwork.TRAINER_IMAGE,
                   {"MODEL": "small-llm-7b", "BATCH_SIZE": 8, "NPROC_PER_NODE": 4, "WORLD_SIZE": 2,
                    "MASTER_ADDR": "train-rendezvous", "DATASET": "/data/support-chats", "DATA_LOADER_WORKERS": 1},
                   claim="dataset", mount="/data", gpus=4, pods=2))
    _project(state, {"training/claim.yaml": pvc("dataset", "100Gi", "standard"), "training/data.yaml": data,
                     "training/train.yaml": train})
    _gpu_cluster(state)
    _apply(state, "training/claim.yaml", "training/data.yaml", "training/train.yaml")


def _d_shared(state):
    claim = obj(state, "PersistentVolumeClaim", NS, "dataset")
    if claim is None:
        return False, "there is no claim named dataset"
    if "ReadWriteMany" not in claim["spec"].get("accessModes", []) or (claim.get("status") or {}).get("phase") != "Bound":
        return False, "two nodes must read the dataset at once: a bound ReadWriteMany claim is needed (kubectl get storageclass)"
    key = f"{NS}/dataset/{claim['metadata']['uid']}"
    return ok((state.get("datasets") or {}).get(key, {}).get("support-chats"), "the new volume has no dataset: run prepare-data again")


def _d_trains(state):
    return _jobs_done(state, "train", 2)


def _d_fed(state):
    if not _d_trains(state)[0]:
        return False, "the training job has not completed on both nodes"
    _, pods = _job(state, "train")
    busy = [p for p in pods if any("keeps the GPUs 100% busy" in line for line in p.get("_worklog") or [])]
    return ok(len(busy) >= 2, "the GPUs wait for data (kubectl logs job/train): the loader is slower than the GPUs")


def _d_contract(state):
    env: dict[str, str] = {}
    j, _ = _job(state, "train")
    if j:
        C._env_value(state, NS, j["spec"]["template"]["spec"]["containers"][0], env)
    want = {"MODEL": "small-llm-7b", "WORLD_SIZE": "2", "NPROC_PER_NODE": "4", "DATASET": "/data/support-chats"}
    return ok(all(env.get(k) == v for k, v in want.items()), "keep the model, the two nodes, four GPUs each and the dataset path")


register(
    "k8s-ai-dataset-storage",
    title="Two-Node Training Cannot Share Its Dataset, and GPUs Sit Idle",
    ticket="The train Job runs on two GPU nodes and reads the support-chats dataset from claim dataset, which prepare-data fills. "
           "The second node cannot mount it, and on the first the GPUs are mostly waiting for data. Make both workers complete "
           "with the GPUs kept busy.",
    setup=_setup_dataset,
    tasks=[
        ("diagnose", "Read the training log", "kubectl logs job/train", _read_logs("train-", "kubectl logs job/train")),
        ("shared", "The dataset is on a volume both nodes can read",
         "Delete both Jobs, then the claim. Recreate it ReadWriteMany with a class that supports it, and run prepare-data again.",
         _d_shared),
        ("trains", "Both workers complete", "Apply training/train.yaml again.", _d_trains),
        ("fed", "The data loader keeps the GPUs 100% busy", "Raise DATA_LOADER_WORKERS and compare the log.", _d_fed),
    ],
    constraints=[_d_contract],
    limitations=[SIMULATED, "StorageClass throughput is modelled: standard 150 MB/s, fast-ssd 1200 MB/s, nfs-rwx 600 MB/s."],
)


# =========================================================================== 8. Request tracing (I13)

_RETRIEVER = '''"""Finds the support note that matches a question."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

NOTES = ["Password resets take 10 minutes to reach every system.", "VPN access is requested through the service desk.",
         "Backups are kept for 35 days."]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        words = set(parse_qs(url.query).get("q", [""])[0].lower().split())
        best = max(NOTES, key=lambda n: len(words & set(n.lower().split())))
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(best.encode())


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_CHAT = '''"""Answers a support question from the retrieved note, and passes the trace context on."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen


def answer(question, context_headers):
    with urlopen(Request("http://retriever/find?q=" + quote(question), headers=context_headers), timeout=5) as response:
        note = response.read().decode()
    messages = [{"role": "system", "content": "Answer from the context only.\\nContext:\\n" + note},
                {"role": "user", "content": question}]
    request = Request("http://llm:8000/v1/chat/completions", data=json.dumps({"messages": messages}).encode(),
                      headers={"Content-Type": "application/json", **context_headers})
    with urlopen(request, timeout=30) as response:
        return json.load(response)["choices"][0]["message"]["content"]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        status, text = 200, "ok"
        if url.path == "/ask":
            trace = self.headers.get("traceparent")
            context_headers = {"traceparent": trace} if trace else {}
            text = answer(parse_qs(url.query).get("q", [""])[0], context_headers)
        elif url.path != "/healthz":
            status, text = 404, "not found"
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''


def _setup_tracing(state: dict) -> None:
    chat = _CHAT.replace('context_headers = {"traceparent": trace} if trace else {}',
                         'context_headers = {}  # nothing is passed on to the services this one calls')
    otel = lambda name, url: {"OTEL_SERVICE_NAME": name, "OTEL_EXPORTER_OTLP_ENDPOINT": url}  # noqa: E731
    collector = deployment("collector", k8s_aiwork.COLLECTOR_IMAGE, port=4318) + "---\n" + service("collector", 4318)
    _project(state, {"chat/app.py": chat, "chat/Dockerfile": F.PY_DOCKERFILE,
                     "retriever/app.py": _RETRIEVER, "retriever/Dockerfile": F.PY_DOCKERFILE,
                     "k8s/collector.yaml": collector,
                     "k8s/llm.yaml": model("llm", {"MODEL": "tiny-llm-1b", "MAX_BATCH_SIZE": 64}),
                     "k8s/retriever.yaml": app("retriever", "retriever"),
                     "k8s/chat.yaml": app("chat", "chat", otel("chat", "http://collector:4317"))})
    _build(state, "chat", "chat")
    _build(state, "retriever", "retriever")
    _apply(state, *(f"k8s/{n}.yaml" for n in ("collector", "llm", "retriever", "chat")))


def _spans(state: dict) -> list[dict]:
    """The spans one fresh request produces."""
    state["_trace_sink"] = []
    try:
        request(state, f"http://chat/ask?q={quote('How long do password resets take?')}")
        return state["_trace_sink"]
    finally:
        state.pop("_trace_sink", None)


def _t_arrive(state):
    names = {s["service"] for s in _spans(state)}
    return ok({"chat", "retriever"} <= names,
              "chat and retriever must both export spans: set OTEL_EXPORTER_OTLP_ENDPOINT to the collector's real port on each")


def _t_joined(state):
    spans = _spans(state)
    ids = {s["trace_id"] for s in spans}
    return ok({"chat", "retriever", "llm"} <= {s["service"] for s in spans} and len(ids) == 1,
              f"one request produces {len(ids) or 'no'} separate trace(s): chat must send the traceparent header it received "
              "on every call it makes")


def _t_fast(state):
    if not _t_joined(state)[0]:
        return False, "the request is not one connected trace yet"
    slow = [s for s in _spans(state) if s["service"] == "llm" and s["duration_ms"] > 30000]
    return ok(not slow, f"the llm span takes {slow[0]['duration_ms'] / 1000:.0f} s" if slow else "")


register(
    "k8s-ai-request-tracing",
    title="Chat Is Slow and Nobody Can Say Where: Trace the Request",
    ticket="chat calls retriever and then the model server llm, and users wait minutes. Get traces into the collector (service "
           "collector, OTLP over HTTP on port 4318) as one trace per request spanning chat, retriever and llm, use it to find the "
           "slow step, and bring that step under 30 seconds. Read traces with curl http://collector:4318/api/traces.",
    setup=_setup_tracing,
    tasks=[
        ("arrive", "chat and retriever export spans",
         "OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_SERVICE_NAME on each Deployment.", _t_arrive),
        ("joined", "One request is one trace across chat, retriever and llm",
         "In chat/app.py pass the incoming traceparent header on; build, push and set the image.", _t_joined),
        ("fast", "The model span is under 30 seconds",
         "Compare duration_ms of the spans. A CPU model server does not get faster with a larger batch: see MAX_BATCH_SIZE.", _t_fast),
    ],
    limitations=[RUNS_CODE, "Span durations are modelled from the simulated model server, not measured."],
)


# =========================================================================== 9. AI workload security (I14)

_LEAKED = "hf-prod-9d2e51"


def _setup_security(state: dict) -> None:
    W.ensure_namespace(state, "guest")
    W.add_toolbox(state, "guest")
    server = (deployment("llm", k8s_aiwork.SERVER_IMAGE, {"MODEL": "tiny-llm-1b", "HUB_TOKEN": _LEAKED}) + "---\n"
              + service("llm", 8000, kind="LoadBalancer"))
    account = ("apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: assistant\n---\n"
               "apiVersion: rbac.authorization.k8s.io/v1\nkind: ClusterRoleBinding\nmetadata:\n  name: assistant-admin\n"
               "roleRef: {apiGroup: rbac.authorization.k8s.io, kind: ClusterRole, name: cluster-admin}\n"
               "subjects:\n- {kind: ServiceAccount, name: assistant, namespace: default}\n")
    _project(state, {"assistant/app.py": F.AGENT_APP, "assistant/Dockerfile": F.PY_DOCKERFILE, "k8s/llm.yaml": server,
                     "k8s/account.yaml": account, "k8s/assistant.yaml": app("assistant", "assistant", account="assistant")})
    _build(state, "assistant", "assistant")
    _apply(state, "k8s/llm.yaml", "k8s/account.yaml", "k8s/assistant.yaml")


def _x_internal(state):
    svc = obj(state, "Service", NS, "llm")
    return ok(svc is not None and svc["spec"].get("type", "ClusterIP") == "ClusterIP",
              "the model server is published outside the cluster: make Service llm a ClusterIP")


def _x_isolated(state):
    url = "http://llm.default:8000/v1/models"
    for ns in ("guest", NS):
        source = toolbox_pod(state, ns)
        if source is not None and request(state, url, pod=source)["ok"]:
            return False, f"any pod in {ns} can still call the model server: allow only app=assistant with a NetworkPolicy"
    pods = _pods(state, "assistant")
    if not pods:
        return False, "the assistant is not running"
    res = request(state, url, pod=pods[0])
    return ok(res["ok"] and res["status"] == 200, f"the assistant itself can no longer reach the model: {res.get('error', '')}")


def _x_rbac(state):
    user = "system:serviceaccount:default:assistant"
    return ok(not N.can_i(state, user, "get", "secrets", NS) and not N.can_i(state, user, "delete", "pods", "kube-system"),
              "the assistant's service account still has cluster-wide rights it never uses")


def _x_secret(state):
    good, why = _secret_env(state, "llm", "HUB_TOKEN")
    return (good, why) if not good else dep_healthy(state, NS, "llm", 1)


register(
    "k8s-ai-workload-security",
    title="Security Review: The Model Server Is Open to Everyone",
    ticket="A review of the assistant found: the model server is on an external IP, any pod can call it, the assistant's service "
           "account is cluster-admin although it never calls the Kubernetes API, and the model hub token is in the llm manifest. "
           "Fix all four. The assistant must keep answering.",
    setup=_setup_security,
    tasks=[
        ("internal", "llm is reachable only inside the cluster", "Service type ClusterIP.", _x_internal),
        ("isolated", "Only the assistant's pods can call llm",
         "A NetworkPolicy selecting app=llm with ingress from podSelector app=assistant.", _x_isolated),
        ("rbac", "The assistant's service account cannot read secrets or delete pods",
         "kubectl delete clusterrolebinding assistant-admin", _x_rbac),
        ("secret", "HUB_TOKEN comes from a Secret and llm is healthy",
         "kubectl create secret generic hub-token --from-literal=token=... then valueFrom.secretKeyRef.", _x_secret),
    ],
    constraints=[lambda s: ask(s, "assistant", "What is 317 * 29?", "9193")],
    limitations=[RUNS_CODE],
)


# =========================================================================== 10. GPU cost and utilisation (I15)

def _setup_cost(state: dict) -> None:
    notebook = deployment("notebook", k8s_aiwork.NOTEBOOK_IMAGE, port=0, gpus=8)
    serving = model("llm", {"MODEL": "small-llm-7b", "TENSOR_PARALLEL": 2}, replicas=4, gpus=2)
    nightly = job("nightly-train", k8s_aiwork.TRAINER_IMAGE, {"MODEL": "small-llm-7b", "NPROC_PER_NODE": 8}, gpus=8)
    _project(state, {"team/notebook.yaml": notebook, "team/llm.yaml": serving, "team/nightly.yaml": nightly,
                     "team/slo.yaml": configmap("llm-slo", {"demand_tokens_per_second": "3000"})})
    _gpu_cluster(state)
    _apply(state, "team/slo.yaml", "team/notebook.yaml", "team/llm.yaml", "team/nightly.yaml")


def _capacity(state: dict) -> tuple[float, int]:
    pods = _pods(state, "llm")
    d = obj(state, "Deployment", NS, "llm")
    gpus = sum(k8s_gpu.pod_requests(p).get("nvidia.com/gpu", 0) for p in (C.pods_of_deployment(state, d) if d else []))
    return sum(k8s_aiwork.served(state, p).get("tps", 0) for p in pods), gpus


def _k_idle(state):
    d = obj(state, "Deployment", NS, "notebook")
    if d is None:
        return False, "the notebook Deployment was deleted: scale it to zero so its owner can start it again"
    return ok(int(d["spec"].get("replicas", 1)) == 0 and not _pods(state, "notebook"), "the idle notebook still holds 8 GPUs")


def _k_rightsized(state):
    capacity, gpus = _capacity(state)
    if capacity < 3000:
        return False, f"llm can produce {capacity:.0f} tokens/s; the demand is 3000"
    return ok(gpus <= 2, f"llm holds {gpus} GPUs for a demand that two can serve")


def _k_train(state):
    return _jobs_done(state, "nightly-train")


def _k_quota(state):
    for q in M.listing(state, "ResourceQuota", NS):
        hard = q["spec"].get("hard") or {}
        if "requests.nvidia.com/gpu" in hard:
            return ok(int(hard["requests.nvidia.com/gpu"]) <= 12, "a quota above 12 GPUs would not have prevented this")
    return False, "nothing stops the team from taking every GPU again: add a ResourceQuota on requests.nvidia.com/gpu"


register(
    "k8s-ai-gpu-cost",
    title="Sixteen GPUs, All Allocated, and the Training Job Cannot Start",
    ticket="nightly-train (8 GPUs) has been Pending all day. Find out what holds the GPUs and what each really uses. llm must "
           "keep serving the demand in ConfigMap llm-slo; the notebook's owner is away and only needs it back next week. Then "
           "cap the namespace at 12 GPUs so it cannot happen again.",
    setup=_setup_cost,
    tasks=[
        ("idle", "The idle notebook no longer holds GPUs", "kubectl exec deploy/notebook -- nvidia-smi, then scale it to 0.", _k_idle),
        ("rightsized", "llm meets the demand with at most 2 GPUs",
         "kubectl exec deploy/toolbox -- curl -s http://llm:8000/metrics shows tokens/s per replica; then lower the replicas.",
         _k_rightsized),
        ("train", "nightly-train completes", "It starts on its own once one node has 8 free GPUs.", _k_train),
        ("quota", "A quota caps GPU requests in the namespace",
         "kubectl create quota gpu-cap --hard=requests.nvidia.com/gpu=12", _k_quota),
    ],
    limitations=[SIMULATED],
)


# =========================================================================== 11. An agent from an empty file (K28)

_HELPDESK = '''"""A help desk agent with two tools, served over HTTP."""
import ast
import json
import operator
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

MODEL_URL = os.environ.get("MODEL_URL", "http://llm:8000")
ORDERS = dict(item.split("=", 1) for item in os.environ.get("ORDERS", "").split(";") if "=" in item)
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def calculator(expression):
    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](value(node.left), value(node.right))
        raise ValueError("only numbers and + - * / are allowed")

    return value(ast.parse(expression, mode="eval").body)


def lookup_order(query):
    for order in re.findall(r"[A-Z]\\d+", query.upper()):
        return f"order {order} is {ORDERS[order]}" if order in ORDERS else f"order {order} was not found"
    return "no order number in the question"


TOOLS = {"calculator": calculator, "lookup_order": lookup_order}
SPECS = [{"type": "function", "function": {"name": name, "description": name}} for name in TOOLS]


def ask_model(messages):
    body = json.dumps({"messages": messages, "tools": SPECS}).encode()
    request = Request(MODEL_URL + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)["choices"][0]["message"]


def run_agent(question):
    messages = [{"role": "user", "content": question}]
    for _ in range(4):
        reply = ask_model(messages)
        if not reply.get("tool_calls"):
            return reply["content"]
        messages.append(reply)
        for call in reply["tool_calls"]:
            name = call["function"]["name"]
            result = TOOLS[name](**json.loads(call["function"]["arguments"]))
            print(f"tool {name} -> {result}")
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": str(result)})
    return "stopped: too many steps"


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, text):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            self.reply(200, "ok\\n")
        elif url.path == "/ask":
            self.reply(200, str(run_agent(parse_qs(url.query).get("q", [""])[0])) + "\\n")
        else:
            self.reply(404, "not found\\n")


if __name__ == "__main__":
    print("helpdesk listening on :8000")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_HELPDESK_STUB = '''"""Help desk agent: write it here.

Serve on port 8000:
  GET /healthz       200
  GET /ask?q=...     the answer as text

The model server is at http://llm:8000 (POST /v1/chat/completions, OpenAI style, with "tools").
Offer two tools: calculator(expression) and lookup_order(query). Orders are in the ORDERS environment variable
("A100=shipped;A101=processing"), from ConfigMap orders. For an order that does not exist, say it was not found.
Run every tool call the model asks for and send the result back with role "tool" until it answers with text.
Do not pass model output to eval().
"""
'''

_HELPDESK_ORDERS = "A100=shipped;A101=processing;B205=delivered"


def _setup_helpdesk(state: dict) -> None:
    _project(state, {"helpdesk/app.py": _HELPDESK_STUB, "k8s/llm.yaml": model("llm", {"MODEL": "tiny-llm-1b"}),
                     "k8s/orders.yaml": configmap("orders", {"ORDERS": _HELPDESK_ORDERS})})
    _apply(state, "k8s/llm.yaml", "k8s/orders.yaml")


def _h_deployed(state):
    d = obj(state, "Deployment", NS, "helpdesk")
    if d is None:
        return False, "there is no Deployment helpdesk"
    image = d["spec"]["template"]["spec"]["containers"][0]["image"]
    if not image.startswith(f"{k8s_build.REGISTRY}/helpdesk"):
        return False, f"helpdesk must run your image {k8s_build.REGISTRY}/helpdesk:<tag>"
    good, why = dep_healthy(state, NS, "helpdesk")
    return (good, why) if not good else expect(state, "http://helpdesk/healthz", "")


def _h_answers(state):
    good, why = ask(state, "helpdesk", "What is 317 * 29?", "9193")
    if good:
        good, why = ask(state, "helpdesk", "Where is order B205?", "delivered")
    if good:
        good, why = ask(state, "helpdesk", "Where is order Z999?", "not found")
    if not good:
        return good, why
    other = sandbox_copy(state, "orders", "ORDERS", "C300=returned")
    return ask(other, "helpdesk", "Where is order C300?", "returned")


def _h_model(state):
    if not _h_answers(state)[0]:
        return False, "the agent does not answer correctly yet"
    other = copy.deepcopy(state)
    for p in M.listing(other, "Pod", NS):
        p.pop("_reqlog", None)
    request(other, f"http://helpdesk/ask?q={quote('What is 6 * 7?')}", log=True)
    calls = [line for p in _pods(other, "llm") for line in p.get("_reqlog") or [] if "chat/completions" in line]
    return ok(len(calls) >= 2, "the agent answers without asking the model: the model chooses the tool, then phrases the result")


register(
    "k8s-ai-build-agent-from-scratch",
    title="Build a Help Desk Agent from an Empty File and Ship It",
    ticket="Write the agent described in helpdesk/app.py, containerise it (helpdesk/Dockerfile), push it as "
           "registry.local:5000/helpdesk:v1 and deploy it with a Deployment and a Service named helpdesk (port 80). ORDERS comes "
           "from ConfigMap orders. The model server is already running.",
    setup=_setup_helpdesk,
    tasks=[
        ("deployed", "helpdesk runs your image and answers /healthz",
         "Write app.py and a Dockerfile (python:3.12-slim, EXPOSE 8000), docker build and push, then write and apply the manifest.",
         _h_deployed),
        ("answers", "It does sums and looks up orders, including ones that do not exist",
         "http://helpdesk/ask?q=... in the Lab Browser; kubectl logs deploy/helpdesk.", _h_answers),
        ("model", "The answers go through the model's tool calls",
         "Send tools with the request, run what tool_calls names and return the result with role tool.", _h_model),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "llm", "the model server"),
                 lambda s: _no_eval(s, "helpdesk/app.py")],
    limitations=[RUNS_CODE],
)


# =========================================================================== 12. A networked application from an empty file (K28)

_INVENTORY = '''"""Stock levels. STOCK is "sku=count;sku=count"."""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

STOCK = dict(item.split("=", 1) for item in os.environ.get("STOCK", "").split(";") if "=" in item)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        sku = parse_qs(url.query).get("sku", [""])[0]
        status, text = (200, "ok") if url.path == "/healthz" else (404, "unknown")
        if url.path == "/stock" and sku in STOCK:
            status, text = 200, STOCK[sku]
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_STOREFRONT = '''"""The public page: asks the inventory service how many are in stock."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import urlopen


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, text):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            return self.reply(200, "ok")
        sku = parse_qs(url.query).get("sku", [""])[0]
        if url.path != "/item" or not sku:
            return self.reply(404, "not found")
        try:
            with urlopen("http://inventory:8000/stock?sku=" + quote(sku), timeout=5) as response:
                self.reply(200, f"{sku}: {response.read().decode()} in stock")
        except HTTPError as exc:
            self.reply(exc.code, f"{sku}: unknown item")


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

_STOREFRONT_STUB = '''"""Storefront: write it here.

Serve on port 8000:
  GET /healthz         200
  GET /item?sku=NAME   "NAME: <count> in stock", asked from http://inventory:8000/stock?sku=NAME
                       (404 with "NAME: unknown item" when inventory answers 404)
"""
'''


def _setup_storefront(state: dict) -> None:
    inventory = (deployment("inventory", f"{k8s_build.REGISTRY}/inventory:v1", {"STOCK": from_config("stock", "STOCK")}, probe=True)
                 + "---\n" + service("inventory", 8000))
    W.ensure_namespace(state, "guest")
    W.add_toolbox(state, "guest")
    _project(state, {"inventory/app.py": _INVENTORY, "inventory/Dockerfile": F.PY_DOCKERFILE,
                     "storefront/app.py": _STOREFRONT_STUB, "k8s/inventory.yaml": inventory,
                     "k8s/stock.yaml": configmap("stock", {"STOCK": "lamp=14;desk=3;chair=0"})})
    _build(state, "inventory", "inventory")
    _apply(state, "k8s/stock.yaml", "k8s/inventory.yaml")


def _f_deployed(state):
    good, why = dep_healthy(state, NS, "storefront")
    if not good:
        return good, why
    svc = obj(state, "Service", NS, "storefront")
    return ok(svc is not None and svc["spec"].get("type") == "LoadBalancer",
              "customers reach the storefront from outside: Service storefront of type LoadBalancer, port 80")


def _f_answers(state):
    good, why = expect(state, "http://storefront/item?sku=lamp", "lamp: 14 in stock")
    if good:
        good, why = expect(state, "http://storefront/item?sku=sofa", "unknown item", 404)
    if not good:
        return good, why
    other = sandbox_copy(state, "stock", "STOCK", "stool=77")
    return expect(other, "http://storefront/item?sku=stool", "stool: 77 in stock")


def _f_locked(state):
    if not _f_answers(state)[0]:
        return False, "the storefront does not answer correctly yet"
    url = "http://inventory.default:8000/stock?sku=lamp"
    for ns in ("guest", NS):
        source = toolbox_pod(state, ns)
        if source is not None and request(state, url, pod=source)["ok"]:
            return False, f"pods in {ns} other than the storefront can still call inventory"
    return True, ""


register(
    "k8s-ai-build-networked-app",
    title="Build a Two-Service App: Storefront in Front of Inventory",
    ticket="inventory is running. Write the storefront described in storefront/app.py, containerise it, push it as "
           "registry.local:5000/storefront:v1 and deploy it with a Deployment and a LoadBalancer Service named storefront "
           "(port 80). Then make sure only the storefront's pods can call inventory.",
    setup=_setup_storefront,
    tasks=[
        ("deployed", "storefront runs behind a LoadBalancer", "Dockerfile, docker build and push, Deployment (label app: storefront) and Service.",
         _f_deployed),
        ("answers", "/item reports real stock and unknown items", "Lab Browser: http://<external-ip>/item?sku=lamp", _f_answers),
        ("locked", "Only the storefront can call inventory",
         "NetworkPolicy on app=inventory, ingress from podSelector app=storefront.", _f_locked),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "inventory", "the inventory service"),
                 lambda s: unchanged(s, "ConfigMap", NS, "stock", "the stock data")],
    limitations=[RUNS_CODE],
)
