"""Simulated AI workloads: a model server and a trainer whose outcome follows from the pod's manifest.

No model is loaded and nothing is trained. GPU memory, throughput and loss are estimates from a few declared numbers
(parameters, precision, batch, context, GPUs), and every log says so. The failures are the ones those choices cause:
out of memory, too few GPUs, an unknown model, workers that cannot find each other.
"""
from __future__ import annotations

import json
from typing import Any

from . import k8s_model as M
from . import k8s_simllm

SERVER_IMAGE = "models.local/llm-server:1.0"
TRAINER_IMAGE = "models.local/trainer:2.0"
TOOLS_IMAGE = "models.local/model-tools:1.0"
DATASET_IMAGE = "models.local/dataset-tools:1.0"
MLREGISTRY_IMAGE = "models.local/model-registry:1.0"
VECTORDB_IMAGE = "models.local/vectordb:1.0"
INDEXER_IMAGE = "models.local/indexer:1.0"
COLLECTOR_IMAGE = "models.local/trace-collector:1.0"
NOTEBOOK_IMAGE = "models.local/notebook:1.0"
GATED = ("medium-llm-13b", "large-llm-70b")   # the model hub asks for a token for these
STORAGE_MBPS = {"standard": 150, "fast-ssd": 1200, "nfs-rwx": 600}  # modelled read throughput of each StorageClass
NOTE = "[simulated] no model is loaded and no GPU is used: these figures are estimates from the manifest."
MODELS = {"tiny-llm-1b": 1.1e9, "code-llm-1b": 1.3e9, "small-llm-7b": 7e9, "medium-llm-13b": 13e9, "large-llm-70b": 70e9}
PRECISION = {"fp32": 4.0, "fp16": 2.0, "bf16": 2.0, "int8": 1.0, "int4": 0.5}
SPEEDUP = {"fp32": 0.6, "fp16": 1.0, "bf16": 1.0, "int8": 1.3, "int4": 1.6}
GPU_GIB = 79.0  # usable memory of one modelled 80 GB GPU
_GIB = 1024 ** 3


def register(state: dict) -> None:
    from . import k8s_world as W
    bins = W.PUBLIC_BINARIES + ["curl"]
    if "model-tools" in ((state.get("registry", {}).get("models.local") or {}).get("repos") or {}):
        return
    health = {"/": 200, "/health": 200, "/healthz": 200}
    for ref, program, workload, port in ((TOOLS_IMAGE, "prepare-model", "prepare", 0), (DATASET_IMAGE, "prepare-data", "dataset", 0),
                                         (INDEXER_IMAGE, "indexer", "index", 0), (NOTEBOOK_IMAGE, "jupyter-lab", "notebook", 0),
                                         (MLREGISTRY_IMAGE, "model-registry", "registry", 5000),
                                         (VECTORDB_IMAGE, "vectordb", "vectordb", 6333),
                                         (COLLECTOR_IMAGE, "otel-collector", "collector", 4318)):
        W.add_image(state, ref, W.imgdef(port, entrypoint=[program], binaries=bins + [program], workload=workload,
                                         endpoints=dict(health) if port else {}, mem_mb=64))
    W.add_image(state, SERVER_IMAGE, W.imgdef(8000, entrypoint=["llm-server"], binaries=bins + ["llm-server"], workload="serve",
                                              endpoints={"/": 200, "/health": 200, "/healthz": 200, "/v1/models": 200,
                                                         "/metrics": 200}, mem_mb=200))
    W.add_image(state, TRAINER_IMAGE, W.imgdef(0, entrypoint=["torchrun"], binaries=bins + ["torchrun"], workload="train",
                                               mem_mb=200))


def _number(env: dict, key: str, default: int) -> int:
    try:
        return max(0, int(str(env.get(key, "")).strip() or default))
    except ValueError:
        return default


