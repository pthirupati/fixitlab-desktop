"""``aiplat``: the command line of the lab's AI platform."""

from __future__ import annotations

import math

from .. import gpu_model as M
from .. import gpu_shell as sh
from . import gateway
from . import objects as O

HELP = """aiplat: the lab's own AI platform CLI (not a vendor product). Loss, throughput and cost figures are modelled.
  aiplat dataset list | validate NAME
  aiplat tokenize NAME --max-length N
  aiplat train lora|full --data NAME --name RUN --gpu I [--rank R] [--batch-size B] [--lr L] [--epochs E]
  aiplat run list | show RUN | compare RUN RUN
  aiplat eval RUN
  aiplat model register --run RUN --name MODEL | list | promote MODEL VERSION --stage staging|production
  aiplat deploy list | create NAME --model MODEL[@VERSION] [--replicas N] | scale NAME --replicas N | delete NAME
  aiplat deploy autoscale NAME --min N --max N --target-queue N | --off
  aiplat load DEPLOY --rps N --seconds S
  aiplat gateway route list | route set NAME --backend DEPLOY [--fallback DEPLOY]
  aiplat gateway key list | key create NAME --rpm N [-q] | key revoke NAME
  aiplat gateway log
  aiplat cost"""


class Bad(Exception):
    pass


def _options(args: list[str], allowed: tuple[str, ...], switches: tuple[str, ...] = ()) -> tuple[list[str], dict]:
    words, opts, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            name, eq, value = a.partition("=")
            if name in switches:
                opts[name] = True
            elif name in allowed:
                if not eq:
                    if i + 1 >= len(args):
                        raise Bad(f"option {name} needs a value")
                    i, value = i + 1, args[i + 1]
                opts[name] = value
            else:
                raise Bad(f"unknown option {name}")
        else:
            words.append(a)
        i += 1
    return words, opts


def _number(opts: dict, name: str, default=None, kind=int, low=0):
    if name not in opts:
        if default is None:
            raise Bad(f"missing option {name}")
        return default
    try:
        value = kind(opts[name])
    except ValueError:
        raise Bad(f"{name}: {opts[name]!r} is not a number") from None
    if not math.isfinite(value) or value < low:
        raise Bad(f"{name} must be at least {low}")
    return value


def _get(table: dict, name: str, what: str):
    if name not in table:
        raise Bad(f"no {what} named {name!r}")
    return table[name]


def _run(state: dict, name: str) -> dict:
    return _get({r["name"]: r for r in state["runs"]}, name, "run")


def _dataset(S, state, args, opts):
    if args[:1] == ["list"]:
        return "\n".join(f"{n:<12} {d}" for n, d in state["datasets"].items())
    if args[:1] == ["validate"] and len(args) == 2:
        path = _get(state["datasets"], args[1], "dataset")
        good, bad = O.read_records(S, path)
        M.note(S, "aip-validate", args[1])
        lines = [f"{path}:{n}: {why}" for n, why in bad]
        longest = max((O.length_of(r) for r in good), default=0)
        lines.append(f"{len(good)} valid records, {len(bad)} invalid; longest record {longest} tokens")
        if bad:
            raise Bad("\n".join(lines))
        return "\n".join(lines)
    raise Bad("usage: aiplat dataset list | validate NAME")


def _tokenize(S, state, args, opts):
    if len(args) != 1:
        raise Bad("usage: aiplat tokenize NAME --max-length N")
    path = _get(state["datasets"], args[0], "dataset")
    limit = _number(opts, "--max-length", low=16)
    good, bad = O.read_records(S, path)
    if bad:
        raise Bad(f"{path}:{bad[0][0]}: {bad[0][1]}\ntokenization stopped: fix the data first (aiplat dataset validate {args[0]})")
    lengths = [O.length_of(r) for r in good]
    cut = sum(1 for n in lengths if n > limit)
    state["tokenized"][args[0]] = {"records": len(good), "max_length": limit, "truncated": cut,
                                   "tokens": sum(min(n, limit) for n in lengths), "hash": O.data_hash(S, path)}
    t = state["tokenized"][args[0]]
    return (f"tokenized {t['records']} records into {t['tokens']} tokens (lab tokenizer), max_length={limit}" +
            (f"\nWARNING: {cut} record(s) longer than max_length were truncated" if cut else ""))


