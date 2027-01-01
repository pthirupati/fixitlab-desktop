"""State and arithmetic of the AI platform (``S["aiplat"]``).

What is computed for real: reading and validating the JSONL data, splitting it into tokens (the lab's own simple
tokenizer), the LoRA parameter count, and the memory sums. Loss curves, throughput and prices are a deterministic model.
"""

from __future__ import annotations

import json
import math
import re

from .. import gpu_model as M

BASE = "meta-llama/Llama-3.1-8B-Instruct"
BASE_PARAMS = 8_030_261_248
# LoRA on the q_proj and v_proj of 32 layers: rank x (in + out) for each matrix (hidden 4096, KV projection 1024).
LORA_PARAMS_PER_RANK = 32 * ((4096 + 4096) + (4096 + 1024))
WEIGHTS_MIB = int(BASE_PARAMS * 2 / 1048576)  # bfloat16
ACTIVATION_MIB_PER_TOKEN = 0.35  # modelled
REPLICA_MIB = 30000  # weights plus KV cache, modelled
REPLICA_RPS = 4  # modelled
QUEUE_LIMIT = 500
STEP_S = 15
SCALE_DOWN_STEPS = 5
EVAL_GATE = 0.75
GPU_HOUR_USD = 4.0  # the lab's price table, not a quote


def platform(S: dict) -> dict:
    return S.setdefault("aiplat", {"datasets": {}, "tokenized": {}, "runs": [], "models": {}, "deploys": {},
                                   "routes": {}, "keys": {}, "log": [], "loads": [], "replica_seconds": 0})


def tokens(text: str) -> list[str]:
    """Words cut into pieces of at most four characters, punctuation on its own."""
    return re.findall(r"\w{1,4}|[^\w\s]", text)