def _oom(need: float, have: float) -> list[str]:
    return [f"torch.cuda.OutOfMemoryError: CUDA out of memory. This configuration needs about {need:.1f} GiB per GPU; "
            f"{have:.1f} GiB can be used."]


def _fail(log: list[str], code: int = 1, reason: str = "Error") -> dict:
    return {"fail": {"code": code, "reason": reason, "log": log + [NOTE], "message": ""}, "log": log + [NOTE], "procs": []}


def serving(env: dict, gpus: int, mem_limit: int) -> dict:
    """What the model server does with this configuration, on `gpus` GPUs (0: on the CPU)."""
    model = env.get("MODEL", "tiny-llm-1b")
    quant = env.get("QUANTIZATION", "fp16").lower()
    head = [f"llm-server: loading {model} ({quant})"]
    if model not in MODELS:
        return _fail(head + [f"OSError: model '{model}' is not in the model store. Available: {', '.join(MODELS)}"])
    if quant not in PRECISION:
        return _fail(head + [f"ValueError: QUANTIZATION={quant} is not supported ({', '.join(PRECISION)})"])
    batch = _number(env, "MAX_BATCH_SIZE", 8) or 1
    context = _number(env, "CONTEXT_LENGTH", 4096) or 1
    parallel = _number(env, "TENSOR_PARALLEL", max(1, gpus)) or 1
    params = MODELS[model]
    weights = params * PRECISION[quant] / _GIB
    cache = batch * context * 512 * 1024 * (params / 7e9) ** 0.5 / _GIB
    if not gpus:
        need = weights + 0.3
        if params > 2e9 or (mem_limit and mem_limit < need * _GIB):
            return _fail(head + [f"Killed: loading {model} on the CPU needs about {need:.1f} GiB of memory"], 137, "OOMKilled")
        per_gpu, tps, where = 0.0, 18.0, "CPU"
    else:
        if parallel > gpus:
            return _fail(head + [f"ValueError: TENSOR_PARALLEL={parallel} but only {gpus} GPU(s) are visible to this container"])
        per_gpu = (weights + cache) / parallel + 1.0
        if per_gpu > GPU_GIB:
            return _fail(head + _oom(per_gpu, GPU_GIB))
        tps = 2500.0 * parallel / (params / 7e9) * SPEEDUP[quant] * batch / (batch + 4)
        where = f"{parallel} GPU(s)"
    latency = batch * 256 / tps
    log = head + [f"weights {weights:.1f} GiB, KV cache {cache:.1f} GiB for batch {batch} x context {context}, on {where}",
                  f"estimated throughput {tps:.0f} tokens/s, {latency:.1f} s for a batch of 256-token answers", NOTE,
                  "Uvicorn running on http://0.0.0.0:8000"]
    procs = [{"mem": int(per_gpu * 1024), "util": 70} for _ in range(parallel if gpus else 0)]
    return {"fail": None, "log": log, "procs": procs, "tps": tps, "latency": latency, "per_gpu": per_gpu, "model": model}