def _train(S, state, args, opts):
    if args[:1] not in (["lora"], ["full"]) or len(args) != 1:
        raise Bad("usage: aiplat train lora|full --data NAME --name RUN --gpu I [--rank R] [--batch-size B] [--lr L] [--epochs E]")
    method = args[0]
    data, name = opts.get("--data"), opts.get("--name")
    if not data or not name:
        raise Bad("--data and --name are required")
    tok = state["tokenized"].get(data)
    if not tok:
        raise Bad(f"{data!r} is not tokenized (aiplat tokenize {data} --max-length N)")
    if tok["hash"] != O.data_hash(S, state["datasets"][data]):
        raise Bad(f"{data!r} changed since it was tokenized: tokenize it again")
    if any(r["name"] == name for r in state["runs"]):
        raise Bad(f"a run named {name!r} already exists")
    gpu = _number(opts, "--gpu")
    rank, batch = _number(opts, "--rank", 16, low=1), _number(opts, "--batch-size", 8, low=1)
    lr, epochs = _number(opts, "--lr", 2e-4, float, 0), _number(opts, "--epochs", 3, low=1)
    if epochs > 20 or rank > 256:
        raise Bad("this lab trains at most 20 epochs with rank 256")
    card = next((g for g in S["gpus"] if g["idx"] == gpu and not g["off_bus"]), None)
    if card is None:
        raise Bad(f"no usable GPU {gpu}")
    total = M.sku_of(card)["mem"]
    free = total - sum(p["mem"] for p in M.gpu_procs(S, gpu))
    need = O.train_memory_mib(method, rank, batch, tok["max_length"])
    run = {"name": name, "method": method, "rank": rank if method == "lora" else 0, "batch": batch, "lr": lr, "epochs": epochs,
           "gpu": gpu, "data": data, "data_hash": tok["hash"], "truncated": tok["truncated"], "status": "failed",
           "loss": None, "eval_loss": None, "error": "", "memory_mib": need, "t": S["clock"]}
    state["runs"].append(run)
    M.note(S, "aip-train", name)
    if need > free:
        run["error"] = (f"CUDA out of memory: needs {need / 1024:.1f} GiB on GPU {gpu}, "
                        f"{free / 1024:.1f} GiB free of {total / 1024:.1f} GiB")
        raise Bad(f"torch.cuda.OutOfMemoryError: {run['error']}")
    head = []
    if method == "lora":
        trainable = rank * O.LORA_PARAMS_PER_RANK
        head.append(f"trainable params: {trainable:,} || all params: {O.BASE_PARAMS + trainable:,} || "
                    f"trainable%: {100 * trainable / (O.BASE_PARAMS + trainable):.4f}")
    curve = O.loss_curve(rank if method == "lora" else 64, lr, epochs, tok["truncated"] / tok["records"])
    head += [f"epoch {e}: loss {v}" for e, v in enumerate(curve[1:], 1)]
    M.advance(S, 120 * epochs)
    if math.isnan(curve[-1]):
        run.update(error="loss is nan: the run diverged")
        raise Bad("\n".join([*head, "training failed: loss is nan (the run diverged)"]))
    run.update(status="finished", loss=curve[-1])
    return "\n".join([*head, f"run {name} finished; adapter saved (modelled), memory {need / 1024:.1f} GiB"])


def _runs(S, state, args, opts):
    if args[:1] == ["list"]:
        rows = [f"{'NAME':<14}{'METHOD':<8}{'RANK':<6}{'BATCH':<7}{'LR':<9}{'STATUS':<10}{'LOSS':<8}EVAL_LOSS"]
        rows += [f"{r['name']:<14}{r['method']:<8}{r['rank']:<6}{r['batch']:<7}{r['lr']:<9g}{r['status']:<10}"
                 f"{r['loss'] if r['loss'] is not None else '-':<8}{r['eval_loss'] if r['eval_loss'] is not None else '-'}"
                 for r in state["runs"]]
        return "\n".join(rows)
    if args[:1] == ["show"] and len(args) == 2:
        run = _run(state, args[1])
        M.note(S, "aip-run-show", args[1])
        return "\n".join(f"{k}: {v}" for k, v in run.items() if k not in ("t", "data_hash") and v not in (None, ""))
    if args[:1] == ["compare"] and len(args) == 3:
        a, b = _run(state, args[1]), _run(state, args[2])
        keys = ("method", "rank", "batch", "lr", "epochs", "status", "loss", "eval_loss", "memory_mib")
        return "\n".join([f"{'':<12}{a['name']:<16}{b['name']}", *(f"{k:<12}{a[k]!s:<16}{b[k]}" for k in keys)])
    raise Bad("usage: aiplat run list | show RUN | compare RUN RUN")


def _eval(S, state, args, opts):
    if len(args) != 1:
        raise Bad("usage: aiplat eval RUN")
    run = _run(state, args[0])
    if run["status"] != "finished":
        raise Bad(f"run {args[0]} did not finish: there is nothing to evaluate")
    run["eval_loss"] = round(run["loss"] + 0.08, 3)
    M.note(S, "aip-eval", args[0])
    return f"eval_loss: {run['eval_loss']} (held-out set, modelled). Production gate: eval_loss <= {O.EVAL_GATE}"


