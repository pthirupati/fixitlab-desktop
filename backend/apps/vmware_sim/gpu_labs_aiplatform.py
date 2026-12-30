"""Three graded labs on the lab's AI platform (slugs ``aip-*``): fine-tune and promote a model, repair the inference
gateway, and autoscale a serving deployment. Graded on the platform's state on the modelled GPU node."""

from __future__ import annotations

import json

from . import gpu_model as M
from . import gpu_world as W
from .ai_platform import gateway
from .ai_platform import objects as O
from .gpu_labs import LABS, P, lim, no_prod_killed, rebuild, seen, trainers

R = LABS.register
DATA = "/data/datasets/support.jsonl"
NOTE = ("The platform and its `aiplat` command are this lab's own, not a vendor product. Loss curves, evaluation scores, "
        "throughput per replica and prices are a deterministic model; no model is trained or served.")


def _node(S: dict, slug: str) -> None:
    rebuild(S, slug, sku="h100-80", gpus=8, nvswitch=False)
    trainers(S, [0, 1, 2, 3], mem=70000)
    O.platform(S)


def _prod_alive(S: dict) -> tuple[bool, str]:
    return P(sorted(g for p in S["procs"] if p["user"] == "ml-prod" for g in p["gpu"]) == [0, 1, 2, 3],
             "the production training job on GPUs 0-3 was disturbed")


# ── 1. fine-tune, evaluate, promote ────────────────────────────────────────────────────────────────────────────────────
PROMPTS = [f"How do I reset the {w} on my account?" for w in
           ("password", "token", "billing address", "two factor device", "API key", "email", "username", "avatar", "plan", "region", "webhook")]
LONG = "Explain the full escalation procedure for a failed node. " + "Check the event log and write down what you see. " * 30


def _lines() -> list[str]:
    records = [{"prompt": p, "completion": "Open Settings, choose Security and follow the reset steps."} for p in PROMPTS]
    records.append({"prompt": LONG, "completion": "Escalate to the on-call engineer with the collected logs."})
    lines = [json.dumps(r) for r in records]
    lines[4] = lines[4][:-1]  # a truncated export line: the closing brace is missing
    lines[8] = json.dumps({"prompt": records[8]["prompt"], "answer": records[8]["completion"]})
    return lines


ORIGINAL = [PROMPTS[i] for i in range(len(PROMPTS))] + [LONG]


def setup_lora(S: dict) -> None:
    _node(S, "aip-lora-promote")
    M.put_file(S, DATA, "\n".join(_lines()))
    state = O.platform(S)
    state["datasets"]["support"] = DATA
    state["runs"].append({"name": "lora-night", "method": "lora", "rank": 16, "batch": 64, "lr": 2e-4, "epochs": 3, "gpu": 4,
                          "data": "support", "data_hash": "", "truncated": 0, "status": "failed", "loss": None, "eval_loss": None,
                          "error": "CUDA out of memory: needs 104.6 GiB on GPU 4, 79.6 GiB free of 79.6 GiB (max_length 4096)",
                          "memory_mib": 107118, "t": S["clock"] - 36000})


def _prompts(S: dict) -> set[str]:
    return {r["prompt"] for r in O.read_records(S, DATA)[0]}


def t_data(S):
    good, bad = O.read_records(S, DATA)
    return P(not bad and set(ORIGINAL) <= _prompts(S), "the dataset still has invalid lines, or records were thrown away instead of repaired")


def t_tok(S):
    t = O.platform(S)["tokenized"].get("support")
    return P(t and t["hash"] == O.data_hash(S, DATA) and t["truncated"] == 0 and t["records"] >= len(ORIGINAL),
             "tokenize the repaired data with a max_length that truncates nothing")


def _good_runs(S):
    h = O.data_hash(S, DATA)
    return [r for r in O.platform(S)["runs"] if r["method"] == "lora" and r["status"] == "finished" and r["data_hash"] == h
            and r["truncated"] == 0 and r["gpu"] >= 4]


def t_train(S):
    return P(_good_runs(S), "no finished LoRA run on the repaired, untruncated data on a free GPU")


