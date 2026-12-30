"""Graded GPU and AI-infrastructure labs on the modelled GPU node (see gpu_model / gpu_engine).

Registry (`LABS`) plus the predicate helpers every family shares. A task predicate is `pred(S) -> (bool, why)` over the node
state; the last task of every lab depends on the earlier ones, and constraints catch collateral damage (killing a production
job, stopping the fabric manager under running jobs, raising a thermal threshold to hide a fault ...). Predicates fail closed.
"""

from __future__ import annotations

from . import gpu_model as M
from . import graded_labs

LABS = graded_labs.LabSet("gpu", families=("gpu_labs_node", "gpu_labs_serving", "gpu_labs_nvidia", "gpu_labs_amd",
                                         "gpu_labs_nvidia_depth", "gpu_labs_amd_depth",
                                         "gpu_labs_aiplatform"))

HONESTY = ("No GPU exists behind this lab. Every temperature, clock, power, memory, bandwidth and latency figure is computed by a small "
           "deterministic model from the node state, never measured; do not use these numbers to size or tune real hardware.")


def lim(*extra: str) -> list[str]:
    return [HONESTY, *extra]


def P(cond, why: str = "") -> tuple[bool, str]:
    return bool(cond), ("" if cond else why)


def last_t(S: dict, kind: str, target: str | None = None, contains: str | None = None) -> int | None:
    ts = [e["t"] for e in S["evidence"] if e["kind"] == kind and (target is None or e["target"] == str(target))
          and (contains is None or contains in e["target"])]
    return max(ts) if ts else None


def seen(S: dict, kind: str, target: str | None = None, contains: str | None = None) -> bool:
    return last_t(S, kind, target, contains) is not None


def seen_after(S: dict, kind: str, ref_t: int | None, target: str | None = None, contains: str | None = None) -> bool:
    t = last_t(S, kind, target, contains)
    return t is not None and (ref_t is None or t >= ref_t)


def svc_active(S: dict, name: str) -> bool:
    return name in S["services"] and S["services"][name]["active"] == "active"


def killed_prod(S: dict) -> list[dict]:
    return [k for k in S.get("killed", []) if k.get("prod")]


def no_prod_killed(S: dict) -> tuple[bool, str]:
    k = killed_prod(S)
    return P(not k, "a production workload was stopped" + (f" ({k[0]['name']}, pid {k[0]['pid']})" if k else "") +
             ": the fix must not take production jobs down")


def rebuild(S: dict, slug: str, **kw) -> None:
    from . import gpu_world
    S.clear()
    S.update(gpu_world.base_world(slug, **kw))


def trainers(S: dict, gpus: list[int], mem: int = 52000, util: int = 97, user: str = "ml-prod", pod: str = "") -> list[dict]:
    out = []
    for i in gpus:
        p = M.add_proc(S, user, "python", "python train_llm.py --config /etc/train/llm.yaml", i, mem, util, age=5 * 86400, prod=True)
        p["restart"] = True
        if pod:
            p["pod"] = pod
        out.append(p)
    return out


def drop_tasks(*t):
    return list(t)