def training(state: dict, pod: dict, c: dict, env: dict, gpus: int) -> dict:
    from . import k8s_net as N
    model = env.get("MODEL", "small-llm-7b")
    precision = env.get("PRECISION", "bf16").lower()
    batch = _number(env, "BATCH_SIZE", 8) or 1
    epochs = min(10, _number(env, "EPOCHS", 3) or 1)
    nproc = _number(env, "NPROC_PER_NODE", max(1, gpus)) or 1
    world = _number(env, "WORLD_SIZE", 1) or 1
    head = [f"torchrun: model={model} precision={precision} batch_size={batch} nproc_per_node={nproc} nodes={world}"]
    if model not in MODELS:
        return _fail(head + [f"OSError: model '{model}' is not in the model store. Available: {', '.join(MODELS)}"])
    if precision not in ("fp32", "fp16", "bf16"):
        return _fail(head + [f"ValueError: training supports PRECISION fp32, fp16 or bf16, not {precision}"])
    if not gpus:
        return _fail(head + ["RuntimeError: No CUDA GPUs are available"])
    if nproc > gpus:
        return _fail(head + [f"RuntimeError: CUDA error: invalid device ordinal. NPROC_PER_NODE={nproc} but the container was "
                             f"given {gpus} GPU(s)"])
    if world > 1:
        master = env.get("MASTER_ADDR", "")
        if not master:
            return _fail(head + ["ValueError: MASTER_ADDR is not set, so this node cannot join the process group"])
        known = N.cluster_dns_serving(state) and (N.resolve_service_name(state, master, M.ns_of(pod)) is not None
                                                  or N.resolve_pod_dns(state, master, M.ns_of(pod)) is not None)
        if not known:
            return _fail(head + [f"torch.distributed.DistNetworkError: failed to resolve the store host '{master}:29500' "
                                 "(no Service or pod has that name)"])
        owner = next(iter(pod["metadata"].get("ownerReferences") or []), {})
        job = M.get(state, "Job", M.ns_of(pod), owner.get("name", "")) if owner.get("kind") == "Job" else None
        workers = int(((job or {}).get("spec") or {}).get("parallelism", 1))
        if workers < world:
            return _fail(head + [f"torch.distributed.DistStoreError: Timed out after 600s waiting for clients. {workers}/{world} "
                                 "nodes joined the NCCL process group"])
    params = MODELS[model]
    weights = params * PRECISION[precision] / _GIB
    checkpointing = env.get("GRADIENT_CHECKPOINTING", "0").lower() in ("1", "true", "yes")
    activations = batch * 2048 * 2 * 1024 * 1024 * (params / 7e9) ** 0.5 / _GIB / (4 if checkpointing else 1)
    per_gpu = weights * 3.5 + activations + 1.0  # weights, gradients and optimizer state on every GPU (data parallel)
    if per_gpu > GPU_GIB:
        return _fail(head + _oom(per_gpu, GPU_GIB))
    ranks = nproc * world
    rate = 900.0 * ranks * batch / (batch + 4) / (params / 7e9) * (0.75 if checkpointing else 1.0)
    busy, data_log = 1.0, []
    if env.get("DATASET"):
        fed = _dataset_feed(state, pod, c, env, nproc, world)
        if isinstance(fed, str):
            return _fail(head + [fed])
        busy, data_log = fed
        rate *= busy
    log = head + data_log + [f"NCCL version 2.x: {ranks} rank(s) initialised",
                             f"estimated GPU memory {per_gpu:.1f} GiB per GPU, {rate:.0f} samples/s"]
    for epoch in range(1, epochs + 1):
        log.append(f"epoch {epoch}/{epochs}  loss {2.9 * 0.72 ** epoch + 0.11:.3f}  samples/s {rate:.0f}")
    mounts = [vm.get("mountPath", "").rstrip("/") for vm in c.get("volumeMounts") or []]
    claims = {v["name"] for v in pod["spec"].get("volumes") or [] if v.get("persistentVolumeClaim")}
    durable = any(vm.get("mountPath", "").rstrip("/") == "/checkpoints" and vm.get("name") in claims
                  for vm in c.get("volumeMounts") or [])
    if durable:
        log.append(f"checkpoint saved to /checkpoints/{model}/epoch-{epochs} (persistent volume)")
    else:
        where = "a volume that is not persistent" if "/checkpoints" in mounts else "the container filesystem"
        log.append(f"WARNING checkpoint written to {where}: it is lost when the pod is gone")
    log.append(NOTE)
    return {"fail": None, "log": log, "procs": [{"mem": int(per_gpu * 1024), "util": int(95 * busy)} for _ in range(nproc)]}


# --------------------------------------------------------------------------- volumes