def t_promote(S):
    good = {r["name"] for r in _good_runs(S)}
    ok = any(v["stage"] == "production" and v["run"] in good for v in O.platform(S)["models"].get("support-assistant", []))
    return P(ok, "support-assistant has no production version from an evaluated run on the repaired data")


R("aip-lora-promote", title="Fine-tune the support model and promote it",
  ticket="Last night's LoRA run `lora-night` failed. Repair the training data in /data/datasets/support.jsonl without throwing records away, tokenize it without truncation, train on a free GPU (0-3 run production training), evaluate, and promote the result to production as `support-assistant`.",
  setup=setup_lora,
  tasks=[("data", "Repair every record of the dataset", "aiplat dataset validate support shows the bad lines; edit the file in the Files tab. Each record needs prompt and completion.", t_data),
         ("tokenize", "Tokenize with a length that truncates nothing", "The validation output names the longest record.", t_tok),
         ("train", "Train a LoRA adapter that finishes", "aiplat run show lora-night explains the failure: batch size times sequence length has to fit in the GPU.", t_train),
         ("promote", "Evaluate, register and promote to production", "aiplat eval, then model register and model promote --stage production.", t_promote)],
  constraints=[no_prod_killed, _prod_alive],
  limitations=lim(NOTE, "The tokenizer splits words into pieces of four characters; it is not the model's tokenizer."))


# ── 2. gateway: dead backend and a shared key ─────────────────────────────────────────────────────────────────────────
def _serving(S: dict, name: str, model: str, replicas: int) -> None:
    O.platform(S)["deploys"][name] = {"model": model}
    O.set_replicas(S, name, replicas)


def setup_gateway(S: dict) -> None:
    _node(S, "aip-gateway-limits")
    _serving(S, "chat", O.BASE, 2)
    _serving(S, "chat-small", O.BASE, 1)
    state = O.platform(S)
    state["routes"]["support-chat"] = {"backend": "chat-old", "fallback": ""}
    state["keys"]["shared"] = {"rpm": 60, "revoked": False, "burst": [[S["clock"], 59]]}
    for path in ("/etc/app/gateway.env", "/etc/batch/gateway.env"):
        M.put_file(S, path, f"GATEWAY_KEY={gateway.key_value(S, 'shared')}")
    W.net.listen(S, gateway.PORT, "aiplat-gateway")


def _env_key(S: dict, path: str) -> str:
    """The name of the active key a client's env file holds, or ""."""
    text = (S["fs"].get(path) or {}).get("c", "")
    value = next((ln.split("=", 1)[1].strip().strip("'\"") for ln in text.splitlines() if ln.startswith("GATEWAY_KEY=")), "")
    return next((n for n, k in O.platform(S)["keys"].items() if not k["revoked"] and value == gateway.key_value(S, n)), "")


def t_gw_diag(S):
    return P(seen(S, "aip-gateway-log"), "read the gateway's log: aiplat gateway log")


def t_gw_route(S):
    r = O.platform(S)["routes"].get("support-chat") or {}
    ok = r.get("backend") == "chat" and r.get("fallback") == "chat-small"
    return P(ok and O.replicas(S, "chat") and O.replicas(S, "chat-small"), "support-chat must go to `chat` with `chat-small` as fallback")


def t_gw_keys(S):
    keys = O.platform(S)["keys"]
    app, batch = _env_key(S, "/etc/app/gateway.env"), _env_key(S, "/etc/batch/gateway.env")
    ok = (app and batch and app != batch and "shared" not in (app, batch) and keys.get("shared", {}).get("revoked")
          and keys[app]["rpm"] >= 60 and keys[batch]["rpm"] <= 30)
    return P(ok, "the app and the batch job need their own keys in their env files (app at least 60 rpm, batch at most 30), and `shared` revoked")


def t_gw_verify(S):
    app = _env_key(S, "/etc/app/gateway.env")
    return P(t_gw_route(S)[0] and t_gw_keys(S)[0] and any(e["key"] == app and e["status"] == 200 and e["backend"] == "chat" for e in O.platform(S)["log"]),
             "call support-chat through the gateway with the app's new key and get a 200")


