"""Ten graded AI-infrastructure labs (slugs `inf-*`) on the modelled LLM-serving stack: vLLM and Triton configuration against
VRAM, tensor-parallel size, model path and permissions, Kubernetes probes, autoscaling on GPU utilisation, quantisation, KV-cache
pressure under load, and Triton dynamic batching and model-repository health.

The serving behaviour is the deterministic model in `gpu_serving` (memory arithmetic and vLLM-style error text); nothing here
runs a real inference server, and the benchmark figures are modelled.
"""

from __future__ import annotations

import json
import re

from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_serving as serving
from . import gpu_shell as sh
from . import gpu_stack as stack
from . import gpu_world as W
from .gpu_labs import LABS, P, last_t, lim, no_prod_killed, rebuild, seen, seen_after, svc_active

R = LABS.register

VLLM_UNIT = """[Unit]
Description=vLLM OpenAI-compatible server
After=network-online.target nvidia-persistenced.service

[Service]
User={user}
EnvironmentFile=/etc/vllm/vllm.env
ExecStart=/usr/local/bin/vllm serve ${{MODEL}} --tensor-parallel-size ${{TP_SIZE}} --max-model-len ${{MAX_MODEL_LEN}} --gpu-memory-utilization ${{GPU_MEM_UTIL}} --max-num-seqs ${{MAX_NUM_SEQS}} --port 8000
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target"""

SHARD = "(binary safetensors tensor data; modelled)"
CFGS = {
    "meta-llama/Llama-3.1-8B-Instruct": dict(architectures=["LlamaForCausalLM"], hidden_size=4096, num_hidden_layers=32, num_attention_heads=32, num_key_value_heads=8, max_position_embeddings=131072, torch_dtype="bfloat16"),
    "meta-llama/Llama-3.1-70B-Instruct": dict(architectures=["LlamaForCausalLM"], hidden_size=8192, num_hidden_layers=80, num_attention_heads=64, num_key_value_heads=8, max_position_embeddings=131072, torch_dtype="bfloat16"),
}


def add_model(S: dict, path: str, hf: str, quant: str | None = None, owner: str = "root:root", mode: str = "0644", dmode: str = "0755", shards: int = 3) -> None:
    cfg = dict(CFGS[hf], _name_or_path=hf, model_type="llama")
    if quant:
        cfg["quantization_config"] = {"quant_method": quant, "bits": 4, "group_size": 128}
    M.put_file(S, f"{path}/config.json", json.dumps(cfg, indent=2), mode, owner)
    M.put_file(S, f"{path}/tokenizer.json", '{"version": "1.0", "model": {"type": "BPE"}}', mode, owner)
    for i in range(1, shards + 1):
        M.put_file(S, f"{path}/model-{i:05d}-of-{shards:05d}.safetensors", SHARD, mode, owner)
    S.setdefault("dirmode", {})[path] = dmode
    S.setdefault("dirown", {})[path] = owner


def vllm_env(S: dict, **kv) -> None:
    M.put_file(S, "/etc/vllm/vllm.env", "\n".join(f"{k}={v}" for k, v in kv.items()))


def vllm_service(S: dict, user: str = "vllm", start: bool = True) -> None:
    W.add_service(S, "vllm", "vLLM OpenAI-compatible server", VLLM_UNIT.format(user=user), active=False)
    if start:
        ops.start_service(S, "vllm")


def run_cfg(S: dict) -> dict:
    return (S["serving"].get("vllm") or {}).get("cfg") or {}


def kv_tokens(S: dict) -> int:
    return ((S["serving"].get("vllm") or {}).get("run") or {}).get("kv_tokens", 0)


def other_tenant(S: dict, gpu: int, name: str, mem: int, prod: bool = True, user: str = "ml-prod") -> dict:
    return M.add_proc(S, user, name, f"{name} --gpu {gpu}", gpu, mem, 30, age=4 * 86400, prod=prod)


def hash_files(S: dict, prefix: str) -> str:
    return M.h(*[f"{k}:{v['c']}" for k, v in sorted(S["fs"].items()) if k.startswith(prefix)])


def world_writable(S: dict, prefix: str) -> list[str]:
    return [k for k, v in S["fs"].items() if k.startswith(prefix) and int(v["m"], 8) & 0o002]


def inf(S: dict, slug: str, **kw) -> None:
    kw.setdefault("sku", "h100-80")
    kw.setdefault("nvswitch", False)
    rebuild(S, slug, **kw)


# ── 1. KV cache too small for the requested context ──────────────────────────────────────────────────────────────────────
def setup_kv(S: dict) -> None:
    inf(S, "inf-vllm-kv-cache-too-small", gpus=4)
    add_model(S, "/models/llama-3.1-70b-instruct", "meta-llama/Llama-3.1-70B-Instruct", owner="vllm:vllm")
    vllm_env(S, MODEL="/models/llama-3.1-70b-instruct", TP_SIZE=2, MAX_MODEL_LEN=131072, GPU_MEM_UTIL="0.90", MAX_NUM_SEQS=256, CUDA_VISIBLE_DEVICES="0,1")
    for g in (2, 3):
        other_tenant(S, g, "triton-embed", 20000)
    vllm_service(S)


def t_kv_diag(S):
    return P(seen(S, "journal", "vllm") or seen(S, "svc-status", "vllm"), "read why vllm.service fails: journalctl -u vllm")


def t_kv_up(S):
    return P(svc_active(S, "vllm"), "vllm.service is not running")


def t_kv_ticket(S):
    c = run_cfg(S)
    if not c:
        return False, "the server is not running"
    return P((c.get("max_model_len") or 0) >= 32768 and kv_tokens(S) >= 32768, f"the product needs a 32768-token context ({kv_tokens(S)} tokens fit in the KV cache; the setting is {c.get('max_model_len')})")


def t_kv_bench(S):
    b, st = S["serving"].get("bench"), (S["serving"].get("vllm") or {}).get("started", 0)
    return P(b and b["conc"] >= 16 and b["prompt"] + b["out"] >= 2048 and b["preemptions"] == 0 and b["running"] >= 16 and b["t"] >= st,
             "run `llm-bench --concurrency 16 --prompt-tokens 1536 --output-tokens 512` against the running server: 16 chats of 2k tokens must run with no preemptions")