def _claim_at(state: dict, pod: dict, c: dict, path: str) -> tuple[dict | None, str, str]:
    """(bound PersistentVolumeClaim mounted over `path`, "ns/claim", path below the mount), or (None, "", "")."""
    volumes = {v["name"]: v for v in pod["spec"].get("volumes") or []}
    path = path.rstrip("/")
    for vm in sorted(c.get("volumeMounts") or [], key=lambda m: -len(str(m.get("mountPath", "")))):
        mount = str(vm.get("mountPath", "")).rstrip("/")
        if path != mount and not path.startswith(mount + "/"):
            continue
        claim = ((volumes.get(vm.get("name")) or {}).get("persistentVolumeClaim") or {}).get("claimName")
        pvc = M.get(state, "PersistentVolumeClaim", M.ns_of(pod), claim or "")
        if pvc is None:
            return None, "", ""
        return pvc, f"{M.ns_of(pod)}/{claim}/{pvc['metadata']['uid']}", path[len(mount):].strip("/")
    return None, "", ""


def _capacity_gib(pvc: dict) -> float:
    return M.parse_mem(((pvc["spec"].get("resources") or {}).get("requests") or {}).get("storage")) / _GIB


def _done(log: list[str]) -> dict:
    return {"fail": None, "log": log + [NOTE], "procs": []}


def prepare(state: dict, pod: dict, c: dict, env: dict) -> dict:
    """Download a model from the hub, convert it and write it where OUTPUT says. No file is really fetched."""
    model = env.get("SOURCE", "").rstrip("/").rsplit("/", 1)[-1]
    fmt = env.get("FORMAT", "safetensors").lower()
    quant = env.get("QUANTIZATION", "fp16").lower()
    out = env.get("OUTPUT", "/tmp/model")
    head = [f"prepare-model: source={env.get('SOURCE', '')} format={fmt} quantization={quant} output={out}"]
    if not env.get("SOURCE", "").startswith("hub://") or model not in MODELS:
        return _fail(head + [f"RepositoryNotFoundError: SOURCE must be hub://<org>/<model>, one of: {', '.join(MODELS)}"])
    if model in GATED and env.get("HUB_TOKEN", "") != state.get("hub_token", ""):
        return _fail(head + [f"GatedRepoError: 401 Client Error: access to model {model} is restricted. Set HUB_TOKEN to a token "
                             "that has been granted access."])
    if fmt not in ("safetensors", "gguf", "pytorch") or quant not in PRECISION:
        return _fail(head + [f"ValueError: FORMAT is safetensors, gguf or pytorch and QUANTIZATION is one of {', '.join(PRECISION)}"])
    size = MODELS[model] * PRECISION[quant] / _GIB
    pvc, key, rel = _claim_at(state, pod, c, out)
    lines = head + [f"downloaded {model}", f"converted to {fmt} ({quant}), {size:.1f} GiB"]
    if pvc is None:
        return _done(lines + [f"WARNING {out} is not on a persistent volume: the model is lost when this pod is gone"])
    if size > _capacity_gib(pvc):
        return _fail(lines + [f"OSError: [Errno 28] No space left on device: {size:.1f} GiB needed, the volume holds "
                              f"{_capacity_gib(pvc):.0f} GiB"])
    state.setdefault("model_store", {}).setdefault(key, {})[rel] = {"model": model, "format": fmt, "quant": quant}
    return _done(lines + [f"saved to {out} (persistent volume)"])


def dataset(state: dict, pod: dict, c: dict, env: dict) -> dict:
    name = env.get("SOURCE", "").rstrip("/").rsplit("/", 1)[-1]
    out = env.get("OUTPUT", "/tmp/data")
    head = [f"prepare-data: source={env.get('SOURCE', '')} output={out}"]
    if not env.get("SOURCE", "").startswith("hub://datasets/") or not name:
        return _fail(head + ["ValueError: SOURCE must be hub://datasets/<name>"])
    pvc, key, rel = _claim_at(state, pod, c, out)
    lines = head + [f"downloaded and tokenised {name}: 40 GiB in 160 shards"]
    if pvc is None:
        return _done(lines + [f"WARNING {out} is not on a persistent volume: other pods cannot read it"])
    if _capacity_gib(pvc) < 40:
        return _fail(lines + ["OSError: [Errno 28] No space left on device"])
    state.setdefault("datasets", {}).setdefault(key, {})[rel] = {"name": name}
    return _done(lines + [f"saved to {out} (persistent volume)"])