def _model(S, state, args, opts):
    if args[:1] == ["list"]:
        return "\n".join(["MODEL          VERSION  STAGE       RUN           EVAL_LOSS",
                          *(f"{n:<15}{v['version']:<9}{v['stage']:<12}{v['run']:<14}{v['eval_loss']}"
                            for n, versions in state["models"].items() for v in versions)])
    if args[:1] == ["register"] and len(args) == 1:
        name, run_name = opts.get("--name"), opts.get("--run")
        if not name or not run_name:
            raise Bad("usage: aiplat model register --run RUN --name MODEL")
        run = _run(state, run_name)
        if run["status"] != "finished":
            raise Bad(f"run {run_name} did not finish: it cannot be registered")
        versions = state["models"].setdefault(name, [])
        versions.append({"version": len(versions) + 1, "run": run_name, "stage": "none", "eval_loss": run["eval_loss"]})
        return f"registered {name} version {len(versions)} from run {run_name}"
    if args[:1] == ["promote"] and len(args) == 3 and opts.get("--stage") in ("staging", "production"):
        versions = _get(state["models"], args[1], "model")
        v = next((x for x in versions if str(x["version"]) == args[2]), None)
        if not v:
            raise Bad(f"{args[1]} has no version {args[2]}")
        v["eval_loss"] = _run(state, v["run"])["eval_loss"]
        if opts["--stage"] == "production":
            if v["eval_loss"] is None:
                raise Bad(f"refused: run {v['run']} has not been evaluated (aiplat eval {v['run']})")
            if v["eval_loss"] > O.EVAL_GATE:
                raise Bad(f"refused: eval_loss {v['eval_loss']} is above the gate {O.EVAL_GATE}")
            for other in versions:
                if other["stage"] == "production":
                    other["stage"] = "archived"
        v["stage"] = opts["--stage"]
        return f"{args[1]} version {args[2]} is now in {v['stage']}"
    raise Bad("usage: aiplat model register --run RUN --name MODEL | list | promote MODEL VERSION --stage staging|production")


def _deploy_line(S, name, d):
    scale = d.get("autoscale")
    how = f"autoscale {scale['min']}-{scale['max']} target_queue={scale['target']}" if scale else "fixed"
    return f"{name:<14}{d['model']:<28}replicas={O.replicas(S, name):<4}{how}"


def _deploy(S, state, args, opts):
    if args[:1] == ["list"]:
        M.note(S, "aip-deploy-list")
        return "\n".join(_deploy_line(S, n, d) for n, d in state["deploys"].items()) or "no deployments"
    if len(args) != 2:
        raise Bad("usage: aiplat deploy list | create NAME --model M | scale NAME --replicas N | autoscale NAME ... | delete NAME")
    verb, name = args
    if verb == "create":
        if name in state["deploys"]:
            raise Bad(f"deployment {name!r} already exists")
        model = opts.get("--model") or ""
        base, _, version = model.partition("@")
        if base != O.BASE:
            versions = _get(state["models"], base, "model")
            if version and version not in [str(v["version"]) for v in versions]:
                raise Bad(f"{base} has no version {version}")
        wanted = _number(opts, "--replicas", 1)
        state["deploys"][name] = {"model": model}
        have = O.set_replicas(S, name, wanted)
        return f"deployment {name} created with {have}/{wanted} replicas" + ("" if have == wanted else " (no free GPU for the rest)")
    dep = _get(state["deploys"], name, "deployment")
    if verb == "scale":
        wanted = _number(opts, "--replicas")
        if dep.get("autoscale"):
            raise Bad(f"{name} is autoscaled: change --min/--max or turn autoscaling off")
        have = O.set_replicas(S, name, wanted)
        return f"{name}: {have}/{wanted} replicas" + ("" if have == wanted else " (no free GPU for the rest)")
    if verb == "autoscale":
        if opts.get("--off"):
            dep.pop("autoscale", None)
            return f"{name}: autoscaling off"
        low, high = _number(opts, "--min", low=1), _number(opts, "--max", low=1)
        if high < low:
            raise Bad("--max must be at least --min")
        room = O.replicas(S, name) + len(O.free_gpus(S, O.REPLICA_MIB))
        if high > room:
            raise Bad(f"--max {high} cannot be reached: {room} GPUs are available to {name}")
        dep["autoscale"] = {"min": low, "max": high, "target": _number(opts, "--target-queue", low=1)}
        O.set_replicas(S, name, min(high, max(low, O.replicas(S, name))))
        return _deploy_line(S, name, dep)
    if verb == "delete":
        O.set_replicas(S, name, 0)
        del state["deploys"][name]
        return f"deployment {name} deleted"
    raise Bad(f"unknown command: aiplat deploy {verb}")