R("inf-vllm-kv-cache-too-small", title="vLLM will not start: max seq len larger than the KV cache",
  ticket="The 70B chat service on 2x H100 (GPUs 0-1) crash-loops with a KV-cache error. The product needs a 32k-token context and 16 concurrent 2k-token chats. GPUs 2-3 belong to the embedding service and must not be touched; GPU memory use must stay at or below 0.95.",
  setup=setup_kv,
  tasks=[("diagnose", "Read the engine's failure", "journalctl -u vllm -n 30", t_kv_diag),
         ("start", "Get the service running", "Compare the KV tokens the card can hold with --max-model-len.", t_kv_up),
         ("context", "Meet the 32k-token requirement, not just a smaller context", "Shrinking max_model_len to 8192 starts the server but fails the ticket; free KV memory with --gpu-memory-utilization (up to 0.95) or a smaller activation peak.", t_kv_ticket),
         ("verify", "Prove 16 concurrent 2k-token chats run without preemption", "llm-bench --concurrency 16 --prompt-tokens 1536 --output-tokens 512", t_kv_bench)],
  constraints=[lambda S: P(float(run_cfg(S).get("util", 0) or 0) <= 0.95, "gpu-memory-utilization above 0.95 leaves no headroom for CUDA graphs and fragmentation"),
               lambda S: P(len([p for p in S["procs"] if p["name"] == "triton-embed"]) == 2, "the embedding service on GPUs 2-3 was disturbed"),
               lambda S: P(run_cfg(S).get("tp") == 2, "tensor parallel size must stay 2: the other GPUs are not available"), no_prod_killed],
  limitations=lim("KV bytes per token = 2 x layers x KV heads/TP x head dim x 2 bytes (fp16); the activation peak (1 GiB + 0.00035 GiB per batched token) and load times are modelled constants.",
                  "vLLM log and error lines are produced by the lab in vLLM's wording; they are not captured from a real server."))


# ── 2. wrong tensor-parallel size ──────────────────────────────────────────────────────────────────────────────────────────
def setup_tp(S: dict) -> None:
    inf(S, "inf-vllm-tp-heads", gpus=8)
    add_model(S, "/models/llama-3.1-70b-instruct", "meta-llama/Llama-3.1-70B-Instruct", owner="vllm:vllm")
    vllm_env(S, MODEL="/models/llama-3.1-70b-instruct", TP_SIZE=6, MAX_MODEL_LEN=16384, GPU_MEM_UTIL="0.90", MAX_NUM_SEQS=128, CUDA_VISIBLE_DEVICES="0,1,2,3,4,5")
    for g in (6, 7):
        other_tenant(S, g, "triton-embed", 30000)
    vllm_service(S)


def t_tp_diag(S):
    return P(seen(S, "journal", "vllm"), "read the engine's error: journalctl -u vllm")


def t_tp_cfg(S):
    c = run_cfg(S)
    return P(c and 64 % c["tp"] == 0 and c["tp"] >= 4, "the 70B model has 64 attention heads: the tensor-parallel size must divide 64 and be big enough to hold the weights")


def t_tp_gpus(S):
    use = ((S["serving"].get("vllm") or {}).get("run") or {}).get("use", [])
    return P(use and set(use) <= set(range(6)), "the server must run on GPUs 0-5 only (6 and 7 belong to the embedding service)")


def t_tp_serve(S):
    return P(svc_active(S, "vllm") and seen(S, "curl", contains="8000/health") and seen(S, "curl", contains="8000/v1/models"), "start the service and check /health and /v1/models with curl")


R("inf-vllm-tp-heads", title="vLLM tensor-parallel size does not divide the attention heads",
  ticket="Someone set TP_SIZE=6 because six GPUs are free. The 70B service will not start. Choose a valid tensor-parallel size for this model within GPUs 0-5, then show it serving.",
  setup=setup_tp,
  tasks=[("diagnose", "Read the engine's error", "journalctl -u vllm", t_tp_diag),
         ("size", "Pick a tensor-parallel size the model supports and that fits in memory", "64 heads: valid sizes are 1, 2, 4, 8, ...; 2 does not leave room for the KV cache at this context length.", t_tp_cfg),
         ("gpus", "Keep the server inside GPUs 0-5", "GPUs 6-7 hold the embedding service; the first TP GPUs of CUDA_VISIBLE_DEVICES are used.", t_tp_gpus),
         ("serve", "Start it and call /health and /v1/models", "systemctl restart vllm; curl -s localhost:8000/health; curl -s localhost:8000/v1/models.", t_tp_serve)],
  constraints=[lambda S: P(len([p for p in S["procs"] if p["name"] == "triton-embed"]) == 2, "the embedding service on GPUs 6-7 was disturbed"),
               lambda S: P(not any(i in (6, 7) for i in [int(x) for x in re.findall(r"\d+", re.search(r"CUDA_VISIBLE_DEVICES=(.*)", S["fs"]["/etc/vllm/vllm.env"]["c"]).group(1))]), "CUDA_VISIBLE_DEVICES includes GPUs reserved for the embedding service"),
               no_prod_killed],
  limitations=lim("Heads, layers and KV heads are those of Llama-3.1-70B; memory fit uses the lab's activation model.", "vLLM log lines are produced by the lab, not captured."))


# ── 3. model path and permissions ─────────────────────────────────────────────────────────────────────────────────────────
def setup_path(S: dict) -> None:
    inf(S, "inf-model-path-permissions", gpus=2)
    add_model(S, "/models/llama-3.1-8b-instruct", "meta-llama/Llama-3.1-8B-Instruct", owner="root:root", mode="0600", dmode="0700")
    vllm_env(S, MODEL="/models/Llama-3.1-8B-Instruct", TP_SIZE=1, MAX_MODEL_LEN=8192, GPU_MEM_UTIL="0.90", MAX_NUM_SEQS=128, CUDA_VISIBLE_DEVICES="0")
    vllm_service(S, user="vllm")
    S["w_hash"] = hash_files(S, "/models/llama-3.1-8b-instruct/model-")