def read_records(S: dict, path: str) -> tuple[list[dict], list[tuple[int, str]]]:
    """(good records, [(line number, what is wrong)])."""
    good, bad = [], []
    for number, line in enumerate((S["fs"].get(path) or {}).get("c", "").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:
            bad.append((number, f"invalid JSON ({getattr(exc, 'msg', 'parse error')})"))
            continue
        missing = [k for k in ("prompt", "completion") if not isinstance(record, dict) or not isinstance(record.get(k), str) or not record[k]]
        if missing:
            bad.append((number, f"missing field {', '.join(missing)}"))
        else:
            good.append(record)
    return good, bad


def data_hash(S: dict, path: str) -> str:
    return M.h((S["fs"].get(path) or {}).get("c", ""))[:12]


def length_of(record: dict) -> int:
    return len(tokens(record["prompt"])) + len(tokens(record["completion"])) + 2  # begin and end of sequence


def train_memory_mib(method: str, rank: int, batch: int, max_length: int) -> int:
    """Weights, what training adds on top of them, and the activations of one batch."""
    if method == "full":  # gradients plus two optimizer moments for every weight
        extra = WEIGHTS_MIB * 3
    else:
        extra = int(rank * LORA_PARAMS_PER_RANK * 2 * 4 / 1048576)
    return WEIGHTS_MIB + extra + int(batch * max_length * ACTIVATION_MIB_PER_TOKEN)


def loss_curve(rank: int, lr: float, epochs: int, truncated: float) -> list[float]:
    if lr > 2e-3:
        return [2.4] + [float("nan")] * epochs
    speed = 0.9 * min(1.0, lr / 1e-4)
    floor = 0.42 + 0.9 * truncated + max(0.0, (8 - rank) * 0.04)
    return [round(floor + (2.4 - floor) * math.exp(-speed * e), 3) for e in range(epochs + 1)]


def free_gpus(S: dict, need: int = 0) -> list[int]:
    out = []
    for g in S["gpus"]:
        used = sum(p["mem"] for p in M.gpu_procs(S, g["idx"]))
        busy = any(p.get("cmp", True) for p in M.gpu_procs(S, g["idx"]))  # monitoring daemons do not occupy a card
        if not busy and not g["off_bus"] and M.sku_of(g)["mem"] - used >= max(need, 1):
            out.append(g["idx"])
    return out


def replicas(S: dict, name: str) -> int:
    return len([p for p in S["procs"] if p.get("aip") == name])


def set_replicas(S: dict, name: str, wanted: int) -> int:
    """Start or stop replicas; each holds one GPU. Returns how many run (fewer when no GPU is free)."""
    running = [p for p in S["procs"] if p.get("aip") == name]
    for p in running[wanted:]:
        S["procs"].remove(p)
    for gpu in free_gpus(S, REPLICA_MIB)[:max(0, wanted - len(running))]:
        p = M.add_proc(S, "aiplat", "aiplat-serve", f"aiplat serve {name}", gpu, REPLICA_MIB, 35, age=0, prod=True)
        p["aip"] = name
    return replicas(S, name)


def run_load(S: dict, deploy: str, rps: int, seconds: int) -> dict:
    """Traffic in steps of 15 s: each replica answers REPLICA_RPS; an autoscaler looks at the queue after each step."""
    state = platform(S)
    dep = state["deploys"][deploy]
    queue, dropped, served, timeline, low = 0, 0, 0, [], 0
    for step in range(1, max(1, seconds // STEP_S) + 1):
        have = replicas(S, deploy)
        arrived = rps * STEP_S
        done = min(queue + arrived, have * REPLICA_RPS * STEP_S)
        queue += arrived - done
        served += done
        if queue > QUEUE_LIMIT:
            dropped += queue - QUEUE_LIMIT
            queue = QUEUE_LIMIT
        state["replica_seconds"] += have * STEP_S
        scale = dep.get("autoscale")
        if scale:
            per = queue / have if have else scale["max"] * scale["target"]
            desired = have
            if per > scale["target"]:  # more replicas, in proportion to how far over the target the queue is
                desired = math.ceil(have * per / scale["target"])
            elif not queue and rps <= (have - 1) * REPLICA_RPS:
                desired = have - 1  # one less would still keep up
            desired = min(scale["max"], max(scale["min"], desired))
            low = low + 1 if desired < have else 0
            if desired > have or low >= SCALE_DOWN_STEPS:  # new replicas answer from the next step
                set_replicas(S, deploy, desired)
                low = 0
        timeline.append({"t": step * STEP_S, "replicas": have, "queue": queue, "dropped": dropped})
        M.advance(S, STEP_S)
    result = {"deploy": deploy, "rps": rps, "seconds": seconds, "served": served, "dropped": dropped, "queue": queue,
              "peak_replicas": max(t["replicas"] for t in timeline), "end_replicas": replicas(S, deploy),
              "autoscale": dict(dep.get("autoscale") or {}), "timeline": timeline, "t": S["clock"]}
    state["loads"].append(result)
    del state["loads"][:-20]
    return result


def summary(S: dict) -> dict:
    """What the console's AI platform view shows."""
    state = S.get("aiplat") or {}
    return {
        "runs": [{k: r.get(k) for k in ("name", "status", "method", "rank", "batch", "lr", "gpu", "loss", "eval_loss", "error")}
                 for r in state.get("runs", [])],
        "models": [{"name": n, **{k: v.get(k) for k in ("version", "run", "stage", "eval_loss")}}
                   for n, versions in state.get("models", {}).items() for v in versions],
        "deploys": [{"name": n, "model": d["model"], "replicas": replicas(S, n), "autoscale": d.get("autoscale")}
                    for n, d in state.get("deploys", {}).items()],
        "routes": [{"name": n, **r} for n, r in state.get("routes", {}).items()],
        "keys": [{"name": n, "rpm": k["rpm"], "revoked": k["revoked"]} for n, k in state.get("keys", {}).items()],
    }