def _load(S, state, args, opts):
    if len(args) != 1:
        raise Bad("usage: aiplat load DEPLOY --rps N --seconds S")
    _get(state["deploys"], args[0], "deployment")
    rps, seconds = _number(opts, "--rps", low=1), _number(opts, "--seconds", low=15)
    if rps > 1000 or seconds > 900:
        raise Bad("this lab drives at most 1000 requests per second for 900 seconds")
    r = O.run_load(S, args[0], rps, seconds)
    M.note(S, "aip-load", args[0])
    rows = [f"load on {args[0]}: {rps} req/s for {seconds} s (modelled: {O.REPLICA_RPS} req/s per replica)",
            "   t  replicas  queued  dropped"]
    rows += [f"{t['t']:>4}  {t['replicas']:>8}  {t['queue']:>6}  {t['dropped']:>7}" for t in r["timeline"]]
    rows.append(f"served={r['served']} dropped={r['dropped']} (503) replicas now {r['end_replicas']}")
    return "\n".join(rows)


def _gateway(S, state, args, opts):
    if args[:2] == ["route", "list"]:
        return "\n".join(f"{n:<16}backend={r['backend']:<12}fallback={r.get('fallback') or '-'}" for n, r in state["routes"].items())
    if args[:2] == ["route", "set"] and len(args) == 3:
        backend, fallback = opts.get("--backend"), opts.get("--fallback", "")
        if not backend:
            raise Bad("--backend is required")
        for name in filter(None, (backend, fallback)):
            _get(state["deploys"], name, "deployment")
        state["routes"][args[2]] = {"backend": backend, "fallback": fallback}
        return f"route {args[2]} -> {backend}" + (f" (fallback {fallback})" if fallback else "")
    if args[:2] == ["key", "list"]:
        return "\n".join(f"{n:<16}rpm={k['rpm']:<7}{'revoked' if k['revoked'] else 'active'}" for n, k in state["keys"].items())
    if args[:2] == ["key", "create"] and len(args) == 3:
        if args[2] in state["keys"]:
            raise Bad(f"a key named {args[2]!r} already exists")
        state["keys"][args[2]] = {"rpm": _number(opts, "--rpm", low=1), "revoked": False}
        value = gateway.key_value(S, args[2])
        return value if opts.get("-q") else f"key {args[2]} created: {value}\nIt is shown only once."
    if args[:2] == ["key", "revoke"] and len(args) == 3:
        _get(state["keys"], args[2], "key")["revoked"] = True
        return f"key {args[2]} revoked"
    if args == ["log"]:
        M.note(S, "aip-gateway-log")
        rows = [f"t={e['t']} key={e['key']} model={e['route']} status={e['status']} backend={e['backend'] or '-'}" for e in state["log"][-30:]]
        bursts = [f"key={n} sent {sum(c for t, c in k.get('burst', []) if S['clock'] - t < 3600)} requests in the last hour"
                  for n, k in state["keys"].items() if k.get("burst")]
        return "\n".join([*bursts, *rows]) or "no requests yet"
    raise Bad("usage: aiplat gateway route list|set ... | key list|create|revoke ... | log")


def _cost(S, state, args, opts):
    hours = state["replica_seconds"] / 3600
    return (f"replica time under load: {hours:.3f} GPU-hours x ${O.GPU_HOUR_USD:.2f} = ${hours * O.GPU_HOUR_USD:.2f}"
            " (the lab's price table)")


VERBS = {
    "dataset": (_dataset, (), ()), "tokenize": (_tokenize, ("--max-length",), ()),
    "train": (_train, ("--data", "--name", "--gpu", "--rank", "--batch-size", "--lr", "--epochs"), ()),
    "run": (_runs, (), ()), "eval": (_eval, (), ()), "model": (_model, ("--run", "--name", "--stage"), ()),
    "deploy": (_deploy, ("--model", "--replicas", "--min", "--max", "--target-queue"), ("--off",)),
    "load": (_load, ("--rps", "--seconds"), ()), "gateway": (_gateway, ("--backend", "--fallback", "--rpm"), ("-q",)),
    "cost": (_cost, (), ()),
}


@sh.cmd("aiplat")
def c_aiplat(S, args, stdin, env):
    if not args or args[0] in ("help", "--help", "-h"):
        return sh.ok(HELP)
    if "aiplat" not in S:
        return sh.fail("aiplat: the AI platform is not installed on this node")
    if args[0] not in VERBS:
        return sh.fail(f"aiplat: unknown command {args[0]!r} (aiplat --help)", 2)
    handler, allowed, switches = VERBS[args[0]]
    try:
        words, opts = _options(args[1:], allowed, switches)
        return sh.ok(handler(S, S["aiplat"], words, opts))
    except Bad as exc:
        return sh.fail(f"aiplat: {exc}")