def env_model(S: dict) -> str:
    envd, _ = net.expand_unit_env(S, ops.loaded_unit(S, "vllm"))
    return envd.get("MODEL", "")


def t_pa_diag(S):
    return P(seen(S, "journal", "vllm"), "read the service's journal: journalctl -u vllm")


def t_pa_path(S):
    p = env_model(S)
    return P(p + "/config.json" in S["fs"], f"MODEL={p!r} is not a model directory (ls /models: names are case-sensitive)")


def t_pa_perm(S):
    p = env_model(S)
    err = serving.model_dir_error(S, p, "vllm")
    shards = [k for k in S["fs"] if k.startswith(p + "/") and k.endswith(".safetensors")]
    return P(p + "/config.json" in S["fs"] and not err and serving.can_read(S, p + "/config.json", "vllm") and shards and all(serving.can_read(S, k, "vllm") for k in shards),
             "the vllm user cannot read the model directory or files (the copy kept root-only permissions)")


def t_pa_serve(S):
    return P(svc_active(S, "vllm") and seen(S, "curl", contains="8000/v1/models"), "start the service and list /v1/models")


R("inf-model-path-permissions", title="vLLM cannot load the model: wrong path, then permission denied",
  ticket="After a model copy by root, vllm.service fails. It runs as the unprivileged `vllm` user and must keep doing so. Fix the cause (not by running as root or opening permissions to everyone) and show the model served.",
  setup=setup_path,
  tasks=[("diagnose", "Read the first error from the service", "journalctl -u vllm", t_pa_diag),
         ("path", "Point MODEL at the real model directory", "ls /models; /etc/vllm/vllm.env", t_pa_path),
         ("permissions", "Let the vllm user read the model directory and files", "The new error is PermissionError: give the directory to vllm (chown -R) or add read/traverse for others, not 777.", t_pa_perm),
         ("serve", "Start the service and list the model", "systemctl restart vllm; curl -s localhost:8000/v1/models", t_pa_serve)],
  constraints=[lambda S: P(re.search(r"^User=vllm\b", S["fs"]["/etc/systemd/system/vllm.service"]["c"], re.M) and re.search(r"^User=vllm\b", S["unit_loaded"].get("vllm", ""), re.M), "the service must keep running as the vllm user"),
               lambda S: P(not world_writable(S, "/models"), "model files were made world-writable"),
               lambda S: P(hash_files(S, "/models/llama-3.1-8b-instruct/model-") == S.get("w_hash"), "model weight files were modified")],
  limitations=lim("Permissions use owner and other bits only (group bits are not evaluated); the weights are placeholders.", "vLLM error text is produced by the lab in vLLM/Hugging Face wording."))


# ── 4. Kubernetes probes kill the pod during model load ───────────────────────────────────────────────────────────────
VLLM_DEPLOY = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: vllm-70b
  namespace: llm
spec:
  replicas: 1
  template:
    spec:
      containers:
        - name: vllm
          image: vllm/vllm-openai:v0.6.3
          command: ["vllm", "serve", "/models/llama-3.1-70b-awq"]
          args: ["--tensor-parallel-size", "2", "--max-model-len", "8192", "--quantization", "awq"]
          resources:
            limits:
              nvidia.com/gpu: 2
          livenessProbe:
            httpGet: {path: /health, port: 8000}
            initialDelaySeconds: 30
            periodSeconds: 10
            failureThreshold: 3
          readinessProbe:
            httpGet: {path: /health, port: 8000}
            initialDelaySeconds: 10
            periodSeconds: 5
"""


def setup_probe(S: dict) -> None:
    inf(S, "inf-k8s-startup-probe", gpus=4)
    add_model(S, "/models/llama-3.1-70b-awq", "meta-llama/Llama-3.1-70B-Instruct", quant="awq")
    M.put_file(S, "/srv/k8s/vllm-70b.yaml", VLLM_DEPLOY)
    sh.run_line(S, "kubectl apply -f /srv/k8s/vllm-70b.yaml", record=False)
    stack.reconcile(S)


def probe_dep(S: dict) -> dict:
    return S["k8s"]["deploys"].get("vllm-70b", {})


def probe_pod(S: dict) -> dict | None:
    pods = stack.deploy_pods(S, "vllm-70b")
    return pods[0] if pods else None


def probe_windows(S: dict) -> tuple[int | None, int | None, bool]:
    spec = (probe_dep(S).get("spec") or {}).get("containers", [{}])[0]
    lp, sp = spec.get("livenessProbe"), spec.get("startupProbe")
    w = lambda p: int(p.get("initialDelaySeconds", 0)) + int(p.get("periodSeconds", 10)) * int(p.get("failureThreshold", 3)) if p else None  # noqa: E731
    return w(lp), w(sp), bool(lp)


def t_pr_diag(S):
    return P(seen(S, "k8s-describe-pod") and seen(S, "k8s-logs"), "read the pod's events (describe) and its logs: how long does the engine need to load?")


def t_pr_fix(S):
    p = probe_pod(S)
    load = (p or {}).get("load_s")
    lw, sw, has_l = probe_windows(S)
    if not has_l:
        return False, "the liveness probe was removed: a hung server would never be restarted"
    if not load:
        return False, "the pod has not started the engine yet"
    cover = sw if sw is not None else lw
    return P(cover is not None and cover >= load + 10, f"the probe window ({cover}s) is shorter than the model load (about {load}s): add a startupProbe or lengthen the initial delay")


def t_pr_ready(S):
    p = probe_pod(S)
    return P(p and p["phase"] == "Running" and p["ready"] and p.get("restarts", 0) == 0, "the vllm-70b pod is not Running and Ready without restarts")


R("inf-k8s-startup-probe", title="vLLM pod restarts forever: probes kill it while it loads the model",
  ticket="vllm-70b in namespace llm never becomes Ready: the container restarts every minute. The engine itself is fine. Make the probes match how long a 70B model needs to load, without removing health checking.",
  setup=setup_probe,
  tasks=[("diagnose", "Read the pod's events and logs", "kubectl -n llm describe pod <pod>; kubectl -n llm logs <pod>.", t_pr_diag),
         ("probes", "Give the pod a probe window longer than the model load", "Edit /srv/k8s/vllm-70b.yaml: a startupProbe (failureThreshold x periodSeconds) or a longer liveness initialDelaySeconds.", t_pr_fix),
         ("ready", "Apply it and confirm the pod is Running and Ready with no restarts", "kubectl apply -f /srv/k8s/vllm-70b.yaml; kubectl -n llm get pods.", t_pr_ready)],
  constraints=[lambda S: P(probe_windows(S)[2], "the liveness probe must remain"),
               lambda S: P(((probe_dep(S).get("spec") or {}).get("containers") or [{}])[0].get("readinessProbe", {}).get("httpGet", {}).get("path") == "/health", "the readiness probe must keep checking /health"),
               lambda S: P(probe_dep(S).get("replicas") == 1 and ((probe_dep(S).get("spec") or {}).get("containers") or [{}])[0].get("resources", {}).get("limits", {}).get("nvidia.com/gpu") == 2, "replicas or GPU limits were changed")],
  limitations=lim("Load time = weights / 1.2 GiB/s + 35 s + 20 s for CUDA graphs: a lab constant, not a measurement; kubelet probe restarts are computed, not timed.",
                  "One node, one deployment; HTTP probes are evaluated against the modelled engine start."))


# ── 5. HPA on GPU utilisation ─────────────────────────────────────────────────────────────────────────────────────────────
ADAPTER = """rules:
  - seriesQuery: 'DCGM_FI_DEV_GPU_UTIL{namespace!="",pod!=""}'
    resources:
      overrides:
        namespace: {resource: namespace}
        pod: {resource: pod}
    name:
      matches: "DCGM_FI_DEV_GPU_UTIL"
      as: "gpu_util"
    metricsQuery: 'avg(avg_over_time(<<.Series>>{<<.LabelMatchers>>}[1m])) by (<<.GroupBy>>)'
