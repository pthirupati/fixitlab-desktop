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
NOTE = "[simulated] no model is loaded and no GPU is used: these figures are estimates from the manifest."
MODELS = {"tiny-llm-1b": 1.1e9, "small-llm-7b": 7e9, "medium-llm-13b": 13e9, "large-llm-70b": 70e9}
PRECISION = {"fp32": 4.0, "fp16": 2.0, "bf16": 2.0, "int8": 1.0, "int4": 0.5}
SPEEDUP = {"fp32": 0.6, "fp16": 1.0, "bf16": 1.0, "int8": 1.3, "int4": 1.6}
GPU_GIB = 79.0  # usable memory of one modelled 80 GB GPU
_GIB = 1024 ** 3


def register(state: dict) -> None:
    from . import k8s_world as W
    if "models.local" in state.get("registry", {}):
        return
    bins = W.PUBLIC_BINARIES + ["curl"]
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
    log = head + [f"NCCL version 2.x: {ranks} rank(s) initialised",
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
    return {"fail": None, "log": log, "procs": [{"mem": int(per_gpu * 1024), "util": 95} for _ in range(nproc)]}


def outcome(state: dict, pod: dict, c: dict, defn: dict, env: dict) -> dict:
    """{"fail": failed exit or None, "log": lines, "procs": GPU use} for a container of a workload image."""
    gpus = len(pod["metadata"].get("_devices") or [])
    if defn.get("workload") == "serve":
        limit = M.parse_mem(((c.get("resources") or {}).get("limits") or {}).get("memory")) or 0
        result = serving(env, gpus, limit)
    else:
        result = training(state, pod, c, env, gpus)
    pod["_gpu_procs"] = result["procs"]
    return result


def server_response(state: dict, pod: dict, path: str, method: str) -> dict:
    """The model server pod answering curl or the Lab Browser."""
    from . import k8s_ctl as C
    from . import k8s_net as N
    c = pod["spec"]["containers"][0]
    env: dict[str, str] = {}
    C._env_value(state, M.ns_of(pod), c, env)
    extra: dict[str, Any] = state.get("_request") or {}
    method = extra.get("method") or method
    info = serving(env, len(pod["metadata"].get("_devices") or []),
                   M.parse_mem(((c.get("resources") or {}).get("limits") or {}).get("memory")) or 0)
    if info["fail"]:
        return N._result(False, err=f"Failed to connect to {M.name_of(pod)}: Connection refused", errno=7)
    status, content_type, body = 404, "application/json", '{"error": "not found"}'
    if path == "/v1/chat/completions":
        if method != "POST":
            status, body = 405, '{"error": "use POST"}'
        else:
            status, answer = k8s_simllm.completion(str(extra.get("body") or ""))
            body = json.dumps(answer)
    elif path in ("/", "/health", "/healthz"):
        status, content_type = 200, "text/plain"
        body = f"llm-server serving {info['model']}\nPOST /v1/chat/completions\n{k8s_simllm.MODEL_NOTE}\n"
    elif path == "/v1/models":
        status, body = 200, json.dumps({"data": [{"id": info["model"]}]})
    elif path == "/metrics":
        status, content_type = 200, "text/plain"
        body = (f"# {NOTE}\nllm_tokens_per_second {info['tps']:.0f}\nllm_batch_latency_seconds {info['latency']:.2f}\n"
                f"llm_gpu_memory_used_gib {info['per_gpu']:.1f}\n")
    if extra.get("log"):
        from . import k8s_apprun
        k8s_apprun.add_log(pod, [f"{method} {path} {status}"])
    out = N._result(True, status=status, body=body)
    out["content_type"] = content_type
    return out