def _dataset_feed(state: dict, pod: dict, c: dict, env: dict, nproc: int, world: int):
    """An error string, or (share of the time the GPUs have data, log lines)."""
    path = env["DATASET"]
    pvc, key, rel = _claim_at(state, pod, c, path)
    if pvc is None or rel not in (state.get("datasets") or {}).get(key, {}):
        return f"FileNotFoundError: no dataset at {path} (is the claim that holds it mounted there, and was it prepared?)"
    modes = set(pvc["spec"].get("accessModes") or [])
    if world > 1 and not modes & {"ReadWriteMany", "ReadOnlyMany"}:
        return (f"Multi-Attach error for volume of claim {M.name_of(pvc)}: it is {', '.join(sorted(modes))}, and the second "
                "node cannot mount it")
    workers = _number(env, "DATA_LOADER_WORKERS", 1) or 1
    cls = pvc["spec"].get("storageClassName") or "standard"
    disk = STORAGE_MBPS.get(cls, 150)
    feed, need = min(disk, workers * 100), nproc * 150
    busy = min(1.0, feed / need)
    return busy, [f"data loader: {workers} worker(s) read {feed} MB/s (class {cls} gives up to {disk} MB/s); "
                  f"{nproc} GPU(s) on this node consume {need} MB/s",
                  f"data loader keeps the GPUs {busy * 100:.0f}% busy"]


# --------------------------------------------------------------------------- serving a prepared or registered model

def _pod_behind(state: dict, pod: dict, url: str, workload: str) -> dict | None:
    """The pod of the `workload` service at `url`, if this pod can reach it."""
    from . import k8s_ctl as C
    from . import k8s_net as N
    host = url.split("://", 1)[-1].split("/")[0].split(":")[0]
    svc = N.resolve_service_name(state, host, M.ns_of(pod))
    if svc is None:
        return None
    was = state.get("_probe")
    state["_probe"] = True
    try:
        res = N.http_request(state, pod, url.rstrip("/") + "/healthz")
    finally:
        if not was:
            state.pop("_probe", None)
    if not res["ok"] or res["status"] != 200:
        return None
    for e in C.service_endpoints(state, svc):
        if e.get("pod") is not None and e["ready"] and N._image_def(state, e["pod"]).get("workload") == workload:
            return e["pod"]
    return None


def _resolve_model(state: dict, pod: dict, c: dict, env: dict) -> tuple[dict, str, str]:
    """(environment with MODEL filled in, name the server reports, error line)."""
    if env.get("MODEL_PATH"):
        path = env["MODEL_PATH"]
        pvc, key, rel = _claim_at(state, pod, c, path)
        art = (state.get("model_store") or {}).get(key, {}).get(rel) if pvc is not None else None
        if art is None:
            return env, "", f"OSError: {path} does not contain a model (mount the claim it was saved on and prepare it first)"
        if art["format"] != "safetensors":
            return env, "", f"ValueError: llm-server loads safetensors; {path} holds a {art['format']} model"
        return {**env, "MODEL": art["model"], "QUANTIZATION": art["quant"]}, art["model"], ""
    if env.get("MODEL_URI"):
        uri = env["MODEL_URI"]
        url = env.get("REGISTRY_URL", "")
        if not url or _pod_behind(state, pod, url, "registry") is None:
            return env, "", f"ConnectionError: cannot reach the model registry at REGISTRY_URL={url or '(not set)'}"
        name, _, alias = uri.removeprefix("models:/").partition("@")
        entry = (state.get("model_registry") or {}).get(name)
        version = str((entry or {}).get("aliases", {}).get(alias, ""))
        if not entry or version not in entry["versions"]:
            return env, "", f"MlflowException: no model version for {uri}"
        art = entry["versions"][version]
        return {**env, "MODEL": art["model"], "QUANTIZATION": art["quant"]}, f"{name}/{version}", ""
    return env, "", ""