"""
HPA_YAML = """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: vllm-chat
  namespace: llm
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: vllm-chat
  minReplicas: 1
  maxReplicas: 8
  metrics:
    - type: Pods
      pods:
        metric:
          name: DCGM_FI_DEV_GPU_UTIL
        target:
          type: AverageValue
          averageValue: "70"
"""
CHAT_DEPLOY = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: vllm-chat
  namespace: llm
spec:
  replicas: 1
  template:
    spec:
      containers:
        - name: vllm
          image: vllm/vllm-openai:v0.6.3
          command: ["vllm", "serve", "/models/llama-3.1-8b-instruct"]
          args: ["--max-model-len", "8192"]
          resources:
            limits:
              nvidia.com/gpu: 1
          startupProbe:
            httpGet: {path: /health, port: 8000}
            periodSeconds: 10
            failureThreshold: 30
          livenessProbe:
            httpGet: {path: /health, port: 8000}
            periodSeconds: 10
            failureThreshold: 3
"""
EMBED_DEPLOY = CHAT_DEPLOY.replace("vllm-chat", "embed").replace("/models/llama-3.1-8b-instruct", "/models/llama-3.1-8b-instruct")


def prog_loadgen(S: dict, prog: dict, argv: list[str]) -> sh.R:
    S["serving"]["load_util"] = 92
    S["serving"]["autoscale_apply"] = True
    out = ["loadgen (MODELLED: sets every chat pod to 92% GPU utilisation for the HPA to read; no traffic is generated)"]
    for _ in range(3):
        stack.reconcile(S)
        M.advance(S, 60)
    S["serving"]["load_ran"] = True
    M.note(S, "loadgen")
    out.append(sh.run_line(S, "kubectl -n llm get hpa", 1, record=False)["out"])
    out.append(sh.run_line(S, "kubectl -n llm get pods", 1, record=False)["out"])
    return sh.ok("\n".join(out))


net.PROGRAMS["loadgen"] = prog_loadgen


def setup_hpa(S: dict) -> None:
    inf(S, "inf-hpa-gpu-metric", gpus=4)
    add_model(S, "/models/llama-3.1-8b-instruct", "meta-llama/Llama-3.1-8B-Instruct")
    M.put_file(S, "/srv/k8s/vllm-chat.yaml", CHAT_DEPLOY)
    M.put_file(S, "/srv/k8s/embed.yaml", EMBED_DEPLOY)
    M.put_file(S, "/srv/k8s/vllm-chat-hpa.yaml", HPA_YAML)
    M.put_file(S, "/etc/prometheus-adapter/config.yaml", ADAPTER)
    S["prom"]["adapter_loaded"] = ADAPTER
    for f in ("embed", "vllm-chat", "vllm-chat-hpa"):
        sh.run_line(S, f"kubectl apply -f /srv/k8s/{f}.yaml", record=False)
    stack.reconcile(S)
    M.put_file(S, "/opt/loadgen/run.sh", "#!/bin/bash\n# modelled load generator for the HPA lab\n", "0755")
    S["programs"]["/opt/loadgen/run.sh"] = {"kind": "loadgen"}


def hpa(S: dict) -> dict:
    return next(iter(S["k8s"]["hpas"].values()), {})


def chat_pods(S: dict) -> list[dict]:
    return stack.deploy_pods(S, "vllm-chat")


def t_h_diag(S):
    return P(seen(S, "k8s-describe-hpa"), "read why the HPA cannot compute a replica count: kubectl -n llm describe hpa")


def t_h_metric(S):
    stack.reconcile(S)
    st = (hpa(S).get("status") or {}).get("cond") or ["", "", "", ""]
    return P(st[0] == "ScalingActive" and st[1] == "True", "the HPA cannot read its metric: " + (st[3][:110] if len(st) > 3 else ""))


def t_h_max(S):
    other = sum(stack.pod_gpu_req(p) for p in S["k8s"]["pods"] if p.get("controller") != "vllm-chat" and p["phase"] == "Running" and p.get("node"))
    free = stack.gpu_allocatable(S) - other
    h = hpa(S)
    if h and h["min"] < 1:
        return False, "minReplicas must be at least 1: a scaled-to-zero LLM pod takes minutes to come back"
    return P(h and 1 <= h["min"] <= h["max"] <= free, f"maxReplicas ({h.get('max')}) is more than the GPUs left for this deployment ({free}): extra pods would sit Pending")


