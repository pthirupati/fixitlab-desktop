"""Deterministic model of LLM inference servers (vLLM, Triton) on the GPU node.

The engine-start checks reproduce vLLM's documented error messages for the failures the labs teach (max seq len larger than
the KV cache, attention heads not divisible by the tensor-parallel size, quantization mismatch, local-path problems, less free
GPU memory than `--gpu-memory-utilization` asks for). The memory arithmetic is the standard one (weights + activation peak +
KV cache = utilization x VRAM; KV bytes per token = 2 x layers x KV heads x head dim x bytes). The activation peak, load
time and benchmark figures are MODELLED constants, not measurements of a real server. Log lines are written in vLLM's style
but are produced here, not captured from a running vLLM.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import gpu_model as M

GIB = 1024 ** 3
# name -> params(B), layers, heads, kv_heads, head_dim, max_pos
MODELS = {
    "meta-llama/Llama-3.1-8B-Instruct": dict(params=8.03, layers=32, heads=32, kv=8, hd=128, max_pos=131072),
    "meta-llama/Llama-3.1-70B-Instruct": dict(params=70.55, layers=80, heads=64, kv=8, hd=128, max_pos=131072),
    "mistralai/Mistral-7B-Instruct-v0.3": dict(params=7.25, layers=32, heads=32, kv=8, hd=128, max_pos=32768),
}
BYTES = {"float16": 2, "bfloat16": 2, "auto": 2, "float32": 4}
QBITS = {"awq": 4.25, "gptq": 4.25, "fp8": 8.0}
DISK_GIBPS = 1.2


@dataclass
class VllmCfg:
    model: str = ""
    tp: int = 1
    max_model_len: int | None = None
    max_num_seqs: int = 256
    util: float = 0.90
    quant: str | None = None
    dtype: str = "auto"
    kv_dtype: str = "auto"
    enforce_eager: bool = False
    max_batched: int = 8192
    port: int = 8000
    host: str = "0.0.0.0"
    served_name: str = ""
    visible: list[int] = field(default_factory=list)
    user: str = "root"
    hf_token: bool = False
    api_key: str = ""


def parse_vllm_args(argv: list[str]) -> tuple[VllmCfg, str | None]:
    c = VllmCfg()
    a = list(argv)
    if a[:1] == ["serve"]:
        a = a[1:]
    rest: list[str] = []
    i = 0
    while i < len(a):
        t = a[i]
        key, eq, val = t.partition("=")
        if key.startswith("--"):
            if not eq and i + 1 < len(a) and not a[i + 1].startswith("--"):
                val, i = a[i + 1], i + 1
            elif not eq:
                val = ""
            try:
                if key in ("--tensor-parallel-size", "-tp"):
                    c.tp = int(val)
                elif key == "--max-model-len":
                    c.max_model_len = int(val)
                elif key == "--max-num-seqs":
                    c.max_num_seqs = int(val)
                elif key == "--gpu-memory-utilization":
                    c.util = float(val)
                elif key == "--quantization" or key == "-q":
                    c.quant = val or None
                elif key == "--dtype":
                    c.dtype = val
                elif key == "--kv-cache-dtype":
                    c.kv_dtype = val
                elif key == "--enforce-eager":
                    c.enforce_eager = True
                elif key == "--max-num-batched-tokens":
                    c.max_batched = int(val)
                elif key == "--port":
                    c.port = int(val)
                elif key == "--host":
                    c.host = val
                elif key == "--served-model-name":
                    c.served_name = val
                elif key == "--model":
                    c.model = val
                elif key == "--api-key":
                    c.api_key = val
            except ValueError:
                return c, f"vllm: error: argument {key}: invalid value: '{val}'"
        elif t == "-tp" and i + 1 < len(a):
            try:
                c.tp = int(a[i + 1])
            except ValueError:
                return c, f"vllm: error: argument -tp: invalid int value: '{a[i + 1]}'"
            i += 1
        else:
            rest.append(t)
        i += 1
    if not c.model and rest:
        c.model = rest[0]
    if not c.model:
        return c, "vllm: error: the following arguments are required: model_tag"
    return c, None


def can_read(S: dict, path: str, user: str, want_exec: bool = False) -> bool:
    """Unix permission check for `user` on a file or directory in the VFS."""
    if user in ("root", "0"):
        return True
    node = S["fs"].get(path)
    if node is None:
        mode = S.get("dirmode", {}).get(path, "0755")
        owner = S.get("dirown", {}).get(path, "root:root")
    else:
        mode, owner = node["m"], node["o"]
    u = owner.split(":")[0]
    v = int(mode, 8)
    shift = 6 if u == user else 0
    bit = 1 if want_exec else 4
    return bool((v >> shift) & bit)


def model_dir_error(S: dict, path: str, user: str) -> str | None:
    chain = ["/"]
    parts = [p for p in path.split("/") if p]
    for k in range(len(parts)):
        chain.append("/" + "/".join(parts[:k + 1]))
    for d in chain:
        if not can_read(S, d, user, want_exec=True) and d != "/":
            return f"PermissionError: [Errno 13] Permission denied: '{path}/config.json'"
    return None


def evaluate_vllm(S: dict, c: VllmCfg) -> dict:
    """Start a vLLM engine in the model. Returns {ok, logs, ...}; logs end with the traceback line on failure."""
    log = ["INFO 10-26 14:11:02 api_server.py:495] vLLM API server version 0.6.3",
           f"INFO 10-26 14:11:02 api_server.py:496] args: model='{c.model}', tensor_parallel_size={c.tp}, "
           f"gpu_memory_utilization={c.util}, max_num_seqs={c.max_num_seqs}, quantization={c.quant}"]
    fail = lambda msg, extra=None: {"ok": False, "logs": log + (extra or []) + [msg]}  # noqa: E731
    cfg_json, name = None, c.model
    if c.model.startswith("/"):
        err = model_dir_error(S, c.model, c.user)
        if err:
            return fail(err)
        d = S["fs"].get(c.model + "/config.json")
        if d is None:
            if any(k.startswith(c.model.rstrip("/") + "/") for k in S["fs"]) or c.model in S["dirs"]:
                return fail(f"OSError: {c.model} does not appear to have a file named config.json. Checkout 'https://huggingface.co/{c.model}/tree/None' for available files.")
            return fail(f"OSError: Incorrect path_or_model_id: '{c.model}'. Please provide either the path to a local folder or the repo_id of a model on the Hub.")
        if not can_read(S, c.model + "/config.json", c.user):
            return fail(f"PermissionError: [Errno 13] Permission denied: '{c.model}/config.json'")
        try:
            cfg_json = json.loads(d["c"])
        except ValueError:
            return fail(f"OSError: It looks like the config file at '{c.model}/config.json' is not a valid JSON file.")
        name = cfg_json.get("_name_or_path", "")
        shards = [k for k in S["fs"] if k.startswith(c.model.rstrip("/") + "/") and k.endswith(".safetensors")]
        for k in shards:
            if not can_read(S, k, c.user):
                return fail(f"PermissionError: [Errno 13] Permission denied: '{k}'")
        if not shards:
            return fail(f"RuntimeError: Cannot find any model weights with `{c.model}`")
    else:
        if not c.hf_token:
            return fail("huggingface_hub.errors.GatedRepoError: 401 Client Error. Cannot access gated repo for url "
                        f"https://huggingface.co/{c.model}/resolve/main/config.json. Access to model {c.model} is restricted. "
                        "You must have access to it and be authenticated to access it. Please log in.")
    spec = MODELS.get(name)
    if spec is None:
        return fail(f"ValueError: Model architecture for '{name or c.model}' is not supported by this lab environment")
    qcfg = (cfg_json or {}).get("quantization_config", {}) or {}
    ck_quant = qcfg.get("quant_method")
    quant = c.quant or ck_quant
    if c.quant and ck_quant and c.quant != ck_quant:
        return fail(f"ValueError: Quantization method specified in the model config ({ck_quant}) does not match the quantization method specified in the `quantization` argument ({c.quant}).")
    if c.quant in ("awq", "gptq") and not ck_quant:
        return fail(f"ValueError: Cannot find the config file for {c.quant}")
    mlen = c.max_model_len or spec["max_pos"]
    if c.max_model_len and c.max_model_len > spec["max_pos"]:
        return fail(f"ValueError: User-specified max_model_len ({c.max_model_len}) is greater than the derived max_model_len (max_position_embeddings={spec['max_pos']}).")
    if spec["heads"] % c.tp:
        return fail(f"ValueError: Total number of attention heads ({spec['heads']}) must be divisible by tensor parallel size ({c.tp}).")
    vis = c.visible or list(range(len(S["gpus"])))
    if c.tp > len(vis):
        return fail(f"ValueError: Tensor parallel size ({c.tp}) is bigger than the number of available GPUs ({len(vis)}).")
    use = vis[:c.tp]
    g0 = S["gpus"][use[0]]
    total_gib = M.sku_of(g0)["mem"] / 1024
    others = max(sum(p["mem"] for p in M.gpu_procs(S, i) if not p.get("serving")) for i in use) / 1024
    free_gib = total_gib - others - 0.4
    if free_gib < c.util * total_gib - 0.01:
        return fail(f"ValueError: Free memory on device ({free_gib:.2f}/{total_gib:.2f} GiB) on startup is less than desired GPU memory utilization ({c.util}, {c.util * total_gib:.2f} GiB). Decrease GPU memory utilization or reduce GPU memory used by other processes.")
    bits = QBITS.get(quant or "", 16 if c.dtype != "float32" else 32)
    weights_gib = spec["params"] * 1e9 * bits / 8 / GIB / c.tp
    act = 1.0 + c.max_batched * 0.00035
    log.append(f"INFO 10-26 14:11:09 model_runner.py:1056] Loading model weights took {weights_gib:.4f} GB")
    if weights_gib + act > total_gib - others - 0.4 or c.util > 0.97:
        need = (weights_gib + act) * 1024
        return fail(f"torch.OutOfMemoryError: CUDA out of memory. Tried to allocate {max(448.0, need * 0.02):.2f} MiB. GPU {use[0]} has a total capacity of {total_gib:.2f} GiB of which {max(0.3, free_gib - weights_gib):.2f} GiB is free.")
    budget_gib = c.util * total_gib - weights_gib - act
    if budget_gib <= 0:
        return fail("ValueError: No available memory for the cache blocks. Try increasing `gpu_memory_utilization` when initializing the engine.")
    kvb = 1 if c.kv_dtype.startswith("fp8") else BYTES.get(c.dtype, 2)
    per_tok = 2 * spec["layers"] * max(1, spec["kv"] // c.tp) * spec["hd"] * kvb
    kv_tokens = int(budget_gib * GIB / per_tok)
    log.append(f"INFO 10-26 14:11:31 worker.py:232] Memory profiling results: weights={weights_gib:.2f} GiB, peak activation={act:.2f} GiB, KV cache={budget_gib:.2f} GiB")
    if mlen > kv_tokens:
        return fail(f"ValueError: The model's max seq len ({mlen}) is larger than the maximum number of tokens that can be stored in KV cache ({kv_tokens}). Try increasing `gpu_memory_utilization` or decreasing `max_model_len` when initializing the engine.")
    load_s = int(weights_gib * c.tp / DISK_GIBPS + 35 + (0 if c.enforce_eager else 20))
    log += [f"INFO 10-26 14:11:33 gpu_executor.py:113] # GPU blocks: {kv_tokens // 16}, # CPU blocks: 2048",
            f"INFO 10-26 14:11:33 gpu_executor.py:117] Maximum concurrency for {mlen} tokens per request: {kv_tokens / mlen:.2f}x",
            f"INFO 10-26 14:11:{load_s % 60:02d} api_server.py:559] Starting vLLM API server on http://{c.host}:{c.port}"]
    return {"ok": True, "logs": log, "kv_tokens": kv_tokens, "weights_gib": weights_gib, "use": use, "load_s": load_s,
            "mem_per_gpu": int(c.util * total_gib * 1024), "name": c.served_name or c.model, "cfg": c}


def vllm_bench(S: dict, run: dict, conc: int, prompt: int, out: int) -> dict:
    """Modelled closed-loop benchmark: concurrency vs KV capacity and max_num_seqs."""
    c: VllmCfg = run["cfg"]
    per = prompt + out
    fit_kv = run["kv_tokens"] // per
    running = min(conc, c.max_num_seqs, fit_kv)
    if conc * per <= run["kv_tokens"]:
        preempt, waiting = 0, max(0, conc - c.max_num_seqs)
    else:
        preempt, waiting = conc - fit_kv, max(0, conc - c.max_num_seqs)
        if c.max_num_seqs <= fit_kv:
            preempt = 0
    thr = round(running * 31.0 * (0.62 if preempt else 1.0), 1)
    return {"running": running, "waiting": waiting, "preemptions": preempt, "tok_s": thr,
            "p95_ttft_ms": 180 + 55 * waiting + 400 * (preempt > 0), "ok_rate": 1.0}


# ── Triton ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def parse_pbtxt(text: str) -> dict:
    d: dict = {"name": "", "backend": "", "max_batch_size": 0, "dyn": None, "pref": [], "instances": []}
    m = re.search(r'^\s*name:\s*"([^"]+)"', text, re.M)
    d["name"] = m.group(1) if m else ""
    m = re.search(r'^\s*(?:backend|platform):\s*"([^"]+)"', text, re.M)
    d["backend"] = m.group(1) if m else ""
    m = re.search(r"^\s*max_batch_size:\s*(\d+)", text, re.M)
    d["max_batch_size"] = int(m.group(1)) if m else 0
    dyn = re.search(r"dynamic_batching\s*\{(.*?)\}", text, re.S)
    if dyn:
        d["dyn"] = True
        pb = re.search(r"preferred_batch_size:\s*\[([^\]]*)\]", dyn.group(1))
        d["pref"] = [int(x) for x in re.findall(r"\d+", pb.group(1))] if pb else []
        dl = re.search(r"max_queue_delay_microseconds:\s*(\d+)", dyn.group(1))
        d["delay"] = int(dl.group(1)) if dl else 0
    for blk in re.findall(r"instance_group\s*\[?\s*\{(.*?)\}", text, re.S):
        cnt = re.search(r"count:\s*(\d+)", blk)
        kind = re.search(r"kind:\s*(KIND_\w+)", blk)
        d["instances"].append({"count": int(cnt.group(1)) if cnt else 1, "kind": kind.group(1) if kind else "KIND_GPU"})
    return d


def evaluate_triton(S: dict, repo: str, gpu_idx: int = 0, user: str = "root") -> dict:
    """Load every model in the repository. Returns {models: {name: {state, reason}}, logs, ok}."""
    logs = ["I1026 14:12:01.114 server.cc:625] Triton Server version 2.46.0 (modelled)",
            f"I1026 14:12:01.114 model_repository_manager.cc:1180] loading models from {repo}"]
    names = sorted({k[len(repo.rstrip('/')) + 1:].split("/")[0] for k in S["fs"] if k.startswith(repo.rstrip("/") + "/")})
    g = S["gpus"][gpu_idx]
    free_mib = M.sku_of(g)["mem"] - 570 - sum(p["mem"] for p in M.gpu_procs(S, gpu_idx) if not p.get("serving"))
    used = 0
    models: dict = {}
    for n in names:
        base = f"{repo.rstrip('/')}/{n}"
        cfgp = base + "/config.pbtxt"
        if cfgp not in S["fs"]:
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to load '{n}', no config.pbtxt found"}
            continue
        chain = ["/" + "/".join([p for p in repo.split("/") if p][:k + 1]) for k in range(len([p for p in repo.split("/") if p]))] + [base]
        if not can_read(S, cfgp, user) or any(not can_read(S, d, user, want_exec=True) for d in chain):
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to open text file for read {cfgp}: Permission denied"}
            continue
        cfg = parse_pbtxt(S["fs"][cfgp]["c"])
        versions = sorted({k[len(base) + 1:].split("/")[0] for k in S["fs"] if k.startswith(base + "/") and k[len(base) + 1:].split("/")[0].isdigit()})
        if not versions:
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to load '{n}', no version is available"}
            continue
        if cfg["name"] and cfg["name"] != n:
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to load '{n}': unexpected directory name '{n}' for model '{cfg['name']}' (the model directory name must match the name in config.pbtxt)"}
            continue
        if cfg["max_batch_size"] and cfg["pref"] and max(cfg["pref"]) > cfg["max_batch_size"]:
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to load '{n}' version {versions[-1]}: Invalid argument: dynamic batching preferred batch size {max(cfg['pref'])} must be less than or equal to max_batch_size {cfg['max_batch_size']}"}
            continue
        if cfg["dyn"] and cfg["max_batch_size"] == 0:
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to load '{n}' version {versions[-1]}: Invalid argument: dynamic batching is only allowed for models with max_batch_size > 0"}
            continue
        meta = S["serving"].get("triton_models", {}).get(n, {"weights_mib": 600, "per_sample_mib": 90})
        inst = sum(i["count"] for i in cfg["instances"] if i["kind"] == "KIND_GPU") or 1
        need = inst * (meta["weights_mib"] + meta["per_sample_mib"] * max(1, cfg["max_batch_size"]))
        if used + need > free_mib:
            models[n] = {"state": "UNAVAILABLE", "reason": f"failed to load '{n}' version {versions[-1]}: Internal: CUDA error: out of memory (needs {need} MiB for {inst} instance(s) x (weights + batch {cfg['max_batch_size']} activations), {free_mib - used} MiB free)"}
            continue
        used += need
        models[n] = {"state": "READY", "reason": "", "mib": need, "max_batch_size": cfg["max_batch_size"], "instances": inst}
        logs.append(f"I1026 14:12:03.201 model_lifecycle.cc:818] successfully loaded '{n}' version {versions[-1]}")
    for n, m in models.items():
        if m["state"] != "READY":
            logs.append(f"E1026 14:12:03.300 model_lifecycle.cc:630] {m['reason']}")
            logs.append(f"I1026 14:12:03.300 model_lifecycle.cc:273] failed to load '{n}'")
    allok = bool(models) and all(m["state"] == "READY" for m in models.values())
    logs.append("I1026 14:12:03.500 server.cc:626] +-------------+---------+--------+\n| Model       | Version | Status |\n+-------------+---------+--------+\n"
                + "\n".join(f"| {n:<11} | 1       | {m['state']:<6} |" for n, m in models.items()) + "\n+-------------+---------+--------+")
    return {"ok": allok, "models": models, "logs": logs, "used_mib": used}