R("aip-gateway-limits", title="Support chat fails through the inference gateway",
  ticket="The support app gets errors from the gateway on port 4000, model `support-chat`. It shares one API key with a nightly batch job. Point the route at the healthy `chat` deployment with `chat-small` as fallback, give each client its own key (app: /etc/app/gateway.env, batch: /etc/batch/gateway.env) with sensible limits, and retire the shared key.",
  setup=setup_gateway,
  tasks=[("diagnose", "Reproduce the errors and read the gateway log", "source /etc/app/gateway.env, then on the next line: curl -s localhost:4000/v1/chat/completions -H \"Authorization: Bearer $GATEWAY_KEY\" -d '{\"model\":\"support-chat\"}'; aiplat gateway log", t_gw_diag),
         ("route", "Send support-chat to a healthy backend with a fallback", "aiplat deploy list, then aiplat gateway route set.", t_gw_route),
         ("keys", "Give each client its own limited key and revoke the shared one", "aiplat gateway key create NAME --rpm N -q prints only the key.", t_gw_keys),
         ("verify", "Prove the app's request succeeds", "source the app's env file again and repeat the curl.", t_gw_verify)],
  constraints=[no_prod_killed, _prod_alive,
               lambda S: P(all(k["rpm"] <= 600 for k in O.platform(S)["keys"].values()), "a key with no practical limit defeats the rate limiting"),
               lambda S: P(O.replicas(S, "chat") == 2 and O.replicas(S, "chat-small") == 1, "the deployments were changed: this is a gateway problem")],
  limitations=lim(NOTE, "Rate limiting counts requests per 60 seconds of the lab clock; token limits and streaming are not modelled."))


# ── 3. autoscaling ─────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_scale(S: dict) -> None:
    _node(S, "aip-autoscale")
    _serving(S, "chat", O.BASE, 1)


def _loads(S, *, rps_min: int = 0, rps_max: int = 10 ** 6):
    current = O.platform(S)["deploys"].get("chat", {}).get("autoscale") or {}
    return [r for r in O.platform(S)["loads"] if r["deploy"] == "chat" and rps_min <= r["rps"] <= rps_max
            and r["autoscale"] == current and current]


def t_as_diag(S):
    return P(seen(S, "aip-load", "chat"), "reproduce the problem: aiplat load chat --rps 12 --seconds 120")


def t_as_cfg(S):
    s = O.platform(S)["deploys"].get("chat", {}).get("autoscale")
    return P(s and s["min"] == 1 and 3 <= s["max"] <= 4, "autoscale chat from 1 replica up to the 3 or 4 the peak needs")


def t_as_peak(S):
    return P(any(r["dropped"] == 0 and r["seconds"] >= 120 for r in _loads(S, rps_min=12)),
             "the peak of 12 requests per second for 120 s must run with nothing dropped under this autoscaling setting")


def t_as_quiet(S):
    peaks = [r["t"] for r in _loads(S, rps_min=12) if r["dropped"] == 0 and r["seconds"] >= 120]
    return P(peaks and any(r["end_replicas"] == 1 and r["timeline"][0]["replicas"] > 1 and r["t"] > min(peaks)
                           for r in _loads(S, rps_max=3)),
             "show that quiet traffic (2 requests per second) brings chat back to 1 replica")


R("aip-autoscale", title="Chat drops requests at peak and must not waste GPUs at night",
  ticket="The `chat` deployment runs one fixed replica. At the daily peak (12 requests per second) requests are dropped. At night (2 requests per second) one replica is enough and GPUs are billed by the hour. GPUs 0-3 run production training. Configure autoscaling and prove both cases.",
  setup=setup_scale,
  tasks=[("diagnose", "Reproduce the drops at peak", "aiplat load chat --rps 12 --seconds 120", t_as_diag),
         ("autoscale", "Autoscale from 1 replica to what the peak needs", "Each replica answers about 4 requests per second; aiplat deploy autoscale chat --min --max --target-queue.", t_as_cfg),
         ("peak", "Run the peak with nothing dropped", "A large queue target reacts too late.", t_as_peak),
         ("quiet", "Show that it scales back down", "aiplat load chat --rps 2 --seconds 300", t_as_quiet)],
  constraints=[no_prod_killed, _prod_alive],
  limitations=lim(NOTE, "The autoscaler looks at the queue every 15 s and waits five quiet looks before scaling down; real autoscalers have other windows."))