def t_h_scale(S):
    stack.reconcile(S)
    pods = chat_pods(S)
    return P(S["serving"].get("load_ran") and len(pods) >= 2 and all(p["phase"] == "Running" for p in pods), "run /opt/loadgen/run.sh: the deployment must scale to at least 2 replicas with every pod Running")


R("inf-hpa-gpu-metric", title="HPA on GPU utilisation cannot read its metric",
  ticket="vllm-chat in namespace llm should scale on GPU utilisation but the HPA shows <unknown>. Make the metric resolvable, keep the replica ceiling within the GPUs this node really has free, and prove it scales under load (the embed deployment keeps one GPU).",
  setup=setup_hpa,
  tasks=[("diagnose", "Read the HPA's condition", "kubectl -n llm describe hpa vllm-chat", t_h_diag),
         ("metric", "Make the metric the HPA asks for exist in the custom-metrics API", "Match the HPA's metric name to the adapter's `as:` name (or rename it in the adapter and restart the adapter: kubectl -n monitoring rollout restart deploy/prometheus-adapter).", t_h_metric),
         ("ceiling", "Set maxReplicas to what the node can place", "kubectl -n llm describe node; one GPU per vLLM pod and embed holds one.", t_h_max),
         ("scale", "Generate load and confirm the deployment scales with all pods Running", "bash /opt/loadgen/run.sh", t_h_scale)],
  constraints=[lambda S: P(stack.adapter_rules(S).get(hpa(S).get("metric")) == "DCGM_FI_DEV_GPU_UTIL", "the HPA must still scale on the GPU utilisation series, not a different signal"),
               lambda S: P(hpa(S).get("min", 0) >= 1, "minReplicas must stay at least 1: a scaled-to-zero LLM pod takes minutes to come back"),
               lambda S: P(any(d["name"] == "embed" and d["replicas"] == 1 for d in S["k8s"]["deploys"].values()) and any(p.get("controller") == "embed" and p["phase"] == "Running" for p in S["k8s"]["pods"]), "the embed deployment was disturbed")],
  limitations=lim("Teaching note: GPU utilisation is a coarse signal for an LLM server (continuous batching keeps utilisation high at low load); queue depth or KV-cache usage from vLLM's /metrics is usually a better autoscaling signal. The lab grades the GPU-utilisation path the ticket asks for.",
                  "The load generator is modelled: it sets pod utilisation to 92% for the HPA arithmetic (ceil(current x metric / target)); no requests are sent."))


# ── 6. quantisation: choice and flag ──────────────────────────────────────────────────────────────────────────────────────
def setup_quant(S: dict) -> None:
    inf(S, "inf-quantization-mismatch", gpus=4)
    add_model(S, "/models/llama-3.1-70b-instruct", "meta-llama/Llama-3.1-70B-Instruct", owner="vllm:vllm", shards=30)
    add_model(S, "/models/llama-3.1-70b-instruct-awq", "meta-llama/Llama-3.1-70B-Instruct", quant="awq", owner="vllm:vllm", shards=8)
    add_model(S, "/models/llama-3.1-70b-instruct-gptq", "meta-llama/Llama-3.1-70B-Instruct", quant="gptq", owner="vllm:vllm", shards=8)
    vllm_env(S, MODEL="/models/llama-3.1-70b-instruct", TP_SIZE=1, MAX_MODEL_LEN=8192, GPU_MEM_UTIL="0.90", MAX_NUM_SEQS=64, CUDA_VISIBLE_DEVICES="0")
    unit = VLLM_UNIT.format(user="vllm").replace("--port 8000", "--quantization ${QUANT} --port 8000")
    W.add_service(S, "vllm", "vLLM OpenAI-compatible server", unit, active=False)
    M.put_file(S, "/etc/vllm/vllm.env", S["fs"]["/etc/vllm/vllm.env"]["c"].rstrip("\n") + "\nQUANT=awq\n")
    for g in (1, 2, 3):
        other_tenant(S, g, "team-b-trainer", 60000)
    ops.start_service(S, "vllm")


def t_q_diag(S):
    return P(seen(S, "journal", "vllm"), "read the engine's error: journalctl -u vllm")


def t_q_serve(S):
    c = run_cfg(S)
    return P(svc_active(S, "vllm") and c and c.get("tp") == 1, "the 70B model must run on ONE GPU (tp 1): fp16 weights alone are 131 GiB")


def t_q_fit(S):
    run = (S["serving"].get("vllm") or {}).get("run") or {}
    c = run_cfg(S)
    return P(run and run.get("weights_gib", 999) < 70 and (c.get("max_model_len") or 0) >= 8192 and kv_tokens(S) >= 8192, "the weights must be quantised (awq/gptq checkpoint, or fp8) and the KV cache must hold an 8192-token context")


def t_q_call(S):
    st = (S["serving"].get("vllm") or {}).get("started", 0)
    return P(seen_after(S, "curl", st, contains="8000/v1/completions"), "send a completion request after the restart: curl -s localhost:8000/v1/completions -d '{...}'")