def served(state: dict, pod: dict) -> dict:
    """What the server in `pod` does now. A model taken from a volume or the registry was fixed when the pod started."""
    from . import k8s_ctl as C
    c = pod["spec"]["containers"][0]
    env = pod.get("_serving_env")
    if env is None:
        env = {}
        C._env_value(state, M.ns_of(pod), c, env)
    limit = M.parse_mem(((c.get("resources") or {}).get("limits") or {}).get("memory")) or 0
    info = serving(env, len(pod["metadata"].get("_devices") or []), limit)
    info["model"] = pod.get("_served_name") or env.get("MODEL", "tiny-llm-1b")
    return info


# --------------------------------------------------------------------------- vector database

def _store_key(state: dict, pod: dict) -> str:
    pvc, key, _ = _claim_at(state, pod, pod["spec"]["containers"][0], "/data")
    return f"pvc:{key}" if pvc is not None else f"pod:{M.ns_of(pod)}/{M.name_of(pod)}/{pod['metadata'].get('uid')}"


def collections(state: dict, pod: dict) -> dict:
    return (state.get("vector_store") or {}).get(_store_key(state, pod), {})


def index(state: dict, pod: dict, c: dict, env: dict) -> dict:
    from . import k8s_ctl as C
    url, name = env.get("VECTORDB_URL", ""), env.get("COLLECTION", "docs")
    folder, model = env.get("DOCS_DIR", "/docs").rstrip("/"), env.get("EMBED_MODEL", "embed-small")
    head = [f"indexer: collection={name} embed_model={model} docs={folder}"]
    if model not in k8s_simllm.EMBED_MODELS:
        return _fail(head + [f"ValueError: EMBED_MODEL is one of {', '.join(k8s_simllm.EMBED_MODELS)}"])
    db = _pod_behind(state, pod, url, "vectordb")
    if db is None:
        return _fail(head + [f"ConnectionError: cannot reach the vector database at VECTORDB_URL={url or '(not set)'}"])
    files = {p: t for p, t in C.mounted_files(state, pod, c).items() if p.startswith(folder + "/") and not p.endswith("/")}
    if not files:
        return _fail(head + [f"FileNotFoundError: no documents in {folder}"])
    points = []
    for path, text in sorted(files.items()):
        for part in (x.strip() for x in str(text).split("\n\n")):
            if part:
                points.append({"id": len(points) + 1, "text": part, "source": path.rsplit("/", 1)[-1]})
    store = state.setdefault("vector_store", {}).setdefault(_store_key(state, db), {})
    store[name] = {"dim": k8s_simllm.EMBED_MODELS[model], "embed_model": model, "points": points}
    return _done(head + [f"upserted {len(points)} chunks of {len(files)} document(s), vector size "
                         f"{k8s_simllm.EMBED_MODELS[model]}"])


# --------------------------------------------------------------------------- request tracing

def _span_seq(state: dict) -> str:
    if "_trace_sink" in state:
        return f"probe-{len(state['_trace_sink'])}"
    state["span_seq"] = int(state.get("span_seq", 0)) + 1
    return str(state["span_seq"])