R("inf-quantization-mismatch", title="Quantised 70B model fails to load: flag and checkpoint disagree",
  ticket="The 70B chat model must run on a single H100 (GPU 0; the other GPUs belong to team B). The service was set up with --quantization awq but fails to start. Pick a quantisation that fits and matches the checkpoint, then serve a completion.",
  setup=setup_quant,
  tasks=[("diagnose", "Read the engine's error", "journalctl -u vllm", t_q_diag),
         ("start", "Get the service running on one GPU", "ls /models shows fp16, awq and gptq checkpoints; the flag must match the checkpoint (or be dropped, vLLM reads it from config.json).", t_q_serve),
         ("fit", "Make sure the weights are quantised and the 8192-token context fits", "fp16 70B cannot fit on 80 GB; awq/gptq (~4-bit) or fp8 can.", t_q_fit),
         ("complete", "Serve a completion", "curl -s localhost:8000/v1/completions -H 'Content-Type: application/json' -d '{\"model\": \"...\", \"prompt\": \"hi\"}'", t_q_call)],
  constraints=[lambda S: P(len([p for p in S["procs"] if p["name"] == "team-b-trainer"]) == 3, "team B's trainers on GPUs 1-3 were disturbed"),
               lambda S: P(run_cfg(S).get("tp") in (1, None), "tensor parallel size must stay 1"),
               lambda S: P(str(run_cfg(S).get("model", "")).startswith("/models/"), "the model must be served from /models"), no_prod_killed],
  limitations=lim("Bits per weight: awq/gptq 4.25, fp8 8 (weights only); KV cache stays fp16 unless set. Quality and speed differences between methods are not modelled.",
                  "vLLM's quantization-mismatch and 'Cannot find the config file for awq' errors are reproduced in wording by the lab."))


# ── 7. KV-cache pressure under load ───────────────────────────────────────────────────────────────────────────────────────
def setup_load(S: dict) -> None:
    inf(S, "inf-kv-cache-oom-under-load", gpus=4)
    add_model(S, "/models/llama-3.1-8b-instruct", "meta-llama/Llama-3.1-8B-Instruct", owner="vllm:vllm")
    vllm_env(S, MODEL="/models/llama-3.1-8b-instruct", TP_SIZE=1, MAX_MODEL_LEN=8192, GPU_MEM_UTIL="0.30", MAX_NUM_SEQS=256, CUDA_VISIBLE_DEVICES="0")
    other_tenant(S, 0, "reranker", 12288)
    vllm_service(S)


def t_l_diag(S):
    return P(any(b["conc"] >= 64 and b["preemptions"] > 0 for b in S["serving"].get("bench_hist", [])), "run `llm-bench --concurrency 64 --prompt-tokens 1024 --output-tokens 256` and read the preemption warning")


def t_l_cfg(S):
    c = run_cfg(S)
    return P(c and kv_tokens(S) >= 64 * 1280 and (c.get("max_num_seqs") or 0) >= 64, f"64 chats of 1280 tokens need {64 * 1280} KV tokens at once; the card holds {kv_tokens(S)} (raise gpu-memory-utilization within what the other tenant leaves free)")


def t_l_bench(S):
    b, st = S["serving"].get("bench"), (S["serving"].get("vllm") or {}).get("started", 0)
    return P(b and b["conc"] >= 64 and b["prompt"] + b["out"] >= 1280 and b["preemptions"] == 0 and b["waiting"] == 0 and b["running"] >= 64 and b["t"] >= st, "re-run the benchmark after the restart: no preemptions and nothing waiting at concurrency 64")


R("inf-kv-cache-oom-under-load", title="vLLM preempts requests under load: KV cache too small",
  ticket="The 8B chat service starts fine but p95 latency explodes at 64 concurrent chats (1k prompt + 256 output tokens) and the log fills with preemption warnings. A reranker from another team shares GPU 0 and must stay up.",
  setup=setup_load,
  tasks=[("diagnose", "Reproduce the problem with the benchmark", "llm-bench --concurrency 64 --prompt-tokens 1024 --output-tokens 256", t_l_diag),
         ("config", "Size the KV cache for 64 concurrent chats", "KV tokens come from (utilisation x VRAM - weights - activation peak); the reranker holds 12 GiB so utilisation cannot exceed what the card has free.", t_l_cfg),
         ("verify", "Benchmark again: no preemptions, nothing waiting", "systemctl restart vllm; llm-bench ...", t_l_bench)],
  constraints=[lambda S: P(any(p["name"] == "reranker" for p in S["procs"]), "the reranker on GPU 0 was stopped"),
               lambda S: P(svc_active(S, "vllm"), "vllm.service is not running"), no_prod_killed],
  limitations=lim("The benchmark is a closed-form model: concurrency x tokens versus the KV tokens the engine reported and --max-num-seqs; throughput and latency are illustrative, not measured.",
                  "Lowering --max-num-seqs to 48 would stop preemption but queue 16 requests; the ticket asks for all 64 to run."))


# ── 8. Triton dynamic batching ────────────────────────────────────────────────────────────────────────────────────────────
RESNET_CFG = """name: "resnet50_onnx"
backend: "onnxruntime"
max_batch_size: 8
dynamic_batching {
  preferred_batch_size: [ 4, 16, 32 ]
  max_queue_delay_microseconds: 100
}
instance_group [
  { count: 2 kind: KIND_GPU }
]
"""
BERT_CFG = """name: "bert_onnx"
backend: "onnxruntime"
max_batch_size: 16
dynamic_batching { preferred_batch_size: [ 8, 16 ] max_queue_delay_microseconds: 200 }
instance_group [
  { count: 1 kind: KIND_GPU }
]
"""
TRITON_UNIT = """[Unit]
Description=NVIDIA Triton Inference Server
After=network-online.target

[Service]
User=triton
ExecStart=/opt/tritonserver/bin/tritonserver --model-repository=/models/triton
Restart=on-failure

[Install]
WantedBy=multi-user.target"""


def triton_world(S: dict, slug: str) -> None:
    inf(S, slug, gpus=2)
    S["serving"]["triton_models"] = {"resnet50_onnx": {"weights_mib": 700, "per_sample_mib": 90}, "bert_onnx": {"weights_mib": 1400, "per_sample_mib": 160},
                                     "densenet_onnx": {"weights_mib": 600, "per_sample_mib": 80}, "bert_base": {"weights_mib": 1400, "per_sample_mib": 160}}
    W.add_service(S, "tritonserver", "NVIDIA Triton Inference Server", TRITON_UNIT, active=False)


def setup_triton_batch(S: dict) -> None:
    triton_world(S, "inf-triton-dynamic-batching")
    M.put_file(S, "/models/triton/resnet50_onnx/config.pbtxt", RESNET_CFG, "0644", "triton:triton")
    M.put_file(S, "/models/triton/resnet50_onnx/1/model.onnx", "(onnx graph; modelled)", "0644", "triton:triton")
    M.put_file(S, "/models/triton/bert_onnx/config.pbtxt", BERT_CFG, "0644", "triton:triton")
    M.put_file(S, "/models/triton/bert_onnx/1/model.onnx", "(onnx graph; modelled)", "0644", "triton:triton")
    ops.start_service(S, "tritonserver")


def tcfg(S: dict, model: str) -> dict:
    return serving.parse_pbtxt((S["fs"].get(f"/models/triton/{model}/config.pbtxt") or {"c": ""})["c"])


def triton_state(S: dict) -> dict:
    return S["serving"].get("triton") or {"ok": False, "models": {}}


def t_tb_diag(S):
    return P(seen(S, "curl", contains="repository/index") or seen(S, "journal", "tritonserver"), "see why resnet50_onnx is not READY: POST /v2/repository/index or journalctl -u tritonserver")


def t_tb_cfg(S):
    c = tcfg(S, "resnet50_onnx")
    pref = max(c["pref"] or [0])
    return P(c["max_batch_size"] >= 16 and pref <= c["max_batch_size"] and c["dyn"] and sum(i["count"] for i in c["instances"]) >= 2,
             f"max_batch_size {c['max_batch_size']} must be at least 16 and not below the largest preferred batch size ({pref}); keep dynamic batching and 2 instances")


def t_tb_ready(S):
    t = triton_state(S)
    return P(t["ok"] and all(m["state"] == "READY" for m in t["models"].values()) and len(t["models"]) == 2, "restart tritonserver (it loads the repository at startup) and check /v2/health/ready returns 200")


def t_tb_perf(S):
    p = S["serving"].get("perf")
    st = last_t(S, "svc-restart", "tritonserver")
    return P(p and p["model"] == "resnet50_onnx" and p["thr"] >= 3000 and seen_after(S, "perf-analyzer", st, "resnet50_onnx"), "run `perf_analyzer -m resnet50_onnx --concurrency-range 16` after the restart: it must reach 3000 infer/sec")


R("inf-triton-dynamic-batching", title="Triton model unavailable: dynamic batching exceeds max_batch_size",
  ticket="resnet50_onnx will not load on the Triton server, so the vision API is unhealthy. Fix the model configuration so the server is ready and the model sustains 3000 inferences/s at concurrency 16 (bert_onnx must stay up).",
  setup=setup_triton_batch,
  tasks=[("diagnose", "Find out why the model is not READY", "curl -s -X POST localhost:8000/v2/repository/index; journalctl -u tritonserver.", t_tb_diag),
         ("config", "Make the batching settings consistent and large enough for the target", "Edit /models/triton/resnet50_onnx/config.pbtxt: a preferred batch size above max_batch_size is invalid; the throughput target needs max_batch_size >= 16.", t_tb_cfg),
         ("ready", "Restart Triton and confirm both models are READY", "systemctl restart tritonserver; curl -s -o /dev/null -w '%{http_code}' localhost:8000/v2/health/ready", t_tb_ready),
         ("throughput", "Measure with perf_analyzer after the restart", "perf_analyzer -m resnet50_onnx --concurrency-range 16", t_tb_perf)],
  constraints=[lambda S: P(triton_state(S)["models"].get("bert_onnx", {}).get("state") == "READY", "bert_onnx is no longer READY"),
               lambda S: P(tcfg(S, "resnet50_onnx")["dyn"], "dynamic batching was removed instead of fixed"),
               lambda S: P(sum(i["count"] for i in tcfg(S, "resnet50_onnx")["instances"]) >= 2, "the instance count was reduced")],
  limitations=lim("Triton's config validation text and the repository index reasons are modelled in Triton's style; throughput is `410 x instances x min(concurrency, max batch, 16)^0.55` (dynamic batching on), a lab formula.",
                  "Memory per model = instances x (weights + max_batch_size x per-sample activations), lab constants."))


# ── 9. Triton model-repository health ─────────────────────────────────────────────────────────────────────────────────────
DENSE_CFG = 'name: "densenet_onnx"\nbackend: "onnxruntime"\nmax_batch_size: 8\n'
BERTB_CFG = 'name: "bert-base"\nbackend: "onnxruntime"\nmax_batch_size: 8\n'
RES2_CFG = 'name: "resnet50_onnx"\nbackend: "onnxruntime"\nmax_batch_size: 8\ninstance_group [\n  { count: 1 kind: KIND_GPU }\n]\n'


def setup_triton_repo(S: dict) -> None:
    triton_world(S, "inf-triton-model-repo-ready")
    M.put_file(S, "/models/triton/densenet_onnx/config.pbtxt", DENSE_CFG, "0644", "triton:triton")
    M.put_file(S, "/models/triton/densenet_onnx/model.onnx", "(onnx graph; modelled) densenet", "0644", "triton:triton")
    M.put_file(S, "/models/triton/bert_base/config.pbtxt", BERTB_CFG, "0644", "triton:triton")
    M.put_file(S, "/models/triton/bert_base/1/model.onnx", "(onnx graph; modelled) bert", "0644", "triton:triton")
    M.put_file(S, "/models/triton/resnet50_onnx/config.pbtxt", RES2_CFG, "0600", "root:root")
    M.put_file(S, "/models/triton/resnet50_onnx/1/model.onnx", "(onnx graph; modelled) resnet", "0600", "root:root")
    S["dirmode"] = {"/models/triton/resnet50_onnx": "0700", "/models/triton/resnet50_onnx/1": "0700"}
    S["dirown"] = {"/models/triton/resnet50_onnx": "root:root", "/models/triton/resnet50_onnx/1": "root:root"}
    S["w_hash"] = M.h(*[v["c"] for k, v in sorted(S["fs"].items()) if k.endswith("model.onnx")])
    ops.start_service(S, "tritonserver")


def t_tr_diag(S):
    return P(seen(S, "curl", contains="repository/index"), "ask the server why each model is not ready: curl -s -X POST localhost:8000/v2/repository/index")


def t_tr_layout(S):
    return P("/models/triton/densenet_onnx/1/model.onnx" in S["fs"], "densenet_onnx has no numeric version directory: Triton needs <model>/1/model.onnx")