def start_span(state: dict, pod: dict, env: dict, headers: dict, logged: bool) -> dict | None:
    """The span of an instrumented application (one with OTEL_EXPORTER_OTLP_ENDPOINT) for one request."""
    endpoint = env.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    if not endpoint or not (logged or "_trace_sink" in state):
        return None
    if _pod_behind(state, pod, endpoint, "collector") is None:
        return None
    parts = headers.get("traceparent", "").split("-")
    seed = f"{M.name_of(pod)}-{_span_seq(state)}"
    trace_id = parts[1] if len(parts) == 4 else M.det_hash("trace-" + seed, 32)
    span_id = M.det_hash("span-" + seed, 16)
    return {"trace_id": trace_id, "span_id": span_id, "parent_id": parts[2] if len(parts) == 4 else "",
            "service": env.get("OTEL_SERVICE_NAME") or M.labels_of(pod).get("app") or M.name_of(pod),
            "traceparent": f"00-{trace_id}-{span_id}-01"}


def finish_span(state: dict, span: dict, name: str, result: dict, backends: dict) -> None:
    sink = state["_trace_sink"] if "_trace_sink" in state else state.setdefault("traces", [])
    total = 5 + sum(x["duration_ms"] for x in sink if x["parent_id"] == span["span_id"])  # applications it called
    for call in result.get("calls") or []:
        entry = backends.get(call["backend"]) or {}
        if entry.get("app") or not entry.get("pod"):
            continue
        target = M.get(state, "Pod", *entry["pod"])
        if target is None:
            continue
        if "vectordb" in entry:
            took = 4 + sum(len(col["points"]) for col in entry["vectordb"].values()) // 2
            service = "vectordb"
        else:
            info = served(state, target)
            took, service = int(info.get("latency", 1) * 1000), M.labels_of(target).get("app") or "llm"
        total += took
        parts = str(call.get("traceparent", "")).split("-")
        seq = _span_seq(state)
        joined = len(parts) == 4
        sink.append({"trace_id": parts[1] if joined else M.det_hash(f"orphan-{seq}", 32),
                     "span_id": M.det_hash(f"model-{seq}", 16), "parent_id": parts[2] if joined else "",
                     "service": service, "name": call["line"].rsplit(" ", 1)[0], "duration_ms": took})
    sink.append({k: span[k] for k in ("trace_id", "span_id", "parent_id", "service")} | {"name": name, "duration_ms": total})
    del sink[:-200]


def _traces(state: dict) -> list[dict]:
    grouped: dict[str, list] = {}
    for span in state.get("traces") or []:
        grouped.setdefault(span["trace_id"], []).append(span)
    return [{"trace_id": k, "spans": v} for k, v in list(grouped.items())[-20:]]


def outcome(state: dict, pod: dict, c: dict, defn: dict, env: dict) -> dict:
    """{"fail": failed exit or None, "log": lines, "procs": GPU use} for a container of a workload image."""
    gpus = len(pod["metadata"].get("_devices") or [])
    workload = defn.get("workload")
    if workload == "serve":
        limit = M.parse_mem(((c.get("resources") or {}).get("limits") or {}).get("memory")) or 0
        resolved, name, error = _resolve_model(state, pod, c, env)
        if error:
            result = _fail(["llm-server: starting", error])
        else:
            result = serving(resolved, gpus, limit)
            if name and not result["fail"]:
                pod["_serving_env"], pod["_served_name"] = resolved, name
                result["log"] = [f"llm-server: serving {name}"] + result["log"]
    elif workload == "train":
        result = training(state, pod, c, env, gpus)
    elif workload == "prepare":
        result = prepare(state, pod, c, env)
    elif workload == "dataset":
        result = dataset(state, pod, c, env)
    elif workload == "index":
        result = index(state, pod, c, env)
    elif workload == "notebook":
        result = _done(["jupyter-lab is running; no kernel is executing anything"])
        result["procs"] = [{"mem": 1200, "util": 0} for _ in range(gpus)]
    else:
        result = _done([f"{workload} listening on :{defn.get('listen')}"])
    pod["_gpu_procs"] = result["procs"]
    return result