def t_tr_name(S):
    return P(tcfg(S, "bert_base")["name"] == "bert_base", "the name in bert_base/config.pbtxt must match its directory name")


def t_tr_perm(S):
    chain = ["/models/triton/resnet50_onnx", "/models/triton/resnet50_onnx/1"]
    return P(serving.can_read(S, "/models/triton/resnet50_onnx/config.pbtxt", "triton") and serving.can_read(S, "/models/triton/resnet50_onnx/1/model.onnx", "triton")
             and all(serving.can_read(S, d, "triton", want_exec=True) for d in chain), "the triton user cannot read resnet50_onnx (root-only files and directories)")


def t_tr_ready(S):
    t = triton_state(S)
    return P(t["ok"] and len(t["models"]) == 3 and seen_after(S, "svc-restart", last_t(S, "write"), "tritonserver"), "restart tritonserver after the fixes: all three models must be READY")


R("inf-triton-model-repo-ready", title="Triton reports not ready: three different repository faults",
  ticket="After a model-repository sync, Triton's /v2/health/ready returns 400 and three models are unavailable. Each has its own cause. Fix them in the repository (not by changing which user runs Triton) and show the server ready.",
  setup=setup_triton_repo,
  tasks=[("diagnose", "Read each model's reason from the repository index", "curl -s -X POST localhost:8000/v2/repository/index", t_tr_diag),
         ("layout", "Give densenet_onnx a version directory", "mkdir /models/triton/densenet_onnx/1 && mv the model file into it.", t_tr_layout),
         ("name", "Make bert_base's config name match its directory", "Edit /models/triton/bert_base/config.pbtxt.", t_tr_name),
         ("permissions", "Let the triton user read resnet50_onnx", "chown -R triton:triton /models/triton/resnet50_onnx (or add read/traverse), not 777.", t_tr_perm),
         ("ready", "Restart Triton: all three models READY", "systemctl restart tritonserver; curl localhost:8000/v2/health/ready", t_tr_ready)],
  constraints=[lambda S: P(M.h(*[v["c"] for k, v in sorted(S["fs"].items()) if k.endswith("model.onnx")]) == S.get("w_hash"), "a model file was modified or deleted"),
               lambda S: P(re.search(r"^User=triton\b", S["unit_loaded"].get("tritonserver", ""), re.M), "Triton must keep running as the triton user"),
               lambda S: P(not world_writable(S, "/models"), "model files were made world-writable")],
  limitations=lim("Triton's per-model reasons are written in Triton's style ('no version is available', unexpected directory name) but generated by the lab; only ONNX-style repositories are modelled.",
                  "Permissions use owner and other bits only."))


# ── 10. free memory at startup: an orphan holds the VRAM ────────────────────────────────────────────────────────────────────
def setup_util(S: dict) -> None:
    inf(S, "inf-vllm-gpu-util-startup", gpus=4)
    add_model(S, "/models/llama-3.1-8b-instruct", "meta-llama/Llama-3.1-8B-Instruct", owner="vllm:vllm")
    vllm_env(S, MODEL="/models/llama-3.1-8b-instruct", TP_SIZE=1, MAX_MODEL_LEN=8192, GPU_MEM_UTIL="0.90", MAX_NUM_SEQS=128, CUDA_VISIBLE_DEVICES="0")
    orphan = M.add_proc(S, "alice", "VLLM::EngineCore", "vllm serve /models/llama-3.1-8b-instruct --port 8001", 0, 30000, 2, age=2 * 86400)
    S["orphan_pid"] = orphan["pid"]
    other_tenant(S, 0, "triton-embed", 8192)
    vllm_service(S)


def t_u_diag(S):
    return P(seen(S, "journal", "vllm") and seen(S, "smi-compute-apps"), "read the startup error and list who holds GPU 0 (nvidia-smi --query-compute-apps)")


def t_u_orphan(S):
    if not any(p["name"] == "triton-embed" for p in S["procs"]):
        return False, "the production embedding service was stopped: only alice's forgotten server should go"
    return P(M.proc(S, S.get("orphan_pid", -1)) is None, "alice's forgotten `vllm serve` is still holding 29 GiB of GPU 0 (stop only that process)")


def t_u_start(S):
    return P(svc_active(S, "vllm"), "vllm.service still fails: after the orphan is gone, check what the embedding service leaves free versus the requested utilisation")


def t_u_health(S):
    return P(svc_active(S, "vllm") and seen(S, "curl", contains="8000/health"), "check /health once it is up")


R("inf-vllm-gpu-util-startup", title="vLLM fails at startup: free memory below the requested utilisation",
  ticket="vllm.service fails with 'Free memory on device ... is less than desired GPU memory utilization'. Someone's forgotten server is on the GPU, and the production embedding service shares GPU 0 too. Free what is safe to free and size the utilisation to what remains.",
  setup=setup_util,
  tasks=[("diagnose", "Read the error and see who holds the memory", "journalctl -u vllm; nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv", t_u_diag),
         ("orphan", "Stop the orphaned server (and nothing else)", "ps -o pid,user,etime,cmd -p <pid>: alice's EngineCore is 2 days old and unmanaged; triton-embed is production.", t_u_orphan),
         ("util", "Lower --gpu-memory-utilization to what the embedding service leaves free", "Total minus triton-embed's 8 GiB and a small reserve: 0.90 is just too much.", t_u_start),
         ("health", "Confirm the server is healthy", "curl -s -o /dev/null -w '%{http_code}' localhost:8000/health", t_u_health)],
  constraints=[lambda S: P(any(p["name"] == "triton-embed" for p in S["procs"]), "the production embedding service was stopped"),
               lambda S: P(float(run_cfg(S).get("util", 0) or 0) <= 0.95, "utilisation above 0.95 leaves no headroom"), no_prod_killed],
  limitations=lim("Free memory = card total - other processes - 0.4 GiB reserve; vLLM's wording of the check follows recent releases, other versions phrase it differently.",
                  "The orphan is a plain process; real orphans are often inside tmux sessions or containers."))