def server_response(state: dict, pod: dict, path: str, method: str) -> dict:
    """A model server, registry, vector database or trace collector pod answering curl or the Lab Browser."""
    from . import k8s_net as N
    if state.get("_probe"):
        return N._result(True, status=200, body="ok")
    extra: dict[str, Any] = state.get("_request") or {}
    method = extra.get("method") or method
    sent = str(extra.get("body") or "")
    workload = N._image_def(state, pod).get("workload")
    status, content_type, body = 404, "application/json", '{"error": "not found"}'
    if workload == "serve":
        info = served(state, pod)
        if info["fail"]:
            return N._result(False, err=f"Failed to connect to {M.name_of(pod)}: Connection refused", errno=7)
        if path == "/v1/chat/completions":
            if method != "POST":
                status, body = 405, '{"error": "use POST"}'
            else:
                status, answer = k8s_simllm.completion(sent, info["model"])
                body = json.dumps(answer)
        elif path in ("/", "/health", "/healthz"):
            status, content_type = 200, "text/plain"
            body = f"llm-server serving {info['model']}\nPOST /v1/chat/completions\n{k8s_simllm.MODEL_NOTE}\n"
        elif path == "/v1/models":
            status, body = 200, json.dumps({"data": [{"id": info["model"]}]})
        elif path == "/metrics":
            status, content_type = 200, "text/plain"
            body = (f"# {NOTE}\nllm_tokens_per_second_capacity {info['tps']:.0f}\nllm_tokens_per_second {info['tps']:.0f}\n"
                    f"llm_batch_latency_seconds {info['latency']:.2f}\nllm_gpu_memory_used_gib {info['per_gpu']:.1f}\n")
    elif path in ("/healthz", "/health"):
        status, content_type, body = 200, "text/plain", "ok\n"
    elif workload == "registry":
        status, answer = registry_api(state, method, path, sent)
        body = json.dumps(answer, indent=1)
    elif workload == "vectordb":
        status, answer = k8s_simllm.vector_api(collections(state, pod), method, path, sent)
        body = json.dumps(answer)
    elif workload == "collector" and path == "/api/traces":
        status, body = 200, json.dumps({"traces": _traces(state), "note": NOTE}, indent=1)
    if extra.get("log"):
        from . import k8s_apprun
        k8s_apprun.add_log(pod, [f"{method} {path} {status}"])
    out = N._result(True, status=status, body=body)
    out["content_type"] = content_type
    return out


def registry_api(state: dict, method: str, path: str, body: str) -> tuple[int, dict]:
    models = state.get("model_registry") or {}
    parts = [x for x in path.split("/") if x]
    if parts[:2] != ["api", "models"]:
        return 404, {"error": "not found"}
    if len(parts) == 2:
        return 200, {"models": sorted(models)}
    entry = models.get(parts[2])
    if entry is None:
        return 404, {"error": f"no registered model {parts[2]}"}
    if method == "GET" and len(parts) == 3:
        return 200, {"name": parts[2], **entry}
    try:
        data = json.loads(body or "{}")
    except ValueError:
        return 400, {"error": "the body is not JSON"}
    if method == "POST" and parts[3:] == ["aliases"]:
        version = str(data.get("version", ""))
        if version not in entry["versions"] or not data.get("alias"):
            return 400, {"error": "send {\"alias\": name, \"version\": an existing version}"}
        entry["aliases"][str(data["alias"])] = int(version)
        return 200, {"name": parts[2], "aliases": entry["aliases"]}
    if method == "POST" and len(parts) == 6 and parts[3] == "versions" and parts[5] == "stage" and parts[4] in entry["versions"]:
        if data.get("stage") not in ("None", "Staging", "Production", "Archived"):
            return 400, {"error": "stage is None, Staging, Production or Archived"}
        entry["versions"][parts[4]]["stage"] = data["stage"]
        return 200, {"version": parts[4], **entry["versions"][parts[4]]}
    return 404, {"error": "not found"}
